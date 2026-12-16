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
    description: str = ""
    category: str = ""             # catégorie (éthogramme BORIS...)


@dataclass
class Event:
    start: float
    end: float
    code: int
    comment: str = ""
    channel: str = ""          # voie(s) concernée(s), noms séparés par « , » ; vide = toutes


def aligned_start(dt: datetime, epoch: float) -> datetime:
    """Premier instant >= dt multiple de `epoch` secondes depuis minuit."""
    midnight = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    s = (dt - midnight).total_seconds()
    k = math.ceil(round(s / epoch, 9))
    return midnight + timedelta(seconds=k * epoch)


# ---------------------------------------------------------------------------
# Fichiers d'événements / marqueurs SnooPy (TSV auto-descriptif)
#
#   # PySleep events 1                    (ou « PySleep markers 1 »)
#   # name<TAB>nom de la piste
#   # source<TAB>fichier d'origine (BORIS, .mat SlipAnalysis...)
#   # tstart<TAB>date/heure ISO de l'origine des temps
#   # state<TAB>code<TAB>libellé<TAB>touche<TAB>couleur<TAB>description
#   start_s<TAB>end_s<TAB>code...         (en-tête de colonnes puis données)
# Un TSV sans lignes « # » (ancien format) reste lisible.
FORMAT_TAG = "PySleep"


def _esc(v):
    return str(v if v is not None else "").replace("\\", "\\\\").replace("\t", " ").replace("\r", "") \
        .replace("\n", "\\n")


def _unesc(v):
    out, i, v = [], 0, str(v or "")
    while i < len(v):
        if v[i] == "\\" and i + 1 < len(v):
            out.append("\n" if v[i + 1] == "n" else v[i + 1])
            i += 2
        else:
            out.append(v[i])
            i += 1
    return "".join(out)


def _flat(v):
    """Valeur d'en-tête sur une ligne, sans échappement (chemins lisibles tels quels)."""
    return " ".join(str(v or "").replace("\t", " ").splitlines())


# réglages de piste écrits dans l'en-tête (et non recopiés dans track.meta)
SETTING_KEYS = ("display", "allow_overlap", "epoch", "rate", "dtype", "default", "density", "density_codes")
HEADER_KEYS = ("name", "recording", "source", "linked", "tstart") + SETTING_KEYS


def _settings(track) -> dict:
    if isinstance(track, EventTrack):
        return {"display": track.display, "allow_overlap": "true" if track.allow_overlap else "false"}
    if isinstance(track, EpochTrack):
        out = {"epoch": f"{track.epoch:g}", "rate": f"{track.rate:g}", "dtype": track.dtype,
               "default": str(track.default)}
        if track.density is not None and track.density_path:
            d = os.path.dirname(track.path) if track.path else os.path.dirname(track.density_path)
            try:
                rel = os.path.relpath(track.density_path, d or ".")
            except ValueError:
                rel = track.density_path
            out["density"] = rel.replace(os.sep, "/")
            out["density_codes"] = ",".join(str(c) for c in track.density_codes)
        return out
    return {}


def write_header(f, track, what):
    f.write(f"# {FORMAT_TAG} {what} 1\n")
    f.write(f"# name\t{_flat(track.name)}\n")
    if getattr(track, "recording", ""):               # identifiant de l'enregistrement propriétaire
        f.write(f"# recording\t{_flat(track.recording)}\n")
    if getattr(track, "source", ""):
        f.write(f"# source\t{_flat(track.source)}\n")
    if getattr(track, "link", ""):                    # source suivie quand elle est recalée
        f.write(f"# linked\t{_flat(track.link)}\n")
    if track.origin_dt is not None:
        f.write(f"# tstart\t{track.origin_dt.isoformat(timespec='milliseconds')}\n")
    for k, v in _settings(track).items():
        f.write(f"# {k}\t{v}\n")
    for k, v in (getattr(track, "meta", None) or {}).items():           # infos d'import (offset BORIS...)
        if k not in HEADER_KEYS:
            f.write(f"# {_flat(k).replace(' ', '_')}\t{_flat(v)}\n")
    for st in track.states:
        f.write("# state\t" + "\t".join(_esc(x) for x in (st.code, st.label, st.key, st.color, st.description,
                                                               st.category)) + "\n")


