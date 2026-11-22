"""Scorage automatique des états de vigilance (rongeur) : descripteurs par époque,
Random Forest, puis lissage temporel par HMM (décodage de Viterbi).

Principes (voir la discussion de conception) :
  * indépendant de la fréquence d'échantillonnage : EEG / EMG / accéléromètre
    rééchantillonnés à FS_COMMON (128 Hz) ; spectres sur une grille en Hz ;
  * EEG : spectre complet (log-DSP multitaper 0,5–45 Hz, pas 1 Hz) + composante
    apériodique 1/f (pente, décalage sur 20–40 Hz) ; moyenne des voies EEG ;
  * EMG : log-puissance 20–45 Hz, EMG relatif à son niveau local (±2,5 min), twitches ;
  * accéléromètre : posture (gravité, passe-bas) et mouvement ;
  * résolution : fenêtre spectrale de 5 s glissant par pas de 1 s -> une décision par seconde ;
  * épisodes brefs (éveil actif de 1 s) : EMG et mouvement mesurés sur la seconde elle-même ;
  * contexte : moyennes glissantes sur ±7 s ;
  * normalisation par enregistrement : z-score robuste (médiane / écart interquartile) ;
  * Random Forest pondéré (classes rares : PS) ; HMM : transitions apprises avec un
    pseudo-compte (AUCUNE transition interdite), émissions = probabilités / a priori,
    force du lissage réglable ; confiance = probabilité a posteriori (forward-backward).

Les fichiers de données ne sont jamais modifiés.
"""
from __future__ import annotations

import numpy as np
from scipy import signal as ss

FS_COMMON = 128.0
EEG_F = np.arange(0.5, 45.01, 1.0)          # centres des bandes de 1 Hz (0,5–45 Hz)
EMG_BANDS = [(20, 25), (25, 30), (30, 35), (35, 40), (40, 45)]
APER_RANGE = (20.0, 40.0)


# ---------------------------------------------------------------------------
# voies
def find_channels(rec):
    """EEG (toutes les voies « eeg… »), EMG, accéléromètre X/Y/Z (noms insensibles à la casse)."""
    chans = [c for g in rec.groups for c in g.channels]
    eeg = [c for c in chans if c.name.lower().startswith("eeg")]
    emg = next((c for c in chans if c.name.lower().startswith("emg")), None)
    acc = [next((c for c in chans if c.name.lower().startswith(f"acc{a}")), None) for a in "xyz"]
    if not eeg or emg is None:
        raise ValueError("voies EEG / EMG introuvables")
    return eeg, emg, (acc if all(acc) else None)


def _read_common(ch, s0_sec, s1_sec):
    """Signal [s0, s1) (s) rééchantillonné à FS_COMMON (filtre anti-repliement polyphase)."""
    fs = ch.fs
    a, b = int(round(s0_sec * fs)), int(round(s1_sec * fs))
    x = np.asarray(ch.read(max(0, a), min(ch.n_samples, b)), np.float64)
    if a < 0 or b > ch.n_samples:                       # bords : complète par NaN
        x = np.concatenate([np.full(max(0, -a), np.nan), x, np.full(max(0, b - ch.n_samples), np.nan)])
    bad = ~np.isfinite(x)
    if bad.any():
        x = np.where(bad, np.nanmedian(x) if (~bad).any() else 0.0, x)
    if abs(fs - FS_COMMON) > 1e-6:
        from fractions import Fraction
        fr = Fraction(FS_COMMON / fs).limit_denominator(64)
        x = ss.resample_poly(x, fr.numerator, fr.denominator)
    n = int(round((s1_sec - s0_sec) * FS_COMMON))
    return x[:n] if len(x) >= n else np.pad(x, (0, n - len(x)), mode="edge")


