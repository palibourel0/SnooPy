"""Plugin YouSleep : import d'un hypnogramme YouSleep (.json, stadification U-Sleep).

Niveau : import de pistes (Menu.TRACK_IMPORT).
  reader.py : lecture du JSON et création de la piste (sans interface, testé seul)
  dialog.py : fenêtre d'import (début, recouvrement, nom de la piste)
"""
from ...plugin import Menu, Plugin


class YouSleepPlugin(Plugin):
    id = "yousleep"
    name = "YouSleep import"
    version = "1.0"
    author = "PySleep"
    description = "Importe un hypnogramme YouSleep (.json, U-Sleep) comme nouvelle piste d'hypnogramme."
    translations = {"en": {
        "Hypnogramme YouSleep (.json)…": "YouSleep hypnogram (.json)…",
        "Importer un hypnogramme YouSleep": "Import a YouSleep hypnogram",
        "Fichier analysé": "Analysed file",
        "Début (t = 0)": "Start (t = 0)",
        "d'après le nom du fichier analysé": "from the name of the analysed file",
        "d'après le nom du fichier JSON": "from the name of the JSON file",
        "heure inconnue : début de l'enregistrement par défaut, à vérifier":
            "unknown time: start of the recording by default, to check",
        "aucun recouvrement (vérifiez le début)": "no overlap (check the start)",
        "Aucun recouvrement avec l'enregistrement. Importer quand même ?":
            "No overlap with the recording. Import anyway?",
        "YouSleep (*.json);;Tous (*.*)": "YouSleep (*.json);;All (*.*)",
        "Temps du JSON comptés depuis le début du fichier analysé, placés à l'heure de l'enregistrement. "
        "Nouvelle piste ; le fichier JSON n'est pas modifié.":
            "JSON times counted from the start of the analysed file, placed at the recording time. "
            "New track; the JSON file is not modified.",
    }}

    def activate(self, app):
        app.add_action(Menu.TRACK_IMPORT, "Hypnogramme YouSleep (.json)…", self.run, needs="recording")

    def run(self, app):
        from .dialog import import_yousleep_dialog
        import_yousleep_dialog(app.scoring, app.window)
