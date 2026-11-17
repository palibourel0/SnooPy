"""Fichiers d'horodatage vidéo image par image (<vidéo>_Timers.txt).

Une ligne par image, dans l'ordre des images ; la date de l'image est la première
date « yyyy-mm-dd_HH-MM-SS.FFF » (ou -FFF) de la ligne. Formats reconnus :
  * SlipAnalysis : en-tête « TimerCnt  ImageBuff  Image TimeStamp  Timer Timestamp  Error Cam »,
    « No Date » pour une image illisible (son heure est interpolée) ;
  * StreamPix / ViewPoint / PiCamera : deux lignes d'en-tête puis « n°  date ».
Les dates sont des heures murales (sans fuseau) : celles de l'enregistrement.
"""
from __future__ import annotations

import os
import re
import threading
from datetime import datetime

import numpy as np

_DT = re.compile(r"(\d{4})-(\d{2})-(\d{2})[_ T](\d{2})[-:](\d{2})[-:](\d{2})(?:[.\-,](\d{1,6}))?")
_cache: dict = {}
_lock = threading.Lock()


def parse_stamp(s: str) -> datetime | None:
    m = _DT.search(s)
    if not m:
        return None
    y, mo, d, h, mi, se, frac = m.groups()
    us = int((frac or "0").ljust(6, "0")[:6])
    try:
        return datetime(int(y), int(mo), int(d), int(h), int(mi), int(se), us)
    except ValueError:
        return None


def timer_bounds(path: str):
    """(première date, dernière date) d'un fichier d'horodatage, sans tout lire. None si illisible."""
    try:
        with open(path, "rb") as f:
            first = None
            for _ in range(200):
                line = f.readline()
                if not line:
                    break
                first = parse_stamp(line.decode("utf-8", "ignore"))
                if first is not None:
                    break
            if first is None:
                return None
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 65536))
            last = None
            for line in reversed(f.read().decode("utf-8", "ignore").splitlines()):
                last = parse_stamp(line)
                if last is not None:
                    break
        return first, (last or first)
    except OSError:
        return None


def read_timers(path: str) -> np.ndarray | None:
    """Heure de chaque image (s depuis la première image datée), images illisibles
    interpolées. Mis en cache (chemin, taille, date de modification)."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (os.path.abspath(path), st.st_size, int(st.st_mtime))
    with _lock:
        if key in _cache:
            return _cache[key]
    vals, t0 = [], None
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            dt = parse_stamp(line)
            if dt is None:
                if t0 is not None and line.strip():
                    vals.append(np.nan)                 # image sans date (« No Date »)
                continue
            if t0 is None:
                t0 = dt
            vals.append((dt - t0).total_seconds())
    if not vals:
        return None
    v = np.asarray(vals, np.float64)
    bad = ~np.isfinite(v)
    if bad.any() and (~bad).sum() >= 2:
        idx = np.arange(len(v))
        v[bad] = np.interp(idx[bad], idx[~bad], v[~bad])
    v = np.maximum.accumulate(np.nan_to_num(v, nan=0.0))   # jamais de retour en arrière
    with _lock:
        _cache[key] = v
    return v


def frame_at(times: np.ndarray, local: float) -> int:
    """Index de l'image affichée à `local` s après la première image datée."""
    i = int(np.searchsorted(times, local + 1e-9, side="right")) - 1
    return min(max(i, 0), len(times) - 1)
