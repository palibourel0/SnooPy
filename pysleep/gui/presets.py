"""Préréglages réutilisables : bibliothèques nommées mémorisées dans les réglages
de l'application, exportables / importables en fichiers JSON pour les partager.

  kind = "states"     : jeux d'états de scorage (code, label, touche, couleur)
  kind = "workspaces" : organisations de fenêtres (disposition des panneaux)
La banque de filtres a sa propre liste (filterbank.py) mais s'exporte aussi ici.
"""
from __future__ import annotations

import json
import os

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from .i18n import tr

EXT = {"states": ("PySleep states (*.psstates)", ".psstates"),
       "workspaces": ("PySleep workspace (*.psworkspace)", ".psworkspace"),
       "filters": ("PySleep filter bank (*.psfilters)", ".psfilters")}


def _s():
    return QSettings("PySleep", "PySleep")


def library(kind) -> dict:
    try:
        d = json.loads(_s().value(f"presets/{kind}", "{}"))
        return d if isinstance(d, dict) else {}
    except (ValueError, TypeError):
        return {}


def set_library(kind, lib: dict):
    _s().setValue(f"presets/{kind}", json.dumps(lib))


def save_preset(kind, name, data):
    lib = library(kind)
    lib[name] = data
    set_library(kind, lib)


def delete_preset(kind, name):
    lib = library(kind)
    lib.pop(name, None)
    set_library(kind, lib)


def ask_name(parent, title, default=""):
    name, ok = QInputDialog.getText(parent, title, tr("Nom du préréglage :"), text=default)
    return name.strip() if ok and name.strip() else None


def current_rec_dir(fallback: str = "") -> str:
    """Dossier du .exp ouvert (dossier proposé pour tout export) ; sinon `fallback`."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    for w in (app.topLevelWidgets() if app else []):
        rec = getattr(getattr(w, "ctx", None), "rec", None)
        if rec is not None and getattr(rec, "path", "") and w.isVisible():
            return os.path.dirname(os.path.abspath(rec.path))
    return fallback


def export_file(parent, kind, data, default_name="preset"):
    flt, ext = EXT[kind]
    d = current_rec_dir(_s().value("presets_dir", ""))       # exports : à côté de l'enregistrement ouvert
    p, _ = QFileDialog.getSaveFileName(parent, tr("Exporter"), os.path.join(d, default_name + ext), flt)
    if not p:
        return None
    if not p.lower().endswith(ext):
        p += ext
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"pysleep": kind, "data": data}, f, indent=1, ensure_ascii=False)
    _s().setValue("presets_dir", os.path.dirname(p))
    return p


def import_file(parent, kind):
    """Renvoie (nom proposé, données) ou None."""
    flt, _ext = EXT[kind]
    p, _ = QFileDialog.getOpenFileName(parent, tr("Importer"), _s().value("presets_dir", ""), flt)
    if not p:
        return None
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if d.get("pysleep") != kind:
            raise ValueError(tr("ce fichier ne correspond pas à ce type de préréglage"))
    except (OSError, ValueError) as e:
        QMessageBox.warning(parent, tr("Importer"), f"{p}\n\n{e}")
        return None
    _s().setValue("presets_dir", os.path.dirname(p))
    return os.path.splitext(os.path.basename(p))[0], d["data"]


# ---------------------------------------------------------------------------
# états de scorage
def states_to_data(states):
    return [{"code": s.code, "label": s.label, "key": s.key, "color": s.color,
             **({"description": s.description} if s.description else {}),
             **({"category": s.category} if s.category else {})} for s in states]


def data_to_states(data):
    from ..scoring.tracks import State
    return [State(int(x["code"]), x["label"], x.get("key", ""), x.get("color", "#808080"),
                  x.get("description", ""), x.get("category", "")) for x in data]
