"""Pistes de scorage.

On peut avoir autant de pistes que l'on veut, chacune avec sa propre liste
d'états (codes, labels, touches, couleurs) :

* EpochTrack — discrète, scorée par époques de `epoch` secondes (hypnogramme,
  comportement...) : en mémoire, un tableau de codes à `rate` valeurs/s (1 Hz par
  défaut) ; sur disque, un TSV d'une ligne par ÉPISODE (.epochs.tsv, époques
  consécutives de même état réunies). Les époques suivent une grille ancrée à
  minuit (cf. CreateEmptyHypno.m) : les grilles de tous les jours coïncident.
  Les anciens binaires (.H) sont lus, jamais réécrits.

* EventTrack — continue : liste d'intervalles [début, fin) avec un code et un
  commentaire. Stockée en TSV lisible (start_s, end_s, code, label, comment,
  start_time), temps relatifs au TStart du fichier.

Les temps de l'API sont en secondes relatives au début de l'enregistrement.
"""
from __future__ import annotations

import bisect
import csv
import io
import math
import os
import shutil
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
#
# Pistes d'états : « PySleep epochs 2 », start_s / end_s / code / label / start_time, une ligne par
# épisode ; l'état par défaut (non scoré) est écrit aussi : une plage SANS ligne n'est pas couverte
# (pas d'enregistrement). Probabilités des états (option) : « PySleep density 1 », fichier
# .density.tsv cité par « # density » : start_s puis une colonne par état.
# « PySleep epochs 1 » (une ligne par binaire .H) reste lu : voir load_epoch_manifest.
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
# (dtype, density_codes : « epochs 1 » seulement)
SETTING_KEYS = ("display", "allow_overlap", "epoch", "rate", "dtype", "default", "density", "density_codes")
HEADER_KEYS = ("name", "recording", "source", "linked", "tstart") + SETTING_KEYS


def _settings(track) -> dict:
    if isinstance(track, EventTrack):
        return {"display": track.display, "allow_overlap": "true" if track.allow_overlap else "false"}
    if isinstance(track, EpochTrack):
        out = {"epoch": f"{track.epoch:.12g}", "rate": f"{track.rate:.12g}", "default": str(track.default)}
        if track.density is not None and track.path:
            out["density"] = os.path.basename(track.density_path)
        return out
    return {}


def write_header(f, track, what, version=1):
    f.write(f"# {FORMAT_TAG} {what} {version}\n")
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
        self.link = ""           # source suivie (« group:<nom> », « camera:<nom> », « gps:<nom> ») ; "" : ne bouge pas (follow.py)

    def state(self, code: int) -> State | None:
        return next((s for s in self.states if s.code == code), None)

    def label(self, code: int) -> str:
        s = self.state(code)
        return s.label if s else str(code)


# ---------------------------------------------------------------------------
def _num(x) -> float:
    """Nombre d'un TSV ; virgule décimale acceptée (fichier réenregistré par un tableur)."""
    return float(str(x).strip().replace(",", "."))


def _secs(x) -> str:
    """Secondes à la µs, sans zéros inutiles."""
    return f"{x:.6f}".rstrip("0").rstrip(".")


@dataclass
class Span:
    """Plage couverte d'une piste d'états (un fichier de signaux, ou plusieurs qui se suivent)."""
    start: int                     # index (dans values) de sa 1re valeur
    n: int                         # nb de valeurs


