"""Chaîne commune des scorages automatique (supervisé) et non supervisé : mesures, normalisation,
contexte, lissage HMM. Sans interface.

Valeurs FIXES (identiques pour toutes les espèces, décrites dans le manuel § 10.6–10.7) :
  * résolution : fenêtre WIN = 2 s centrée sur chaque pas de STEP = 1 s ;
  * chaque voie à SA fréquence d'échantillonnage (option : tout rééchantillonner) ;
  * EEG : passe-haut EEG_HP = 0,3 Hz (option : notch 50 / 60 Hz) ; par voie, AUCUNE bande nommée
    ni rapport : log-puissance par bandes de 1 Hz (0,5–45 Hz), pente 1/f (20–40 Hz), pic spectral
    une fois le 1/f retiré (fréquence, proéminence), SEF90, entropie spectrale, Hjorth, longueur de
    ligne, passages à zéro, asymétrie, aplatissement, entropie de permutation ; puissance et SEF90
    sur la seconde elle-même ; entre voies : cohérence par octave ;
  * EMG : passe-haut EMG_HP = 10 Hz ; tonus = RMS ; puissance par octave (10 Hz -> fs/2, ≤ 1 kHz) ;
    bouffées ; tonus sur la seconde ;
  * accéléromètre : mouvement (VeDBA : moyenne, variabilité, 90e centile, part du temps au-dessus de
    MOVE_THR_G = 0,02 g, mouvement sur la seconde) ; posture (élévation, inclinaison latérale) ;
  * PPG : fréquence, régularité et amplitude du pouls sur PPG_WIN = 8 s (plage attendue : réglage) ;
  * autres voies : moyenne et variabilité ;
  * normalisation : médiane / écart interquartile par enregistrement, bornée ; EEG et cohérence sur la
    référence choisie (inactivité, piste d'activité, tout) ; EMG, mouvement, posture, pouls, autres
    voies TOUJOURS sur tout l'enregistrement (l'inactivité est repérée sur le mouvement / l'EMG :
    normaliser ces mesures sur elle serait circulaire et écraserait l'éveil actif) ;
  * EMG relatif (médiane des ±EMG_REF_S/2), écart des mesures « 1 s » à leur médiane des ±LOCAL_S/2,
    contexte : moyennes glissantes sur ±CTX_S ;
  * HMM : aucune transition interdite (pseudo-compte), force réglable (HMM_STRENGTH par défaut).
"""
from __future__ import annotations

import numpy as np
from scipy import signal as ss

WIN = 2.0                      # s : fenêtre d'analyse
STEP = 1.0                     # s : une décision par seconde
EEG_HP = 0.3                   # Hz : passe-haut de l'EEG (toujours)
NOTCH_CHOICES = (0, 50, 60)    # Hz : notch du secteur sur l'EEG (0 = aucun)
EMG_HP = 10.0                  # Hz : passe-haut de l'EMG (tonus musculaire), partout dans SnooPy
MOVE_THR_G = 0.02              # g : seuil du VeDBA pour la part du temps en mouvement
PPG_WIN = 8.0                  # s : fenêtre du pouls
LOCAL_S = 61.0                 # s : niveau local des mesures « 1 s » (médiane des ±30 s)
EMG_REF_S = 301.0              # s : EMG relatif (médiane des ±2,5 min)
CTX_S = (5.0, 30.0)            # s : contexte (moyennes glissantes sur ± ces durées)
HMM_STRENGTH = 0.1             # lissage HMM par défaut
NORM_MODES = ("inactive", "activity", "all")
REF_MODALITIES = ("eeg", "coherence")    # seules normalisées sur la référence choisie ; les autres : tout
NORM_TIP = "Référence de la normalisation de l'EEG (et de la cohérence) : médiane / écart interquartile par enregistrement. Phases d'inactivité (automatique) : immobilité repérée sur l'accéléromètre (sinon l'EMG). Piste d'activité : secondes sans mouvement d'après la piste d'événements (Outils ▸ Détection de l'activité), lissée. Tout l'enregistrement. EMG, mouvement, posture et pouls sont toujours normalisés sur tout l'enregistrement."   # aide du réglage (les deux fenêtres)
FILTER_MARGIN = 10.0           # s lus en plus de chaque côté (bords des filtres)
EEG_F = np.arange(0.5, 45.01, 1.0)                     # centres des bandes de 1 Hz
COH_BANDS = (("0.5-1Hz", 0.5, 1.0), ("1-2Hz", 1.0, 2.0), ("2-4Hz", 2.0, 4.0), ("4-8Hz", 4.0, 8.0),
             ("8-16Hz", 8.0, 16.0), ("16-32Hz", 16.0, 32.0), ("32-45Hz", 32.0, 45.0))