def file_kind(path) -> str:
    """« events » / « markers » / « epochs » pour un fichier de piste SnooPy, sinon ""."""
    try:
        with open(path, encoding="utf-8") as f:
            first = f.readline().strip().split()
    except (OSError, UnicodeDecodeError):
        return ""
    if len(first) >= 3 and first[0] == "#" and first[1] == FORMAT_TAG and first[2] in ("events", "markers", "epochs"):
        return first[2]
    return ""


def read_header(path) -> dict:
    """Lignes « # clé<TAB>valeur » du début d'un fichier de piste (sans lire les données)."""
    head = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if not line.startswith("#"):
                    break
                parts = line[1:].strip("\r\n").lstrip(" ").split("\t")
                if len(parts) >= 2 and parts[0] not in head:
                    head[parts[0]] = parts[1]
    except (OSError, UnicodeDecodeError):
        pass
    return head


def _extra_meta(meta) -> dict:
    return {k: v for k, v in meta.items() if k not in HEADER_KEYS and not k.startswith(FORMAT_TAG)}


def read_tsv(path):
    """-> (méta {name, source, tstart}, états [State], lignes [dict])."""
    meta, states, lines = {}, [], []
    with open(path, newline="", encoding="utf-8") as f:
        for line in f:
            if line.startswith("#"):
                parts = line[1:].strip("\r\n").lstrip(" ").split("\t")
                if parts[0] == "state" and len(parts) >= 3:
                    try:
                        states.append(State(int(parts[1]), _unesc(parts[2]), _unesc(parts[3]) if len(parts) > 3 else "",
                                            _unesc(parts[4]) if len(parts) > 4 and parts[4] else "#808080",
                                            _unesc(parts[5]) if len(parts) > 5 else "",
                                            _unesc(parts[6]) if len(parts) > 6 else ""))
                    except ValueError:
                        pass
                elif len(parts) >= 2:
                    meta[parts[0]] = parts[1]
            elif line.strip():
                lines.append(line)
    rows = list(csv.DictReader(lines, delimiter="\t")) if lines else []
    return meta, states, rows


