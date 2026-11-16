"""Quantification du sommeil à partir d'une piste d'époques (hypnogramme).

Entrées : une ou plusieurs pistes EpochTrack (une par sujet), un regroupement
« état -> catégorie » (ex. AW + QW -> Wake), les heures d'allumage / extinction
de la lumière et la taille des tranches pour la dynamique.

Sorties (tables « tidy » prêtes pour R / Python / SPSS) :
  summary  : sujet, groupe, période (total / light / dark), catégorie, paramètre, valeur, unité
  bins     : sujet, groupe, tranche (début horloge, heures depuis le début, ZT), catégorie, paramètre, valeur
  bouts    : un épisode par ligne (sujet, groupe, catégorie, début, durée, phase, ZT)
  transitions : matrice de transitions (comptes et probabilités par époque)
  circadian   : profil horaire moyen (heure d'horloge / ZT) + ajustement cosinor (24 h)

Définitions :
  * temps scoré = époques dont l'état appartient à une catégorie (les états
    exclus, ex. ND / artefact, ne comptent ni dans les % ni dans les épisodes ;
    ils interrompent un épisode) ;
  * épisode (« bout ») = suite d'époques consécutives de la même catégorie ;
    les épisodes plus courts que min_bout_s ne sont pas comptés dans les
    statistiques d'épisodes (ils restent dans les durées totales) ;
  * épisodes courts = épisodes <= short_bout_s (indice de fragmentation) ;
  * transitions/h = changements de catégorie entre deux époques scorées
    consécutives (une époque exclue n'en crée pas), par heure de temps scoré ;
  * latence d'une catégorie = délai entre la référence (début de période ou
    extinction de la lumière) et le début du 1er épisode >= latency_min_bout_s ;
  * ZT (Zeitgeber time) = heures depuis l'allumage de la lumière (ZT0) ;
  * cosinor : y = M + A·cos(2π(t − φ)/24), t en heures d'horloge ; φ = acrophase.
"""
from __future__ import annotations

import csv
import json
import math
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

import numpy as np

PARAMS = {  # paramètre : (libellé, unité)
    "time_min": ("Durée", "min"),
    "pct": ("% du temps scoré", "%"),
    "n_bouts": ("Nombre d'épisodes", "n"),
    "bouts_per_h": ("Épisodes par heure", "n/h"),
    "bout_mean_s": ("Durée moyenne des épisodes", "s"),
    "bout_median_s": ("Durée médiane des épisodes", "s"),
    "bout_max_s": ("Épisode le plus long", "s"),
    "n_short_bouts": ("Épisodes courts", "n"),
    "latency_min": ("Latence", "min"),
}
SCOPE_PARAMS = {
    "scored_min": ("Temps scoré", "min"),
    "transitions_per_h": ("Transitions par heure", "n/h"),
}


@dataclass
class QuantSettings:
    categories: dict = field(default_factory=dict)    # label d'état -> catégorie (None / "" = exclu)
    order: list = field(default_factory=list)          # ordre des catégories
    colors: dict = field(default_factory=dict)         # catégorie -> couleur
    lights_on: str = "07:00"
    lights_off: str = "19:00"
    bin_s: float = 3600.0
    period_start: str = ""                             # "HH:MM" (vide = début de l'enregistrement)
    period_hours: float = 0.0                          # 0 = jusqu'à la fin
    min_bout_s: float = 0.0
    short_bout_s: float = 60.0
    latency_ref: str = "start"                         # start | lights_off | lights_on
    latency_min_bout_s: float = 60.0

    def to_json(self):
        return asdict(self)


def default_settings(tracks) -> QuantSettings:
    """Chaque état = sa propre catégorie ; ND / état par défaut exclu."""
    s = QuantSettings()
    for t in tracks:
        for st in t.states:
            if st.label in s.categories:
                continue
            excluded = st.code == t.default and st.label.upper() in ("ND", "NS", "")
            s.categories[st.label] = None if excluded else st.label
            if not excluded and st.label not in s.order:
                s.order.append(st.label)
                s.colors[st.label] = st.color
    return s


def _hm(s: str) -> float:
    h, m = (s or "0:0").split(":")[:2]
    return int(h) + int(m) / 60


# ---------------------------------------------------------------------------
@dataclass
class Subject:
    name: str
    group: str
    t_abs: np.ndarray        # début de chaque époque (datetime64[ms])
    cat: np.ndarray          # indice de catégorie par époque (-1 = exclu / non scoré)
    epoch: float             # s
    light: np.ndarray        # bool : époque en phase claire
    zt: np.ndarray           # heures depuis l'allumage (0–24)
    clock_h: np.ndarray      # heure d'horloge (0–24)
    t_rel_h: np.ndarray      # heures depuis le début de la période


