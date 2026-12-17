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

Liens (SyncLink), deux sortes :
  * groupes d'acquisition entre eux (« L… ») : même enregistreur, même HORLOGE, donc mêmes
    paramètres de recalage ;
  * dès qu'une caméra ou une trace GPS est dans le lien (« rel:… ») : les sources gardent leur POSITION RELATIVE
    actuelle ; chacune reçoit la même correction (nouvelle − ancienne position) au même instant.
    Ex. voies calculées sur une vidéo déjà recalée : heures d'origine différentes, même mouvement.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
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
    file: object = None           # Segment / VideoFile / GpsTrack (un seul fichier)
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
        return Loc(src.map_raw(raw), t, t, src)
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
    scale: float | None = None    # groupe en mode fichier, lien relatif : échelle de tous ses fichiers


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
    missing = {}                              # {clé: message} : sans repère commun avec la référence
    for mv in moves:
        if mv.key == ref or mv.key in done:
            continue
        kind, src = source(rec, mv.key)
        if src is None:
            continue
        # groupes liés (même enregistreur, même horloge) : recalés EN COMMUN, avec les repères de
        # chacun ; en mode fichier par fichier, chacun garde ses fichiers
        mates = linked_keys(rec, mv.key) if linked else []
        rel = is_relative(src)
        keys = [mv.key] + ([k for k in mates if k != ref] if mv.mode == "group" else [])
        pts, pkeys = [], {}
        for n, m in enumerate(markers, 1):
            if m.get("off"):                  # repère exclu du calcul (montré dans l'aperçu)
                continue
            marks = m.get("marks", {})
            if ref not in marks:
                continue
            b = locate(rec, ref, marks[ref])
            k, a = mark_in(rec, mv.key, keys, marks) if b is not None else (None, None)
            if a is not None:                 # un point par repère (même événement)
                pts.append((n, a, _wall(rec, b.t_now)))
                pkeys[n] = k
        if not pts:
            done.add(mv.key)                  # une source liée, elle, a peut-être des repères
            missing[mv.key] = f"{mv.key.partition(':')[2]} : {_tr('aucun repère commun avec la référence')}"
            continue
        done.update(keys)
        try:
            act = _plan_one(rec, kind, src, mv, pts)
        except ValueError as e:
            errors.append(f"{mv.key.partition(':')[2]} : {e}")
            continue
        act.points = [(n, pkeys.get(n, mv.key), loc, (r - rec.start).total_seconds()) for n, loc, r in pts]
        actions.append(act)
        if rel:                               # caméras et groupes liés : même correction au même instant
            if ref in mates:
                errors.append(f"{ref_src.name} : {_tr('lié à')} {src.name}, "
                              f"{_tr('mais c’est la référence (non déplacé)')}")
            taken = {a.key for a in actions} | {ref}
            if mv.mode != "group":            # fichier par fichier : une source marquée garde son propre calcul
                taken |= {x.key for x in moves}
            before = _positions(rec, mv.key)
            after = _moved(rec, mv.key, act.model, before)
            new = _follow(rec, mv.key, [k for k in mates if k not in taken], before, after, mv.mode != "group")
            actions += new
            done.update(a.key for a in new)
        elif linked and kind == "group" and getattr(src, "link", ""):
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
    errors = [m for k, m in missing.items() if all(a.key != k for a in actions)] + errors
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
    if pure and not ft.drift:            # pas assez de repères : simple décalage, recalage propre des fichiers gardé
        pure = False
        ft = fit([(loc.t_orig, loc.file_start, r) for _n, loc, r in pts], False, mv.gaps)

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
    enregistrer le .exp puis le rouvrir pour replacer les fichiers. Les pistes de scorage liées à
    une source la suivent, dérive comprise (scoring/follow.py)."""
    from ..scoring.follow import scoring_follows
    with scoring_follows(rec):
        _apply(rec, actions)


def _apply(rec, actions):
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
            if a.scale is not None and kind == "group":     # chaque fichier s'étire depuis son début
                src.scale, src.anchor, src.scale_gaps = a.scale, None, True
                if a.scale != 1.0:
                    src.scale_gaps = False
            continue
        ft = a.fit
        if kind == "group":
            set_time_shift(rec, src, ft.shift)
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
        "rates": {g.name: getattr(g, "fs_nominal", g.fs) for g in rec.groups},
    }


def restore(rec, snap, tracks=None) -> None:
    """tracks : copie des pistes gardée lors du changement que l'on annule (follow.saved)."""
    from ..scoring.follow import scoring_follows
    with scoring_follows(rec, tracks):
        _restore(rec, snap)


