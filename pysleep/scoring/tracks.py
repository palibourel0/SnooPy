"""Pistes de scorage.

On peut avoir autant de pistes que l'on veut, chacune avec sa propre liste
d'états (codes, labels, touches, couleurs) :

* EpochTrack — discrète, comme l'hypnogramme historique : fichier(s) binaire(s)
  (int16 par défaut) à `rate` valeurs/s (1 Hz par défaut, réglable), scoré par
  époques de `epoch` secondes. Compatible avec les .H de SlipAnalysis.
  Chaque fichier commence au premier multiple de l'époque sur une grille ancrée
  à minuit (cf. CreateEmptyHypno.m) : les grilles de tous les fichiers / de
  tous les jours coïncident, l'hypno multi-jours se reconstruit sans décalage.

* EventTrack — continue : liste d'intervalles [début, fin) avec un code et un
  commentaire. Stockée en TSV lisible (start_s, end_s, code, label, comment,
  start_time), temps relatifs au TStart du fichier.

Les temps de l'API sont en secondes relatives au début de l'enregistrement.
"""
from __future__ import annotations

import bisect
import csv
import math
import os
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np


@dataclass
class State:
    code: int
    label: str
    key: str = ""
    color: str = "#808080"


@dataclass
class Event:
    start: float
    end: float
    code: int
    comment: str = ""


def aligned_start(dt: datetime, epoch: float) -> datetime:
    """Premier instant >= dt multiple de `epoch` secondes depuis minuit."""
    midnight = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    s = (dt - midnight).total_seconds()
    k = math.ceil(round(s / epoch, 9))
    return midnight + timedelta(seconds=k * epoch)


class ScoringTrack:
    kind = "?"

    def __init__(self, name: str, states: list[State] | None = None):
        self.name = name
        self.states: list[State] = sorted(states or [], key=lambda s: s.code)
        self.dirty = False

    def state(self, code: int) -> State | None:
        return next((s for s in self.states if s.code == code), None)

    def label(self, code: int) -> str:
        s = self.state(code)
        return s.label if s else str(code)


# ---------------------------------------------------------------------------
@dataclass
class TrackFile:
    path: str
    start: int                     # index (dans values) du 1er échantillon du fichier
    n: int                         # nb d'échantillons du fichier
    tstart: datetime | None = None


