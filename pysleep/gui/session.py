"""Mémorisation de l'affichage par fichier : <nom>.pysleep.json à côté de l'EXP/EDF.

Contenu : disposition des panneaux (dock), géométrie de fenêtre, bandes
(ordre, visibilité, échelle, clip, traces brutes / dérivées / superposées),
gain, clip global, fenêtre de temps et position, curseur. Si le dossier n'est
pas inscriptible, repli dans %LOCALAPPDATA%/PySleep/views/.
"""
from __future__ import annotations

import hashlib
import json
import os

from .display import Lane, Trace

SUFFIX = ".pysleep.json"


def session_path(rec_path: str) -> str:
    return os.path.splitext(rec_path)[0] + SUFFIX


def _fallback(rec_path: str) -> str:
    root = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "PySleep", "views")
    os.makedirs(root, exist_ok=True)
    h = hashlib.sha1(os.path.abspath(rec_path).lower().encode()).hexdigest()[:16]
    return os.path.join(root, f"{os.path.splitext(os.path.basename(rec_path))[0]}_{h}{SUFFIX}")


def load_session(rec_path: str) -> dict:
    for p in (session_path(rec_path), _fallback(rec_path)):
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError):
                pass
    return {}


def save_session(rec_path: str, data: dict) -> str:
    txt = json.dumps(data, indent=1, ensure_ascii=False)
    for p in (session_path(rec_path), _fallback(rec_path)):
        try:
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(txt)
            os.replace(tmp, p)
            return p
        except OSError:
            continue
    return ""


def lanes_to_json(lanes) -> list[dict]:
    return [{"name": l.name, "visible": l.visible, "amp": l.amp, "base": l.base, "gain": l.gain, "clip": l.clip,
             "user": l.user, "mode": l.mode, "height": l.height, "tf": l.tf, "user_named": l.user_named,
             "group": l.group, "cmap": l.cmap, "amp_unit": l.amp_unit, "traces": [{"spec": t.spec, "color": t.color, "user_color": t.user_color}
                                                                 for t in l.traces]}
            for l in lanes]


def lanes_from_json(saved: list[dict], default_lanes: list, factory, hide_rest: bool = False) -> list:
    """Reconstruit les bandes de la session ; les voies brutes absentes de la
    session (nouvelles voies) sont ajoutées à la fin."""
    from ..core.derived import base_spec
    out, used, processed = [], set(), set()
    for s in saved or []:
        traces = []
        for t in s.get("traces", []):
            ch = factory.channel(t["spec"])
            if ch is not None:
                col = t.get("color", "#c0caf5")
                if len(s.get("traces", [])) == 1 and not t.get("user_color"):
                    from .display import spec_color
                    # couleur du groupe d'acquisition d'origine (même filtrée) ; « traitement » si multi-groupes
                    col = spec_color(t["spec"], factory, factory.rec)
                traces.append(Trace(ch, t["spec"], col, bool(t.get("user_color", False))))
        if not traces:
            continue
        lane = Lane(traces, s.get("name") or traces[0].name, bool(s.get("visible", True)),
                    float(s.get("amp", 0) or 0), float(s.get("base", 0) or 0), s.get("clip"),
                    bool(s.get("user", False)))
        lane.gain = float(s.get("gain", 1.0) or 1.0)
        lane.mode = s.get("mode", "line")
        lane.height = float(s.get("height", 1.0) or 1.0)
        lane.tf = s.get("tf")
        lane.user_named = bool(s.get("user_named", False))
        lane.group = s.get("group")
        lane.cmap = s.get("cmap") or "inferno"
        lane.amp_unit = s.get("amp_unit")
        out.append(lane)
        if not lane.user and len(traces) == 1:
            # voie d'origine, filtrée ou non : sa voie brute est déjà affichée (sinon elle
            # serait ajoutée une 2e fois à la réouverture : doublon non supprimable)
            bs = base_spec(traces[0].spec)
            ch0 = factory.channel(bs) if bs.get("op") == "ch" else None
            if ch0 is not None:
                used.add(id(ch0))
                if traces[0].spec["op"] != "ch":
                    processed.add(id(ch0))
    # doublons laissés par les versions précédentes : voie brute d'origine ajoutée
    # en plus de la même voie filtrée -> retirée
    out = [l for l in out if not (not l.user and len(l.traces) == 1 and l.traces[0].spec["op"] == "ch"
                                  and id(l.traces[0].channel) in processed)]
    rest = [l for l in default_lanes if id(l.traces[0].channel) not in used]
    if hide_rest:                                    # layout : seules ses voies sont affichées
        for l in rest:
            l.visible = False
    return out + rest
