"""Ajout de fichiers .bin à un .exp existant (après le premier import).

Les nouveaux .bin sont reconnus comme à l'import (heure de début dans le nom :
<préfixe>_<Groupe>_<AAAA-MM-JJ_hh-mm-ss-mmm>.bin) ; leur durée vient de leur taille.
Deux façons de les ajouter :

* « append » : suite dans le temps d'un groupe d'acquisition existant (même type). Refus :
  groupe absent, taille incompatible (voies × type), configuration différente
  (fréquence, voies, type), fichier déjà présent, chevauchement avec un fichier du groupe ;
* « new » : NOUVEAU groupe d'acquisition (autre enregistreur, enregistré en même temps),
  avec la fréquence, les voies et le type de sa configuration (.cfg / CSV). Chevaucher les
  autres groupes est alors normal ; seuls les fichiers ajoutés ne doivent pas se chevaucher
  entre eux. Un décalage d'horloge entre enregistreurs se corrige ensuite par le recalage
  du groupe (TimeShift).

Les .bin ne sont ni copiés ni déplacés ni modifiés. Le .exp est réécrit (écriture
atomique) après une copie de sauvegarde <nom>.exp.before_append_<date>.bak. Les
hypnogrammes de Events/ sont prolongés (nouveaux fichiers .H vides) pour couvrir les
nouveaux fichiers ; événements et marqueurs, datés, ne changent pas.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np

from pysleep.io.binfile import BYTES, BinGroup

TOL = timedelta(milliseconds=1)


@dataclass
class NewBin:
    path: str
    group: str                      # nom du groupe d'acquisition (existant ou nouveau)
    tstart: datetime                # heure de début (nom du fichier), fuseau de l'enregistrement
    duration: float                 # s
    n_samples: int


@dataclass
class AppendPlan:
    exp_path: str
    items: list = field(default_factory=list)       # [NewBin], triés par heure
    errors: list = field(default_factory=list)      # refus (rien n'est écrit)
    warnings: list = field(default_factory=list)    # à confirmer
    mode: str = "append"                            # append : suite d'un groupe ; new : nouveau(x) groupe(s)
    new_groups: dict = field(default_factory=dict)  # mode new : {nom: GroupCfg}
    cfg_path: str = ""                              # configuration utilisée (vérification / création)
    reason: str = ""                                # mode new choisi automatiquement : pourquoi

    @property
    def ok(self) -> bool:
        return bool(self.items) and not self.errors


def _wall_time(name: str, tz):
    """Heure de début lue dans le nom (comme à l'import), dans le fuseau de l'enregistrement."""
    from .importer import TS_RE
    m = TS_RE.search(name)
    if not m:
        return None
    d, hh, mm, ss, ms = m.groups()
    dt = datetime.strptime(f"{d} {hh}:{mm}:{ss}", "%Y-%m-%d %H:%M:%S").replace(microsecond=int(ms) * 1000)
    return dt.replace(tzinfo=tz) if tz is not None else dt.astimezone()


def _xml_file_count(exp_path: str) -> int:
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


def _segment_interval(g: BinGroup, s):
    """(début, fin) d'un fichier du groupe, en heure d'origine (TStart + recalage du fichier)."""
    a = s.tstart + timedelta(seconds=getattr(s, "shift", 0.0) or 0.0)
    return a, a + timedelta(seconds=s.n_samples / g.fs)


def _overlaps(g, a1, b1):
    for s in g.segments:
        a0, b0 = _segment_interval(g, s)
        if a1 < b0 - TOL and a0 < b1 - TOL:
            return s, a0, b0
    return None


def _cfg_differs(gc, g) -> bool:
    return abs(gc.fs - g.fs) > 1e-9 or len(gc.channels) != g.n_chan or gc.dtype != g.dtype


def _types(paths, cfg, groups):
    """[(chemin, nom, type de groupe en minuscules ou None)] ; type : …_Ephy_/_Aux_/_Imu_/_Oxym_…
    du nom, sinon le seul groupe de la configuration (ou de l'enregistrement)."""
    from .importer import FILE_RE, GROUP_NAMES
    out, seen = [], set()
    for p in paths:
        p = os.path.abspath(p)
        key = os.path.normcase(p)
        if key in seen:
            continue
        seen.add(key)
        fn = os.path.basename(p)
        m = FILE_RE.match(fn)
        if m:
            t = GROUP_NAMES[m.group("group").lower()].lower()
        elif len(cfg) == 1:
            t = next(iter(cfg))
        elif not cfg and len(groups) == 1:
            t = next(iter(groups))
        else:
            t = None
        out.append((p, fn, t))
    return out


def _file_checks(plan, p, fn, tz, dtype, n_chan, header, label):
    """Heure de début et taille ; renvoie (début, nb d'échantillons), ou None (erreur notée)."""
    if not os.path.isfile(p):
        plan.errors.append(f"{fn} : fichier introuvable")
        return None
    ts = _wall_time(fn, tz)
    if ts is None:
        plan.errors.append(f"{fn} : heure de début illisible dans le nom (AAAA-MM-JJ_hh-mm-ss-mmm)")
        return None
    frame = BYTES[dtype] * n_chan
    size = os.path.getsize(p) - header
    if size <= 0:
        plan.errors.append(f"{fn} : fichier vide")
        return None
    if size % frame:
        plan.errors.append(f"{fn} : taille non multiple de {n_chan} voies × {BYTES[dtype]} octets "
                           f"({label}) : autre configuration ?")
        return None
    return ts, size // frame


def _check_added_overlaps(plan):
    items = sorted(plan.items, key=lambda b: (b.group, b.tstart))
    for x, y in zip(items, items[1:]):
        if x.group == y.group and y.tstart < x.tstart + timedelta(seconds=x.duration) - TOL:
            plan.errors.append(f"{os.path.basename(y.path)} : chevauche {os.path.basename(x.path)} (fichiers ajoutés)")


def _plan_existing(plan, rec, groups, cfg, files):
    """Mode append : chaque fichier continue le groupe de son type."""
    from .importer import FILE_RE
    plan.mode = "append"
    tz = rec.start.tzinfo if rec.start is not None else None
    types = {t for _p, _fn, t in files}
    for name, gc in cfg.items():
        g = groups.get(name)
        if g is not None and name in types and _cfg_differs(gc, g):
            plan.errors.append(f"{g.name} : configuration différente de l'enregistrement "
                               f"({gc.fs:g} Hz, {len(gc.channels)} voies, {gc.dtype} contre "
                               f"{g.fs:g} Hz, {g.n_chan} voies, {g.dtype})")
    known = {k: {os.path.normcase(os.path.abspath(s.path)) for s in g.segments} for k, g in groups.items()}
    known_names = {k: {os.path.basename(p) for p in v} for k, v in known.items()}
    prefixes = {}
    for k, g in groups.items():
        for s in g.segments:
            m = FILE_RE.match(os.path.basename(s.path))
            if m:
                prefixes.setdefault(k, set()).add(m.group("prefix") or "")
    bad = set()
    for p, fn, t in files:
        if t is None:
            plan.errors.append(f"{fn} : groupe non reconnu dans le nom (…_Ephy_/_Aux_/_Imu_/_Oxym_…)")
            continue
        g = groups.get(t)
        if g is None:
            plan.errors.append(f"{fn} : groupe {t.capitalize()} absent de l'enregistrement")
            continue
        if os.path.normcase(p) in known[t] or fn in known_names[t]:
            plan.errors.append(f"{fn} : déjà dans l'enregistrement")
            continue
        r = _file_checks(plan, p, fn, tz, g.dtype, g.n_chan, g.header_offset, f"groupe {g.name}")
        if r is None:
            continue
        ts, n = r
        m = FILE_RE.match(fn)
        if m and t in prefixes and (m.group("prefix") or "") not in prefixes[t]:
            plan.warnings.append(f"{fn} : préfixe « {m.group('prefix') or ''} » différent de celui de l'enregistrement "
                                 f"(« {', '.join(sorted(prefixes[t]))} ») : autre animal ?")
        b = NewBin(p, g.name, ts, n / g.fs, n)
        ov = _overlaps(g, ts, ts + timedelta(seconds=b.duration))
        if ov is not None:
            s, a0, b0 = ov
            plan.errors.append(f"{fn} : chevauche {os.path.basename(s.path)} ({a0:%d/%m %H:%M:%S} – {b0:%H:%M:%S})")
            bad.add(p)
        plan.items.append(b)
    _check_added_overlaps(plan)
    plan.items = [b for b in plan.items if b.path not in bad]


def _free_group_name(base: str, taken) -> str:
    taken = {x.lower() for x in taken}
    if base.lower() not in taken:
        return base
    k = 2
    while f"{base} {k}".lower() in taken:
        k += 1
    return f"{base} {k}"


def default_group_names(exp_groups, types, group_name=""):
    """Noms des nouveaux groupes, un par type : group_name (un seul type), sinon le type
    (« Imu »), suivi de 2, 3… s'il existe déjà."""
    from .importer import GROUP_NAMES
    taken, out = list(exp_groups), {}
    for t in sorted(types):
        base = group_name.strip() if group_name.strip() and len(types) == 1 else GROUP_NAMES.get(t, t.capitalize())
        out[t] = _free_group_name(base, taken)
        taken.append(out[t])
    return out


def _plan_new(plan, rec, groups, cfg, files, group_name=""):
    """Mode new : un nouveau groupe d'acquisition par type de fichier (autre enregistreur,
    simultané), réglages de la configuration. Chevaucher les autres groupes est normal."""
    plan.mode = "new"
    tz = rec.start.tzinfo if rec.start is not None else None
    all_known = {os.path.normcase(os.path.abspath(s.path)) for g in groups.values() for s in g.segments}
    types = {t for _p, _fn, t in files if t is not None}
    if group_name.strip() and len(types) == 1 and group_name.strip().lower() in groups:
        plan.errors.append(f"Groupe « {group_name.strip()} » : ce nom existe déjà dans l'enregistrement")
    names = default_group_names([g.name for g in rec.groups], types, group_name)
    no_cfg = "Nouveau groupe : choisir la configuration (.cfg / CSV) de ces fichiers (fréquence, voies, type)"
    for p, fn, t in files:
        if os.path.normcase(p) in all_known:
            plan.errors.append(f"{fn} : déjà dans l'enregistrement")
            continue
        if not cfg:
            if no_cfg not in plan.errors:
                plan.errors.append(no_cfg)
            continue
        if t is None:
            plan.errors.append(f"{fn} : groupe non reconnu dans le nom (…_Ephy_/_Aux_/_Imu_/_Oxym_…)")
            continue
        gc = cfg.get(t)
        if gc is None:
            plan.errors.append(f"{fn} : pas de groupe {t.capitalize()} dans la configuration "
                               f"{os.path.basename(plan.cfg_path)}")
            continue
        r = _file_checks(plan, p, fn, tz, gc.dtype, len(gc.channels), 0, f"configuration {gc.name}")
        if r is None:
            continue
        ts, n = r
        plan.new_groups[names[t]] = gc
        plan.items.append(NewBin(p, names[t], ts, n / gc.fs, n))
    _check_added_overlaps(plan)


def _auto_reasons(rec, groups, cfg, files) -> list[str]:
    """Raisons de créer un nouveau groupe plutôt que de continuer un groupe existant."""
    tz = rec.start.tzinfo if rec.start is not None else None
    out = []
    for p, fn, t in files:
        if t is None:
            continue
        g = groups.get(t)
        if g is None:
            out.append(f"pas de groupe {t.capitalize()} dans l'enregistrement")
        elif t in cfg and _cfg_differs(cfg[t], g):
            gc = cfg[t]
            out.append(f"configuration différente du groupe {g.name} ({gc.fs:g} Hz, {len(gc.channels)} voies, "
                       f"{gc.dtype} contre {g.fs:g} Hz, {g.n_chan} voies, {g.dtype})")
        elif os.path.isfile(p) and os.path.normcase(p) not in {os.path.normcase(s.path) for s in g.segments}:
            ts = _wall_time(fn, tz)
            if ts is not None:
                dur = (os.path.getsize(p) - g.header_offset) // (BYTES[g.dtype] * g.n_chan) / g.fs
                if _overlaps(g, ts, ts + timedelta(seconds=dur)) is not None:
                    out.append(f"fichiers enregistrés en même temps que le groupe {g.name}")
    return list(dict.fromkeys(out))


def plan_append(exp_path: str, paths, cfg_path: str = "", mode: str = "auto", group_name: str = "") -> AppendPlan:
    """Vérifie les .bin à ajouter à exp_path (rien n'est écrit).

    mode : « append » (suite dans le temps d'un groupe existant), « new » (nouveau groupe :
    autre enregistreur, simultané ; group_name = son nom, proposé sinon) ou « auto » (new si
    la configuration diffère de celle du groupe, si les fichiers le chevauchent ou s'il
    n'existe pas ; sinon append). cfg_path : configuration des nouveaux fichiers (.cfg /
    CSV) ; vide : celle de leur dossier, sinon celle de l'enregistrement."""
    from pysleep.io.exp import load_exp
    from .importer import find_cfg, parse_cfg

    exp_path = os.path.abspath(exp_path)
    plan = AppendPlan(exp_path)
    rec = load_exp(exp_path)
    if rec.meta.get("version", 1) < 2:
        plan.errors.append(f"{os.path.basename(exp_path)} : ancien .exp (v1), à convertir d'abord")
        return plan
    if _xml_file_count(exp_path) != sum(len(g.segments) for g in rec.groups):
        plan.errors.append("Des fichiers .bin listés dans le .exp sont introuvables : le .exp réécrit les "
                           "perdrait. Rétablir leur accès (disque, dossier) avant d'ajouter des fichiers.")
        return plan
    groups = {g.name.lower(): g for g in rec.groups if isinstance(g, BinGroup)}

    paths = list(paths)
    if not cfg_path and paths:
        cfg_path = find_cfg(os.path.dirname(os.path.abspath(paths[0]))) or ""
    cfg_path = cfg_path or rec.meta.get("config_file", "")
    cfg = {}
    if cfg_path and os.path.isfile(cfg_path):
        try:
            cfg = {k.lower(): v for k, v in parse_cfg(cfg_path).items()}
            plan.cfg_path = os.path.abspath(cfg_path)
        except Exception as e:      # noqa: BLE001
            plan.warnings.append(f"{os.path.basename(cfg_path)} : configuration illisible ({e}), non vérifiée")
    files = _types(paths, cfg, groups)

    if mode == "auto":
        reasons = _auto_reasons(rec, groups, cfg, files)
        mode = "new" if reasons else "append"
        plan.reason = " ; ".join(reasons)
    if mode == "new":
        _plan_new(plan, rec, groups, cfg, files, group_name)
    else:
        _plan_existing(plan, rec, groups, cfg, files)
    plan.items.sort(key=lambda b: b.tstart)
    if plan.items and rec.start is not None and plan.items[0].tstart < rec.start:
        plan.warnings.append("Des fichiers commencent avant l'enregistrement : son début sera avancé.")
    return plan


def _backup(path: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    bak = f"{path}.before_append_{stamp}.bak"
    k = 2
    while os.path.exists(bak):
        bak = f"{path}.before_append_{stamp}_{k}.bak"
        k += 1
    shutil.copy2(path, bak)
    return bak


def _new_h_path(t, k: int) -> str:
    """Fichier .H d'un nouveau morceau de la piste, à côté des autres, jamais existant."""
    if t.path and t.path.endswith(".epochs.tsv"):
        base = t.path[:-len(".epochs.tsv")]
    else:
        base = os.path.splitext(t.files[0].path)[0]
        if len(base) > 4 and base[-4] == "_" and base[-3:].isdigit():
            base = base[:-4]
    used = {os.path.normcase(f.path) for f in t.files}
    while True:
        p = f"{base}_{k:03d}.H"
        if not os.path.exists(p) and os.path.normcase(p) not in used:
            return p
        k += 1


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
            f = t.add_file_for_span(_new_h_path(t, len(t.files) + 1), rec.start,
                                    rec.start + timedelta(seconds=p0), rec.start + timedelta(seconds=p1))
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


def append_bins(plan: AppendPlan):
    """Applique un plan vérifié : .exp sauvegardé puis réécrit (nouveaux groupes à la fin),
    hypnogrammes prolongés. Renvoie (enregistrement rechargé, chemin de la sauvegarde,
    nb de fichiers d'hypnogramme ajoutés)."""
    from pysleep.io.exp import (_rel, format_tstart, format_utc_offset, groups_from_recording, load_exp, parse_tstart,
                      save_exp, save_tracks, write_exp)
    from pysleep.scoring.tracks import EpochTrack
    if not plan.ok:
        raise ValueError("\n".join(plan.errors) or "Aucun fichier à ajouter")
    path = plan.exp_path
    exp_dir = os.path.dirname(path)
    bak = _backup(path)
    rec = load_exp(path)
    if rec.meta.get("version", 1) < 3:
        save_exp(rec)                                   # migration v2 -> v3 (copie .v2.bak, pistes dans Events/)
    groups = groups_from_recording(rec, exp_dir)
    for name, gc in plan.new_groups.items():            # nouveau groupe (autre enregistreur)
        groups.append({"Name": name, "SamplingRate": gc.fs, "AcquisitionType": gc.dtype,
                       "NbChan": len(gc.channels), "Files": [], "Channels": gc.channels})
    by_name = {g["Name"]: g for g in groups}
    for b in plan.items:
        by_name[b.group]["Files"].append({"FileName": _rel(b.path, exp_dir), "TStart": format_tstart(b.tstart),
                                          "Duration": b.duration * 1000})
    for g in groups:
        g["Files"].sort(key=lambda f: parse_tstart(f["TStart"]) + timedelta(seconds=f.get("TimeShift", 0) or 0))
    write_exp(path, groups, name=rec.meta.get("name", ""), videos=rec.videos, gps=getattr(rec, "gps", []),
              config_file=rec.meta.get("config_file", ""), utc_offset=format_utc_offset(rec.start),
              rec_id=rec.meta.get("id", ""))

    rec = load_exp(path)
    new = {os.path.normcase(b.path) for b in plan.items}
    spans = []
    for g in rec.groups:
        for s in g.segments:
            if os.path.normcase(os.path.abspath(s.path)) in new:
                a = s.start_sample / g.fs
                spans.append((a, a + s.n_samples / g.fs))
    n_h = 0
    for t in rec.tracks:
        if isinstance(t, EpochTrack):
            n_h += extend_epoch_track(t, rec, spans)
    save_tracks(rec)
    return rec, bak, n_h


__all__ = ["AppendPlan", "NewBin", "append_bins", "default_group_names", "extend_epoch_track", "plan_append"]
