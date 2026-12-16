"""Plugin Calibration IMU : calibration de l'accéléromètre, du magnétomètre et du gyroscope
(méthodes statique / dynamique, voir CLAUDE.md, « Décisions »), vue 3D.

Niveau : outil (Menu.TOOLS).
  calib.py  : ajustements (offsets, gains, ellipsoïde), fichier .pscalib (sans fenêtre)
  dialog.py : fenêtre, vue 3D, création des voies dérivées « … cal »
Les données ne sont jamais modifiées : les voies calibrées sont des voies dérivées (opération
« imucal » du cœur, qui fait partie du format des fichiers d'affichage).
"""
from ...plugin import Menu, Plugin


class ImuCalibPlugin(Plugin):
    id = "imucalib"
    category = "sensors"
    name = "IMU calibration"
    version = "1.0"
    author = "SnooPy"
    description = ("Calibre accéléromètre, magnétomètre et gyroscope ; crée des voies calibrées (dérivées) "
                   "sans modifier les données.")

    def activate(self, app):
        app.add_action(Menu.TOOLS, "Calibration IMU…", self.run)

    def run(self, app):
        from .dialog import calibration_dialog
        calibration_dialog(app.ctx, app.window)
