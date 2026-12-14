"""Recalage temporel (synchronisation) de n'importe quelle source : groupe d'acquisition,
caméra vidéo, trace GPS. Sans interface : testable seul.

Modèle d'une source (paramètres gardés dans le .exp ; les heures d'origine ne changent jamais) :

    heure corrigée = heure d'origine                                   (recalage nul)
    décalage seul  : t = t_orig + shift
    dérive         : t = anchor + shift + scale × (t_orig − anchor)    (scale_gaps : intervalles
                     entre fichiers corrigés aussi)
                     t = début_fichier + shift + scale × (t_orig − début_fichier)
                                                                       (sinon : chaque fichier
                     s'étire depuis son propre début, les débuts ne font que se décaler)

Les fichiers peuvent avoir en plus leur propre décalage (mode « fichier par fichier »).

Repères multi-sources : un repère = un même événement vu dans plusieurs sources ; dans
chaque source il est attaché à SON fichier (n° d'échantillon d'un .bin, temps local d'une
vidéo, heure d'origine d'un point GPS), donc il suit la source quand on la recale.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np


def _tr(s: str) -> str:
    """Traduction des messages (module de traduction sans Qt ; le calcul reste utilisable seul)."""
    try:
        from ..gui.i18n import tr
    except Exception:                    # pragma: no cover
        return s
    return tr(s)


# ---------------------------------------------------------------------------- modèle
def corrected(t_orig: datetime, shift: float = 0.0, scale: float = 1.0, anchor: datetime | None = None,
              scale_gaps: bool = True, file_start: datetime | None = None) -> datetime:
    """Heure corrigée d'un instant d'origine `t_orig` d'une source (voir le modèle ci-dessus).
    file_start : heure d'origine du début de son fichier (utile si scale_gaps est faux)."""
    if scale == 1.0:
        return t_orig + timedelta(seconds=shift)
    a = (anchor or file_start or t_orig) if scale_gaps else (file_start or t_orig)
    return a + timedelta(seconds=shift + scale * (t_orig - a).total_seconds())


# ---------------------------------------------------------------------------- ajustement
@dataclass
class Fit:
    shift: float                     # s
    scale: float = 1.0
    anchor: datetime | None = None
    scale_gaps: bool = True
    residuals: list = field(default_factory=list)    # s, par repère (référence − source recalée)
    drift: bool = False              # dérive estimée (sinon décalage seul)

    @property
    def drift_s_per_h(self) -> float:
        return (self.scale - 1.0) * 3600.0


def fit(points, drift: bool, scale_gaps: bool = True, min_span: float = 1.0) -> Fit:
    """Recalage d'une source sur la référence.

    points : [(t_orig, file_start, t_ref)] — heure d'origine du repère dans la source (datetime),
             heure d'origine du début de son fichier, heure (corrigée) du même repère dans la
             référence. Le décalage propre des fichiers, s'il y en a, est inclus dans t_orig.
    drift  : estimer aussi la dérive (≥ 2 repères éloignés d'au moins `min_span` s ; sinon
             décalage seul).
    scale_gaps : avec dérive, corriger aussi les intervalles entre fichiers."""
    if not points:
        raise ValueError(_tr("aucun repère commun avec la référence"))
    to = [p[0] for p in points]
    fs_ = [p[1] or p[0] for p in points]
    ref = [p[2] for p in points]
    anchor = min(fs_) if scale_gaps else None
    if scale_gaps:
        x = np.array([(t - anchor).total_seconds() for t in to])
        base = [anchor] * len(points)
    else:
        x = np.array([(t - f).total_seconds() for t, f in zip(to, fs_)])
        base = fs_
    y = np.array([(r - b).total_seconds() for r, b in zip(ref, base)])     # = shift + scale × x
    use_drift = drift and len(points) >= 2 and float(np.ptp(x)) >= min_span
    if use_drift:
        scale, shift = np.polyfit(x, y, 1)
        scale, shift = float(scale), float(shift)
        if scale <= 0:
            raise ValueError(_tr("dérive impossible (repères dans le désordre ?)"))
    else:
        scale, shift = 1.0, float(np.mean(y - x))
    res = y - (shift + scale * x)
    return Fit(shift, scale, anchor if use_drift else None, scale_gaps, [float(r) for r in res], use_drift)


