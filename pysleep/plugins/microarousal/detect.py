"""Détection des micro-éveils (MA) du sommeil, en continu (sans seuil sur un signal).

Principe :
  * mesures continues toutes les 0,25 s (signaux rééchantillonnés à 128 Hz : indépendant de
    la fréquence d'acquisition) :
      - EEG (moyenne des log-puissances des voies choisies), fenêtre de Hann de 1 s centrée :
        delta 1–4 Hz, thêta 6–9, sigma 10–15 (fuseaux), bêta 16–30, gamma 30–45, total,
        pente 1/f (20–45 Hz) ;
      - EMG : amplitude (RMS) au-dessus de 20 Hz sur 0,25 s ;
      - accéléromètre : mouvement (passe-haut 1 Hz, sans la gravité) sur 0,25 s ;
    chacune aussi lissée sur 1 s, et rapportée au niveau du SOMMEIL environnant (médiane des
    ±30 s de sommeil) : normalisation, pas seuil ;
  * apprentissage sur l'enregistrement lui-même, d'après son hypnogramme (manuel ou automatique) :
    instants « sûrs » (cœur des épisodes d'au moins 20 s, à plus de 3 s d'une transition) ;
      - signature corticale : EEG seul, éveil (ex. AW + QW) contre sommeil (ex. SWS + PS) ;
      - signature motrice : EMG + accéléromètre, éveil actif (ex. AW) contre sommeil ;
    deux forêts aléatoires -> probabilités continues d'éveil cortical / moteur ;
  * micro-éveil = segment, dans le sommeil (ou dans un bref épisode d'éveil entouré de
    sommeil), où l'éveil cortical est plus probable que le sommeil (probabilité > 0,5,
    lissée sur 0,5 s) ; segments séparés de moins de `merge_s` fusionnés ; durée entre
    `min_s` et `max_s` (définition) ; un segment collé à un épisode d'éveil (transition vers
    l'éveil) n'est pas un micro-éveil ;
  * types (noms écrits dans les fichiers : anglais, sans abréviation) : « Micro-arousal »
    (éveil cortical, avec ou sans mouvement : noté en commentaire) et « Micro-movement »
    (signature motrice : EMG / mouvement), détectés INDÉPENDAMMENT : un mouvement pendant un
    micro-éveil est aussi un micromouvement ; chacun sa durée minimale ;
  * option « sommeil stable avant » (critère AASM humain : 10 s ; 0 par défaut chez le rat) :
    sommeil ininterrompu, sans autre micro-éveil, pendant ce temps avant chaque micro-éveil ;
  * états où l'EEG ressemble à l'éveil (PS) : classifieur « éveil contre cet état » ; on peut
    aussi y exiger une hausse EMG / mouvement (règle AASM du sommeil paradoxal).

Les fichiers de données ne sont jamais modifiés.
"""
from __future__ import annotations

import numpy as np
from scipy import signal as ss
from scipy.ndimage import uniform_filter1d

from pysleep.plugins.autoscore.scorer import FS_COMMON, _read_common

STEP = 0.25                                   # s : résolution des mesures et des événements
WIN = 1.0                                     # s : fenêtre spectrale (Hann) centrée
BANDS = (("delta", 1, 4), ("theta", 6, 9), ("sigma", 10, 15), ("beta", 16, 30), ("gamma", 30, 45),
         ("total", 1, 45))
SLOPE = (20.0, 45.0)
FINE = [(a, a + 2) for a in range(1, 45, 2)]   # spectre détaillé : bandes de 2 Hz, 1–45 Hz
LOCAL_S = 60.0                                # niveau du sommeil environnant : médiane des ±30 s

TRACK_NAME = "Micro-arousals"
TYPES = [(1, "Micro-arousal", "", "#f7768e"), (2, "Micro-movement", "", "#7dcfff")]
MA, MICRO = 1, 2

DEFAULTS = {"min_s": 1.0, "micro_min_s": 0.5, "max_s": 15.0, "merge_s": 0.5, "micro": True,
            "sleep_before_s": 0.0}


