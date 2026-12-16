"""Ajout de signaux à un .exp existant (cœur, utilisé par les plugins d'import : Phynitty,
TDR… ; exposé aux plugins par snoopy.plugin.add_signal_group).

Règles : les fichiers de données ne sont jamais modifiés ; une copie de l'ancien .exp est
gardée (<nom>.exp.before_append_<date>.bak) avant réécriture ; les hypnogrammes sont
prolongés (nouveaux .H vides) sur les plages ajoutées qu'ils ne couvrent pas.
"""
from __future__ import annotations

import os
import shutil
from datetime import datetime, timedelta

import numpy as np


def xml_file_count(exp_path: str) -> int:
    """Nombre de fichiers de données listés (groupes actifs) dans le XML du .exp."""
    import xml.etree.ElementTree as ET
    root = ET.parse(exp_path).getroot()
    ag = root.find("AcquisitionGroups")
    nodes = ag.findall("Group") if ag is not None else [root.find("Acquisition")]
    n = 0
    for g in nodes:
        if g is None or (g.findtext("Enable") or "true").strip().lower() in ("false", "0"):
            continue
        fs = g.find("Files")
        n += len(fs.findall("File")) if fs is not None else 0
    return n


def free_group_name(base: str, taken) -> str:
    """`base`, ou « base 2 », « base 3 »… s'il est déjà pris (sans tenir compte de la casse)."""
    taken = {x.lower() for x in taken}
    if base.lower() not in taken:
        return base
    k = 2
    while f"{base} {k}".lower() in taken:
        k += 1
    return f"{base} {k}"


def backup_exp(path: str, tag: str = "append") -> str:
    """Copie du .exp avant réécriture : <nom>.exp.before_<tag>_<date>.bak (jamais écrasée)."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    bak = f"{path}.before_{tag}_{stamp}.bak"
    k = 2
    while os.path.exists(bak):
        bak = f"{path}.before_{tag}_{stamp}_{k}.bak"
        k += 1
    shutil.copy2(path, bak)
    return bak


def new_h_path(t, span_start) -> str:
    """Fichier .H d'un nouveau morceau de la piste, à côté des autres, jamais existant :
    <nom de la piste>_<heure de sa première époque>.H."""
    from .exp import h_file_name
    folder = os.path.dirname(t.files[0].path) if t.files else os.path.dirname(t.path or "")
    return h_file_name(t.name, span_start, t.epoch, folder, [f.path for f in t.files])


def extend_epoch_track(t, rec, spans) -> int:
    """Prolonge une piste d'époques (hypnogramme) sur les plages `spans` [(début, fin) en s
    depuis le début de l'enregistrement] qu'aucun de ses fichiers ne couvre : nouveaux
    fichiers vides, valeur par défaut (comme à la création). Renvoie le nombre de fichiers ajoutés."""
    if not t.files:
        return 0
    old_origin, old_len = t.origin, len(t.values)
    covered = [(t.origin + f.start / t.rate, t.origin + (f.start + f.n) / t.rate) for f in t.files]
    added = 0
    for a, b in sorted(spans):
        pieces = [(a, b)]
        for c0, c1 in covered:
            nxt = []
            for p0, p1 in pieces:
                if c1 <= p0 or c0 >= p1:
                    nxt.append((p0, p1))
                    continue
                if p0 < c0:
                    nxt.append((p0, c0))
                if c1 < p1:
                    nxt.append((c1, p1))
            pieces = nxt
        for p0, p1 in pieces:
            if p1 - p0 < t.epoch - 1e-9:
                continue
            s0 = rec.start + timedelta(seconds=p0)
            f = t.add_file_for_span(new_h_path(t, s0), rec.start, s0, rec.start + timedelta(seconds=p1))
            if f.n <= 0:
                t.files.remove(f)
                continue
            covered.append((t.origin + f.start / t.rate, t.origin + (f.start + f.n) / t.rate))
            added += 1
    t.ensure_covers(rec.duration)
    if t.density is not None and len(t.density) != len(t.values):        # hypnodensité : même grille
        off = int(round((old_origin - t.origin) * t.rate))
        d = np.zeros((len(t.values), t.density.shape[1]), np.float32)
        n = min(old_len, len(t.density), len(d) - off)
        d[off:off + n] = t.density[:n]
        t.density = d
    if added:
        t.dirty = True
    return added


def extend_tracks_over(rec, paths) -> int:
    """Prolonge tous les hypnogrammes de `rec` sur les plages des fichiers `paths` (ajoutés),
    puis enregistre les pistes. Renvoie le nombre de fichiers d'hypnogramme ajoutés."""
    from ..scoring.tracks import EpochTrack
    from .exp import save_tracks
    new = {os.path.normcase(os.path.abspath(p)) for p in paths}
    spans = []
    for g in rec.groups:
        for s in g.segments:
            if os.path.normcase(os.path.abspath(s.path)) in new:
                a = s.start_sample / g.fs
                spans.append((a, a + s.n_samples / g.fs))
    n_h = sum(extend_epoch_track(t, rec, spans) for t in rec.tracks if isinstance(t, EpochTrack))
    save_tracks(rec)
    return n_h