def fit_files(points, file_shifts=None) -> dict:
    """Mode « fichier par fichier » (décalage seul par fichier) : points = [(clé du fichier,
    t_actuel, t_ref)], t_actuel = heure corrigée actuelle du repère dans la source.
    -> {clé : (nouveau décalage du fichier, [résidus])}."""
    by = {}
    for k, t, r in points:
        by.setdefault(k, []).append((r - t).total_seconds())
    out = {}
    for k, d in by.items():
        d = np.array(d)
        m = float(np.mean(d))
        out[k] = ((file_shifts or {}).get(k, 0.0) + m, [float(v) for v in d - m])
    return out


# ---------------------------------------------------------------------------- sources
# Clé d'une source : « group:<nom> » (groupe d'acquisition), « camera:<nom> », « gps:<nom> ».
# Marque d'un repère dans une source (attachée à SON fichier, suit les recalages) :
#   group  : {"file": nom du .bin, "i": n° d'échantillon dans le fichier}
#   camera : {"file": nom de la vidéo, "v": temps local dans la vidéo (s)}
#   gps    : {"t": heure d'origine (ISO)}
KINDS = ("group", "camera", "gps")


def key_of(kind: str, name: str) -> str:
    return f"{kind}:{name}"


def source(rec, key):
    """(type, objet) d'une clé, objet None si la source n'existe plus."""
    kind, _sep, name = key.partition(":")
    pool = {"group": rec.groups, "camera": getattr(rec, "videos", []), "gps": getattr(rec, "gps", [])}.get(kind, [])
    return kind, next((s for s in pool if s.name == name), None)


def all_sources(rec) -> list[str]:
    return ([key_of("group", g.name) for g in rec.groups] + [key_of("camera", c.name) for c in getattr(rec, "videos", [])]
            + [key_of("gps", g.name) for g in getattr(rec, "gps", [])])


def _base(path) -> str:
    import os
    return os.path.basename(path)


@dataclass
class Loc:
    """Position d'une marque : maintenant (s depuis le début) et à l'origine."""
    t_now: float
    t_orig: datetime              # heure d'origine (décalage propre du fichier compris)
    file_start: datetime          # heure d'origine du début de son fichier (idem)
    file: object = None           # Segment / VideoFile / None (GPS)
    pure_orig: datetime | None = None    # vidéo : heure d'origine SANS recalage du fichier
    pure_start: datetime | None = None
    v: float = 0.0                # vidéo : temps local


def locate(rec, key, h) -> Loc | None:
    kind, src = source(rec, key)
    if src is None or not h:
        return None
    if kind == "group":
        seg = next((s for s in src.segments if _base(s.path) == h.get("file")), None)
        if seg is None or seg.tstart is None:
            return None
        fs_nom = getattr(src, "fs_nominal", src.fs)
        fst = seg.tstart + timedelta(seconds=seg.shift or 0.0)
        i = int(h["i"])
        return Loc((seg.start_sample + i) / src.fs, fst + timedelta(seconds=i / fs_nom), fst, seg)
    if kind == "camera":
        f = next((x for x in src.files if _base(x.path) == h.get("file")), None)
        if f is None or f.start_dt is None:
            return None
        v = float(h["v"])
        sc = f.scale or 1.0
        fst = f.start_dt + timedelta(seconds=f.shift or 0.0)
        return Loc(f.start + v * sc, fst + timedelta(seconds=v * sc), fst, f,
                   f.start_dt + timedelta(seconds=v), f.start_dt, v)
    if kind == "gps":
        t = datetime.fromisoformat(h["t"])
        raw = (t - src.rec_start).total_seconds()
        return Loc(src.map_raw(raw), t, t)
    return None


