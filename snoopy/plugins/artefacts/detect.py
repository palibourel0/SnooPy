"""Détection d'artefacts par fenêtres de 5 s, par état de vigilance.

Même méthode que le pipeline MATLAB StateSpectrum (ss_ComputeEpochFeatures /
ss_RejectArtefacts) :

1. Fenêtres : `epoch` s (5 par défaut) placées dans chaque épisode (bout) d'un même
   état de l'hypnogramme (mode « bout » : fenêtres pures), ou grille régulière (« grid »).
2. EEG filtré (facultatif) : Butterworth passe-haut, passe-bas ou passe-bande, aller-retour,
   sections du 2e ordre (par défaut passe-haut 0,5 Hz, ordre 10), lu par morceaux avec une
   marge pour absorber les effets de bord.
3. Caractéristiques par fenêtre :
   - VeDBA moyen (accéléromètre X Y Z : accélération - moyenne glissante de 2 s) ;
   - par voie EEG : |max|, RMS, fraction d'échantillons sur les butées du CAN ;
   - corrélation croisée normalisée entre toutes les paires de voies EEG
     (max |r| à ±0,1 s) : médiane sur les paires, et médiane par voie.
4. Rejet (bit k = raison k+1) :
     1 Données manquantes (trou entre fichiers, à `gap_guard` s près)
     2 Changement d'état dans la fenêtre (mode grid)
     3 VeDBA > seuil (mouvement)                         -> toutes les voies
     4 Amplitude : |max| > amp_abs ou RMS > seuil       -> la voie
     5 Plat / saturé                                     -> la voie
     6 Corrélation croisée élevée (artefact commun)     -> toutes les voies
     7 Corrélation faible avec les autres voies          -> la voie
     8 Trop de voies rejetées (>= max_bad_chan)          -> toutes les voies
   Seuils automatiques = médiane + K x 1,4826 x MAD sur toutes les fenêtres (par défaut :
   un même seuil pour tous les états), ou calculés dans chaque état (auto_per_state).
   Chaque critère 3 à 8 peut être désactivé (`use_*`, 4 = pic et RMS, 5 = plat et saturation) :
   il n'est alors ni calculé ni pris en compte. Les raisons 1 et 2 ne sont pas des critères
   d'artefact mais la validité de la fenêtre ; sans VeDBA, l'accéléromètre n'est pas lu (ses
   trous ne comptent donc pas comme données manquantes).
   L'hypnogramme est facultatif : sans lui, grille régulière de fenêtres.

Les temps sont en secondes depuis le début de l'enregistrement.
"""
from __future__ import annotations

import csv
import math
import warnings
from dataclasses import dataclass, field
from datetime import timedelta

import numpy as np
import scipy.signal as ss

REASONS = [  # (code, libellé, abréviation, couleur, description, portée)
    (1, "Missing", "MISS", "#8c8c8c", "overlaps missing data (gap between files)", "all"),
    (2, "Mixed state", "MIX", "#bf99e6", "window contains a state change", "all"),
    (3, "VeDBA", "VeDBA", "#f28c1a", "mean VeDBA above threshold (movement)", "all"),
    (4, "EEG amplitude", "AMP", "#d92626", "EEG peak or RMS amplitude above threshold", "channel"),
    (5, "Flat/Saturated", "FLAT", "#404040", "flat channel or ADC saturation", "channel"),
    (6, "High xcorr", "XC-HI", "#2673d9", "EEG channels too correlated (common-mode artefact)", "all"),
    (7, "Low xcorr", "XC-LO", "#1ab3bf", "channel poorly correlated with the others (bad electrode)", "channel"),
    (8, "Too many bad ch", "N-CH", "#991a73", "too many bad EEG channels", "all"),
]
SHORT = [r[2] for r in REASONS]
NAMES = [r[1] for r in REASONS]


