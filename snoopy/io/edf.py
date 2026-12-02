"""Lecteur EDF / EDF+ (continu) par memmap, multi-fréquences.

Les voies sont regroupées par fréquence d'échantillonnage : un groupe EDF
partage le même memmap (n_records, record_len) et chaque voie y occupe une
tranche de colonnes.
"""
from __future__ import annotations

import os
import re
from datetime import datetime
import numpy as np

from .base import Channel, Group, Recording, Segment


class EdfGroup(Group):
    def __init__(self, name, fs, mm, offsets, n_per_rec):
        super().__init__(name, fs, len(offsets), "int16")
        self.mm = mm                    # (n_records, record_len) int16
        self.offsets = offsets          # position de chaque voie dans un record
        self.n_per_rec = n_per_rec      # échantillons par record pour ce groupe
        n = mm.shape[0] * n_per_rec
        self.segments = [Segment("", 0, n, None)]

    def _one(self, col, a, b, step):
        n = self.n_per_rec
        o = self.offsets[col]
        ra, rb = a // n, (b - 1) // n + 1
        block = self.mm[ra:rb, o:o + n].reshape(-1)
        return block[a - ra * n: b - ra * n: step]

    def _decode(self, seg, ch, a, b, step=1):
        if np.isscalar(ch):
            return self._one(int(ch), a, b, step)
        return np.stack([self._one(int(c), a, b, step) for c in ch], axis=1)


def _parse_start(date: str, time: str) -> datetime | None:
    try:
        d, m, y = (int(x) for x in date.split("."))
        hh, mi, ss = (int(x) for x in time.split("."))
        y += 1900 if y >= 85 else 2000
        return datetime(y, m, d, hh, mi, ss).astimezone()   # EDF = heure locale
    except Exception:
        return None


def _parse_tal(raw: bytes):
    """Annotations EDF+ : liste (onset, durée, texte), hors TAL de chronométrage."""
    out = []
    for tal in raw.split(b"\x00"):
        if not tal or tal[:1] not in (b"+", b"-"):
            continue
        parts = tal.split(b"\x14")
        head = parts[0].split(b"\x15")
        try:
            onset = float(head[0])
            dur = float(head[1]) if len(head) > 1 and head[1] else 0.0
        except ValueError:
            continue
        for txt in parts[1:]:
            if txt:
                out.append((onset, dur, txt.decode("utf-8", "replace")))
    return out


def load_edf(path: str, read_annotations: bool = True) -> Recording:
    path = os.path.abspath(path)
    with open(path, "rb") as f:
        h = f.read(256).decode("latin1")
        ns = int(h[252:256])
        ext = f.read(256 * ns).decode("latin1")
    hdr_bytes = int(h[184:192])
    reserved = h[192:236].strip()
    n_rec = int(h[236:244])
    rec_dur = float(h[244:252])
    pos, d = 0, {}
    for nm, w in [("label", 16), ("trans", 80), ("dim", 8), ("pmin", 8), ("pmax", 8),
                  ("dmin", 8), ("dmax", 8), ("prefilt", 80), ("nsamp", 8), ("res", 32)]:
        d[nm] = [ext[pos + i * w: pos + (i + 1) * w].strip() for i in range(ns)]
        pos += w * ns
    nsamp = [int(x) for x in d["nsamp"]]
    rec_len = sum(nsamp)
    offs = np.concatenate([[0], np.cumsum(nsamp)[:-1]]).astype(int)

    size = os.path.getsize(path)
    real_rec = (size - hdr_bytes) // (2 * rec_len)
    if n_rec < 0 or n_rec > real_rec:
        n_rec = real_rec
    mm = np.memmap(path, dtype="<i2", mode="r", offset=hdr_bytes, shape=(n_rec, rec_len))

    rec = Recording(path, _parse_start(h[168:176], h[176:184]))
    rec.meta = {"format": "EDF+" if reserved.startswith("EDF+") else "EDF",
                "patient": h[8:88].strip(), "recording": h[88:168].strip(),
                "record_duration": rec_dur}
    if reserved.startswith("EDF+D"):
        print("[edf] EDF+D (discontinu) : les trous ne sont pas encore pris en compte")

    by_fs: dict[float, list[int]] = {}
    ann_idx = []
    for i in range(ns):
        if d["label"][i] == "EDF Annotations":
            ann_idx.append(i)
            continue
        by_fs.setdefault(nsamp[i] / rec_dur, []).append(i)

    for fs in sorted(by_fs, reverse=True):
        idx = by_fs[fs]
        g = EdfGroup(f"{fs:g} Hz", fs, mm, [int(offs[i]) for i in idx], nsamp[idx[0]])
        g.sources = [path]
        for col, i in enumerate(idx):
            pmin, pmax = float(d["pmin"][i]), float(d["pmax"][i])
            dmin, dmax = float(d["dmin"][i]), float(d["dmax"][i])
            scale = (pmax - pmin) / (dmax - dmin) if dmax != dmin else 1.0
            ch = Channel(d["label"][i], g, col, d["dim"][i], scale, pmin - dmin * scale)
            ch.meta = {"prefilter": d["prefilt"][i], "transducer": d["trans"][i]}
            g.channels.append(ch)
        rec.groups.append(g)

    if read_annotations:
        for i in ann_idx:
            raw = np.asarray(mm[:, offs[i]:offs[i] + nsamp[i]]).tobytes()
            rec.annotations.extend(_parse_tal(raw))
    return rec
