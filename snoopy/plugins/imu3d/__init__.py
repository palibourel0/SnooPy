"""Plugin Orientation 3D (IMU) : position du logger dans l'espace à l'instant du curseur, et voies
d'angles (roll, pitch, cap, inclinaison) avec les autres voies.

Niveaux : panneau (vue 3D), outil (Outils ▸ Orientation 3D (IMU)…), voie calculée à plusieurs
entrées (« imu3d.angle », add_combine).
  orientation.py : calcul (sans interface) : repère, angles, référence (correction de montage)
  state.py       : réglages par enregistrement (recording_state, dans le .pysleep), lecture au curseur
  dialog.py      : fenêtre de réglages (voies et signes des axes, référence, voies d'angles)
  panel.py       : vue 3D (OpenGL), modèle 3D (boîtier par défaut ou importé)
  model.py       : modèles fournis (models/*.stl) et importés, STL / OBJ (lecture, simplification, rotations par 90°)
  fusion.py      : fusion avec le gyroscope (filtre de Mahony, numba), calcul de fond, cache
Capteurs : accéléromètre seul (roll, pitch), + magnétomètre (cap), + gyroscope (fusion : orientation
juste pendant les mouvements, calculée une fois en tâche de fond, gardée dans le cache du plugin).

Plugin fourni avec SnooPy depuis le 2026-12-08 (avant : dépôt snoopy.plugin) ; n'importe de SnooPy que
snoopy.plugin (vérifié par tests/test_plugin_api.py).
"""
from snoopy.plugin import Menu, Plugin, tr

from .translations import EN


def _label(p, labels):
    from .state import BASE_NAMES
    return p.get("name") or BASE_NAMES.get(p.get("out"), "angle")


class Imu3dPlugin(Plugin):
    id = "imu3d"
    category = "sensors"
    name = "IMU 3D orientation"
    version = "0.7"
    author = "SnooPy"
    description = ("Vue 3D de l'orientation du logger au curseur (accéléromètre, magnétomètre) et voies "
                   "d'angles par rapport à une position de référence.")
    api = 1
    translations = {"en": EN}

    def activate(self, app):
        from . import orientation, panel
        from . import fusion
        app.add_combine("imu3d.angle", orientation.angle_channel, label=_label, unit=orientation.unit)
        app.add_combine("imu3d.fused", fusion.fused_channel, label=_label, unit=orientation.unit, index=True)
        panel.APP = app                         # après les enregistrements (activation refusée : inchangé)
        app.add_panel(panel.OrientationPanel)
        app.add_action(Menu.TOOLS, "Orientation 3D (IMU)…", self.run, needs="recording")

    def run(self, app):
        from .panel import settings
        settings(app)
        app.panel("OrientationPanel", show=True)


__all__ = ["Imu3dPlugin", "tr"]