class EpochTrack(ScoringTrack):
    """Piste discrète, valeurs en RAM (24 h à 1 Hz = 170 ko).

    rate  : valeurs/s (1 Hz par défaut) ; epoch : durée d'époque de scorage (s), multiple de 1/rate.
    spans : plages couvertes ; hors d'elles (pas d'enregistrement), `values` vaut `default`.
    """
    kind = "Epoch"

    def __init__(self, name, states=None, epoch=30.0, rate=1.0, dtype="int16", default=0):
        super().__init__(name, states)
        self.epoch = float(epoch)
        self.rate = float(rate)
        n = round(1 / self.rate) if self.rate > 0 else 0
        if n and abs(1 / self.rate - n) < 1e-5 * n:            # 1/30 arrondi par une ancienne version (0.0333333)
            self.rate = 1 / n
        if abs(self.epoch * self.rate - round(self.epoch * self.rate)) > 1e-6:
            raise ValueError(f"Piste {name} : l'époque ({epoch} s) doit être un multiple de 1/rate ({1 / rate:g} s)")
        self.dtype = dtype                   # en mémoire ; anciens .H : type du fichier
        self.default = int(default)
        self.origin = 0.0                    # s (rel. enregistrement) de values[0]
        self.origin_dt: datetime | None = None
        self.spans: list[Span] = []
        self.values = np.zeros(0, dtype=dtype)
        self.path = ""                       # .epochs.tsv (Events/)
        self.legacy: list[str] = []          # anciens .H lus (jamais réécrits) ; vide une fois enregistré en TSV
        self.missing: list[str] = []         # ceux qui sont introuvables
        self.problems: list[str] = []        # lecture incomplète (fichier manquant…)
        self.source = ""
        self.meta = {}
        # probabilités des états (hypnodensité, option), alignées sur values (même origine, même
        # fréquence) : float32 (n, nb d'états), codes des états dans density_codes ; <piste>.density.tsv
        self.density = None
        self.density_codes: list[int] = []
        self._density_saved = None           # (tableau, clé) déjà sur le disque : réécrit seulement s'il change

    @property
    def density_path(self) -> str:
        """Fichier des probabilités, à côté de la piste."""
        base = self.path[:-len(".epochs.tsv")] if self.path.endswith(".epochs.tsv") else os.path.splitext(self.path)[0]
        return base + ".density.tsv" if base else ""

    # --- E/S ----------------------------------------------------------------
    def load_files(self, files: list[tuple[str, float, datetime | None]], lengths=None):
        """Anciens binaires (.H). files : [(chemin, début en s rel. enregistrement, TStart absolu)] ;
        lengths : {chemin: nombre de valeurs attendu} (plage d'un fichier introuvable)."""
        files = sorted(files, key=lambda f: f[1])
        if not files:
            return self
        self.origin, self.origin_dt = files[0][1], files[0][2]
        dt_ = np.dtype(self.dtype).newbyteorder("<")
        chunks = []
        for path, start, _dt in files:
            self.legacy.append(path)
            if os.path.isfile(path):
                v = np.fromfile(path, dtype=dt_).astype(self.dtype)
            else:
                self.missing.append(path)
                v = np.full((lengths or {}).get(path, 0), self.default, self.dtype)
            chunks.append((int(round((start - self.origin) * self.rate)), v))
        self.values = np.full(max(i + len(v) for i, v in chunks), self.default, dtype=self.dtype)
        for i, v in chunks:
            self.values[i:i + len(v)] = v
        self._set_spans([(i, len(v)) for i, v in chunks])
        return self

    def covered(self) -> np.ndarray:
        """Valeurs situées dans une plage couverte (booléens, alignés sur values)."""
        m = np.zeros(len(self.values), bool)
        for s in self.spans:
            m[s.start:s.start + s.n] = True
        return m

    def set_covered(self, mask):
        """Plages couvertes, d'après un booléen par valeur."""
        d = np.diff(np.concatenate([[0], np.asarray(mask, np.int8), [0]]))
        self.spans = [Span(int(a), int(b - a)) for a, b in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1))]

    def _set_spans(self, pieces):
        self.spans = [Span(int(i), int(n)) for i, n in pieces if n > 0]
        self.set_covered(self.covered())                  # triées, jointives réunies

    def add_span(self, rec_start: datetime, span_start: datetime, span_end: datetime) -> int:
        """Couvre [span_start, span_end) (ex. un .bin), valeur par défaut : début aligné sur le
        premier multiple de l'époque, fin tronquée à l'époque complète précédente (comme
        CreateEmptyHypno.m). Renvoie le nombre de valeurs de la plage."""
        hs = aligned_start(span_start, self.epoch)
        n_ep = math.floor(round((span_end - hs).total_seconds() / self.epoch, 9))
        n = max(0, int(round(n_ep * self.epoch * self.rate)))
        start_s = (hs - rec_start).total_seconds()
        if not len(self.values):
            self.origin, self.origin_dt = start_s, hs
        if n == 0:
            return 0
        i = int(round((start_s - self.origin) * self.rate))
        if i < 0:                                   # avant l'origine : on décale tout
            self.values = np.concatenate([np.full(-i, self.default, self.dtype), self.values])
            self.spans = [Span(s.start - i, s.n) for s in self.spans]
            self.origin, self.origin_dt, i = start_s, hs, 0
        self._grow(i + n)
        self._set_spans([(s.start, s.n) for s in self.spans] + [(i, n)])
        self.dirty = True
        return n

    def cover(self, ranges) -> None:
        """Couvre aussi les époques entières (de la grille de la piste) de `ranges` [(début, fin) en s
        depuis le début de l'enregistrement] : fichier écrit à la main ou par un script, sans les
        époques non scorées. Rien si d'anciens .H sont introuvables."""
        if self.missing:
            return
        step = int(round(self.epoch * self.rate))
        cells = [(math.ceil(round((a - self.origin) / self.epoch, 6)) * step,
                  math.floor(round((b - self.origin) / self.epoch, 6)) * step) for a, b in ranges]
        m, cells = self.covered(), [(i, j) for i, j in cells if j > i]
        if all(i >= 0 and j <= len(m) and m[i:j].all() for i, j in cells):
            return
        lo = min(0, min(i for i, _j in cells))
        if lo:
            self.values = np.concatenate([np.full(-lo, self.default, self.dtype), self.values])
            if self.density is not None:
                self.density = np.concatenate([np.zeros((-lo, self.density.shape[1]), np.float32), self.density])
            self.origin += lo / self.rate
            self.origin_dt = self.origin_dt and self.origin_dt + timedelta(seconds=lo / self.rate)
        self._grow(max(j for _i, j in cells) - lo)
        self._set_spans([(s.start - lo, s.n) for s in self.spans] + [(i - lo, j - i) for i, j in cells])
        self.dirty = True

    def _grow(self, n):
        if n > len(self.values):
            self.values = np.concatenate([self.values, np.full(n - len(self.values), self.default, self.dtype)])

    def ensure_covers(self, rec_duration: float):
        """Étend la piste (valeur par défaut) jusqu'à la dernière époque complète
        de l'enregistrement ; la dernière plage absorbe l'extension. Rien si d'anciens .H sont
        introuvables : la piste ne doit pas être réécrite (vide) sans modification."""
        if not self.spans or self.missing:
            return
        n_ep = int(np.floor(round((rec_duration - self.origin) / self.epoch, 9)))
        need = int(round(n_ep * self.epoch * self.rate))
        if need > len(self.values):
            self._grow(need)
            self.spans[-1].n = need - self.spans[-1].start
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

    def bouts(self) -> list[tuple[int, int, int]]:
        """Épisodes des plages couvertes : [(index de début, index de fin, code)]."""
        n = len(self.values)
        if not n:
            return []
        v, cov = self.values.astype(np.int64), self.covered()
        cut = np.flatnonzero((np.diff(v) != 0) | (np.diff(cov.astype(np.int8)) != 0)) + 1
        a = np.concatenate([[0], cut])
        b = np.concatenate([cut, [n]])
        k = cov[a]
        return list(zip(a[k].tolist(), b[k].tolist(), v[a[k]].tolist()))

    def save(self):
        """Écrit <piste>.epochs.tsv (une ligne par épisode) et, s'il a changé, .density.tsv. Une piste
        lue dans l'ancien format (.H) : son ancien .epochs.tsv est gardé (.v1.bak), les .H restent."""
        if not self.path:
            raise ValueError(f"Piste {self.name} : pas de fichier")
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        if self.density is not None:
            self._save_density()
        tmp = self.path + ".tmp"
        with open(tmp, "w", newline="", encoding="utf-8") as fh:
            write_header(fh, self, "epochs", 2)
            w = csv.writer(fh, delimiter="\t")
            w.writerow(["start_s", "end_s", "code", "label", "start_time"])
            labels, r = {s.code: s.label for s in reversed(self.states)}, self.rate
            for a, b, c in self.bouts():
                abs_t = "" if self.origin_dt is None else \
                    (self.origin_dt + timedelta(seconds=a / r)).isoformat(timespec="milliseconds")
                w.writerow([_secs(a / r), _secs(b / r), c, labels.get(c, c), abs_t])
        if self.legacy and file_kind(self.path) == "epochs" and not os.path.exists(self.path + ".v1.bak"):
            shutil.copy2(self.path, self.path + ".v1.bak")
        os.replace(tmp, self.path)
        self.legacy, self.missing = [], []
        self.dirty = False

    def _density_key(self):
        return (os.path.normcase(os.path.abspath(self.density_path)),
                self.origin_dt.isoformat(timespec="milliseconds") if self.origin_dt else "",
                tuple(self.density_codes), tuple(_flat(self.label(c)) for c in self.density_codes))

    def _save_density(self):
        """<piste>.density.tsv : une ligne par valeur, 3 décimales ; instants sans probabilité omis."""
        path, key, d = self.density_path, self._density_key(), self.density
        old = self._density_saved
        if old is not None and old[0] is d and old[1] == key and os.path.isfile(path):
            return
        tmp = path + ".tmp"
        rows = np.flatnonzero(d.any(axis=1))
        with open(tmp, "w", newline="", encoding="utf-8") as fh:
            fh.write(f"# {FORMAT_TAG} density 1\n# name\t{_flat(self.name)}\n")
            if key[1]:
                fh.write(f"# tstart\t{key[1]}\n")
            fh.write(f"# rate\t{self.rate:.12g}\n# codes\t" + "\t".join(map(str, self.density_codes)) + "\n")
            fh.write("\t".join(("start_s",) + key[3]) + "\n")
            line = "%.10g" + "\t%.3f" * d.shape[1] + "\n"
            for i in range(0, len(rows), 20000):
                k = rows[i:i + 20000]
                fh.write(line * len(k) % tuple(np.column_stack([k / self.rate, d[k]]).ravel().tolist()))
        os.replace(tmp, path)
        self._density_saved = (d, key)

    def _load_density(self, path, tz_hours=None):
        """Lit .density.tsv ; chaque ligne est placée à son heure sur la grille de la piste."""
        meta, cols, skip = {}, [], 0
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                skip += 1
                parts = line.rstrip("\r\n").split("\t")
                if not line.startswith("#"):
                    cols = parts[1:]
                    break
                meta[parts[0][1:].strip()] = parts[1:]
            text = fh.read()
        if "," in text[:2000]:                             # réenregistré par un tableur français
            text = text.replace(",", ".")
        if meta.get("codes"):
            codes = [int(c) for c in meta["codes"] if c.strip()]
        else:                                              # fichier écrit ailleurs : états par leur nom
            by = {s.label: s.code for s in self.states}
            codes = [by[c] for c in cols]
        out = np.zeros((len(self.values), len(codes)), np.float32)
        if text.strip():
            d = np.loadtxt(io.StringIO(text), delimiter="\t", ndmin=2)
            if d.shape[1] != len(codes) + 1:
                raise ValueError(f"{os.path.basename(path)} : {d.shape[1] - 1} colonnes pour {len(codes)} états")
            dt = _parse_dt((meta.get("tstart") or [""])[0], tz_hours)
            off = (dt - self.origin_dt).total_seconds() if dt is not None and self.origin_dt is not None else 0.0
            i = np.rint((d[:, 0] + off) * self.rate).astype(np.int64)
            ok = (i >= 0) & (i < len(out))
            out[i[ok]] = d[ok, 1:]
        self.density, self.density_codes = out, codes
        key = (os.path.normcase(os.path.abspath(path)), (meta.get("tstart") or [""])[0], tuple(codes), tuple(cols))
        self._density_saved = (out, key)

    def shift(self, dt: float):
        """Décale toute la piste de dt secondes (suit un groupe d'acquisition recalé)."""
        self.origin += dt
        if self.origin_dt is not None:
            self.origin_dt += timedelta(seconds=dt)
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
        for s in self.spans or [Span(0, len(self.values))]:      # rien entre deux enregistrements
            a, b = max(i0, s.start), min(i1, s.start + s.n)
            if b > a:
                self.values[a:b] = code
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
    """Piste d'états depuis son .epochs.tsv (épisodes, ou ancien format : liste de .H)."""
    meta, states, rows = read_tsv(path)
    t = EpochTrack(meta.get("name") or os.path.basename(path), states,
                   epoch=_num(meta.get("epoch") or 30), rate=_num(meta.get("rate") or 1),
                   dtype=meta.get("dtype") or "int16", default=int(_num(meta.get("default") or 0)))
    d = os.path.dirname(os.path.abspath(path))
    old = rows and "file" in rows[0] or not rows and "dtype" in meta
    if old:
        _load_h_files(t, rows, d, rec_start, tz_hours)
    else:
        _load_bouts(t, rows, path, _parse_dt(meta.get("tstart"), tz_hours), rec_start)
    t.path, t.source, t.meta = os.path.abspath(path), meta.get("source", ""), _extra_meta(meta)
    t.recording = meta.get("recording", "")
    dens = meta.get("density", "")
    if dens:
        dp = os.path.normpath(os.path.join(d, dens.replace("/", os.sep)))
        try:
            if meta.get("density_codes"):                  # ancien binaire float32
                cl = [int(c) for c in meta["density_codes"].split(",") if c.strip()]
                raw = np.fromfile(dp, dtype="<f4")
                if cl and len(raw) % len(cl) == 0:
                    t.set_density(raw.reshape(-1, len(cl)), cl, rec_offset=t.origin)
                    t.dirty = False
            else:
                t._load_density(dp, tz_hours)
        except (OSError, ValueError, KeyError) as e:       # la piste reste utilisable sans elles
            t.problems.append(f"{os.path.basename(dp)} : {e}")
    return t


