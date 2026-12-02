"""Spectres moyens par état de vigilance (analyse spectrale sur la base d'un hypnogramme).

1. Fenêtres d'analyse de `window` s placées DANS chaque épisode d'un même état de
   l'hypnogramme (une fenêtre ne chevauche jamais deux états).
2. Exclusions (comptées séparément, par voie) :
     transition : fenêtres à moins de `transition` s d'un changement d'état ;
     artefact   : fenêtres qui chevauchent un événement d'une piste d'artefacts (un événement
                  attaché à des voies n'exclut que ces voies ; sans voie : toutes) ;
     trou       : fenêtres sans données (entre deux fichiers).
3. Spectre de chaque fenêtre avec le moteur commun (MTT, Welch, ondelettes, superlets ;
   mêmes réglages et même unité que le temps-fréquence : DSP, unité²/Hz), sur la voie
   telle qu'affichée (prétraitements, voies différentielles / calculées compris).
4. Par voie et par état : moyenne, écart-type et SEM (entre fenêtres) de la DSP et de la
   puissance dans chaque bande (somme de la DSP × df).

Calcul par paquets de fenêtres (lecture par blocs, rien n'est chargé en entier).
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field

import numpy as np

from pysleep.core.spectral import FULL_TF_DEFAULT, WINDOW_METHODS, tf_channel

CHUNK = 512                      # fenêtres calculées ensemble


H_LO, H_HI, H_STEP = -30.0, 10.0, 0.01        # histogramme de log10(valeur) : médiane à ~2 % près


@dataclass
class Stats:
    """Accumulateur : moyenne / écart-type (sommes) et médiane (histogramme en log, sans
    garder chaque fenêtre en mémoire)."""
    s: np.ndarray
    ss: np.ndarray
    n: int = 0
    h: np.ndarray | None = None

    def add(self, x):             # x : (k, m) — k fenêtres
        self.s += x.sum(axis=0)
        self.ss += (x * x).sum(axis=0)
        self.n += len(x)
        nb = int(round((H_HI - H_LO) / H_STEP))
        if self.h is None:
            self.h = np.zeros((nb, x.shape[1]), np.int32)
        with np.errstate(all="ignore"):
            b = np.clip(((np.log10(np.maximum(x, 1e-300)) - H_LO) / H_STEP).astype(np.int64), 0, nb - 1)
        np.add.at(self.h, (b, np.broadcast_to(np.arange(x.shape[1]), b.shape)), 1)

    def median(self):
        if not self.n or self.h is None:
            return np.full_like(self.s, np.nan)
        cum = np.cumsum(self.h, axis=0)
        i = np.argmax(cum >= self.n / 2.0, axis=0)
        return 10 ** (H_LO + (i + 0.5) * H_STEP)

    def mean(self):
        return self.s / self.n if self.n else np.full_like(self.s, np.nan)

    def sd(self):
        if self.n < 2:
            return np.full_like(self.s, np.nan)
        m = self.s / self.n
        return np.sqrt(np.maximum(self.ss / self.n - m * m, 0) * self.n / (self.n - 1))

    def sem(self):
        return self.sd() / np.sqrt(self.n) if self.n >= 2 else np.full_like(self.s, np.nan)


@dataclass
class StateSpectra:
    freqs: np.ndarray
    channels: list                      # noms des voies (dans l'ordre)
    units: dict                         # voie -> unité du signal
    states: list                        # [(code, libellé, couleur)]
    bands: list                         # [(nom, f1, f2)]
    psd: dict = field(default_factory=dict)      # (voie, code) -> Stats (DSP)
    band: dict = field(default_factory=dict)     # (voie, code) -> Stats (puissance par bande)
    counts: dict = field(default_factory=dict)   # (voie, code) -> {"total", "kept", "transition", "artefact", "gap"}
    params: dict = field(default_factory=dict)

    def n(self, ch, code):
        st = self.psd.get((ch, code))
        return st.n if st else 0


def bouts(hyp, duration, codes=None):
    """Épisodes [(début, fin, code)] de l'hypnogramme (codes retenus seulement)."""
    out = []
    for a, b, c in hyp.segments(0.0, duration):
        a, b = max(a, 0.0), min(b, duration)
        if b > a and (codes is None or c in codes):
            out.append((a, b, int(c)))
    return out


def windows(bts, window, transition=0.0):
    """Fenêtres [(début, code, à_garder)] : toutes les fenêtres de chaque épisode ;
    à_garder = False pour celles à moins de `transition` s d'un changement d'état."""
    out = []
    for a, b, c in bts:
        n = int(np.floor((b - a) / window + 1e-9))
        for k in range(n):
            w0 = a + k * window
            ok = w0 >= a + transition - 1e-9 and w0 + window <= b - transition + 1e-9
            out.append((w0, c, ok))
    return out