def mark_for(rec, key, t: float):
    """Marque de la source `key` à l'instant t (s, position actuelle), ou None (pas de données)."""
    kind, src = source(rec, key)
    if src is None:
        return None
    if kind == "group":
        s = int(round(t * src.fs))
        for seg in src.segments:
            if seg.start_sample <= s < seg.start_sample + seg.n_samples:
                return {"file": _base(seg.path), "i": s - seg.start_sample}
        return None
    if kind == "camera":
        for f in src.files:
            if f.start <= t <= f.start + f.span:
                return {"file": _base(f.path), "v": (t - f.start) / (f.scale or 1.0)}
        return None
    if kind == "gps":
        if not len(src.t) or t < src.t[0] or t > src.t[-1]:
            return None
        i = int(np.clip(np.searchsorted(src.t, t), 1, len(src.t) - 1))   # point GPS le plus proche
        i = i - 1 if abs(src.t[i - 1] - t) <= abs(src.t[i] - t) else i
        return {"t": src.original_datetime(i).isoformat()}
    return None


# ---------------------------------------------------------------------------- recalage
@dataclass
class Move:
    """Recalage demandé pour une source."""
    key: str
    mode: str = "group"           # group | file
    drift: bool = False
    gaps: bool = True             # dérive : intervalles entre fichiers corrigés aussi


@dataclass
class Action:
    key: str
    kind: str                     # group | camera | gps
    mode: str
    fit: Fit | None = None        # mode groupe
    files: list = field(default_factory=list)   # mode fichier : [(fichier, décalage, échelle)]
    residuals: dict = field(default_factory=dict)   # {n° de repère: résidu (s)}
    text: str = ""
    linked_from: str = ""         # recalé parce que lié à cette source
    # aperçu : position recalée (s) d'une marque (Loc) de la source, d'après ce recalage
    model: object = None
    points: list = field(default_factory=list)   # [(n° de repère, clé de la source, Loc, t_ref (s))]


def _wall(rec, t):
    return rec.start + timedelta(seconds=float(t))


def plan(rec, markers, ref: str, moves, linked: bool = True):
    """Recalages des sources `moves` sur la source de référence `ref` (qui ne bouge pas).
    markers : [{"marks": {clé: marque}}]. Renvoie (actions, erreurs)."""
    actions, errors = [], []
    ref_kind, ref_src = source(rec, ref)
    if ref_src is None:
        return [], ["référence introuvable"]
    done = set()
    for mv in moves:
        if mv.key == ref or mv.key in done:
            continue
        kind, src = source(rec, mv.key)
        if src is None:
            continue
        # groupes liés (même enregistreur, même horloge) : recalés EN COMMUN, avec les repères de
        # chacun ; en mode fichier par fichier, chacun garde ses fichiers
        keys = [mv.key]
        if linked and kind == "group" and getattr(src, "link", "") and mv.mode == "group":
            keys += [key_of("group", g.name) for g in linked_groups(rec, src) if key_of("group", g.name) != ref]
        pts, pkeys = [], {}
        for n, m in enumerate(markers, 1):
            if m.get("off"):                  # repère exclu du calcul (montré dans l'aperçu)
                continue
            marks = m.get("marks", {})
            if ref not in marks:
                continue
            b = locate(rec, ref, marks[ref])
            for k in keys:
                if k in marks and b is not None:
                    a = locate(rec, k, marks[k])
                    if a is not None:
                        pts.append((n, a, _wall(rec, b.t_now)))
                        pkeys[n] = k
                        break                 # un point par repère (même événement)
        done.update(keys)
        if not pts:
            errors.append(f"{mv.key.partition(':')[2]} : {_tr('aucun repère commun avec la référence')}")
            continue
        try:
            act = _plan_one(rec, kind, src, mv, pts)
        except ValueError as e:
            errors.append(f"{mv.key.partition(':')[2]} : {e}")
            continue
        act.points = [(n, pkeys.get(n, mv.key), loc, (r - rec.start).total_seconds()) for n, loc, r in pts]
        actions.append(act)
        if linked and kind == "group" and getattr(src, "link", ""):
            for g in rec.groups:
                k = key_of("group", g.name)
                if g is src or g.link != src.link or (mv.mode != "group" and any(x.key == k for x in moves)):
                    continue
                if k == ref:
                    errors.append(f"{g.name} : {_tr('lié à')} {src.name}, {_tr('mais c’est la référence (non déplacé)')}")
                    continue
                la = _linked_action(rec, act, src, g)
                if la is not None:
                    actions.append(la)
    for a in actions:                    # le premier groupe porte le scorage : pas de dérive
        if a.kind == "group" and rec.groups and a.key == key_of("group", rec.groups[0].name) and a.fit \
                and a.fit.scale != 1.0:
            errors.append(f"{rec.groups[0].name} : "
                          + _tr("groupe de référence du scorage, décalage seul (une dérive décalerait les époques)"))
            actions = [x for x in actions if x is not a]
    return actions, errors


