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

import numpy as np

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


# ---------------------------------------------------------------- une ligne par époque, .H
def resampled(track, step: float):
    """Codes d'une piste d'états ramenés à un pas de `step` s depuis son début : (codes, couvert).
    Pas plus long que le pas de stockage : état majoritaire (égalité : le premier rencontré)."""
    n = int(len(track.values) / track.rate / step + 1e-6)
    cov = track.covered()
    k = step * track.rate
    if k <= 1 + 1e-9:
        i = np.minimum(((np.arange(n) + 0.5) * k).astype(np.int64), len(track.values) - 1)
        return track.values[i], cov[i]
    edges = np.rint(np.arange(n + 1) * k).astype(np.int64)
    codes, ok = np.full(n, track.default, np.int64), np.zeros(n, bool)
    for j, (a, b) in enumerate(zip(edges[:-1], edges[1:])):
        v = track.values[a:b][cov[a:b]]
        if len(v):
            u, first, cnt = np.unique(v, return_index=True, return_counts=True)
            codes[j], ok[j] = u[np.lexsort((first, -cnt))[0]], True
    return codes, ok


def write_epoch_table(path, rec, track, step: float = 0.0) -> int:
    """CSV d'une ligne par époque (step = 0 : époque de la piste), non scorées comprises ; rien là où
    il n'y a pas d'enregistrement. Renvoie le nombre de lignes."""
    step = step or track.epoch
    codes, ok = resampled(track, step)
    n = 0
    with open(path + ".tmp", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["Start (s)", "Duration (s)", "Start abs", "Code", "State"])
        for j in np.flatnonzero(ok):
            a = track.origin + j * step
            w.writerow([f"{a:.3f}", f"{step:g}", _abs(rec, a), int(codes[j]), track.label(int(codes[j]))])
            n += 1
    os.replace(path + ".tmp", path)
    return n


def _free(path):
    from .exp import unique_path
    return unique_path(path)


def export_epoch_tables(rec, tracks, folder, step: float = 0.0) -> list[str]:
    """Un CSV par piste d'états dans `folder` ; jamais d'écrasement."""
    from .exp import track_basename
    os.makedirs(folder, exist_ok=True)
    out = []
    for t in tracks:
        if t.kind == "Epoch":
            p = _free(os.path.join(folder, f"{track_basename(rec, t.name)}_{step or t.epoch:g}s.csv"))
            write_epoch_table(p, rec, t, step)
            out.append(p)
    return out


def export_h_files(rec, tracks, folder) -> list[str]:
    """Fichiers .H de SlipAnalysis : uint16, 1 valeur/s, un par .bin du premier groupe, commençant au
    premier multiple de l'époque (CreateEmptyHypno.m) : <piste>_<heure de la première époque>.H."""
    from ..scoring.tracks import aligned_start
    os.makedirs(folder, exist_ok=True)
    g = rec.groups[0]
    out = []
    for t in tracks:
        if t.kind != "Epoch":
            continue
        if len(t.values) and t.values.min() < 0:
            raise ValueError(f"{t.name} : code négatif, impossible dans un .H")
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in t.name)
        for s in g.segments:
            a = rec.start + timedelta(seconds=s.start_sample / g.fs)
            h = aligned_start(a, t.epoch)
            n_ep = int((a + timedelta(seconds=s.n_samples / g.fs) - h).total_seconds() / t.epoch + 1e-9)
            n = int(n_ep * t.epoch)
            if n <= 0:
                continue
            i = np.floor(((h - rec.start).total_seconds() + np.arange(n) + 0.5 - t.origin) * t.rate).astype(np.int64)
            ok = (i >= 0) & (i < len(t.values))
            v = np.full(n, t.default, "<u2")
            v[ok] = t.values[i[ok]]
            p = _free(os.path.join(folder, f"{safe}_{h:%Y-%m-%d_%H-%M-%S}-{h.microsecond // 1000:03d}.H"))
            v.tofile(p)
            out.append(p)
    return out
