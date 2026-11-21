# PySleep — consignes pour Claude

Visualisation / scorage d'enregistrements longs (PySide6 + pyqtgraph), réécriture de
SlipAnalysis (MATLAB). Réponses en français. Interface : chaînes sources en français,
traductions anglaises dans `pysleep/gui/i18n.py`.

## Documentation : seulement sur demande

**Ne pas modifier le manuel** (`docs/MANUAL.md`, `docs/MANUAL.pdf`, captures
`docs/manual/img/`) **sans que l'utilisateur le demande** : il demande lui-même quand le
mettre à jour. Quand il le demande :

1. `docs/MANUAL.md` (source, en français) : les sections concernées, le tableau des
   raccourcis (§ 14, aussi `SHORTCUTS` dans `pysleep/gui/mainwindow.py`), les
   « Problèmes fréquents » si besoin.
2. Si l'interface a changé, les captures d'écran : `python tools/manual_shots.py
   <enregistrement.exp>` (hors écran, n'écrit rien dans les données ; nouvelles captures
   à ajouter dans ce script).
3. `python tools/build_manual.py` régénère `docs/MANUAL.pdf` (ouvert par Aide ▸ Manuel,
   inclus dans la version autonome ; `Build_PySleep.bat` le régénère aussi).
4. Un changement de format de fichier met aussi à jour `docs/FORMAT.md`.

## Commandes

- Python de l'environnement : `%USERPROFILE%\.conda\envs\pysleep\python.exe`
- Tests : `python -m pytest -q tests` ; interface hors écran : `tools/gui_*.py`
- Version autonome : `Build_PySleep.bat` (fermer PySleep.exe avant)

## Règles

- Ne jamais modifier, copier ni déplacer les fichiers de données de l'utilisateur
  (`.bin`, vidéos, `.exp` d'origine) dans les tests : copies dans un dossier temporaire,
  `save_view` désactivé.
- Le scorage doit rester rapide : pas de calcul sur tout l'enregistrement à chaque touche
  ou déplacement de vue.
- Ne pas committer ni pousser sans demande.