def build_subject(track, name, group, s: QuantSettings) -> Subject:
    step = max(1, int(round(track.epoch * track.rate)))
    vals = np.asarray(track.values[::step], dtype=np.int64)
    origin = track.origin_dt
    n = len(vals)
    t_abs = np.array([np.datetime64(origin.replace(tzinfo=None), "ms")]) + \
        (np.arange(n) * track.epoch * 1000).astype("timedelta64[ms]")
    label_of = {st.code: st.label for st in track.states}
    cats = s.order
    idx = np.full(n, -1, np.int64)
    for code in np.unique(vals):
        c = s.categories.get(label_of.get(int(code), ""), None)
        if c and c in cats:
            idx[vals == code] = cats.index(c)
    # période d'analyse
    keep = np.ones(n, bool)
    if s.period_start:
        h0 = _hm(s.period_start)
        d0 = origin.replace(tzinfo=None)
        start = d0.replace(hour=int(h0), minute=int(round((h0 % 1) * 60)), second=0, microsecond=0)
        if start < d0:
            start += timedelta(days=1)
        keep &= t_abs >= np.datetime64(start, "ms")
        if s.period_hours > 0:
            keep &= t_abs < np.datetime64(start + timedelta(hours=s.period_hours), "ms")
    elif s.period_hours > 0:
        keep &= t_abs < t_abs[0] + np.timedelta64(int(s.period_hours * 3600 * 1000), "ms")
    t_abs, idx = t_abs[keep], idx[keep]
    sec = (t_abs - t_abs.astype("datetime64[D]")).astype(np.int64) / 1000.0
    clock_h = sec / 3600.0
    on, off = _hm(s.lights_on), _hm(s.lights_off)
    light = (clock_h >= on) & (clock_h < off) if on < off else ((clock_h >= on) | (clock_h < off))
    zt = (clock_h - on) % 24
    t_rel_h = ((t_abs - t_abs[0]).astype(np.int64) / 3.6e6) if len(t_abs) else np.zeros(0)
    return Subject(name, group, t_abs, idx, float(track.epoch), light, zt, clock_h, t_rel_h)


def runs(cat):
    """Suites d'époques consécutives : (catégorie, début, longueur)."""
    if len(cat) == 0:
        return []
    cut = np.flatnonzero(np.diff(cat)) + 1
    starts = np.concatenate([[0], cut])
    ends = np.concatenate([cut, [len(cat)]])
    return [(int(cat[a]), int(a), int(b - a)) for a, b in zip(starts, ends)]


def _stats_scope(sub: Subject, mask, s: QuantSettings, ref_index=None):
    """Paramètres d'une portée (total / light / dark / tranche)."""
    ep = sub.epoch
    cat = np.where(mask, sub.cat, -1)
    scored = cat >= 0
    scored_min = scored.sum() * ep / 60
    out = {"_scope": {"scored_min": scored_min}}
    # transitions entre époques scorées consécutives
    pair = (cat[:-1] >= 0) & (cat[1:] >= 0)
    trans = int(np.sum(pair & (cat[:-1] != cat[1:])))
    out["_scope"]["transitions_per_h"] = trans / (scored_min / 60) if scored_min > 0 else np.nan
    bouts = [(k, a, n) for k, a, n in runs(cat) if k >= 0]
    hours = mask.sum() * ep / 3600
    for ci, cname in enumerate(s.order):
        tmin = float(np.sum(cat == ci) * ep / 60)
        b = np.array([n * ep for k, a, n in bouts if k == ci and n * ep >= s.min_bout_s], float)
        lat = np.nan
        if ref_index is not None:
            for k, a, n in runs(np.where(np.arange(len(cat)) >= ref_index, sub.cat, -2)):
                if k == ci and n * ep >= s.latency_min_bout_s and a >= ref_index:
                    lat = (a - ref_index) * ep / 60
                    break
        out[cname] = {
            "time_min": tmin,
            "pct": 100 * tmin / scored_min if scored_min > 0 else np.nan,
            "n_bouts": float(len(b)),
            "bouts_per_h": len(b) / hours if hours > 0 else np.nan,
            "bout_mean_s": float(b.mean()) if len(b) else np.nan,
            "bout_median_s": float(np.median(b)) if len(b) else np.nan,
            "bout_max_s": float(b.max()) if len(b) else np.nan,
            "n_short_bouts": float(np.sum(b <= s.short_bout_s)),
            "latency_min": lat,
        }
    return out