class EpochTrack(ScoringTrack):
    """Piste discrète, valeurs en RAM (24 h à 1 Hz = 170 ko).

    rate  : fréquence de stockage (valeurs/s) — 1 Hz pour les .H historiques.
    epoch : durée d'époque de scorage (s), multiple de 1/rate.
    """
    kind = "Epoch"

    def __init__(self, name, states=None, epoch=30.0, rate=1.0, dtype="int16", default=0):
        super().__init__(name, states)
        self.epoch = float(epoch)
        self.rate = float(rate)
        if abs(self.epoch * self.rate - round(self.epoch * self.rate)) > 1e-6:
            raise ValueError(f"Piste {name} : l'époque ({epoch} s) doit être un multiple de 1/rate ({1 / rate:g} s)")
        self.dtype = dtype
        self.default = int(default)
        self.origin = 0.0                    # s (rel. enregistrement) de values[0]
        self.origin_dt: datetime | None = None
        self.files: list[TrackFile] = []
        self.values = np.zeros(0, dtype=dtype)

    def _np_dtype(self):
        return np.dtype(self.dtype).newbyteorder("<")

    # --- E/S ----------------------------------------------------------------
    def load_files(self, files: list[tuple[str, float, datetime | None]]):
        """files : [(chemin, début en s rel. enregistrement, TStart absolu)]"""
        files = sorted(files, key=lambda f: f[1])
        if not files:
            return self
        self.origin, self.origin_dt = files[0][1], files[0][2]
        chunks = []
        for path, start, dt in files:
            v = np.fromfile(path, dtype=self._np_dtype()).astype(self.dtype) if os.path.isfile(path) \
                else np.zeros(0, self.dtype)
            i = int(round((start - self.origin) * self.rate))
            self.files.append(TrackFile(path, i, len(v), dt))
            chunks.append((i, v))
        n = max(i + len(v) for i, v in chunks)
        self.values = np.full(n, self.default, dtype=self.dtype)
        for i, v in chunks:
            self.values[i:i + len(v)] = v
        return self

    def add_file_for_span(self, path: str, rec_start: datetime, span_start: datetime, span_end: datetime):
        """Ajoute un fichier vide couvrant [span_start, span_end) (ex. un .bin),
        début aligné sur le premier multiple de l'époque, fin tronquée à l'époque
        complète précédente (comme CreateEmptyHypno.m)."""
        hs = aligned_start(span_start, self.epoch)
        n_ep = math.floor(round((span_end - hs).total_seconds() / self.epoch, 9))
        n = max(0, int(round(n_ep * self.epoch * self.rate)))
        start_s = (hs - rec_start).total_seconds()
        if not self.files:
            self.origin, self.origin_dt = start_s, hs
            self.values = np.zeros(0, self.dtype)
        i = int(round((start_s - self.origin) * self.rate))
        if i < 0:                                   # nouveau fichier avant l'origine : on décale tout
            self.values = np.concatenate([np.full(-i, self.default, self.dtype), self.values])
            for f in self.files:
                f.start -= i
            self.origin, self.origin_dt, i = start_s, hs, 0
        if i + n > len(self.values):
            self.values = np.concatenate([self.values, np.full(i + n - len(self.values), self.default, self.dtype)])
        self.files.append(TrackFile(path, i, n, hs))
        self.files.sort(key=lambda f: f.start)
        self.dirty = True
        return self.files[-1]

    def ensure_covers(self, rec_duration: float):
        """Étend la piste (valeur par défaut) jusqu'à la dernière époque complète
        de l'enregistrement ; le dernier fichier absorbe l'extension."""
        if not self.files:
            return
        n_ep = int(np.floor(round((rec_duration - self.origin) / self.epoch, 9)))
        need = int(round(n_ep * self.epoch * self.rate))
        if need > len(self.values):
            self.values = np.concatenate([self.values, np.full(need - len(self.values), self.default, self.dtype)])
            last = self.files[-1]
            last.n = need - last.start
            self.dirty = True

    def save(self):
        if not self.files:
            raise ValueError(f"Piste {self.name} : pas de fichier")
        for f in self.files:
            os.makedirs(os.path.dirname(f.path) or ".", exist_ok=True)
            tmp = f.path + ".tmp"
            self.values[f.start:f.start + f.n].astype(self._np_dtype()).tofile(tmp)
            os.replace(tmp, f.path)
        self.dirty = False

    # --- accès --------------------------------------------------------------
    @property
    def end(self) -> float:
        return self.origin + len(self.values) / self.rate

    def _idx(self, t):
        return int(math.floor(round((t - self.origin) * self.rate, 6)))

    def epoch_bounds(self, t: float) -> tuple[float, float]:
        """Début/fin de l'époque qui contient t (grille alignée sur l'origine)."""
        k = math.floor(round((t - self.origin) / self.epoch, 6))
        a = self.origin + k * self.epoch
        return a, a + self.epoch

    def value_at(self, t: float) -> int:
        i = self._idx(t)
        return int(self.values[i]) if 0 <= i < len(self.values) else self.default

    def set_range(self, t0: float, t1: float, code: int):
        i0 = max(0, self._idx(t0))
        i1 = min(len(self.values), int(math.ceil(round((t1 - self.origin) * self.rate, 6))))
        if i1 > i0:
            self.values[i0:i1] = code
            self.dirty = True

    def set_epoch(self, t: float, code: int):
        a, b = self.epoch_bounds(t)
        self.set_range(a, b, code)

    def segments(self, t0: float | None = None, t1: float | None = None):
        """Plages constantes [(start, end, code)] — pour tracer l'hypnogramme."""
        n = len(self.values)
        i0 = 0 if t0 is None else max(0, self._idx(t0))
        i1 = n if t1 is None else min(n, self._idx(t1) + 1)
        v = self.values[i0:i1]
        if len(v) == 0:
            return []
        cut = np.flatnonzero(np.diff(v)) + 1
        starts = np.concatenate([[0], cut])
        ends = np.concatenate([cut, [len(v)]])
        f = 1.0 / self.rate
        return [(self.origin + (i0 + a) * f, self.origin + (i0 + b) * f, int(v[a])) for a, b in zip(starts, ends)]


