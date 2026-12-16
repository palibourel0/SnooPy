"""Plugin Détection de l'activité : chaque mouvement, même le plus petit, en continu, à partir
de l'accéléromètre et / ou de l'EMG ; un seul type d'événement, « Movement » (veille ou
sommeil : à voir ensuite avec l'hypnogramme).

Niveau : outil (Menu.TOOLS).
  detect.py : mesure, seuil appris sur le bruit de fond (ou fixé à la main), événements
  dialog.py : réglages, distribution de la mesure et seuils, création des pistes
Crée de NOUVELLES pistes d'événements « Activity » (une par seuil) ; les données ne sont pas
modifiées. Le scorage automatique peut s'en servir (normalisation sur l'inactivité, éveil calme).
"""
from ...plugin import Menu, Plugin


class ActivityPlugin(Plugin):
    id = "activity"
    category = "detection"
    name = "Activity detection"
    version = "1.0"
    author = "SnooPy"
    description = ("Détecte chaque mouvement (accéléromètre, EMG) en continu : piste d'événements "
                   "« Activity » (« Movement ») ; un seuil par piste.")
    translations = {"en": {
        "Détection de l'activité…": "Activity detection…",
        "Détection de l'activité": "Activity detection",
        "Mesure du mouvement": "Movement measure",
        "Accéléromètre": "Accelerometer", "Accéléromètre et EMG": "Accelerometer and EMG",
        "Seuil appris (bruit de fond + sensibilité)": "Learnt threshold (noise floor + sensitivity)",
        "Seuil fixé (défaut : VeDBA 0,05 g)": "Fixed threshold (default: VeDBA 0.05 g)",
        "Une piste par valeur : écarts-types au-dessus du bruit de fond du capteur (plus petit = plus sensible). Ex. « 2, 3, 5 ».":
            "One track per value: standard deviations above the sensor noise floor (smaller = more sensitive). E.g. \"2, 3, 5\".",
        "Une piste par valeur : seuils dans l'unité de la mesure (VeDBA en g, EMG dans l'unité de la voie), comme sur l'axe de la distribution. Les traits se déplacent aussi à la souris. Ex. « 0,02 ; 0,05 ». Défaut : 0,05 g avec une durée minimale de 1 s (choisi sur des rats : accord éveil actif / calme avec le scorage manuel bien meilleur qu'avec le seuil appris).":
            "One track per value: thresholds in the unit of the measure (VeDBA in g, EMG in the channel unit), as on the distribution axis. The lines can also be dragged. E.g. \"0.02; 0.05\". Default: 0.05 g with a minimum duration of 1 s (chosen on rats: much better agreement of active / quiet wake with manual scoring than the learnt threshold).",
        "Nom de la piste": "Track name",
        "Nom de la nouvelle piste d'événements (plusieurs seuils : le seuil est ajouté au nom).":
            "Name of the new event track (several thresholds: the threshold is added to the name).",
        "(aucune)": "(none)", "Axe {0} de l'accéléromètre": "Accelerometer {0} axis",
        "VeDBA moyenne sur 0,1 s": "Mean VeDBA over 0.1 s", "EMG, valeur efficace sur 0,1 s": "EMG, RMS over 0.1 s",
        "% du temps": "% of time",
        "Deux mouvements séparés de moins que cette durée n'en font qu'un.":
            "Two movements closer than this duration are merged.",
        "Réunir les mouvements séparés de moins de": "Merge movements closer than",
        "Durée minimale d'un mouvement": "Minimum movement duration",
        "Mesurer et afficher la distribution": "Measure and show the distribution",
        "Distribution": "Distribution",
        "Mesurer pour voir la distribution et l'aperçu.": "Measure to see the distribution and the preview.",
        "Créer les pistes": "Create the tracks",
        "seuil": "threshold", "sensibilité": "sensitivity",
        "Mesure du mouvement…": "Measuring movement…",
        "bruit de fond": "noise floor", "Bruit de fond": "Noise floor",
        "mouvements": "movements", "du temps": "of the time",
        "Aucun seuil.": "No threshold.", "Pistes créées": "Tracks created",
        "VeDBA : moyenne glissante": "VeDBA: moving mean",
        "Fenêtre centrée de la moyenne glissante retirée de chaque axe (gravité, posture). Plus courte : seuls les mouvements rapides restent.":
            "Centred window of the moving mean removed from each axis (gravity, posture). Shorter: only fast movements remain.",
        "<b>VeDBA</b> : pour chaque axe X, Y, Z, d = axe − moyenne glissante centrée sur {0:g} s ; VeDBA = √(dX² + dY² + dZ²) à chaque échantillon (comme la voie VeDBA du clic droit), puis moyennée sur chaque pas de {1:g} s.":
            "<b>VeDBA</b>: for each axis X, Y, Z, d = axis − centred moving mean over {0:g} s; VeDBA = √(dX² + dY² + dZ²) at each sample (as the right-click VeDBA channel), then averaged over each {1:g} s step.",
        "<b>EMG</b> : passe-haut {0:g} Hz, puis valeur efficace sur chaque pas de {1:g} s.":
            "<b>EMG</b>: {0:g} Hz high-pass, then RMS over each {1:g} s step.",
        "Mouvement : pas au-dessus du seuil ; mouvements séparés de moins de {0:g} s réunis, puis ceux de moins de {1:g} s retirés.":
            "Movement: steps above the threshold; movements closer than {0:g} s merged, then those shorter than {1:g} s removed.",
    }}

    def activate(self, app):
        app.add_action(Menu.TOOLS, "Détection de l'activité…", self.run, needs="recording")

    def run(self, app):
        from .dialog import ActivityDialog
        ActivityDialog(app.ctx, app.window).exec()
