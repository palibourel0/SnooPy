"""Scorage automatique (supervisé) des états de vigilance : mesures, normalisation et contexte de la
CHAÎNE COMMUNE (snoopy.core.vigilance, partagée avec le scorage non supervisé), forêt aléatoire,
puis lissage HMM.

  * mesures par voie, chaque voie à sa fréquence ; EEG (passe-haut 0,3 Hz, notch en option) : bandes
    de 1 Hz, pente 1/f, pic spectral sans le 1/f, SEF90, entropie… ; EMG (passe-haut 10 Hz) : tonus,
    octaves, bouffées ; accéléromètre : mouvement, part du temps > 0,02 g, posture ; pouls (PPG) ;
    aucune bande nommée ni rapport ;
  * normalisation par enregistrement (médiane / écart interquartile ; référence : inactivité
    automatique, piste d'activité ou tout l'enregistrement), EMG relatif, mesures « 1 s » et leur
    écart au niveau local, contexte sur ±5 s et ±30 s ;
  * Random Forest pondéré (classes rares : PS) ; HMM : transitions apprises avec un pseudo-compte
    (AUCUNE transition interdite), émissions = probabilités / a priori, force réglable (0,1) ;
    confiance = probabilité a posteriori (forward-backward).

Les fichiers de données ne sont jamais modifiés.
"""
from __future__ import annotations

import numpy as np
from scipy import signal as ss

from snoopy.core import vigilance as V
from snoopy.core.vigilance import posterior, transitions, viterbi  # noqa: F401  (HMM commun)

FS_COMMON = 128.0              # micro-éveils seulement (microarousal/detect.py)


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


def split_wake_activity(path, post, active_s, aw, qw, epoch_s=1.0, min_active_s=1.0, offset_s=0.0):
    """Éveil séparé par la piste d'activité. Par défaut (scorage) À LA SECONDE : une seconde d'éveil
    (AW ou QW) devient AW si l'animal bouge pendant TOUTE cette seconde (mouvement = VeDBA > 0,05 g
    pendant au moins 1 s), QW sinon (décidé le 2026-12-05 par l'utilisateur ; 5 rats : kappa 0,857,
    QW 0,67, contre 0,853 / 0,59 avec « le moindre mouvement »). epoch_s > 1 : par
    époque (bords à offset_s + k·epoch_s), AW si l'époque contient au moins `min_active_s` s de
    mouvement (essais seulement). active_s : temps de mouvement (s) de chaque seconde.
    Hypnodensité : P(éveil) va entièrement à AW ou à QW selon l'époque. -> (path, post)."""
    path = np.array(path, copy=True)
    post = np.array(post, np.float64, copy=True)
    n = len(path)
    act = np.zeros(n)
    m = min(n, len(active_s))
    act[:m] = np.asarray(active_s, float)[:m]
    k = np.floor((np.arange(n) + 0.5 - offset_s) / epoch_s).astype(np.int64)
    k -= k.min() if n else 0
    tot = np.bincount(k, weights=act)
    active_ep = tot[k] >= min_active_s * (1 - 1e-6)
    w = (path == aw) | (path == qw)
    path[w] = np.where(active_ep[w], aw, qw)
    wake = post[:, aw] + post[:, qw]
    post[:, aw] = np.where(active_ep, wake, 0.0)
    post[:, qw] = np.where(active_ep, 0.0, wake)
    return path, post


# ---------------------------------------------------------------------------
# mesures (chaîne commune)
def features(rec, chans, pulse=(200.0, 700.0), resample=None, notch=0, norm="inactive", ref=None, progress=None,
             cancel=None):
    """Matrice (n secondes, descripteurs) et noms. chans : (voies EEG, voie EMG, [acc X, Y, Z] ou None,
    voie PPG ou None). Descripteurs nommés par RÔLE (EEG1, EEG2, EMG1…) : un modèle s'applique à des
    enregistrements aux noms de voies différents, pourvu qu'ils aient les mêmes rôles.
    norm / ref : référence de la normalisation (ref : secondes inactives d'après la piste d'activité)."""
    eeg, emg, acc, ppg = chans
    if not eeg or emg is None:
        raise ValueError("voies EEG / EMG non choisies")
    roles = {"eeg": list(eeg), "emg": [emg], "acc": list(acc or []), "ppg": [ppg] if ppg is not None else []}
    ex = V.Extractor(roles, tuple(pulse), resample=resample, notch=notch, label="role")
    F = ex.compute(rec.duration, 0.0, progress=progress, cancel=cancel)
    blocks = ex.blocks()
    n = len(next(iter(F.values())))
    rows = V.reference_rows(F, blocks, n, norm, ref, V.STEP)
    Fz, desc = V.normalize(F, blocks, rows, V.STEP, window_s=V.norm_window(norm))
    return V.design_matrix(Fz, desc, V.STEP)


# ---------------------------------------------------------------------------
# modèle
class AutoScorer:
    """Random Forest + HMM. Étiquettes : indices d'état 0..S-1 (-1 = non scoré)."""

    def __init__(self, states, n_trees=400, strength=V.HMM_STRENGTH, seed=0):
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

    def predict(self, X, smooth=True, full=False):
        """-> (états, probabilité de l'état choisi) ; full=True : + probabilités de tous les
        états (n, S) : l'hypnodensité."""
        P = self.proba(X)
        if not smooth:
            path, post = P.argmax(axis=1), P
        else:
            # le RF pondéré « équilibre » déjà les classes : a priori d'émission uniforme
            flat = np.full(len(self.states), 1.0 / len(self.states))
            path = viterbi(P, flat, self.A, self.strength)
            post = posterior(P, flat, self.A, self.strength)
        conf = post[np.arange(len(path)), path]
        return (path, conf, post) if full else (path, conf)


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
