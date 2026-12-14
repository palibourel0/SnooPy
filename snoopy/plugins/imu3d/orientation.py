"""Orientation d'une centrale inertielle à partir de l'accéléromètre (et du magnétomètre), sans
interface ni mémoire : chaque instant se calcule seul (rapide, sur la fenêtre affichée).

Repères (main droite) :
  capteur  : axes X, Y, Z choisis par l'utilisateur (voie + signe pour chaque axe) ;
  corps    : capteur tourné par la correction de montage C (référence ; identité sans référence) ;
  monde    : Est, Nord, Haut (ENU) ; sans magnétomètre, « Nord » = direction horizontale de X.

R (3×3) : v_monde = R · v_corps ; ses lignes sont Est, Nord, Haut vus dans le corps, ses colonnes
les axes du corps vus dans le monde. Au repos, l'accéléromètre mesure le Haut (−pesanteur).

Angles (°), mêmes conventions que clic droit ▸ Angles / activité (X, Y, Z) (snoopy.core.derived : roll, pitch) :
  roll    = atan2(a_y, a_z)                 rotation autour de X
  pitch   = atan2(−a_x, √(a_y² + a_z²))     élévation de X (positif : X vers le bas)
  heading = cap de X, 0–360° depuis le nord magnétique, sens horaire (magnétomètre requis) ;
            avec une référence complète : écart au cap de la référence (−180…180°)
  tilt    = angle entre Z et la verticale (0 = à plat), sans le problème des angles d'Euler

Référence (« Définir la position au curseur comme référence ») :
  « level » (mise à plat) : C = plus petite rotation qui amène la pesanteur mesurée à la
             référence sur −Z : le logger penché dans son boîtier est remis à plat, cap réel gardé ;
  « full »  (tout à zéro) : en plus, le cap de la référence devient 0.
"""
from __future__ import annotations

import numpy as np

# Catalogue des sorties, par convention (familles proposées côte à côte dans la fenêtre) :
#   Euler Z-Y-X      : roll, pitch, heading (cap magnétique, ou lacet relatif du gyroscope sans
#                      magnétomètre : le libellé dit lequel, voir state.heading_kind)
#   Inclinaison      : tilt (écart à la verticale, 0–180°), tilt_dir (vers où le logger penche :
#                      azimut, dans son plan XY, du côté le plus bas ; 0° = +X, 90° = +Y)
#   Élévation des axes : elev_x/y/z (angle de chaque axe avec l'horizontale, + = vers le haut)
#   Quaternion       : q_w, q_x, q_y, q_z (corps -> monde Est, Nord, Haut ; w ≥ 0), rot_ref (angle de
#                      la rotation depuis la référence « tout à zéro », 0–180°)
# Signes (conv) : « biologging » (pitch + = nez (X) vers le haut ; roll + = côté droit (−Y) vers le
# bas ; cap horaire) ou « snoopy » (pitch + = X vers le bas, comme clic droit ▸ Angles / activité (X, Y, Z)). Seul le
# signe du pitch diffère ; les élévations, l'inclinaison et le cap sont les mêmes.
EULER = ("roll", "pitch", "heading")
TILT = ("tilt", "tilt_dir")
ELEV = ("elev_x", "elev_y", "elev_z")
QUAT = ("q_w", "q_x", "q_y", "q_z")       # rot_ref (référence de la vue 3D, retirée) : anciennes voies seulement
OUTPUTS = EULER + TILT + ELEV + QUAT
NEEDS_HEADING = ("heading",) + QUAT + ("rot_ref",)          # le cap (ou un lacet) doit être défini
CONVS = ("biologging", "snoopy")
UNITLESS = ("q_w", "q_x", "q_y", "q_z")
EPS = 1e-12