MAX_COH = 16                                           # voies EEG au plus dans la cohérence
ROLES = ("eeg", "emg", "acc", "ppg", "other")
# EMG, modèle supervisé : octaves FIXES (mêmes colonnes quelle que soit la fréquence ; au-delà de fs/2 : vide)
EMG_OCTAVES = ((10.0, 20.0), (20.0, 40.0), (40.0, 80.0), (80.0, 160.0), (160.0, 320.0), (320.0, 640.0),
               (640.0, 1000.0))
EEG_MEASURES = ("slope", "peak freq", "peak prominence", "spectral entropy", "SEF90", "activity", "mobility",
                "complexity", "line length", "zero crossings", "skewness", "kurtosis", "permutation entropy",
                "power 1s", "SEF90 1s")
ROLE_PREFIX = {"eeg": "EEG", "emg": "EMG", "ppg": "PPG", "other": "Other"}


# ---------------------------------------------------------------------------
# lecture
def read_common(ch, t0, t1, fs):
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


def acc_to_g(unit) -> float:
    """Facteur vers g d'après l'unité de l'accéléromètre (g, mg, m/s² ; inconnue : g)."""
    u = (unit or "").strip().replace(" ", "")
    if u in ("m/s²", "m/s2", "m.s-2", "ms-2", "m·s⁻²"):
        return 1.0 / 9.80665
    from snoopy.gui.display import parse_unit
    canon, _w, _sq, inh = parse_unit(u)
    return inh if canon == "g" else 1.0


def _log(x):
    return np.log10(np.maximum(x, 1e-30))


def _perm_entropy(w, order=3):
    """Entropie de permutation normalisée (ordre 3, délai 1) de chaque ligne de w."""
    m, n = w.shape
    v = np.stack([w[:, i:n - order + 1 + i] for i in range(order)], axis=2)
    code = np.argsort(v, axis=2) @ np.array([9, 3, 1])
    counts = np.stack([(code == c).sum(axis=1) for c in np.unique(code)], axis=1).astype(float)
    p = counts / counts.sum(axis=1, keepdims=True)
    h = -(p * np.log(np.where(p > 0, p, 1.0))).sum(axis=1)
    return h / np.log(6.0)


def _sef90(bands):
    cs = np.cumsum(bands, axis=1) / np.maximum(bands.sum(axis=1, keepdims=True), 1e-30)
    return EEG_F[np.minimum((cs < 0.9).sum(axis=1), len(EEG_F) - 1)]


