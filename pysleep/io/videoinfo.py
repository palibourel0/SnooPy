"""Informations d'un fichier vidéo (début lu dans le nom, durée, images/s) et horodatage
« AAAA-MM-JJ_hh-mm-ss-mmm » des noms de fichiers (vidéos, .bin des enregistreurs)."""
from __future__ import annotations

import os
import re
from datetime import datetime

TS_RE = re.compile(r"(\d{4}-\d{2}-\d{2})_(\d{2})-(\d{2})-(\d{2})-(\d{3})")


def parse_timestamp(s: str) -> datetime | None:
    """Horodatage « AAAA-MM-JJ_hh-mm-ss-mmm » trouvé dans un nom -> datetime (heure locale)."""
    m = TS_RE.search(s)
    if not m:
        return None
    d, hh, mm, ss, ms = m.groups()
    return datetime.strptime(f"{d} {hh}:{mm}:{ss}", "%Y-%m-%d %H:%M:%S").replace(
        microsecond=int(ms) * 1000).astimezone()


def video_info(path):
    """(début, durée s, fps) ; début = horodatage du nom de fichier s'il y en a un."""
    ts = parse_timestamp(os.path.basename(path))
    dur, fps = 0.0, 25.0
    try:
        import av
        with av.open(path) as c:
            vs = c.streams.video[0]
            fps = float(vs.average_rate or vs.base_rate or 25)
            if c.duration:
                dur = c.duration / 1e6
            elif vs.duration and vs.time_base:
                dur = float(vs.duration * vs.time_base)
    except Exception:                                             # noqa: BLE001
        pass
    return ts, dur, fps