class ScoringTrack:
    kind = "?"

    def __init__(self, name: str, states: list[State] | None = None):
        self.name = name
        self.states: list[State] = sorted(states or [], key=lambda s: s.code)
        self.dirty = False
        self.link = ""           # source suivie (« group:<nom> », « camera:<nom> ») ; "" : ne bouge pas (follow.py)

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
        self.path = ""                       # manifeste .epochs.tsv (Events/) : réglages, états, fichiers
        self.source = ""
        self.meta = {}
        # hypnodensité (option) : probabilité de chaque état, alignée sur values (même origine, même
        # fréquence) ; float32 (n, nb d'états), codes des états dans density_codes ; fichier .bin
        # brut (float32 petit-boutiste, valeurs entrelacées) référencé dans le manifeste
        self.density = None
        self.density_codes: list[int] = []
        self.density_path = ""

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

    def set_density(self, probs, codes, rec_offset=0.0):
        """Hypnodensité : probs[k] = probabilités (un par code de `codes`) de l'instant
        rec_offset + k / rate (s, depuis le début de l'enregistrement)."""
        probs = np.asarray(probs, np.float32)
        out = np.zeros((len(self.values), len(codes)), np.float32)
        off = int(round((self.origin - rec_offset) * self.rate))
        k = np.arange(len(probs)) - off
        ok = (k >= 0) & (k < len(out))
        out[k[ok]] = probs[ok]
        self.density, self.density_codes = out, [int(c) for c in codes]
        if not self.density_path:
            base = self.path[:-len(".epochs.tsv")] if self.path.endswith(".epochs.tsv") else \
                os.path.splitext(self.files[0].path)[0] if self.files else ""
            self.density_path = base + "_density.bin" if base else ""
        self.dirty = True

    def density_bins(self, t0, t1, n):
        """Hypnodensité moyennée en ~n cases sur [t0, t1] : [(début, fin, probabilités)]."""
        if self.density is None or len(self.density) == 0:
            return []
        i0 = max(0, self._idx(t0))
        i1 = min(len(self.density), self._idx(t1) + 1)
        m = i1 - i0
        if m <= 0:
            return []
        k = max(1, -(-m // max(1, int(n))))
        nb = -(-m // k)
        P = self.density[i0:i1]
        if nb * k > m:
            P = np.concatenate([P, np.repeat(P[-1:], nb * k - m, axis=0)])
        P = P.reshape(nb, k, -1).mean(axis=1)
        f = 1.0 / self.rate
        return [(self.origin + (i0 + a * k) * f, self.origin + min(i1, i0 + (a + 1) * k) * f, P[a]) for a in range(nb)]

    def save(self):
        if not self.files:
            raise ValueError(f"Piste {self.name} : pas de fichier")
        for f in self.files:
            os.makedirs(os.path.dirname(f.path) or ".", exist_ok=True)
            tmp = f.path + ".tmp"
            self.values[f.start:f.start + f.n].astype(self._np_dtype()).tofile(tmp)
            os.replace(tmp, f.path)
        if self.density is not None and self.density_path:
            tmp = self.density_path + ".tmp"
            np.ascontiguousarray(self.density, dtype="<f4").tofile(tmp)
            os.replace(tmp, self.density_path)
        if self.path:
            self.write_manifest()
        self.dirty = False

    def write_manifest(self):
        """En-tête SnooPy (nom, époque, états...) puis un fichier binaire par ligne
        (chemin relatif au manifeste, TStart, nombre de valeurs)."""
        d = os.path.dirname(self.path) or "."
        os.makedirs(d, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", newline="", encoding="utf-8") as fh:
            write_header(fh, self, "epochs")
            w = csv.writer(fh, delimiter="\t")
            w.writerow(["file", "tstart", "n"])
            for f in self.files:
                try:
                    rel = os.path.relpath(f.path, d)
                except ValueError:                 # autre lecteur
                    rel = f.path
                w.writerow([rel.replace(os.sep, "/"),
                            f.tstart.isoformat(timespec="milliseconds") if f.tstart else "", f.n])
        os.replace(tmp, self.path)

    def shift(self, dt: float):
        """Décale toute la piste de dt secondes (suit un groupe d'acquisition recalé)."""
        self.origin += dt
        if self.origin_dt is not None:
            self.origin_dt += timedelta(seconds=dt)
        for f in self.files:
            if f.tstart is not None:
                f.tstart += timedelta(seconds=dt)
        self.dirty = True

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

    def overview_segments(self, t0: float | None, t1: float | None, n: int):
        """Comme segments(), réduit à ~n cases sur [t0, t1] (état majoritaire de
        chaque case) : pour un aperçu (navigateur) d'un long enregistrement, au
        plus n plages au lieu de dizaines de milliers."""
        nv = len(self.values)
        i0 = 0 if t0 is None else max(0, self._idx(t0))
        i1 = nv if t1 is None else min(nv, self._idx(t1) + 1)
        m = i1 - i0
        n = max(1, int(n))
        if m <= 2 * n:
            return self.segments(t0, t1)
        k = -(-m // n)                                   # valeurs par case
        nb = -(-m // k)
        v = self.values[i0:i1]
        if nb * k > m:                                   # dernière case incomplète : on répète la dernière valeur
            v = np.concatenate([v, np.full(nb * k - m, v[-1], v.dtype)])
        v = v.reshape(nb, k)
        # codes candidats : ceux de la liste d'états (+ défaut) ; sans liste, ceux des données
        codes = np.array(sorted({s.code for s in self.states} | {self.default}), dtype=v.dtype) \
            if self.states else np.unique(v)
        if len(codes) > 64:                              # beaucoup de codes : 1 valeur par case
            mode = v[:, k // 2]
        else:
            counts = np.stack([(v == c).sum(axis=1) for c in codes])
            mode = codes[counts.argmax(axis=0)]
        cut = np.flatnonzero(np.diff(mode)) + 1
        starts = np.concatenate([[0], cut])
        ends = np.concatenate([cut, [nb]])
        f = 1.0 / self.rate
        return [(self.origin + (i0 + a * k) * f, self.origin + min(i1, i0 + b * k) * f, int(mode[a]))
                for a, b in zip(starts, ends)]


# ---------------------------------------------------------------------------
# affichage sur les signaux : ombrage (sur la voie de l'événement s'il en a une, sinon toute la
# hauteur) | bandeau en haut des voies | les deux. « all » / « channel » : anciens noms d'« ombrage ».
DISPLAY_MODES = ("shade", "band", "both", "all", "channel")


def display_style(mode) -> str:
    """Mode d'affichage ramené à shade / band / both (anciens fichiers : all, channel -> shade)."""
    return mode if mode in ("shade", "band", "both") else "shade"
_NONE = -(1 << 40)


class EventTrack(ScoringTrack):
    """Piste continue : intervalles triés par début.

    Fichier : TSV SnooPy, ou directement un .mat de détection SlipAnalysis
    (Data.Event.Deb/End/Type + Data.Settings(Type).Chan), lu sans copie. Un .mat
    n'est jamais réécrit : une piste modifiée est enregistrée en TSV (save_path)."""
    kind = "Event"

    def __init__(self, name, states=None, allow_overlap=True, display="all"):
        super().__init__(name, states)
        self.allow_overlap = allow_overlap
        self.display = display if display in DISPLAY_MODES else "all"
        self.path = ""
        self.save_path = ""                # où écrire si la source est un .mat (lecture seule)
        self.source = ""                   # fichier d'origine (import), noté dans l'en-tête
        self.meta = {}                     # autres lignes d'en-tête (import), réécrites telles quelles
        self.origin = 0.0                  # référence des temps du fichier
        self.origin_dt: datetime | None = None
        self.events: list[Event] = []
        self._ver = 0                      # incrémenté à chaque modification (caches)
        self._maxdur = 0.0
        self._arr = None

    def _changed(self):
        self._ver += 1
        self._arr = None
        self.dirty = True

    def _reindex(self):
        self.events.sort(key=lambda e: e.start)
        self._maxdur = max((e.end - e.start for e in self.events), default=0.0)
        self._ver += 1
        self._arr = None

    # --- E/S ----------------------------------------------------------------
    def load_file(self, path: str, origin: float, origin_dt: datetime | None, channels=None):
        """channels : noms des voies de l'enregistrement, dans l'ordre (numéros de
        voie des .mat SlipAnalysis, à partir de 1)."""
        self.path, self.origin, self.origin_dt = path, float(origin), origin_dt
        self.events = []
        if path.lower().endswith(".mat"):
            if os.path.isfile(path):
                from ..io.matevents import read_mat_events
                ev = read_mat_events(path, channels)
                self.events = [Event(a + self.origin, b + self.origin, int(c), "", ch) for a, b, c, ch in ev.events]
        elif os.path.isfile(path):
            meta, states, rows = read_tsv(path)
            self.source = meta.get("source", "")
            self.recording = meta.get("recording", "")
            self.meta = _extra_meta(meta)
            if meta.get("display") in DISPLAY_MODES:
                self.display = meta["display"]
            if "allow_overlap" in meta:
                self.allow_overlap = meta["allow_overlap"].strip().lower() != "false"
            if states and not self.states:
                self.states = states
            for row in rows:
                self.events.append(Event(float(row["start_s"]) + self.origin, float(row["end_s"]) + self.origin,
                                         int(row["code"]), row.get("comment", "") or "",
                                         row.get("channel", "") or ""))
        self._reindex()
        return self

    def save(self):
        if self.path.lower().endswith(".mat"):
            if not self.dirty:
                return                                       # source .mat intacte : rien à écrire
            self.path = self.save_path or os.path.splitext(self.path)[0] + ".events.tsv"
        if not self.path:
            raise ValueError(f"Piste {self.name} : pas de fichier")
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            write_header(f, self, "events")
            w = csv.writer(f, delimiter="\t")
            w.writerow(["start_s", "end_s", "code", "label", "comment", "start_time", "channel"])
            for e in self.events:
                abs_t = ""
                if self.origin_dt is not None:
                    abs_t = (self.origin_dt + timedelta(seconds=e.start - self.origin)).isoformat(timespec="milliseconds")
                w.writerow([f"{e.start - self.origin:.4f}", f"{e.end - self.origin:.4f}", e.code,
                            self.label(e.code), e.comment, abs_t, e.channel])
        os.replace(tmp, self.path)
        self.dirty = False

    # --- édition --------------------------------------------------------------
    def shift(self, dt: float):
        """Décale tous les événements de dt secondes (correction d'offset)."""
        for e in self.events:
            e.start += dt
            e.end += dt
        self._reindex()
        self.dirty = True

    def add(self, start: float, end: float, code: int, comment: str = "") -> Event:
        if end < start:
            start, end = end, start
        if not self.allow_overlap:
            self.clear_range(start, end)
        e = Event(start, end, code, comment)
        bisect.insort(self.events, e, key=lambda x: x.start)
        self._maxdur = max(self._maxdur, end - start)
        self._changed()
        return e

    def remove(self, e: Event):
        self.events.remove(e)
        self._changed()

    def clear_range(self, t0: float, t1: float):
        """Efface [t0, t1) : les événements chevauchants sont rognés ou coupés en deux."""
        out = []
        for e in self.events:
            if e.end <= t0 or e.start >= t1:
                out.append(e)
                continue
            if e.start < t0:
                out.append(Event(e.start, t0, e.code, e.comment, e.channel))
            if e.end > t1:
                out.append(Event(t1, e.end, e.code, e.comment, e.channel))
        self.events = out
        self._reindex()
        self.dirty = True

    def in_window(self, t0: float, t1: float) -> list[Event]:
        """Événements qui intersectent [t0, t1) : ne parcourt que la fenêtre
        (indispensable avec des centaines de milliers d'événements)."""
        i0 = bisect.bisect_left(self.events, t0 - self._maxdur, key=lambda x: x.start)
        i1 = bisect.bisect_left(self.events, t1, key=lambda x: x.start)
        return [e for e in self.events[i0:i1] if e.end > t0]

    def count_in(self, t0: float, t1: float) -> int:
        """Nombre (majoré) d'événements dans [t0, t1), sans les construire."""
        return bisect.bisect_left(self.events, t1, key=lambda x: x.start) - \
            bisect.bisect_left(self.events, t0 - self._maxdur, key=lambda x: x.start)

    def arrays(self):
        """(débuts, fins, codes, index de voie, noms de voies) en numpy (cache)."""
        if self._arr is None:
            n = len(self.events)
            st = np.fromiter((e.start for e in self.events), float, n)
            en = np.fromiter((e.end for e in self.events), float, n)
            co = np.fromiter((e.code for e in self.events), np.int64, n)
            chs = sorted({e.channel for e in self.events})
            idx = {c: i for i, c in enumerate(chs)}
            ci = np.fromiter((idx[e.channel] for e in self.events), np.int64, n)
            self._arr = (st, en, co, ci, chs)
        return self._arr

    def overview(self, t0: float, t1: float, n: int, channels=None, codes=None):
        """Aperçu sur ~n cases de [t0, t1] : plages [(début, fin, code)] où au moins
        un événement est présent (code le plus présent si plusieurs).
        channels : ne garder que les événements de ces voies (+ ceux sans voie)."""
        if not self.events or t1 <= t0:
            return []
        st, en, co, ci, chs = self.arrays()
        m = (en > t0) & (st < t1)
        if channels is not None:
            want = set(channels)
            keep = [i for i, c in enumerate(chs) if c == "" or want & set(c.split(","))]
            m &= np.isin(ci, keep)
        if codes is not None:
            m &= np.isin(co, list(codes))
        if not m.any():
            return []
        n = max(1, int(n))
        dt = (t1 - t0) / n
        a = np.clip(((st[m] - t0) / dt).astype(np.int64), 0, n - 1)
        b = np.clip(np.ceil((en[m] - t0) / dt - 1e-9).astype(np.int64) - 1, 0, n - 1)   # fin exclue
        b = np.maximum(a, b)
        cm = co[m]
        codes = np.unique(cm)
        cover = np.zeros((len(codes), n), np.int64)
        for k, c in enumerate(codes):
            sel = cm == c
            d = np.bincount(a[sel], minlength=n + 1)[:n + 1] - np.bincount(b[sel] + 1, minlength=n + 1)[:n + 1]
            cover[k] = np.cumsum(d[:n])
        best = np.where(cover.max(axis=0) > 0, codes[cover.argmax(axis=0)], _NONE)
        cut = np.flatnonzero(np.diff(best)) + 1
        starts = np.concatenate([[0], cut])
        ends = np.concatenate([cut, [n]])
        return [(t0 + i * dt, t0 + j * dt, int(best[i])) for i, j in zip(starts, ends) if best[i] != _NONE]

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
        self.source = ""
        self.meta = {}
        self.markers: list[Marker] = []

    def load_file(self, path: str, origin: float, origin_dt: datetime | None):
        self.path, self.origin, self.origin_dt = path, float(origin), origin_dt
        self.markers = []
        if os.path.isfile(path):
            meta, states, rows = read_tsv(path)
            self.source = meta.get("source", "")
            self.recording = meta.get("recording", "")
            self.meta = _extra_meta(meta)
            if states and not self.states:
                self.states = states
            for row in rows:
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
            write_header(f, self, "markers")
            w = csv.writer(f, delimiter="\t")
            w.writerow(["time_s", "code", "label", "comment", "time"])
            for m in self.markers:
                abs_t = ""
                if self.origin_dt is not None:
                    abs_t = (self.origin_dt + timedelta(seconds=m.time - self.origin)).isoformat(timespec="milliseconds")
                w.writerow([f"{m.time - self.origin:.6f}", m.code, self.label(m.code), m.comment, abs_t])
        os.replace(tmp, self.path)
        self.dirty = False

    def shift(self, dt: float):
        """Décale tous les marqueurs de dt secondes (correction d'offset)."""
        for m in self.markers:
            m.time += dt
        self.markers.sort(key=lambda m: m.time)
        self.dirty = True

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
# Pistes auto-descriptives : un dossier Events/ suffit à les retrouver
TRACK_EXT = {"Epoch": ".epochs.tsv", "Event": ".events.tsv", "Marker": ".markers.tsv"}


def _parse_dt(iso, tz_hours=None):
    """Date ISO ; tz_hours : fuseau imposé (même heure murale, autre fuseau)."""
    try:
        dt = datetime.fromisoformat(iso) if iso else None
    except ValueError:
        return None
    if dt is not None and tz_hours is not None:
        from datetime import timezone
        dt = dt.replace(tzinfo=timezone(timedelta(hours=float(tz_hours))))
    return dt


def load_epoch_manifest(path: str, rec_start: datetime | None, tz_hours=None) -> EpochTrack:
    meta, states, rows = read_tsv(path)
    t = EpochTrack(meta.get("name") or os.path.basename(path), states,
                   epoch=float(meta.get("epoch", 30) or 30), rate=float(meta.get("rate", 1) or 1),
                   dtype=meta.get("dtype", "int16") or "int16", default=int(float(meta.get("default", 0) or 0)))
    d = os.path.dirname(os.path.abspath(path))
    files = []
    for r in rows:
        f = (r.get("file") or "").replace("/", os.sep).replace("\\", os.sep)
        if not f:
            continue
        fp = os.path.normpath(f if os.path.isabs(f) else os.path.join(d, f))
        dt = _parse_dt(r.get("tstart"), tz_hours)
        start = (dt - rec_start).total_seconds() if dt is not None and rec_start is not None else 0.0
        files.append((fp, start, dt))
    t.load_files(files)
    dens, codes = meta.get("density", ""), meta.get("density_codes", "")
    if dens and codes:
        dp = os.path.normpath(os.path.join(d, dens.replace("/", os.sep)))
        try:
            cl = [int(c) for c in codes.split(",") if c.strip()]
            raw = np.fromfile(dp, dtype="<f4")
            if cl and len(raw) % len(cl) == 0:
                t.density, t.density_codes, t.density_path = raw.reshape(-1, len(cl)).astype(np.float32), cl, dp
        except (OSError, ValueError):
            pass
    t.path, t.source, t.meta = os.path.abspath(path), meta.get("source", ""), _extra_meta(meta)
    t.recording = meta.get("recording", "")
    return t


def load_track_file(path: str, rec_start: datetime | None, channels=None, tz_hours=None):
    """Piste SnooPy depuis son fichier (None si ce n'en est pas un)."""
    kind = file_kind(path)
    if not kind:
        return None
    path = os.path.abspath(path)
    if kind == "epochs":
        t = load_epoch_manifest(path, rec_start, tz_hours)
    else:
        head = read_header(path)
        dt = _parse_dt(head.get("tstart"), tz_hours) or rec_start
        origin = (dt - rec_start).total_seconds() if dt is not None and rec_start is not None else 0.0
        name = head.get("name") or os.path.basename(path).split(".")[0]
        if kind == "events":
            t = EventTrack(name).load_file(path, origin, dt, channels)
        else:
            t = MarkerTrack(name).load_file(path, origin, dt)
    t.link = read_header(path).get("linked", "")
    t.dirty = False
    return t


def discover_tracks(folder: str, rec_start: datetime | None, channels=None, skip=(), tz_hours=None,
                    owner: str = "") -> list:
    """Pistes SnooPy d'un dossier (Events/) appartenant à l'enregistrement `owner` (ligne
    « # recording » de leur en-tête : plusieurs .exp peuvent partager un dossier), sauf
    celles déjà chargées (`skip` : chemins). Ordre : hypnogrammes, événements, marqueurs."""
    if not owner:
        return []
    out = []
    if not folder or not os.path.isdir(folder):
        return out
    skip = {os.path.normcase(os.path.abspath(p)) for p in skip if p}
    for fn in sorted(os.listdir(folder)):
        p = os.path.join(folder, fn)
        if not fn.lower().endswith(".tsv") or not os.path.isfile(p) or os.path.normcase(os.path.abspath(p)) in skip:
            continue
        if not file_kind(p) or read_header(p).get("recording", "") != owner:
            continue                                    # piste d'un autre enregistrement
        try:
            t = load_track_file(p, rec_start, channels, tz_hours)
        except Exception as e:      # noqa: BLE001
            print(f"[pistes] {fn} : {e}")
            continue
        if t is not None:
            out.append(t)
    rank = {"Epoch": 0, "Event": 1, "Marker": 2}
    out.sort(key=lambda t: (rank.get(t.kind, 3), t.name.lower()))
    return out


def signature(t) -> tuple:
    """Réglages et états d'une piste : s'ils changent, son en-tête est réécrit."""
    st = tuple((x.code, x.label, x.key, x.color, x.description, x.category) for x in t.states)
    extra = tuple(sorted(_settings(t).items())) + tuple(sorted((getattr(t, "meta", None) or {}).items()))
    if isinstance(t, EpochTrack):
        when = tuple((f.path, f.tstart.isoformat() if f.tstart else "", f.n) for f in t.files)
    else:
        when = (t.origin_dt.isoformat() if t.origin_dt else "",)
    return (t.kind, t.name, getattr(t, "recording", ""), getattr(t, "source", ""), st, extra, when, getattr(t, "link", ""))