def _unit(V):
    n = np.linalg.norm(V, axis=-1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        return V / np.where(n > EPS, n, np.nan)


def frame(acc, mag=None):
    """acc, mag : (n, 3) dans le repère du corps -> R (n, 3, 3), lignes Est, Nord, Haut."""
    acc = np.atleast_2d(np.asarray(acc, np.float64))
    U = _unit(acc)
    if mag is not None:
        E = _unit(np.cross(np.atleast_2d(np.asarray(mag, np.float64)), U))
        N = np.cross(U, E)
    else:                                   # sans cap : « Nord » = X projeté sur l'horizontale
        x = np.array([1.0, 0.0, 0.0])
        Nx = x - (U @ x)[:, None] * U
        y = np.array([0.0, 1.0, 0.0])        # X presque vertical : Y sert de repère
        Ny = np.cross(U, np.cross(y, U))
        use_y = (np.linalg.norm(Nx, axis=1) < 1e-3)[:, None]
        N = _unit(np.where(use_y, Ny, Nx))
        E = np.cross(N, U)
    return np.stack([E, N, U], axis=1)


def angles(R, rel_heading=False):
    """R (n, 3, 3) -> {"roll", "pitch", "heading", "tilt"} en degrés (signes « snoopy »)."""
    return compute(R, ("roll", "pitch", "heading", "tilt"), "snoopy", rel_heading)


def quaternions(R):
    """R (n, 3, 3) (v_monde = R · v_corps) -> (n, 4) w, x, y, z de la rotation corps -> monde ENU,
    w ≥ 0 (pas de saut de signe)."""
    M = np.asarray(R, np.float64)
    m00, m11, m22 = M[:, 0, 0], M[:, 1, 1], M[:, 2, 2]
    w = 0.5 * np.sqrt(np.maximum(0.0, 1 + m00 + m11 + m22))
    x = 0.5 * np.sqrt(np.maximum(0.0, 1 + m00 - m11 - m22)) * np.sign(M[:, 2, 1] - M[:, 1, 2])
    y = 0.5 * np.sqrt(np.maximum(0.0, 1 - m00 + m11 - m22)) * np.sign(M[:, 0, 2] - M[:, 2, 0])
    z = 0.5 * np.sqrt(np.maximum(0.0, 1 - m00 - m11 + m22)) * np.sign(M[:, 1, 0] - M[:, 0, 1])
    q = np.stack([w, x, y, z], 1)
    return q / np.linalg.norm(q, axis=1, keepdims=True)


def compute(R, outs=OUTPUTS, conv="snoopy", rel_heading=False):
    """R (n, 3, 3) -> {sortie: (n,)} : degrés (quaternion : sans unité). Voir OUTPUTS, CONVS."""
    R = np.asarray(R, np.float64)
    up = R[:, 2, :]                          # le Haut vu dans le corps (= accélération au repos)
    out = {}
    for o in outs:
        if o == "roll":
            v = np.degrees(np.arctan2(up[:, 1], up[:, 2]))
        elif o == "pitch":
            v = np.degrees(np.arctan2(-up[:, 0], np.hypot(up[:, 1], up[:, 2])))
            if conv == "biologging":
                v = -v
        elif o == "heading":
            hd = np.degrees(np.arctan2(R[:, 0, 0], R[:, 1, 0]))      # X : composantes Est, Nord
            v = ((hd + 180.0) % 360.0) - 180.0 if rel_heading else hd % 360.0
        elif o == "tilt":
            v = np.degrees(np.arccos(np.clip(up[:, 2], -1.0, 1.0)))
        elif o == "tilt_dir":                # côté le plus bas, dans le plan XY du logger
            v = np.degrees(np.arctan2(-up[:, 1], -up[:, 0])) % 360.0
            v[np.hypot(up[:, 0], up[:, 1]) < 1e-9] = np.nan        # à plat : pas de direction
        elif o in ELEV:
            v = np.degrees(np.arcsin(np.clip(up[:, ELEV.index(o)], -1.0, 1.0)))
        elif o in UNITLESS:
            v = quaternions(R)[:, UNITLESS.index(o)]
        elif o == "rot_ref":                 # référence « tout à zéro » : orientation de référence = identité
            v = np.degrees(np.arccos(np.clip((np.trace(R, axis1=1, axis2=2) - 1) / 2, -1.0, 1.0)))
        else:
            raise ValueError(o)
        out[o] = v
    return out


def _rot_between(u, v):
    """Plus petite rotation amenant le vecteur unitaire u sur v (Rodrigues)."""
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
    """Correction de montage C (corps <- capteur) d'après la position de référence (moyennes
    de l'accéléromètre et du magnétomètre, repère du capteur)."""
    a = np.asarray(acc_ref, np.float64)
    C = _rot_between(a, np.array([0.0, 0.0, 1.0]))            # pesanteur de la référence -> −Z
    if mode == "full":
        m = None if mag_ref is None else (C @ np.asarray(mag_ref, np.float64))[None]
        C = zero_heading(C, frame((C @ a)[None], m)[0])
    return C


def zero_heading(C, R_ref):
    """C suivie d'une rotation autour de la verticale qui met à 0 le cap de X à la référence
    (R_ref : orientation du corps à la référence, d'après C)."""
    h = np.arctan2(R_ref[0, 0], R_ref[1, 0])
    ch, sh = np.cos(h), np.sin(h)
    Rz = np.array([[ch, sh, 0.0], [-sh, ch, 0.0], [0.0, 0.0, 1.0]])     # nouvel X = cap de la référence
    return Rz @ np.asarray(C, np.float64)


def body(V, signs=None, C=None):
    """(n, 3) mesures du capteur (voies choisies) -> repère du corps."""
    V = np.asarray(V, np.float64)
    if signs is not None:
        V = V * np.asarray(signs, np.float64)
    if C is not None:
        V = V @ np.asarray(C, np.float64).T
    return V


def orientation(acc, mag=None, signs=None, C=None):
    """Mesures brutes (n, 3) [+ (n, 3)] -> R (n, 3, 3) du corps."""
    s = list(signs) if signs is not None else [1.0] * 6
    a = body(acc, s[:3], C)
    m = None if mag is None else body(mag, s[3:6], C)
    return frame(a, m)


def angle_channel(ys, fs, out="roll", signs=None, C=None, rel_heading=False, conv="snoopy", **_p):
    """Voie calculée « imu3d.angle » : ys = [ax, ay, az] (+ [mx, my, mz]) -> angle (°).
    conv absent (voies créées avant le 2026-12-08) : signes « snoopy », comme avant."""
    acc = np.stack(ys[:3], axis=1)
    mag = np.stack(ys[3:6], axis=1) if len(ys) >= 6 else None
    R = orientation(acc, mag, signs, C)
    return compute(R, (out,), conv, rel_heading)[out].astype(np.float32)


def unit(p, _unit=""):
    """Unité d'une voie d'angle : ° (quaternion : sans unité)."""
    return "" if (p or {}).get("out") in UNITLESS else "°"