def artefact_mask(starts, window, intervals):
    """Booléen par fenêtre : chevauche un intervalle (début, fin)."""
    if not intervals or len(starts) == 0:
        return np.zeros(len(starts), bool)
    iv = np.array(sorted(intervals), dtype=float)
    a, b = iv[:, 0], np.maximum.accumulate(iv[:, 1])
    ends = starts + window
    k = np.searchsorted(a, ends, side="left") - 1            # dernier intervalle qui commence avant la fin
    hit = np.zeros(len(starts), bool)
    ok = k >= 0
    hit[ok] = b[k[ok]] > starts[ok]
    return hit


def artefact_intervals(track, channel_names, codes=None):
    """Intervalles d'une piste d'événements qui concernent la voie (noms de base de la voie) ;
    un événement sans voie concerne toutes les voies. codes : types d'artefact retenus
    (états de la piste) ; None = tous."""
    if track is None:
        return []
    names = {n.lower() for n in channel_names}
    out = []
    for e in track.events:
        if codes is not None and e.code not in codes:
            continue
        ch = [c.strip().lower() for c in (e.channel or "").split(",") if c.strip()]
        if not ch or names & set(ch):
            out.append((e.start, e.end))
    return out


def in_limits(starts, window, t_range=None, daily=None, rec_start=None):
    """Booléen par fenêtre : entièrement dans [t_range] (s, relatif à l'enregistrement) et,
    si daily = (début, fin) en secondes depuis minuit (fin < début : passe minuit), dans
    cette plage horaire de chaque jour (heure murale de l'enregistrement)."""
    starts = np.asarray(starts, float)
    ok = np.ones(len(starts), bool)
    if t_range is not None:
        a, b = t_range
        ok &= (starts >= a - 1e-9) & (starts + window <= b + 1e-9)
    if daily is not None and rec_start is not None:
        midnight = rec_start.replace(hour=0, minute=0, second=0, microsecond=0)
        off = (rec_start - midnight).total_seconds()
        s0 = (starts + off) % 86400
        s1 = s0 + window
        h0, h1 = daily
        if h0 <= h1:
            ok &= (s0 >= h0) & (s1 <= h1)
        else:                                     # plage qui passe minuit (ex. 20:00 – 08:00)
            ok &= (s0 >= h0) | (s1 <= h1)
            ok &= ~((s0 < h0) & (s1 > h1))        # ne pas chevaucher la partie exclue
    return ok


