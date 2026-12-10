"""Détection de l'activité : chaque mouvement, même le plus petit, en continu.

Mesure (pas STEP = 0,1 s), gardée en log10 pour le modèle du bruit de fond, affichée dans
l'unité de la voie :
  - accéléromètre : VeDBA (g), même définition que la voie « VeDBA » du clic droit : pour chaque
    axe, composante dynamique = axe − sa moyenne glissante (fenêtre CENTRÉE de `vedba_win` s,
    VEDBA_WIN = 2 s par défaut : retire la gravité et la posture) ; VeDBA = √(dX² + dY² + dZ²),
    échantillon par échantillon, puis moyennée sur chaque pas de 0,1 s ;
  - EMG : valeur efficace du signal passe-haut HP_EMG Hz sur chaque pas.
Voies choisies par l'utilisateur (sinon trouvées d'après les noms : AccX / AccY / AccZ, EMG).
Seuil appris sur chaque enregistrement, aucune valeur fixée à la main : le bruit de fond du
capteur (animal immobile) est le groupe le plus bas d'un mélange de gaussiennes ajusté sur
toute la mesure ; seuil = moyenne du bruit + `sensitivity` écarts-types (plus petit = plus
sensible). Source « both » : mouvement si l'une des deux mesures dépasse son seuil.
Événements : pas au-dessus du seuil, réunis si moins de `merge_s` les sépare, d'au moins
`min_s`. Un seul type d'événement, « Movement », quel que soit l'état (veille ou sommeil :
l'hypnogramme ne sert pas ici).

Sans interface ; aucune donnée n'est modifiée (le résultat est une NOUVELLE piste)."""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import scipy.signal as ss
from scipy.ndimage import uniform_filter1d

STEP = 0.1                       # s : résolution de la mesure et des événements
VEDBA_WIN = 2.0                  # s : moyenne glissante retirée de chaque axe (gravité, posture)
HP_EMG = 10.0                    # Hz : retire les basses fréquences de l'EMG
BLOCK_S = 3600.0                 # s : lecture par blocs (avec marge pour les filtres)
MARGIN_S = 10.0
VEDBA_WIN_MAX = 2 * MARGIN_S     # s : la fenêtre doit tenir dans la marge des blocs

TRACK_NAME = "Activity"
MOVEMENT = 1
STATES = [(MOVEMENT, "Movement", "", "#e0af68")]
# Réglages par défaut de la fenêtre (choisis le 2026-12-04 sur 5 rats ISIKOU : VeDBA > 0,05 g pendant au moins
# 1 s -> accord AW / QW avec le scorage manuel kappa 0,87, contre 0,67 avec le seuil appris, trop bas)
DEFAULT_ACC_THRESHOLD_G = 0.05
DEFAULT_MIN_S = 1.0
DEFAULTS_VERSION = 2
SOURCES = ("acc", "emg", "both")


@dataclass
class ActivityParams:
    source: str = "acc"          # acc | emg | both
    sensitivity: float = 3.0     # écarts-types du bruit au-dessus de sa moyenne
    merge_s: float = 0.3         # s : deux mouvements plus proches sont réunis
    min_s: float = DEFAULT_MIN_S  # s : durée minimale d'un mouvement
    vedba_win: float = VEDBA_WIN  # s : moyenne glissante retirée de chaque axe (VeDBA)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: v for k, v in (d or {}).items() if k in cls.__dataclass_fields__})


def find_channels(rec):
    """(accéléromètre [X, Y, Z] ou None, EMG ou None), d'après les noms (casse ignorée)."""
    chans = [c for g in rec.groups for c in g.channels]
    acc = [next((c for c in chans if c.name.lower().startswith(f"acc{a}")), None) for a in "xyz"]
    emg = next((c for c in chans if c.name.lower().startswith("emg")), None)
    return (acc if all(acc) else None), emg


def _frames(x, fs, n, offset):
    """Valeur efficace de x sur n pas de STEP s (x commence `offset` échantillons avant le 1er pas)."""
    out = np.full(n, np.nan)
    for k in range(n):
        a = offset + int(round(k * STEP * fs))
        b = offset + int(round((k + 1) * STEP * fs))
        if b > a:
            out[k] = np.sqrt(np.mean(x[a:b] ** 2))
    return out


