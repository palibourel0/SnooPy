"""Scorage non supervisé : voies par rôle (devinées d'après leur nom), calcul complet, piste de sortie.

Sans interface. Rien n'est écrit dans les données : le résultat est une NOUVELLE piste
d'hypnogramme et sa piste d'hypnodensité, dans l'enregistrement ouvert.
"""
from __future__ import annotations

import re

import numpy as np

from . import features as FE
from . import model as M

TRACK_NAME = "Unsupervised hypnogram"
PRESETS = {
    # valeurs de DÉPART seulement : toutes réglables dans la fenêtre (gardées par préréglage)
    "rodent": {"win": 2.0, "step": 1.0, "pulse": (200.0, 700.0), "ppg_win": 8.0, "context": (5.0, 30.0),
               "persist": 5.0, "emg_hp": 10.0, "neighbors": 30, "min_dist": 0.0,
               "states": ["AW", "QW", "SWS", "PS"], "active": "AW"},
    "human": {"win": 4.0, "step": 2.0, "pulse": (40.0, 180.0), "ppg_win": 8.0, "context": (5.0, 30.0),
              "persist": 5.0, "emg_hp": 10.0, "neighbors": 30, "min_dist": 0.0,
              "states": ["W", "N1", "N2", "N3", "R"], "active": "W"},
}


def all_channels(rec):
    """Voies brutes de l'enregistrement (tous les groupes)."""
    return [c for g in rec.groups for c in g.channels]


def guess_role(name):
    """Rôle d'une voie d'après son nom (l'utilisateur corrige dans la fenêtre)."""
    n = name.lower().replace(" ", "")
    if re.match(r"^(eeg|ecog|lfp|eog)", n) or re.match(r"^(fp|f|c|p|o|t)[z0-9]", n):
        return "eeg"
    if n.startswith("emg") or "chin" in n:
        return "emg"
    m = re.match(r"^(acc|accel)[a-z]*([xyz])", n)
    if m:
        return "acc" + m.group(2)
    m = re.match(r"^(mag|magn)[a-z]*([xyz])", n)
    if m:
        return "mag" + m.group(2)
    if "ppg" in n or "pleth" in n or "photopl" in n or n.startswith("pulse"):
        return "ppg"
    if any(k in n for k in ("temp", "skin", "gps", "speed", "vitesse", "pos", "lat", "lon")):
        return "other"
    return ""


def roles_from(assign):
    """[(voie, rôle ('eeg', 'accx'…))] -> {rôle: [voies]} pour features.Extractor."""
    roles = {r: [] for r in FE.ROLES}
    tri = {"acc": {}, "mag": {}}
    for c, r in assign:
        if not r:
            continue
        if r[:3] in tri and len(r) == 4:
            tri[r[:3]][r[3]] = c
        elif r in roles:
            roles[r].append(c)
    for k, d in tri.items():
        if d:
            if set(d) != {"x", "y", "z"}:
                raise ValueError(f"{k} : choisir les 3 voies X, Y, Z")
            roles[k] = [d["x"], d["y"], d["z"]]
    return roles


def measure(rec, assign, preset="rodent", win=None, step=None, origin=None, progress=None, cancel=None,
            pulse=None, ppg_win=None, resample=None, emg_hp=None):
    """Étape 1 : mesures de chaque pas (le plus long). -> dict(F, blocks, interp, spectra, n, step,
    origin, ex)."""
    p = PRESETS.get(preset, PRESETS["rodent"])
    win = float(win or p["win"])
    step = float(step or p["step"])
    if origin is None:
        from snoopy.plugins.autoscore.job import grid_offset
        origin = grid_offset(rec, step)
    ex = FE.Extractor(roles_from(assign), win, step, pulse or p["pulse"], ppg_win or p["ppg_win"],
                      resample=resample, emg_hp=emg_hp or p["emg_hp"])
    F = ex.compute(rec.duration, origin, progress=progress, cancel=cancel)
    n = len(next(iter(F.values())))
    spectra = None
    eeg = [name for name, mod, _ in ex.blocks() if mod == "eeg"]
    if eeg:
        spectra = np.mean([F[nm][:, :len(FE.EEG_F)] for nm in eeg], axis=0)
    return dict(F=F, blocks=ex.blocks(), interp=FE.interpretable(F, ex), spectra=spectra, n=n, step=step,
                origin=origin, ex=ex)