def _ref_index(sub: Subject, s: QuantSettings):
    if s.latency_ref == "start" or len(sub.t_abs) == 0:
        return 0
    target = _hm(s.lights_off if s.latency_ref == "lights_off" else s.lights_on)
    d = (sub.clock_h - target) % 24
    i = int(np.argmin(d))                    # 1re époque à (ou juste après) l'heure visée
    return i


def cosinor(t_h, y, period=24.0):
    """Ajustement y = M + A cos(2π(t − φ)/P). Renvoie mesor, amplitude, acrophase (h), R², p."""
    m = np.isfinite(y)
    t_h, y = np.asarray(t_h)[m], np.asarray(y)[m]
    if len(y) < 4:
        return {"mesor": np.nan, "amplitude": np.nan, "acrophase_h": np.nan, "r2": np.nan, "p": np.nan, "n": len(y)}
    w = 2 * np.pi / period
    X = np.column_stack([np.ones_like(t_h), np.cos(w * t_h), np.sin(w * t_h)])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    fit = X @ beta
    ss_res, ss_tot = float(np.sum((y - fit) ** 2)), float(np.sum((y - y.mean()) ** 2))
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else np.nan
    amp = float(np.hypot(beta[1], beta[2]))
    phi = (math.atan2(beta[2], beta[1]) / w) % period
    n = len(y)
    try:
        from scipy.stats import f as fdist
        F = ((ss_tot - ss_res) / 2) / (ss_res / (n - 3)) if n > 3 and ss_res > 0 else np.inf
        p = float(fdist.sf(F, 2, n - 3)) if np.isfinite(F) else 0.0
    except Exception:       # noqa: BLE001
        p = np.nan
    return {"mesor": float(beta[0]), "amplitude": amp, "acrophase_h": phi, "r2": r2, "p": p, "n": n}


# ---------------------------------------------------------------------------
@dataclass
class Results:
    settings: QuantSettings
    subjects: list
    summary: list = field(default_factory=list)       # dicts
    bins: list = field(default_factory=list)
    bouts: list = field(default_factory=list)
    transitions: list = field(default_factory=list)
    circadian: list = field(default_factory=list)
    cosinor: list = field(default_factory=list)

    def values(self, param, scope="total", group=None):
        """{catégorie: [(sujet, groupe, valeur)]} pour un paramètre sujet."""
        out = {c: [] for c in self.settings.order}
        for r in self.summary:
            if r["parameter"] == param and r["period"] == scope and r["state"] in out \
                    and (group is None or r["group"] == group):
                out[r["state"]].append((r["subject"], r["group"], r["value"]))
        return out

    def groups(self):
        g = []
        for sb in self.subjects:
            if sb.group not in g:
                g.append(sb.group)
        return g


