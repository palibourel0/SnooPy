"""Plugin Détection des micro-éveils : « Micro-arousal » (éveil cortical, avec ou sans
mouvement), détectés en continu, appris sur chaque enregistrement d'après son
hypnogramme (voir CLAUDE.md, « Décisions »).

Niveau : outil (Menu.TOOLS). Nécessite le plugin autoscore (lecture des voies, fenêtres).
  detect.py : mesures, apprentissage par état, segments, événements (sans fenêtre)
  dialog.py : fenêtre (fichiers, voies, définition, résultats)
Crée de NOUVELLES pistes d'événements ; rien n'est écrasé.
"""
from ...plugin import Menu, Plugin


class MicroArousalPlugin(Plugin):
    id = "microarousal"
    category = "detection"
    name = "Micro-arousal detection"
    version = "1.0"
    author = "SnooPy"
    description = ("Détecte les micro-éveils et micro-mouvements pendant le sommeil, appris sur chaque "
                   "enregistrement d'après son hypnogramme.")
    requires = ("autoscore",)

    def activate(self, app):
        app.add_action(Menu.TOOLS, "Détection des micro-éveils…", self.run)
        self._dlg = None

    def run(self, app):
        from ..autoscore import has_sklearn
        if not has_sklearn(app, "Détection des micro-éveils"):
            return
        from .dialog import MicroArousalDialog
        if self._dlg is None or not self._dlg.isVisible():
            self._dlg = MicroArousalDialog(app.ctx, app.window)
        self._dlg.show()
        self._dlg.raise_()