@dataclass
class ArtefactParams:
    # fenêtres
    epoch: float = 5.0
    mode: str = "bout"                 # "bout" | "grid"
    min_purity: float = 1.0            # grid : fraction de la fenêtre dans l'état majoritaire
    t0: float | None = None            # limites d'analyse (s depuis le début) ; None = tout
    t1: float | None = None
    # filtrage / lecture
    use_filter: bool = True
    filter_type: str = "hp"            # "hp" | "lp" | "bp"
    hp_fc: float = 0.5                 # coupure basse (hp, bp), Hz
    lp_fc: float = 35.0                # coupure haute (lp, bp), Hz
    hp_order: int = 10                 # ordre du filtre, quel que soit son type
    pad: float = 30.0
    chunk: float = 1800.0
    # caractéristiques
    vedba_static: float = 2.0
    xc_lag: float = 0.1
    gap_guard: float = 2.0
    # critères pris en compte
    use_vedba: bool = True
    use_peak: bool = True              # |max| > amp_abs
    use_rms: bool = True               # RMS > médiane + rms_k x MAD
    use_flat: bool = True
    use_sat: bool = True
    use_xc_high: bool = True
    use_xc_low: bool = True
    use_max_bad: bool = True           # sans effet seul : compte les voies rejetées par les autres
    # seuils
    reject_mixed: bool = True
    auto_per_state: bool = False       # True : seuils automatiques calculés dans chaque état
    min_epochs_stats: int = 20
    vedba_thr: float | None = None     # g ; None = automatique
    vedba_k: float = 5.0
    vedba_ignore_states: tuple = ()
    amp_abs: float = 1500.0            # µV
    rms_k: float = 6.0
    flat_rms: float = 1.0              # µV
    sat_frac: float = 0.001
    xc_high_thr: float | None = None
    xc_high_k: float = 5.0
    xc_high_min: float = 0.90
    xc_low_thr: float | None = None
    xc_low_k: float = 5.0
    xc_low_ratio: float = 0.4
    max_bad_chan: int = 4

    @property
    def chan_criteria(self) -> bool:
        """Au moins un critère qui rejette une voie (nécessaire à « trop de voies rejetées »)."""
        return self.use_peak or self.use_rms or self.use_flat or self.use_sat or self.use_xc_low

    @property
    def use_xc(self) -> bool:
        return self.use_xc_high or self.use_xc_low

    def filter_spec(self) -> dict | None:
        """Réglages au format de l'opération « filter » de SnooPy ; None = pas de filtre."""
        if not self.use_filter:
            return None
        f = {"hp": {"f1": self.hp_fc}, "lp": {"f1": self.lp_fc}, "bp": {"f1": self.hp_fc, "f2": self.lp_fc}}
        return {"type": self.filter_type, **f[self.filter_type], "order": int(self.hp_order)}


def check_params(p: ArtefactParams, fs: float, n_eeg: int, n_acc: int) -> str | None:
    """Ce qui empêche la détection (message traduit), ou None. fs : fréquence la plus basse des voies EEG."""
    from snoopy.plugin import tr
    if not (p.use_vedba or p.use_xc_high or p.chan_criteria):
        if p.use_max_bad:
            return tr("« Voies mauvaises » compte les voies rejetées par les autres critères : cochez-en au moins un autre.")
        return tr("Aucun critère n'est coché : cochez au moins un critère de rejet.")
    if p.use_vedba and not n_acc and not (p.use_xc_high or p.chan_criteria):
        return tr("Le VeDBA est le seul critère coché : choisissez les 3 axes de l'accéléromètre.")
    if n_eeg < 1:
        return tr("Choisissez au moins une voie EEG.")
    if p.use_xc and n_eeg < 2:
        return tr("Les critères de corrélation demandent au moins 2 voies EEG.")
    f = p.filter_spec()
    if f is not None:
        fcs = [f["f1"], f["f2"]] if f["type"] == "bp" else [f["f1"]]
        if min(fcs) <= 0:
            return tr("La fréquence de coupure doit être positive.")
        if f["type"] == "bp" and f["f1"] >= f["f2"]:
            return tr("Passe-bande : la fréquence basse ({a} Hz) doit être inférieure à la fréquence haute ({b} Hz).").format(
                a=f"{f['f1']:g}", b=f"{f['f2']:g}")
        if max(fcs) >= fs / 2:
            return tr("Fréquence de coupure {a} Hz trop haute : elle doit être inférieure à {b} Hz, la moitié de la "
                      "fréquence d'échantillonnage des voies EEG ({c} Hz).").format(
                a=f"{max(fcs):g}", b=f"{fs / 2:g}", c=f"{fs:g}")
    return None


