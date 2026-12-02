"""Plugin BORIS : import d'observations comportementales BORIS (Behavioral Observation Research
Interactive Software).

Niveau : import de pistes (Menu.TRACK_IMPORT), deux entrées.
  project.py        : lecture d'un projet .boris (éthogramme, observations), recalage dans le
                      temps de l'enregistrement, création des pistes (sans interface)
  project_dialog.py : fenêtre d'import d'un projet (observations, référence de temps)
  csvrows.py        : lecture / fusion des exports .csv d'événements BORIS (sans interface)
  csv_dialog.py     : fenêtre d'import des .csv
"""
from ...plugin import Menu, Plugin


class BorisPlugin(Plugin):
    id = "boris"
    name = "BORIS import"
    version = "1.0"
    author = "PySleep"
    description = ("Importe les comportements codés dans BORIS : projet .boris (éthogramme, observations) "
                   "ou événements exportés en .csv ; pistes d'événements et de marqueurs.")

    def activate(self, app):
        app.add_action(Menu.TRACK_IMPORT, "Projet BORIS (.boris)…", self.project, needs="recording")
        app.add_action(Menu.TRACK_IMPORT, "Événements BORIS (.csv)…", self.csv, needs="recording")

    def project(self, app):
        from .project_dialog import import_boris_dialog
        import_boris_dialog(app.scoring, app.window)

    def csv(self, app):
        from .csv_dialog import import_boris_csv_dialog
        import_boris_csv_dialog(app.scoring, app.window)
