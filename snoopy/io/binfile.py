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

    def add_file(self, path: str, start_sample: int) -> Segment:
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
        self.segments.append(seg)
        self.segments.sort(key=lambda s: s.start_sample)
        return seg

    def _decode(self, seg, ch, a, b, step=1):
        if self.dtype not in ("int24", "uint24"):
            return seg.data[a:b:step, ch]
        raw = np.asarray(seg.data[a:b:step, ch])       # (..., 3) uint8
        v = (raw[..., 0].astype(np.int32)
             | (raw[..., 1].astype(np.int32) << 8)
             | (raw[..., 2].astype(np.int32) << 16))
        if self.dtype == "int24":
            v = np.where(v >= 1 << 23, v - (1 << 24), v)
        return v