def _restore(rec, snap):
    from ..io.exp import calibrate_video_file, set_time_shift
    for g in rec.groups:
        _set_fs(g, snap.get("rates", {}).get(g.name))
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
        "rates": dict(snap.get("rates", {})),
    }


def snap_from_json(d) -> dict | None:
    try:
        return {
            "groups": {n: (float(sh), float(sc), _dt_load(an), bool(gp), {f: float(v) for f, v in files.items()})
                       for n, (sh, sc, an, gp, files) in d.get("groups", {}).items()},
            "cameras": {n: (float(sh), {f: (float(a), float(b)) for f, (a, b) in files.items()})
                        for n, (sh, files) in d.get("cameras", {}).items()},
            "gps": {n: (float(sh), float(sc), _dt_load(an)) for n, (sh, sc, an) in d.get("gps", {}).items()},
            "rates": {n: float(v) for n, v in d.get("rates", {}).items()},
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
        from ..scoring.follow import scoring_follows
        with scoring_follows(rec):
            src.shift, src.scale, src.anchor = 0.0, 1.0, None
            src.apply_timing()
        return
    from ..scoring.follow import scoring_follows
    with scoring_follows(rec):
        reset_time_shifts(rec, src)
        if kind == "group":
            src.scale, src.anchor, src.scale_gaps = 1.0, None, True


# ---------------------------------------------------------------------------- fréquence d'acquisition
def _timed(g) -> bool:
    """Groupe à fichiers de temps : sa fréquence n'est que celle de la grille de lecture."""
    return any(getattr(s, "time_path", "") for s in g.segments)


def _set_fs(g, fs):
    old = getattr(g, "fs_nominal", g.fs)
    if not fs or fs <= 0 or fs == old:
        return
    for s in g.segments:
        if getattr(s, "time_path", ""):                     # même durée, autre grille (relue à l'ouverture)
            s.n_samples = int(round(s.n_samples * fs / old))
    g.fs_nominal = float(fs)
    g.fs = g.fs_nominal / (getattr(g, "scale", 1.0) or 1.0)


def linked_rates(rec, rates: dict) -> dict:
    """`rates` + les groupes liés (même horloge), dans le même rapport. Une fréquence donnée n'est jamais
    remplacée ; groupe à fichiers de temps ou rapports contradictoires dans le lien : laissé tel quel."""
    out = dict(rates)
    for g in rec.groups:
        if g.name in rates or _timed(g):
            continue
        r = [rates[x.name] / getattr(x, "fs_nominal", x.fs) for x in linked_groups(rec, g)
             if x.name in rates and not _timed(x)]
        if r and max(r) - min(r) <= 1e-9 * max(r):
            out[g.name] = float(getattr(g, "fs_nominal", g.fs) * r[0])
    return out


def _pivot(rec, g, rates):
    """Instant (s) qui ne bouge pas quand les intervalles sont corrigés : le premier début de fichier des
    groupes liés corrigés dans le même rapport (même horloge), donc commun à eux tous."""
    def ratio(x):
        return rates[x.name] / getattr(x, "fs_nominal", x.fs)
    same = [g] + [x for x in linked_groups(rec, g)
                  if x.name in rates and not _timed(x) and abs(ratio(x) / ratio(g) - 1.0) < 1e-7]
    return min((p.start for x in same for p in _positions(rec, key_of("group", x.name))), default=0.0)


def _set_rates(rec, rates, gaps):
    pivots = {g.name: _pivot(rec, g, rates) for g in rec.groups if gaps and rates.get(g.name)}
    for g in rec.groups:
        fs = rates.get(g.name)
        old = getattr(g, "fs_nominal", g.fs)
        if not fs or fs <= 0 or fs == old:
            continue
        pos = sorted(_positions(rec, key_of("group", g.name)), key=lambda p: p.start)
        if gaps and pos and not _timed(g):
            # débuts de fichiers dans le même rapport depuis le premier ; décalages (TStart gardé)
            k = (getattr(g, "scale", 1.0) or 1.0) if getattr(g, "scale_gaps", True) else 1.0
            for p in pos:
                if p.start > pivots[g.name]:
                    p.file.shift = (p.file.shift or 0.0) + (p.start - pivots[g.name]) * (old / fs - 1.0) / k
        _set_fs(g, fs)


def set_rates(rec, rates: dict, gaps: bool = False) -> None:
    """Corrige EN MÉMOIRE la fréquence d'acquisition écrite dans le .exp : {nom du groupe: Hz}.
    gaps : False = la fréquence écrite était fausse, les heures de début des fichiers sont justes ;
    True = l'horloge de l'enregistreur dérivait, les débuts sont corrigés dans le même rapport.
    Le scorage lié à ces groupes suit. Enregistrer le .exp puis le rouvrir."""
    from ..scoring.follow import scoring_follows
    with scoring_follows(rec):
        _set_rates(rec, rates, gaps)


@dataclass
class RateEffect:
    """Effet d'un changement de fréquence sur un groupe (rien n'est modifié)."""
    old: float
    new: float
    end: float = 0.0              # s : déplacement de la fin du dernier fichier
    in_file: float = 0.0          # s : déplacement de la fin du plus long fichier par rapport à son début
    overlap: float = 0.0          # s : recouvrement de fichiers AJOUTÉ par le changement
    timed: bool = False           # fichier de temps : seule la grille de lecture change


def rate_effect(rec, g, fs: float, gaps: bool, rates: dict | None = None) -> RateEffect:
    """rates : toutes les fréquences changées ensemble (groupes liés : même instant fixe)."""
    old = getattr(g, "fs_nominal", g.fs)
    out = RateEffect(old, fs, timed=_timed(g))
    pos = sorted(_positions(rec, key_of("group", g.name)), key=lambda p: p.start)
    if out.timed or not pos:
        return out
    r = old / fs
    p0 = _pivot(rec, g, rates or {g.name: fs})
    new = [(p0 + (p.start - p0) * r if gaps else p.start, (p.end - p.start) * r) for p in pos]

    def over(x):
        return sum(max(0.0, a + d - b) for (a, d), (b, _d) in zip(x, x[1:]))
    out.end = new[-1][0] + new[-1][1] - pos[-1].end
    out.in_file = max((p.end - p.start for p in pos), default=0.0) * (r - 1.0)
    out.overlap = over(new) - over([(p.start, p.end - p.start) for p in pos])
    return out


# ---------------------------------------------------------------------------- heures de début
def _overlap(pos) -> float:
    """Recouvrement total (s) entre les fichiers d'une même source."""
    tot, end = 0.0, None
    for a, b in sorted((p.start, p.end) for p in pos):
        if end is not None and a < end:
            tot += min(b, end) - a
        end = b if end is None else max(end, b)
    return tot


def moved_positions(before, d: float, files: dict) -> list:
    """Places des fichiers `before` (_positions) : tous déplacés de d (s), sauf ceux de
    files = {id(fichier): son propre déplacement (s)}."""
    return [replace(p, start=p.start + files.get(id(p.file), d)) for p in before]


def plan_starts(rec, moves: dict, linked: bool = True) -> list:
    """Recalages qui changent l'heure de début de sources ou de fichiers (rien n'est modifié ; TStart
    reste dans le .exp). moves : {clé: (déplacement de la source (s), {id(fichier): déplacement total de ce
    fichier (s)})}. linked : les sources liées qui ne sont pas dans `moves` reçoivent la même correction."""
    out, taken = [], set(moves)
    for key, (d, files) in moves.items():
        kind, src = source(rec, key)
        before = _positions(rec, key)
        if src is None or not before:
            continue
        acts = []
        if abs(d) > 1e-9:
            acts.append(Action(key, kind, "group", text=f"{src.name} : {d:+.3f} s", fit=Fit(
                src.shift + d, getattr(src, "scale", 1.0), getattr(src, "anchor", None),
                getattr(src, "scale_gaps", True))))
        own = [(p.file, files[id(p.file)] - d) for p in before if abs(files.get(id(p.file), d) - d) > 1e-9]
        if own and kind != "gps":
            # décalage d'un fichier de groupe : compté dans la partie étirée si la dérive part d'une ancre
            k = src.scale if kind == "group" and src.scale_gaps and src.anchor is not None else 1.0
            acts.append(Action(key, kind, "file", text=f"{src.name} : " + ", ".join(
                f"{_base(f.path)} {x + d:+.3f} s" for f, x in own), files=[
                (f, (f.shift or 0.0) + x / k, (f.scale or 1.0) if kind == "camera" else None) for f, x in own]))
        out += acts
        if linked and acts:
            new = _follow(rec, key, [k for k in linked_keys(rec, key) if k not in taken], before,
                          moved_positions(before, d, files), per_file=abs(d) <= 1e-9)
            taken |= {a.key for a in new}
            out += new
    return out


def touches_groups(actions_or_keys, rec=None) -> bool:
    """Ces recalages demandent de rouvrir l'enregistrement (signaux ou GPS ; avec rec : aussi une
    caméra suivie par une piste de scorage)."""
    keys = [getattr(a, "key", a) for a in actions_or_keys]
    if any(k.startswith(("group:", "gps:")) for k in keys):
        return True
    return rec is not None and any(getattr(t, "link", "") in keys for t in rec.tracks)


# ---------------------------------------------------------------------------- liens
RELATIVE = "rel:"                # préfixe d'un lien qui garde les positions relatives (avec caméra ou GPS)


def linkable(rec) -> list:
    """Sources que l'on peut lier : groupes d'acquisition, caméras, traces GPS."""
    return list(rec.groups) + list(getattr(rec, "videos", [])) + list(getattr(rec, "gps", []))


def is_relative(src) -> bool:
    return getattr(src, "link", "").startswith(RELATIVE)


def linked_groups(rec, g) -> list:
    return [x for x in rec.groups if x is not g and getattr(g, "link", "") and x.link == g.link]


def linked_sources(rec, src) -> list:
    """Sources liées à `src` (sans lui)."""
    tag = getattr(src, "link", "")
    return [x for x in linkable(rec) if x is not src and tag and getattr(x, "link", "") == tag]


def source_key(rec, src) -> str:
    kind = "group" if any(src is g for g in rec.groups) else \
        "gps" if any(src is g for g in getattr(rec, "gps", [])) else "camera"
    return key_of(kind, src.name)


def linked_keys(rec, key) -> list[str]:
    src = source(rec, key)[1]
    return [] if src is None else [source_key(rec, x) for x in linked_sources(rec, src)]


def equivalent(rec, key, loc) -> Loc | None:
    """Position dans la source `key` de l'instant (position actuelle) de `loc`, marque d'une AUTRE
    source liée en position relative ; None : `key` n'a pas de données à cet instant."""
    out = locate(rec, key, mark_for(rec, key, loc.t_now))
    if out is None:
        return None
    d = loc.t_now - out.t_now                  # arrondi à l'échantillon du groupe
    dt = timedelta(seconds=d)
    v = d / (getattr(out.file, "scale", 1.0) or 1.0)
    return replace(out, t_now=loc.t_now, t_orig=out.t_orig + dt, v=out.v + v,
                   pure_orig=None if out.pure_orig is None else out.pure_orig + timedelta(seconds=v))


def mark_in(rec, key, keys, marks):
    """(clé, Loc) de la marque d'un repère utilisable pour la source `key` : la sienne, sinon celle
    d'une source liée (`keys`), ramenée à `key` si le lien est relatif ; (None, None) sinon."""
    rel = is_relative(source(rec, key)[1])
    for k in keys:
        loc = locate(rec, k, marks[k]) if k in marks else None
        if loc is not None and rel and k != key:
            loc = equivalent(rec, key, loc)
        if loc is not None:
            return k, loc
    return None, None


@dataclass
class _Pos:
    """Place d'un fichier sur la ligne de temps : t = start + rate × (temps dans le fichier)."""
    file: object
    start: float                  # s
    rate: float
    dur: float                    # s, dans le fichier

    @property
    def end(self) -> float:
        return self.start + self.rate * self.dur


def _positions(rec, key) -> list:
    """Fichiers de la source à leur place d'après les PARAMÈTRES (exacte, sans l'arrondi à
    l'échantillon du chargement ; juste aussi après une modification pas encore rechargée)."""
    kind, src = source(rec, key)
    out = []
    if kind == "camera" and src is not None:
        out = [_Pos(f, f.start, f.scale or 1.0, max(f.duration, 0.0)) for f in src.files if f.start_dt is not None]
    elif kind == "group" and src is not None:
        for s in src.segments:
            if s.tstart is not None:
                o = s.tstart + timedelta(seconds=s.shift or 0.0)
                t = corrected(o, src.shift, src.scale, src.anchor, src.scale_gaps, o)
                out.append(_Pos(s, (t - rec.start).total_seconds(), src.scale,
                                s.n_samples / (getattr(src, "fs_nominal", src.fs) or 1.0)))
    elif kind == "gps" and src is not None and len(src.t_raw):
        a, b = float(src.t_raw[0]), float(src.t_raw[-1])
        out.append(_Pos(src, float(src.map_raw(a)), src.scale, b - a))
    return out


def _moved(rec, key, model, before) -> list:
    """Places des fichiers d'après l'aperçu `model` d'un recalage (affine dans chaque fichier)."""
    kind, src = source(rec, key)
    out = []
    for p in before:
        x = max(p.dur, 3600.0)                 # affine : deux points éloignés, pente précise
        name = _base(p.file.path)
        if kind == "camera":
            marks = ({"file": name, "v": 0.0}, {"file": name, "v": x})
        elif kind == "gps":
            o = src.original_datetime(0)
            marks = ({"t": o.isoformat()}, {"t": (o + timedelta(seconds=x)).isoformat()})
        else:
            fs = getattr(src, "fs_nominal", src.fs)
            x = round(x * fs) / fs
            marks = ({"file": name, "i": 0}, {"file": name, "i": round(x * fs)})
        ts = [model(replace(locate(rec, key, m), t_now=p.start + p.rate * v)) for m, v in zip(marks, (0.0, x))]
        out.append(_Pos(p.file, ts[0], (ts[1] - ts[0]) / x, p.dur))
    return out


def _follow(rec, lead, keys, before, after, per_file=False) -> list:
    """Actions donnant aux sources `keys` la correction before -> after des fichiers de `lead`.
    Chaque fichier suit celui de `lead` qui le recouvre le plus ; aucun : le plus proche, ou
    aucun mouvement si la correction est propre à chaque fichier (per_file)."""
    name = lead.partition(":")[2]
    maps = []                                  # (début, fin, a, b) : t -> a + b × (t − début)
    for p, q in zip(before, after):
        b = q.rate / p.rate
        maps.append((p.start, p.end, q.start, 1.0 if abs(b - 1.0) < 2e-9 else b))
    if not maps:
        return []

    def at(m, t):
        return m[2] + m[3] * (t - m[0])

    def overlap(m, p):
        return min(m[1], p.end) - max(m[0], p.start)          # négatif : distance

    out = []
    for key in keys:
        kind, src = source(rec, key)
        pos = _positions(rec, key)
        if not pos:
            continue
        new, spread, by_file = [], 0.0, {}
        for p in pos:
            m = max(maps, key=lambda m: overlap(m, p))
            if per_file and overlap(m, p) <= 0:
                m = (p.start, p.end, p.start, 1.0)
            new.append(_Pos(p.file, at(m, p.start), p.rate * m[3], p.dur))
            by_file[id(p.file)] = m
            for o in maps:                     # fichier à cheval sur plusieurs : une seule correction possible
                if overlap(o, p) > 0:
                    for t in (max(o[0], p.start), min(o[1], p.end)):
                        spread = max(spread, abs(at(o, t) - at(m, t)))
        shifts = [q.start - p.start for p, q in zip(pos, new)]
        scales = [q.rate / p.rate for p, q in zip(pos, new)]
        if max(map(abs, shifts)) < 1e-6 and all(s == 1.0 for s in scales):
            continue

        def model(loc, by_file=by_file):
            m = by_file.get(id(loc.file)) or max(maps, key=lambda m: min(m[1] - loc.t_now, loc.t_now - m[0]))
            return at(m, loc.t_now)
        same = max(shifts) - min(shifts) < 1e-5 and all(s == 1.0 for s in scales)
        act = Action(key, kind, "group", linked_from=name, model=model)
        if same:
            old = getattr(src, "scale", 1.0)
            act.fit = Fit(src.shift + float(np.mean(shifts)), old, getattr(src, "anchor", None),
                          getattr(src, "scale_gaps", True), drift=False)
            what = f"{np.mean(shifts):+.3f} s"
        elif kind == "gps":                    # un seul fichier : étiré depuis son premier point
            act.fit = Fit(new[0].start - float(src.t_raw[0]), new[0].rate, src.original_datetime(0), drift=True)
            what = f"{shifts[0]:+.3f} s, ×{scales[0]:.7f}"
        elif kind == "camera":
            act.mode = "file"
            act.files = [(p.file, p.file.shift + d, (p.file.scale or 1.0) * s) for p, d, s in zip(pos, shifts, scales)]
            what = f"{min(shifts):+.3f} … {max(shifts):+.3f} s"
        else:                                  # groupe : une seule échelle, début de chaque fichier ajusté
            act.mode = "file"
            w = [max(p.dur, 1e-6) for p in pos]
            k = float(np.average(scales, weights=w))
            k = 1.0 if abs(k - 1.0) < 2e-9 else k
            spread = max([spread] + [abs(s - k) * p.rate * p.dur for s, p in zip(scales, pos)])
            act.scale = src.scale * k
            act.files = [(p.file, (rec.start + timedelta(seconds=q.start - src.shift) - p.file.tstart).total_seconds(),
                          None) for p, q in zip(pos, new)]
            what = f"{min(shifts):+.3f} … {max(shifts):+.3f} s"
        act.text = f"{src.name} : {_tr('suit')} {name} ({what})"
        if spread > 0.02:
            act.text += f" — ⚠ {_tr('un fichier couvre plusieurs corrections : écart jusqu’à')} {spread:.2f} s"
        out.append(act)
    return out


def move_with_linked(rec, key, change, per_file=False) -> list[str]:
    """Exécute change() (recalage direct de la source `key` : à la main, retour à l'origine), puis
    donne la même correction aux sources liées en position relative. Renvoie leurs clés."""
    if not is_relative(source(rec, key)[1]):
        change()
        return []
    from ..scoring.follow import scoring_follows
    with scoring_follows(rec):
        return _move_with_linked(rec, key, change, per_file)


def _move_with_linked(rec, key, change, per_file):
    before = _positions(rec, key)
    change()
    after = {id(p.file): p for p in _positions(rec, key)}          # (les fichiers peuvent changer d'ordre)
    acts = _follow(rec, key, linked_keys(rec, key), before, [after[id(p.file)] for p in before], per_file)
    apply(rec, acts)
    return [a.key for a in acts]


def set_link(rec, a, b, on: bool) -> None:
    """Lie (ou délie) deux sources (groupes d'acquisition, caméras, GPS) : elles sont recalées ensemble.
    Avec une caméra ou une trace GPS, le lien est relatif et le reste (voir en tête du module). b : aussi une piste de
    scorage, qui suit alors la source a (une seule à la fois ; a ne la suit pas)."""
    if any(b is t for t in rec.tracks):
        b.link = source_key(rec, a) if on else ""
        return
    if on:
        tag = a.link or b.link or f"L{abs(hash((a.name, b.name))) % 100000}"
        other = [x for x in linkable(rec) if (x is a or x is b) and not any(x is g for g in rec.groups)]
        if (other or is_relative(a) or is_relative(b)) and not tag.startswith(RELATIVE):
            tag = next((x.link for x in (a, b) if is_relative(x)), RELATIVE + tag)
        old = {x for x in (a.link, b.link) if x}
        for g in linkable(rec):
            if g is a or g is b or (g.link and g.link in old):
                g.link = tag
    else:
        b.link = ""
        drop_single_links(rec)


def drop_single_links(rec) -> None:
    """Lien qui n'a plus qu'une source (l'autre déliée ou retirée) : effacé."""
    srcs = linkable(rec)
    tags = [g.link for g in srcs]
    for g in srcs:
        if g.link and tags.count(g.link) < 2:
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


__all__ = ["Action", "Fit", "Loc", "Move", "all_sources", "apply", "corrected", "correction_curve", "drop_single_links", "fit", "fit_files",
           "is_relative", "key_of", "linkable", "linked_groups", "linked_keys", "linked_sources", "locate", "mark_for",
           "mark_in", "move_with_linked", "plan", "rate_effect", "reset", "restore", "set_link", "set_rates", "snap_from_json",
           "snap_to_json", "snapshot", "source", "spans",
           "upgrade_markers"]
