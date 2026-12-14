"""Calibration des centrales inertielles (Outils ▸ Calibration accéléromètre / magnétomètre /
gyroscope), reprise de l'outil AccMagnCalibration de SlipAnalysis.

Accéléromètre et magnétomètre : une mesure brute v (3 axes) se trouve sur un ELLIPSOÏDE
(offset = centre, gains et défauts d'axes = forme) ; la correction  w = M · (v − c)  ramène
les mesures sur une sphère de rayon `norm` (1 g pour l'accéléromètre ; 1 « unité » ou
l'intensité du champ local en µT pour le magnétomètre).
  1. ajustement ALGÉBRIQUE (Merayo et al. 2000, comme SensorCalibration.m ; ou aligné sur
     les axes, comme CalibrateEllipsoidRegression.m) : point de départ ;
  2. régression GÉOMÉTRIQUE robuste (défaut) : minimise l'écart réel |M (v − c)| − norme
     (perte soft L1 : chocs, perturbations magnétiques pèsent peu), paramètres bornés. Le
     modèle suit les orientations vues, seule chose que les données tranchent : offset +
     gain par axe (rapprochés si < 80 % des directions vues), puis matrice complète (≥ 90 %).

Fichier de calibration, méthode MULTI-POSITIONS (Tedaldi et al., ICRA 2014) : les positions
immobiles sont détectées ; l'accéléromètre est ajusté sur la moyenne de chaque position, et
le GYROSCOPE est calibré en entier (offset + gains + axes) : la rotation qu'il mesure entre
deux positions successives doit faire passer la pesanteur de la direction d'avant à celle
d'après (accéléromètre calibré). Moins de 12 positions nettes : méthode par fenêtres.

Deux sources de données :
  * « fichier de calibration » : enregistrement où le boîtier a été tourné dans toutes les
    directions ;
  * « données collectées » : l'enregistrement lui-même. L'accéléromètre n'est utilisé
    que pendant les moments IMMOBILES (il ne mesure alors que la pesanteur) ; le
    magnétomètre, partout (le champ terrestre a la même intensité quelle que soit
    l'orientation). Les orientations sont ÉQUILIBRÉES (même poids pour chaque direction)
    pour qu'une posture dominante (animal endormi) ne fausse pas l'ajustement ; la
    COUVERTURE (part des directions vues) dit si l'ajustement complet est fiable.

Gyroscope (données collectées) : offset seulement = médiane pendant les moments immobiles.

Tout est calculé sur des fenêtres de 1 s (médiane par axe = filtre médian de SlipAnalysis,
écart-type = mouvement), en lisant l'enregistrement par blocs : rien n'est chargé en entier.
La calibration s'enregistre en .pscalib (JSON) et s'applique à d'autres enregistrements en
créant des voies calibrées (voies dérivées « imucal », les fichiers ne sont pas modifiés)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

import numpy as np

FORMAT = "pysleep-imu-calibration"
WIN_S = 1.0                         # fenêtre d'analyse (s)
N_DIR = 50                          # directions de référence (couverture / équilibrage)
MIN_COVERAGE = 0.4                  # part des directions vues pour se fier à l'ellipsoïde complet


# ---------------------------------------------------------------------------
# ajustement d'ellipsoïde
def fit_ellipsoid(X):
    """Ellipsoïde général (Merayo) : renvoie (c, A) avec (v−c)ᵀA(v−c) = 1, A définie
    positive ; None si les données ne le définissent pas."""
    X = np.asarray(X, np.float64)
    if len(X) < 12:
        return None
    s = np.max(np.abs(X - X.mean(0))) or 1.0            # mise à l'échelle : conditionnement
    m = X.mean(0)
    Y = (X - m) / s
    x, y, z = Y.T
    D = np.column_stack([x * x, y * y, z * z, x * y, x * z, y * z, x, y, z, np.ones(len(Y))])
    R = np.linalg.qr(D, mode="r")
    p = np.linalg.svd(R)[2][-1]
    if p[0] < 0:
        p = -p
    A = np.array([[p[0], p[3] / 2, p[4] / 2], [p[3] / 2, p[1], p[5] / 2], [p[4] / 2, p[5] / 2, p[2]]])
    if np.any(np.linalg.eigvalsh(A) <= 0):
        return None
    b = p[6:9]
    c = -0.5 * np.linalg.solve(A, b)
    k = c @ A @ c - p[9]
    if k <= 0:
        return None
    A = A / k
    return c * s + m, A / (s * s)


def fit_axis_ellipsoid(X):
    """Ellipsoïde aligné sur les axes (offset et gain par axe) : (c, A diagonale) ou None."""
    X = np.asarray(X, np.float64)
    if len(X) < 8:
        return None
    s = np.max(np.abs(X - X.mean(0))) or 1.0
    m = X.mean(0)
    Y = (X - m) / s
    D = np.column_stack([Y * Y, Y, np.ones(len(Y))])
    p = np.linalg.svd(np.linalg.qr(D, mode="r"))[2][-1]
    if p[0] < 0:
        p = -p
    a = p[:3]
    if np.any(a <= 0):
        return None
    c = -p[3:6] / (2 * a)
    k = np.sum(a * c * c) - p[6]
    if k <= 0:
        return None
    return c * s + m, np.diag(a / k) / (s * s)


def _sqrtm_spd(A):
    w, V = np.linalg.eigh(A)
    return (V * np.sqrt(np.maximum(w, 0))) @ V.T


def directions(n=N_DIR):
    """n directions réparties sur la sphère (spirale de Fibonacci)."""
    i = np.arange(n) + 0.5
    phi = np.arccos(1 - 2 * i / n)
    th = np.pi * (1 + 5 ** 0.5) * i
    return np.column_stack([np.cos(th) * np.sin(phi), np.sin(th) * np.sin(phi), np.cos(phi)])


def balance(X, per_dir=200, rng=0, center=None):
    """Équilibre les orientations : au plus `per_dir` points par direction de référence,
    directions vues depuis `center` (centre de l'ellipsoïde ; défaut : médiane).
    Renvoie (points gardés, couverture = part des directions vues)."""
    X = np.asarray(X, np.float64)
    if len(X) == 0:
        return X, 0.0
    u = X - (np.median(X, 0) if center is None else np.asarray(center))
    u /= np.maximum(np.linalg.norm(u, axis=1, keepdims=True), 1e-12)
    lab = np.argmax(u @ directions().T, axis=1)
    g = np.random.default_rng(rng)
    keep = []
    for k in np.unique(lab):
        idx = np.flatnonzero(lab == k)
        keep.append(idx if len(idx) <= per_dir else g.choice(idx, per_dir, replace=False))
    counts = np.bincount(lab, minlength=N_DIR)
    cov = float(np.mean(counts >= 3))
    return X[np.sort(np.concatenate(keep))], cov


# ---------------------------------------------------------------------------
@dataclass
class SensorCal:
    """Calibration d'un capteur 3 axes : w = M · (v − offset)."""
    kind: str                                   # "acc" | "mag" | "gyro"
    channels: list                              # noms des voies X, Y, Z
    offset: list                                # 3 valeurs (unités des voies)
    matrix: list = field(default_factory=lambda: np.eye(3).tolist())   # 3×3
    unit: str = ""                              # unité des voies calibrées
    method: str = ""                            # "ellipsoïde complet" | "par axe" | "offset (immobile)"
    norm: float = 1.0                           # rayon visé
    error_before: float = float("nan")          # écart-type de |v| / norme (%)
    error_after: float = float("nan")
    coverage: float = float("nan")              # part des orientations vues (0–1)
    n_points: int = 0
    n_outliers: int = 0                         # points aberrants retirés de l'ajustement

    def apply(self, V):
        """V : (n, 3) mesures brutes -> (n, 3) calibrées."""
        V = np.asarray(V, np.float64)
        return (V - np.asarray(self.offset)) @ np.asarray(self.matrix).T


def _norm_error(V, norm):
    r = np.linalg.norm(V, axis=1)
    r = r[np.isfinite(r)]
    return float(100 * np.std(r) / norm) if r.size else float("nan")


def _sym(p):
    a, b, c, d, e, f = p
    return np.array([[a, b, c], [b, d, e], [c, e, f]])


MODELS = {"diag": "statique : offset + gain par axe", "full": "dynamique : ellipsoïde (offset, gains, alignement des axes)"}
COV_DIAG, COV_FULL = 0.80, 0.90         # couverture robuste nécessaire : gain par axe / matrice complète
_IU = np.triu_indices(3)
_DM = np.array([i == j for i, j in zip(*_IU)])


ACC_OFFSET_PRIOR = 0.05                 # accéléromètre : offsets attendus de l'ordre de 0,05 g (a priori)
GAIN_TIE = 0.02                         # peu d'orientations : gains des axes rapprochés de leur moyenne (~2 %)


def _geo_fit(X, c, M, model, fs=None, prior=None, tie=None):
    """Une régression géométrique robuste bornée (modèle sphere / diag / full), départ (c, M).
    Bornes réalistes pour un capteur : gains 0,6–1,6 × le gain de départ, termes croisés
    < 25 %, centre à moins d'une norme du départ (sans elles, une calotte de sphère laisse
    l'ellipsoïde partir à l'infini)."""
    from scipy.optimize import least_squares
    c = np.asarray(c, np.float64)
    M = np.asarray(M, np.float64)
    s = float(np.cbrt(abs(np.linalg.det(M)))) or 1.0
    if model == "full":
        p0 = np.concatenate([c, M[_IU]])
        lo = np.concatenate([c - 1 / s, np.where(_DM, 0.6 * s, -0.25 * s)])
        hi = np.concatenate([c + 1 / s, np.where(_DM, 1.6 * s, 0.25 * s)])

        def un(p):
            return p[:3], _sym(p[3:9])
    elif model == "diag":
        p0 = np.concatenate([c, np.diag(M)])
        lo, hi = np.concatenate([c - 1 / s, [0.6 * s] * 3]), np.concatenate([c + 1 / s, [1.6 * s] * 3])

        def un(p):
            return p[:3], np.diag(p[3:6])
    else:
        p0 = np.concatenate([c, [s]])
        lo, hi = np.concatenate([c - 1 / s, [0.6 * s]]), np.concatenate([c + 1 / s, [1.6 * s]])

        def un(p):
            return p[:3], p[3] * np.eye(3)
    p0 = np.clip(p0, lo + 1e-12 * np.abs(lo + 1), hi - 1e-12 * np.abs(hi + 1))

    def res_pts(p):
        cc, MM = un(p)
        return np.linalg.norm((X - cc) @ MM.T, axis=1) - 1.0
    if fs is None:
        r0 = res_pts(p0)
        fs = max(1e-4, 2.5 * 1.4826 * float(np.median(np.abs(r0 - np.median(r0)))))
    extra = []
    if prior:                                        # a priori : offset ~ N(0, prior) (unités de la norme)
        w = (fs / 2.5) / prior
        extra.append(lambda cc, MM: w * (cc @ MM.T))
    if tie and model != "sphere":                    # gains d'axes peu vus : rapprochés de leur moyenne
        wt = (fs / 2.5) / tie

        def _tie(cc, MM):
            g = np.diag(MM)
            return wt * (g / g.mean() - 1.0)
        extra.append(_tie)
    if extra:
        def res(p):
            cc, MM = un(p)
            return np.concatenate([res_pts(p)] + [f(cc, MM) for f in extra])
    else:
        res = res_pts
    sol = least_squares(res, p0, bounds=(lo, hi), loss="soft_l1", f_scale=fs, max_nfev=300, x_scale="jac")
    cc, MM = un(sol.x)
    return cc, MM, res_pts(sol.x), fs


def robust_coverage(X, c, r, ndir=N_DIR, min_count=None):
    """Part des directions vues depuis le centre c, en ne comptant que les points cohérents
    (|résidu| < 3 σ robustes) et les directions qui en ont assez (≥ 0,4 % des points, ou
    `min_count`). Positions de calibration (peu de points) : 6 directions (les faces du
    boîtier), 1 position suffit par face."""
    r = np.asarray(r)
    sig = 1.4826 * float(np.median(np.abs(r - np.median(r)))) or 1e-9
    inl = np.abs(r - np.median(r)) < max(3 * sig, 1e-6)
    if inl.sum() < (6 if min_count else 10):
        return 0.0
    u = X[inl] - c
    u /= np.maximum(np.linalg.norm(u, axis=1, keepdims=True), 1e-12)
    dirs = np.vstack([np.eye(3), -np.eye(3)]) if ndir == 6 else directions(ndir)    # 6 = faces ±X ±Y ±Z
    cnt = np.bincount(np.argmax(u @ dirs.T, axis=1), minlength=len(dirs))
    need = min_count if min_count else max(3, 0.004 * inl.sum())
    return float(np.mean(cnt >= need))


def refine_geometric(X, c0, M0, ndir=N_DIR, min_count=None, prior=None, force=None):
    """Régression GÉOMÉTRIQUE robuste (« régression sur l'ellipsoïde » mesurée dans la bonne
    unité) : minimise l'écart réel |M (v − c)| − 1 avec une perte soft L1 (chocs,
    perturbations magnétiques pèsent peu). Toujours un offset et un gain PAR AXE ; si moins
    de 80 % des directions ont été vues, les gains sont rapprochés de leur moyenne (un axe
    peu vu n'a pas de gain mesurable). Alignement des axes (matrice complète) si ≥ 90 % des
    directions sont vues ; `force` (diag / full) impose le modèle.
    Renvoie (c, M, modèle, couverture robuste, points gardés)."""
    X = np.asarray(X, np.float64)
    c, M, r, fs = _geo_fit(X, c0, M0, "sphere", prior=prior)
    # points aberrants (perturbation magnétique, choc, mesure fausse) : au-delà de 5 écarts
    # robustes de la sphère, ils sont RETIRÉS puis l'ajustement est refait
    sig = 1.4826 * float(np.median(np.abs(r - np.median(r))))
    keep = np.abs(r - np.median(r)) <= max(5 * sig, 1e-6)
    if not min_count and 0 < (~keep).sum() and keep.sum() >= 20:
        X = X[keep]
        c, M, r, fs = _geo_fit(X, c, M, "sphere", prior=prior)
    cov = robust_coverage(X, c, r, ndir, min_count)
    level = cov
    if min_count:                                    # positions : étalement 3D des directions
        u = X - c
        u /= np.maximum(np.linalg.norm(u, axis=1, keepdims=True), 1e-12)
        ev = np.linalg.eigvalsh(u.T @ u / len(u))
        spread = ev[0] / max(ev[-1], 1e-12)          # 1 = directions réparties, 0 = dans un plan
        level = COV_FULL if (spread >= 0.25 and len(X) >= 12) else COV_DIAG if spread >= 0.1 else 0.0
    tie = GAIN_TIE if level < COV_DIAG else None
    c, M, r, _fs = _geo_fit(X, c, M, "diag", fs, prior=prior, tie=tie)
    model = "diag"
    if force == "full" or (force is None and level >= COV_FULL):    # imposé, ou orientations suffisantes
        c, M, r, _fs = _geo_fit(X, c, M, "full", fs, prior=prior, tie=tie)
        model = "full"
    return c, M, model, cov, X


# deux méthodes proposées : statique (min / max de chaque axe = offset + gain par axe, ajusté
# de façon robuste sur tous les points) et dynamique (ellipsoïde de Merayo affiné, avec
# l'alignement des axes) ; « auto » / « algebraic » restent utilisables par programme
METHODS = (("static", "Statique : offset + gain par axe (min / max)"),
           ("dynamic", "Dynamique : ellipsoïde (Merayo)"))
_ALIAS = {"static": "diag", "dynamic": "full"}
DEFAULT_METHOD = {"acc": "static", "mag": "dynamic"}


FIT_FAILED = ("Ajustement impossible : les mesures ne dessinent pas une sphère (orientations trop peu "
              "variées, ou capteur perturbé). Tournez le boîtier dans toutes les directions, ou utilisez une "
              "autre période.")

GYRO_METHODS = (("auto", "Automatique (complet si ≥ 12 positions, sinon offset)"), ("offset", "Offset seul"))


def calibrate_ellipsoid(X, kind, channels, norm=1.0, unit="", balanced=True, geometric=True, positions=False,
                        method="auto"):
    """Calibration accéléromètre / magnétomètre à partir de points (n, 3) : ellipsoïde
    algébrique (Merayo, ou par axe) puis régression géométrique robuste (`geometric`).
    `positions` : un point par position immobile (méthode multi-positions) : pas
    d'équilibrage, couverture sur les 6 faces du boîtier.
    `method` : static (= diag : offset + gain par axe) | dynamic (= full : ellipsoïde) |
    auto (le modèle suit les orientations vues) | algebraic (Merayo seul)."""
    choice = _ALIAS.get(method, method)               # (le nom « method » sert ensuite au libellé)
    if choice == "algebraic":
        geometric = False
    X = np.asarray(X, np.float64)
    X = X[np.all(np.isfinite(X), axis=1)]
    if positions:
        balanced = False
    # centre approché (ellipsoïde par axe) : les orientations se comptent depuis le centre,
    # pas depuis la médiane (sinon une calotte de sphère semble couvrir toutes les directions)
    fa0 = fit_axis_ellipsoid(X[:: max(1, len(X) // 20000)])
    c0 = fa0[0] if fa0 is not None else None
    pts, _cov = balance(X, center=c0) if balanced else (X, 0.0)
    fit, method = fit_ellipsoid(pts), "offset + gain + alignement des axes"
    cov = balance(X, center=(fit or fa0 or (None,))[0])[1]      # couverture vue du centre ajusté
    if fit is None or cov < MIN_COVERAGE:                  # orientations insuffisantes : par axe, plus robuste
        fa = fit_axis_ellipsoid(pts)
        if fa is not None:
            fit, method = fa, "offset + gain"
            cov = balance(X, center=fa[0])[1]
    # accéléromètre déjà en g (norme brute ≈ 1), hors positions de calibration : offsets petits
    # a priori (ils ne sont pas identifiables quand peu d'orientations ont été vues) ; le
    # magnétomètre peut avoir de gros offsets (pièces aimantées) : pas d'a priori
    med_n = float(np.median(np.linalg.norm(pts, axis=1))) if len(pts) else 0.0
    prior = (ACC_OFFSET_PRIOR if (geometric and kind == "acc" and not positions and 0.5 < med_n / norm < 2.0)
             else None)
    if fit is None and prior is None:
        raise ValueError(FIT_FAILED)
    if fit is not None:
        c, A = fit
        M = _sqrtm_spd(A)
    else:
        c, M, method = np.zeros(3), np.eye(3) / med_n, "a priori"
    used = pts
    if not geometric:
        method = "algébrique : " + method             # Merayo (ellipsoïde complet) ou par axe
    if geometric:                                    # régression géométrique robuste (défaut)
        try:
            if prior is not None:
                start = (np.zeros(3), np.eye(3) / med_n)    # départ : capteur sans offset
            else:
                s0 = fa0 if fa0 is not None else fit
                start = (s0[0], _sqrtm_spd(s0[1]))
            c, M, model, cov, used = refine_geometric(pts, *start, *((6, 1) if positions else (N_DIR, None)),
                                                      prior=prior,
                                                      force=choice if choice in ("diag", "full") else None)
            method = MODELS[model] + (" (positions immobiles)" if positions else "")
        except (ValueError, np.linalg.LinAlgError):
            if fit is None:
                raise ValueError(FIT_FAILED) from None
    M = norm * np.asarray(M)
    cal = SensorCal(kind, list(channels), np.asarray(c).tolist(), M.tolist(), unit, method, float(norm),
                    coverage=cov, n_points=int(len(used)))
    cal.n_outliers = int(len(pts) - len(used))       # points aberrants retirés
    med = np.median(np.linalg.norm(used, axis=1)) or 1.0    # mesures brutes : dispersion de leur norme
    cal.error_before = _norm_error(used, med)
    cal.error_after = _norm_error(cal.apply(used), norm)
    return cal


def calibrate_gyro(G, channels, unit=""):
    """Gyroscope : offset = médiane des mesures pendant les moments immobiles."""
    G = np.asarray(G, np.float64)
    G = G[np.all(np.isfinite(G), axis=1)]
    if len(G) < 3:
        raise ValueError("Pas assez de moments immobiles pour l'offset du gyroscope.")
    off = np.median(G, 0)
    cal = SensorCal("gyro", list(channels), off.tolist(), np.eye(3).tolist(), unit, "offset (immobile)", 0.0,
                    n_points=int(len(G)))
    cal.error_before = float(np.linalg.norm(off))                  # biais retiré (norme, unités / s)
    cal.error_after = float(np.linalg.norm(np.median(G - off, 0)))
    return cal


# ---------------------------------------------------------------------------
# lecture par fenêtres de 1 s (médiane = filtre de SlipAnalysis, écart-type = mouvement)
def window_stats(channels, t0=0.0, t1=None, win=WIN_S, block_s=3600.0, cancel=None, progress=None):
    """Pour 3 voies de même fréquence : (médianes (n, 3), écarts-types (n, 3), temps (n,))
    sur des fenêtres de `win` s, lues par blocs (mémoire bornée)."""
    fs = channels[0].fs
    n_tot = min(c.n_samples for c in channels)
    s0 = max(0, int(t0 * fs))
    s1 = n_tot if t1 is None else min(n_tot, int(t1 * fs))
    w = max(1, int(round(win * fs)))
    blk = max(w, int(block_s * fs) // w * w)
    meds, sds, ts = [], [], []
    for a in range(s0, s1, blk):
        if cancel is not None and cancel():
            break
        b = min(s1, a + blk)
        nw = (b - a) // w
        if nw == 0:
            break
        Y = np.stack([np.asarray(c.read(a, a + nw * w), np.float64).reshape(nw, w) for c in channels], axis=-1)
        with np.errstate(all="ignore"):
            md, s = np.nanmedian(Y, axis=1), np.nanstd(Y, axis=1)
        # fenêtres sans données (les 3 axes parfaitement plats, ex. trous remplis de zéros) :
        # exclues — sinon elles passent pour « les plus immobiles » et tirent l'ajustement
        md[np.all(s == 0, axis=1)] = np.nan
        meds.append(md)
        sds.append(s)
        ts.append((a + (np.arange(nw) + 0.5) * w) / fs)
        if progress is not None:
            progress((b - s0) / max(1, s1 - s0))
    if not meds:
        return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros(0)
    return np.concatenate(meds), np.concatenate(sds), np.concatenate(ts)


DENSE_POINTS = 20000                # fichier court : médiane glissante (1 s) échantillonnée pour ~ autant de points


def dense_medians(channels, t0, t1, win_t, win=WIN_S, target=DENSE_POINTS):
    """Fichier court : médiane GLISSANTE sur `win` s (même lissage que les fenêtres), prise
    tous les `hop` échantillons pour obtenir ~`target` points (au moins 1 échantillon). Sans
    objet si les fenêtres de 1 s suffisent (None). Renvoie (points (n, 3), indice de la
    fenêtre de 1 s qui contient chaque point, pour lui appliquer la même sélection)."""
    if len(win_t) == 0:
        return None
    fs = channels[0].fs
    n_tot = min(c.n_samples for c in channels)
    s0 = max(0, int(t0 * fs))
    s1 = n_tot if t1 is None else min(n_tot, int(t1 * fs))
    w = max(1, int(round(win * fs)))
    hop = max(1, int((s1 - s0) // target))
    if hop >= w or s1 - s0 < 2 * w:
        return None
    from scipy.ndimage import median_filter
    Y = np.stack([np.asarray(c.read(s0, s1), np.float64) for c in channels], axis=-1)
    M = median_filter(Y, size=(w, 1), mode="nearest")[w // 2: len(Y) - w // 2: hop]
    t = (s0 + w // 2 + np.arange(len(M)) * hop + 0.5) / fs
    k = np.clip(np.searchsorted(win_t - 0.5 * win, t, side="right") - 1, 0, len(win_t) - 1)
    return M, k


def still_windows(acc_sd, frac=0.3):
    """Fenêtres immobiles : les `frac` fenêtres où l'accéléromètre bouge le moins (seuil
    relatif à l'enregistrement, pas de valeur fixe)."""
    m = np.linalg.norm(acc_sd, axis=1)
    ok = np.isfinite(m)
    if not ok.any():
        return np.zeros(len(m), bool)
    thr = np.quantile(m[ok], frac)
    return ok & (m <= thr)


# ---------------------------------------------------------------------------
# méthode multi-positions (Tedaldi et al. 2014) : fichier de calibration
PLOT_POINTS = 40000                 # points affichés au plus par capteur (graphes ; le calcul les utilise tous)
MIN_POSITIONS = 12                 # positions immobiles nécessaires (sinon méthode par fenêtres, comme SlipAnalysis)
MAX_GAP_S = 60.0                    # rotation entre deux positions : au plus 60 s


def static_intervals(acc_sd, t, min_windows=2):
    """Positions immobiles : suites d'au moins `min_windows` fenêtres calmes consécutives.
    Seuil relatif au fichier : 3 × le 10e centile de l'agitation (pas de valeur fixe).
    Renvoie [(i0, i1)] (indices de fenêtres, i1 inclus)."""
    m = np.linalg.norm(np.asarray(acc_sd), axis=1)
    ok = np.isfinite(m)
    if ok.sum() < min_windows:
        return []
    thr = 3 * max(float(np.quantile(m[ok], 0.1)), 1e-12)
    still = ok & (m <= thr)
    out, i, n = [], 0, len(m)
    while i < n:
        if still[i]:
            j = i
            while j + 1 < n and still[j + 1] and t[j + 1] - t[j] < 1.5 * (t[1] - t[0] if n > 1 else 1):
                j += 1
            if j - i + 1 >= min_windows:
                out.append((i, j))
            i = j + 1
        else:
            i += 1
    return out


def _gyro_k(unit):
    """Facteur vers rad/s (unité de la voie ; défaut : degrés par seconde)."""
    return 1.0 if "rad" in (unit or "").lower() else np.pi / 180


def _integrate(omega, dt):
    """Rotation du corps (repère du début vers repère de la fin) : produit des petites rotations
    exp(ω dt), composé par paires (vectorisé)."""
    from scipy.spatial.transform import Rotation
    r = Rotation.from_rotvec(omega * dt)
    while len(r) > 1:
        if len(r) % 2:
            r = Rotation.concatenate([r, Rotation.identity()])
        r = r[0::2] * r[1::2]
    return r[0]


def calibrate_gyro_positions(gyro, gyro_med, acc_cal, acc_means, intervals, t, unit=""):
    """Gyroscope complet (offset + gains + axes) : offset = médiane aux positions ; matrice
    3×3 ajustée pour que la rotation intégrée entre deux positions successives fasse passer la
    pesanteur mesurée de la direction d'avant à celle d'après (accéléromètre calibré)."""
    from scipy.optimize import least_squares
    k = _gyro_k(unit)
    still_idx = np.concatenate([np.arange(a, b + 1) for a, b in intervals])
    bias = np.median(gyro_med[still_idx], axis=0)
    g = acc_cal.apply(acc_means)
    g /= np.linalg.norm(g, axis=1, keepdims=True)
    fs = gyro[0].fs
    dt = 1.0 / fs
    gaps = []                                        # (ω brut entre positions, u avant, u après)
    for n in range(len(intervals) - 1):
        a = t[intervals[n][1]] + 0.5                # fin de la position n
        b = t[intervals[n + 1][0]] - 0.5            # début de la suivante
        if not (0 < b - a <= MAX_GAP_S):
            continue
        s0, s1 = int(a * fs), int(b * fs)
        w = np.stack([np.asarray(c.read(s0, s1), np.float64) for c in gyro], 1)
        if len(w) < 2 or not np.all(np.isfinite(w)):
            continue
        gaps.append((w, g[n], g[n + 1]))
    if len(gaps) < 3:
        cal = calibrate_gyro(gyro_med[still_idx], [c.name for c in gyro], unit)
        cal.method = "offset (positions immobiles)"
        return cal

    def ang_err(M, b):
        out = []
        for w, u0, u1 in gaps:
            R = _integrate(((w - b) @ M.T) * k, dt)
            out.append(R.inv().apply(u0) - u1)       # pesanteur prévue (repère d'après) − mesurée
        return np.concatenate(out)

    lo = np.array([0.7, -0.2, -0.2, -0.2, 0.7, -0.2, -0.2, -0.2, 0.7])
    hi = np.array([1.3, 0.2, 0.2, 0.2, 1.3, 0.2, 0.2, 0.2, 1.3])
    sol = least_squares(lambda p: ang_err(p.reshape(3, 3), bias), np.eye(3).ravel(), bounds=(lo, hi),
                        loss="soft_l1", f_scale=0.05, x_scale="jac", max_nfev=200)
    M = sol.x.reshape(3, 3)

    def mean_deg(e):
        e = e.reshape(-1, 3)
        return float(np.degrees(np.mean(2 * np.arcsin(np.clip(np.linalg.norm(e, axis=1) / 2, 0, 1)))))
    cal = SensorCal("gyro", [c.name for c in gyro], bias.tolist(), M.tolist(), unit,
                    "offset + gains + axes (positions immobiles)", 0.0, n_points=len(gaps))
    cal.error_before = mean_deg(ang_err(np.eye(3), np.zeros(3)))    # sans calibration
    cal.error_after = mean_deg(ang_err(M, bias))
    return cal


def _thin(v):
    """Points finis, au plus PLOT_POINTS (graphes)."""
    v = np.asarray(v, np.float64)
    v = v[np.all(np.isfinite(v), axis=1)]
    return v[:: max(1, -(-len(v) // PLOT_POINTS))]


PLOT_ALL_POINTS = 100000             # points tracés au plus par capteur (données entières : un point par seconde)


def sample_points(cals, channels_of, t0=0.0, t1=None, n_blocks=None, block_s=60.0, still_only=False,
                  max_points=PLOT_ALL_POINTS, cancel=None, progress=None, info=None):
    """Données passées dans une calibration DÉJÀ FAITE (sans recalcul), pour les graphes :
    médianes sur 1 s de TOUTE la période [t0, t1] (n_blocks None ; sinon `n_blocks` blocs de
    `block_s` s répartis). still_only : accéléromètre et gyroscope aux 30 % de secondes les plus
    calmes. Au plus `max_points` points tracés par capteur, pris régulièrement dans le temps.
    `channels_of(cal)` -> 3 voies ou None. Renvoie {capteur: points (n, 3)} ; `info` (dict),
    si donné, reçoit {capteur: (secondes lues, points gardés)}."""
    chans = {k: channels_of(c) for k, c in cals.items()}
    chans = {k: c for k, c in chans.items() if c}
    out, acc_still = {}, None
    order = [k for k in ("acc", "mag", "gyro") if k in chans]
    for i, k in enumerate(order):
        ch = chans[k]
        fs = ch[0].fs
        dur = min(c.n_samples for c in ch) / fs
        a, b = max(0.0, t0), dur if t1 is None else min(dur, t1)
        if n_blocks is None or b - a <= n_blocks * block_s:
            spans = [(a, b)]
        else:
            spans = [(s0, s0 + block_s) for s0 in np.linspace(a, b - block_s, n_blocks)]
        meds, sds = [], []
        for j, (s0, s1) in enumerate(spans):
            if cancel is not None and cancel():
                return out

            def prog(f, j=j):
                if progress is not None:
                    progress((i + (j + f) / len(spans)) / len(order))
            m, sd, _t = window_stats(ch, s0, s1, cancel=cancel, progress=prog)
            meds.append(m)
            sds.append(sd)
        med, sd = np.concatenate(meds), np.concatenate(sds)
        if not len(med):
            continue
        sel = np.all(np.isfinite(med), axis=1)
        if still_only and k != "mag":
            if k == "gyro" and acc_still is not None and len(acc_still) == len(med):
                sel &= acc_still
            else:
                st = still_windows(sd, 0.3)
                sel &= st
                if k == "acc":
                    acc_still = st
        v = med[sel]
        kept = v[:: max(1, -(-len(v) // max_points))]
        out[k] = kept
        if info is not None:
            info[k] = (int(len(med)), int(len(kept)))
    return out


def calibrate_recording(acc=None, mag=None, gyro=None, t0=0.0, t1=None, source="data", mag_norm=1.0,
                        mag_unit="", cancel=None, progress=None, method="auto"):
    """Calibre les capteurs fournis (listes de 3 voies, ou None).
    source « file » : fichier de calibration (boîtier tourné dans toutes les directions) ;
    « data » : données collectées (accéléromètre seulement aux moments immobiles).
    `method` : une méthode pour tous les capteurs, ou une par capteur {"acc": …, "mag": …,
    "gyro": …} (accéléromètre / magnétomètre : voir METHODS ; gyroscope : GYRO_METHODS).
    Renvoie {"acc": SensorCal, "mag": …, "gyro": …, "info": {...}}."""
    def meth(k):
        return method.get(k, "auto") if isinstance(method, dict) else method
    out, info = {}, {"source": source}
    sensors = [(k, ch) for k, ch in (("acc", acc), ("mag", mag), ("gyro", gyro)) if ch]
    stats = {}
    for i, (k, ch) in enumerate(sensors):
        def prog(f, i=i):
            if progress is not None:
                progress((i + f) / len(sensors))
        stats[k] = window_stats(ch, t0, t1, cancel=cancel, progress=prog)
    # fichier court (calibration de quelques minutes) : points de l'ajustement pris sur la
    # médiane glissante plutôt qu'un par seconde ; la sélection (calme / tout) suit les fenêtres
    dense = {}
    for k, ch in (("acc", acc), ("mag", mag)):
        if k in stats and not (cancel is not None and cancel()):
            d = dense_medians(ch, t0, t1, stats[k][2])
            if d is not None:
                ok = np.isfinite(stats[k][0][d[1]]).all(axis=1)          # pas les trous (fenêtres plates)
                dense[k] = (d[0][ok], d[1][ok])

    def fit_points(k, sel):
        """Points de l'ajustement : médianes des fenêtres `sel` (masque), ou les points
        denses qui tombent dans ces fenêtres."""
        med = stats[k][0]
        if k in dense:
            D, idx = dense[k]
            return D[sel[idx]]
        return med[sel]
    still = None
    positions = None
    pts = {}                                          # points réellement utilisés (graphes)
    if "acc" in stats:
        med, sd, ta = stats["acc"]
        # méthode dynamique (ellipsoïde) : TOUT le signal, lissé (médianes sur 1 s : pas d'à-coups
        # des rotations), points aberrants retirés ensuite ; statique : moments calmes seulement
        dynamic = meth("acc") in ("dynamic", "full", "algebraic")
        if source == "file":                          # multi-positions (Tedaldi), si assez de positions
            iv = static_intervals(sd, ta)
            if len(iv) >= MIN_POSITIONS:
                means = np.array([np.median(med[a:b + 1], axis=0) for a, b in iv])
                if dynamic:                           # positions : seulement pour le gyroscope
                    positions = (iv, means, ta)
                    info["positions"] = len(iv)
                    pts["acc_positions"] = means
                else:
                    try:
                        out["acc"] = calibrate_ellipsoid(means, "acc", [c.name for c in acc], 1.0, "g",
                                                         positions=True, method=meth("acc"))
                        positions = (iv, means, ta)
                        info["positions"] = len(iv)
                        # graphes : les fenêtres des positions immobiles (pas celles des rotations)
                        pts["acc"] = med[np.concatenate([np.arange(a, b + 1) for a, b in iv])]
                        pts["acc_positions"] = means
                    except ValueError:
                        pass
        if "acc" not in out:
            # statique (moins de 12 positions nettes, ou données collectées) : les 30 % de fenêtres
            # les plus calmes (validation croisée sur un fichier de calibration réel : 30 % < 60 %
            # < 9 positions) ; ces fenêtres servent aussi à l'offset du gyroscope
            still = still_windows(sd, 0.3)
            info["still_fraction"] = float(still.mean()) if len(still) else 0.0
            sel = np.all(np.isfinite(med), axis=1) if dynamic else still
            info["acc_all"] = bool(dynamic)
            X = fit_points("acc", sel)
            try:
                out["acc"] = calibrate_ellipsoid(X, "acc", [c.name for c in acc], 1.0, "g", method=meth("acc"))
                pts["acc"] = X
            except ValueError as e:                   # les autres capteurs sont calibrés quand même
                info.setdefault("failed", {})["acc"] = str(e)
                pts["acc"] = X                        # points bruts montrés quand même (graphes)
    if "mag" in stats:
        med, _sd, _t = stats["mag"]
        X = fit_points("mag", np.all(np.isfinite(med), axis=1))
        try:
            out["mag"] = calibrate_ellipsoid(X, "mag", [c.name for c in mag], float(mag_norm), mag_unit,
                                             method=meth("mag"))
            pts["mag"] = X
        except ValueError as e:
            info.setdefault("failed", {})["mag"] = str(e)
            pts["mag"] = X                            # points bruts montrés quand même (graphes)
    info["dense"] = sorted(dense)
    for k, v in pts.items():                          # au plus PLOT_POINTS points par graphe
        pts[k] = _thin(v)
    info["points"] = pts
    full_gyro = meth("gyro") != "offset"            # « offset » : offset seul même avec des positions
    if ("gyro" in stats and full_gyro and positions is not None and "acc" in out
            and len(stats["gyro"][0]) == len(stats["acc"][0])):
        iv, means, ta = positions
        out["gyro"] = calibrate_gyro_positions(gyro, stats["gyro"][0], out["acc"], means, iv, ta, gyro[0].unit)
        gsel = np.concatenate([np.arange(a, b + 1) for a, b in iv])
        info["points"]["gyro"] = _thin(stats["gyro"][0][gsel])       # graphes : les moments immobiles
    elif "gyro" in stats:
        med, sd, _t = stats["gyro"]
        if positions is not None and len(stats["acc"][0]) == len(med):      # offset aux positions immobiles
            sel = np.zeros(len(med), bool)
            for a, b in positions[0]:
                sel[a:b + 1] = True
        elif still is not None and len(still) == len(med):
            sel = still
        else:                                        # sans accéléromètre : le gyroscope le plus calme
            sel = still_windows(sd, 0.3)
        info["points"]["gyro"] = _thin(med[sel])          # graphes : les moments immobiles
        try:
            out["gyro"] = calibrate_gyro(med[sel], [c.name for c in gyro], gyro[0].unit)
        except ValueError as e:
            info.setdefault("failed", {})["gyro"] = str(e)
    out["info"] = info
    return out


# ---------------------------------------------------------------------------
# position de référence : correction d'orientation (montage du logger)
# Même convention que le plugin imu3d (orientation.mounting) : C (3×3) fait passer du repère
# du capteur (voies calibrées) au repère choisi, w' = C · w. « level » : plus petite rotation
# qui amène la pesanteur de la référence sur +Z (l'accéléromètre mesure le Haut au repos) ;
# « full » : en plus, cap de X à la référence = 0 (magnétomètre requis, sinon = « level »).
# Copié ici (quelques lignes) : un plugin n'importe pas un autre plugin.
REF_MODES = (("level", "À plat (cap conservé)"), ("full", "Tout à zéro (cap compris)"))
REF_HALF_S = 0.5                    # référence : médiane sur ± 0,5 s autour de l'instant choisi


@dataclass
class Orientation:
    """Correction d'orientation enregistrée avec la calibration (repère choisi par l'utilisateur)."""
    matrix: list                                # 3×3 : w_repère = matrix · w_calibré
    mode: str = "level"                         # "level" | "full"
    time: float = 0.0                           # instant de la référence (s depuis le début)
    source: str = ""                            # enregistrement où la référence a été prise
    acc: list = None                            # accéléromètre calibré à la référence (3)
    mag: list = None                            # magnétomètre calibré à la référence (3) ou None

    def angles(self):
        """(roll, pitch, yaw) en degrés de la correction (Z-Y-X), pour l'affichage."""
        R = np.asarray(self.matrix, np.float64)
        yaw = np.degrees(np.arctan2(R[1, 0], R[0, 0]))
        pitch = np.degrees(-np.arcsin(np.clip(R[2, 0], -1, 1)))
        roll = np.degrees(np.arctan2(R[2, 1], R[2, 2]))
        return float(roll), float(pitch), float(yaw)


def _rot_between(u, v):
    """Plus petite rotation amenant u sur v (Rodrigues)."""
    u, v = u / np.linalg.norm(u), v / np.linalg.norm(v)
    c = float(np.dot(u, v))
    w = np.cross(u, v)
    s = float(np.linalg.norm(w))
    if s < 1e-12:
        if c > 0:
            return np.eye(3)
        a = np.array([1.0, 0.0, 0.0]) if abs(u[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        k = np.cross(u, a)
        k /= np.linalg.norm(k)
        return 2 * np.outer(k, k) - np.eye(3)                 # demi-tour
    K = np.array([[0, -w[2], w[1]], [w[2], 0, -w[0]], [-w[1], w[0], 0]]) / s
    return np.eye(3) + s * K + (1 - c) * (K @ K)


def mounting(acc_ref, mag_ref=None, mode="level"):
    """Correction C d'après les mesures CALIBRÉES à la référence (accéléromètre, magnétomètre)."""
    a = np.asarray(acc_ref, np.float64)
    if not (np.all(np.isfinite(a)) and np.linalg.norm(a) > 0):
        raise ValueError("Pas de mesure de l'accéléromètre à la référence.")
    C = _rot_between(a, np.array([0.0, 0.0, 1.0]))
    if mode == "full" and mag_ref is not None and np.all(np.isfinite(mag_ref)):
        up = C @ a
        up /= np.linalg.norm(up)
        m = C @ np.asarray(mag_ref, np.float64)
        E = np.cross(m, up)
        if np.linalg.norm(E) > 1e-9:
            E /= np.linalg.norm(E)
            N = np.cross(up, E)
            h = np.arctan2(E[0], N[0])                        # cap de X (composantes Est, Nord)
            ch, sh = np.cos(h), np.sin(h)
            C = np.array([[ch, sh, 0.0], [-sh, ch, 0.0], [0.0, 0.0, 1.0]]) @ C
    return C


def reference_vectors(cals, channels_of, t, half=REF_HALF_S):
    """Mesures calibrées (accéléromètre, magnétomètre) autour de t : médiane sur ± half s.
    channels_of(cal) -> les 3 voies de l'enregistrement de la référence (ou None)."""
    out = {}
    for k in ("acc", "mag"):
        cal = cals.get(k)
        chans = channels_of(cal) if cal is not None else None
        if not chans:
            continue
        fs = chans[0].fs
        n = min(c.n_samples for c in chans)
        s0, s1 = max(0, int((t - half) * fs)), min(n, int((t + half) * fs) + 1)
        if s1 <= s0:
            continue
        V = np.stack([np.asarray(c.read(s0, s1), np.float64) for c in chans], axis=1)
        with np.errstate(all="ignore"):
            v = cal.apply(np.nanmedian(V, axis=0)[None])[0]
        if np.all(np.isfinite(v)):
            out[k] = v
    return out


def reference_orientation(cals, channels_of, t, mode="level", source=""):
    """Orientation de référence prise à l'instant t (voir mounting)."""
    v = reference_vectors(cals, channels_of, t)
    if "acc" not in v:
        raise ValueError("Pas de mesure de l'accéléromètre calibré à cet instant.")
    C = mounting(v["acc"], v.get("mag"), mode)
    return Orientation(C.tolist(), mode, float(t), source, v["acc"].tolist(),
                       v["mag"].tolist() if "mag" in v else None)


# ---------------------------------------------------------------------------
# fichier .pscalib
def to_json(cals, source_path="", note="", orientation=None):
    d = {"format": FORMAT, "version": 1, "source": source_path, "note": note,
         "sensors": {k: asdict(v) for k, v in cals.items() if isinstance(v, SensorCal)}}
    if orientation is not None:
        d["orientation"] = asdict(orientation)
    return d


def save(path, cals, source_path="", note="", orientation=None):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(to_json(cals, source_path, note, orientation), f, indent=1, ensure_ascii=False)


def read(path):
    """(capteurs {"acc": SensorCal, ...}, Orientation ou None)."""
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if d.get("format") != FORMAT:
        raise ValueError("Ce fichier n'est pas une calibration SnooPy (.pscalib).")
    fields_ = SensorCal.__dataclass_fields__
    cals = {k: SensorCal(**{a: b for a, b in v.items() if a in fields_}) for k, v in d.get("sensors", {}).items()}
    return cals, _orientation(d.get("orientation"))


def load(path):
    return read(path)[0]


def _orientation(o):
    if not isinstance(o, dict) or "matrix" not in o:
        return None
    R = np.asarray(o["matrix"], np.float64)
    if R.shape != (3, 3) or not np.all(np.isfinite(R)):
        return None
    of = Orientation.__dataclass_fields__
    return Orientation(**{a: b for a, b in o.items() if a in of})


# ---------------------------------------------------------------------------
# application : voies dérivées « imucal » (une par axe)
def calibrated_specs(cal: SensorCal, specs, orientation: Orientation | None = None):
    """specs : les 3 specs des voies X, Y, Z de l'enregistrement visé ->
    [(nom, spec)] des 3 voies calibrées. Avec une orientation de référence, les voies sont
    exprimées dans le repère choisi : lignes de (orientation · M) ; la correction est gardée
    à part dans la spec (« orientation ») pour retrouver M à la réouverture."""
    M = np.asarray(cal.matrix, np.float64)
    R = None if orientation is None else np.asarray(orientation.matrix, np.float64)
    if R is not None:
        M = R @ M
    out = []
    for i, name in enumerate(cal.channels):
        p = {"row": [float(v) for v in M[i]], "offset": [float(v) for v in cal.offset], "unit": cal.unit,
             "name": f"{name} cal", "norm": float(cal.norm),
             # pour retrouver la calibration à la réouverture de la fenêtre (cals_from_specs)
             "kind": cal.kind, "method": cal.method, "error_before": _num(cal.error_before),
             "error_after": _num(cal.error_after), "coverage": _num(cal.coverage), "n_points": int(cal.n_points)}
        if orientation is not None:
            p["orientation"] = {k: v for k, v in asdict(orientation).items()}
        out.append((f"{name} cal", {"op": "imucal", "args": list(specs), "p": p}))
    return out


def _num(v):
    v = float(v)
    return v if np.isfinite(v) else None


def _guess_kind(names, unit):
    low = " ".join(names).lower()
    for k, pat in (("acc", "acc"), ("mag", "mag"), ("gyro", "gyr")):
        if pat in low:
            return k
    u = (unit or "").strip()
    if u.endswith("/s") or u in ("dps", "rad/s"):
        return "gyro"
    if u.endswith("T") or u in ("G", "gauss", "Gauss"):
        return "mag"
    return "acc"


def cals_from_specs(items):
    """Calibration déjà APPLIQUÉE, retrouvée d'après les voies dérivées « imucal » :
    items = [(nom de la voie, spec)] -> {"acc": SensorCal, ...}. Les 3 axes d'un capteur
    partagent les mêmes voies d'entrée ; matrice et offset sont exacts, les mesures de qualité
    seulement si la voie les a gardées (calibrations appliquées depuis le 2026-12-08)."""
    by = {}
    for name, spec in items:
        if not isinstance(spec, dict) or spec.get("op") != "imucal" or len(spec.get("args", [])) != 3:
            continue
        args = spec["args"]
        if any(not isinstance(a, dict) or a.get("op") != "ch" for a in args):
            continue
        by.setdefault(json.dumps(args, sort_keys=True), []).append((name, spec))
    out = {}
    for lst in by.values():
        args = lst[0][1]["args"]
        chans = [a["key"].split("/", 1)[-1] for a in args]
        rows = {}
        for name, spec in lst:
            base = (spec["p"].get("name") or name)
            base = base[:-4] if base.endswith(" cal") else base
            if base in chans:
                rows[chans.index(base)] = spec["p"]
        if len(rows) != 3:
            continue
        p0 = rows[0]
        kind = p0.get("kind") or _guess_kind(chans, p0.get("unit", ""))
        if kind in out:
            continue

        def f(key, default=float("nan")):
            v = p0.get(key)
            return default if v is None else v
        M = np.array([[float(v) for v in rows[i].get("row", [0, 0, 0])] for i in range(3)])
        o = _orientation(p0.get("orientation"))
        if o is not None:                                # voies dans le repère de référence : M = Rᵀ · lignes
            M = np.asarray(o.matrix, np.float64).T @ M
        out[kind] = SensorCal(kind=kind, channels=chans, offset=[float(v) for v in p0.get("offset", [0, 0, 0])],
                              matrix=M.tolist(),
                              unit=p0.get("unit", ""), method=p0.get("method", "") or "",
                              norm=float(p0.get("norm", 1.0) or 1.0), error_before=float(f("error_before")),
                              error_after=float(f("error_after")), coverage=float(f("coverage")),
                              n_points=int(f("n_points", 0)))
    return dict(sorted(out.items(), key=lambda kv: ("acc", "mag", "gyro").index(kv[0])
                       if kv[0] in ("acc", "mag", "gyro") else 9))


def orientation_from_specs(items):
    """Orientation de référence des voies « imucal » déjà appliquées (la première trouvée)."""
    for _name, spec in items:
        if isinstance(spec, dict) and spec.get("op") == "imucal":
            o = _orientation(spec.get("p", {}).get("orientation"))
            if o is not None:
                return o
    return None
