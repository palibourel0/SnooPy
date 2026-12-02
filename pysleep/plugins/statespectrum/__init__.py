"""Plugin Spectres par état : spectres de puissance moyens par état de vigilance (épisodes
stables, exclusion des transitions et des artefacts), statistiques, export.

Niveau : analyse (Menu.ANALYSIS).
  compute.py : fenêtres par état, spectres, statistiques, sauvegarde / export (sans fenêtre)
  dialog.py  : fenêtre (voies, états, réglages, graphiques)
"""
from ...plugin import Menu, Plugin, tr


class StateSpectrumPlugin(Plugin):
    id = "statespectrum"
    name = "State spectra"
    version = "1.0"
    author = "PySleep"
    description = "Spectres de puissance moyens par état de vigilance, d'après un hypnogramme."

    def activate(self, app):
        app.add_action(Menu.ANALYSIS, "Spectres par état…", self.run, needs="recording")
        self._dlg = None

    def run(self, app):
        """Fenêtre non modale, une par enregistrement ouvert."""
        if not any(t.kind == "Epoch" for t in app.rec.tracks):
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(app.window, tr("Spectres par état"),
                                    tr("Il faut un hypnogramme (piste d'époques)."))
            return
        from .dialog import StateSpectrumDialog
        if self._dlg is None or self._dlg.rec is not app.rec:
            self._dlg = StateSpectrumDialog(app.ctx, app.window)
        self._dlg.show()
        self._dlg.raise_()
