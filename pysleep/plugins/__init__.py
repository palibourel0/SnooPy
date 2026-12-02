"""Plugins fournis avec PySleep (un sous-dossier par plugin, voir docs/PLUGINS.md).

Liste explicite (et non un parcours du dossier) : la version autonome (PyInstaller) ne
permet pas toujours de lister les modules d'un paquet. Ajouter ici chaque nouveau plugin fourni.
"""
BUILTIN = [
    "yousleep",          # Scorage ▸ Importer ▸ Hypnogramme YouSleep (.json)
]