def _load_bouts(t, rows, path, dt, rec_start):
    """Épisodes -> tableau de codes. Ordre des lignes libre ; si deux se recouvrent, la dernière l'emporte."""
    t.origin_dt = dt or rec_start
    t.origin = (dt - rec_start).total_seconds() if dt is not None and rec_start is not None else 0.0
    by = {s.label: s.code for s in reversed(t.states)}
    out = []
    for k, r in enumerate(rows, 1):
        try:
            a, b = (int(round(_num(r[x]) * t.rate)) for x in ("start_s", "end_s"))
            code = (r.get("code") or "").strip()
            out.append((a, b, int(_num(code)) if code else by[(r.get("label") or "").strip()]))
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"{os.path.basename(path)} : ligne de données {k} illisible : "
                             + " | ".join(str(x) for x in r.values())) from None
    out = [x for x in out if x[1] > x[0]]
    if not out:
        return
    lo, hi = min(0, min(x[0] for x in out)), max(x[1] for x in out)
    if (hi - lo) / t.rate > 10 * 366 * 86400:              # ex. secondes Unix au lieu de secondes depuis tstart
        raise ValueError(f"{os.path.basename(path)} : temps hors limites (secondes depuis « tstart » attendues)")
    codes = [x[2] for x in out] + [t.default]
    if min(codes) < -32768 or max(codes) > 32767:
        t.dtype = "int32"
    if lo < 0:                                             # épisode avant tstart
        t.origin += lo / t.rate
        t.origin_dt = t.origin_dt and t.origin_dt + timedelta(seconds=lo / t.rate)
    t.values = np.full(hi - lo, t.default, t.dtype)
    for a, b, c in out:
        t.values[a - lo:b - lo] = c
    t._set_spans([(a - lo, b - a) for a, b, _c in out])


