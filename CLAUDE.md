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
- Scorage automatique EN LOT sans interface (apprendre / scorer, même code et même .psmodel
  que la fenêtre) : `python tools/autoscore_batch.py train|score|info …` ; guide
  `docs/AUTOSCORE.md` (à tenir à jour avec l'outil et le plugin autoscore).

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

- **Chaîne commune supervisé / non supervisé** (décidé le 2026-12-04 ; `snoopy/core/vigilance.py`) :
  MÊMES mesures, normalisation, contexte et HMM dans les deux outils ; seule la décision diffère.
  FIXE (pas de réglage) : fenêtre 2 s, pas 1 s ; EEG passe-haut 0,3 Hz TOUJOURS ; EMG passe-haut
  10 Hz partout (tonus) ; EEG PAR VOIE (plus de moyenne des voies) : bandes 1 Hz, pente 1/f, PIC
  SPECTRAL SANS LE 1/f (fréquence + proéminence), SEF90, entropie spectrale, Hjorth…, puissance et
  SEF90 sur la seconde ; AUCUNE bande nommée ni rapport (pic / fréquence thêta, thêta/delta retirés) ;
  EMG : tonus, octaves 10 Hz -> fs/2 (≤ 1 kHz ; modèle : octaves fixes 10…1000 Hz, vides au-delà de
  fs/2), bouffées ; plus de puissance 20–45 Hz ; accéléromètre : VeDBA (moyenne, variabilité, p90,
  part du temps > 0,02 g — seuil voulu par l'utilisateur —, seconde) + posture ; MAGNÉTOMÈTRE RETIRÉ ;
  PPG si disponible ; EMG relatif ±2,5 min, écart au niveau local ±30 s, contexte ±5 s / ±30 s.
  PAS DE COHÉRENCE EEG (retirée le 2026-12-04 : 1 % de l'importance, kappa identique sans elle sur 5 rats).
  NORMALISATION : TOUTES les mesures (EEG, EMG, mouvement, posture, pouls) sur la référence choisie
  (libellé « Normalisation »). Essai du 2026-12-04 « EEG seul sur la référence, le reste sur tout
  l'enregistrement » : PS perdu (sensibilité 0,81 contre 0,89-0,90 : l'éveil actif domine la référence et
  écrase l'écart tonus bas / atonie) -> abandonné, ne pas y revenir. Testés sans gain sur le PS (5 rats,
  transfert) : spectre relatif, spectre sans 1/f, rapport thêta/delta, moyenne des voies EEG (pire),
  contexte ±7,5 s ou ±5 s seul (pire) : le spectre 1 Hz par voie suffit.
  MODIFIABLE : normalisation (inactivité auto / inactivité par 24 h / piste d'activité / tout, dans
  les deux ; « inactive_daily » demandé le 2026-12-05 pour les expériences de plusieurs jours : chaque
  heure normalisée sur l'inactivité des 24 h centrées sur elle, `normalize(window_s=)` ; ≤ 24 h : identique
  à « inactive » ; modèle v3 inchangé), lissage HMM
  (0,1 par défaut dans les deux), notch EEG 50 / 60 Hz (option), plage du pouls, rééchantillonnage
  (option). Modèles autoscore v1 (anciennes mesures) et v2 (cohérence, EMG sur tout l'enregistrement)
  REFUSÉS (choix de l'utilisateur : réapprendre ; ancien code dans git). Manuel § 10.4 (chaîne commune) et § 10.7.
- **Scorage automatique** (plugin `snoopy/plugins/autoscore/` : `scorer.py`, `job.py`, Outils ▸
  Scorage automatique) : chaîne commune (ci-dessus) + forêt aléatoire (400 arbres, fixe ; pas de
  gradient boosting) + HMM, résolution 1 s, lissage 0,1, aucune transition interdite, **aucun seuil sur un
  signal**. Normalisation par enregistrement (médiane / écart interquartile) calculée sur les
  **phases d'inactivité** (immobilité, mélange de 2 gaussiennes sur le mouvement) : transfert
  kappa 0,78 -> 0,85 ; « tout l'enregistrement » en option (modèles anciens). 4 états appris (essais : SWS léger/profond : pas mieux). **QW par défaut : « split »** (décidé le 2026-12-04) : les 4 états appris,
  puis chaque seconde prédite AW ou QW est séparée par la piste d'activité (époque de 5 s avec ≥ 1 s de
  mouvement -> AW, sinon QW) ; le PS reste appris à part du QW. **2026-12-05 (utilisateur) : règle À LA
  SECONDE** (seconde d'éveil = AW si mouvement pendant cette seconde, QW sinon ; aucune époque : « ≥ 1 s
  de mouvement dans l'époque de 5 s » est la convention de SON scorage manuel, utilisée SEULEMENT pour
  comparer : `job.to_epochs` sur la grille de la piste de référence, dans le rapport d'apprentissage et
  tools/autoscore_rat.py). Mesuré (5 rats, transfert, comparé sur les époques de 5 s) : à la seconde
  kappa 0,853 (QW 0,59) / ancienne règle par époque 0,861 (0,65) / sans règle 0,838 (0,53) ; SWS / PS
  identiques (0,90). **2026-12-05 (utilisateur) : AW = mouvement (VeDBA > 0,05 g) pendant TOUTE la
  seconde** (`split_wake_activity` min_active_s=1.0) : kappa 0,857, AW 0,95 / 0,98, QW 0,67 / 0,95 (½ s :
  0,858 / 0,62 ; moindre mouvement : 0,853 / 0,59). Champs « Époque AW / QW » et « Mouvement minimal » retirés. Mouvement : réglage
  `activity_source` « compute » (défaut : calculé VeDBA > 0,05 g, ≥ 1 s, dans le fil de calcul, rien à
  préparer) ou « track » (piste nommée de l'enregistrement) ; libellés « Appris, puis AW / QW selon le mouvement » / « Appris (sans le
  mouvement) » / « Éveil appris en bloc, puis AW / QW selon le mouvement ». Fenêtre : champs sans effet
  grisés (piste / mouvement minimal / lissage / pouls sans voie PPG / fréquence commune). 5 rats ISIKOU, transfert, normalisation
  inactivité, sans cohérence : split kappa 0,856 (PS sens 0,90 / spé 0,99, QW 0,64 / 0,96) > 3 états +
  activité 0,852 (PS 0,84 : du PS pris pour de l'éveil calme) > 4 états appris 0,835 (QW 0,58) ; ancien
  algorithme 0,833 (PS 0,92). Le QW manuel est incertain (choix visuel de l'utilisateur). Options (`norm`, `qw` du modèle, fixées à
  l'apprentissage) : normalisation sur les secondes inactives de la piste **Activity** (lissage
  au choix, 10 s) ; QW « 3 états + piste d'activité » (éveil / SWS / PS appris, puis seconde
  d'éveil avec mouvement -> AW, sinon QW ; époque et mouvement minimal réglables, défaut : époque de 5 s avec ≥ 1 s de mouvement -> AW). Réglages par défaut = ceux des comparaisons (fenêtre 2 s, 400 arbres, lissage 0,1, Activity VeDBA 0,05 g / ≥ 1 s, lissage 10 s).
  Historique, 2026-12-03 (ANCIENNES mesures, avant la chaîne commune ; piste d'activité au seuil appris, trop bas) sur 5 rats ISIKOU (`tools/compare_autoscore.py`, 2 h jour + 2 h nuit,
  transfert) : 4 états appris 0,812 (F1 QW 0,50) > 3 états + Activity 0,786 (0,44) ; normalisation
  Activity 0,812 < phases d'inactivité automatiques 0,833. Le QW manuel contient 26–53 % de
  secondes avec mouvement : il n'est pas seulement l'immobilité. Sortie : « Automatic hypnogram » + son **hypnodensité**
  (probabilités par état, rattachée à la piste ; plus de piste de confiance), nouveaux
  fichiers `<nom>_autoscored.exp`.
- **Micro-éveils** (plugin `snoopy/plugins/microarousal/detect.py`, Outils ▸ Détection des
  micro-éveils) : outil SÉPARÉ du scorage, en continu (pas 0,25 s), appris sur chaque
  enregistrement d'après son hypnogramme ; événements « Micro-arousal » (éveil cortical,
  avec ou sans mouvement, durée minimale 1 s) seulement ; les mouvements viennent de la
  détection de l'activité ; un classifieur « éveil contre cet état » par état de
  sommeil ; réglages de définition seulement (durées 1–15 s, sommeil stable avant : 0 s
  par défaut ; exigence EMG en PS : option, inspirée de l'AASM humaine).
- **Détection de l'activité** (plugin `snoopy/plugins/activity/`, Outils ▸ Détection de
  l'activité) : piste d'ÉVÉNEMENTS continue « Activity » (pas un hypnogramme), chaque mouvement
  même le plus petit, pas de 0,1 s ; accéléromètre : **VeDBA** (même définition que la voie
  VeDBA : axe − moyenne glissante centrée, 2 s par défaut, réglable dans la fenêtre, norme), moyennée sur le pas, en g ; calcul affiché dans la fenêtre ; et / ou EMG (passe-haut
  10 Hz, valeur efficace) ; voies X, Y, Z et EMG choisies dans la fenêtre ; nom de la piste au
  choix (« Activity » par défaut) ; distribution affichée dans l'unité de la mesure (axe log),
  en % du temps ; seuils à la main dans cette unité ; seuil = bruit de fond (pic le plus bas de la
  distribution, écart-type de son flanc gauche) + sensibilité, ou seuil à la main sur la
  distribution affichée ; une piste par seuil ; DÉFAUT (2026-12-04) : seuil FIXE VeDBA 0,05 g, durée
  minimale 1 s (5 rats ISIKOU : accord AW / QW avec le manuel kappa 0,87 contre 0,67 au seuil appris
  0,012–0,020 g ; plateau 0,04–0,06 g ; l'utilisateur estimait ~0,03 g + 1 s) ; anciens réglages enregistrés
  remplacés une fois (`defaults` = 2) ; UN seul type d'événement « Movement », veille ou
  sommeil (pas d'hypnogramme dans l'outil : l'utilisateur regarde ensuite où ils tombent).
- **Scorage non supervisé** (plugin `snoopy/plugins/unsupervised/`, Outils ▸ Scorage non supervisé ;
  décidé le 2026-12-04, inspiré de Nyx/BoccaraLab mais réécrit) : AUCUN seuil, aucun scorage manuel ;
  polyvalent rongeur / humain (préréglages : plage du pouls de départ, noms d'états).
  Voies par RÔLE choisi dans la fenêtre (deviné d'après le nom) : PLUSIEURS EEG (mesures par voie :
  log-spectre 1 Hz, pente 1/f, entropie spectrale, SEF90, Hjorth, longueur de
  ligne, passages à zéro, asymétrie, aplatissement, entropie de permutation ; plus de cohérence ; AUCUN ratio ni bande nommée delta / thêta / sigma : propres à l'espèce, refusés
  par l'utilisateur), EMG, accéléromètre (VeDBA, posture), PPG (pouls,
  régularité, amplitude), autres (température, position : moyenne, variabilité). Chaque MODALITÉ pèse
  son POIDS (réglable dans la fenêtre, revenu le 2026-12-05 à la demande de l'utilisateur ; défaut 1, sauf
  **posture 0** : avec elle, le sommeil se coupe en îlots par position de sommeil et aucun cluster n'est du
  PS (sensibilité 0 sur 5 rats) ; sans elle, UMAP : PS 0,73–0,92, kappa +0,08 à +0,15 ; diagnostic dans
  D:\Data\Scorage rat\UMAP ACP ISIKOU 2026-12-05) ; fichiers de résultat sans poids = tous à 1 ; normalisation de la chaîne commune ; ACP par bloc (90 %) ; composantes pondérées par leur
  autocorrélation à 5 s (bruit atténué, critère non supervisé) ; contexte ±5 s / ±30 s ; UMAP (umap-learn,
  dans environment.yml ; ACP seule en repli) ; mélange de gaussiennes, k par BIC ou fixé ; hypnodensité
  = exp(−d²/2) normalisé, d = distance de MAHALANOBIS aux centroïdes ; lissage HMM optionnel
  (transitions comptées sur l'enregistrement, aucune interdite). Option : activité SOUTENUE d'après une
  piste d'activité choisie (mouvements élargis, périodes d'au moins N s : durées, pas de seuil) = état à
  part (AW par défaut), retirée du clustering. Noms proposés par CLASSEMENT des profils, clusters en
  trop = nom du plus proche ; l'utilisateur confirme / regroupe. Sortie : NOUVELLES pistes « Unsupervised
  hypnogram » + hypnodensité, couleurs reprises des états existants de même nom. Noms proposés
  d'après tonus, mouvement, puissance et SEF90 de l'EEG (rangs). Fenêtre gardée à la réouverture
  (même enregistrement) ; résultat enregistrable / rechargeable (`*_unsupervised.npz`, voir FORMAT.md) ;
  nuage coloré par cluster, par un hypnogramme existant (+ colonne état majoritaire) ou par une
  variable lisible (projection des variables : UMAP n'a pas de « chargements » comme l'ACP) ; bilan
  par cluster et par ÉTAT après regroupement (médianes : tonus, pouls, mouvement, posture, EEG…).
  Graphe à droite du nuage : spectre EEG ou DISTRIBUTION d'une mesure (violon + boîte +
  tous les points en nuage « sina », ≤ 1500 par groupe) par cluster, par état regroupé ou par état d'un
  hypnogramme existant. Retirer un hypnogramme propose de retirer aussi son hypnodensité (case cochée).
  Calcul PAR ÉTAPES (boutons 1 · Mesures, 2 · Réduction, 3 · Clustering, « Tout calculer ») : chaque
  étape garde ses réglages et n'est refaite que s'ils changent (ACP ↔ UMAP ou k changé : mesures non
  recalculées) ; la réduction s'affiche avant clustering (nuage gris ou coloré par hypnogramme /
  variable). Mesures en mémoire seulement ; Z + masque dans le .npz (re-clustering après chargement).
  Simplifié le 2026-12-04 (chaîne commune) : contexte (±5 s / ±30 s, case), continuité (5 s), fenêtre du
  pouls (8 s), voisins / distance min. d'UMAP (30 / 0) FIXES ; réglables : préréglage, normalisation,
  réduction, clusters, lissage HMM, contexte oui / non, notch, pouls, rééchantillonnage, activité.
  Réduction par défaut : ACP (UMAP en option, mémorisé). Voies traitées à LEUR fréquence (fenêtres
  placées sur le temps) ; rééchantillonnage commun = option décochée. Tableau des clusters réduit à
  la réassignation (pas de
  valeurs) ; distributions en graphe. Manuel § 10.7.
  Vérifié le 2026-12-05 (rats 1 et 4, voisins kNN des états manuels) : normalisation « tout sur la
  référence » neutre pour le non supervisé (±0,02) ; seul le QW se sépare mal ; poids : retirer la posture
  gagne 0,01–0,04 (non appliqué), EEG seul est pire.
  Posture : mêmes angles, même signe et mêmes noms (élévation / pitch, inclinaison latérale / roll /
  bank) que Signaux ▸ Accéléromètre (snoopy/core/derived.py).
- **Édition des hypnogrammes** (CŒUR, pas un plugin : `snoopy/scoring/hypnoedit.py` +
  `snoopy/gui/hypnoedit.py`, sous-menu Scorage ▸ Édition des hypnogrammes) : réassigner /
  fusionner des états (nouvel état possible), boucher les trous (état non scoré, durée max,
  voisines : même état des deux côtés / avant / après / moitié), fusionner les épisodes proches
  (pas à travers le non scoré par défaut), retirer les épisodes trop courts ; tout ou vue
  affichée ; résultat dans une NOUVELLE piste « <nom> (edited) » par défaut, ou la piste
  elle-même (Ctrl+Z, refusé si verrouillée) ; aperçu du nombre d'époques modifiées.
- **Comparer des scorages** (plugin `snoopy/plugins/scorecompare/`, Analyse ▸ Comparer des
  scorages ; même calcul que `tools/scoring_report.py`) : une référence (manuel) et des scorages
  comparés ; à la seconde ou par époque de la référence (état comparé = majorité des secondes,
  égalité : premier état) ; matrices de concordance, sensibilité, spécificité, VPP, F1, kappa ;
  autres .exp réunis par noms de pistes (lus seulement) ; états jamais scorés retirés ; rapport
  .md + .csv seulement à la demande.
- **Affichage des pistes de scorage** : clic droit sur la piste dans le panneau Voies (ombrage /
  bandeau / les deux, hauteur propre dans le bandeau en px, 1 px possible ; pas de couleur : celles des états, réglées dans leurs définitions) ;
  plus de liste des pistes dans Options ▸ Scorage (restent : hauteur commune, intensité de l'ombrage).
  Hauteurs mémorisées avec la vue (`track_heights`). **Layouts** (.pslayout) : voies (ordre,
  visibles, filtres, échelle Y) + navigateur (lignes, hauteurs, pistes) + pistes affichées et leur
  affichage. Menus du navigateur : cocher une piste ne ferme pas le menu.
- **Unités** : unité PHYSIQUE par voie (dans le .exp ; clic droit ▸ Unité ▸ Unité de la voie…, ou
  Fichier ▸ Informations ; voies calculées : déduite, `derived_unit`) ; PRÉFIXE d'affichage =
  choix de vue : par voie (`Lane.amp_unit` : auto / µ / m / aucun / k), sinon défaut de l'unité
  (Options ▸ Affichage ▸ Préfixe par unité : V µ, T µ, g aucun, autres auto). Unités sans préfixe
  (°C, %, °, dB, /min…) et voies SANS unité : valeur telle quelle (jamais de préfixe deviné).
  Unité écrite avec un préfixe (mV, µV, uV, nV, mg…) ou en casse différente (v = V, G = g) :
  reconnue (`display.parse_unit`), données converties pour le préfixe choisi ; l'unité écrite
  n'est jamais réécrite.
- **Affichage** : clic droit ▸ Affichage (superposer…), menu Vue (voir « Menus épurés »).
  Échelle automatique : fenêtre affichée,
  min − 5 % / max + 5 % de l'étendue. Sous-grille Y (voies / navigateur, menu Vue) : valeurs
  rondes ; navigateur : valeurs à droite, Hz du TF à gauche ; couleur discrète / noire / blanche
  (Options ▸ Affichage et ▸ Navigateur). Pas d'accélération OpenGL (retirée).
- **Menus épurés** (2026-12-04, contenu dicté par l'utilisateur) : Fichier = Ouvrir, Fermer, Importer
  des signaux ▸ (importeurs), Importer des vidéos, Récents, Informations, Layout ▸ (Enregistrer,
  Charger, Récents), Options, Quitter (conversion v1 : proposée à l'ouverture ; pas d'« Enregistrer
  l'affichage » : vue mémorisée à la fermeture). Vue = Panneaux ▸ (afficher / masquer), Clip,
  sous-grilles Y, Affichage du temps, Échelle automatique, Afficher toutes les voies, rien d'autre.
  Signaux = Liste des traitements (banque + chaîne de CHAQUE voie, voie choisie dans la liste :
  `FilterChainDialog(browse=True)`), Définition des bandes, Gestionnaire de groupes
  (+ actions des plugins s'il y en a) ; les traitements d'une voie : clic droit sur la voie.
  Scorage = Pistes actives, Gestionnaire des pistes, Définitions des événements, Édition des
  hypnogrammes (UNE entrée : la fenêtre à onglets), Importer ▸, Exporter ▸, Liste des événements,
  Annuler, Enregistrer. Power spectrum : plus dans Analyse, clic droit ▸ Spectral (+ Vue ▸ Panneaux).
- **Angles / activité** (clic droit sur 3 voies X, Y, Z) : élévation, roulis (bank) sur les
  signaux bruts, VeDBA = norme de (axe − moyenne glissante 2 s), voies dérivées existantes.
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
- **Import TDR** (plugin EXTERNE depuis le 2026-12-08 : dépôt snoopy.plugin, dossier `tdr/` ; n'utilise que l'API,
  `add_signal_group` ; 2026-12-05 ; Fichier ▸ Importer des signaux ▸ Ajouter des
  données TDR (profondeur, température) à un .exp) : CSV (ex. `W12_TD.csv` : `Date_Time,Temperature,Depth,
  Depth_Filt`, 1 Hz) CONVERTI une fois en `.bin` float32 dans `Bin/` du .exp (format .exp inchangé, lecture
  rapide en memmap ; le CSV n'est jamais touché), NOUVEAU groupe « Time-depth recorder » placé d'après
  l'heure du CSV (fuseau au choix, **UTC 0 par défaut** : horloge du TDR en temps universel, d'après le
  script Matlab `DisplayWeatherAndTDRMap.m` de l'utilisateur, 2026-12-07) ; un .bin par morceau régulier ;
  voies en anglais sans abréviation (« Depth filtered »), unités : profondeur en **m** (2026-12-07, d'après le script Matlab `DisplayWeatherAndTDRMap.m` : axe « Depth (m) », 0–100 ; remplace « bar » du 2026-12-05), température °C ; option « Seulement pendant
  l'enregistrement » ; ré-import du même CSV refusé ; même sauvegarde .bak et prolongation des
  hypnogrammes que l'ajout de .bin (`snoopy/io/expedit.py`, cœur, partagé avec phynitty).
- **Synchronisation générique** (2026-12-08 ; `snoopy/core/timesync.py` sans Qt + `snoopy/gui/sync.py`,
  Outils ▸ Synchronisation…) : n'importe quelle source (groupe d'acquisition, caméra, trace GPS, groupes
  ajoutés par plugin) ; repères MULTI-SOURCES (un repère = un événement marqué dans plusieurs sources, attaché
  au fichier de chaque source) ; référence choisie (ne bouge pas) ; par source : groupe entier ou fichier par
  fichier, décalage seul ou décalage + dérive linéaire ; dérive sur un groupe entier : intervalles entre
  fichiers corrigés aussi (option « Intervalles entre fichiers », cochée par défaut) ; groupes LIÉS
  (`SyncLink`, ex. AUX / IMU / EPHY du même enregistreur ; navigateur ▸ Lier à) recalés ensemble si la case
  est cochée ; le PREMIER groupe (référence du scorage) : décalage seul ; annuler le dernier recalage +
  retour à l'origine par source ; historique des recalages (30) gardé dans le .pysleep (`sync_undo`),
  annulable après une relance. Heures d'origine jamais modifiées (paramètres TimeShift / TimeScale /
  TimeAnchor / ScaleGaps dans le .exp). Vidéo à FICHIER TIMER + dérive : autorisée, les heures du timer sont
  étirées (dérive de l'horloge qui a écrit le timer) ; fichier par fichier pour les signaux : décalage seul.
- **Orientation 3D (IMU)** (plugin EXTERNE `imu3d`, dépôt snoopy.plugin, 2026-12-08) : panneau 3D du
  logger au curseur + voies d'angles (« Roll », « Pitch », « Heading », « Tilt from vertical ») ; mêmes
  conventions que Signaux ▸ Accéléromètre (roll = atan2(ay, az), pitch = atan2(−ax, √(ay²+az²))) ; cap
  0–360° depuis le nord magnétique ; axes : voie + signe par axe, voies « … cal » proposées d'abord.
  Référence au curseur (moyenne ± 0,5 s) : « mise à plat » (défaut, cap réel gardé) ou « tout à zéro ».
  Phase 1 : accéléromètre (+ magnétomètre), sans mémoire (calcul à la volée). Modèles 3D STL (binaire
  little endian ou texte) / OBJ : lus sans dépendance, simplifiés au-delà de 150 000 faces, rotations par
  90° pour aligner sur les axes du logger ; chemin + rotation dans le .pysleep, dernier modèle proposé aux
  autres enregistrements ; le fichier du modèle n'est jamais modifié. Phase 2 : gyroscope (case
  « Gyroscope (fusion) », deviné d'après le nom) : filtre de Mahony (numba, sans cache disque de numba :
  le nom du module change entre SnooPy et les tests), gains Réactif / Équilibré (défaut) / Lisse ; calculé
  UNE fois sur tout l'enregistrement dans un fil de fond, quaternions int16 dans `app.cache_dir()` (clé :
  .exp + date, voies, signes, gain) ; voies « imu3d.fused » ; biais du gyroscope = médiane des secondes
  immobiles, le terme intégral corrige le reste. Sans gyroscope : calcul instantané (phase 1). API ajoutée
  pour lui : `add_combine` (+ `index=True`), `recording_state` (clé `plugin_state` du .pysleep),
  `save_view`, `channel(spec)`, `cache_dir`.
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
- **Plugins hors de SnooPy** (2026-12-08) : dépôt séparé https://github.com/palibourel0/snoopy.plugin
  (local `D:\Python\snoopy.plugin`, à côté de SnooPy ; un dossier par plugin + tests ; développement avec
  `SNOOPY_PLUGIN_PATH`). Un plugin n'importe QUE `snoopy.plugin` (API élargie : pistes, fichiers, temps,
  voies, thème) ; `tests/test_plugin_api.py` le vérifie pour les plugins fournis, sauf ceux « du cœur »
  (`CORE_INTERNAL` : autoscore, microarousal, unsupervised, phynitty, gps, statespectrum, videogen),
  qui restent dans SnooPy. Une fonction interne utile à un plugin : l'ajouter à `snoopy.plugin` (ne plus la
  casser sans changer `API_VERSION`). Distribution : Outils ▸ Plugins ▸ Installer un plugin (.zip) (plugin
  seul ou archive du dépôt ; ancienne version gardée dans `%APPDATA%\SnooPy\plugins_backup`).
- **Nom : SnooPy** (anciennement PySleep, renommé le 2026-12-02) : paquet `snoopy`,
  `python -m snoopy`, `SnooPy.exe`, réglages QSettings `SnooPy/SnooPy` (recopiés depuis
  `PySleep/PySleep` au premier démarrage, anciens conservés). Inchangés pour la
  compatibilité : identifiants de format (`.pysleep`, en-têtes `# PySleep events…`,
  `pysleep-imu-calibration`, clé `"pysleep"`), dossiers `%LOCALAPPDATA%\PySleep\…`,
  environnement conda `pysleep`, dépôt GitHub. Les modèles de scorage enregistrés sous
  `pysleep.*` se rechargent (`_ModelUnpickler`).
- **Noms des .H créés** : `<nom de la piste>_<heure de la première époque>.H` (format des
  .bin, `AAAA-MM-JJ_HH-MM-SS-mmm` ; époque alignée sur la grille ancrée à minuit, PAS l'heure
  du .bin) ; `io.exp.h_file_name`, aussi pour les .H ajoutés avec des .bin.
