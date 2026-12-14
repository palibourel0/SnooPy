"""Fichiers .bin entrelacés sans en-tête (format SlipAnalysis / Phynitty).

Disposition : [s0c0 s0c1 ... s0cN-1 s1c0 ...], little-endian.
Types supportés : int16, uint16, int24, uint24, int32, uint32, float32.
"""
from __future__ import annotations

import os
import numpy as np

from .base import Group, Segment

BYTES = {"int16": 2, "uint16": 2, "int24": 3, "uint24": 3,
         "int32": 4, "uint32": 4, "float32": 4}

# alias rencontrés dans les fichiers .exp / le code MATLAB
ALIASES = {"bit24": "int24", "ubit24": "uint24", "bit16": "int16", "ubit16": "uint16",
           "bit32": "int32", "ubit32": "uint32", "single": "float32"}


def normalize_dtype(t: str) -> str:
    t = (t or "uint16").strip().lower()
    t = ALIASES.get(t, t)
    if t not in BYTES:
        raise ValueError(f"Type d'acquisition non supporté : {t}")
    return t


def adc_bits(dtype: str) -> int:
    return 8 * BYTES[dtype] if dtype != "float32" else 0


class BinGroup(Group):
    """Groupe adossé à un ou plusieurs .bin (memmap)."""

    def __init__(self, name, fs, n_chan, dtype, header_offset=0):
        super().__init__(name, fs, n_chan, normalize_dtype(dtype))
        self.header_offset = int(header_offset)

    def add_file(self, path: str, start_sample: int, time_path: str = "") -> Segment:
        nb = BYTES[self.dtype]
        frame = nb * self.n_chan
        size = os.path.getsize(path) - self.header_offset
        n = max(0, size // frame)
        if n == 0:
            seg = Segment(path, start_sample, 0, None)
        else:
            if self.dtype in ("int24", "uint24"):
                mm = np.memmap(path, dtype=np.uint8, mode="r", offset=self.header_offset,
                               shape=(n, self.n_chan, 3))
            else:
                mm = np.memmap(path, dtype=np.dtype(self.dtype).newbyteorder("<"), mode="r",
                               offset=self.header_offset, shape=(n, self.n_chan))
            seg = Segment(path, start_sample, n, mm)
        if time_path and n:
            attach_times(self, seg, time_path)
        self.segments.append(seg)
        self.segments.sort(key=lambda s: s.start_sample)
        return seg

    def _decode(self, seg, ch, a, b, step=1):
        if seg.times is not None:
            return self._decode_timed(seg, ch, a, b, step)
        return self._decode_stored(seg, ch, a, b, step)

    def _decode_stored(self, seg, ch, a, b, step=1, index=None):
        """Échantillons stockés [a, b) (pas step), ou aux indices `index`."""
        sel = index if index is not None else slice(a, b, step)
        if self.dtype not in ("int24", "uint24"):
            return seg.data[sel, ch]
        raw = np.asarray(seg.data[sel, ch])       # (..., 3) uint8
        v = (raw[..., 0].astype(np.int32)
             | (raw[..., 1].astype(np.int32) << 8)
             | (raw[..., 2].astype(np.int32) << 16))
        if self.dtype == "int24":
            v = np.where(v >= 1 << 23, v - (1 << 24), v)
        return v


    def _decode_timed(self, seg, ch, a, b, step=1):
        """Grille régulière virtuelle (fichier de temps) : échantillon i à i / fs_nominal s du début du
        fichier ; pas 1 : interpolation linéaire entre les échantillons stockés voisins (seule la
        portion utile est lue) ; pas > 1 (vue réduite) : échantillon stocké le plus proche."""
        idx = np.arange(a, b, step)
        if not len(idx):
            return self._decode_stored(seg, ch, 0, 0).astype(np.float64)
        g = idx / getattr(self, "fs_nominal", self.fs)
        t = seg.times
        if step > 1:
            j = np.clip(np.searchsorted(t, g), 1, seg.n_raw - 1)
            j = j - (np.abs(t[j - 1] - g) <= np.abs(t[j] - g))
            return np.asarray(self._decode_stored(seg, ch, 0, 0, index=j), np.float64)
        j0 = max(0, int(np.searchsorted(t, g[0], "right")) - 1)
        j1 = min(seg.n_raw, int(np.searchsorted(t, g[-1], "left")) + 1)
        tt = np.asarray(t[j0:j1])
        raw = np.asarray(self._decode_stored(seg, ch, j0, j1), np.float64)
        if raw.ndim == 1:
            return np.interp(g, tt, raw)
        out = np.empty((len(g), raw.shape[1]), np.float64)
        for k in range(raw.shape[1]):
            out[:, k] = np.interp(g, tt, raw[:, k])
        return out


def attach_times(group, seg, time_path: str):
    """Associe un fichier de temps (float64, s écoulées depuis TStart, une valeur par échantillon
    stocké, croissantes) à un segment : sa longueur devient celle de la grille virtuelle."""
    t = np.memmap(time_path, dtype="<f8", mode="r")
    if len(t) != seg.n_samples:
        raise ValueError(f"{os.path.basename(time_path)} : {len(t)} instants pour {seg.n_samples} échantillons")
    seg.times, seg.time_path, seg.n_raw = t, time_path, seg.n_samples
    fs = getattr(group, "fs_nominal", group.fs)
    seg.n_samples = int(np.floor(float(t[-1]) * fs + 1e-9)) + 1