def _load_h_files(t, rows, d, rec_start, tz_hours):
    """Ancien .epochs.tsv (« epochs 1 ») : un binaire .H par ligne (file, tstart, n)."""
    files, lengths = [], {}
    for r in rows:
        f = (r.get("file") or "").replace("/", os.sep).replace("\\", os.sep)
        if not f:
            continue
        fp = os.path.normpath(f if os.path.isabs(f) else os.path.join(d, f))
        dt = _parse_dt(r.get("tstart"), tz_hours)
        start = (dt - rec_start).total_seconds() if dt is not None and rec_start is not None else 0.0
        files.append((fp, start, dt))
        lengths[fp] = int(r.get("n") or 0)
    t.load_files(files, lengths)
    if t.missing:
        t.problems.append("fichiers .H introuvables : " + ", ".join(map(os.path.basename, t.missing)))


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
                    owner: str = "", problems: list | None = None) -> list:
    """Pistes SnooPy d'un dossier (Events/) appartenant à l'enregistrement `owner` (ligne
    « # recording » de leur en-tête : plusieurs .exp peuvent partager un dossier), sauf
    celles déjà chargées (`skip` : chemins). problems : reçoit un texte par piste illisible ou
    dont un fichier manque. Ordre : hypnogrammes, événements, marqueurs."""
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
            if problems is not None:
                problems.append(str(e) if fn in str(e) else f"{fn} : {e}")
            continue
        if t is not None:
            out.append(t)
            if problems is not None and t.kind == "Epoch":
                problems.extend(f"{fn} : {p}" for p in t.problems)
    rank = {"Epoch": 0, "Event": 1, "Marker": 2}
    out.sort(key=lambda t: (rank.get(t.kind, 3), t.name.lower()))
    return out


def signature(t) -> tuple:
    """Réglages et états d'une piste : s'ils changent, son en-tête est réécrit."""
    st = tuple((x.code, x.label, x.key, x.color, x.description, x.category) for x in t.states)
    extra = tuple(sorted(_settings(t).items())) + tuple(sorted((getattr(t, "meta", None) or {}).items()))
    when = (t.origin_dt.isoformat() if t.origin_dt else "",)
    if isinstance(t, EpochTrack):
        when += tuple((x.start, x.n) for x in t.spans)
    return (t.kind, t.name, getattr(t, "recording", ""), getattr(t, "source", ""), st, extra, when, getattr(t, "link", ""))