def exp_problems(exp_path: str) -> list[str]:
    """Raisons d'empêcher l'ajout de signaux à ce .exp (liste vide : possible)."""
    from .exp import load_exp
    rec = load_exp(exp_path)
    try:
        if rec.meta.get("version", 1) < 2:
            return [f"{os.path.basename(exp_path)} : ancien .exp (v1), à convertir d'abord"]
        if xml_file_count(exp_path) != sum(len(g.segments) for g in rec.groups):
            return ["Des fichiers .bin listés dans le .exp sont introuvables : le .exp réécrit les perdrait. "
                    "Rétablir leur accès (disque, dossier) avant d'ajouter des données."]
        return []
    finally:
        del rec


def create_recording(exp_path: str, name: str, fs: float, files, channels, dtype: str = "float32") -> str:
    """Crée un NOUVEL enregistrement .exp avec un groupe d'acquisition fait de .bin déjà écrits
    (files, channels, dtype : comme add_signal_group). Un .exp existant n'est jamais remplacé
    (FileExistsError). Renvoie le chemin du .exp."""
    from .exp import write_exp
    path = os.path.abspath(exp_path)
    if os.path.exists(path):
        raise FileExistsError(f"{path} : ce fichier existe déjà")
    if not files:
        raise ValueError("aucun fichier de signaux")
    write_exp(path, [_group_dict(name, fs, files, channels, dtype, os.path.dirname(path))],
              name=os.path.splitext(os.path.basename(path))[0])
    return path


def _group_dict(name, fs, files, channels, dtype, exp_dir) -> dict:
    """Description (write_exp) d'un groupe fait de .bin entrelacés, sans en-tête."""
    from .exp import _rel, format_tstart
    return {
        "Name": name, "SamplingRate": fs, "AcquisitionType": dtype, "NbChan": len(channels),
        "Files": [{"FileName": _rel(os.path.abspath(f[0]), exp_dir), "TStart": format_tstart(f[1]),
                   "Duration": int(f[2]) / fs * 1000}
                  | ({"TimeFile": _rel(os.path.abspath(f[3]), exp_dir)} if len(f) > 3 and f[3] else {})
                  for f in sorted(files, key=lambda f: f[1])],
        "Channels": [{"Name": c, "Unit": u, "Offset": 0, "Gain": 1, "AcquisitionRangeMax": 1, "AdcZero": 0}
                     for c, u in channels]}


