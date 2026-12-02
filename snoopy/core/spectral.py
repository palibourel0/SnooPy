"""Analyses spectrales. Le moteur commun (tf_core / tf_channel / full_tf /
psd_channel) sert au temps-fréquence des voies, au temps-fréquence de tout
l'enregistrement et au power spectrum : mêmes méthodes (MTT, STFT, Welch,
ondelettes Morlet / Paul / DOG, superlets), mêmes réglages, même unité."""
from __future__ import annotations

import numpy as np
from scipy import fft as sfft
from scipy import signal as ss

DEFAULT_BANDS = [
    ("delta", 0.5, 4.0), ("theta", 4.0, 8.0), ("alpha", 8.0, 12.0),
    ("sigma", 12.0, 16.0), ("beta", 16.0, 30.0), ("gamma", 30.0, 80.0),
]


def _clean(x):
    x = np.asarray(x, np.float64)
    m = np.isfinite(x)
    if not m.all():
        x = np.where(m, x, np.nanmean(x) if m.any() else 0.0)
    return x - x.mean()


def psd_multitaper(x, fs, nw=3.0):
    """PSD multitaper d'un segment (densité, unités²/Hz)."""
    x = _clean(x)
    n = len(x)
    k = max(1, int(2 * nw) - 1)
    tapers = ss.windows.dpss(n, nw, k)
    spec = np.abs(np.fft.rfft(tapers * x[None, :], axis=1)) ** 2
    psd = spec.mean(axis=0) / fs
    psd[1:-1] *= 2
    return np.fft.rfftfreq(n, 1 / fs), psd


def psd_segments(read, fs, s0, s1, seg_s=4.0, max_segments=256, method="welch", nw=3.0):
    """PSD moyenne sur [s0, s1) échantillons. Pour les longues fenêtres, on
    moyenne au plus `max_segments` segments de `seg_s` s répartis régulièrement
    (rapide même sur une nuit entière). read(a, b) -> échantillons."""
    n = int(round(seg_s * fs))
    total = s1 - s0
    if total < n:
        n = max(16, total)
    starts = np.arange(s0, s1 - n + 1, n)
    if len(starts) > max_segments:
        starts = starts[np.linspace(0, len(starts) - 1, max_segments).astype(int)]
    acc, cnt, f = None, 0, None
    win = ss.windows.hann(n)
    for a in starts:
        x = read(int(a), int(a + n))
        if len(x) < n or not np.isfinite(x).any():
            continue
        if method == "multitaper":
            f, p = psd_multitaper(x, fs, nw)
        else:
            xx = _clean(x) * win
            p = np.abs(np.fft.rfft(xx)) ** 2 / (fs * (win ** 2).sum())
            p[1:-1] *= 2
            f = np.fft.rfftfreq(n, 1 / fs)
        acc = p if acc is None else acc + p
        cnt += 1
    if cnt == 0:
        return np.zeros(0), np.zeros(0)
    return f, acc / cnt


def band_power(f, p, bands):
    """Puissance absolue et relative par bande."""
    df = f[1] - f[0] if len(f) > 1 else 1.0
    tot = p[(f > 0)].sum() * df
    out = []
    for name, a, b in bands:
        m = (f >= a) & (f < b)
        bp = p[m].sum() * df
        out.append((name, a, b, bp, bp / tot if tot > 0 else np.nan))
    return out


