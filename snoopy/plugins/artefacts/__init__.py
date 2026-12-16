"""Plugin Détection d'artefacts : fenêtres d'EEG rejetées (saturation, amplitude, mouvement…),
par fenêtres fixes ou par époques d'un hypnogramme.

Niveau : outil (Menu.TOOLS).
  detect.py : mesures par fenêtre, règles de rejet, export CSV (sans fenêtre)
  dialog.py : réglages, aperçu et création de la piste d'événements « Artefact »
Crée une NOUVELLE piste d'événements (et un CSV à la demande) ; les données ne sont pas modifiées.
"""
from ...plugin import Menu, Plugin


class ArtefactsPlugin(Plugin):
    id = "artefacts"
    category = "detection"
    name = "Artefact detection"
    version = "1.0"
    author = "SnooPy"
    description = "Détecte les fenêtres d'EEG artefactées et les marque dans une nouvelle piste d'événements."

    def activate(self, app):
        app.add_action(Menu.TOOLS, "Détection d'artefacts…", self.run, needs="recording")

    def run(self, app):
        from .dialog import ArtefactDialog
        ArtefactDialog(app.ctx, app.window).exec()
