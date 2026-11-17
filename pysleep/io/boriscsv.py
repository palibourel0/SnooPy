"""Import des exports CSV d'événements de BORIS (« aggregated events », avec heures
absolues : colonnes « Start abs » / « Stop abs », ou leurs versions corrigées
« Start abs (corrected) » / « Stop abs (corrected) », prioritaires).

Comportements de type STATE -> événements (début, fin) ; POINT -> marqueurs.
L'éthogramme du fichier (touche, description, catégorie) donne les états PySleep.
Les heures du fichier sont des heures murales : celles de l'enregistrement (son fuseau)."""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass
from datetime import datetime

START_COLS = ("Start abs (corrected)", "Start abs", "Start (absolute)")
STOP_COLS = ("Stop abs (corrected)", "Stop abs", "Stop (absolute)")


@dataclass
class BorisRow:
    behavior: str
    kind: str                 # "STATE" | "POINT"
    start: datetime
    stop: datetime
    key: str = ""
    description: str = ""
    category: str = ""
    subject: str = ""
    comment: str = ""


@dataclass
class BorisCsv:
    path: str
    rows: list
    time_column: str
    observations: list


def _dt(s):
    s = (s or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def read_boris_csv(path: str) -> BorisCsv:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        rd = csv.DictReader(fh, dialect=dialect)
        cols = rd.fieldnames or []
        c0 = next((c for c in START_COLS if c in cols), None)
        c1 = next((c for c in STOP_COLS if c in cols), None)
        if c0 is None or "Behavior" not in cols:
            raise ValueError("Ce CSV n'est pas un export d'événements BORIS avec heures absolues "
                             "(colonnes « Behavior » et « Start abs » attendues).")
        rows, obs = [], []
        for r in rd:
            a = _dt(r.get(c0))
            if a is None:
                continue
            b = _dt(r.get(c1)) if c1 else None
            kind = (r.get("Behavior type") or "").strip().upper()
            if kind not in ("STATE", "POINT"):
                kind = "POINT" if b is None or b == a else "STATE"
            com = " | ".join(x for x in ((r.get("Comment start") or "").strip(), (r.get("Comment stop") or "").strip()) if x)
            rows.append(BorisRow(r["Behavior"].strip(), kind, a, b or a, (r.get("Ethogram key") or "").strip()[:1],
                                 (r.get("Ethogram description") or "").strip(),
                                 (r.get("Behavioral category") or "").strip(), (r.get("Subject") or "").strip(), com))
            o = (r.get("Observation id") or "").strip()
            if o and o not in obs:
                obs.append(o)
    rows.sort(key=lambda x: x.start)
    return BorisCsv(os.path.abspath(path), rows, c0, obs)


def behaviors(data: BorisCsv):
    """[(nom, type, nombre, touche, description, catégorie)] dans l'ordre d'apparition."""
    out = {}
    for r in data.rows:
        if r.behavior not in out:
            out[r.behavior] = [r.behavior, r.kind, 0, r.key, r.description, r.category]
        out[r.behavior][2] += 1
    return [tuple(v) for v in out.values()]


def _state_for(track, b, palette_i):
    """Code de l'état « b » dans la piste (état créé s'il manque : touche libre, couleur)."""
    from ..scoring.tracks import State
    from .boris import PALETTE
    st = next((s for s in track.states if s.label == b[0]), None)
    if st is not None:
        return st.code
    code = max((s.code for s in track.states), default=0) + 1
    used = {s.key.lower() for s in track.states if s.key}
    key = b[3] if b[3] and b[3].lower() not in used else ""
    track.states.append(State(code, b[0], key, PALETTE[palette_i % len(PALETTE)], b[4], b[5]))
    track.states.sort(key=lambda s: s.code)
    return code


def import_rows(rec, data: BorisCsv, event_track, marker_track, keep=None):
    """Ajoute les lignes aux pistes (STATE -> event_track, POINT -> marker_track ; None = ignorer).
    keep : noms de comportements à importer (None = tous). Renvoie les comptes."""
    tz = rec.start.tzinfo if rec.start is not None else None
    bs = {b[0]: b for b in behaviors(data)}
    stats = {"states": 0, "points": 0, "outside": 0}
    codes = {}
    for i, b in enumerate(bs.values()):
        tgt = event_track if b[1] == "STATE" else marker_track
        if tgt is not None and (keep is None or b[0] in keep):
            codes[b[0]] = _state_for(tgt, b, i)
    for r in data.rows:
        if r.behavior not in codes:
            continue
        a = (r.start.replace(tzinfo=tz) - rec.start).total_seconds()
        b = (r.stop.replace(tzinfo=tz) - rec.start).total_seconds()
        if b < 0 or a > rec.duration:
            stats["outside"] += 1
            continue
        if r.kind == "STATE":
            if b > a:
                event_track.add(max(0.0, a), min(rec.duration, b), codes[r.behavior], r.comment)
                stats["states"] += 1
        else:
            marker_track.add(a, codes[r.behavior], r.comment)
            stats["points"] += 1
    for t in (event_track, marker_track):
        if t is not None:
            t.dirty = True
            if not getattr(t, "source", ""):
                t.source = data.path
    return stats
