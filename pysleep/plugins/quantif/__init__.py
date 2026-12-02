"""Plugin Quantification des états : durées, épisodes, transitions, latences, rythmes (cosinor)
de plusieurs sujets / groupes / jours, à partir de leurs hypnogrammes.

Niveau : analyse (Menu.ANALYSIS), F6.
  stats.py  : calculs (sujets, épisodes, statistiques, cosinor, export) sans fenêtre
  plots.py  : graphiques
  window.py : fenêtre (sujets, réglages, onglets de résultats, export)
"""
from ...plugin import Menu, Plugin


class QuantifPlugin(Plugin):
    id = "quantif"
    name = "States quantification"
    version = "1.0"
    author = "PySleep"
    description = ("Quantifie les états de vigilance (durées, épisodes, transitions, latences, cosinor) "
                   "de plusieurs sujets et groupes ; export CSV / Excel.")

    def activate(self, app):
        app.add_action(Menu.ANALYSIS, "Quantification des états…", self.run, shortcut="F6")
        self._win = None

    def run(self, app):
        from .window import QuantWindow
        self._win = QuantWindow(app.ctx, app.window)
        self._win.show()
        self._win.raise_()