# ---------------------------------------------------------------------------
# mesures continues
def frame_features(rec, chans, step=STEP, block_h=1.0, progress=None, cancel=None):
    """Mesures brutes (log10) toutes les `step` s, centrées sur (k + 0,5)·step.
    chans : (voies EEG, voie EMG ou None, [acc X, Y, Z] ou None). -> (F (n, m), noms)."""
    eeg, emg, acc = chans
    fs = FS_COMMON
    hop = int(round(step * fs))
    nw = int(round(WIN * fs))
    n_tot = int(rec.duration // step)
    f = np.fft.rfftfreq(nw, 1 / fs)
    bmask = [(f >= a) & (f < b) for _n, a, b in BANDS] + [(f >= a) & (f < b) for a, b in FINE]
    sm = (f >= SLOPE[0]) & (f <= SLOPE[1])
    lf = np.log10(f[sm])
    Xs = np.vstack([lf, np.ones_like(lf)]).T
    hann = np.hanning(nw)
    sos_emg = ss.butter(4, 20.0, "highpass", fs=fs, output="sos")
    sos_acc = ss.butter(2, 1.0, "highpass", fs=fs, output="sos")
    per = max(1, int(block_h * 3600 / step))
    pad = (WIN - step) / 2
    rows = []
    for k0 in range(0, n_tot, per):
        k1 = min(n_tot, k0 + per)
        m = k1 - k0
        t0, t1 = k0 * step - pad, k1 * step + pad

        def frames(x):
            return np.lib.stride_tricks.sliding_window_view(x, nw)[::hop][:m]
        acc_b = np.zeros((m, len(bmask)))
        acc_s = np.zeros(m)
        for c in eeg:
            w = frames(_read_common(c, t0, t1))
            w = w - w.mean(axis=1, keepdims=True)
            P = np.abs(np.fft.rfft(w * hann, axis=1)) ** 2 + 1e-30
            acc_b += np.stack([np.log10(P[:, b].mean(axis=1)) for b in bmask], axis=1) / len(eeg)
            coef, *_ = np.linalg.lstsq(Xs, np.log10(P[:, sm]).T, rcond=None)
            acc_s += coef[0] / len(eeg)
        cols = [acc_b, acc_s[:, None]]
        c0 = int(round(pad * fs))                      # le pas décidé, au centre de la fenêtre
        if emg is not None:
            hp = frames(ss.sosfiltfilt(sos_emg, _read_common(emg, t0, t1)))[:, c0:c0 + hop]
            cols.append(np.log10(np.sqrt((hp ** 2).mean(axis=1)) + 1e-30)[:, None])
        if acc is not None:
            xa = np.stack([ss.sosfiltfilt(sos_acc, _read_common(c, t0, t1)) for c in acc])
            mv = frames(np.sqrt((xa ** 2).sum(axis=0)))[:, c0:c0 + hop]
            cols.append(np.log10(mv.mean(axis=1) + 1e-12)[:, None])
        rows.append(np.hstack(cols))
        if progress:
            progress(k1 / n_tot)
        if cancel is not None and cancel.is_set():
            raise InterruptedError("annulé")
    names = [f"eeg_{n}" for n, _a, _b in BANDS] + [f"eeg_{a}-{b}Hz" for a, b in FINE] + ["eeg_slope"]
    names += ["emg"] if emg is not None else []
    names += ["move"] if acc is not None else []
    return np.vstack(rows), names


def _rolling_nanmedian(v, w):
    """Médiane glissante (fenêtre impaire w) en ignorant les NaN ; NaN partout -> NaN."""
    h = w // 2
    x = np.concatenate([np.full(h, np.nan), v, np.full(h, np.nan)])
    out = np.empty(len(v))
    view = np.lib.stride_tricks.sliding_window_view(x, w)
    for a in range(0, len(v), 20000):
        with np.errstate(all="ignore"), _quiet():
            out[a:a + 20000] = np.nanmedian(view[a:a + 20000], axis=1)
    return out


class _quiet:
    def __enter__(self):
        import warnings
        self._w = warnings.catch_warnings()
        self._w.__enter__()
        warnings.simplefilter("ignore", RuntimeWarning)

    def __exit__(self, *a):
        return self._w.__exit__(*a)


def sleep_relative(F, sleep, step=STEP, local_s=LOCAL_S):
    """Écart de chaque mesure au niveau du sommeil environnant (médiane des ±local_s/2 de
    sommeil), calculé à 1 s puis interpolé. Hors de portée du sommeil : niveau du sommeil le
    plus proche (puis médiane globale du sommeil)."""
    k = max(1, int(round(1.0 / step)))
    n = len(F) // k * k
    sec = F[:n].reshape(-1, k, F.shape[1]).mean(axis=1)
    ssl = sleep[:n].reshape(-1, k).mean(axis=1) > 0.5
    w = max(3, int(local_s)) | 1
    t_sec = (np.arange(len(sec)) + 0.5) * k
    t_fr = np.arange(len(F)) + 0.5
    base = np.empty_like(F)
    for j in range(F.shape[1]):
        v = np.where(ssl, sec[:, j], np.nan)
        b = _rolling_nanmedian(v, w)
        ok = np.isfinite(b)
        if not ok.any():
            gm = np.nanmedian(F[:, j][sleep]) if sleep.any() else np.nanmedian(F[:, j])
            base[:, j] = gm
            continue
        base[:, j] = np.interp(t_fr, t_sec[ok], b[ok])     # extrémités : valeur la plus proche
    return F - base


def build_inputs(F, names, sleep, step=STEP):
    """Entrées des classifieurs : mesures (z-score robuste), lissées 1 s, écart au sommeil local."""
    med = np.nanmedian(F, axis=0)
    iqr = np.nanpercentile(F, 75, axis=0) - np.nanpercentile(F, 25, axis=0)
    Z = (F - med) / np.where(iqr > 1e-12, iqr, 1.0)
    S = uniform_filter1d(Z, max(1, int(round(1.0 / step))), axis=0, mode="nearest")
    D = sleep_relative(F, sleep, step)
    X = np.hstack([Z, S, D]).astype(np.float32)
    nm = list(names) + [f"{n}_1s" for n in names] + [f"{n}_rel" for n in names]
    return np.nan_to_num(X), nm


# ---------------------------------------------------------------------------
# hypnogramme
def frame_states(track, n, step=STEP):
    """Code d'état de l'hypnogramme pour chaque pas (milieu du pas) ; défaut hors piste."""
    v = np.asarray(track.values)
    t = (np.arange(n) + 0.5) * step
    j = np.floor(np.round((t - track.origin) * track.rate, 6)).astype(np.int64)
    out = np.full(n, track.default, np.int64)
    ok = (j >= 0) & (j < len(v))
    out[ok] = v[j[ok]]
    return out


def _runs(mask):
    x = np.r_[False, mask, False].astype(np.int8)
    d = np.diff(x)
    return np.where(d == 1)[0], np.where(d == -1)[0]


def clean_mask(codes, which, step=STEP, min_ep_s=20.0, margin_s=3.0):
    """Pas « sûrs » des états `which` : cœur des épisodes d'au moins min_ep_s, à plus de
    margin_s d'une transition."""
    m = np.isin(codes, list(which))
    out = np.zeros(len(codes), bool)
    mg = int(round(margin_s / step))
    for a, b in zip(*_runs(m)):
        if (b - a) * step >= min_ep_s:
            out[a + mg:b - mg] = True
    return out


def search_domain(codes, sleep_codes, wake_codes, max_s, step=STEP):
    """Où chercher les MA : le sommeil, plus les épisodes d'éveil courts (<= max_s) entourés de
    sommeil (un éveil bref scoré à la main est un MA candidat)."""
    sl = np.isin(codes, list(sleep_codes))
    dom = sl.copy()
    wk = ~sl
    for a, b in zip(*_runs(wk)):
        if (b - a) * step <= max_s and a > 0 and b < len(codes) and sl[a - 1] and sl[b]:
            dom[a:b] = True
    return dom


# ---------------------------------------------------------------------------
# classifieurs
def _fit(X, pos, neg, n_trees=150, max_per_class=60000, seed=0):
    from sklearn.ensemble import RandomForestClassifier
    rng = np.random.default_rng(seed)
    ip, ineg = np.where(pos)[0], np.where(neg)[0]
    if len(ip) < 50 or len(ineg) < 50:
        return None
    ip = rng.choice(ip, min(len(ip), max_per_class), replace=False)
    ineg = rng.choice(ineg, min(len(ineg), max_per_class), replace=False)
    idx = np.r_[ip, ineg]
    y = np.r_[np.ones(len(ip), int), np.zeros(len(ineg), int)]
    rf = RandomForestClassifier(n_estimators=n_trees, min_samples_leaf=10, max_features="sqrt",
                                class_weight="balanced", n_jobs=-1, random_state=seed, oob_score=True)
    rf.fit(X[idx], y)
    return rf


def _proba(rf, X):
    if rf is None:
        return np.zeros(len(X))
    out = np.empty(len(X))
    for a in range(0, len(X), 100000):
        out[a:a + 100000] = rf.predict_proba(X[a:a + 100000])[:, 1]
    return out


# ---------------------------------------------------------------------------
# segments
def segments(p, domain, wake_block, step=STEP, min_s=1.0, max_s=15.0, merge_s=0.5):
    """Segments (début, fin) en pas où p > 0,5 dans `domain` ; fusion des trous < merge_s ;
    durée dans [min_s, max_s] ; rejet si collé (<= 1 s) à `wake_block` (épisode d'éveil)."""
    on = (p > 0.5) & domain
    st, en = _runs(on)
    if len(st) == 0:
        return []
    gap = int(round(merge_s / step))
    seg = [[st[0], en[0]]]
    for a, b in zip(st[1:], en[1:]):
        if a - seg[-1][1] < gap and domain[seg[-1][1]:a].all():
            seg[-1][1] = b
        else:
            seg.append([a, b])
    near = int(round(1.0 / step))
    out = []
    n = len(p)
    for a, b in seg:
        d = (b - a) * step
        if d < min_s - 1e-9 or d > max_s + 1e-9:
            continue
        if wake_block[max(0, a - near):a].any() or wake_block[b:min(n, b + near)].any():
            continue
        if a < near or b > n - near:                   # collé au début / à la fin : effet de bord
            continue
        out.append((int(a), int(b)))
    return out


# ---------------------------------------------------------------------------
# détection complète
def context_states(codes, domain, sleep_codes):
    """État de sommeil « de fond » de chaque pas : dans un bref éveil scoré entouré de sommeil,
    l'état de sommeil qui le précède."""
    ctx = np.array(codes, copy=True)
    sl = np.isin(codes, list(sleep_codes))
    idx = np.where(sl, np.arange(len(codes)), 0)
    np.maximum.accumulate(idx, out=idx)
    fill = domain & ~sl
    ctx[fill] = codes[idx[fill]]
    return ctx


def detect(F, names, codes, sleep_codes, wake_codes, active_codes, step=STEP, min_s=1.0, max_s=15.0,
           merge_s=0.5, micro=True, motor_required=(), sleep_before_s=0.0, micro_min_s=0.5, n_trees=150,
           log=None):
    """F, names : mesures de frame_features ; codes : états de l'hypnogramme par pas.
    Un classifieur cortical PAR état de sommeil (éveil contre cet état). Dans les états de
    `motor_required` (ex. PS : EEG proche de l'éveil), un micro-éveil exige aussi la signature
    motrice. sleep_before_s : sommeil ininterrompu (sans autre micro-éveil) exigé avant.
    Micromouvements : signature motrice seule, indépendamment des micro-éveils (durée
    minimale micro_min_s ; même durée maximale, même fusion).
    -> (événements [(début s, fin s, type, p max, avec mouvement)], infos)."""
    say = log or (lambda _m: None)
    sleep = np.isin(codes, list(sleep_codes))
    X, xn = build_inputs(F, names, sleep, step)
    eeg_cols = [i for i, n in enumerate(xn) if n.startswith("eeg_")]
    mot_cols = [i for i, n in enumerate(xn) if n.startswith(("emg", "move"))]
    Xe, Xm = X[:, eeg_cols], X[:, mot_cols]
    c_wake = clean_mask(codes, wake_codes, step)
    c_act = clean_mask(codes, active_codes, step)
    c_sleep = clean_mask(codes, sleep_codes, step)
    info = {"clean_sleep_h": c_sleep.sum() * step / 3600, "clean_wake_h": c_wake.sum() * step / 3600, "oob": {}}
    dom = search_domain(codes, sleep_codes, wake_codes, max_s, step)
    ctx = context_states(codes, dom, sleep_codes)
    sm = max(1, int(round(0.5 / step)))
    pm = None
    if mot_cols:
        rf_m = _fit(Xm, c_act, c_sleep, n_trees)
        if rf_m is not None:
            info["oob"]["motor"] = rf_m.oob_score_
            say(f"signature motrice (EMG / mouvement) : précision hors échantillon {rf_m.oob_score_:.3f}")
            pm = uniform_filter1d(_proba(rf_m, Xm), sm, mode="nearest")
    pc = np.zeros(len(X))
    for code in sleep_codes:
        where = dom & (ctx == code)
        if not where.any():
            continue
        c_st = clean_mask(codes, [code], step)
        rf = _fit(Xe, c_wake, c_st, n_trees)
        if rf is None:
            say(f"état {code} : pas assez de sommeil stable pour apprendre, ignoré")
            continue
        info["oob"][code] = rf.oob_score_
        say(f"signature corticale, éveil contre état {code} : précision hors échantillon {rf.oob_score_:.3f} "
            f"({c_wake.sum() * step / 3600:.1f} h / {c_st.sum() * step / 3600:.1f} h sûres)")
        pc[where] = _proba(rf, Xe[where])
    pc = uniform_filter1d(pc, sm, mode="nearest")
    wake_block = ~dom
    ev = []
    nb = int(round(sleep_before_s / step))
    last_end = -10 ** 9
    for a, b in segments(pc, dom, wake_block, step, min_s, max_s, merge_s):
        motor = pm is not None and bool((pm[a:b] > 0.5).any())
        if ctx[a] in motor_required and not motor:
            continue
        if nb and (a - last_end < nb or a < nb or not sleep[a - nb:a].all()):
            continue                                   # pas assez de sommeil stable avant
        ev.append((a * step, b * step, MA, float(pc[a:b].max()), motor))
        last_end = b
    if micro and pm is not None:                  # indépendants des micro-éveils
        for a, b in segments(pm, dom, wake_block, step, micro_min_s, max_s, merge_s):
            ev.append((a * step, b * step, MICRO, float(pm[a:b].max()), True))
    ev.sort()
    info["p_cortical"], info["p_motor"], info["context"] = pc, pm, ctx
    return ev, info


def summary(events, codes, sleep_codes, step=STEP, labels=None):
    """Nombre et taux (/ h) de chaque type, par état de sommeil où l'événement commence
    (codes : états « de fond », cf. context_states)."""
    labels = labels or {}
    out = {}
    for code in sleep_codes:
        h = np.count_nonzero(codes == code) * step / 3600
        sub = [e for e in events if codes[min(len(codes) - 1, int(e[0] / step))] == code]
        ma = [e for e in sub if e[2] == MA]
        out[labels.get(code, str(code))] = {
            "hours": h, "n": {t: sum(1 for e in sub if e[2] == t) for t, *_ in TYPES},
            "ma_motor": sum(1 for e in ma if e[4]),
            "rate": {t: (sum(1 for e in sub if e[2] == t) / h if h > 0 else 0.0) for t, *_ in TYPES},
            "median_s": float(np.median([e[1] - e[0] for e in ma])) if ma else 0.0}
    return out


# ---------------------------------------------------------------------------
# écriture
def add_events(track, events):
    """Ajoute les événements à une piste d'événements (types : codes de TYPES)."""
    from pysleep.scoring.tracks import Event
    for a, b, t, p, motor in events:
        com = f"p={p:.2f}" + ("; with movement" if (t == MA and motor) else "")
        track.events.append(Event(float(a), float(b), int(t), com))
    track._reindex()
    track._changed()