def spectrogram_mt(x, fs, t0, win_s=2.0, step_s=None, nw=2.0, fmin=0.5, fmax=40.0):
    """Spectrogramme multitaper. Renvoie (temps centres, fréquences, puissance [nf, nt])."""
    x = _clean(x)
    n = max(16, int(round(win_s * fs)))
    step = max(1, int(round((step_s or win_s / 2) * fs)))
    if len(x) < n:
        return np.zeros(0), np.zeros(0), np.zeros((0, 0))
    k = max(1, int(2 * nw) - 1)
    tapers = ss.windows.dpss(n, nw, k)
    idx = np.arange(0, len(x) - n + 1, step)
    f = np.fft.rfftfreq(n, 1 / fs)
    fm = (f >= fmin) & (f <= fmax)
    out = np.empty((fm.sum(), len(idx)), np.float32)
    # par paquets pour limiter la mémoire
    for c0 in range(0, len(idx), 512):
        ii = idx[c0:c0 + 512]
        seg = np.stack([x[i:i + n] for i in ii])                       # (m, n)
        seg = seg - seg.mean(axis=1, keepdims=True)
        sp = np.abs(np.fft.rfft(seg[:, None, :] * tapers[None], axis=2)) ** 2
        out[:, c0:c0 + len(ii)] = sp.mean(axis=1)[:, fm].T / fs
    t = t0 + (idx + n / 2) / fs
    return t, f[fm], out


