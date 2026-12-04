"""Mesures du scorage non supervisé, chaque `step` s sur une fenêtre de `win` s, par RÔLE de voie.

Polyvalent (rongeur, humain…) : nombre quelconque de voies par rôle, fréquences d'échantillonnage
quelconques (rééchantillonnage à FS_COMMON pour les signaux rapides). AUCUN seuil : uniquement
des mesures continues. Chaque bloc de mesures est renvoyé à part (équilibre entre modalités fait
ensuite, voir model.py).

Rôles :
  eeg   : par voie : log-spectre (bandes de 1 Hz), forme du spectre (pente 1/f, entropie
          spectrale, fréquence de coupure à 90 %), dynamique (Hjorth, longueur de ligne, passages à
          zéro, asymétrie, aplatissement, entropie de permutation) ; AUCUN ratio ni bande nommée
          (delta, thêta…) : rien de propre à une espèce ;
          entre voies : cohérence par octave de chaque paire (jusqu'à MAX_COH voies) ;
  emg   : log-RMS, spectre 20–45 Hz, bouffées (twitches : 95e centile / médiane des RMS sur 250 ms) ;
  acc   : X, Y, Z : mouvement (VeDBA : log moyenne, variabilité, 90e centile) et posture (élévation,
          roulis) ;
  mag   : X, Y, Z : vitesse de rotation du champ (log moyenne, variabilité) ;
  ppg   : photopléthysmographie : fréquence du pouls (pic spectral dans la plage choisie), régularité
          du pouls (part de puissance au pic), amplitude ;
  other : toute autre voie (température, position, vitesse…) : moyenne et log-variabilité.
"""
from __future__ import annotations

import numpy as np
from scipy import signal as ss

FS_COMMON = 128.0
EEG_F = np.arange(0.5, 45.01, 1.0)                     # bandes de 1 Hz
# cohérence : bandes d'une OCTAVE, sans définition propre à une espèce (pas de delta / thêta…)
COH_BANDS = (("0.5-1Hz", 0.5, 1.0), ("1-2Hz", 1.0, 2.0), ("2-4Hz", 2.0, 4.0), ("4-8Hz", 4.0, 8.0),
             ("8-16Hz", 8.0, 16.0), ("16-32Hz", 16.0, 32.0), ("32-45Hz", 32.0, 45.0))
MAX_COH = 16                                           # voies EEG au plus dans la cohérence (120 paires)
ROLES = ("eeg", "emg", "acc", "mag", "ppg", "other")
PPG_WIN = 8.0                                          # s : fenêtre du pouls (plusieurs battements)


def read_common(ch, t0, t1, fs=FS_COMMON):
    """Signal [t0, t1) (s) rééchantillonné à fs ; hors enregistrement / trous : médiane."""
    a, b = int(round(t0 * ch.fs)), int(round(t1 * ch.fs))
    x = np.asarray(ch.read(max(0, a), max(0, min(ch.n_samples, b))), np.float64)
    x = np.concatenate([np.full(max(0, -a), np.nan), x, np.full(max(0, b - max(a, ch.n_samples)), np.nan)])
    x = x[:max(0, b - a)]
    bad = ~np.isfinite(x)
    if bad.any():
        x = np.where(bad, np.nanmedian(x) if (~bad).any() else 0.0, x)
    if abs(ch.fs - fs) > 1e-6 and len(x):
        from fractions import Fraction
        fr = Fraction(fs / ch.fs).limit_denominator(64)
        x = ss.resample_poly(x, fr.numerator, fr.denominator)
    n = int(round((t1 - t0) * fs))
    return x[:n] if len(x) >= n else np.pad(x, (0, n - len(x)), mode="edge" if len(x) else "constant")


def read_native(ch, t0, t1):
    """Signal [t0, t1) (s) à la fréquence d'origine de la voie ; hors enregistrement / trous : médiane."""
    fs = ch.fs
    a = int(round(t0 * fs))
    n = int(round((t1 - t0) * fs))
    b = a + n
    x = np.asarray(ch.read(max(0, a), max(0, min(ch.n_samples, b))), np.float64)
    x = np.concatenate([np.full(max(0, -a), np.nan), x, np.full(max(0, b - max(a, ch.n_samples)), np.nan)])[:n]
    bad = ~np.isfinite(x)
    if bad.any():
        x = np.where(bad, np.nanmedian(x) if (~bad).any() else 0.0, x)
    return x