# ---------------------------------------------------------------------------
# descripteurs bruts (avant normalisation)
def raw_features(rec, win=5.0, step=1.0, origin=0.0, block_h=1.0, progress=None):
    """Descripteurs sur une fenêtre glissante : fenêtre de `win` s (résolution spectrale),
    une décision tous les `step` s (résolution du scorage, 1 s par défaut). La décision k
    est centrée sur la seconde [origin + k·step, origin + (k+1)·step).
    Renvoie la matrice (n, n_descripteurs) et les noms."""
    eeg, emg, acc = find_channels(rec)
    n_tot = int((rec.duration - origin) // step)
    ns = int(round(win * FS_COMMON))
    sst = int(round(step * FS_COMMON))
    pad = (win - step) / 2                               # la fenêtre déborde de la seconde de chaque côté
    tapers = ss.windows.dpss(ns, 2.0, 3)                 # multitaper NW = 2, 3 tapers
    f = np.fft.rfftfreq(ns, 1 / FS_COMMON)
    eeg_bins = [(f >= c - 0.5) & (f < c + 0.5) for c in EEG_F]
    emg_bins = [(f >= a_) & (f < b_) for a_, b_ in EMG_BANDS]
    am = (f >= APER_RANGE[0]) & (f <= APER_RANGE[1])
    lf = np.log10(f[am])
    sos_hp_emg = ss.butter(4, 20.0, "highpass", fs=FS_COMMON, output="sos")
    sos_lp_acc = ss.butter(2, 0.5, "lowpass", fs=FS_COMMON, output="sos")
    sos_hp_acc = ss.butter(2, 1.0, "highpass", fs=FS_COMMON, output="sos")
    per_block = max(1, int(block_h * 3600 // step))
    sub_n = int(FS_COMMON // 4)                          # sous-fenêtres de 250 ms (twitches)
    rows = []
    for k0 in range(0, n_tot, per_block):
        k1 = min(n_tot, k0 + per_block)
        m = k1 - k0
        t0 = origin + k0 * step - pad
        t1 = origin + k1 * step + pad

        def ep(x):
            return np.lib.stride_tricks.sliding_window_view(x, ns)[::sst][:m]

        def psd(seg):
            seg = seg - seg.mean(axis=1, keepdims=True)
            acc_ = np.zeros((m, len(f)))
            for tp in tapers:
                acc_ += np.abs(np.fft.rfft(seg * tp, axis=1)) ** 2
            return 2 * acc_ / len(tapers) / FS_COMMON
        # EEG : moyenne des log-spectres des voies
        logp = np.mean([np.log10(psd(ep(_read_common(c, t0, t1))) + 1e-30) for c in eeg], axis=0)
        P = 10 ** logp
        eegb = np.stack([np.log10(P[:, bb].mean(axis=1) + 1e-30) for bb in eeg_bins], axis=1)
        del P
        # 1/f : régression log-log sur 20–40 Hz
        y = logp[:, am]
        X = np.vstack([lf, np.ones_like(lf)]).T
        coef, *_ = np.linalg.lstsq(X, y.T, rcond=None)
        slope, offset = coef[0], coef[1]
        del logp, y
        theta = (EEG_F >= 6) & (EEG_F <= 9)
        delta = (EEG_F >= 1) & (EEG_F <= 4)
        th_peak = eegb[:, theta].max(axis=1) - eegb[:, (EEG_F >= 2) & (EEG_F <= 15)].mean(axis=1)
        th_freq = EEG_F[theta][np.argmax(eegb[:, theta], axis=1)]
        td = eegb[:, theta].mean(axis=1) - eegb[:, delta].mean(axis=1)
        # EMG
        xm = _read_common(emg, t0, t1)
        Pm = psd(ep(xm))
        emgb = np.stack([np.log10(Pm[:, bb].mean(axis=1) + 1e-30) for bb in emg_bins], axis=1)
        hp = ep(ss.sosfiltfilt(sos_hp_emg, xm))
        usable = (ns // sub_n) * sub_n
        sub = hp[:, :usable].reshape(m, -1, sub_n)
        rms = np.sqrt((sub ** 2).mean(axis=2))
        emg_rms = np.log10(np.sqrt((hp ** 2).mean(axis=1)) + 1e-30)
        c0 = int(round(pad * FS_COMMON))                 # la seconde décidée, au centre de la fenêtre
        emg_1s = np.log10(np.sqrt((hp[:, c0:c0 + sst] ** 2).mean(axis=1)) + 1e-30)
        twitch = np.log10((np.percentile(rms, 95, axis=1) + 1e-30) / (np.median(rms, axis=1) + 1e-30))
        cols = [eegb, slope[:, None], offset[:, None], th_peak[:, None], th_freq[:, None], td[:, None],
                emgb, emg_rms[:, None], twitch[:, None], emg_1s[:, None]]
        # accéléromètre : posture (gravité) et mouvement
        if acc is not None:
            xa = np.stack([_read_common(c, t0, t1) for c in acc])
            g = ss.sosfiltfilt(sos_lp_acc, xa, axis=1)
            gm = np.stack([ep(g[i]).mean(axis=1) for i in range(3)], axis=1)
            gn = gm / (np.linalg.norm(gm, axis=1, keepdims=True) + 1e-12)
            mv = np.sqrt(sum(ss.sosfiltfilt(sos_hp_acc, xa[i]) ** 2 for i in range(3)))
            mw = ep(mv)
            move = np.log10(mw.mean(axis=1) + 1e-12)
            move_frac = (mw > 0.02).mean(axis=1)
            move_1s = np.log10(mw[:, c0:c0 + sst].mean(axis=1) + 1e-12)
            cols += [gn, move[:, None], move_frac[:, None], move_1s[:, None]]
        rows.append(np.hstack(cols).astype(np.float32))
        if progress:
            progress(k1 / n_tot)
    F = np.vstack(rows)
    names = ([f"eeg_{c:g}Hz" for c in EEG_F] + ["aper_slope", "aper_offset", "theta_peak", "theta_freq",
             "theta_delta"] + [f"emg_{a_}-{b_}Hz" for a_, b_ in EMG_BANDS] + ["emg_rms", "emg_twitch", "emg_1s"])
    if acc is not None:
        names += ["grav_x", "grav_y", "grav_z", "move", "move_frac", "move_1s"]
    return F, names


def finish_features(F, names, step=1.0, emg_ref_s=300.0, ctx_s=15.0):
    """Normalisation par enregistrement + EMG relatif (±emg_ref_s/2) + contexte (±ctx_s/2)."""
    F = np.array(F, np.float64)
    med = np.nanmedian(F, axis=0)
    iqr = np.nanpercentile(F, 75, axis=0) - np.nanpercentile(F, 25, axis=0)
    Z = (F - med) / np.where(iqr > 1e-12, iqr, 1.0)
    # EMG relatif : niveau local moins la médiane des ±2,5 min autour
    i = names.index("emg_rms")
    w = max(3, int(emg_ref_s / step)) | 1
    from scipy.ndimage import median_filter, uniform_filter1d
    rel = Z[:, i] - median_filter(Z[:, i], size=w, mode="nearest")
    # contexte : moyennes glissantes de quelques descripteurs clés
    keys = [names.index(n) for n in ("theta_delta", "aper_slope", "emg_rms", "emg_twitch")
            if n in names] + ([names.index("move")] if "move" in names else [])
    keys += [names.index(f"eeg_{c:g}Hz") for c in (1.5, 2.5, 7.5, 12.5)]
    ctx = uniform_filter1d(Z[:, keys], max(1, int(ctx_s / step)), axis=0, mode="nearest")
    out = np.hstack([Z, rel[:, None], ctx])
    out_names = names + ["emg_rel"] + [f"ctx_{names[k]}" for k in keys]
    return np.nan_to_num(out).astype(np.float32), out_names


def features(rec, win=5.0, step=1.0, origin=0.0, progress=None):
    F, names = raw_features(rec, win, step, origin, progress=progress)
    return finish_features(F, names, step)


# ---------------------------------------------------------------------------
# HMM
def transitions(labels_list, n_states, pseudo=1.0):
    """Matrice de transition apprise (époque -> époque) avec pseudo-compte : aucune nulle."""
    C = np.full((n_states, n_states), float(pseudo))
    for y in labels_list:
        y = np.asarray(y)
        ok = (y[:-1] >= 0) & (y[1:] >= 0)
        np.add.at(C, (y[:-1][ok], y[1:][ok]), 1.0)
    return C / C.sum(axis=1, keepdims=True)


def viterbi(proba, prior, A, strength=1.0):
    """Séquence la plus probable. proba : (n, S) du classifieur ; prior : (S,) ;
    A : transitions ; strength : poids des transitions (0 = classifieur seul)."""
    logB = np.log(np.maximum(proba, 1e-6)) - np.log(np.maximum(prior, 1e-6))
    logA = strength * np.log(A)
    n, S = logB.shape
    delta = np.empty((n, S))
    psi = np.zeros((n, S), np.int32)
    delta[0] = np.log(np.maximum(prior, 1e-6)) + logB[0]
    for t in range(1, n):
        cand = delta[t - 1][:, None] + logA
        psi[t] = np.argmax(cand, axis=0)
        delta[t] = cand[psi[t], np.arange(S)] + logB[t]
    path = np.empty(n, np.int32)
    path[-1] = int(np.argmax(delta[-1]))
    for t in range(n - 2, -1, -1):
        path[t] = psi[t + 1, path[t + 1]]
    return path


def posterior(proba, prior, A, strength=1.0):
    """Probabilités a posteriori (forward-backward, normalisé) : confiance par époque."""
    B = np.maximum(proba, 1e-6) / np.maximum(prior, 1e-6)
    A_ = A ** strength
    A_ = A_ / A_.sum(axis=1, keepdims=True)
    n, S = B.shape
    fw = np.empty((n, S))
    fw[0] = prior * B[0]
    fw[0] /= fw[0].sum()
    for t in range(1, n):
        fw[t] = (fw[t - 1] @ A_) * B[t]
        fw[t] /= fw[t].sum()
    bw = np.ones((n, S))
    for t in range(n - 2, -1, -1):
        bw[t] = A_ @ (B[t + 1] * bw[t + 1])
        bw[t] /= bw[t].sum()
    post = fw * bw
    return post / post.sum(axis=1, keepdims=True)


# ---------------------------------------------------------------------------
# modèle
class AutoScorer:
    """Random Forest + HMM. Étiquettes : indices d'état 0..S-1 (-1 = non scoré)."""

    def __init__(self, states, n_trees=400, strength=1.0, seed=0):
        self.states = list(states)                     # codes d'état, dans l'ordre des classes
        self.n_trees, self.strength, self.seed = n_trees, strength, seed

    def fit(self, X_list, y_list):
        from sklearn.ensemble import RandomForestClassifier
        X = np.vstack([x[y >= 0] for x, y in zip(X_list, y_list)])
        y = np.concatenate([y[y >= 0] for y in y_list])
        self.rf = RandomForestClassifier(n_estimators=self.n_trees, min_samples_leaf=2, max_features="sqrt",
                                         class_weight="balanced_subsample", n_jobs=-1,
                                         random_state=self.seed, oob_score=True)
        self.rf.fit(X, y)
        S = len(self.states)
        self.prior = np.bincount(y, minlength=S) / len(y)
        self.A = transitions(y_list, S)
        return self

    def proba(self, X):
        P = np.zeros((len(X), len(self.states)))
        P[:, self.rf.classes_] = self.rf.predict_proba(X)
        return P

    def predict(self, X, smooth=True):
        P = self.proba(X)
        if not smooth:
            return P.argmax(axis=1), P.max(axis=1)
        # le RF pondéré « équilibre » déjà les classes : a priori d'émission uniforme
        flat = np.full(len(self.states), 1.0 / len(self.states))
        path = viterbi(P, flat, self.A, self.strength)
        post = posterior(P, flat, self.A, self.strength)
        return path, post[np.arange(len(path)), path]


# ---------------------------------------------------------------------------
# mesures
def kappa(y, p, S):
    C = confusion(y, p, S)
    n = C.sum()
    po = np.trace(C) / n
    pe = (C.sum(0) * C.sum(1)).sum() / n ** 2
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


def confusion(y, p, S):
    C = np.zeros((S, S), int)
    ok = y >= 0
    np.add.at(C, (y[ok], p[ok]), 1)
    return C


def f1_per_class(C):
    tp = np.diag(C).astype(float)
    prec = tp / np.maximum(C.sum(0), 1)
    rec = tp / np.maximum(C.sum(1), 1)
    return 2 * prec * rec / np.maximum(prec + rec, 1e-12)