def morlet_cwt(x, fs, t0, freqs, n_cycles=7.0, n_time=1500):
    """Scalogramme (puissance) en ondelettes de Morlet, moyenné sur n_time
    colonnes. Le signal est décimé à ~4×fmax pour rester rapide."""
    x = _clean(x)
    fmax = float(np.max(freqs))
    q = max(1, int(fs // (4 * fmax)))
    if q > 1:
        x = ss.decimate(x, q, ftype="fir", zero_phase=True) if len(x) > 64 * q else x[::q]
        fs = fs / q
    n = len(x)
    if n < 16:
        return np.zeros(0), np.asarray(freqs), np.zeros((len(freqs), 0))
    nb = max(1, min(n_time, n))
    edges = np.linspace(0, n, nb + 1).astype(int)
    out = np.empty((len(freqs), nb), np.float32)
    for i, f in enumerate(freqs):
        sd = n_cycles / (2 * np.pi * f)
        tt = np.arange(-4 * sd, 4 * sd, 1 / fs)
        w = np.exp(2j * np.pi * f * tt) * np.exp(-tt ** 2 / (2 * sd ** 2))
        w /= np.sqrt(np.sum(np.abs(w) ** 2))
        if len(w) > n:
            out[i] = np.nan
            continue
        pw = np.abs(ss.fftconvolve(x, w, mode="same")) ** 2
        out[i] = np.add.reduceat(pw, edges[:-1]) / np.maximum(1, np.diff(edges))
    t = t0 + ((edges[:-1] + edges[1:]) / 2) * q / (fs * q)
    return t, np.asarray(freqs), out


# ---------------------------------------------------------------------------
# Moteur spectral COMMUN : temps-fréquence des voies, temps-fréquence de tout
# l'enregistrement (navigateur) et power spectrum utilisent les mêmes méthodes,
# les mêmes réglages et la même unité (DSP unilatérale, unités²/Hz).
# Méthodes proposées (complémentaires) : MTT = référence (faible variance), Welch =
# classique, ondelettes = résolution adaptée à la fréquence, superlets = super-
# résolution (transitoires). « stft » et l'ondelette « dog » restent calculables
# (anciens réglages) mais ne sont plus proposées : redondantes avec MTT / Morlet.
TF_METHODS = [("multitaper", "Multitaper (MTT)"), ("welch", "Welch (moyenne de sous-fenêtres)"),
              ("wavelet", "Ondelettes (CWT)"), ("superlet", "Superlets (super-résolution)")]
METHODS = TF_METHODS
WINDOW_METHODS = ("multitaper", "stft", "welch")
WAVELETS = [("morlet", "Morlet"), ("paul", "Paul (meilleure localisation temporelle)")]
FULL_TF_DEFAULT = {"method": "multitaper", "fmin": 0.5, "fmax": 30.0, "step": 2.0, "win": 4.0,
                   "nw": 2.0, "welch_sub": 2.0, "wavelet": "morlet", "cycles": 7.0,
                   "order": 4, "sl_order": 5, "df": 0.25}
MAX_FREQ_ROWS = 400         # limite interne (non réglable) du nombre de lignes de fréquence
SPECTRAL_DEFAULT = FULL_TF_DEFAULT


def _bin_freqs(f, S, n_max):
    """Moyenne des fréquences en au plus n_max bandes (allège l'image)."""
    if len(f) <= n_max:
        return f, S
    edges = np.linspace(0, len(f), n_max + 1).astype(int)
    fb = np.array([f[a:b].mean() for a, b in zip(edges[:-1], edges[1:])])
    Sb = np.add.reduceat(S, edges[:-1], axis=0) / np.diff(edges)[:, None]
    return fb, Sb


def mt_tapers(nw):
    """Nombre de tapers DPSS utiles pour un produit temps-bande NW : 2·NW − 1."""
    return max(1, int(np.floor(2 * float(nw) - 1)))


def pad_seconds(p):
    """Demi-support (s) nécessaire autour d'un point de calcul (lecture avec marge)."""
    p = dict(FULL_TF_DEFAULT, **(p or {}))
    if p["method"] in WINDOW_METHODS:
        return float(p["win"]) / 2
    fmin = max(float(p["fmin"]), 0.01)
    if p["method"] == "superlet":
        return 4 * float(p["cycles"]) * int(p["sl_order"]) / (2 * np.pi * fmin)
    kind, m = p.get("wavelet", "morlet"), int(p.get("order", 4))
    if kind == "paul":
        return 8 * m / (2 * np.pi * fmin)
    if kind == "dog":
        return 5 * np.sqrt(m) / (2 * np.pi * fmin)
    return 4 * float(p["cycles"]) / (2 * np.pi * fmin)


def _wavelet_gains(nu, freqs, kind, m, cycles):
    """Réponses fréquentielles analytiques (fréquences positives), pic = 1 à la
    fréquence f : (len(freqs), len(nu))."""
    G = np.zeros((len(freqs), len(nu)), np.float32)
    pos = nu > 0
    v = nu[pos][None, :]
    f = np.asarray(freqs, np.float64)[:, None]
    if kind == "paul":           # ψ̂(sω) ∝ (sω)^m e^{-sω}, pic à sω = m
        w = m * v / f
        G[:, pos] = np.exp(m * np.log(np.maximum(w / m, 1e-30)) - (w - m))
    elif kind == "dog":          # ψ̂(sω) ∝ (sω)^m e^{-(sω)²/2}, pic à sω = √m
        w = np.sqrt(m) * v / f
        G[:, pos] = np.exp(m * np.log(np.maximum(w / np.sqrt(m), 1e-30)) - (w ** 2 - m) / 2)
    else:                        # Morlet : gaussienne centrée sur f, écart-type f / cycles
        G[:, pos] = np.exp(-0.5 * ((v - f) / (f / cycles)) ** 2)
    return G


def tf_core(x, fs, centers, p, avg=None):
    """Temps-fréquence d'un bloc de signal.

    x : signal (NaN = pas de données), centers : indices (échantillons de x) des
    colonnes à calculer, avg : nombre d'échantillons moyennés par colonne pour
    les ondelettes / superlets (défaut : le pas). Renvoie (f, S[nf, n_colonnes]),
    S = DSP unilatérale (unités²/Hz) ; colonne NaN si > 50 % sans données."""
    p = dict(FULL_TF_DEFAULT, **(p or {}))
    x = np.asarray(x, np.float64)
    centers = np.asarray(centers, np.int64)
    bad = ~np.isfinite(x)
    x0 = np.where(bad, 0.0, x)
    if (~bad).any():
        x0[~bad] -= x0[~bad].mean()
    fmax = min(float(p["fmax"]), fs / 2 * 0.98)
    fmin = max(float(p["fmin"]), 0.01)
    method = p["method"]
    cb = np.concatenate([[0], np.cumsum(bad)])
    if method in WINDOW_METHODS:
        n = max(16, int(round(float(p["win"]) * fs)))
        if len(x0) < n:
            return np.zeros(0), np.zeros((0, len(centers)), np.float32)
        idx = np.clip(centers - n // 2, 0, len(x0) - n)
        segs = np.lib.stride_tricks.sliding_window_view(x0, n)[idx]
        segs = segs - segs.mean(axis=1, keepdims=True)
        if method == "welch":
            sub = max(16, min(n, int(round(float(p["welch_sub"]) * fs))))
            f, P = ss.welch(segs, fs, nperseg=sub, axis=-1)
            fm = (f >= fmin) & (f <= fmax)
            S = P[:, fm].T
            f = f[fm]
        else:
            f = np.fft.rfftfreq(n, 1 / fs)
            fm = (f >= fmin) & (f <= fmax)
            if method == "multitaper":
                nw = float(p["nw"])
                k = mt_tapers(nw)                                  # 2·NW − 1 tapers (optimal, automatique)
                tapers, norm = ss.windows.dpss(n, nw, k), 1.0
            else:
                tapers = ss.windows.hann(n)[None, :]
                norm = float(np.sum(tapers[0] ** 2))
            acc = np.zeros((len(segs), int(fm.sum())))
            for c0 in range(0, len(segs), 256):
                sg = segs[c0:c0 + 256]
                for tp in tapers:
                    acc[c0:c0 + len(sg)] += np.abs(np.fft.rfft(sg * tp[None, :], axis=1)[:, fm]) ** 2
            S = (2 * acc / len(tapers) / (fs * norm)).T          # unilatérale
            f = f[fm]
        frac = (cb[idx + n] - cb[idx]) / n
        S = S.astype(np.float32)
        S[:, frac > 0.5] = np.nan
        # résolution réelle = 1 / fenêtre ; regroupement seulement au-delà de la limite interne
        f, S = _bin_freqs(np.asarray(f), S, MAX_FREQ_ROWS)
        return np.asarray(f), S.astype(np.float32)

    # --- ondelettes (CWT) et superlets : domaine fréquentiel, signal décimé
    # grille de fréquences : pas p["df"] Hz (ondelettes / superlets n'ont pas de grille naturelle)
    df_ = max(float(p.get("df", 0.25) or 0.25), (fmax - fmin) / (MAX_FREQ_ROWS - 1))
    freqs = np.arange(fmin, fmax + df_ / 2, df_)
    if len(freqs) < 2:
        freqs = np.array([fmin, fmax])
    q = max(1, int(fs // (4 * fmax)))
    xd = ss.decimate(x0, q, ftype="fir", zero_phase=True) if q > 1 and len(x0) > 64 * q else x0[::q]
    if q > 1 and len(x0) <= 64 * q:
        q = 1
        xd = x0
    fsd = fs / q
    avg = int(avg or max(1, round(float(p["step"]) * fs)))
    lo = np.clip((centers - avg // 2) // q, 0, max(0, len(xd) - 1))
    hi = np.minimum(lo + max(1, avg // q), len(xd))
    nfft = sfft.next_fast_len(len(xd) + 1)
    X = sfft.fft(xd.astype(np.complex64), nfft, workers=-1)
    nu = sfft.fftfreq(nfft, 1 / fsd).astype(np.float32)
    df = fsd / nfft
    S = np.empty((len(freqs), len(centers)), np.float32)
    kind, m, cyc = p.get("wavelet", "morlet"), int(p.get("order", 4)), float(p["cycles"])

    def power(G):
        y = sfft.ifft(X[None, :] * G, axis=1, workers=-1)[:, :len(xd)]
        return 2 * np.abs(y) ** 2 / (np.sum(G.astype(np.float64) ** 2, axis=1, keepdims=True) * df)

    for i0 in range(0, len(freqs), 8):
        fb = freqs[i0:i0 + 8]
        if method == "superlet":       # moyenne géométrique de Morlet à cycles c, 2c, ... o·c
            o = max(1, int(p["sl_order"]))
            logp = np.zeros((len(fb), len(xd)))
            for k in range(1, o + 1):
                logp += np.log(np.maximum(power(_wavelet_gains(nu, fb, "morlet", 0, cyc * k)), 1e-300))
            pw = np.exp(logp / o)
        else:
            pw = power(_wavelet_gains(nu, fb, kind, m, cyc))
        cs = np.concatenate([np.zeros((len(fb), 1)), np.cumsum(pw, axis=1)], axis=1)
        S[i0:i0 + len(fb)] = (cs[:, hi] - cs[:, lo]) / np.maximum(1, hi - lo)
    a0 = np.clip(centers - avg // 2, 0, len(x0))
    a1 = np.clip(a0 + max(1, avg), 0, len(x0))
    frac = (cb[a1] - cb[a0]) / np.maximum(1, a1 - a0)
    S[:, frac > 0.5] = np.nan
    return freqs, S


def tf_channel(channel, centers, p, avg=None, progress=None, cancel=None):
    """Temps-fréquence d'une voie aux échantillons `centers` (triés), lecture par
    blocs avec marge (jamais tout en RAM). Renvoie (f, S) ou None si annulé."""
    p = dict(FULL_TF_DEFAULT, **(p or {}))
    fs, n_total = channel.fs, channel.n_samples
    centers = np.asarray(centers, np.int64)
    if len(centers) == 0:
        return np.zeros(0), np.zeros((0, 0), np.float32)
    pad = int(np.ceil(pad_seconds(p) * fs)) + 2
    step = int(np.median(np.diff(centers))) if len(centers) > 1 else 1
    if avg is None:
        avg = max(1, step)
    window = p["method"] in WINDOW_METHODS
    n = max(16, int(round(float(p["win"]) * fs))) if window else 0
    cols, f_out = [], None
    if window and step > 2 * n:
        # colonnes espacées : on ne lit que les segments utiles
        for i0 in range(0, len(centers), 256):
            if cancel is not None and cancel.is_set():
                return None
            cc = centers[i0:i0 + 256]
            segs = []
            for c in cc:
                a = int(min(max(0, c - n // 2), max(0, n_total - n)))
                s_ = np.asarray(channel.read(a, a + n), np.float64)
                segs.append(s_ if len(s_) == n else np.full(n, np.nan))
            x = np.concatenate(segs)
            f_out, S = tf_core(x, fs, np.arange(len(cc)) * n + n // 2, p)
            cols.append(S)
            if progress:
                progress(min(1.0, (i0 + len(cc)) / len(centers)))
    elif not window and step > 4 * (2 * pad + min(avg, int(10 * fs))):
        # ondelettes, colonnes très espacées (vue dézoomée) : calcul local autour de
        # chaque colonne, moyenné sur au plus 10 s (aperçu rapide)
        a_loc = max(1, min(avg, int(10 * fs)))
        for i, c in enumerate(centers):
            if cancel is not None and cancel.is_set():
                return None
            a = max(0, int(c) - pad - a_loc // 2)
            b = min(n_total, int(c) + pad + a_loc // 2 + 1)
            x = np.asarray(channel.read(a, b), np.float64)
            f_out, S = tf_core(x, fs, [int(c) - a], p, avg=a_loc)
            cols.append(S)
            if progress and i % 50 == 0:
                progress(min(1.0, (i + 1) / len(centers)))
    else:
        span = max(int(min(3600 * fs, 4_000_000)), 4 * step)       # ~1 h (≤ 4 M échantillons) par bloc
        i0 = 0
        while i0 < len(centers):
            if cancel is not None and cancel.is_set():
                return None
            i1 = int(np.searchsorted(centers, centers[i0] + span, side="left"))
            i1 = max(i1, i0 + 1)
            cc = centers[i0:i1]
            a = max(0, int(cc[0]) - pad - avg // 2)
            b = min(n_total, int(cc[-1]) + pad + avg // 2 + 1)
            x = np.asarray(channel.read(a, b), np.float64)
            f_out, S = tf_core(x, fs, cc - a, p, avg=avg)
            cols.append(S)
            i0 = i1
            if progress:
                progress(min(1.0, i0 / len(centers)))
    S = np.concatenate(cols, axis=1) if cols else np.zeros((0, 0), np.float32)
    return np.asarray(f_out), S


def full_tf(channel, p, progress=None, cancel=None):
    """Temps-fréquence de toute la voie (pas = p["step"]). Renvoie dict(t, f, S, params)."""
    p = dict(FULL_TF_DEFAULT, **(p or {}))
    fs = channel.fs
    step = max(1, int(round(float(p["step"]) * fs)))
    half = max(16, int(round(float(p["win"]) * fs))) // 2 if p["method"] in WINDOW_METHODS else step // 2
    centers = np.arange(half, channel.n_samples - half, step)
    if len(centers) == 0:
        return None
    r = tf_channel(channel, centers, p, avg=step, progress=progress, cancel=cancel)
    if r is None:
        return None
    f, S = r
    return {"t": centers / fs, "f": np.asarray(f, np.float32), "S": S.astype(np.float32), "params": p}


def psd_channel(channel, s0, s1, p, max_cols=256):
    """Power spectrum de [s0, s1) avec les MÊMES réglages que le temps-fréquence :
    moyenne (en ignorant les trous) des colonnes du temps-fréquence. Fenêtres
    (MTT / STFT / Welch) : segments de `win` à 50 % de recouvrement (au plus
    max_cols, répartis) ; ondelettes / superlets : moyenne sur toute la fenêtre."""
    p = dict(FULL_TF_DEFAULT, **(p or {}))
    fs = channel.fs
    s0, s1 = max(0, int(s0)), min(channel.n_samples, int(s1))
    if p["method"] in WINDOW_METHODS:
        n = max(16, int(round(float(p["win"]) * fs)))
        if s1 - s0 < n:
            n = s1 - s0
            if n < 16:
                return np.zeros(0), np.zeros(0)
            p = dict(p, win=n / fs)
        centers = np.arange(s0 + n // 2, s1 - n // 2 + 1, max(1, n // 2))
        if len(centers) > max_cols:
            centers = centers[np.linspace(0, len(centers) - 1, max_cols).astype(int)]
        r = tf_channel(channel, centers, p)
    else:
        k = min(64, max(1, (s1 - s0) // 16))
        step = max(1, (s1 - s0) // k)
        centers = np.arange(s0 + step // 2, s1, step)
        r = tf_channel(channel, centers, p, avg=step)
    if r is None or r[1].size == 0:
        return np.zeros(0), np.zeros(0)
    f, S = r
    with np.errstate(all="ignore"):
        return np.asarray(f), np.nanmean(S, axis=1)


def tf_display(S, mode="db", f=None, alpha=1.0):
    """Transformation d'affichage d'un temps-fréquence entier (navigateur) : mêmes échelles que
    les voies spectrogramme (dB, dB blanchi × f^α, z-score par fréquence, linéaire) + % de
    puissance totale. z-score : moyenne / écart-type de chaque fréquence sur tout le TF."""
    S = np.asarray(S, np.float64)
    if mode == "lin":
        return S.astype(np.float32)
    if mode == "white" and f is not None:
        with np.errstate(all="ignore"):
            L = 10 * np.log10(np.maximum(S, 1e-30))
            L = L + 10 * float(alpha) * np.log10(np.maximum(np.asarray(f, np.float64), 1e-6))[:, None]
        return L.astype(np.float32)
    if mode == "zscore":
        L = 10 * np.log10(np.maximum(S, 1e-30))
        m = np.nanmean(L, axis=1, keepdims=True)
        s = np.nanstd(L, axis=1, keepdims=True)
        return ((L - m) / np.where(s > 0, s, 1)).astype(np.float32)
    if mode == "relative":
        tot = np.nansum(S, axis=0, keepdims=True)
        return (100 * S / np.where(tot > 0, tot, 1)).astype(np.float32)
    return (10 * np.log10(np.maximum(S, 1e-30))).astype(np.float32)


# ---------------------------------------------------------------------------
# Échelle d'affichage d'une voie spectrogramme (dynamique basses ET hautes fréquences)
TF_SCALES = (("db", "dB"), ("white", "dB blanchi (× f^α)"), ("zscore", "z-score par fréquence"),
             ("lin", "Linéaire"))
TF_SCALE_UNIT = {"db": " dB", "white": " dB", "zscore": " z", "lin": ""}
_TF_REF: dict = {}


def tf_scale(p) -> str:
    """Échelle d'une voie TF ; anciennes sessions : clé booléenne « db »."""
    p = p or {}
    s = p.get("scale")
    if s in TF_SCALE_UNIT:
        return s
    return "db" if p.get("db", True) else "lin"


def tf_reference(channel, p, n_cols=300, cancel=None):
    """Moyenne et écart-type (dB) de chaque fréquence sur TOUT l'enregistrement, à partir
    de n_cols colonnes réparties (lecture de courts segments seulement). Mis en cache
    par voie et réglages : la référence du z-score ne change pas quand on défile."""
    pp = dict(FULL_TF_DEFAULT, **{k: v for k, v in (p or {}).items() if k in FULL_TF_DEFAULT})
    key = (id(channel), channel.n_samples, channel.fs,
           tuple(sorted((k, str(v)) for k, v in pp.items() if k != "step")))
    if key in _TF_REF:
        return _TF_REF[key]
    fs, n = channel.fs, channel.n_samples
    half = (max(16, int(round(float(pp["win"]) * fs))) // 2 if pp["method"] in WINDOW_METHODS
            else int(np.ceil(pad_seconds(pp) * fs)) + 2)
    if n - 2 * half < 2:
        return None
    centers = np.unique(np.linspace(half, n - half - 1, n_cols).astype(np.int64))
    step = int(np.median(np.diff(centers))) if len(centers) > 1 else 1
    r = tf_channel(channel, centers, pp, avg=min(step, int(10 * fs)), cancel=cancel)
    if r is None or r[1].size == 0:
        return None
    f, S = r
    with np.errstate(all="ignore"):
        L = 10 * np.log10(np.maximum(np.asarray(S, np.float64), 1e-30))
        L[~np.isfinite(np.asarray(S, np.float64))] = np.nan
        ref = (np.asarray(f, np.float64), np.nanmean(L, axis=1), np.nanstd(L, axis=1))
    if len(_TF_REF) > 64:
        _TF_REF.clear()
    _TF_REF[key] = ref
    return ref


def tf_apply_scale(P, f, scale="db", alpha=1.0, ref=None):
    """Puissance P (fréquences × temps) → valeurs affichées.
    db : 10·log10(P) ; white : dB + 10·α·log10(f), redresse la pente en 1/f^α (basses et
    hautes fréquences dans la même palette) ; zscore : (dB − moyenne) / écart-type de
    chaque fréquence sur tout l'enregistrement (`ref`) ; lin : P."""
    P = np.asarray(P, np.float64)
    if scale == "lin":
        return P
    with np.errstate(all="ignore"):
        L = 10 * np.log10(np.maximum(P, 1e-30))
        L[~np.isfinite(P)] = np.nan
        f = np.asarray(f, np.float64)
        if scale == "white":
            L = L + 10 * float(alpha) * np.log10(np.maximum(f, 1e-6))[:, None]
        elif scale == "zscore" and ref is not None:
            rf, m, s = ref
            if len(rf) != len(f) or not np.allclose(rf, f):
                m, s = np.interp(f, rf, m), np.interp(f, rf, s)
            L = (L - m[:, None]) / np.where(s > 1e-9, s, 1.0)[:, None]
    return L