def activity_mask(meas, activity):
    """activity : None ou (événements [(début, fin)], élargissement s, durée minimale s)."""
    if activity is None:
        return None
    ev, smooth_s, min_s = activity
    return M.sustained_activity(ev, meas["n"], meas["step"], meas["origin"], smooth_s, min_s)


def reduce(meas, activity=None, weights=None, context=True, method="pca", progress=None, cancel=None,
           persist_s=M.PERSIST_S, n_neighbors=30, min_dist=0.0):
    """Étape 2 : réduction (ACP / UMAP) sur les mesures déjà calculées."""
    return M.reduce_stage(meas["F"], meas["blocks"], meas["n"], meas["step"], activity_mask(meas, activity),
                          weights, context, method, progress=progress, cancel=cancel, persist_s=persist_s,
                          n_neighbors=n_neighbors, min_dist=min_dist)


def cluster(meas_or_res, red, k=None, k_range=(2, 10), strength=0.3):
    """Étape 3 : clustering + hypnodensité. meas_or_res : mesures (dict) ou résultat chargé (Result)."""
    if isinstance(meas_or_res, dict):
        interp, step, origin, spectra = (meas_or_res["interp"], meas_or_res["step"], meas_or_res["origin"],
                                         meas_or_res["spectra"])
        return M.cluster_stage(red, interp, step, origin, k, k_range, strength, spectra)
    r = meas_or_res                                     # résultat chargé : spectres par cluster seulement
    res = M.cluster_stage(red, r.interp, r.step, r.origin, k, k_range, strength, None)
    return res


def compute(rec, assign, preset="rodent", win=None, step=None, activity=None, weights=None, context=True,
            method="pca", k=None, k_range=(2, 10), strength=0.3, origin=None, progress=None, cancel=None):
    """Calcul complet (étapes 1 à 3). -> (Result, Extractor)."""
    def prog(a, b):
        return (lambda x: progress(a + (b - a) * x)) if progress else None
    meas = measure(rec, assign, preset, win, step, origin, prog(0.0, 0.6), cancel)
    red = reduce(meas, activity, weights, context, method, prog(0.6, 0.95), cancel)
    res = cluster(meas, red, k, k_range, strength)
    if progress:
        progress(1.0)
    return res, meas["ex"]


def make_states(rec, names):
    """États SnooPy pour ces noms : couleur et touche reprises d'une piste existante qui a le même
    état (ex. un hypnogramme manuel AW / QW / SWS / PS), sinon celles des stades connus."""
    from snoopy.plugin import stage_states
    states, codes = stage_states(names)
    known = {}
    for t in getattr(rec, "tracks", []):
        for s in getattr(t, "states", []):
            known.setdefault(s.label.upper(), s)
    for s in states:
        k = known.get(s.label.upper())
        if k is not None and s.code:
            s.color = k.color
            if k.key and k.key not in {x.key for x in states if x is not s}:
                s.key = k.key
    return states, codes


def add_tracks(sc, rec, res, mapping, active_state=None, name=TRACK_NAME):
    """Nouvelles pistes (hypnogramme + hypnodensité) dans l'enregistrement ouvert. -> piste."""
    from snoopy.io.exp import unique_track_name
    names, idx, S = M.state_probabilities(res, mapping, active_state)
    states, code_of = make_states(rec, names)
    codes = np.array([0] + [code_of[s] for s in names])[idx]
    t = sc.new_track("Epoch", unique_track_name(rec, name), states, res.step, 1.0 / res.step)
    _put(t, codes, res.origin)
    td = sc.new_track("Epoch", unique_track_name(rec, f"{t.name} (hypnodensity)"), states, res.step, 1.0 / res.step)
    _put(td, codes, res.origin)
    td.set_density(S, [code_of[s] for s in names], rec_offset=res.origin)
    sc.set_active(t)
    return t


def _put(track, vals, origin):
    """vals[k] = pas [origin + k·step, …) ; values[0] = instant track.origin."""
    off = int(round((origin - track.origin) * track.rate))
    j = np.arange(len(vals)) + off
    ok = (j >= 0) & (j < len(track.values))
    track.values[j[ok]] = vals[ok]
    track.dirty = True