def _frames_fast(x, fs, n, offset, rms=True):
    """Comme _frames (valeur efficace, ou moyenne si rms=False), vectorisé."""
    w = STEP * fs
    y = x ** 2 if rms else x
    if abs(w - round(w)) > 1e-9:
        idx = offset + np.round(np.arange(n + 1) * w).astype(np.int64)
        idx = np.clip(idx, 0, len(x))
        c = np.concatenate([[0.0], np.cumsum(y)])
        s = c[idx[1:]] - c[idx[:-1]]
        d = np.maximum(idx[1:] - idx[:-1], 1)
        return np.sqrt(s / d) if rms else s / d
    w = int(round(w))
    seg = y[offset:offset + n * w]
    if len(seg) < n * w:
        seg = np.pad(seg, (0, n * w - len(seg)), mode="edge")
    m = seg.reshape(n, w).mean(axis=1)
    return np.sqrt(m) if rms else m


def measure(rec, source="acc", chans=None, progress=None, cancel=None, vedba_win=VEDBA_WIN):
    """Mesure du mouvement, un point par pas de STEP s depuis le début de l'enregistrement :
    {"acc": log10 de la VeDBA moyenne (n,) ou absent, "emg": log10 de la valeur efficace (n,)
    ou absent}. chans : ([X, Y, Z] ou None, EMG ou None), sinon trouvées d'après les noms.
    vedba_win : s, moyenne glissante centrée retirée de chaque axe."""
    if cancel is not None and hasattr(cancel, "is_set"):     # threading.Event (fils de calcul)
        cancel = cancel.is_set
    vedba_win = min(max(float(vedba_win), STEP), VEDBA_WIN_MAX)
    acc, emg = chans if chans is not None else find_channels(rec)
    use_acc = source in ("acc", "both") and acc is not None
    use_emg = source in ("emg", "both") and emg is not None
    if not use_acc and not use_emg:
        raise ValueError("aucune voie de mouvement (accéléromètre ou EMG) pour la source choisie")
    n = int(np.floor(rec.duration / STEP))
    out = {}
    if use_acc:
        out["acc"] = np.full(n, np.nan)
    if use_emg:
        out["emg"] = np.full(n, np.nan)
    nb = int(np.ceil(n * STEP / BLOCK_S))
    for bi in range(nb):
        k0 = int(round(bi * BLOCK_S / STEP))
        k1 = min(n, int(round((bi + 1) * BLOCK_S / STEP)))
        if k1 <= k0:
            continue
        t0, t1 = k0 * STEP, k1 * STEP
        for key, chs in (("acc", acc if use_acc else None), ("emg", [emg] if use_emg else None)):
            if not chs:
                continue
            fs = chs[0].fs
            a = max(0, int(round((t0 - MARGIN_S) * fs)))
            b = min(min(c.n_samples for c in chs), int(round((t1 + MARGIN_S) * fs)))
            off = int(round(t0 * fs)) - a
            sq = None
            for c in chs:
                x = np.asarray(c.read(a, b), np.float64)
                x = np.where(np.isfinite(x), x, 0.0)
                if key == "acc":                  # VeDBA : axe − moyenne glissante (composante statique)
                    y = x - uniform_filter1d(x, max(1, int(round(vedba_win * fs))), mode="nearest")
                else:
                    sos = ss.butter(2, HP_EMG, "highpass", fs=fs, output="sos")
                    y = ss.sosfiltfilt(sos, x) if len(x) > 12 else np.zeros_like(x)
                sq = y ** 2 if sq is None else sq + y ** 2
            if key == "acc":
                v = _frames_fast(np.sqrt(sq), fs, k1 - k0, off, rms=False)       # VeDBA moyenne du pas
            else:
                v = _frames_fast(np.sqrt(sq), fs, k1 - k0, off)                  # valeur efficace de l'EMG
            out[key][k0:k1] = np.log10(v + 1e-12)
        if progress:
            progress((bi + 1) / nb)
        if cancel is not None and cancel():
            raise InterruptedError("annulé")
    return out


def noise_threshold(v, sensitivity=3.0):
    """Seuil = bruit de fond + sensitivity écarts-types. Bruit de fond : le pic le plus bas de la
    distribution (au moins 20 % de la hauteur du plus grand : l'animal immobile, capteur seul) ;
    son écart-type est mesuré sur son flanc GAUCHE, qui ne contient que du bruit (les mouvements
    sont à droite). Aucune valeur fixée à la main. -> (seuil, moyenne du bruit, écart-type)."""
    from scipy.ndimage import gaussian_filter1d
    v = np.asarray(v, np.float64)
    v = v[np.isfinite(v)]
    if len(v) < 50:
        raise ValueError("mesure de mouvement trop courte")
    lo, hi = np.percentile(v, [0.1, 99.9])
    if hi <= lo:
        return float(lo), float(lo), 1e-6
    cnt, edges = np.histogram(v, bins=400, range=(lo, hi))
    h = gaussian_filter1d(cnt.astype(float), 3)
    x = (edges[:-1] + edges[1:]) / 2
    peaks = [i for i in range(1, len(h) - 1) if h[i] >= h[i - 1] and h[i] >= h[i + 1] and h[i] >= 0.2 * h.max()]
    mode = float(x[peaks[0]] if peaks else x[int(np.argmax(h))])
    left = v[v <= mode] - mode
    sd = float(np.sqrt(np.mean(left ** 2))) if len(left) > 10 else float(np.std(v))
    sd = max(sd, 1e-6)
    return mode + float(sensitivity) * sd, mode, sd