def compute(channels, hyp, duration, states, window=5.0, transition=0.0, artefacts=None, params=None,
            bands=(), progress=None, cancel: threading.Event | None = None,
            artefact_codes=None, t_range=None, daily=None, rec_start=None) -> StateSpectra | None:
    """channels : [(nom, Channel, noms de base pour les artefacts, unité)] ;
    states : [(code, libellé, couleur)] ; artefacts : piste d'événements ou None ;
    artefact_codes : types d'artefact (codes de la piste) pris en compte, None = tous ;
    t_range / daily : limites de l'analyse (cf. in_limits), fenêtres hors limites ignorées."""
    p = dict(FULL_TF_DEFAULT, **(params or {}))
    if p["method"] in WINDOW_METHODS:
        p["win"] = float(window)                 # une fenêtre d'analyse = un spectre
    codes = [c for c, _l, _c in states]
    bts = bouts(hyp, duration, set(codes))
    wins = windows(bts, window, transition)
    if wins and (t_range is not None or daily is not None):
        keep = in_limits([w[0] for w in wins], window, t_range, daily, rec_start)
        wins = [w for w, k in zip(wins, keep) if k]
    starts = np.array([w[0] for w in wins])
    wcode = np.array([w[1] for w in wins], dtype=np.int64)
    keep_t = np.array([w[2] for w in wins], dtype=bool)
    res = StateSpectra(np.zeros(0), [c[0] for c in channels], {c[0]: c[3] for c in channels}, list(states),
                       list(bands), params=dict(p, window=window, transition=transition,
                                                artefacts=getattr(artefacts, "name", ""),
                                                t_range=list(t_range) if t_range else None,
                                                daily=list(daily) if daily else None))
    total = max(1, len(channels) * max(1, int(keep_t.sum())))
    done = 0
    for name, ch, base_names, _unit in channels:
        art = artefact_mask(starts, window, artefact_intervals(artefacts, base_names, artefact_codes))
        use = keep_t & ~art
        for c in codes:
            m = wcode == c
            res.counts[(name, c)] = {"total": int(m.sum()), "transition": int((m & ~keep_t).sum()),
                                     "artefact": int((m & keep_t & art).sum()), "gap": 0, "kept": 0}
        idx = np.flatnonzero(use)
        fs = ch.fs
        avg = max(1, int(round(window * fs)))
        for i0 in range(0, len(idx), CHUNK):
            if cancel is not None and cancel.is_set():
                return None
            sel = idx[i0:i0 + CHUNK]
            centers = np.round((starts[sel] + window / 2) * fs).astype(np.int64)
            order = np.argsort(centers)
            sel, centers = sel[order], centers[order]
            r = tf_channel(ch, centers, p, avg=avg, cancel=cancel)
            if r is None:
                return None
            f, S = r
            f = np.asarray(f, float)
            S = np.asarray(S, float).T                      # (fenêtres, fréquences)
            if res.freqs.size == 0:
                res.freqs = f
            good = np.isfinite(S).all(axis=1)
            df = float(np.median(np.diff(f))) if len(f) > 1 else 1.0
            bp = np.stack([S[:, (f >= lo) & (f < hi)].sum(axis=1) * df for _n, lo, hi in bands], axis=1) \
                if bands else np.zeros((len(S), 0))
            for c in codes:
                m = (wcode[sel] == c)
                if not m.any():
                    continue
                cnt = res.counts[(name, c)]
                cnt["gap"] += int((m & ~good).sum())
                mg = m & good
                if not mg.any():
                    continue
                key = (name, c)
                if key not in res.psd:
                    res.psd[key] = Stats(np.zeros(len(f)), np.zeros(len(f)))
                    res.band[key] = Stats(np.zeros(len(bands)), np.zeros(len(bands)))
                res.psd[key].add(S[mg])
                res.band[key].add(bp[mg])
                cnt["kept"] += int(mg.sum())
            done += len(sel)
            if progress:
                progress(min(1.0, done / total))
    return res


# ---------------------------------------------------------------------------
# Sauvegarde / rechargement d'une analyse (.psspec = réglages + résultats)
class FrozenStats:
    """Statistiques déjà calculées (analyse rechargée) : même interface que Stats."""

    def __init__(self, mean, median, sd, sem, n):
        self._m, self._md, self._sd, self._se, self.n = mean, median, sd, sem, int(n)

    def mean(self):
        return self._m

    def median(self):
        return self._md

    def sd(self):
        return self._sd

    def sem(self):
        return self._se


def save(res: StateSpectra, path: str, settings: dict):
    """Un fichier .psspec (npz compressé) : réglages (JSON) + statistiques par voie et état."""
    import json
    arrays, items = {"freqs": res.freqs}, []
    for which, d in (("psd", res.psd), ("band", res.band)):
        for k, ((ch, c), st) in enumerate(d.items()):
            key = f"{which}{k}"
            items.append({"which": which, "key": key, "channel": ch, "code": int(c), "n": int(st.n)})
            arrays[key] = np.vstack([st.mean(), st.median(), st.sd(), st.sem()])
    meta = {"pysleep_state_spectra": 1, "settings": settings, "channels": res.channels, "units": res.units,
            "states": [list(s) for s in res.states], "bands": [list(b) for b in res.bands], "params": res.params,
            "counts": [[ch, int(c), d] for (ch, c), d in res.counts.items()], "items": items}
    arrays["meta"] = np.frombuffer(json.dumps(meta).encode("utf-8"), np.uint8)
    with open(path, "wb") as fh:
        np.savez_compressed(fh, **arrays)


def load(path: str):
    """-> (StateSpectra, réglages)."""
    import json
    z = np.load(path, allow_pickle=False)
    meta = json.loads(bytes(z["meta"]).decode("utf-8"))
    res = StateSpectra(z["freqs"], meta["channels"], meta["units"], [tuple(s) for s in meta["states"]],
                       [tuple(b) for b in meta["bands"]], params=meta.get("params", {}))
    for it in meta["items"]:
        a = z[it["key"]]
        st = FrozenStats(a[0], a[1], a[2], a[3], it["n"])
        (res.psd if it["which"] == "psd" else res.band)[(it["channel"], it["code"])] = st
    res.counts = {(ch, int(c)): d for ch, c, d in meta["counts"]}
    return res, meta.get("settings", {})


