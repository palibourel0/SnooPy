"""Plugins fournis avec PySleep (un sous-dossier par plugin, voir docs/PLUGINS.md).

Liste explicite (et non un parcours du dossier) : la version autonome (PyInstaller) ne
permet pas toujours de lister les modules d'un paquet. Ajouter ici chaque nouveau plugin fourni.
Les plugins fournis peuvent garder leurs traductions dans pysleep/gui/i18n.py (table commune) ;
un plugin extérieur fournit les siennes (Plugin.translations).
"""
BUILTIN = [                  # ordre = ordre dans les menus
    "phynitty",          # Fichier ▸ Importer (Phynitty), Ajouter des fichiers .bin à un .exp
    "gps",               # menu GPS, panneau carte
    "videogen",          # Outils ▸ Générer une vidéo
    "artefacts",         # Outils ▸ Détection d'artefacts
    "autoscore",         # Outils ▸ Scorage automatique
    "microarousal",      # Outils ▸ Détection des micro-éveils (nécessite autoscore)
    "imucalib",          # Outils ▸ Calibration IMU
    "quantif",           # Analyse ▸ Quantification des états (F6)
    "statespectrum",     # Analyse ▸ Spectres par état
    "boris",             # Scorage ▸ Importer ▸ Projet BORIS (.boris), Événements BORIS (.csv)
    "sleepworks",        # Scorage ▸ Importer ▸ SleepWorks / NeuroWorks
    "yousleep",          # Scorage ▸ Importer ▸ Hypnogramme YouSleep (.json)
]