def events_from_mask(m, step=STEP, merge_s=0.3, min_s=0.1):
    """[(début, fin)] en s des plages vraies de m, réunies si l'écart < merge_s, d'au moins min_s."""
    x = np.r_[False, m, False].astype(np.int8)
    d = np.diff(x)
    runs = list(zip(np.where(d == 1)[0], np.where(d == -1)[0]))
    out = []
    for a, b in runs:
        if out and (a - out[-1][1]) * step < merge_s:
            out[-1][1] = b
        else:
            out.append([a, b])
    return [(a * step, b * step) for a, b in out if (b - a) * step >= min_s - 1e-9]


def detect(rec, p: ActivityParams | None = None, chans=None, progress=None, cancel=None, meas=None,
           thresholds=None):
    """-> (événements [(début, fin)] en s depuis le début de l'enregistrement, infos).
    thresholds : {"acc" | "emg": seuil en log10 de la mesure} fixé à la main (sinon : appris,
    bruit de fond + sensibilité)."""
    p = p or ActivityParams()
    meas = meas if meas is not None else measure(rec, p.source, chans, progress, cancel, p.vedba_win)
    m = None
    info = {"params": p.to_dict()}
    for key, v in meas.items():
        thr, mu, sd = noise_threshold(v, p.sensitivity)
        if thresholds and thresholds.get(key) is not None:
            thr = float(thresholds[key])
        mk = np.isfinite(v) & (v > thr)
        m = mk if m is None else (m | mk)
        info[key] = {"threshold": thr, "noise_mean": mu, "noise_sd": sd, "active_fraction": float(mk.mean())}
    ev = events_from_mask(m, STEP, p.merge_s, p.min_s)
    info["n"] = len(ev)
    info["active_fraction"] = float(sum(b - a for a, b in ev) / max(rec.duration, 1e-9))
    return ev, info


def as_events(events):
    """[(début, fin, code, commentaire)] : chaque mouvement, type « Movement »."""
    return [(a, b, MOVEMENT, "") for a, b in events]


def per_second(events, n):
    """Temps de mouvement (s) dans chaque seconde [k, k+1) de l'enregistrement, k < n."""
    out = np.zeros(n)
    for a, b in events:
        k0, k1 = int(np.floor(a)), int(np.ceil(b))
        for k in range(max(0, k0), min(n, k1)):
            out[k] += max(0.0, min(b, k + 1) - max(a, k))
    return np.minimum(out, 1.0)


def inactive_seconds(events, n, smooth_s=10.0):
    """Secondes INACTIVES : aucun mouvement à moins de smooth_s s (lissage : chaque mouvement est
    élargi de smooth_s de chaque côté). Référence de la normalisation du scorage automatique."""
    active = np.zeros(n, bool)
    for a, b in events:
        k0 = max(0, int(np.floor(a - smooth_s)))
        k1 = min(n, int(np.ceil(b + smooth_s)))
        active[k0:k1] = True
    return ~active


def detect_multi(rec, p: ActivityParams | None = None, sensitivities=(3.0,), chans=None, progress=None,
                 cancel=None, meas=None):
    """Une détection par sensibilité, sur la MÊME mesure (calculée une fois) :
    -> [(sensibilité, événements, infos)]."""
    p = p or ActivityParams()
    meas = meas if meas is not None else measure(rec, p.source, chans, progress, cancel, p.vedba_win)
    out = []
    for s in sensitivities:
        q = ActivityParams(**dict(p.to_dict(), sensitivity=float(s)))
        ev, info = detect(rec, q, meas=meas)
        out.append((float(s), ev, info))
    return out


def track_name(sensitivity, several, base=TRACK_NAME):
    """« Activity » (ou le nom choisi), « Activity (sensitivity 3) » quand plusieurs pistes sont créées."""
    return f"{base} (sensitivity {sensitivity:g})" if several else base
