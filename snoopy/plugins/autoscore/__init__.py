"""Plugin Scorage automatique : forêt aléatoire + HMM, appris sur des enregistrements scorés,
appliqué à d'autres (voir CLAUDE.md, « Décisions »).

Niveau : outil (Menu.TOOLS).
  scorer.py : mesures (spectres EEG, EMG, mouvement), normalisation, HMM (sans fenêtre)
  job.py    : voies, modèle, apprentissage, écriture des résultats (nouveaux fichiers)
  dialog.py : fenêtre (fichiers, voies, apprentissage, application, rapport)
Écrit une NOUVELLE piste « Automatic hypnogram » + hypnodensité, ou un nouveau
<nom>_autoscored.exp ; rien n'est écrasé. Utilisé aussi par le plugin microarousal.
"""
from ...plugin import Menu, Plugin, tr


def has_sklearn(app, title) -> bool:
    try:
        import sklearn  # noqa: F401
        return True
    except ImportError:
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.warning(app.window, tr(title),
                            tr("Le module scikit-learn est nécessaire (environnement à mettre à jour)."))
        return False


class AutoScorePlugin(Plugin):
    id = "autoscore"
    category = "scoring"
    name = "Automatic scoring"
    version = "1.0"
    author = "SnooPy"
    description = ("Scorage automatique des états (forêt aléatoire + HMM) appris sur des enregistrements "
                   "déjà scorés ; nouvelle piste d'hypnogramme et son hypnodensité.")

    def activate(self, app):
        app.add_action(Menu.TOOLS, "Scorage automatique…", self.run)
        self._dlg = None

    def run(self, app):
        """Fenêtre non modale, réutilisée tant qu'elle est ouverte."""
        if not has_sklearn(app, "Scorage automatique"):
            return
        from .dialog import AutoScoreDialog
        if self._dlg is None or not self._dlg.isVisible():
            self._dlg = AutoScoreDialog(app.ctx, app.window, cache_dir=app.cache_dir())
        self._dlg.show()
        self._dlg.raise_()
