"""Briques (panneaux) de l'interface.

Pour ajouter une brique :

    from pysleep.gui.panels import Panel, register

    @register
    class MonPanneau(Panel):
        title = "Mon traitement"
        area = "right"            # left | right | bottom | float
        def __init__(self, ctx):
            super().__init__(ctx)
            ctx.viewChanged.connect(self.on_view)   # s'abonner au bus
        def on_view(self, t0, t1): ...

Chaque brique devient un panneau ancrable ET détachable (fenêtre annexe),
listé dans le menu Affichage. Elle ne connaît que le contexte (ctx).
"""
from __future__ import annotations

from PySide6.QtWidgets import QWidget

PANELS: list[type] = []


class Panel(QWidget):
    title = "Panneau"
    area = "right"          # left | right | bottom | float
    visible_by_default = True

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx


def register(cls):
    if cls not in PANELS:
        PANELS.append(cls)
    return cls


def load_builtin():
    """Importe les briques fournies (chacune s'enregistre elle-même)."""
    from . import channels, gps, spectrum, video  # noqa: F401
    from .. import scoring  # noqa: F401
    from .. import eventlist  # noqa: F401          (Liste des événements, ancrable)