# ---------------------------------------------------------------------------
class EventTrack(ScoringTrack):
    """Piste continue : intervalles triés par début."""
    kind = "Event"

    def __init__(self, name, states=None, allow_overlap=True):
        super().__init__(name, states)
        self.allow_overlap = allow_overlap
        self.path = ""
        self.origin = 0.0                  # référence des temps du fichier TSV
        self.origin_dt: datetime | None = None
        self.events: list[Event] = []

    # --- E/S ----------------------------------------------------------------
    def load_file(self, path: str, origin: float, origin_dt: datetime | None):
        self.path, self.origin, self.origin_dt = path, float(origin), origin_dt
        self.events = []
        if os.path.isfile(path):
            with open(path, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f, delimiter="\t"):
                    self.events.append(Event(float(row["start_s"]) + self.origin, float(row["end_s"]) + self.origin,
                                             int(row["code"]), row.get("comment", "") or ""))
            self.events.sort(key=lambda e: e.start)
        return self

    def save(self):
        if not self.path:
            raise ValueError(f"Piste {self.name} : pas de fichier")
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, delimiter="\t")
            w.writerow(["start_s", "end_s", "code", "label", "comment", "start_time"])
            for e in self.events:
                abs_t = ""
                if self.origin_dt is not None:
                    abs_t = (self.origin_dt + timedelta(seconds=e.start - self.origin)).isoformat(timespec="milliseconds")
                w.writerow([f"{e.start - self.origin:.4f}", f"{e.end - self.origin:.4f}", e.code,
                            self.label(e.code), e.comment, abs_t])
        os.replace(tmp, self.path)
        self.dirty = False

    # --- édition --------------------------------------------------------------
    def add(self, start: float, end: float, code: int, comment: str = "") -> Event:
        if end < start:
            start, end = end, start
        if not self.allow_overlap:
            self.clear_range(start, end)
        e = Event(start, end, code, comment)
        bisect.insort(self.events, e, key=lambda x: x.start)
        self.dirty = True
        return e

    def remove(self, e: Event):
        self.events.remove(e)
        self.dirty = True

    def clear_range(self, t0: float, t1: float):
        """Efface [t0, t1) : les événements chevauchants sont rognés ou coupés en deux."""
        out = []
        for e in self.events:
            if e.end <= t0 or e.start >= t1:
                out.append(e)
                continue
            if e.start < t0:
                out.append(Event(e.start, t0, e.code, e.comment))
            if e.end > t1:
                out.append(Event(t1, e.end, e.code, e.comment))
        out.sort(key=lambda x: x.start)
        self.events = out
        self.dirty = True

    def in_window(self, t0: float, t1: float) -> list[Event]:
        """Événements qui intersectent [t0, t1)."""
        i1 = bisect.bisect_left(self.events, t1, key=lambda x: x.start)
        return [e for e in self.events[:i1] if e.end > t0]

    def at(self, t: float) -> list[Event]:
        return [e for e in self.in_window(t, t + 1e-9) if e.start <= t < e.end]


# ---------------------------------------------------------------------------
@dataclass
class Marker:
    time: float
    code: int
    comment: str = ""


