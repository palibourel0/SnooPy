"""Édition des hypnogrammes (cœur, sans fenêtre) : opérations sur le tableau des codes d'une
piste d'époques (une valeur par 1 / rate s). Chaque fonction renvoie un NOUVEAU tableau ; la
piste n'est pas touchée (la fenêtre applique le résultat à une copie ou, à la demande, à la
piste avec annulation).

  * reassign      : chaque état -> un autre (fusionner des états : plusieurs -> un même état) ;
  * replace_short : plages d'un état plus courtes qu'une durée, remplacées d'après leurs voisines
                    (boucher les trous = l'état « non scoré » ; épisodes trop courts = un état) ;
  * merge_close   : deux épisodes d'un état séparés de moins d'une durée sont réunis (l'écart
                    prend cet état).
Voisines d'une plage remplacée (mode) : « same » seulement si l'état est le même des deux côtés,
« previous » l'état d'avant (après, au début), « next » l'état d'après, « split » moitié
chacun. Durées en nombre de valeurs (s × rate)."""
from __future__ import annotations

import numpy as np

MODES = ("same", "previous", "next", "split")


def runs(v):
    """[(début, fin, code)] des plages constantes de v (fin exclue)."""
    v = np.asarray(v)
    if len(v) == 0:
        return []
    cut = np.flatnonzero(v[1:] != v[:-1]) + 1
    a = np.r_[0, cut]
    b = np.r_[cut, len(v)]
    return [(int(i), int(j), int(v[i])) for i, j in zip(a, b)]


def reassign(v, mapping):
    """mapping {code: nouveau code} ; codes absents inchangés."""
    v = np.asarray(v)
    out = v.copy()
    for a, b in mapping.items():
        if a != b:
            out[v == a] = b
    return out


def replace_short(v, code, max_n=None, mode="same", protect=()):
    """Plages de `code` d'au plus max_n valeurs (None : toutes) remplacées d'après leurs
    voisines (mode, voir MODES). Une plage au bord du tableau n'a qu'une voisine : « same »
    la laisse, les autres modes prennent cette voisine. protect : codes de voisines à ne pas
    propager (ex. l'état non scoré)."""
    if mode not in MODES:
        raise ValueError(mode)
    v = np.asarray(v)
    out = v.copy()
    rr = runs(v)
    for k, (a, b, c) in enumerate(rr):
        if c != code or (max_n is not None and b - a > max_n):
            continue
        left = rr[k - 1][2] if k > 0 else None
        right = rr[k + 1][2] if k + 1 < len(rr) else None
        left = None if left in protect else left
        right = None if right in protect else right
        if left is None and right is None:
            continue
        if mode == "same":
            if left is not None and left == right:
                out[a:b] = left
        elif mode == "split" and left is not None and right is not None:
            m = a + (b - a + 1) // 2
            out[a:m], out[m:b] = left, right
        elif mode == "next":
            out[a:b] = right if right is not None else left
        else:                                        # previous (ou split au bord)
            out[a:b] = left if left is not None else right
    return out


def merge_close(v, code, max_gap_n, cross=(), never_cross=()):
    """Épisodes de `code` séparés d'au plus max_gap_n valeurs réunis : l'écart prend `code`.
    cross : si non vide, seuls ces codes peuvent former l'écart ; never_cross : un écart
    qui en contient n'est pas comblé (ex. l'état non scoré)."""
    v = np.asarray(v)
    out = v.copy()
    idx = [r for r in runs(v) if r[2] == code]
    cross, never = set(cross), set(never_cross)
    for (_a0, b0, _c0), (a1, _b1, _c1) in zip(idx[:-1], idx[1:]):
        if a1 - b0 > max_gap_n:
            continue
        gap = set(np.unique(v[b0:a1]).tolist())
        if gap & never or (cross and not gap <= cross):
            continue
        out[b0:a1] = code
    return out


def changed(before, after):
    """Nombre de valeurs modifiées."""
    return int(np.count_nonzero(np.asarray(before) != np.asarray(after)))


def episode_stats(v, code):
    """(nombre d'épisodes, longueur moyenne en valeurs) de `code`."""
    lens = [b - a for a, b, c in runs(v) if c == code]
    return len(lens), (float(np.mean(lens)) if lens else 0.0)
