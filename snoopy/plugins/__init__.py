"""Plugins fournis avec SnooPy (un sous-dossier par plugin, voir docs/PLUGINS.md).

Liste explicite (et non un parcours du dossier) : la version autonome (PyInstaller) ne
permet pas toujours de lister les modules d'un paquet. Ajouter ici chaque nouveau plugin fourni.
Les plugins fournis peuvent garder leurs traductions dans snoopy/gui/i18n.py (table commune) ;
un plugin extérieur fournit les siennes (Plugin.translations).
"""
BUILTIN = [                  # ordre = ordre dans les menus
    "phynitty",          # Fichier ▸ Importer (Phynitty), Ajouter des fichiers .bin à un .exp
    "csvsignals",        # Fichier ▸ Importer des signaux ▸ Fichier CSV horodaté (nouveau groupe)
    "gps",               # menu GPS, panneau carte
    "videogen",          # Outils ▸ Générer une vidéo
    "artefacts",         # Outils ▸ Détection d'artefacts
    "activity",          # Outils ▸ Détection de l'activité (événements « Movement »)
    "autoscore",         # Outils ▸ Scorage automatique
    "microarousal",      # Outils ▸ Détection des micro-éveils (nécessite autoscore)
    "unsupervised",      # Outils ▸ Scorage non supervisé (nécessite autoscore)
    "imucalib",          # Outils ▸ Calibration IMU
    "imu3d",             # Outils ▸ Orientation 3D (IMU), panneau « Orientation 3D »
    "quantif",           # Analyse ▸ Quantification des états (F6)
    "statespectrum",     # Analyse ▸ Spectres par état
    "scorecompare",      # Analyse ▸ Comparer des scorages (nécessite autoscore)
    "boris",             # Scorage ▸ Importer ▸ Projet BORIS (.boris), Événements BORIS (.csv)
    "sleepworks",        # Scorage ▸ Importer ▸ SleepWorks / NeuroWorks
    "yousleep",          # Scorage ▸ Importer ▸ Hypnogramme YouSleep (.json)
]