# ---------------------------------------------------------------------------
# mesures
class Extractor:
    """Mesures d'un enregistrement ; roles : {rôle: [voies]} (acc : 3 voies X, Y, Z).
    label : « channel » (blocs nommés d'après les voies : non supervisé) ou « role » (EEG1, EEG2…,
    EMG1 : supervisé, pour appliquer un modèle à des enregistrements aux noms de voies différents)."""

    def __init__(self, roles, pulse_bpm=(200.0, 700.0), resample=None, notch=0, label="channel",
                 win=WIN, step=STEP):
        self.roles = {r: list(roles.get(r) or []) for r in ROLES}
        if self.roles["acc"] and len(self.roles["acc"]) != 3:
            raise ValueError("acc : 3 voies X, Y, Z attendues")
        if not any(self.roles[r] for r in ROLES):
            raise ValueError("aucune voie choisie")
        self.win, self.step = float(win), float(step)
        self.pulse = (pulse_bpm[0] / 60.0, pulse_bpm[1] / 60.0)
        self.resample = float(resample) if resample else None
        self.notch = float(notch or 0)
        self.label = label
        self._specs = {}
        if self.roles["acc"] and len({round(self.fs_of(c), 6) for c in self.roles["acc"]}) > 1:
            raise ValueError("acc : les 3 voies X, Y, Z doivent avoir la même fréquence "
                             "(ou cocher le rééchantillonnage)")

    def fs_of(self, c):
        return self.resample or float(c.fs)

    def _read(self, c, t0, t1):
        return read_common(c, t0, t1, self.resample) if self.resample else read_native(c, t0, t1)

    def _read_filtered(self, c, t0, t1, sos_list):
        """Lecture avec FILTER_MARGIN s de marge, filtres aller-retour, marge retirée."""
        fs = self.fs_of(c)
        x = self._read(c, t0 - FILTER_MARGIN, t1 + FILTER_MARGIN)
        for sos in sos_list:
            x = ss.sosfiltfilt(sos, x)
        e = int(round(FILTER_MARGIN * fs))
        return x[e:e + int(round((t1 - t0) * fs))]

    def eeg_filters(self, fs):
        out = [ss.butter(2, EEG_HP, "highpass", fs=fs, output="sos")]
        if self.notch and self.notch < fs / 2 * 0.95:
            b, a = ss.iirnotch(self.notch, 30.0, fs=fs)
            out.append(ss.tf2sos(b, a))
        return out

    def _spec(self, fs):
        if fs not in self._specs:
            ns = int(round(self.win * fs))
            f = np.fft.rfftfreq(ns, 1 / fs)
            n1 = int(round(self.step * fs))
            f1 = np.fft.rfftfreq(n1, 1 / fs)
            self._specs[fs] = dict(ns=ns, tapers=ss.windows.dpss(ns, 2.0, 3), f=f,
                                   bins=[(f >= c - 0.5) & (f < c + 0.5) for c in EEG_F],
                                   n1=n1, hann1=np.hanning(n1),
                                   bins1=[(f1 >= c - 0.5) & (f1 < c + 0.5) for c in EEG_F])
        return self._specs[fs]

    def _win(self, x, fs, m, nwin=None):
        """m fenêtres de nwin échantillons ; la k-ième commence à k·step s (positions sur le TEMPS)."""
        ns = int(nwin or round(self.win * fs))
        starts = np.round(np.arange(m) * self.step * fs).astype(np.int64)
        idx = np.minimum(starts[:, None] + np.arange(ns)[None, :], len(x) - 1)
        return x[idx]

    def _center(self, w, fs):
        """La seconde décidée, au centre de chaque fenêtre."""
        c0 = int(round((self.win - self.step) / 2 * fs))
        return w[:, c0:c0 + int(round(self.step * fs))]

    @staticmethod
    def emg_bands(fs):
        """Bandes d'une octave de l'EMG, du passe-haut jusqu'à fs/2 (au plus 1 kHz)."""
        top = min(fs / 2 * 0.95, 1000.0)
        out, lo = [], EMG_HP
        while lo * 2 <= top + 1e-9:
            out.append((lo, lo * 2))
            lo *= 2
        if lo < top * 0.98:
            out.append((lo, top))
        return out or [(EMG_HP, top)]

    def bands_for(self, fs):
        return EMG_OCTAVES if self.label == "role" else self.emg_bands(fs)

    def step_bytes(self):
        tot = 0.0
        for r in ROLES:
            for c in self.roles[r]:
                tot += self.win * self.fs_of(c) * (8 * 3 + (16 * 3 * 2 if r == "eeg" else 0))
        return max(tot, 1.0)

    def name_of(self, role, i, c):
        return c.name if self.label == "channel" else f"{ROLE_PREFIX[role]}{i + 1}"

    # ------------------------------------------------------------------ noms des blocs
    def blocks(self):
        """[(nom du bloc, modalité, noms des mesures)] dans l'ordre de compute()."""
        out = []
        for i, c in enumerate(self.roles["eeg"]):
            nm = self.name_of("eeg", i, c)
            out.append((f"EEG {nm}" if self.label == "channel" else nm, "eeg",
                        [f"{nm} {v:g}Hz" for v in EEG_F] + [f"{nm} {k}" for k in EEG_MEASURES]))
        coh = self.roles["eeg"][:MAX_COH]
        if len(coh) >= 2:
            nn = [self.name_of("eeg", i, c) for i, c in enumerate(coh)]
            out.append(("EEG coherence", "coherence", [f"coh {a}-{b} {bn}" for i, a in enumerate(nn)
                                                       for b in nn[i + 1:] for bn, _l, _h in COH_BANDS]))
        for i, c in enumerate(self.roles["emg"]):
            nm = self.name_of("emg", i, c)
            bands = [f"{lo:g}-{hi:.0f}Hz" for lo, hi in self.bands_for(self.fs_of(c))]
            out.append((f"EMG {nm}" if self.label == "channel" else nm, "emg",
                        [f"{nm} {k}" for k in ["rms"] + bands + ["twitch", "rms 1s"]]))
        if self.roles["acc"]:
            out.append(("Movement", "movement", ["vedba", "vedba var", "vedba p90", "move frac", "vedba 1s"]))
            out.append(("Posture", "posture", ["pitch", "roll"]))
        for i, c in enumerate(self.roles["ppg"]):
            nm = self.name_of("ppg", i, c)
            out.append((f"Pulse {nm}" if self.label == "channel" else nm, "pulse",
                        [f"{nm} {k}" for k in ("rate", "regularity", "amplitude")]))
        for i, c in enumerate(self.roles["other"]):
            nm = self.name_of("other", i, c)
            out.append((nm, "other", [f"{nm} mean", f"{nm} var"]))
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
        bnames = [b[0] for b in self.blocks()]
        out = {}
        # ---- EEG, voie par voie (passe-haut 0,3 Hz, notch en option)
        coh_ch = self.roles["eeg"][:MAX_COH]
        coh_same = len({round(self.fs_of(c), 6) for c in coh_ch}) == 1
        X = {}
        bi = 0
        for c in self.roles["eeg"]:
            fs = self.fs_of(c)
            sp = self._spec(fs)
            f = sp["f"]
            x = self._read_filtered(c, t0, t1, self.eeg_filters(fs))
            w = self._win(x, fs, m)
            w = w - w.mean(axis=1, keepdims=True)
            F = np.fft.rfft(w[:, None, :] * sp["tapers"][None], axis=2)
            if coh_same and any(c is y for y in coh_ch):
                X[id(c)] = F[:, :, f <= COH_BANDS[-1][2]]
            P = (np.abs(F) ** 2).mean(axis=1)
            del F
            bands = np.stack([P[:, b].mean(axis=1) for b in sp["bins"]], axis=1)
            lb = _log(bands)
            am = (f >= 20) & (f <= 40)
            slope = np.polyfit(np.log10(f[am]), _log(P[:, am]).T, 1)[0]
            # pic spectral une fois la composante 1/f (droite log-log sur 1–45 Hz) retirée
            fm = EEG_F >= 1.0
            lf = np.log10(EEG_F[fm])
            coef = np.polyfit(lf, lb[:, fm].T, 1)
            resid = lb[:, fm] - (coef[0][:, None] * lf[None, :] + coef[1][:, None])
            ip = np.argmax(resid, axis=1)
            peak_f = EEG_F[fm][ip]
            peak_p = resid[np.arange(m), ip]
            p = bands / np.maximum(bands.sum(axis=1, keepdims=True), 1e-30)
            sent = -(p * np.log(np.maximum(p, 1e-30))).sum(axis=1) / np.log(p.shape[1])
            sef = _sef90(bands)
            d1 = np.diff(w, axis=1)
            d2 = np.diff(d1, axis=1)
            v0, v1, v2 = w.var(axis=1), d1.var(axis=1), d2.var(axis=1)
            mob = np.sqrt(v1 / np.maximum(v0, 1e-30)) * fs
            comp = np.sqrt(v2 / np.maximum(v1, 1e-30)) / np.maximum(mob / fs, 1e-12)
            ll = _log(np.abs(d1).sum(axis=1) / self.win)
            zc = (np.diff(np.signbit(w), axis=1)).sum(axis=1) / self.win
            z = w / np.sqrt(np.maximum(v0, 1e-30))[:, None]
            skew = (z ** 3).mean(axis=1)
            kurt = (z ** 4).mean(axis=1)
            dec = max(1, int(round(fs / 128.0)))          # entropie de permutation : délai ≈ 1/128 s
            pe = _perm_entropy(w[:, ::dec])
            # la seconde elle-même (épisodes brefs)
            s1 = self._center(w, fs)
            s1 = s1 - s1.mean(axis=1, keepdims=True)
            P1 = np.abs(np.fft.rfft(s1 * sp["hann1"], axis=1)) ** 2
            b1 = np.stack([P1[:, b].mean(axis=1) if b.any() else np.zeros(m) for b in sp["bins1"]], axis=1)
            out[bnames[bi]] = np.column_stack([lb, slope, peak_f, peak_p, sent, sef, _log(v0), mob, comp, ll, zc,
                                               skew, kurt, pe, _log(s1.var(axis=1)), _sef90(b1)])
            bi += 1
        if len(coh_ch) >= 2:
            if not coh_same:                              # fréquences différentes : la plus basse
                cf = min(self.fs_of(c) for c in coh_ch)
                sp = self._spec(cf)
                for c in coh_ch:
                    x = read_common(c, t0 - FILTER_MARGIN, t1 + FILTER_MARGIN, cf)
                    for sos in self.eeg_filters(cf):
                        x = ss.sosfiltfilt(sos, x)
                    e = int(round(FILTER_MARGIN * cf))
                    w = self._win(x[e:], cf, m)
                    w = w - w.mean(axis=1, keepdims=True)
                    F = np.fft.rfft(w[:, None, :] * sp["tapers"][None], axis=2)
                    X[id(c)] = F[:, :, sp["f"] <= COH_BANDS[-1][2]]
                f = sp["f"]
            else:
                f = self._spec(self.fs_of(coh_ch[0]))["f"]
            f = f[f <= COH_BANDS[-1][2]]
            S = {id(c): (np.abs(X[id(c)]) ** 2).mean(axis=1) for c in coh_ch}
            bmask = [(f >= lo) & (f < hi) for _n, lo, hi in COH_BANDS]
            cols = []
            for i, a in enumerate(coh_ch):
                for b in coh_ch[i + 1:]:
                    Sab = (X[id(a)] * np.conj(X[id(b)])).mean(axis=1)
                    for bm in bmask:
                        num = np.abs(Sab[:, bm].sum(axis=1)) ** 2
                        den = S[id(a)][:, bm].sum(axis=1) * S[id(b)][:, bm].sum(axis=1)
                        cols.append(num / np.maximum(den, 1e-30))
            out["EEG coherence"] = np.column_stack(cols)
            bi += 1
        del X
        # ---- EMG : passe-haut 10 Hz, tonus, octaves, bouffées
        for c in self.roles["emg"]:
            fs = self.fs_of(c)
            hpf = min(EMG_HP, fs / 2 * 0.9)
            hp = self._win(self._read_filtered(c, t0, t1, [ss.butter(4, hpf, "highpass", fs=fs, output="sos")]),
                           fs, m)
            sp = self._spec(fs)
            f = sp["f"]
            P = (np.abs(np.fft.rfft(hp[:, None, :] * sp["tapers"][None], axis=2)) ** 2).mean(axis=1)
            top = min(fs / 2 * 0.95, 1000.0)
            bp = [P[:, (f >= lo) & (f < min(hi, top))].mean(axis=1) if lo < top else np.full(m, np.nan)
                  for lo, hi in self.bands_for(fs)]
            sub = max(2, int(round(fs / 4)))                          # tranches de 250 ms
            use = (hp.shape[1] // sub) * sub
            r = np.sqrt((hp[:, :use].reshape(m, -1, sub) ** 2).mean(axis=2))
            tw = _log(np.percentile(r, 95, axis=1)) - _log(np.median(r, axis=1))
            h1 = self._center(hp, fs)
            out[bnames[bi]] = np.column_stack([_log(np.sqrt((hp ** 2).mean(axis=1)))] + [_log(v) for v in bp]
                                              + [tw, _log(np.sqrt((h1 ** 2).mean(axis=1)))])
            bi += 1
        # ---- accéléromètre : mouvement (VeDBA) et posture
        if self.roles["acc"]:
            fs = self.fs_of(self.roles["acc"][0])
            e = int(round(fs))
            xa = np.stack([self._read(c, t0 - 1.0, t1 + 1.0) for c in self.roles["acc"]])
            from scipy.ndimage import uniform_filter1d
            g = uniform_filter1d(xa, max(1, int(round(2 * fs))), axis=1, mode="nearest")   # gravité : 2 s
            dyn = np.sqrt(((xa - g) ** 2).sum(axis=0))[e:]
            g = g[:, e:]
            wv = self._win(dyn, fs, m)
            to_g = acc_to_g(self.roles["acc"][0].unit)
            gm = np.stack([self._win(g[i], fs, m).mean(axis=1) for i in range(3)], axis=1)
            gn = gm / np.maximum(np.linalg.norm(gm, axis=1, keepdims=True), 1e-12)
            pitch = np.degrees(np.arctan2(-gn[:, 0], np.hypot(gn[:, 1], gn[:, 2])))
            roll = np.degrees(np.arctan2(gn[:, 1], gn[:, 2]))
            out["Movement"] = np.column_stack([_log(wv.mean(axis=1)), _log(wv.std(axis=1)),
                                               _log(np.percentile(wv, 90, axis=1)),
                                               (wv * to_g > MOVE_THR_G).mean(axis=1),
                                               _log(self._center(wv, fs).mean(axis=1))])
            out["Posture"] = np.column_stack([pitch, roll])
            bi += 2
        # ---- PPG : pouls sur PPG_WIN s centrées
        for c in self.roles["ppg"]:
            fs = self.fs_of(c)
            extra = max(0.0, (PPG_WIN - self.win) / 2)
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
            near = np.abs(fp[band][None, :] - fp[band][i][:, None]) <= 0.1
            reg = (P[:, band] * near).sum(axis=1) / np.maximum(P[:, band].sum(axis=1), 1e-30)
            out[bnames[bi]] = np.column_stack([fp[band][i] * 60.0, reg, _log(w.std(axis=1))])
            bi += 1
        # ---- autres voies : moyenne et variabilité, à leur fréquence d'origine
        for c in self.roles["other"]:
            a = int(np.floor(t0 * c.fs))
            b = int(np.ceil(t1 * c.fs))
            x = np.asarray(c.read(max(0, a), max(0, min(c.n_samples, b))), np.float64)
            tt = (np.arange(max(0, a), max(0, a) + len(x)) + 0.5) / c.fs
            centers = origin + (np.arange(k0, k1) + 0.5) * self.step
            if len(x) < 2 or not np.isfinite(x).any():
                out[bnames[bi]] = np.zeros((m, 2))
                bi += 1
                continue
            ok = np.isfinite(x)
            mean = np.interp(centers, tt[ok], x[ok])
            if c.fs * self.win >= 3:
                idx = np.searchsorted(tt, centers - self.win / 2), np.searchsorted(tt, centers + self.win / 2)
                cs = np.r_[0.0, np.cumsum(np.where(ok, x, 0.0))]
                cs2 = np.r_[0.0, np.cumsum(np.where(ok, x, 0.0) ** 2)]
                nn = np.maximum(idx[1] - idx[0], 1)
                mu = (cs[idx[1]] - cs[idx[0]]) / nn
                var = (cs2[idx[1]] - cs2[idx[0]]) / nn - mu ** 2
                mean = np.where(idx[1] > idx[0], mu, mean)
            else:
                var = np.gradient(mean) ** 2
            out[bnames[bi]] = np.column_stack([mean, _log(np.sqrt(np.maximum(var, 0)) + 1e-12)])
            bi += 1
        return out


# ---------------------------------------------------------------------------
# normalisation
def inactive_mask(F, blocks, step=STEP, smooth_s=10.0, min_s=10.0):
    """Pas d'INACTIVITÉ : VeDBA (sinon tonus du 1er EMG) lissé sur smooth_s (médiane), séparé en deux
    groupes par un mélange de deux gaussiennes appris sur l'enregistrement (aucun seuil) ; groupe le
    plus bas, périodes d'au moins min_s. None si l'inactivité ne peut pas être repérée."""
    from scipy.ndimage import median_filter
    v = None
    for name, mod, _names in blocks:
        if mod == "movement":
            v = np.asarray(F[name][:, 0], np.float64)
            break
    if v is None:
        v = next((np.asarray(F[name][:, 0], np.float64) for name, mod, _n in blocks if mod == "emg"), None)
    if v is None:
        return None
    ok = np.isfinite(v)
    if ok.sum() < 600:
        return None
    v = median_filter(np.where(ok, v, np.nanmedian(v)), size=max(3, int(smooth_s / step)) | 1, mode="nearest")
    from sklearn.mixture import GaussianMixture
    sub = v[ok][:: max(1, ok.sum() // 50000)]
    gm = GaussianMixture(2, random_state=0).fit(sub[:, None])
    low = int(np.argmin(gm.means_.ravel()))
    msk = (gm.predict(v[:, None]) == low) & ok
    x = np.r_[False, msk, False].astype(np.int8)
    d = np.diff(x)
    out = np.zeros(len(msk), bool)
    for a, b in zip(np.where(d == 1)[0], np.where(d == -1)[0]):
        if (b - a) * step >= min_s:
            out[a:b] = True
    return out if out.mean() >= 0.05 else None


def reference_rows(F, blocks, n, mode="inactive", ref=None, step=STEP, within=None):
    """Pas de référence de la normalisation. mode : « inactive » (automatique), « activity »
    (ref = pas inactifs d'après la piste d'activité), « all ». within : pas utilisables (masque).
    Moins de 10 min de référence : tous les pas utilisables."""
    base = np.ones(n, bool) if within is None else np.asarray(within, bool)[:n]
    r = None
    if mode == "activity" and ref is not None:
        r = np.zeros(n, bool)
        rr = np.asarray(ref, bool)[:n]
        r[:len(rr)] = rr
    elif mode == "inactive":
        r = inactive_mask(F, blocks, step)
    if r is None:
        return base
    r = r & base
    return r if r.sum() * step >= 600 else base


def normalize(F, blocks, ref_rows, step=STEP, max_fit=60000, base_rows=None):
    """Z-score robuste de chaque mesure (médiane, écart interquartile / 1,349), borné à ±8, NaN -> 0 ;
    EEG et cohérence (REF_MODALITIES) : sur les pas de référence ref_rows ; EMG, mouvement, posture,
    pouls, autres : sur tous les pas utilisables (base_rows, défaut : tous). Puis ajouts : EMG relatif
    (tonus moins sa médiane des ±2,5 min) et écart de chaque mesure « 1 s » à sa médiane des ±30 s.
    -> (blocs normalisés {nom: (n, d)}, blocs décrits)."""
    from scipy.ndimage import median_filter
    rng = np.random.default_rng(0)

    def rows(m):
        i = np.where(m)[0]
        return np.sort(rng.choice(i, max_fit, replace=False)) if len(i) > max_fit else i
    n = len(next(iter(F.values()))) if F else 0
    idx_ref = rows(ref_rows)
    idx_all = rows(np.ones(n, bool) if base_rows is None else np.asarray(base_rows, bool)[:n])
    w_loc = max(3, int(LOCAL_S / step)) | 1
    w_emg = max(3, int(EMG_REF_S / step)) | 1
    import warnings
    out, desc = {}, []
    for name, mod, names in blocks:
        A = np.asarray(F[name], np.float64)
        A = np.where(np.isfinite(A), A, np.nan)
        idx = idx_ref if mod in REF_MODALITIES else idx_all
        R = A[idx] if len(idx) else A
        with warnings.catch_warnings():                 # colonne vide (octave EMG au-delà de fs/2) : 0
            warnings.simplefilter("ignore", RuntimeWarning)
            med = np.nan_to_num(np.nanmedian(R, axis=0))
            iqr = np.nan_to_num(np.nanpercentile(R, 75, axis=0) - np.nanpercentile(R, 25, axis=0))
        Z = np.nan_to_num(np.clip((A - med) / np.where(iqr > 1e-12, iqr / 1.349, 1.0), -8, 8))
        extra, enames = [], []
        if mod == "emg":
            extra.append(Z[:, 0] - median_filter(Z[:, 0], size=w_emg, mode="nearest"))
            enames.append(names[0] + " rel")
        for j, nm in enumerate(names):
            if nm.endswith(" 1s"):
                extra.append(Z[:, j] - median_filter(Z[:, j], size=w_loc, mode="nearest"))
                enames.append(nm + " dev")
        if extra:
            Z = np.column_stack([Z] + extra)
        out[name] = Z.astype(np.float32)
        desc.append((name, mod, list(names) + enames))
    return out, desc


def context(X, step=STEP, spans=CTX_S):
    """Moyennes glissantes sur ± chaque durée de spans -> colonnes ajoutées (n, d·len(spans))."""
    from scipy.ndimage import uniform_filter1d
    spans = [s for s in (spans or ()) if s and s > 0]
    if not spans:
        return np.zeros((len(X), 0), np.float32)
    return np.hstack([uniform_filter1d(np.asarray(X, np.float32), max(1, int(round(2 * s / step)) | 1), axis=0,
                                       mode="nearest") for s in spans]).astype(np.float32)


def summary_columns(desc):
    """Colonnes de synthèse (sans les 45 bandes de 1 Hz ni la cohérence) : celles qui reçoivent le
    contexte dans le scorage supervisé. -> [(bloc, indices)]."""
    out = []
    for name, mod, names in desc:
        if mod == "coherence":
            continue
        out.append((name, [j for j, nm in enumerate(names) if not nm.endswith("Hz")]))
    return out


def design_matrix(Fz, desc, step=STEP):
    """Scorage supervisé : toutes les mesures normalisées + contexte (±5 s, ±30 s) des colonnes de
    synthèse. -> (X float32, noms)."""
    X = np.hstack([Fz[name] for name, _m, _n in desc]).astype(np.float32)
    names = [nm for _b, _m, nn in desc for nm in nn]
    cols = [(name, j) for name, js in summary_columns(desc) for j in js]
    S = np.column_stack([Fz[name][:, j] for name, j in cols]) if cols else np.zeros((len(X), 0))
    C = context(S, step)
    label = {(b, i): n for b, _m, nn in desc for i, n in enumerate(nn)}
    cn = [f"ctx±{s:g}s {label[(name, j)]}" for s in CTX_S for name, j in cols]
    return np.hstack([X, C]).astype(np.float32), names + cn


# ---------------------------------------------------------------------------
# HMM
def transitions(labels_list, n_states, pseudo=1.0):
    """Matrice de transition (pas -> pas) comptée avec pseudo-compte : aucune nulle."""
    C = np.full((n_states, n_states), float(pseudo))
    for y in labels_list:
        y = np.asarray(y)
        ok = (y[:-1] >= 0) & (y[1:] >= 0)
        np.add.at(C, (y[:-1][ok], y[1:][ok]), 1.0)
    return C / C.sum(axis=1, keepdims=True)


def viterbi(proba, prior, A, strength=HMM_STRENGTH):
    """Séquence la plus probable ; strength : poids des transitions (0 = probabilités seules)."""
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


def posterior(proba, prior, A, strength=HMM_STRENGTH):
    """Probabilités a posteriori (forward-backward, normalisé)."""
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