def _plan_one(rec, kind, src, mv, pts):
    name = src.name
    if mv.mode == "file" and kind in ("group", "camera"):
        files, res, per_file = [], {}, {}
        by = {}
        for n, loc, r in pts:
            by.setdefault(id(loc.file), []).append((n, loc, r))
        lines = []
        for items in by.values():
            f = items[0][1].file
            # vidéo à fichier timer : la dérive corrige l'horloge qui a écrit le timer (heures du timer
            # étirées) ; la régularité image par image reste celle du timer
            if kind == "camera" and mv.drift and len(items) >= 2 and np.ptp([it[1].v for it in items]) > 1.0:
                v = np.array([it[1].v for it in items])
                y = np.array([(it[2] - rec.start).total_seconds() for it in items])
                sc, start = np.polyfit(v, y, 1)
                orig = f.start - src.shift - f.shift
                files.append((f, float(start - orig - src.shift), float(sc)))
                for (n, _l, _r), rr in zip(items, y - (start + v * sc)):
                    res[n] = float(rr)
                per_file[id(f)] = (lambda loc, start=float(start), sc=float(sc): start + loc.v * sc)
                lines.append(f"{_base(f.path)} : {start - f.start:+.3f} s, ×{sc:.6f} ({(sc - 1) * 3600:+.2f} s/h)")
                continue
            d = np.array([(it[2] - _wall(rec, it[1].t_now)).total_seconds() for it in items])
            m = float(np.mean(d))
            if kind == "group":
                k = src.scale if (src.scale != 1.0 and src.scale_gaps) else 1.0    # décalage dans la partie étirée
                files.append((f, (f.shift or 0.0) + m / k, None))
            else:
                files.append((f, (f.shift or 0.0) + m, f.scale or 1.0))
            for (n, _l, _r), rr in zip(items, d - m):
                res[n] = float(rr)
            per_file[id(f)] = (lambda loc, m=m: loc.t_now + m)
            lines.append(f"{_base(f.path)} : {m:+.3f} s")

        def model(loc):                 # fichier sans repère : ne bouge pas
            fn = per_file.get(id(loc.file))
            return loc.t_now if fn is None else fn(loc)
        return Action(mv.key, kind, "file", files=files, residuals=res, text=f"{name} — " + " ; ".join(lines),
                      model=model)
    pure = kind == "camera" and mv.drift
    if pure:
        p = [(loc.pure_orig, loc.pure_start, r) for _n, loc, r in pts]
    else:
        p = [(loc.t_orig, loc.file_start, r) for _n, loc, r in pts]
    ft = fit(p, mv.drift, mv.gaps)

    def model(loc):
        o, st = (loc.pure_orig, loc.pure_start) if pure else (loc.t_orig, loc.file_start)
        return (corrected(o, ft.shift, ft.scale, ft.anchor, ft.scale_gaps, st) - rec.start).total_seconds()
    res = {n: r for (n, _l, _r), r in zip(pts, ft.residuals)}
    txt = f"{name} : {tr_offset(ft)}"
    if mv.drift and not ft.drift:
        txt += " (" + _tr("dérive : 2 repères éloignés nécessaires") + ")"
    return Action(mv.key, kind, "group", fit=ft, residuals=res, text=txt, model=model)


def spans(rec, key) -> list:
    """Intervalles (s, position actuelle) couverts par les données de la source."""
    kind, src = source(rec, key)
    if src is None:
        return []
    if kind == "group":
        return [(s.start_sample / src.fs, (s.start_sample + s.n_samples - 1) / src.fs) for s in src.segments]
    if kind == "camera":
        return [(f.start, f.start + f.span) for f in src.files if f.span]
    return [src.span] if len(src.t) else []


