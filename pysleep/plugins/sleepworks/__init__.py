"""Plugin SleepWorks / NeuroWorks (Natus) : import de scorages exportés en texte.

Niveau : import de pistes (Menu.TRACK_IMPORT).
  reader.py : lecture des hypnogrammes (_hypno.csv) et des événements (_events.txt, UTF-16),
              création des pistes (sans interface, testé seul)
  dialog.py : fenêtre d'import (appariement par préfixe, date de chaque jour, noms des pistes)
"""
from ...plugin import Menu, Plugin


class SleepWorksPlugin(Plugin):
    id = "sleepworks"
    name = "SleepWorks / NeuroWorks import"
    version = "1.0"
    author = "PySleep"
    description = ("Importe des scorages SleepWorks / NeuroWorks (hypnogramme .csv, événements .txt) ; "
                   "plusieurs jours réunis dans une piste d'hypnogramme et une piste d'événements.")

    def activate(self, app):
        app.add_action(Menu.TRACK_IMPORT, "SleepWorks / NeuroWorks (hypnogramme .csv, événements .txt)…",
                       self.run, needs="recording")

    def run(self, app):
        from .dialog import import_sleepworks_dialog
        import_sleepworks_dialog(app.scoring, app.window)