def add_signal_group(exp_path: str, name: str, fs: float, files, channels, dtype: str = "float32"):
    """Ajoute à un .exp un NOUVEAU groupe d'acquisition fait de fichiers .bin déjà écrits.

    files    : [(chemin du .bin, heure de début (datetime avec fuseau), nombre d'échantillons[,
               fichier de temps])] ; fichier de temps (optionnel) : float64, s écoulées depuis le
               début, un instant par échantillon stocké (TimeFile, voir docs/FORMAT.md) ;
               données entrelacées (échantillon par échantillon, une valeur par voie), sans en-tête ;
    channels : [(nom, unité)] dans l'ordre des colonnes ; dtype : « float32 », « int16 »…
    Le .exp est d'abord copié (.bak), puis réécrit ; en cas d'erreur il est remis en place.
    Renvoie (enregistrement rechargé, chemin de la copie, nb de fichiers d'hypnogramme ajoutés)."""
    from .exp import format_utc_offset, groups_from_recording, load_exp, save_exp, write_exp
    path = os.path.abspath(exp_path)
    problems = exp_problems(path)
    if problems:
        raise ValueError("\n".join(problems))
    exp_dir = os.path.dirname(path)
    files = [(os.path.abspath(f[0]), f[1], int(f[2])) + ((os.path.abspath(f[3]),) if len(f) > 3 and f[3] else ())
             for f in files]
    bak = backup_exp(path)
    try:
        rec = load_exp(path)
        if name.lower() in {g.name.lower() for g in rec.groups}:
            raise ValueError(f"Groupe « {name} » : ce nom existe déjà dans l'enregistrement")
        if rec.meta.get("version", 1) < 3:
            save_exp(rec)                               # migration v2 -> v3 (copie .v2.bak, pistes dans Events/)
        groups = groups_from_recording(rec, exp_dir)
        groups.append(_group_dict(name, fs, files, channels, dtype, exp_dir))
        write_exp(path, groups, name=rec.meta.get("name", ""), videos=rec.videos, gps=getattr(rec, "gps", []),
                  config_file=rec.meta.get("config_file", ""), utc_offset=format_utc_offset(rec.start),
                  rec_id=rec.meta.get("id", ""))
    except Exception:
        shutil.copy2(bak, path)                         # .exp d'avant remis en place
        raise
    rec = load_exp(path)
    return rec, bak, extend_tracks_over(rec, [f[0] for f in files])


def remove_signal_files(exp_path: str, group_name: str, file_paths=None):
    """Retire d'un .exp des fichiers .bin d'un groupe d'acquisition (file_paths=None : tout le
    groupe). Le .exp ne les référence plus ; les .bin restent sur le disque, intacts. Un groupe
    sans fichier est retiré ; l'enregistrement doit garder au moins un fichier. Les pistes de
    scorage (heures absolues) ne bougent pas. Le .exp est d'abord copié
    (<nom>.exp.before_remove_<date>.bak), puis réécrit ; en cas d'erreur il est remis en place.
    Renvoie (enregistrement rechargé, chemin de la copie, nombre de fichiers retirés)."""
    from .exp import groups_from_recording, load_exp, save_exp, write_exp, format_utc_offset
    path = os.path.abspath(exp_path)
    problems = exp_problems(path)
    if problems:
        raise ValueError("\n".join(problems))
    exp_dir = os.path.dirname(path)
    rec = load_exp(path)
    g = next((x for x in rec.groups if x.name == group_name), None)
    if g is None:
        raise ValueError(f"Groupe « {group_name} » absent de l'enregistrement")
    norm = os.path.normcase
    if file_paths is None:
        drop = {norm(os.path.abspath(s.path)) for s in g.segments}
    else:
        drop = {norm(os.path.abspath(p)) for p in file_paths}
        mine = {norm(os.path.abspath(s.path)) for s in g.segments}
        if not drop or not drop <= mine:
            raise ValueError(f"Fichier absent du groupe « {group_name} »")
    left = sum(len(x.segments) for x in rec.groups) - len(drop)
    if left < 1:
        raise ValueError("L'enregistrement doit garder au moins un fichier de données")
    bak = backup_exp(path, "remove")
    try:
        if rec.meta.get("version", 1) < 3:
            save_exp(rec)                               # migration v2 -> v3 (pistes dans Events/)
        groups = groups_from_recording(rec, exp_dir)
        for gd, grp in zip(groups, rec.groups):
            if grp is g:
                gd["Files"] = [f for f, s in zip(gd["Files"], grp.segments)
                               if norm(os.path.abspath(s.path)) not in drop]
        groups = [gd for gd in groups if gd["Files"]]
        for gd in groups:                                # lien vers un groupe retiré : plus de lien
            if gd.get("SyncLink") and sum(x.get("SyncLink") == gd["SyncLink"] for x in groups) < 2:
                gd["SyncLink"] = ""
        write_exp(path, groups, name=rec.meta.get("name", ""), videos=rec.videos, gps=getattr(rec, "gps", []),
                  config_file=rec.meta.get("config_file", ""), utc_offset=format_utc_offset(rec.start),
                  rec_id=rec.meta.get("id", ""))
    except Exception:
        shutil.copy2(bak, path)                         # .exp d'avant remis en place
        raise
    del rec
    return load_exp(path), bak, len(drop)
