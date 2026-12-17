"""Scorage ▸ Importer ▸ Hypnogramme YouSleep (.json) : stadification automatique (U-Sleep…)
exportée en JSON ::

    {"events": [{"start_time_ms": 0, "end_time_ms": 30000, "label": "Sleep stage W",
                 "probability": 0.95, "value": null, "channels": []}, ...],
     "analysis": {"analysis_config_name": "U-Sleep EEG Research v2",
                  "recording_file_name": "PA_2026-11-26_01-55-00-232.edf", ...},
     "notice": "..."}

Les temps sont en ms depuis le début du fichier analysé (« recording_file_name »), dont
l'heure de début est lue dans son NOM (…_AAAA-MM-JJ_hh-mm-ss[-ms]…), sinon dans celui du
JSON, sinon donnée par l'utilisateur. Heure murale de l'enregistrement. Le fichier JSON n'est
pas modifié ; la piste créée est neuve (Events/)."""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from ...plugin import stage_states, wall_seconds as _rel

PREFIXES = ("sleep stage ", "stage ")
UNSCORED = {"?", "", "UNKNOWN", "UNSCORED", "NS", "MOVEMENT TIME", "MT"}
# Y-M-D, séparateur, h-m-s, millisecondes facultatives : …_2026-11-26_01-55-00-232…
_STAMP = re.compile(r"(\d{4})[-_](\d{2})[-_](\d{2})[_\-T ](\d{2})[-_:](\d{2})[-_:](\d{2})(?:[-_.](\d{1,3}))?")


@dataclass
class YouSleepHypno:
    path: str
    starts: list = field(default_factory=list)        # s depuis le début du fichier analysé
    epoch: float = 30.0
    stages: list = field(default_factory=list)        # W, N1, N2, N3, R…
    probability: list = field(default_factory=list)
    model: str = ""
    analysed_file: str = ""
    start: datetime | None = None                     # heure murale de t = 0 (naïve)
    start_src: str = ""                               # « file » (fichier analysé) / « json » / ""

    def counts(self):
        return Counter(self.stages)


def stage_label(label: str) -> str:
    """« Sleep stage N2 » -> « N2 » ; « Sleep stage ? » -> « ? »."""
    s = (label or "").strip()
    low = s.lower()
    for p in PREFIXES:
        if low.startswith(p):
            s = s[len(p):].strip()
            break
    return s.upper() if s.upper() in {"W", "N1", "N2", "N3", "N4", "R", "REM"} else s


def stamp_of(name: str) -> datetime | None:
    """Heure de début dans un nom de fichier (…_2026-11-26_01-55-00-232…), sinon None."""
    m = _STAMP.search(os.path.basename(name or ""))
    if not m:
        return None
    y, mo, d, h, mi, s, ms = m.groups()
    try:
        return datetime(int(y), int(mo), int(d), int(h), int(mi), int(s),
                        int((ms or "0").ljust(3, "0")[:3]) * 1000)
    except ValueError:
        return None


def is_yousleep(path) -> bool:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return False
    ev = d.get("events") if isinstance(d, dict) else None
    return bool(ev) and isinstance(ev, list) and "start_time_ms" in ev[0] and "label" in ev[0]


def read_json(path) -> YouSleepHypno:
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    ev = d.get("events") if isinstance(d, dict) else None
    if not ev:
        raise ValueError("pas d'événements « events » dans ce fichier JSON")
    ev = sorted(ev, key=lambda e: float(e["start_time_ms"]))
    h = YouSleepHypno(os.path.abspath(path))
    nxt = [e["start_time_ms"] for e in ev[1:]] + [None]             # sans fin : jusqu'au suivant
    ends = [e.get("end_time_ms") if e.get("end_time_ms") is not None else n for e, n in zip(ev, nxt)]
    durs = Counter(round((float(b) - float(e["start_time_ms"])) / 1000.0, 3) for e, b in zip(ev, ends) if b is not None)
    h.epoch = float(durs.most_common(1)[0][0]) if durs else 30.0
    if h.epoch <= 0:
        raise ValueError("durée d'époque nulle")
    for e in ev:
        h.starts.append(float(e["start_time_ms"]) / 1000.0)
        h.stages.append(stage_label(e.get("label", "")))
        p = e.get("probability")
        h.probability.append(float(p) if p is not None else float("nan"))
    a = d.get("analysis") or {}
    h.model = a.get("analysis_config_name") or a.get("analysis_config_id") or ""
    h.analysed_file = a.get("recording_file_name") or a.get("study_name") or ""
    for src, name in (("file", h.analysed_file), ("file", a.get("study_name", "")), ("json", path)):
        st = stamp_of(name)
        if st is not None:
            h.start, h.start_src = st, src
            break
    return h


def import_hypnogram(rec, h: YouSleepHypno, start: datetime, name="YouSleep hypnogram"):
    """Nouvelle piste d'hypnogramme (fichiers neufs dans Events/) ; `start` : heure murale
    de t = 0 du JSON. Renvoie (piste, s scorées dans l'enregistrement)."""
    from datetime import timedelta

    from ...plugin import unique_track_name as _free_name, new_epoch_track
    states, code = stage_states([s for s in h.stages if s.upper() not in UNSCORED])
    t = new_epoch_track(rec, _free_name(rec, name), states, epoch=h.epoch, rate=1.0, default=0)
    n = 0.0
    for t0, s in zip(h.starts, h.stages):
        c = code.get(s)
        if not c:
            continue
        a = _rel(rec, start + timedelta(seconds=t0))
        b = a + h.epoch
        if b <= t.origin or a >= t.end:
            continue
        t.set_range(a, b, c)
        n += min(b, t.end) - max(a, t.origin)
    t.source = h.path
    t.meta = {"import": "YouSleep", "model": h.model, "analysed_file": h.analysed_file,
              "start": start.isoformat(timespec="milliseconds")}
    t.dirty = True
    t.save()
    rec._tracks_meta_changed = True
    return t, n