@dataclass
class Windows:
    t0: np.ndarray                     # début de chaque fenêtre (s)
    state: np.ndarray                  # code d'état
    purity: np.ndarray
    epoch: float

    @property
    def mixed(self):
        return self.purity < 1.0 - 1e-9


@dataclass
class Features:
    vedba: np.ndarray                  # (nW,) g
    maxabs: np.ndarray                 # (nE, nW) µV
    rms: np.ndarray                    # (nE, nW) µV
    satfrac: np.ndarray                # (nE, nW)
    xc: np.ndarray                     # (nPair, nW)
    missing: np.ndarray                # (nW,) bool
    pairs: np.ndarray                  # (nPair, 2)
    chan_names: list = field(default_factory=list)


@dataclass
class Rejection:
    bits: np.ndarray                   # (nE, nW) uint8, bit k = raison k+1
    epoch_bits: np.ndarray             # (nW,) uint8 (raisons qui touchent toutes les voies)
    epoch_bad: np.ndarray              # (nW,) bool
    chan_bad: np.ndarray               # (nE, nW) bool  (vrai = voie exclue dans cette fenêtre)
    xc_median: np.ndarray
    xc_chan: np.ndarray
    thr: dict                          # seuils appliqués à chaque fenêtre
    summary: list                      # lignes par état

    @property
    def any_bad(self):
        return self.chan_bad.any(axis=0)


# ---------------------------------------------------------------------------
# 1. fenêtres
def grid_windows(duration: float, p: ArtefactParams) -> Windows:
    """Sans hypnogramme : fenêtres de `epoch` s jointives de t0 (0) à t1 (fin), un seul « état » 0."""
    a = max(0.0, p.t0 or 0.0)
    b = min(duration, p.t1) if p.t1 is not None else duration
    n = max(0, int(math.floor(round((b - a) / p.epoch, 9))))
    t0 = a + np.arange(n) * p.epoch
    return Windows(t0, np.zeros(n, int), np.ones(n), p.epoch)


def define_windows(track, p: ArtefactParams) -> Windows:
    """track : EpochTrack (hypnogramme, `values` à `rate` Hz depuis `origin`)."""
    v = np.asarray(track.values)
    rate, origin = float(track.rate), float(track.origin)
    L = int(round(p.epoch * rate))
    if L < 1 or len(v) < L:
        return Windows(np.zeros(0), np.zeros(0, int), np.zeros(0), p.epoch)
    if p.mode == "grid":
        n = len(v) // L
        M = v[:n * L].reshape(n, L)
        st = np.array([np.bincount(r - r.min()).argmax() + r.min() for r in M])
        idx = np.arange(n) * L
        pur = (M == st[:, None]).mean(axis=1)
    else:
        cut = np.flatnonzero(np.diff(v)) + 1
        starts = np.concatenate([[0], cut])
        lens = np.diff(np.concatenate([starts, [len(v)]]))
        nwin = lens // L
        keep = nwin > 0
        starts, nwin = starts[keep], nwin[keep]
        tot = int(nwin.sum())
        first = np.repeat(np.cumsum(nwin) - nwin, nwin)
        idx = np.repeat(starts, nwin) + (np.arange(tot) - first) * L
        st = v[idx]
        pur = np.ones(tot)
    t0 = origin + idx / rate
    m = np.ones(len(t0), bool)
    if p.t0 is not None:
        m &= t0 >= p.t0
    if p.t1 is not None:
        m &= t0 + p.epoch <= p.t1
    return Windows(t0[m], st[m].astype(int), pur[m], p.epoch)


# ---------------------------------------------------------------------------
# 2-3. lecture + caractéristiques
def eeg_scale(ch) -> float:
    """Facteur vers µV d'après l'unité de la voie."""
    from snoopy.plugin import parse_unit
    u = (ch.unit or "").strip()
    if not u:
        return 1e6
    canon, _, _, inh = parse_unit(u)                     # V, v, mV, µV, uV, nV
    return inh / 1e-6 if canon == "V" else 1.0