class MarkerTrack(ScoringTrack):
    """Piste d'événements discrets (instants sans durée) : stimulations, TTL,
    triggers, marqueurs manuels... TSV : time_s, code, label, comment, time."""
    kind = "Marker"

    def __init__(self, name, states=None):
        super().__init__(name, states)
        self.path = ""
        self.origin = 0.0
        self.origin_dt: datetime | None = None
        self.markers: list[Marker] = []

    def load_file(self, path: str, origin: float, origin_dt: datetime | None):
        self.path, self.origin, self.origin_dt = path, float(origin), origin_dt
        self.markers = []
        if os.path.isfile(path):
            with open(path, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f, delimiter="\t"):
                    self.markers.append(Marker(float(row["time_s"]) + self.origin,
                                               int(row.get("code") or 0), row.get("comment", "") or ""))
            self.markers.sort(key=lambda m: m.time)
        return self

    def save(self):
        if not self.path:
            raise ValueError(f"Piste {self.name} : pas de fichier")
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, delimiter="\t")
            w.writerow(["time_s", "code", "label", "comment", "time"])
            for m in self.markers:
                abs_t = ""
                if self.origin_dt is not None:
                    abs_t = (self.origin_dt + timedelta(seconds=m.time - self.origin)).isoformat(timespec="milliseconds")
                w.writerow([f"{m.time - self.origin:.6f}", m.code, self.label(m.code), m.comment, abs_t])
        os.replace(tmp, self.path)
        self.dirty = False

    def add(self, t: float, code: int, comment: str = "") -> Marker:
        m = Marker(t, code, comment)
        bisect.insort(self.markers, m, key=lambda x: x.time)
        self.dirty = True
        return m

    def remove(self, m: Marker):
        self.markers.remove(m)
        self.dirty = True

    def in_window(self, t0: float, t1: float) -> list[Marker]:
        i0 = bisect.bisect_left(self.markers, t0, key=lambda x: x.time)
        i1 = bisect.bisect_left(self.markers, t1, key=lambda x: x.time)
        return self.markers[i0:i1]

    def times(self, code: int | None = None) -> np.ndarray:
        """Instants (s) — tous ou d'un code donné (pratique pour moyenner autour des stims)."""
        return np.array([m.time for m in self.markers if code is None or m.code == code])

    def remove_near(self, t: float, tol: float) -> Marker | None:
        m = self.nearest(t)
        if m is not None and abs(m.time - t) <= tol:
            self.remove(m)
            return m
        return None

    def nearest(self, t: float) -> Marker | None:
        if not self.markers:
            return None
        i = bisect.bisect_left(self.markers, t, key=lambda x: x.time)
        cand = self.markers[max(0, i - 1):i + 1]
        return min(cand, key=lambda m: abs(m.time - t))


# ---------------------------------------------------------------------------
# Sérialisation JSON (pistes d'un EDF, mémorisées dans la session)
def _states_json(t):
    return [{"code": s.code, "label": s.label, "key": s.key, "color": s.color} for s in t.states]


def track_to_json(t) -> dict:
    d = {"kind": t.kind, "name": t.name, "states": _states_json(t)}
    if t.kind == "Epoch":
        d.update(epoch=t.epoch, rate=t.rate, dtype=t.dtype, default=t.default,
                 files=[{"path": f.path, "tstart": f.tstart.isoformat(timespec="milliseconds")} for f in t.files])
    else:
        d.update(path=t.path, tstart=t.origin_dt.isoformat(timespec="milliseconds") if t.origin_dt else None)
        if t.kind == "Event":
            d["allow_overlap"] = t.allow_overlap
    return d


def track_from_json(d, rec_start):
    states = [State(int(s["code"]), s["label"], s.get("key", ""), s.get("color", "#808080")) for s in d.get("states", [])]

    def rel(iso):
        if not iso or rec_start is None:
            return 0.0, None
        dt = datetime.fromisoformat(iso)
        return (dt - rec_start).total_seconds(), dt
    if d["kind"] == "Epoch":
        t = EpochTrack(d["name"], states, epoch=d.get("epoch", 30), rate=d.get("rate", 1),
                       dtype=d.get("dtype", "int16"), default=d.get("default", 0))
        t.load_files([(f["path"], *rel(f["tstart"])) for f in d.get("files", [])])
        return t
    t = EventTrack(d["name"], states, allow_overlap=d.get("allow_overlap", True)) if d["kind"] == "Event" \
        else MarkerTrack(d["name"], states)
    o, dt = rel(d.get("tstart"))
    t.load_file(d.get("path", ""), o, dt)
    return t
