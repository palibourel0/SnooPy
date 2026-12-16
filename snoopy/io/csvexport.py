"""Scorage ▸ Exporter : toutes les pistes (hypnogrammes, événements, marqueurs) dans un
seul CSV, au format des exports d'événements BORIS (« aggregated events », heures
absolues) — relisible par Scorage ▸ Importer ▸ Événements BORIS (.csv) (plugin externe boris).

* Hypnogramme : un épisode par ligne (époques consécutives de même état regroupées),
  pas une ligne par époque. Les époques non scorées (valeur par défaut de la piste)
  sont omises, sauf demande.
* Événements : une ligne (STATE) par événement ; marqueurs : une ligne (POINT).
* Subject = nom de la piste ; Observation id = nom de l'enregistrement.
* Start abs / Stop abs : heure murale de l'enregistrement (son fuseau), comme BORIS."""
from __future__ import annotations

import csv
import os
from datetime import timedelta

COLUMNS = ["Observation id", "Subject", "Behavior", "Behavioral category", "Behavior type",
           "Start (s)", "Stop (s)", "Duration (s)", "Start abs", "Stop abs",
           "Comment start", "Comment stop", "Ethogram key", "Ethogram description",
           "Track type", "Channel", "Epochs"]
TRACK_TYPE = {"Epoch": "hypnogram", "Event": "events", "Marker": "markers"}


def _abs(rec, t):
    if rec.start is None:
        return ""
    return (rec.start + timedelta(seconds=float(t))).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S.%f")


def episodes(track, include_unscored=False):
    """Épisodes d'un hypnogramme : [(début s, fin s, code, nombre d'époques)]. Le nombre
    d'époques n'est entier que si l'épisode suit la grille (hypnogrammes à la seconde :
    un épisode peut durer une fraction d'époque)."""
    out = []
    for a, b, code in track.segments():
        if code == track.default and not include_unscored:
            continue
        n = (b - a) / track.epoch
        out.append((a, b, code, int(round(n)) if abs(n - round(n)) < 1e-6 else round(n, 3)))
    return out


def export_rows(rec, tracks, include_unscored=False):
    """Lignes (dicts COLUMNS) de toutes les pistes, triées par début."""
    obs = os.path.splitext(os.path.basename(rec.path or ""))[0] or "SnooPy"
    rows = []

    def row(t, code, kind, a, b, comment="", channel="", n=""):
        st = t.state(code)
        return {"Observation id": obs, "Subject": t.name,
                "Behavior": st.label if st else str(code),
                "Behavioral category": st.category if st else "",
                "Behavior type": kind,
                "Start (s)": f"{a:.3f}", "Stop (s)": f"{b:.3f}", "Duration (s)": f"{b - a:.3f}",
                "Start abs": _abs(rec, a), "Stop abs": _abs(rec, b),
                "Comment start": comment, "Comment stop": "",
                "Ethogram key": st.key if st else "", "Ethogram description": st.description if st else "",
                "Track type": TRACK_TYPE.get(t.kind, t.kind), "Channel": channel, "Epochs": n,
                "_t": a}
    for t in tracks:
        if t.kind == "Epoch":
            for a, b, code, n in episodes(t, include_unscored):
                rows.append(row(t, code, "STATE", a, b, n=n))
        elif t.kind == "Event":
            for e in t.events:
                rows.append(row(t, e.code, "STATE", e.start, e.end, e.comment, e.channel))
        elif t.kind == "Marker":
            for m in t.markers:
                rows.append(row(t, m.code, "POINT", m.time, m.time, m.comment))
    rows.sort(key=lambda r: r["_t"])
    for r in rows:
        del r["_t"]
    return rows


def write_events_csv(path, rec, tracks, include_unscored=False):
    """Écrit le CSV ; renvoie les comptes {"episodes", "events", "markers", "rows"}."""
    rows = export_rows(rec, tracks, include_unscored)
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8-sig") as fh:     # BOM : accents corrects dans Excel
        w = csv.DictWriter(fh, COLUMNS)
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)
    st = {"episodes": 0, "events": 0, "markers": 0, "rows": len(rows)}
    for r in rows:
        st[{"hypnogram": "episodes", "events": "events", "markers": "markers"}[r["Track type"]]] += 1
    return st