def _movmean_nan(x, w):
    """Moyenne glissante centrée (fenêtre w, comme movmean MATLAB), NaN ignorés."""
    n = len(x)
    lo, hi = w // 2, w - w // 2 - 1
    ok = ~np.isnan(x)
    c = np.concatenate([np.zeros((1,) + x.shape[1:]), np.cumsum(np.where(ok, x, 0.0), axis=0)])
    k = np.concatenate([np.zeros((1,) + x.shape[1:]), np.cumsum(ok, axis=0)])
    a = np.clip(np.arange(n) - lo, 0, n)
    b = np.clip(np.arange(n) + hi + 1, 0, n)
    with np.errstate(invalid="ignore", divide="ignore"):
        return (c[b] - c[a]) / (k[b] - k[a])


def _read(chans, t_a, t_b, fs):
    """Lecture [t_a, t_b) de voies de même fréquence -> (s0, données (n, nC) float64)."""
    s0 = int(math.floor(t_a * fs))
    s1 = int(math.ceil(t_b * fs))
    s0c = max(0, s0)
    cols = [c.read(s0c, s1).astype(np.float64) for c in chans]
    x = np.column_stack(cols) if cols else np.zeros((s1 - s0c, 0))
    if s0c > s0:                                           # avant le début : NaN
        x = np.vstack([np.full((s0c - s0, x.shape[1]), np.nan), x])
    return s0, x


def _rails(ch):
    """Valeurs physiques (lo, hi) des butées du CAN de la voie (None si inconnues)."""
    try:
        kind = ch.group.dtype
        if kind == "int24":
            lo, hi = -(1 << 23), (1 << 23) - 1
        elif kind == "uint24":
            lo, hi = 0, (1 << 24) - 1
        else:
            dt = np.dtype(kind)
            if dt.kind not in "iu":
                return None
            lo, hi = np.iinfo(dt).min, np.iinfo(dt).max
        return tuple(sorted((lo * ch.scale + ch.offset, hi * ch.scale + ch.offset)))
    except (AttributeError, ValueError, TypeError):
        return None