def correction_curve(rec, key, model, n: int = 400):
    """Aperçu d'un recalage : (t, correction) en s, t = position actuelle dans la source,
    correction = position recalée − position actuelle ; NaN entre deux fichiers."""
    sp = spans(rec, key)
    total = sum(b - a for a, b in sp) or 1.0
    ts, cs = [], []
    for a, b in sp:
        for t in np.linspace(a, b, max(2, int(n * (b - a) / total))):
            loc = locate(rec, key, mark_for(rec, key, float(t)))
            if loc is not None:
                ts.append(loc.t_now)
                cs.append(model(loc) - loc.t_now)
        ts.append(np.nan)
        cs.append(np.nan)
    return np.array(ts, float), np.array(cs, float)


def tr_offset(ft: Fit) -> str:
    t = f"{_tr('décalage')} {ft.shift:+.3f} s"
    if ft.drift:
        t += f", {_tr('dérive')} {ft.drift_s_per_h:+.3f} s/h (×{ft.scale:.7f})"
    return t


def _linked_action(rec, act, src, g):
    if act.mode == "group":
        return Action(key_of("group", g.name), "group", "group", fit=act.fit, linked_from=src.name,
                      text=f"{g.name} : {_tr('comme')} {src.name} ({_tr('lié')})", model=act.model)
    files = []
    for f, sh, _sc in act.files:                         # mêmes heures d'origine : même décalage
        for s in g.segments:
            if s.tstart is not None and f.tstart is not None and abs((s.tstart - f.tstart).total_seconds()) < 1.0:
                files.append((s, sh - (f.shift or 0.0) + (s.shift or 0.0), None))
    if not files:
        return None
    return Action(key_of("group", g.name), "group", "file", files=files, linked_from=src.name,
                  text=f"{g.name} : {_tr('fichiers comme')} {src.name} ({_tr('lié')})")


def apply(rec, actions):
    """Applique les recalages EN MÉMOIRE (paramètres seulement). Groupes d'acquisition et GPS :
    enregistrer le .exp puis le rouvrir pour replacer les fichiers."""
    from ..io.exp import calibrate_video_file, set_time_shift
    for a in actions:
        kind, src = source(rec, a.key)
        if src is None:
            continue
        if a.mode == "file":
            for f, sh, sc in a.files:
                if kind == "camera":
                    calibrate_video_file(rec, src, f, sh, sc)
                else:
                    set_time_shift(rec, src, sh, f)
            continue
        ft = a.fit
        if kind == "group":
            set_time_shift(rec, src, ft.shift)          # le scorage suit le premier groupe
            src.scale, src.anchor, src.scale_gaps = ft.scale, ft.anchor, ft.scale_gaps
        elif kind == "camera":
            if ft.drift:                                # chaque fichier : début et cadence
                for f in src.files:
                    if f.start_dt is None:
                        continue
                    st = corrected(f.start_dt, ft.shift, ft.scale, ft.anchor, ft.scale_gaps, f.start_dt)
                    calibrate_video_file(rec, src, f, (st - f.start_dt).total_seconds() - src.shift, ft.scale)
            else:                                       # t_orig sans le recalage de la caméra : absolu
                set_time_shift(rec, src, ft.shift)
        elif kind == "gps":
            src.shift, src.scale, src.anchor = ft.shift, ft.scale, ft.anchor
            src.apply_timing()


# ---------------------------------------------------------------------------- annuler / origine
def snapshot(rec) -> dict:
    return {
        "groups": {g.name: (g.shift, g.scale, g.anchor, g.scale_gaps, {_base(s.path): s.shift for s in g.segments})
                   for g in rec.groups},
        "cameras": {c.name: (c.shift, {_base(f.path): (f.shift, f.scale) for f in c.files})
                    for c in getattr(rec, "videos", [])},
        "gps": {g.name: (g.shift, g.scale, g.anchor) for g in getattr(rec, "gps", [])},
    }


def restore(rec, snap) -> None:
    from ..io.exp import calibrate_video_file, set_time_shift
    for g in rec.groups:
        if g.name in snap["groups"]:
            sh, sc, an, gp, files = snap["groups"][g.name]
            set_time_shift(rec, g, sh)
            g.scale, g.anchor, g.scale_gaps = sc, an, gp
            for s in g.segments:
                if _base(s.path) in files:
                    s.shift = files[_base(s.path)]
    for c in getattr(rec, "videos", []):
        if c.name in snap["cameras"]:
            sh, files = snap["cameras"][c.name]
            set_time_shift(rec, c, sh)
            for f in c.files:
                if _base(f.path) in files:
                    calibrate_video_file(rec, c, f, *files[_base(f.path)])
    for g in getattr(rec, "gps", []):
        if g.name in snap["gps"]:
            g.shift, g.scale, g.anchor = snap["gps"][g.name]
            g.apply_timing()


