"""Pyramide min/max multi-résolution, sur disque.

Pour chaque groupe d'acquisition on pré-calcule, une fois pour toutes, les
min/max par blocs de 32, 256, 2048 ... échantillons (facteur 8 par niveau).
À l'affichage on ne lit jamais plus de ~2 valeurs par pixel, quelle que soit
l'échelle (10 s ou 48 h) → coût constant, défilement fluide.

Les niveaux sont stockés en .npy (float32, valeurs BRUTES, NaN = pas de
données) dans %LOCALAPPDATA%/PySleep/cache/<clé>/ et relus en memmap.
La clé dépend des chemins, tailles et dates des fichiers sources : si un
fichier change, la pyramide est recalculée.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from typing import Callable

import numpy as np

BASE_BLOCK = 32
FACTOR = 8
CHUNK_BLOCKS = 32768          # blocs de base traités par passe (≈1 M échantillons)


def cache_root() -> str:
    root = os.environ.get("SNOOPY_CACHE") or os.environ.get("PYSLEEP_CACHE") or os.path.join(
        os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "PySleep", "cache")
    os.makedirs(root, exist_ok=True)
    return root


def _sources(group) -> list[str]:
    src = getattr(group, "sources", None)
    if src:
        return list(src)
    return [p for s in group.segments for p in (s.path, getattr(s, "time_path", "")) if p]


def group_key(group) -> str:
    h = hashlib.sha1()
    for p in _sources(group):
        st = os.stat(p)
        h.update(f"{os.path.abspath(p)}|{st.st_size}|{int(st.st_mtime)}".encode())
    spec = getattr(group, "spec", None)
    if spec is not None:
        import json
        h.update(json.dumps(spec, sort_keys=True).encode())
    h.update(f"|{group.name}|{group.fs}|{group.n_chan}|{group.dtype}|"
             f"{[(s.start_sample, s.n_samples) for s in group.segments]}|v1".encode())
    return h.hexdigest()[:20]


def _reduce(arr: np.ndarray, k: int, has_nan: bool):
    """arr (n, nch, 2) -> (n//k, nch, 2) min/max par paquets de k (n multiple de k)."""
    r = arr.reshape(-1, k, arr.shape[1], 2)
    if has_nan:
        return np.stack([np.fmin.reduce(r[..., 0], axis=1), np.fmax.reduce(r[..., 1], axis=1)], axis=-1)
    return np.stack([r[..., 0].min(axis=1), r[..., 1].max(axis=1)], axis=-1)


def _minmax_raw(x: np.ndarray, k: int):
    """x (n, nch) brut -> (ceil(n/k), nch, 2) float32."""
    n, nch = x.shape
    nb = -(-n // k)
    if nb * k != n:
        pad = np.full((nb * k - n, nch), np.nan, dtype=np.float32)
        x = np.concatenate([x.astype(np.float32), pad])
    r = x.reshape(nb, k, nch)
    if r.dtype.kind == "f":
        mn, mx = np.fmin.reduce(r, axis=1), np.fmax.reduce(r, axis=1)
    else:
        mn, mx = r.min(axis=1), r.max(axis=1)
    return np.stack([mn, mx], axis=-1).astype(np.float32)


_BUILDING: dict[str, threading.Lock] = {}          # un seul calcul à la fois par dossier de cache
_GUARD = threading.Lock()


class Pyramid:
    """Niveaux min/max d'un groupe. levels[i] : memmap (n_blocks, n_chan, 2)."""

    def __init__(self, group):
        self.group = group
        self.key = group_key(group)
        self.dir = os.path.join(cache_root(), self.key)
        self.levels: list[np.ndarray] = []
        self.blocks: list[int] = []
        self.ready = False
        self._lock = threading.Lock()
        self._try_open()

    # ------------------------------------------------------------------
    def _try_open(self):
        meta = os.path.join(self.dir, "meta.json")
        if not os.path.isfile(meta):
            return
        try:
            with open(meta) as f:
                m = json.load(f)
            lv = [np.load(os.path.join(self.dir, f"L{i}.npy"), mmap_mode="r") for i in range(m["n_levels"])]
        except Exception:
            return
        self.levels, self.blocks, self.ready = lv, m["blocks"], True

    def build(self, progress: Callable[[float], None] | None = None,
              cancel: threading.Event | None = None) -> bool:
        """Calcule la pyramide (bloquant ; à lancer dans un thread). Enregistrement rouvert pendant
        qu'un calcul finit (recalage, annulation) : le second attend le premier, puis le reprend."""
        with _GUARD:
            lock = _BUILDING.setdefault(self.dir, threading.Lock())
        while not lock.acquire(timeout=0.1):
            if cancel is not None and cancel.is_set():
                return False
        try:
            if not self.ready:
                self._try_open()
            return self.ready or self._build(progress, cancel)
        finally:
            lock.release()

    def _build(self, progress, cancel) -> bool:
        g = self.group
        n, nch = g.n_samples, g.n_chan
        if n < BASE_BLOCK * 2:
            return False
        os.makedirs(self.dir, exist_ok=True)
        n0 = -(-n // BASE_BLOCK)
        sizes, blocks = [n0], [BASE_BLOCK]
        while sizes[-1] > 2 * FACTOR:
            sizes.append(-(-sizes[-1] // FACTOR))
            blocks.append(blocks[-1] * FACTOR)
        tmp = [np.lib.format.open_memmap(os.path.join(self.dir, f"L{i}.tmp.npy"), mode="w+",
                                         dtype=np.float32, shape=(sizes[i], nch, 2))
               for i in range(len(sizes))]
        chans = list(range(nch))
        # chunk multiple de FACTOR**(nlev-1) pour pouvoir réduire tous les niveaux d'un coup
        span_blocks = max(CHUNK_BLOCKS, FACTOR ** (len(sizes) - 1))
        span_blocks = -(-span_blocks // FACTOR ** (len(sizes) - 1)) * FACTOR ** (len(sizes) - 1)
        span = span_blocks * BASE_BLOCK
        b0 = 0
        for s0 in range(0, n, span):
            if cancel is not None and cancel.is_set():
                return False
            s1 = min(n, s0 + span)
            x = g.read_raw(chans, s0, s1)
            lvl = _minmax_raw(np.asarray(x), BASE_BLOCK)
            has_nan = bool(np.isnan(lvl).any())
            pos = b0
            for i in range(len(sizes)):
                tmp[i][pos:pos + len(lvl)] = lvl
                if i + 1 < len(sizes):
                    m = len(lvl)
                    full = m // FACTOR * FACTOR
                    nxt = _reduce(lvl[:full], FACTOR, has_nan) if full else lvl[:0]
                    if full < m:   # fin de fichier : dernier paquet incomplet
                        tail = lvl[full:]
                        t = np.stack([np.fmin.reduce(tail[..., 0], axis=0),
                                      np.fmax.reduce(tail[..., 1], axis=0)], axis=-1)[None]
                        nxt = np.concatenate([nxt, t])
                    lvl = nxt
                    pos //= FACTOR
            b0 += span_blocks
            if progress:
                progress(s1 / n)
        for arr in tmp:               # Windows : fermer explicitement avant de renommer
            arr.flush()
            arr._mmap.close()
        del tmp, arr, lvl
        for i in range(len(sizes)):
            os.replace(os.path.join(self.dir, f"L{i}.tmp.npy"), os.path.join(self.dir, f"L{i}.npy"))
        with open(os.path.join(self.dir, "meta.json"), "w") as f:
            json.dump({"n_levels": len(sizes), "blocks": blocks, "group": g.name,
                       "fs": g.fs, "n_samples": n, "sources": _sources(g)}, f, indent=1)
        self._try_open()
        return self.ready


# ----------------------------------------------------------------------
# Requête d'affichage
# ----------------------------------------------------------------------
RAW_MAX_SPP = 2.0      # en dessous : on trace les échantillons bruts


def query(channel, t0: float, t1: float, n_px: int, pyramid: Pyramid | None = None, per_px: int = 2):
    """Données à tracer pour une voie entre t0 et t1 (s) sur n_px pixels.

    Renvoie un dict :
      mode="raw" : x (s), y (unités physiques)
      mode="env" : x (s, centre de bloc), ymin, ymax (unités physiques)
    """
    g, fs = channel.group, channel.fs
    s0 = max(0, int(np.floor(t0 * fs)))
    s1 = min(g.n_samples, int(np.ceil(t1 * fs)) + 1)
    if s1 <= s0:
        e = np.empty(0, np.float32)
        return {"mode": "raw", "x": e, "y": e}
    spp = (s1 - s0) / max(1, n_px)
    if spp <= RAW_MAX_SPP:
        y = channel.read(s0, s1)
        return {"mode": "raw", "x": np.arange(s0, s1) / fs, "y": y}

    target = spp / per_px              # per_px blocs min/max par pixel (1 suffit à l'écran)
    lvl = -1
    if pyramid is not None and pyramid.ready:
        for i, b in enumerate(pyramid.blocks):
            if b <= target:
                lvl = i
    if lvl < 0:
        # pas de niveau assez fin (ou pyramide pas prête) : calcul à la volée
        k = max(1, int(target))
        if (s1 - s0) > 2_000_000:      # trop gros sans pyramide : aperçu sous-échantillonné
            step = int(np.ceil((s1 - s0) / (4 * n_px)))
            y = channel.read(s0, s1, step)
            return {"mode": "raw", "x": (s0 + np.arange(len(y)) * step) / fs, "y": y, "approx": True}
        raw = np.asarray(g.read_raw(channel.index, s0, s1))[:, None]
        mm = _minmax_raw(raw, k)[:, 0, :]
        xs = (s0 + (np.arange(len(mm)) + 0.5) * k) / fs
    else:
        B = pyramid.blocks[lvl]
        b0, b1 = s0 // B, -(-s1 // B)
        L = pyramid.levels[lvl]
        mm = np.asarray(L[b0:b1, channel.index, :])
        k = max(1, int(target // B))
        if k > 1:
            m = len(mm) // k * k
            r = mm[:m].reshape(-1, k, 2)
            mm = np.stack([np.fmin.reduce(r[..., 0], axis=1), np.fmax.reduce(r[..., 1], axis=1)], axis=-1)
        xs = ((b0 + (np.arange(len(mm)) + 0.5) * k) * B) / fs
    a = mm[:, 0] * channel.scale + channel.offset
    b = mm[:, 1] * channel.scale + channel.offset
    lo, hi = (a, b) if channel.scale >= 0 else (b, a)
    return {"mode": "env", "x": xs, "ymin": lo.astype(np.float32), "ymax": hi.astype(np.float32)}