def compute_features(eeg_chans, acc_chans, win: Windows, p: ArtefactParams, progress=None, cancel=None) -> Features:
    """eeg_chans / acc_chans : io.base.Channel (même fréquence dans chaque liste)."""
    fs = eeg_chans[0].fs
    if any(abs(c.fs - fs) > 1e-9 for c in eeg_chans):
        raise ValueError("Les voies EEG doivent avoir la même fréquence d'échantillonnage")
    fa = acc_chans[0].fs if acc_chans else None
    if acc_chans and any(abs(c.fs - fa) > 1e-9 for c in acc_chans):
        raise ValueError("Les voies de l'accéléromètre doivent avoir la même fréquence d'échantillonnage")
    nE, nW = len(eeg_chans), len(win.t0)
    nS = int(round(p.epoch * fs))
    scl = np.array([eeg_scale(c) for c in eeg_chans])
    rails = [_rails(c) for c in eeg_chans]
    if not p.use_vedba:
        acc_chans = []
    spec = p.filter_spec()
    need_rms = p.use_rms or p.use_flat
    need_eeg = p.use_peak or need_rms or p.use_xc           # critères calculés sur le signal filtré
    sos = None
    if spec is not None and need_eeg:
        from snoopy.plugin import filter_sos
        sos = filter_sos(spec, fs)
    pairs = np.array([(i, j) for i in range(nE) for j in range(i + 1, nE)], int).reshape(-1, 2)
    L = int(round(p.xc_lag * fs))
    nfft = 1 << int(math.ceil(math.log2(2 * nS - 1)))
    lag_ix = np.r_[0:L + 1, nfft - L:nfft]

    F = Features(vedba=np.full(nW, np.nan), maxabs=np.full((nE, nW), np.nan), rms=np.full((nE, nW), np.nan),
                 satfrac=np.full((nE, nW), np.nan), xc=np.full((len(pairs), nW), np.nan), missing=np.zeros(nW, bool),
                 pairs=pairs, chan_names=[c.name for c in eeg_chans])
    if nW == 0:
        return F
    chunk_id = np.floor((win.t0 - win.t0[0]) / p.chunk).astype(np.int64)
    bounds = np.flatnonzero(np.diff(chunk_id)) + 1
    groups = np.split(np.arange(nW), bounds)
    for gi, ix in enumerate(groups):
        if cancel is not None and cancel():
            raise InterruptedError
        t_a, t_b = win.t0[ix[0]], win.t0[ix[-1]] + p.epoch
        # ---------------- EEG
        s0, raw = _read(eeg_chans, t_a - p.pad, t_b + p.pad, fs)
        nan = np.isnan(raw)
        nanrow = nan.any(axis=1)
        nx = len(raw)
        g = int(round(p.gap_guard * fs))
        guard = np.convolve(nanrow.astype(float), np.ones(2 * g + 1), mode="same") > 0 if g > 0 else nanrow
        rel = np.round((win.t0[ix] - s0 / fs) * fs).astype(np.int64)
        I = np.clip(rel[:, None] + np.arange(nS)[None, :], 0, nx - 1)            # (nWc, nS)
        F.missing[ix] = guard[I].any(axis=1) | (rel < 0) | (rel + nS > nx)
        if p.use_sat:
            sat = np.zeros_like(nan)
            for c, r in enumerate(rails):
                if r is not None:
                    lo, hi = r
                    tol = 0.0005 * (hi - lo)              # comme MATLAB : |v| >= 0.999 x demi-plage
                    with np.errstate(invalid="ignore"):
                        sat[:, c] = (raw[:, c] <= lo + tol) | (raw[:, c] >= hi - tol)
            F.satfrac[:, ix] = sat[I].mean(axis=1).T
        if need_eeg:
            x = raw * scl
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)     # voie sans données -> NaN
                med = np.nanmedian(x, axis=0)
            x = x - np.nan_to_num(med)
            x[nan] = 0.0
            if sos is not None and len(x) > 3 * (2 * len(sos) + 1):
                x = ss.sosfiltfilt(sos, x, axis=0)
            E = x[I]                                                             # (nWc, nS, nE)
            E = E - E.mean(axis=1, keepdims=True)
            if p.use_peak:
                F.maxabs[:, ix] = np.abs(E).max(axis=1).T
            if need_rms or p.use_xc:
                sd = E.std(axis=1)                                               # (nWc, nE)
            if need_rms:
                F.rms[:, ix] = sd.T
            if p.use_xc:
                Z = E / np.where(sd > 0, sd, np.inf)[:, None, :]
                Zf = np.fft.rfft(Z, nfft, axis=1)
                for k, (i, j) in enumerate(pairs):
                    r = np.fft.irfft(Zf[:, :, i] * np.conj(Zf[:, :, j]), nfft, axis=1) / nS
                    F.xc[k, ix] = np.abs(r[:, lag_ix]).max(axis=1)
        # ---------------- VeDBA
        if acc_chans:
            sa, a = _read(acc_chans, t_a - p.pad, t_b + p.pad, fa)
            static = _movmean_nan(a, max(1, int(round(p.vedba_static * fa))))
            vd = np.sqrt(np.sum((a - static) ** 2, axis=1))
            nA = int(round(p.epoch * fa))
            ra = np.round((win.t0[ix] - sa / fa) * fa).astype(np.int64)
            Ia = np.clip(ra[:, None] + np.arange(nA)[None, :], 0, len(vd) - 1)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)       # fenêtre sans données -> NaN
                F.vedba[ix] = np.nanmean(vd[Ia], axis=1)
            ga = int(round(p.gap_guard * fa))
            an = np.isnan(a).any(axis=1)
            aguard = np.convolve(an.astype(float), np.ones(2 * ga + 1), mode="same") > 0 if ga > 0 else an
            F.missing[ix] |= aguard[Ia].any(axis=1)
        if progress is not None:
            progress((gi + 1) / len(groups))
    return F