def _windows(x, ns, sst, m):
    return np.lib.stride_tricks.sliding_window_view(x, ns)[::sst][:m]


def _log(x):
    return np.log10(np.maximum(x, 1e-30))


def _perm_entropy(w, order=3):
    """Entropie de permutation normalisée (ordre 3, délai 1) de chaque ligne de w."""
    m, n = w.shape
    v = np.stack([w[:, i:n - order + 1 + i] for i in range(order)], axis=2)       # (m, n-2, 3)
    code = np.argsort(v, axis=2) @ np.array([9, 3, 1])                           # motif -> entier
    counts = np.stack([(code == c).sum(axis=1) for c in np.unique(code)], axis=1).astype(float)
    p = counts / counts.sum(axis=1, keepdims=True)
    h = -(p * np.log(np.where(p > 0, p, 1.0))).sum(axis=1)
    return h / np.log(6.0)


class Extractor:
    """Mesures d'un enregistrement ; roles : {rôle: [voies]} (acc / mag : 3 voies X, Y, Z)."""

    def __init__(self, roles, win=2.0, step=1.0, pulse_bpm=(200.0, 700.0), ppg_win=PPG_WIN, resample=None,
                 emg_hp=10.0):
        self.roles = {r: list(roles.get(r) or []) for r in ROLES}
        for r in ("acc", "mag"):
            if self.roles[r] and len(self.roles[r]) != 3:
                raise ValueError(f"{r} : 3 voies X, Y, Z attendues")
        if not any(self.roles[r] for r in ROLES):
            raise ValueError("aucune voie choisie")
        self.win, self.step = float(win), float(step)
        self.pulse = (pulse_bpm[0] / 60.0, pulse_bpm[1] / 60.0)
        self.ppg_win = float(ppg_win)                  # s : assez de battements au pouls le plus lent
        # resample : None = chaque voie à SA fréquence (défaut) ; sinon toutes rééchantillonnées à cette fréquence
        self.resample = float(resample) if resample else None
        self.emg_hp = float(emg_hp)                    # Hz : passe-haut de l'EMG avant le RMS (réglable)
        self._specs = {}
        for r in ("acc", "mag"):                       # 3 axes à la même fréquence
            if self.roles[r] and len({round(self.fs_of(c), 6) for c in self.roles[r]}) > 1:
                raise ValueError(f"{r} : les 3 voies X, Y, Z doivent avoir la même fréquence "
                                 "(ou cocher le rééchantillonnage)")

    def fs_of(self, c):
        """Fréquence à laquelle la voie est traitée."""
        return self.resample or float(c.fs)

    def _read(self, c, t0, t1):
        return read_common(c, t0, t1, self.resample) if self.resample else read_native(c, t0, t1)

    def _spec(self, fs):
        """Fenêtre, tapers et fréquences pour une fréquence d'échantillonnage (mis en cache)."""
        if fs not in self._specs:
            ns = int(round(self.win * fs))
            f = np.fft.rfftfreq(ns, 1 / fs)
            self._specs[fs] = dict(ns=ns, tapers=ss.windows.dpss(ns, 2.0, 3), f=f,
                                   bins=[(f >= c - 0.5) & (f < c + 0.5) for c in EEG_F])
        return self._specs[fs]

    def _win(self, x, fs, m, nwin=None):
        """m fenêtres de nwin échantillons (défaut : la fenêtre d'analyse), la k-ième commençant à
        k·step s du début de x : positions calculées sur le TEMPS (pas de dérive si fs n'est pas entier)."""
        ns = int(nwin or round(self.win * fs))
        starts = np.round(np.arange(m) * self.step * fs).astype(np.int64)
        idx = np.minimum(starts[:, None] + np.arange(ns)[None, :], len(x) - 1)
        return x[idx]

    def emg_bands(self, fs):
        """Bandes d'une octave de l'EMG, du passe-haut jusqu'à fs/2 (au plus 1 kHz)."""
        top = min(fs / 2 * 0.95, 1000.0)
        out, lo = [], self.emg_hp
        while lo * 2 <= top + 1e-9:
            out.append((lo, lo * 2))
            lo *= 2
        if lo < top * 0.98:
            out.append((lo, top))
        return out or [(self.emg_hp, top)]

    def step_bytes(self):
        """Mémoire approximative d'un pas (pour choisir la taille des blocs de calcul)."""
        tot = 0.0
        for r in ROLES:
            for c in self.roles[r]:
                ns = self.win * self.fs_of(c)
                tot += ns * (8 * 3 + (16 * 3 * 2 if r == "eeg" else 0))
        return max(tot, 1.0)

    # ------------------------------------------------------------------ noms des blocs
    def blocks(self):
        """[(nom du bloc, modalité, noms des mesures)] dans l'ordre de compute()."""
        out = []
        for c in self.roles["eeg"]:
            out.append((f"EEG {c.name}", "eeg", [f"{c.name} {v:g}Hz" for v in EEG_F]
                        + [f"{c.name} {k}" for k in ("slope", "spectral entropy",
                                                      "SEF90", "activity", "mobility", "complexity",
                                                      "line length", "zero crossings", "skewness", "kurtosis",
                                                      "permutation entropy")]))
        coh = self.roles["eeg"][:MAX_COH]
        if len(coh) >= 2:
            names = [f"coh {a.name}-{b.name} {bn}" for i, a in enumerate(coh) for b in coh[i + 1:]
                     for bn, _l, _h in COH_BANDS]
            out.append(("EEG coherence", "coherence", names))
        for c in self.roles["emg"]:
            bands = [f"{lo:g}-{hi:.0f}Hz" for lo, hi in self.emg_bands(self.fs_of(c))]
            out.append((f"EMG {c.name}", "emg", [f"{c.name} {k}" for k in ["rms"] + bands + ["twitch"]]))
        if self.roles["acc"]:
            out.append(("Movement", "movement", ["vedba", "vedba var", "vedba p90"]))
            out.append(("Posture", "posture", ["pitch", "roll"]))
        if self.roles["mag"]:
            out.append(("Rotation", "rotation", ["rotation", "rotation var"]))
        for c in self.roles["ppg"]:
            out.append((f"Pulse {c.name}", "pulse", [f"{c.name} {k}" for k in ("rate", "regularity", "amplitude")]))
        for c in self.roles["other"]:
            out.append((c.name, "other", [f"{c.name} mean", f"{c.name} var"]))
        return out

    # ------------------------------------------------------------------ calcul
    def compute(self, duration, origin=0.0, block_s=3600.0, progress=None, cancel=None):
        """{nom du bloc: (n, d) float32} ; la mesure k est centrée sur [origin + k·step, + step)."""
        n_tot = int(max(0.0, duration - origin) // self.step)
        if n_tot < 1:
            raise ValueError("enregistrement trop court")
        per = max(1, int(min(block_s // self.step, 3e8 / self.step_bytes())))   # ≤ ~300 Mo par bloc
        parts = {name: [] for name, _m, _n in self.blocks()}
        for k0 in range(0, n_tot, per):
            k1 = min(n_tot, k0 + per)
            for name, arr in self._block(origin, k0, k1).items():
                parts[name].append(arr.astype(np.float32))
            if progress:
                progress(k1 / n_tot)
            if cancel is not None and cancel.is_set():
                raise InterruptedError("annulé")
        return {k: np.vstack(v) for k, v in parts.items()}

    def _block(self, origin, k0, k1):
        m = k1 - k0
        pad = (self.win - self.step) / 2
        t0, t1 = origin + k0 * self.step - pad, origin + k1 * self.step + pad
        out = {}
        # ---- EEG, voie par voie (+ spectres complexes pour la cohérence)
        coh_ch = self.roles["eeg"][:MAX_COH]
        coh_fs = {round(self.fs_of(c), 6) for c in coh_ch}
        coh_same = len(coh_fs) == 1                    # cohérence directe si même fréquence
        X = {}
        for c in self.roles["eeg"]:
            fs = self.fs_of(c)
            sp = self._spec(fs)
            f = sp["f"]
            w = self._win(self._read(c, t0, t1), fs, m)
            w = w - w.mean(axis=1, keepdims=True)
            F = np.fft.rfft(w[:, None, :] * sp["tapers"][None], axis=2)            # (m, tapers, nf)
            if coh_same and any(c is x for x in coh_ch):
                keep = f <= COH_BANDS[-1][2]
                X[id(c)] = F[:, :, keep]
            P = (np.abs(F) ** 2).mean(axis=1)
            del F
            bands = np.stack([P[:, b].mean(axis=1) for b in sp["bins"]], axis=1)
            lb = _log(bands)
            am = (f >= 20) & (f <= 40)
            lf = np.log10(f[am])
            slope = np.polyfit(lf, _log(P[:, am]).T, 1)[0]
            p = bands / bands.sum(axis=1, keepdims=True)
            sent = -(p * np.log(np.maximum(p, 1e-30))).sum(axis=1) / np.log(p.shape[1])
            cs = np.cumsum(bands, axis=1) / bands.sum(axis=1, keepdims=True)
            sef = EEG_F[np.minimum((cs < 0.9).sum(axis=1), len(EEG_F) - 1)]
            d1 = np.diff(w, axis=1)
            d2 = np.diff(d1, axis=1)
            v0, v1, v2 = w.var(axis=1), d1.var(axis=1), d2.var(axis=1)
            mob = np.sqrt(v1 / np.maximum(v0, 1e-30)) * fs           # Hz : indépendant de la fréquence
            comp = np.sqrt(v2 / np.maximum(v1, 1e-30)) / np.maximum(mob / fs, 1e-12)
            ll = _log(np.abs(d1).sum(axis=1) / self.win)              # par seconde
            zc = (np.diff(np.signbit(w), axis=1)).sum(axis=1) / self.win   # passages par seconde
            sd = np.sqrt(np.maximum(v0, 1e-30))[:, None]
            z = w / sd
            skew = (z ** 3).mean(axis=1)
            kurt = (z ** 4).mean(axis=1)
            dec = max(1, int(round(fs / 128.0)))          # entropie de permutation : délai ≈ 1/128 s
            pe = _perm_entropy(w[:, ::dec])
            out[f"EEG {c.name}"] = np.column_stack([lb, slope, sent, sef, _log(v0), mob, comp, ll, zc,
                                                    skew, kurt, pe])
        if len(coh_ch) >= 2:
            if not coh_same:                              # fréquences différentes : seule exception,
                cf = min(self.fs_of(c) for c in coh_ch)   # cohérence sur voies ramenées à la plus basse
                sp = self._spec(cf)
                for c in coh_ch:
                    w = self._win(read_common(c, t0, t1, cf), cf, m)
                    w = w - w.mean(axis=1, keepdims=True)
                    F = np.fft.rfft(w[:, None, :] * sp["tapers"][None], axis=2)
                    X[id(c)] = F[:, :, sp["f"] <= COH_BANDS[-1][2]]
                f = sp["f"]
            else:
                f = self._spec(self.fs_of(coh_ch[0]))["f"]
            f = f[f <= COH_BANDS[-1][2]]
            cols = []
            S = {id(c): (np.abs(X[id(c)]) ** 2).mean(axis=1) for c in coh_ch}
            bmask = [(f >= lo) & (f < hi) for _n, lo, hi in COH_BANDS]
            for i, a in enumerate(coh_ch):
                for b in coh_ch[i + 1:]:
                    Sab = (X[id(a)] * np.conj(X[id(b)])).mean(axis=1)
                    for bm in bmask:
                        num = np.abs(Sab[:, bm].sum(axis=1)) ** 2
                        den = S[id(a)][:, bm].sum(axis=1) * S[id(b)][:, bm].sum(axis=1)
                        cols.append(num / np.maximum(den, 1e-30))
            out["EEG coherence"] = np.column_stack(cols)
        del X
        # ---- EMG : passe-haut (réglable) puis RMS, à la fréquence de la voie
        for c in self.roles["emg"]:
            fs = self.fs_of(c)
            sp = self._spec(fs)
            f = sp["f"]
            x = self._read(c, t0, t1)
            hpf = min(self.emg_hp, fs / 2 * 0.9)
            hp = self._win(ss.sosfiltfilt(ss.butter(4, hpf, "highpass", fs=fs, output="sos"), x), fs, m)
            w = self._win(x, fs, m)
            w = w - w.mean(axis=1, keepdims=True)
            P = (np.abs(np.fft.rfft(w[:, None, :] * sp["tapers"][None], axis=2)) ** 2).mean(axis=1)
            bp = [P[:, (f >= lo) & (f < hi)].mean(axis=1) for lo, hi in self.emg_bands(fs)]
            sub = max(2, int(round(fs / 4)))                          # sous-fenêtres de 250 ms
            use = (hp.shape[1] // sub) * sub
            r = np.sqrt((hp[:, :use].reshape(m, -1, sub) ** 2).mean(axis=2))
            tw = _log(np.percentile(r, 95, axis=1)) - _log(np.median(r, axis=1))
            out[f"EMG {c.name}"] = np.column_stack([_log(np.sqrt((hp ** 2).mean(axis=1)))]
                                                   + [_log(v) for v in bp] + [tw])
        # ---- accéléromètre : mouvement (VeDBA) et posture
        if self.roles["acc"]:
            fs = self.fs_of(self.roles["acc"][0])
            e = int(round(fs))                                        # 1 s de marge de chaque côté
            xa = np.stack([self._read(c, t0 - 1.0, t1 + 1.0) for c in self.roles["acc"]])
            from scipy.ndimage import uniform_filter1d
            g = uniform_filter1d(xa, max(1, int(round(2 * fs))), axis=1, mode="nearest")   # gravité : 2 s
            dyn = np.sqrt(((xa - g) ** 2).sum(axis=0))[e:]
            g = g[:, e:]
            wv = self._win(dyn, fs, m)
            gm = np.stack([self._win(g[i], fs, m).mean(axis=1) for i in range(3)], axis=1)
            gn = gm / np.maximum(np.linalg.norm(gm, axis=1, keepdims=True), 1e-12)
            # mêmes angles (et même signe) que Signaux ▸ Accéléromètre ▸ Élévation / Inclinaison latérale
            pitch = np.degrees(np.arctan2(-gn[:, 0], np.hypot(gn[:, 1], gn[:, 2])))
            roll = np.degrees(np.arctan2(gn[:, 1], gn[:, 2]))
            out["Movement"] = np.column_stack([_log(wv.mean(axis=1)), _log(wv.std(axis=1)),
                                               _log(np.percentile(wv, 90, axis=1))])
            out["Posture"] = np.column_stack([pitch, roll])
        # ---- magnétomètre : vitesse de rotation du champ
        if self.roles["mag"]:
            fs = self.fs_of(self.roles["mag"][0])
            xm = np.stack([self._read(c, t0, t1) for c in self.roles["mag"]])
            u = xm / np.maximum(np.linalg.norm(xm, axis=0, keepdims=True), 1e-12)
            lag = max(1, int(round(fs / 8)))
            ang = np.degrees(np.arccos(np.clip((u[:, lag:] * u[:, :-lag]).sum(axis=0), -1, 1))) * fs / lag  # °/s
            ang = np.pad(ang, (0, lag), mode="edge")
            wr = self._win(ang, fs, m)
            out["Rotation"] = np.column_stack([_log(wr.mean(axis=1) + 1e-3), _log(wr.std(axis=1) + 1e-3)])
        # ---- PPG : pouls sur ppg_win s centrées
        for c in self.roles["ppg"]:
            fs = self.fs_of(c)
            extra = max(0.0, (self.ppg_win - self.win) / 2)
            x = self._read(c, t0 - extra, t1 + extra)
            sos = ss.butter(2, [max(0.3, self.pulse[0] * 0.7), min(fs / 2 * 0.9, self.pulse[1] * 1.5)], "bandpass",
                            fs=fs, output="sos")
            x = ss.sosfiltfilt(sos, x)
            nw = int(round((self.win + 2 * extra) * fs))
            w = self._win(x, fs, m, nw)
            w = (w - w.mean(axis=1, keepdims=True)) * np.hanning(nw)
            nf = 4 * nw
            P = np.abs(np.fft.rfft(w, n=nf, axis=1)) ** 2
            fp = np.fft.rfftfreq(nf, 1 / fs)
            band = (fp >= self.pulse[0]) & (fp <= self.pulse[1])
            i = np.argmax(P[:, band], axis=1)
            rate = fp[band][i] * 60.0
            near = np.abs(fp[band][None, :] - fp[band][i][:, None]) <= 0.1          # pic ± 0,1 Hz
            reg = (P[:, band] * near).sum(axis=1) / np.maximum(P[:, band].sum(axis=1), 1e-30)
            out[f"Pulse {c.name}"] = np.column_stack([rate, reg, _log(w.std(axis=1))])
        # ---- autres voies (lentes ou non) : moyenne et variabilité, à leur fréquence d'origine
        for c in self.roles["other"]:
            a = int(np.floor(t0 * c.fs))
            b = int(np.ceil(t1 * c.fs))
            x = np.asarray(c.read(max(0, a), max(0, min(c.n_samples, b))), np.float64)
            tt = (np.arange(max(0, a), max(0, a) + len(x)) + 0.5) / c.fs
            centers = origin + (np.arange(k0, k1) + 0.5) * self.step
            if len(x) < 2 or not np.isfinite(x).any():
                out[c.name] = np.zeros((m, 2))
                continue
            ok = np.isfinite(x)
            mean = np.interp(centers, tt[ok], x[ok])
            if c.fs * self.win >= 3:                    # assez d'échantillons dans la fenêtre : écart-type
                idx = np.searchsorted(tt, centers - self.win / 2), np.searchsorted(tt, centers + self.win / 2)
                cs = np.r_[0.0, np.cumsum(np.where(ok, x, 0.0))]
                cs2 = np.r_[0.0, np.cumsum(np.where(ok, x, 0.0) ** 2)]
                nn = np.maximum(idx[1] - idx[0], 1)
                mu = (cs[idx[1]] - cs[idx[0]]) / nn
                var = (cs2[idx[1]] - cs2[idx[0]]) / nn - mu ** 2
                mean = np.where(idx[1] > idx[0], mu, mean)
            else:                                       # voie lente : variation locale (dérivée)
                var = np.gradient(mean) ** 2
            out[c.name] = np.column_stack([mean, _log(np.sqrt(np.maximum(var, 0)) + 1e-12)])
        return out


def interpretable(F, ex):
    """Quelques mesures lisibles par seconde, pour décrire les clusters : {nom: valeurs}."""
    out = {}
    for name, mod, names in ex.blocks():
        A = F[name]
        if mod == "eeg":
            L = len(EEG_F)                                             # aucune bande propre à une espèce
            out.setdefault("power", []).append(A[:, L + 3])            # log10 variance
            out.setdefault("SEF90", []).append(A[:, L + 2])            # Hz
            out.setdefault("slope", []).append(A[:, L])                # pente 1/f (20–40 Hz)
            out.setdefault("spectral entropy", []).append(A[:, L + 1])
        elif mod == "emg":
            out.setdefault("EMG", []).append(A[:, 0])                  # log10 RMS
        elif mod == "movement":
            out["movement"] = [A[:, 0]]                                # log10 VeDBA
        elif mod == "posture":
            out["pitch"], out["roll"] = [A[:, 0]], [A[:, 1]]          # degrés
        elif mod == "rotation":
            out["rotation"] = [A[:, 0]]                                # log10
        elif mod == "pulse":
            out.setdefault("pulse", []).append(A[:, 0])                # bpm
            out.setdefault("pulse regularity", []).append(A[:, 1])
        elif mod == "other":
            out[name] = [A[:, 0]]                                      # moyenne (unité de la voie)
    res = {k: np.mean(np.vstack(v), axis=0) for k, v in out.items()}
    for k in ("EMG", "movement", "rotation"):                          # unités de la voie (tonus, g…)
        if k in res:
            res[k] = 10.0 ** res[k]
    return res


# mesures lisibles : (clé, libellé) dans l'ordre d'affichage
READABLE = (("EMG", "Tonus (EMG RMS)"), ("pulse", "Pouls (bpm)"), ("pulse regularity", "Régularité du pouls"),
            ("movement", "Mouvement (VeDBA)"), ("pitch", "Posture : élévation (pitch, °)"),
            ("roll", "Posture : inclinaison latérale (roll / bank, °)"), ("rotation", "Rotation (magnétomètre)"),
            ("power", "EEG : puissance (log)"), ("SEF90", "EEG : SEF90 (Hz)"), ("slope", "EEG : pente 1/f"),
            ("spectral entropy", "EEG : entropie spectrale"))
