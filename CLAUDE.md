# SnooPy — consignes pour Claude

Visualisation / scorage d'enregistrements longs (PySide6 + pyqtgraph), réécriture de
SlipAnalysis (MATLAB). Réponses en français. Interface : chaînes sources en français,
traductions anglaises dans `snoopy/gui/i18n.py`. Noms écrits dans les fichiers de
l'utilisateur (pistes, états, événements, suffixes) : en anglais, sans abréviation
(« Automatic hypnogram », « Micro-arousal », `_autoscored`) ; abréviations admises : EEG,
EMG, Acc, p=, AASM, et les états de l'utilisateur (AW, QW, SWS, PS).

## Travail sur deux PC (deux sessions Claude qui ne se voient pas)

L'utilisateur travaille sur deux PC, chacun avec sa propre session Claude. Les sessions
ne partagent que le dépôt git (et ce fichier) : tout ce qui doit être su de l'autre PC
doit être dans le code, dans `git log`, ou ici.

1. **En début de session** : `git status`, `git log --oneline -10` et `git fetch` ;
   si `origin/main` est en avance, le signaler et proposer `git pull` **avant** toute
   modification. Des modifications locales non commitées venant d'une autre session :
   les signaler, ne pas les écraser.
2. **En fin de travail** : proposer un commit (message précis : ce qui a changé et
   pourquoi) et un push, pour que l'autre PC reparte de la même base. Ne jamais committer
   ni pousser sans accord explicite.
3. **Ne pas réécrire l'historique** (pas de `rebase`, `reset --hard`, `push --force`) :
   l'autre PC a peut-être déjà récupéré ces commits.
4. **Conflit au `pull`** : le résoudre en gardant les deux intentions, puis lancer les
   tests ; en cas de doute, demander.
5. **Décisions de conception** prises avec l'utilisateur : les noter dans la section
   « Décisions » ci-dessous (courte), pour que l'autre session ne les remette pas en cause.
6. **Chemins** : rien de propre à un PC dans le code (chemins de données, Python) ;
   les scripts prennent leurs chemins en argument.

## Commandes

- Python de l'environnement `pysleep` : selon le PC,
  `%USERPROFILE%\.conda\envs\pysleep\python.exe` ou
  `%LOCALAPPDATA%\miniforge3\envs\pysleep\python.exe` (vérifier lequel existe).
- Environnement modifié (`environment.yml`, ex. scikit-learn) : sur l'autre PC,
  `conda env update -n pysleep -f environment.yml` (OpenBLAS, jamais MKL).
- Tests : `python -m pytest -q tests` ; interface hors écran : `tools/gui_*.py`
- Version autonome : `Build_SnooPy.bat` (fermer SnooPy.exe avant)
- Scorage automatique + micro-éveils d'un dossier d'animaux, avec rapport :
  `python tools/autoscore_rat.py <dossier> <dossier cache> [animaux scorés]`

## Documentation : seulement sur demande

**Ne pas modifier le manuel** (`docs/MANUAL.md`, `docs/MANUAL.pdf`, captures
`docs/manual/img/`) **sans que l'utilisateur le demande** : il demande lui-même quand le
mettre à jour. Quand il le demande :

1. `docs/MANUAL.md` (source, en français) **et** `docs/MANUAL_en.md` (anglais, même
   contenu, libellés de l'interface anglaise tirés de `i18n.py`) : les sections
   concernées, le tableau des raccourcis (§ 14, aussi `SHORTCUTS` dans
   `snoopy/gui/mainwindow.py` et sa traduction), les « Problèmes fréquents » si besoin.
2. Si l'interface a changé, les captures d'écran : `python tools/manual_shots.py
   <enregistrement.exp>` (français, `docs/manual/img`) et `... --lang en` (anglais,
   `docs/manual/img_en`) ; hors écran, n'écrit rien dans les données (sauvegarder puis
   restaurer les réglages `recent` / `last_dir`) ; nouvelles captures à ajouter dans ce
   script. Sans vidéo dans l'enregistrement, garder les captures vidéo existantes.