# ---------------------------------------------------------------------------
# 4. rejet
def reject(F: Features, win: Windows, p: ArtefactParams, labels: dict | None = None) -> Rejection:
    nE, nW = F.rms.shape
    state = win.state
    valid = ~F.missing
    codes = np.unique(state)

    def rb(x, k):
        x = x[np.isfinite(x)]
        if len(x) == 0:
            return np.nan
        med = np.median(x)
        return med + k * 1.4826 * np.median(np.abs(x - med))

    def auto(x, fixed, k, lo, hi):
        if fixed is not None:
            return np.full(nW, float(fixed))
        thr = np.full(nW, rb(x[valid], k))
        if p.auto_per_state:
            per, small = [], np.zeros(nW, bool)
            for s in codes:
                m = state == s
                v = x[m & valid]
                if np.isfinite(v).sum() >= p.min_epochs_stats:
                    t = rb(v, k)
                    thr[m] = t
                    per.append(t)
                else:
                    small |= m
            if per:
                thr[small] = max(per) if k >= 0 else min(per)
        return np.clip(thr, lo, hi)

    miss = F.missing.copy()
    mixed = (win.purity < p.min_purity - 1e-9) & p.reject_mixed
    # critère désactivé : aucun rejet, seuil NaN
    none, none_ch = np.zeros(nW, bool), np.zeros((nE, nW), bool)
    nan, nan_ch = np.full(nW, np.nan), np.full((nE, nW), np.nan)
    T = {"vedba": nan, "xc_high": nan, "rms_high": nan_ch, "xc_low": nan_ch}
    vedba, xc_high, amp, flat, xc_low, too_many = none, none, none_ch, none_ch, none_ch, none
    xc_med, xc_ch = nan, nan_ch
    with np.errstate(invalid="ignore"):
        if p.use_vedba:
            T["vedba"] = auto(F.vedba, p.vedba_thr, p.vedba_k, 0, np.inf)
            vedba = (F.vedba > T["vedba"]) & ~np.isin(state, list(p.vedba_ignore_states))
        if p.use_xc:
            xc_med = np.median(F.xc, axis=0) if len(F.xc) else np.zeros(nW)
        if p.use_xc_high:
            T["xc_high"] = auto(xc_med, p.xc_high_thr, p.xc_high_k, p.xc_high_min, 0.995)
            xc_high = xc_med > T["xc_high"]
        if p.use_peak:
            amp = F.maxabs > p.amp_abs
        if p.use_rms:
            T["rms_high"] = np.vstack([auto(F.rms[c], None, p.rms_k, 0, np.inf) for c in range(nE)])
            amp = amp | (F.rms > T["rms_high"])
        if p.use_flat:
            flat = F.rms < p.flat_rms
        if p.use_sat:
            flat = flat | (F.satfrac > p.sat_frac)
        if p.use_xc:
            xc_ch = np.zeros((nE, nW))
            for c in range(nE):
                sel = (F.pairs == c).any(axis=1)
                xc_ch[c] = np.median(F.xc[sel], axis=0) if sel.any() else 1.0
        if p.use_xc_low:
            T["xc_low"] = np.vstack([auto(xc_ch[c], p.xc_low_thr, -p.xc_low_k, 0, 1) for c in range(nE)])
            xc_low = xc_ch < T["xc_low"]
            if p.xc_low_ratio > 0 and nE > 2:
                for c in range(nE):
                    others = np.median(np.delete(xc_ch, c, axis=0), axis=0)
                    xc_low[c] |= xc_ch[c] < p.xc_low_ratio * others

    chan_bad = (amp | flat | xc_low) & ~miss
    if p.use_max_bad:
        too_many = chan_bad.sum(axis=0) >= p.max_bad_chan
    epoch_bad = miss | mixed | vedba | xc_high | too_many
    eb = (miss * 1 | mixed * 2 | vedba * 4 | xc_high * 32 | too_many * 128).astype(np.uint8)
    bits = (np.broadcast_to(eb, (nE, nW)) | ((amp & ~miss) * 8) | ((flat & ~miss) * 16)
            | ((xc_low & ~miss) * 64)).astype(np.uint8)

    summary = []
    for s in codes:
        m = state == s
        i1 = np.flatnonzero(m)[0]
        row = {"state": "all" if labels is None else _state_label(labels, s), "code": int(s), "n_windows": int(m.sum()),
               "window_rej_pct": 100 * float(epoch_bad[m].mean()),
               "chan_window_rej_pct": 100 * float((epoch_bad[m] | chan_bad[:, m]).mean()),
               "vedba_thr_g": float(T["vedba"][i1]), "xc_high_thr": float(T["xc_high"][i1])}
        for k, sh in enumerate(SHORT):
            row[f"pct_{sh}"] = 100 * float(((bits[:, m] >> k) & 1).any(axis=0).mean())
        summary.append(row)
    return Rejection(bits, eb, epoch_bad, epoch_bad[None, :] | chan_bad, xc_med, xc_ch, T, summary)


# ---------------------------------------------------------------------------
# sorties
def _bits_list(b):
    return [k for k in range(8) if (int(b) >> k) & 1]