def _dt_json(d):
    return None if d is None else d.isoformat()


def _dt_load(s):
    return None if not s else datetime.fromisoformat(s)


def snap_to_json(snap) -> dict:
    """État de recalage -> JSON (historique gardé dans le .pysleep, survit à la relance)."""
    return {
        "groups": {n: [sh, sc, _dt_json(an), gp, files] for n, (sh, sc, an, gp, files) in snap["groups"].items()},
        "cameras": {n: [sh, {f: list(v) for f, v in files.items()}] for n, (sh, files) in snap["cameras"].items()},
        "gps": {n: [sh, sc, _dt_json(an)] for n, (sh, sc, an) in snap["gps"].items()},
    }


def snap_from_json(d) -> dict | None:
    try:
        return {
            "groups": {n: (float(sh), float(sc), _dt_load(an), bool(gp), {f: float(v) for f, v in files.items()})
                       for n, (sh, sc, an, gp, files) in d.get("groups", {}).items()},
            "cameras": {n: (float(sh), {f: (float(a), float(b)) for f, (a, b) in files.items()})
                        for n, (sh, files) in d.get("cameras", {}).items()},
            "gps": {n: (float(sh), float(sc), _dt_load(an)) for n, (sh, sc, an) in d.get("gps", {}).items()},
        }
    except (TypeError, ValueError, AttributeError):
        return None


def reset(rec, key) -> None:
    """Source à sa position d'origine (recalages et dérive annulés ; heures d'origine gardées)."""
    from ..io.exp import reset_time_shifts
    kind, src = source(rec, key)
    if src is None:
        return
    if kind == "gps":
        src.shift, src.scale, src.anchor = 0.0, 1.0, None
        src.apply_timing()
        return
    reset_time_shifts(rec, src)
    if kind == "group":
        src.scale, src.anchor, src.scale_gaps = 1.0, None, True


def touches_groups(actions_or_keys) -> bool:
    keys = [getattr(a, "key", a) for a in actions_or_keys]
    return any(k.startswith(("group:", "gps:")) for k in keys)


def linked_groups(rec, g) -> list:
    return [x for x in rec.groups if x is not g and g.link and x.link == g.link]


def set_link(rec, a, b, on: bool) -> None:
    """Lie (ou délie) deux groupes d'acquisition : les groupes liés sont recalés ensemble."""
    if on:
        tag = a.link or b.link or f"L{abs(hash((a.name, b.name))) % 100000}"
        old = {x for x in (a.link, b.link) if x}
        for g in rec.groups:
            if g is a or g is b or (g.link and g.link in old):
                g.link = tag
    else:
        b.link = ""
        rest = [g for g in rec.groups if g.link and g.link == a.link]
        if len(rest) < 2:
            for g in rest:
                g.link = ""


def upgrade_markers(data) -> list:
    """Repères enregistrés -> [{"marks": {...}}] ; anciennes paires vidéo ↔ signaux converties."""
    out = []
    for p in data or []:
        if not isinstance(p, dict):
            continue
        if "marks" in p:
            out.append({"marks": dict(p["marks"])} | ({"off": True} if p.get("off") else {}))
            continue
        marks = {}
        if p.get("video"):
            v = p["video"]
            marks[key_of("camera", v["cam"])] = {"file": v["file"], "v": v["v"]}
        if p.get("signal"):
            s = p["signal"]
            marks[key_of("group", s["group"])] = {"file": s["file"], "i": s["i"]}
        if marks:
            out.append({"marks": marks})
    return out


__all__ = ["Action", "Fit", "Loc", "Move", "all_sources", "apply", "corrected", "correction_curve", "fit", "fit_files", "key_of",
           "linked_groups", "locate", "mark_for", "plan", "reset", "restore", "set_link", "snap_from_json",
           "snap_to_json", "snapshot", "source", "spans",
           "upgrade_markers"]
