"""Plugin Génération de vidéo : vidéo de présentation (vidéo de l'animal + tracés + pistes)
d'épisodes choisis (états d'un hypnogramme, événements, marqueurs).

Niveau : outil (Menu.TOOLS).
  render.py : choix des épisodes, rendu des images et encodage (sans fenêtre)
  layout.py : aperçu de la disposition (vidéo, tracés, hypnogramme)
  dialog.py : fenêtre de réglages et de lancement
Écrit un NOUVEAU fichier vidéo ; rien n'est modifié dans l'enregistrement.
"""
from ...plugin import Menu, Plugin


class VideoGenPlugin(Plugin):
    id = "videogen"
    category = "video"
    name = "Video generation"
    version = "1.0"
    author = "SnooPy"
    description = "Génère une vidéo d'épisodes choisis : vidéo de l'animal, tracés et pistes de scorage."

    def activate(self, app):
        app.add_action(Menu.TOOLS, "Générer une vidéo…", self.run, needs="recording")

    def run(self, app):
        from .dialog import VideoGenDialog
        VideoGenDialog(app.ctx, app.window).exec()