def _state_label(labels, code):
    """Libellé d'état ; labels None = analyse sans hypnogramme -> ""."""
    if labels is None:
        return ""
    return labels.get(int(code), str(int(code)))


def _comment(lab, ks):
    r = "+".join(SHORT[k] for k in ks)
    return f"{lab} | {r}" if lab else r


def to_events(win: Windows, R: Rejection, chan_names, labels: dict | None = None, merge=True):
    """[(début, fin, code 1..8, voie ("" = toutes), commentaire)] ; fenêtres contiguës de même
    raison / voie / commentaire fusionnées."""
    ev = []
    for w in np.flatnonzero(R.any_bad):
        a = float(win.t0[w])
        lab = _state_label(labels, win.state[w])
        if R.epoch_bad[w]:
            ks = _bits_list(R.epoch_bits[w])
            ev.append((a, a + win.epoch, ks[0] + 1, "", _comment(lab, ks)))
        else:
            for c in np.flatnonzero(R.chan_bad[:, w]):
                ks = _bits_list(R.bits[c, w])
                ev.append((a, a + win.epoch, ks[0] + 1, chan_names[c], _comment(lab, ks)))
    if not merge or not ev:
        return ev
    ev.sort(key=lambda e: (e[3], e[2], e[0]))
    out = [list(ev[0])]
    for e in ev[1:]:
        o = out[-1]
        if e[3] == o[3] and e[2] == o[2] and e[4] == o[4] and abs(e[0] - o[1]) < 1e-6:
            o[1] = e[1]
        else:
            out.append(list(e))
    out.sort(key=lambda e: e[0])
    return [tuple(e) for e in out]


def write_csv(path, win: Windows, R: Rejection, chan_names, rec_start, labels: dict | None = None):
    """Une ligne par fenêtre rejetée, heure absolue (même format que l'export MATLAB)."""
    def iso(s):
        if rec_start is None:
            return ""
        t = rec_start + timedelta(milliseconds=round(s * 1000))
        return t.replace(tzinfo=None).isoformat(timespec="milliseconds")

    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Window", "StartDateTime", "EndDateTime", "Start_s", "End_s", "State", "Scope", "Reasons",
                    "BadChannels", "ChannelReasons"])
        for i in np.flatnonzero(R.any_bad):
            a = float(win.t0[i])
            eb = set(_bits_list(R.epoch_bits[i]))
            allb = set()
            for c in range(R.bits.shape[0]):
                allb |= set(_bits_list(R.bits[c, i]))
            chr_ = []
            for c in np.flatnonzero(R.chan_bad[:, i]):
                cb = [k for k in _bits_list(R.bits[c, i]) if k not in eb]
                if cb:
                    chr_.append(f"{chan_names[c]}:" + "+".join(SHORT[k] for k in cb))
            w.writerow([i + 1, iso(a), iso(a + win.epoch), f"{a:.3f}", f"{a + win.epoch:.3f}",
                        _state_label(labels, win.state[i]),
                        "all channels" if R.epoch_bad[i] else "channels",
                        "+".join(SHORT[k] for k in sorted(allb)),
                        " ".join(chan_names[c] for c in np.flatnonzero(R.chan_bad[:, i])), "; ".join(chr_)])


def detect(rec, hyp_track, eeg_names, acc_names, p: ArtefactParams, progress=None, cancel=None):
    """Tout le traitement sur un enregistrement SnooPy -> (fenêtres, caractéristiques, rejet, événements).
    hyp_track None : grille régulière de fenêtres sur [t0, t1] (pas d'état)."""
    eeg = [rec.channel(n) for n in eeg_names]
    acc = [rec.channel(n) for n in acc_names] if p.use_vedba else []
    err = check_params(p, min((c.fs for c in eeg), default=0.0), len(eeg), len(acc))
    if err:
        raise ValueError(err)
    if hyp_track is None:
        labels = None
        win = grid_windows(rec.duration, p)
    else:
        labels = {s.code: s.label for s in hyp_track.states}
        win = define_windows(hyp_track, p)
    F = compute_features(eeg, acc, win, p, progress, cancel)
    R = reject(F, win, p, labels)
    ev = to_events(win, R, eeg_names, labels)
    return win, F, R, ev