def analyse(subjects_tracks, s: QuantSettings) -> Results:
    """subjects_tracks : [(nom, groupe, EpochTrack)]."""
    subs = [build_subject(t, n, g, s) for n, g, t in subjects_tracks]
    res = Results(s, subs)
    K = len(s.order)
    for sb in subs:
        base = {"subject": sb.name, "group": sb.group}
        ref = _ref_index(sb, s)
        for scope, mask in (("total", np.ones(len(sb.cat), bool)), ("light", sb.light), ("dark", ~sb.light)):
            st = _stats_scope(sb, mask, s, ref_index=ref if scope == "total" else None)
            for k, v in st["_scope"].items():
                res.summary.append({**base, "period": scope, "state": "(all)", "parameter": k, "value": v,
                                    "unit": SCOPE_PARAMS[k][1]})
            for c in s.order:
                for k, v in st[c].items():
                    if scope != "total" and k == "latency_min":
                        continue
                    res.summary.append({**base, "period": scope, "state": c, "parameter": k, "value": v,
                                        "unit": PARAMS[k][1]})
        # tranches (alignées sur l'horloge)
        if len(sb.t_abs):
            sec_day = (sb.clock_h * 3600)
            day0 = sb.t_abs[0].astype("datetime64[D]")
            abs_s = (sb.t_abs - day0).astype(np.int64) / 1000.0
            b_idx = np.floor(abs_s / s.bin_s).astype(int)
            for b in np.unique(b_idx):
                m = b_idx == b
                st = _stats_scope(sb, m, s)
                bstart = day0 + np.timedelta64(int(b * s.bin_s * 1000), "ms")
                h_from = float((bstart - sb.t_abs[0]).astype(np.int64) / 3.6e6)
                zt = float((b * s.bin_s / 3600 - _hm(s.lights_on)) % 24)
                common = {**base, "bin_start": str(bstart.astype("datetime64[s]")).replace("T", " "),
                          "hours_from_start": round(h_from, 4), "zt": round(zt, 4),
                          "light": bool(sb.light[m].mean() >= 0.5), "bin_coverage": float(m.sum() * sb.epoch / s.bin_s)}
                for k, v in st["_scope"].items():
                    res.bins.append({**common, "state": "(all)", "parameter": k, "value": v})
                for c in s.order:
                    for k, v in st[c].items():
                        if k == "latency_min":
                            continue
                        res.bins.append({**common, "state": c, "parameter": k, "value": v})
            del sec_day
        # épisodes
        for k, a, n in runs(sb.cat):
            if k < 0:
                continue
            res.bouts.append({**base, "state": s.order[k],
                              "start": str(sb.t_abs[a].astype("datetime64[s]")).replace("T", " "),
                              "start_h_from_start": round(float(sb.t_rel_h[a]), 4), "duration_s": n * sb.epoch,
                              "phase": "light" if sb.light[a] else "dark", "zt": round(float(sb.zt[a]), 4),
                              "counted": n * sb.epoch >= s.min_bout_s})
        # transitions (par époque, entre époques scorées consécutives)
        M = np.zeros((K, K))
        c = sb.cat
        ok = (c[:-1] >= 0) & (c[1:] >= 0)
        np.add.at(M, (c[:-1][ok], c[1:][ok]), 1)
        P = M / np.maximum(M.sum(axis=1, keepdims=True), 1)
        for i, a in enumerate(s.order):
            for j, b in enumerate(s.order):
                res.transitions.append({**base, "from": a, "to": b, "count": int(M[i, j]), "prob": float(P[i, j])})
        # profil circadien : % par heure d'horloge (moyenne sur les jours)
        hour = np.floor(sb.clock_h).astype(int)
        day = (sb.t_abs.astype("datetime64[D]") - sb.t_abs[0].astype("datetime64[D]")).astype(int)
        for ci, cname in enumerate(s.order):
            hh, yy = [], []
            for d in np.unique(day):
                for h in range(24):
                    m = (day == d) & (hour == h) & (sb.cat >= 0)
                    if m.sum() * sb.epoch >= 0.5 * 3600:          # heure au moins à moitié scorée
                        hh.append(h + 0.5)
                        yy.append(100 * np.mean(sb.cat[m] == ci))
            hh, yy = np.array(hh), np.array(yy)
            for h in range(24):
                sel = np.floor(hh).astype(int) == h
                if sel.any():
                    res.circadian.append({**base, "state": cname, "clock_hour": h,
                                          "zt": (h - _hm(s.lights_on)) % 24, "pct": float(np.mean(yy[sel])),
                                          "n_days": int(sel.sum())})
            cz = cosinor(hh, yy)
            res.cosinor.append({**base, "state": cname, **cz})
    return res


# ---------------------------------------------------------------------------
def _write_csv(path, rows, cols=None):
    if not rows:
        return
    cols = cols or list(rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if (isinstance(v, float) and not np.isfinite(v)) else v) for k, v in r.items()})


def export(res: Results, folder, prefix="pysleep"):
    """Écrit les tables tidy (CSV UTF-8, séparateur virgule, NA = vide) + une table
    large (1 ligne par sujet) + les réglages (JSON). Renvoie la liste des fichiers."""
    os.makedirs(folder, exist_ok=True)
    files = {}
    for name, rows in (("summary", res.summary), ("bins", res.bins), ("bouts", res.bouts),
                       ("transitions", res.transitions), ("circadian", res.circadian), ("cosinor", res.cosinor)):
        p = os.path.join(folder, f"{prefix}_{name}.csv")
        _write_csv(p, rows)
        files[name] = p
    # large : sujet x (période_catégorie_paramètre)
    wide = {}
    cols = ["subject", "group"]
    for r in res.summary:
        key = f"{r['period']}_{r['state']}_{r['parameter']}".replace(" ", "_").replace("(all)", "all")
        if key not in cols:
            cols.append(key)
        wide.setdefault(r["subject"], {"subject": r["subject"], "group": r["group"]})[key] = r["value"]
    p = os.path.join(folder, f"{prefix}_summary_wide.csv")
    _write_csv(p, list(wide.values()), cols)
    files["summary_wide"] = p
    p = os.path.join(folder, f"{prefix}_settings.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"settings": res.settings.to_json(), "subjects": [(s.name, s.group) for s in res.subjects],
                   "created": datetime.now().isoformat(timespec="seconds"),
                   "parameters": {k: {"label": v[0], "unit": v[1]} for k, v in {**PARAMS, **SCOPE_PARAMS}.items()}},
                  f, indent=1, ensure_ascii=False)
    files["settings"] = p
    return files