3. `python tools/build_manual.py` régénère `docs/MANUAL.pdf` et `docs/MANUAL_en.pdf`
   (Aide ▸ Manuel ouvre celui de la langue de l'interface ; inclus dans la version
   autonome ; `Build_SnooPy.bat` les régénère aussi).
4. Un changement de format de fichier met aussi à jour `docs/FORMAT.md` (lui, à chaque
   changement de format, sans attendre de demande).

## Règles

- Ne jamais modifier, copier ni déplacer les fichiers de données de l'utilisateur
  (`.bin`, vidéos, `.exp` d'origine) dans les tests : copies dans un dossier temporaire,
  `save_view` désactivé.
- Les outils (scorage automatique, micro-éveils) écrivent seulement de NOUVELLES pistes
  ou de nouveaux fichiers ; jamais d'écrasement. Supprimer des fichiers de l'utilisateur :
  seulement à sa demande, et vers la corbeille (récupérable).
- Essais hors écran : sauvegarder puis restaurer les réglages QSettings touchés
  (`recent`, `last_dir`, `score/autosave`, `autoscore/*`, `microarousal/*`…).
- Le scorage doit rester rapide : pas de calcul sur tout l'enregistrement à chaque touche
  ou déplacement de vue.
- Ne pas committer ni pousser sans demande.
- Pas de recherche ni de lecture hors du projet (autres disques, dossiers de données) sans
  accord explicite de l'utilisateur.

## Décisions (à respecter d'un PC à l'autre)

- **Scorage automatique** (plugin `snoopy/plugins/autoscore/` : `scorer.py`, `job.py`, Outils ▸
  Scorage automatique) : forêt aléatoire (pas de gradient boosting) + HMM, résolution 1 s,
  fenêtre spectrale 2 s, lissage 0,1, aucune transition interdite, **aucun seuil sur un
  signal**. Normalisation par enregistrement (médiane / écart interquartile) calculée sur les
  **phases d'inactivité** (immobilité, mélange de 2 gaussiennes sur le mouvement) : transfert
  kappa 0,78 -> 0,85 ; « tout l'enregistrement » en option (modèles anciens). 4 états appris directement (essais : 3 états + séparation AW/QW, ou SWS
  léger/profond : pas mieux). Sortie : « Automatic hypnogram » + son **hypnodensité**
  (probabilités par état, rattachée à la piste ; plus de piste de confiance), nouveaux
  fichiers `<nom>_autoscored.exp`.