# ---------------------------------------------------------------------------
# Export Excel : feuilles au format long (R, pandas) + feuilles larges (graphiques Excel)
def to_xlsx(res: StateSpectra, path: str, settings: dict | None = None):
    from pysleep.io.xlsx import write_xlsx
    lab = {c: l for c, l, _col in res.states}
    order = sorted(res.psd, key=lambda k: (res.channels.index(k[0]) if k[0] in res.channels else 0, k[1]))
    spectra = [["channel", "unit", "state_code", "state", "freq_hz", "psd_mean", "psd_median", "psd_sd", "psd_sem",
                "n_windows"]]
    for ch, c in order:
        st = res.psd[(ch, c)]
        for f, m, md, sd, se in zip(res.freqs, st.mean(), st.median(), st.sd(), st.sem()):
            spectra.append([ch, res.units.get(ch, ""), c, lab.get(c, c), float(f), float(m), float(md), float(sd),
                            float(se), st.n])
    wide = [["freq_hz"] + [f"{ch} · {lab.get(c, c)}" for ch, c in order]]
    for i, f in enumerate(res.freqs):
        wide.append([float(f)] + [float(res.psd[k].mean()[i]) for k in order])
    bands = [["channel", "unit", "state_code", "state", "band", "f1_hz", "f2_hz", "power_mean", "power_median",
              "power_sd", "power_sem", "n_windows"]]
    for ch, c in order:
        st = res.band.get((ch, c))
        if st is None:
            continue
        for (bn, lo, hi), m, md, sd, se in zip(res.bands, st.mean(), st.median(), st.sd(), st.sem()):
            bands.append([ch, res.units.get(ch, ""), c, lab.get(c, c), bn, lo, hi, float(m), float(md), float(sd),
                          float(se), st.n])
    bwide = [["channel", "state"] + [b[0] for b in res.bands]]
    for ch, c in order:
        st = res.band.get((ch, c))
        if st is not None:
            bwide.append([ch, lab.get(c, c)] + [float(v) for v in st.mean()])
    counts = [["channel", "state_code", "state", "windows_total", "excluded_transition", "excluded_artefact",
               "excluded_gap", "windows_kept", "kept_minutes"]]
    w = res.params.get("window", 0) or 0
    for (ch, c), d in sorted(res.counts.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        counts.append([ch, c, lab.get(c, c), d["total"], d["transition"], d["artefact"], d["gap"], d["kept"],
                       round(d["kept"] * w / 60, 2)])
    info = [["setting", "value"]] + [[k, str(v)] for k, v in (settings or {}).items()] + \
        [[f"spectral.{k}", str(v)] for k, v in res.params.items()]
    write_xlsx(path, [("Spectra", spectra), ("Spectra (wide, mean)", wide), ("Bands", bands),
                      ("Bands (wide, mean)", bwide), ("Windows", counts), ("Settings", info)])


# ---------------------------------------------------------------------------
# Export (format long, pour R / tableur)
def to_csv(res: StateSpectra, path_prefix: str):
    """<préfixe>_spectra.csv (DSP), <préfixe>_bands.csv, <préfixe>_counts.csv."""
    import csv
    lab = {c: l for c, l, _col in res.states}
    with open(path_prefix + "_spectra.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["channel", "unit", "state_code", "state", "freq_hz", "psd_mean", "psd_median", "psd_sd",
                    "psd_sem", "n_windows"])
        for (ch, c), st in res.psd.items():
            for f, m, md, sd, se in zip(res.freqs, st.mean(), st.median(), st.sd(), st.sem()):
                w.writerow([ch, res.units.get(ch, ""), c, lab.get(c, c), f"{f:.4f}", f"{m:.6g}", f"{md:.6g}",
                            f"{sd:.6g}", f"{se:.6g}", st.n])
    with open(path_prefix + "_bands.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["channel", "unit", "state_code", "state", "band", "f1_hz", "f2_hz", "power_mean",
                    "power_median", "power_sd", "power_sem", "n_windows"])
        for (ch, c), st in res.band.items():
            for (bn, lo, hi), m, md, sd, se in zip(res.bands, st.mean(), st.median(), st.sd(), st.sem()):
                w.writerow([ch, res.units.get(ch, ""), c, lab.get(c, c), bn, lo, hi, f"{m:.6g}", f"{md:.6g}",
                            f"{sd:.6g}", f"{se:.6g}", st.n])
    with open(path_prefix + "_counts.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["channel", "state_code", "state", "windows_total", "excluded_transition", "excluded_artefact",
                    "excluded_gap", "windows_kept", "window_s"])
        for (ch, c), d in res.counts.items():
            w.writerow([ch, c, lab.get(c, c), d["total"], d["transition"], d["artefact"], d["gap"], d["kept"],
                        res.params.get("window")])
