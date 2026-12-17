"""Abstractions communes à tous les lecteurs.

Principe : aucun signal n'est chargé en RAM. Chaque groupe d'acquisition
(ensemble de voies partageant une fréquence d'échantillonnage et un fichier
entrelacé) expose une lecture par fenêtre d'échantillons, adossée à un
``np.memmap``. C'est l'OS qui gère le cache disque.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import numpy as np


@dataclass
class Channel:
    """Une voie affichable.

    Conversion : physique = brut * scale + offset
    """
    name: str
    group: "Group"
    index: int                 # index de la voie dans le groupe (colonne)
    unit: str = ""
    scale: float = 1.0
    offset: float = 0.0
    enabled: bool = True

    @property
    def fs(self) -> float:
        return self.group.fs

    @property
    def n_samples(self) -> int:
        return self.group.n_samples

    def read(self, s0: int, s1: int, step: int = 1) -> np.ndarray:
        """Échantillons [s0, s1) en unités physiques (float32, NaN hors données)."""
        raw = self.group.read_raw(self.index, s0, s1, step)
        out = raw.astype(np.float32)
        out *= np.float32(self.scale)
        out += np.float32(self.offset)
        return out

    def read_time(self, t0: float, t1: float) -> tuple[int, np.ndarray]:
        """Lecture entre deux temps (s, relatifs au début de l'enregistrement).
        Renvoie (indice du premier échantillon, données)."""
        s0 = int(np.floor(t0 * self.fs))
        s1 = int(np.ceil(t1 * self.fs))
        return s0, self.read(s0, s1)


@dataclass
class Segment:
    """Un fichier (ou un morceau de fichier) placé sur la ligne de temps du groupe."""
    path: str
    start_sample: int          # position du 1er échantillon dans le groupe
    n_samples: int
    data: np.ndarray = field(repr=False, default=None)  # memmap (n_samples, n_chan[, 3])
    tstart: datetime | None = None   # heure d'ORIGINE du fichier (TStart), jamais modifiée par un recalage
    shift: float = 0.0               # recalage propre au fichier (s), en plus de celui du groupe
    # fichier de temps (TimeFile) : instant de chaque échantillon STOCKÉ, en s écoulées depuis TStart
    # (float64). Le groupe expose alors une grille régulière virtuelle à sa fréquence, calculée à la
    # lecture (interpolation de la seule portion lue) ; les valeurs du .bin ne sont jamais modifiées.
    times: np.ndarray = field(repr=False, default=None)
    time_path: str = ""
    n_raw: int = 0                   # échantillons stockés (avec fichier de temps)


class Group:
    """Groupe d'acquisition : voies entrelacées à une même fréquence.

    Les sous-classes doivent remplir ``segments`` et implémenter
    ``_decode`` si le stockage n'est pas un type numpy natif.
    """

    def __init__(self, name: str, fs: float, n_chan: int, dtype: str):
        self.name = name
        self.fs = float(fs)
        self.n_chan = n_chan
        self.dtype = dtype
        self.segments: list[Segment] = []
        self.channels: list[Channel] = []
        self.shift = 0.0                     # recalage du groupe (s) ; 0 = position d'origine
        self.locked = True                   # verrouillé : non déplaçable dans le navigateur
        # correction de dérive (voir snoopy.core.timesync) : durée corrigée = scale × durée d'origine,
        # donc fs = fs_nominal / scale ; anchor : heure d'origine qui ne bouge pas avec l'échelle ;
        # scale_gaps : les intervalles entre fichiers sont aussi corrigés (sinon seuls les fichiers
        # s'étirent, chacun depuis son heure de début)
        self.fs_nominal = float(fs)
        self.scale = 1.0
        self.anchor = None
        self.scale_gaps = True
        self.link = ""                       # groupes de même lien : recalés ensemble (même enregistreur)

    # --- géométrie -------------------------------------------------------
    @property
    def n_samples(self) -> int:
        if not self.segments:
            return 0
        return max(s.start_sample + s.n_samples for s in self.segments)

    @property
    def duration(self) -> float:
        return self.n_samples / self.fs

    def overlaps(self) -> list[tuple[float, float]]:
        """Intervalles (s) où deux fichiers du groupe se superposent."""
        out, end = [], None
        for s in sorted(self.segments, key=lambda s: s.start_sample):
            a, b = s.start_sample, s.start_sample + s.n_samples
            if end is not None and a < end:
                out.append((a / self.fs, min(b, end) / self.fs))
            end = b if end is None else max(end, b)
        return out

    @property
    def raw_dtype(self) -> np.dtype:
        """Type numpy renvoyé par read_raw (avant conversion physique)."""
        return np.dtype(self.dtype) if self.dtype not in ("int24", "uint24") else np.dtype(np.int32)

    # --- lecture ---------------------------------------------------------
    def _decode(self, seg: Segment, ch, a: int, b: int, step: int = 1) -> np.ndarray:
        """Extrait les échantillons [a, b) (pas `step`) locaux au segment, voie(s) ch."""
        return seg.data[a:b:step, ch]

    def read_raw(self, ch, s0: int, s1: int, step: int = 1) -> np.ndarray:
        """Valeurs brutes s0, s0+step, ... < s1 pour une voie (int) ou plusieurs (liste).

        Les trous (avant/après/entre fichiers) sont remplis par NaN (retour en
        float64 dans ce cas) ; sinon on renvoie le type brut.
        """
        n = max(0, -(-(s1 - s0) // step))
        multi = not np.isscalar(ch)
        shape = (n, len(ch)) if multi else (n,)
        pieces = []
        covered = 0
        for seg in self.segments:
            a = max(s0, seg.start_sample)
            a = s0 + -(-(a - s0) // step) * step          # aligne sur la grille du pas
            b = min(s1, seg.start_sample + seg.n_samples)
            if a < b:
                arr = self._decode(seg, ch, a - seg.start_sample, b - seg.start_sample, step)
                pieces.append(((a - s0) // step, arr))
                covered += len(arr)
        if covered == n and len(pieces) == 1:
            return np.asarray(pieces[0][1])
        out = np.full(shape, np.nan, dtype=np.float64)
        for pos, arr in pieces:
            out[pos:pos + len(arr)] = arr
        return out


class Recording:
    """Un enregistrement = plusieurs groupes + métadonnées."""

    def __init__(self, path: str, start: datetime | None = None):
        self.path = path
        self.start = start
        self.groups: list[Group] = []
        self.tracks = []           # pistes de scorage (EpochTrack / EventTrack)
        self.videos = []           # liste de VideoInfo
        self.gps = []              # traces GPS (io.gps.GpsTrack)
        self.gps_problems = []     # traces illisibles ou introuvables (signalées à l'ouverture)
        self.annotations = []      # liste de (onset_s, duration_s, texte)
        self.meta: dict = {}

    @property
    def channels(self) -> list[Channel]:
        return [c for g in self.groups for c in g.channels]

    @property
    def duration(self) -> float:
        return max((g.duration for g in self.groups), default=0.0)

    def channel(self, name: str) -> Channel:
        for c in self.channels:
            if c.name == name:
                return c
        raise KeyError(name)

    def summary(self) -> str:
        lines = [f"{self.path}", f"  début : {self.start}  durée : {self.duration/3600:.2f} h"]
        for g in self.groups:
            lines.append(f"  [{g.name}] {g.fs:g} Hz, {g.dtype}, {len(g.channels)} voies, "
                         f"{len(g.segments)} fichier(s), {g.duration/3600:.2f} h")
            lines.append("     " + ", ".join(c.name for c in g.channels))
        for t in self.tracks:
            extra = {"Epoch": lambda: f"époque {t.epoch:g} s, {t.rate:g} Hz, {len(t.spans)} plage(s)",
                     "Event": lambda: f"{len(t.events)} intervalle(s)",
                     "Marker": lambda: f"{len(t.markers)} marqueur(s)"}[t.kind]()
            lines.append(f"  <piste {t.kind}> {t.name} : {extra}, états "
                         + ", ".join(f"{s.code}={s.label}" for s in t.states))
        return "\n".join(lines)