- **Micro-éveils** (plugin `snoopy/plugins/microarousal/detect.py`, Outils ▸ Détection des
  micro-éveils) : outil SÉPARÉ du scorage, en continu (pas 0,25 s), appris sur chaque
  enregistrement d'après son hypnogramme ; événements « Micro-arousal » (éveil cortical,
  avec ou sans mouvement) et « Micro-movement » (signature motrice), détectés
  INDÉPENDAMMENT (ils peuvent se chevaucher ; durées minimales distinctes : 1 s / 0,5 s) ; un classifieur « éveil contre cet état » par état de
  sommeil ; réglages de définition seulement (durées 1–15 s, sommeil stable avant : 0 s
  par défaut ; exigence EMG en PS : option, inspirée de l'AASM humaine).
- **Ajout de .bin à un .exp existant** (plugin `snoopy/plugins/phynitty/appendbin.py`, Fichier ▸ Ajouter des
  fichiers .bin à un .exp, ou bouton de la fenêtre d'import) : heure de début lue dans le
  nom et durée par la taille, comme à l'import. Deux modes : suite d'un groupe existant
  (refus si configuration différente, doublon, chevauchement avec le groupe) ou NOUVEAU
  groupe (autre enregistreur simultané, réglages et noms de voies de SA configuration,
  nom « Imu 2 » modifiable ; seuls les fichiers ajoutés ne doivent pas se chevaucher entre
  eux). Mode nouveau groupe choisi automatiquement si configuration différente,
  chevauchement ou type absent. Configuration cherchée dans le dossier des nouveaux .bin,
  sinon celle de l'enregistrement. Les .bin ne sont jamais touchés ; copie
  `<nom>.exp.before_append_<date>.bak` avant réécriture ; hypnogrammes prolongés (.H vides)
  sur les plages non couvertes. Décalage entre enregistreurs : recalage du groupe.
- **Calibration IMU** (plugin `snoopy/plugins/imucalib/calib.py`, Outils ▸ Calibration IMU) : jamais
  de modification des données ; la calibration (.pscalib) crée des voies dérivées « … cal »
  (spec `imucal`). Deux méthodes seulement (accéléromètre / magnétomètre), gains toujours
  par axe : **Statique** (offset + gain par axe ; accéléromètre : moments calmes / positions
  immobiles ; magnétomètre : tout le signal) et **Dynamique** (ellipsoïde Merayo affiné,
  alignement des axes ; TOUT le signal, accéléromètre compris). Lissage : médianes sur 1 s
  (glissantes pour un fichier court : beaucoup de points), aberrants (> 5 σ robustes)
  retirés. Gyroscope : phases immobiles seulement. Vue 3D (OpenGL) dans la fenêtre.
- **Import SleepWorks / NeuroWorks** (plugin `snoopy/plugins/sleepworks/reader.py`, Scorage ▸ Importer) :
  `_hypno.csv` + `_events.txt` (UTF-16) appariés par préfixe ; plusieurs jours réunis dans
  UNE piste d'hypnogramme et UNE piste d'événements ; date tirée de « Date de création ».
- **Import Phynitty** : préfixe des .bin facultatif (`EPHY_<date>.bin`) ; `CFG_<date>.csv`
  du boîtier accepté.
- **Architecture en plugins** (décidée le 2026-12-02 ; `snoopy/plugin.py` = API publique
  versionnée, `snoopy/gui/pluginmanager.py` = chargement, Outils ▸ Plugins ; guide
  `docs/PLUGINS.md`, modèle `docs/plugin_template/`, tenus à jour avec l'API) : tout NOUVEL
  outil, import / export, traitement de voie, analyse est un plugin ; les fonctions
  existantes migrent une par une vers `snoopy/plugins/<nom>/` (liste `BUILTIN`), y compris
  quantification et spectres par état. Niveaux : lecteur, création (Menu.FILE_IMPORT),
  import / export de pistes, traitement de voie (`add_process`, op préfixée par l'id),
  analyse, outil, panneau. Cœur : .exp/.bin, vue, navigateur, scorage manuel, pistes,
  sessions. Un plugin n'importe que `snoopy.plugin` ; erreurs isolées ; plugins de
  l'utilisateur dans `%APPDATA%\SnooPy\plugins` (+ `SNOOPY_PLUGIN_PATH`, entry points
  `snoopy.plugins`). Objectif : vidéo, GPS et signaux de même rang (projet vidéo seule,
  plugins de traitement d'image qui produisent des voies = API 2 : « producteurs de voies »).
- **Nom : SnooPy** (anciennement PySleep, renommé le 2026-12-02) : paquet `snoopy`,
  `python -m snoopy`, `SnooPy.exe`, réglages QSettings `SnooPy/SnooPy` (recopiés depuis
  `PySleep/PySleep` au premier démarrage, anciens conservés). Inchangés pour la
  compatibilité : identifiants de format (`.pysleep`, en-têtes `# PySleep events…`,
  `pysleep-imu-calibration`, clé `"pysleep"`), dossiers `%LOCALAPPDATA%\PySleep\…`,
  environnement conda `pysleep`, dépôt GitHub. Les modèles de scorage enregistrés sous
  `pysleep.*` se rechargent (`_ModelUnpickler`).
