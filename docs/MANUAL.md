# SnooPy — Manuel d'utilisation

*Version 0.9.7. Ce manuel suit le code : il est mis à jour à chaque changement de
fonctionnalité (voir « Mettre à jour ce manuel » à la fin). Les captures d'écran sont
prises sur un vrai enregistrement (éléphant de mer, 26ses04 : EEG, EMG, ECG, accéléromètre,
magnétomètre, gyroscope, vidéo).*

SnooPy sert à **visualiser**, **scorer** et **analyser** des enregistrements longs
(plusieurs jours) d'électrophysiologie et de capteurs (EEG, EMG, accéléromètre,
température, GPS…) avec leurs **vidéos**. Il remplace SlipAnalysis (MATLAB) et relit ses
fichiers. Les données ne sont jamais chargées entièrement en mémoire : on passe de la
seconde à la semaine sans attente.

L'interface est en anglais ou en français (**Fichier ▸ Options… ▸ Général ▸ Langue**,
appliqué au prochain démarrage). Ce manuel nomme les menus en français, avec le nom
anglais entre parenthèses la première fois. **Aide ▸ Manuel d'utilisation** ouvre le
manuel dans la langue de l'interface (version anglaise : `MANUAL_en.md` / `.pdf`).

---

## 1. Installer et lancer

**Avec Python (poste de développement).** Une fois l'environnement conda `pysleep` créé
(voir le README) : double-clic sur **`SnooPy.bat`**, ou glisser un `.exp` / `.edf` sur
ce fichier pour l'ouvrir directement.

**Version autonome (sans Python).** Décompresser `SnooPy-<version>-win64.zip` et lancer
`SnooPy.exe`. Pour construire cette version : `Build_SnooPy.bat` (PyInstaller). **Fermer
SnooPy.exe avant de reconstruire**, sinon ses fichiers sont verrouillés et la
construction s'arrête.

**Ancien nom.** SnooPy s'appelait PySleep. Au premier démarrage, ses réglages (fichiers
récents, layouts, espaces de travail, options des outils) sont repris ; les fichiers
existants (`.pysleep`, `Events/`, modèles de scorage automatique) s'ouvrent sans
changement.

## 2. Les fichiers

| Fichier | Contenu | Qui l'écrit |
|---|---|---|
| `*.bin` + `*.cfg` | données brutes du logger (Phynitty) | l'enregistreur — **jamais modifiés** |
| vidéos (`.avi`, `.mp4`…) + `_Timers.txt` | images et horodatage | la caméra — **jamais modifiées** |
| `<nom>.exp` | description de l'enregistrement : groupes d'acquisition, voies, vidéos, fuseau horaire, recalages | import, ajout de .bin, Informations, Synchronisation |
| `<nom>.exp.before_append_<date>.bak` | copie du `.exp` faite avant d'y ajouter des `.bin` | Fichier ▸ Importer des signaux ▸ Ajouter des fichiers .bin à un .exp |
| `*.pscalib` | une calibration IMU (accéléromètre, magnétomètre, gyroscope) et, si elle est définie, la position de référence du logger ; réutilisable | Outils ▸ Calibration IMU |
| `Events/*.epochs.tsv`, `*.events.tsv`, `*.markers.tsv` | le scorage : une piste par fichier, avec ses états (`*.density.tsv` : hypnodensité d'un scorage automatique) | Ctrl+S, sauvegarde automatique, outils de scorage automatique |
| `<nom>_autoscored.exp` | un enregistrement scoré automatiquement dans un nouveau fichier (mêmes données) | Outils ▸ Scorage automatique |
| `<nom>.pysleep` | l'analyse : ordre et réglages des voies, prétraitements, groupes d'affichage, lignes du navigateur, repères et historique de synchronisation, réglages des plugins (orientation 3D…) | automatique |

Les données ne sont **jamais copiées ni déplacées** : le `.exp` mémorise leur chemin.
Tout **export** (définitions d'états, layouts, CSV des pistes, spectres par état,
quantification, artefacts, vidéos générées) propose par défaut **le dossier du `.exp`
ouvert**.
Le dossier `Events/` et le `.pysleep` sont à côté du `.exp` et voyagent avec lui. La
disposition des fenêtres et la position dans l'enregistrement sont propres à chaque PC
(`%LOCALAPPDATA%\PySleep\views`). Détail des formats : [FORMAT.md](FORMAT.md).

### Organisation conseillée des dossiers

Un dossier par enregistrement :

```
Rat1/
├── Rat1.exp          description de l'enregistrement
├── Rat1.pysleep      affichage et analyse
├── Signals/          signaux (.bin)
├── Video/            vidéos et fichiers _Timers.txt
├── GPS/              traces GPS (.gps.tsv)
├── Events/           scorage
└── Originals/        facultatif : fichiers d'origine (.cfg, CSV importés, .boris…)
```

C'est un conseil, pas une obligation : le `.exp` contient le chemin de chaque fichier de signaux
et de chaque vidéo, qui peuvent donc être dans n'importe quel dossier ou sur un autre disque.
SnooPy ne déplace aucun fichier. Il crée lui-même `Events/`, `GPS/` et, pour les signaux qu'il
convertit (CSV…), `Signals/` ; si un dossier `Bin/` (ancien nom) existe déjà à côté du `.exp`, il
continue à l'utiliser. Si tout est dans le dossier du `.exp`, les chemins sont relatifs : on peut
déplacer ou copier le dossier entier sur un autre PC. Après avoir déplacé ou renommé soi-même un
dossier de signaux ou de vidéos, il faut corriger son chemin (`FileDir`) dans le `.exp`.

## 3. La fenêtre principale

![Fenêtre principale : voies à gauche, signaux au centre, vidéo et scorage à droite, navigateur en bas](manual/img/main.png)

- **Barre d'outils** (en haut) : début / époque précédente / durée de fenêtre / époque
  suivante / fin, lecture ▶ et vitesse, son, **Auto** (échelle automatique), − / +
  (amplitude), **Clip**, mode d'heure, champ **Aller à…** (`hh:mm[:ss]` ou date).
- **Voies** (*Channels*, à gauche) : pistes de scorage et liste des voies.
- **Signaux** (au centre) : les voies empilées ; au-dessus, le **bandeau** (une ligne par
  hypnogramme, piste d'événements ou de marqueurs affichée en bandeau, dans l'ordre de la
  liste des pistes, **son nom à gauche**, coupé au milieu s'il est trop long) ; l'époque
  courante encadrée en orange, l'échelle de chaque voie à droite (ses limites aux bords
  exacts de la bande).
- **Vidéo** et **Scorage** (*Scoring*, à droite).
- **Navigateur** (en bas) : tout l'enregistrement.
- **Barre d'état** (en bas) : fichier, nombre de groupes et de voies, durée, heure du
  curseur, plage affichée.

Chaque panneau se déplace, se détache ou se ferme ; **Vue ▸ Panneaux** les réaffiche
(Navigateur, Scorage, Voies, GPS, Power spectrum, Vidéo, Liste des événements, Orientation
3D). Clic droit sur le titre d'un panneau ▸ *Déplacer vers* le place (gauche, droite, haut,
bas, détaché). La disposition est mémorisée avec la vue.

![Menu Vue](manual/img/menu_vue.png)

## 4. Ouvrir ou importer un enregistrement

### 4.1 Ouvrir
**Fichier ▸ Ouvrir…** (Ctrl+O) : un `.exp` (v2) ou un `.edf`. **Fichier ▸ Récents**
rouvre les derniers fichiers. À la réouverture, SnooPy retrouve la vue, les réglages des
voies, les groupes d'affichage et les pistes de scorage.

**Fichier ▸ Fermer l'enregistrement** (Ctrl+W) : propose d'enregistrer le scorage
modifié, mémorise la vue, puis laisse une fenêtre vide (comme au démarrage).

### 4.2 Importer des données Phynitty (.bin + .cfg)
**Fichier ▸ Importer des signaux ▸ Importer (Phynitty : .bin + .cfg)…** (Ctrl+I) crée un `.exp` v2 :

![Import Phynitty](manual/img/import_phynitty.png)

1. **Dossier des fichiers .bin** et **fichier de configuration** (`.cfg`) : le tableau
   montre les groupes d'acquisition trouvés (fréquence, voies, nombre de fichiers,
   durée).
2. **Vidéos (optionnel)** : *Ajouter…* les fichiers. La colonne **Groupe vidéo** (une
   caméra) est proposée d'après le nom (`cam1` → `Cam1`) et se modifie dans la liste ;
   *Groupe par défaut* sert quand le nom ne dit rien.
3. **Fichier .exp v2 créé** : proposé à la racine commune des fichiers. Option : créer un
   hypnogramme vide (durée d'époque), ouvrir après l'import.

L'import **crée toujours un `.exp`** : il n'ajoute rien à l'enregistrement ouvert. Le nom
proposé dépend des données (`<préfixe>_<date de début>.exp`) : d'autres `.bin` donnent un
autre `.exp`. Réimporter les mêmes données propose de **remplacer** le `.exp` existant ;
il garde alors son identifiant, donc le scorage déjà fait (`Events/`) et l'analyse
(`.pysleep`) restent rattachés. Les réglages faits depuis dans *Informations sur
l'enregistrement* et les recalages vidéo du `.exp` remplacé sont, eux, repris de zéro.
Pour **compléter** un `.exp` déjà créé, voir ci-dessous.

#### Ajouter des fichiers .bin à un .exp existant
**Fichier ▸ Importer des signaux ▸ Ajouter des fichiers .bin à un .exp…** (ou le bouton **Ajouter à un .exp
existant…** de la fenêtre d'import) : le `.exp` ouvert est proposé ; *Ajouter…* choisit
les `.bin`. Comme à l'import, l'heure de début de chaque fichier vient de son nom
(`…_Imu_AAAA-MM-JJ_hh-mm-ss-mmm.bin`) et sa durée de sa taille. La **configuration des
nouveaux fichiers** (`.cfg` / CSV) est cherchée dans leur dossier (ou son parent), sinon
c'est celle de l'enregistrement ; on peut en choisir une autre.

**Ranger les fichiers** :
- **À la suite du groupe existant du même type** (enregistrement prolongé : sessions
  suivantes) : chaque fichier est rangé par heure dans son groupe (Ephy, Aux, Imu, Oxym).
  Refusés, avec un message : groupe absent, taille incompatible avec ses voies et son
  type, configuration différente (fréquence, voies, type), fichier déjà présent,
  **chevauchement** avec un fichier du groupe. Un autre préfixe (autre animal ?) est
  seulement signalé.
- **Dans un nouveau groupe** (autre enregistreur, enregistré **en même temps**) : un
  groupe d'acquisition est créé avec la fréquence, les voies (et leurs noms) et le type de
  la configuration ; son nom est proposé (« Imu 2 ») et modifiable. Chevaucher les autres
  groupes est alors normal ; seuls les fichiers ajoutés ne doivent pas se chevaucher entre
  eux. Ses voies s'ajoutent à la vue, à la suite des autres.

Le nouveau groupe est **choisi automatiquement**, raison affichée, si la configuration
diffère du groupe existant, si les fichiers le chevauchent dans le temps, ou s'il n'y a
pas de groupe de ce type ; on peut toujours changer de choix. Un décalage d'horloge entre
les deux enregistreurs se corrige ensuite par le **recalage** du groupe (navigateur : le
déverrouiller puis glisser sa ligne, § 9).

Les `.bin` ne sont ni copiés, ni déplacés, ni modifiés. Le `.exp` est réécrit après une
copie `<nom>.exp.before_append_<date>.bak`. Les **hypnogrammes** sont prolongés sur les
nouveaux fichiers (époques non scorées) ; le scorage déjà fait reste à la même heure.
L'enregistrement ouvert est d'abord enregistré (scorage, vue), puis rouvert. Si les
nouveaux fichiers commencent avant l'enregistrement, son début est avancé (signalé).

### 4.3 Convertir un ancien .exp (SlipAnalysis v1)
À l'ouverture d'un ancien `.exp` (*Fichier ▸ Ouvrir…*), SnooPy propose de le convertir
au format SnooPy. Fenêtre de conversion : choisir ce que l'on reprend (vidéos,
hypnogramme, liste d'états) et le nom du nouveau `.exp`, proposé **dans le même dossier**
que l'ancien (`<nom>_v2.exp` ; un fichier nommé seulement `.exp` prend le nom de son
dossier). L'ancien fichier n'est pas modifié.

### 4.4 Informations sur l'enregistrement
**Fichier ▸ Informations sur l'enregistrement…** (Ctrl+Maj+I) : ce que décrit le `.exp`,
et ce qu'on peut y corriger : fuseau horaire / horloge, nom, noms et fréquences des
groupes, noms et unités des voies. Seul le `.exp` est réécrit.

![Informations sur l'enregistrement](manual/img/recinfo.png)

### 4.5 Ajouter ou retirer des vidéos
**Fichier ▸ Importer des vidéos…** :

![Gestionnaire de vidéos](manual/img/videos.png)

- **Ajouter des fichiers…** : pour chaque vidéo, le début vient du fichier
  `_Timers.txt` s'il existe (il fait alors foi : début et cadence grisés), sinon de la
  date dans le nom de fichier. La cadence (images/s) se corrige ligne par ligne ou
  *Appliquer à tous*.
- **Groupe vidéo** : chaque nouvelle vidéo va dans le groupe (caméra) choisi ; taper un
  nouveau nom crée le groupe. Une caméra = une ligne dans le navigateur et une image
  dans le panneau Vidéo.
- **Retirer** : enlève les vidéos sélectionnées de l'enregistrement (les fichiers restent
  sur le disque).
- Rien n'est copié. Recaler ensuite : voir § 9.

### 4.6 GPS
**GPS ▸ Importer une trace GPS (CSV)…** : choix des colonnes (temps, latitude,
longitude…) et du fuseau horaire. Chaque trace a ensuite son sous-menu : *Référence
horaire du fichier…* (décalage UTC) et *Retirer…*. Le panneau **GPS** affiche la position
à l'instant du curseur. Dans le **navigateur**, une ligne « ⌖ nom » par trace montre où
le fichier a des positions (la barre s'interrompt après 2 min sans position).

## 5. Naviguer

### 5.1 Dans les signaux
| Action | Effet |
|---|---|
| Molette | époque suivante / précédente, un cran = une époque (le curseur et le cadre orange de l'époque gardent leur place à l'écran) |
| Alt + molette | fenêtre suivante / précédente |
| Ctrl + molette | zoom temporel |
| Maj + molette | amplitude |
| Glisser dans les tracés | se déplacer |
| Clic | placer le curseur |
| ← / → | époque précédente / suivante |
| Ctrl + ← / → | fenêtre précédente / suivante (même chose : le cadre de l'époque garde sa place) |
| Maj + ← / → | petit pas |
| + / − | durée de fenêtre |
| ↑ / ↓ | amplitude × 2 / ÷ 2 |
| PgUp / PgDn | fichier précédent / suivant |
| Début / Fin | début / fin de l'enregistrement |
| Alt + E | fenêtre = une époque |
| Alt + A | échelle automatique |
| Alt + C | clip (écrête les tracés à leur bande) |
| Alt + T | mode d'heure suivant |
| Ctrl + G | aller à un instant (champ *Aller à…*) |
| Espace | lecture / pause |

**Mode d'heure** (liste de la barre d'outils, ou **Vue ▸ Affichage du temps**) : heure
d'horloge, ou temps depuis le début (h:min:s, heures, minutes, secondes). Le champ
**Aller à…** (Ctrl+G) accepte un instant dans ce format (`hh:mm[:ss]`, une date, ou un
nombre d'heures, minutes… selon le mode). **Unité d'affichage** : préfixe par défaut de
chaque unité dans *Fichier ▸ Options… ▸ Affichage ▸ Préfixe par unité* (µV, mV…) ; une voie
peut avoir le sien (clic droit ▸ *Affichage ▸ Unité*).

### 5.2 Le navigateur

![Navigateur : hypnogramme, fichiers de données, vidéos](manual/img/panel_navigator.png)

Le navigateur montre tout l'enregistrement : en haut chaque hypnogramme (bandeau de
couleur et marches ; une **hypnodensité** en probabilités empilées), puis les pistes
d'événements, les fichiers de données de chaque groupe d'acquisition (les trous sont
visibles), une ligne par caméra et une ligne par trace GPS.

- **Zone claire** = fenêtre affichée : la glisser déplace la vue ; tirer un bord l'étire
  (Ctrl + glisser si la zone est étroite).
- **Clic** : centrer la vue ; **molette** : défiler dans le temps ; **Ctrl + molette** :
  zoom de la frise autour de la souris (comme dans les signaux) ; **double-clic** : tout
  voir.
- **Hauteur** : tirer le bord du panneau ; les lignes s'étirent (minimum : la hauteur
  naturelle du contenu).
- **Hauteur de chaque ligne** : clic droit ▸ *Hauteur des lignes…* :
  une hauteur en px par ligne (bandeau et marches de chaque hypnogramme, chaque piste
  d'événements / marqueurs, fichiers de données, vidéos), appliquée en direct ;
  *Hauteurs par défaut* revient à 16 px par piste. Utile pour une piste dont les états
  se chevauchent (un état par tranche de hauteur). Mémorisé avec la vue (`.pysleep`).
- **Clic droit ▸ Ajouter une ligne…** : ajouter une ligne d'aperçu (temps-fréquence de
  toute une voie, ou une voie en courbe / en code couleur : température, lumière…) ; sur
  une ligne d'aperçu : *Modifier…*, *Monter*, *Descendre*, *Supprimer la ligne*.
- **Clic droit ▸ Afficher dans le navigateur** : quelles pistes y figurent (une case par
  piste : par exemple l'hypnogramme automatique, son hypnodensité, ou les deux) et quelles
  lignes (couleurs et marches des hypnogrammes, fichiers, vidéos, GPS, sous-grille Y).
- Les zones non scorées de l'hypnogramme sont vides : c'est normal tant qu'on n'a pas
  scoré cette partie.

## 6. Les voies et leur affichage

### 6.1 Le panneau Voies

![Panneau Voies : pistes de scorage en haut, voies en dessous](manual/img/panel_channels.png)

- **Case à cocher** : afficher / masquer la voie. Champ *Filtrer…* : par nom ;
  *Tout* / *Aucune*.
- **Glisser-déposer** : ordre des voies (aussi dans les noms à gauche des tracés).
- **Clic** : sélectionner ; **Ctrl + clic** : sélection multiple (le menu de combinaison
  s'ouvre au relâchement de Ctrl) ; **Ctrl + A** / **Échap** : tout / rien.
- **Double-clic** ou **F2** : renommer ; **clic droit** : menu de la voie.
- **Double-clic sur l'échelle de droite** : plage d'affichage (min / max, unité).
- *Vue ▸ Afficher toutes les voies* réaffiche les voies masquées.

### 6.2 Traiter les voies (clic droit)
Les traitements s'appliquent aux **voies sélectionnées** (clic, Ctrl + clic) : **clic droit**
sur une voie (dans les tracés ou le panneau Voies) ouvre leur menu :

- *Renommer…* (F2), *Dupliquer*, *Masquer*, *Supprimer* (voies calculées), *Séparer les
  traces* (voie superposée) ;
- **Affichage** : *Plage* (plage d'affichage, plage d'origine, échelle automatique), mode
  (tracé ou carte d'intensité ; aires empilées pour une voie à plusieurs tracés), **Unité**,
  **Hauteur de la voie** (×0,5 à ×6), *Superposer sur un même axe* (≥ 2 voies), **Couleur** ;
- **Groupe d'affichage** (§ 6.3) ;
- **Chaîne de prétraitement…**, **Combiner** (≥ 2 voies), **Angles / activité (X, Y, Z)**
  (3 voies), **Spectral**, **Taux** (ci-dessous).

**Chaîne de prétraitement…** — filtres appliqués à la voie à l'affichage (les données ne
changent pas) : passe-haut, passe-bas, passe-bande, coupe-bande, notch, retrait de la
composante continue, moyenne ou RMS glissante, redressement, amplitude de Hilbert. Les
filtres viennent de la **banque de prétraitements** (filtres nommés, réutilisables ;
*Signaux ▸ Liste des traitements…* les montre tous) ; ↑ ↓ règlent l'ordre.

![Chaîne de prétraitement](manual/img/preproc.png)

**Spectral ▸ Puissance / amplitude de bande…** — crée une voie calculée : puissance ou
amplitude d'une bande (delta, thêta… ou bornes libres), méthode (Hilbert, RMS) et fenêtre
glissante. Les réglages s'appliquent en direct ; *Annuler* retire la voie.
**Spectral ▸ Toutes les bandes (aires empilées)** : la puissance de chaque bande définie,
en % du total.

![Puissance / amplitude de bande](manual/img/band.png)

**Spectral ▸ Spectrogramme…** — voie temps-fréquence : multitaper (MTT), STFT, Welch,
ondelettes (Morlet, Paul…), superlets ; fréquences, fenêtre, pas, palette de couleurs. Le
calcul se fait en tâche de fond. **Spectral ▸ Fréquence instantanée…** : fréquence (Hz)
dans une bande, réglages en direct. **Spectral ▸ Power spectrum** : ouvre le panneau
(§ 6.4).

![Spectrogramme](manual/img/spectrogram.png)

**Taux ▸ Taux de franchissement de seuil…** (respiration, battements…) et **Taux ▸
Intervalle entre pics…** (entre deux pics successifs : leur intervalle, ou la fréquence
instantanée 1 / intervalle) : nouvelle voie, seuil proposé d'après la portion visible,
réglages en direct. Filtrer la voie avant (chaîne de prétraitement) rend la détection plus
sûre.

**Combiner** (≥ 2 voies) — différence A − B ou B − A (A = la 1re voie cliquée), norme
√(Σx²) (ex. accéléromètre X Y Z), moyenne, somme. Le résultat est une nouvelle voie ; la
voie d'origine reste.

Le menu **Signaux** (*Signals*) ne contient que *Liste des traitements…*, *Définition des
bandes de fréquence…* (les bandes nommées, delta 0,5–4 Hz…, utilisées partout : puissance
de bande, spectres, power spectrum) et *Gestionnaire de groupes…* (§ 6.3), plus les
traitements ajoutés par des plugins.

![Menu Signaux](manual/img/menu_signaux.png)

#### Accéléromètre : élévation, inclinaison latérale, VeDBA
Sélectionner les **3 voies X, Y, Z** d'un accéléromètre (cliquer dans cet ordre), clic droit
▸ **Angles / activité (X, Y, Z)** : *Élévation (pitch)*, *Inclinaison latérale (roll / bank)*,
*VeDBA*, ou *Les trois*. Chaque calcul crée une nouvelle voie (les données ne changent pas).
Les voies calibrées « … cal » (§ 10.6) peuvent servir de X, Y, Z.

Les angles sont calculés sur les signaux **bruts** (aucun filtre) : ils ne sont justes que si
l'accéléromètre ne mesure que la gravité (animal immobile ou mouvement lent). Pendant un
mouvement, l'accélération dynamique s'ajoute et l'angle n'a plus de sens.

| Voie | Calcul, à chaque échantillon | Plage |
|---|---|---|
| Élévation (pitch) | atan2(−X, √(Y² + Z²)), en degrés : angle de l'axe X avec l'horizontale | −90° à +90° |
| Inclinaison latérale (roll / bank) | atan2(Y, Z), en degrés : rotation autour de l'axe X | −180° à +180° |
| VeDBA | √(dX² + dY² + dZ²), avec d = axe − sa moyenne glissante centrée sur 2 s | ≥ 0, en g |

Le signe des angles dépend de l'orientation du boîtier sur l'animal et de la convention du
capteur : le vérifier sur une posture connue (animal à plat : élévation et inclinaison
proches de 0°).

**VeDBA** (*vectorial dynamic body acceleration*) : norme de l'accélération **dynamique**.
La composante continue (gravité, posture) est retirée axe par axe :

    d(t) = A(t) − moyenne de A sur [t − T/2, t + T/2]        T = 2 s
    VeDBA(t) = √(dX² + dY² + dZ²)

- **Moyenne glissante rectangulaire, centrée** : T × fs échantillons, de même poids (200
  pour 2 s à 100 Hz), autant avant qu'après. Pas de retard, mais un mouvement brusque est
  étalé d'environ ±T/2. Aux bords de l'enregistrement, la première et la dernière valeur
  sont répétées.
- **Effet de filtre** : soustraire cette moyenne revient à un passe-haut doux. La coupure à
  −3 dB est vers 0,76 / T (environ 0,4 Hz pour 2 s, 0,8 Hz pour 1 s, 0,15 Hz pour 5 s),
  avec un léger dépassement (jusqu'à environ +22 %) vers 1,43 / T (0,7 Hz pour 2 s). La gravité et les
  changements de posture disparaissent ; un T plus court ne garde que les mouvements plus
  rapides.
- **Détection de l'activité** (Outils ▸ Détection de l'activité) : même calcul, avec T
  réglable (*VeDBA : moyenne glissante*, 2 s par défaut, 0,1 à 20 s), puis la VeDBA est
  **moyennée sur chaque pas de 0,1 s** avant d'être comparée au seuil. Les mouvements
  séparés de moins de 0,3 s (réglable) sont réunis. La piste d'événements paraît donc
  moins « nerveuse » que la voie VeDBA, qui montre chaque échantillon. La fenêtre affiche
  le calcul avec les valeurs choisies. **Par défaut : seuil fixé à 0,05 g, mouvements d'au
  moins 1 s** (choisi sur 5 rats : l'éveil actif / calme ainsi défini concorde avec le scorage
  manuel à kappa 0,87, contre 0,67 avec le seuil appris sur le bruit de fond, trop bas).
  *Seuil appris (bruit de fond + sensibilité)* reste proposé.

### 6.3 Groupes d'affichage
Un **groupe d'affichage** (EEG, EMG, Accéléro…) réunit des voies qui partagent couleur,
plage d'affichage et chaîne de prétraitement : régler le groupe règle toutes ses voies,
et une voie ajoutée au groupe reçoit aussitôt ses réglages.

- Clic droit sur les voies ▸ **Groupe d'affichage** : *Nouveau groupe avec la sélection…*,
  *Ajouter au groupe*, *Retirer du groupe*.
- **Signaux ▸ Gestionnaire de groupes…** : créer, renommer, colorer, régler.

![Gestionnaire des groupes d'affichage](manual/img/groups.png)

Les groupes sont enregistrés dans le `.pysleep` et retrouvés à la réouverture.

### 6.4 Power spectrum
Le panneau **Power spectrum** (**Vue ▸ Panneaux**, ou clic droit ▸ *Spectral ▸ Power
spectrum*) montre la densité spectrale de la voie
sélectionnée sur la fenêtre affichée, avec la puissance par bande (absolue / relative).

### 6.5 Layouts (montages)
**Fichier ▸ Layout** — *Enregistrer…* (Ctrl+Maj+L) / *Charger…* (Ctrl+L) / *Récents* :
réutiliser l'ordre, la visibilité, les échelles et les
traitements des voies sur un autre enregistrement du même type.

## 7. Scorer

### 7.1 Pistes et états
Le scorage est rangé en **pistes**, chacune dans son fichier du dossier `Events/` :

| Type | Contenu | Exemple |
|---|---|---|
| **Époques** (hypnogramme) | un état par époque (30 s…) | AW, QW, LV-SWS, HV-SWS, REM |
| **Événements** | intervalles début–fin, éventuellement sur une voie, avec commentaire | mouvement, artefact, plongée |
| **Marqueurs** | instants | stimulus, repère |

Chaque piste a sa **liste d'états** (code, nom, **touche**, couleur, description,
catégorie). Le panneau **Scorage** montre les états de la piste active et leur
pourcentage :

![Panneau Scorage : états de l'hypnogramme, touches et pourcentages](manual/img/panel_scoring.png)

*+ état* / *− état* modifient la liste ; le menu ▾ de la piste donne accès à ses
réglages. Le **cadenas** d'une piste (panneau Voies) la protège : ni touche, ni souris
ne la modifient tant qu'il est fermé (utile pour un scorage terminé ou automatique).
La **case œil** affiche ou masque la piste dans les signaux.

### 7.2 Pistes actives
- **Un seul hypnogramme actif** à la fois : celui que les touches scorent, dont l'époque
  courante est encadrée en orange.
- En plus, des **pistes d'événements / marqueurs armées** : leurs touches créent des
  événements en même temps.
- Choisir : **Scorage ▸ Pistes actives (clavier)**, ou les cases en haut du panneau
  Voies.

### 7.3 Scorer un hypnogramme
- **Touche d'un état** : score l'époque sous le curseur, puis avance à la suivante (le
  curseur se place au milieu de l'époque). Maintenir la touche score les époques
  suivantes en continu.
- **Retour arrière** : efface l'époque précédente et y revient (l'inverse d'une touche
  d'état) ; maintenir la touche recule en continu.
- **Ctrl + Maj + touche d'un état** : toute la fenêtre affichée prend cet état (une seule
  étape d'annulation ; la vue ne bouge pas).
- Les touches de scorage passent avant les raccourcis sans modificateur (ex. « + »).
- **Alt + E** : fenêtre d'une époque.
- On peut scorer **pendant la lecture** (Espace) : la touche score l'époque en cours.
- **Ctrl + Z** : annuler ; **Ctrl + S** : enregistrer (voir aussi la sauvegarde
  automatique, § 7.10).
- **Plusieurs hypnogrammes** affichés en bandeau sont empilés (une ligne chacun, avec
  son nom à gauche) : on compare par exemple le scorage manuel et le scorage
  automatique.

**Scorage ▸ Édition des hypnogrammes…** : retouches en série d'un hypnogramme, sur *Tout
l'enregistrement* ou la *Vue affichée* : **Réassigner / fusionner** des états (plusieurs
états vers un même état), **Boucher les trous** (les plages d'un état, en général non
scoré, jusqu'à une durée maximale, prennent un état choisi), **Épisodes proches** (deux
épisodes d'un état séparés d'au plus un écart sont réunis), **Épisodes courts** (les
épisodes d'un état d'au plus une durée prennent l'état de leurs voisins). Résultat dans une
**nouvelle piste** (« … (edited) », par défaut) ou dans *Cette piste* (Ctrl+Z annule ;
refusé si la piste est verrouillée).

### 7.4 Événements et marqueurs
**Au clavier** (pistes d'événements ou de marqueurs armées, § 7.2), comme dans BORIS :
- **touche d'un état d'événement** : ouvre l'événement au curseur ; la **même touche** le
  ferme (l'événement est créé). Plusieurs états peuvent rester ouverts ensemble si la
  piste permet les chevauchements ; sinon, ouvrir un état ferme le précédent.
  **Échap** abandonne un événement ouvert ;
- **touche d'un état de marqueur** : un marqueur au curseur.

**À la souris** :
- **Maj + glisser** sur les tracés : nouvel événement de l'état courant (une touche
  d'état change l'état courant). Sur une voie, l'événement est rattaché à cette voie.
- **Maj + clic** : marqueur.
- **Maj + clic droit** (ou clic droit ▸ Supprimer) : supprimer.
- Les événements qui se chevauchent sont affichés chacun dans sa tranche de hauteur
  (un état = une tranche).

### 7.5 Liste des événements
**Scorage ▸ Liste des événements…** (Ctrl+E), panneau ancrable :

![Liste des événements](manual/img/panel_eventlist.png)

Tous les événements et marqueurs, triables, filtrés par piste et par état. **Clic** :
aller à l'événement ; **double-clic** sur une cellule : modifier (état, début, fin,
durée, voie, commentaire) ; **Suppr** : supprimer ; Ctrl+Z annule. Rapide même avec
des dizaines de milliers d'événements.

### 7.6 Gestionnaire des pistes
**Scorage ▸ Gestionnaire des pistes d'événements…** (Ctrl+T) :

![Gestionnaire des pistes](manual/img/tracks.png)

*Nouvelle…*, *Rendre active*, *Renommer…*, *Durée d'époque…*, *Propriétés…*,
**Décaler les temps…** (corriger un décalage horaire d'une piste importée), *Dupliquer*,
*Supprimer…*.

### 7.7 Définitions des événements et préréglages
**Scorage ▸ Définitions des événements…** : les états de toutes les pistes dans une seule
fenêtre, modifiables directement (code, nom, touche, couleur, description, catégorie).
Un code modifié l'est aussi dans les données déjà scorées. Rien n'est appliqué avant
*OK* / *Appliquer*.

![Définitions des événements](manual/img/eventdefs.png)


**Définition de piste ≠ préréglage.** Les états d'une piste sont enregistrés **dans son
fichier** (local à l'enregistrement). Un **préréglage** est une liste d'états mise dans
la bibliothèque de SnooPy pour créer d'autres pistes sur d'autres enregistrements :
on l'enregistre **volontairement** (*Enregistrer…* dans cette fenêtre, ou la case
« Enregistrer aussi ces états comme définition » à l'import). Importer un hypnogramme ne
remplit plus la bibliothèque. Préréglages exportables (`.psstates`) pour les
transporter sur un autre PC.

### 7.8 Importer du scorage
**Scorage ▸ Importer** :
- **Hypnogramme (.exp)…** : hypnogrammes d'un autre `.exp` (SlipAnalysis). Option :
  enregistrer aussi ses états comme définition réutilisable (non cochée par défaut).
- **Événements (.mat)…** : événements SlipAnalysis.
- **Hypnogramme YouSleep (.json)…** : hypnogramme U-Sleep / YouSleep, nouvelle piste.
- **SleepWorks / NeuroWorks (hypnogramme .csv, événements .txt)…** : fichiers appariés par
  leur préfixe ; plusieurs jours réunis dans une piste d'hypnogramme et une piste
  d'événements.
- **Pistes SnooPy (hypnogrammes, événements, marqueurs)…** : pistes exportées
  (§ 7.9) ou d'un autre enregistrement (`.epochs.tsv`, `.events.tsv`, `.markers.tsv`),
  placées aux mêmes date et heure. Un hypnogramme devient une nouvelle piste de cet
  enregistrement (sur sa grille, hypnodensité comprise) ; les fichiers d'origine ne sont
  pas modifiés.
- **Projet BORIS (.boris)…** : éthogramme → états ; comportements « State » →
  événements, « Point » → marqueurs ; « time offset » lu dans le fuseau choisi, décalage
  par observation. Les observations hors de l'enregistrement sont signalées.
- **Événements BORIS (.csv)…** : export « aggregated events » de BORIS avec heures
  absolues ; vers une piste nouvelle ou existante. **Plusieurs fichiers d'un coup**
  (Ctrl / Maj + clic dans le sélecteur, ex. une observation par fichier) : ils vont dans
  **les mêmes pistes**. Les états sont l'union des comportements de tous les fichiers
  (un comportement présent dans un seul fichier a aussi sa définition ; touche et
  description prises dans le fichier qui les donne) ; la colonne *Fichiers* indique dans
  combien de fichiers chacun apparaît. Une ligne identique dans deux fichiers n'est
  importée qu'une fois ; un fichier illisible est signalé et ignoré.

### 7.9 Exporter le scorage
**Scorage ▸ Exporter ▸ Exporter les pistes…** (*Scoring ▸ Export ▸ Export tracks…*) : choix des
pistes, puis du **format** :

**Pistes SnooPy** (par défaut) : une copie de chaque piste cochée, avec ses états et ses
heures absolues, dans un dossier (`Export` à côté du `.exp` par défaut) : hypnogrammes
(`.epochs.tsv` + `.H`, hypnodensité comprise), événements (`.events.tsv`), marqueurs
(`.markers.tsv`). Un `.H` est nommé `<nom de la piste>_<heure de sa première époque>.H`,
au format des `.bin` (`2026-01-31_14-23-26-544`). Rien n'est écrasé. Elles se relisent par *Importer ▸ Pistes SnooPy*,
sur cet enregistrement ou un autre.

**CSV BORIS** : toutes les pistes cochées dans **un seul fichier CSV**, avec les colonnes
des exports d'événements BORIS (*Behavior*, *Behavior type*, *Start (s)*, *Stop (s)*,
*Start abs*, *Stop abs*…) :

- **hypnogrammes** : une ligne par **épisode** (époques consécutives de même état
  regroupées), pas une ligne par époque ; colonne *Epochs* = nombre d'époques (une
  fraction si l'hypnogramme est à la seconde et change d'état en cours d'époque). Les
  époques non scorées sont omises, sauf si la case est cochée ;
- **événements** : une ligne `STATE` (début, fin, commentaire, voie) ;
- **marqueurs** : une ligne `POINT` (début = fin).

*Subject* = nom de la piste, *Observation id* = nom de l'enregistrement, *Track type* =
hypnogram / events / markers. Les heures absolues sont celles de l'enregistrement : le
fichier se relit par *Importer ▸ Événements BORIS (.csv)*, et s'ouvre dans Excel ou R.

### 7.10 Enregistrer
**Ctrl + S** (*Scorage ▸ Enregistrer le scorage*) écrit les pistes modifiées dans
`Events/`. SnooPy demande à la fermeture s'il reste du scorage non enregistré.

**Sauvegarde automatique** (activée par défaut, *Fichier ▸ Options ▸ Scorage*) : le
scorage est enregistré quelques secondes après la dernière modification (10 s par
défaut) et, en scorage continu, au moins toutes les minutes. Un ancien `.exp` (v1) n'est
pas enregistré automatiquement : le convertir (§ 4.3).

## 8. Lecture et vidéo

![Panneau Vidéo](manual/img/panel_video.png)

- Le panneau **Vidéo** montre l'image de chaque caméra à l'instant du curseur (pendant le
  scorage : au milieu de l'époque). Les boutons ⏮ ⏭ passent à la vidéo précédente /
  suivante ; « Pas de vidéo à cet instant » indique la prochaine.
- **▶ / Espace** : lecture continue ; vitesse ×1, ×2… dans la barre d'outils.
  *Fichier ▸ Options ▸ Général ▸ Lecture* : le curseur avance (la page tourne au bord)
  ou la page défile.
- Le décodage ne ralentit jamais le scorage : la vidéo saute au dernier instant demandé.

**Réglages de chaque caméra** — la barre au-dessus de chaque image :

| Commande | Effet |
|---|---|
| ☑ nom de la caméra | afficher / masquer cette caméra (une caméra masquée n'est pas décodée) |
| ☀ | luminosité |
| ◐ | contraste |
| − ×1 + | zoom (jusqu'à ×8) |
| ↺ | image d'origine (zoom, luminosité, contraste) |

Sur l'image : **molette** = zoom autour de la souris, **glisser** = déplacer l'image
zoomée, **double-clic** = image entière ; clic droit ▸ *Réinitialiser l'image* /
*Masquer cette caméra*. Ces réglages sont mémorisés par caméra dans le `.pysleep`
(retrouvés à la réouverture) et dans les layouts (*Fichier ▸ Layout*).

## 9. Synchroniser les sources (signaux, vidéos, GPS)

Quand une source est décalée par rapport aux autres (vidéo en retard, logger dont l'horloge
dérive, trace GPS…), on la **recale** d'après des **repères** : un même événement vu dans
plusieurs sources (un choc visible sur l'accéléromètre et dans la vidéo, par exemple).

1. **Marquer le même événement dans chaque source** où il est visible :
   - voie : clic droit sur la voie ▸ *Synchro : marquer ici* (marque le groupe d'acquisition
     de la voie) ;
   - vidéo : clic droit dans l'image ▸ *Synchro : marquer cette image* ;
   - GPS : menu *GPS* ▸ trace ▸ *Synchro : marquer au curseur* ;
   - toute source : bouton *Marquer au curseur* de la fenêtre.

   Une source déjà marquée dans le repère en cours commence le repère suivant (ou bouton
   *Nouveau repère*). Plusieurs repères éloignés dans le temps permettent de corriger une
   dérive.
2. **Outils ▸ Synchronisation…** (*Tools ▸ Synchronisation…*, aussi par clic droit dans le
   navigateur) : le tableau des repères (une colonne par source ; double-clic sur une
   marque : y aller), puis :
   - **Référence (ne bouge pas)** : la source qui sert d'horloge ;
   - pour chaque autre source : *Recaler* (coché ou non), **Mode** *Groupe entier* ou
     *Fichier par fichier*, **Dérive** (décalage + dérive, horloge trop rapide ou trop
     lente : 2 repères éloignés ou plus), **Intervalles entre fichiers** (avec la dérive sur
     le groupe entier : les intervalles sont corrigés aussi) ; la colonne *Résultat* donne
     le décalage, la dérive et l'écart restant aux repères ;
   - **Recaler aussi les groupes liés** : des groupes du même enregistreur, liés par clic
     droit sur leur ligne dans le navigateur ▸ *Lier à (recalés ensemble)*, bougent
     ensemble.
3. **Recaler** applique. **Annuler le dernier recalage** (historique de 30 recalages,
   gardé d'une session à l'autre) et **Revenir à l'origine ▾** (une source ou toutes)
   réparent une erreur.

![Synchronisation](manual/img/sync.png)

Le **premier groupe** d'acquisition porte le scorage : il ne reçoit qu'un décalage, jamais
de dérive (elle décalerait les époques). Les recalages sont écrits dans le `.exp` ; les
heures d'origine y restent toujours, et les fichiers de données ne changent pas. Les
repères sont gardés dans le `.pysleep` et masqués quand la fenêtre est fermée.

## 10. Analyser

### 10.1 Quantification des états
**Analyse ▸ Quantification des états…** (F6) :

![Quantification des états, calculée sur 26ses04](manual/img/quantif.png)

- **Sujets** : l'enregistrement ouvert et d'autres fichiers, avec leur groupe et la
  piste à quantifier.
- **États → catégories** : regrouper (ex. AW + QW → « Wake ») ; vide = exclu.
- **Temps** : allumage (ZT0) / extinction, tranches, période limitée.
- **Épisodes et latences** : durée minimale d'un épisode, épisodes courts, latence
  depuis…
- Onglets : *Paramètres* (un point par sujet), *Durée des épisodes*, *Dynamique*,
  *Circadien* (profil 24 h + cosinor), *Transitions*, *Hypnogrammes*, *Tableau*.
- **Export** : tables CSV « tidy » (et table large, réglages JSON) pour R / Python /
  SPSS.

![Onglet Hypnogrammes](manual/img/quantif_hypnos.png)

### 10.2 Spectres par état
**Analyse ▸ Spectres par état…** : power spectrum moyen (ou médian) par état de
l'hypnogramme, pour chaque voie choisie (brute, prétraitée, différentielle…).

![Spectres par état](manual/img/statespectra.png)

- **Période** : tout l'enregistrement ou une plage, éventuellement certaines heures de
  la journée.
- **Fenêtres** : durée d'analyse, retrait des transitions, piste d'**artefacts** et types
  exclus.
- **Paramètres spectraux** : méthode (Welch…), f min / f max, sous-fenêtre.
- Vues : états par voie, voies par état, **puissance par bande** (barres) ; statistique
  moyenne / médiane, bande ombrée **± SEM** ou **± écart-type** autour de la courbe,
  échelle linéaire, log, dB ou % de la puissance totale. Avec des milliers de fenêtres,
  la SEM est très petite (souvent plus fine que la courbe) : l'écart-type montre la
  dispersion.
- *Enregistrer l'analyse…* / *Ouvrir une analyse…* ; **Exporter (Excel)…** ; CSV long
  pour R.

### 10.3 Détection d'artefacts
**Outils ▸ Détection d'artefacts…** : fenêtres de 5 s rejetées sur le mouvement (VeDBA de
l'accéléromètre), l'amplitude EEG et la corrélation entre voies EEG, avec les mêmes
seuils pour tout l'enregistrement. Pas besoin d'hypnogramme. Le résultat est une piste
d'événements (un état par raison de rejet, sur la voie concernée), utilisable pour
exclure ces fenêtres des spectres ; option : CSV avec l'heure de chaque fenêtre.

**Filtre de départ** : *Filtrer l'EEG (aller-retour)* applique à l'EEG, avant les mesures, un
**passe-haut**, un **passe-bas** ou un **passe-bande** (fréquences de coupure et ordre au
choix ; par défaut passe-haut 0,5 Hz, ordre 10). Décoché : signal brut, centré dans chaque
fenêtre. Une coupure doit rester sous la moitié de la fréquence d'échantillonnage de l'EEG.
La saturation est toujours cherchée sur le signal brut.

**Critères de rejet** : seuls les critères **cochés** sont calculés et pris en compte (tous le
sont par défaut) ; les réglages d'un critère décoché sont grisés.

| Critère | Ce qui est rejeté |
|---|---|
| *VeDBA moyen* | toute la fenêtre, si le mouvement dépasse le seuil (automatique ou fixe) ; décoché, l'accéléromètre n'est pas lu |
| *Amplitude EEG \|max\|* | la voie, si son pic dépasse le seuil en µV |
| *RMS EEG : K* | la voie, si son RMS dépasse médiane + K·MAD de ses propres fenêtres |
| *Voie plate si RMS <* | la voie, si son RMS est sous le seuil en µV |
| *Voie saturée* | la voie, si plus de 0,1 % des échantillons sont aux limites de l'acquisition |
| *Corrélation croisée élevée* | toute la fenêtre, si les voies EEG se ressemblent trop (artefact commun) |
| *Voie mal corrélée* | la voie, si elle ressemble trop peu aux autres (mauvaise électrode) |
| *Fenêtre rejetée si voies mauvaises ≥* | toute la fenêtre, si assez de voies sont rejetées par les critères de voie ci-dessus |

Les deux critères de corrélation demandent au moins 2 voies EEG ; sans eux, une seule suffit.
Les **données manquantes** (trous entre fichiers) sont toujours signalées. Le filtre et les
critères utilisés sont notés dans l'en-tête du fichier de la piste (ligne `# source`).

![Détection d'artefacts](manual/img/artefacts.png)

### 10.4 Scorage automatique
**Outils ▸ Scorage automatique…** : apprend sur des enregistrements scorés à la main, puis
score d'autres animaux **à la seconde**.

![Scorage automatique](manual/img/autoscore.png)

**La fenêtre**

- **Apprentissage** : les enregistrements scorés (*Ajouter des fichiers…*, *Ajouter un
  dossier…*, *Ajouter l'enregistrement ouvert*), la **piste de référence** de chacun, la
  **période apprise** et les **états appris** (un état absent de la période apprise est
  écarté). Périodes :
  - *plages horaires choisies (chaque jour)* (défaut) : tableau *Plages horaires*, une
    ligne par plage *de* / *à*, à l'heure de l'enregistrement, prise **chaque jour** de
    l'enregistrement ; **+** ajoute une plage, **−** retire la plage choisie ; une plage
    peut passer minuit (22:00 à 02:00). Défaut : 12:00–14:00 et 00:00–02:00. Choisir des
    plages qui contiennent tous les états (par exemple le milieu de la phase claire et le
    milieu de la phase sombre de l'espèce). L'heure de début de l'enregistrement doit être
    connue ;
  - *les N premières heures scorées* ;
  - *tout le scoré*.

  Les heures scorées non apprises servent à mesurer la concordance. *Enregistrer le
  modèle…* (`.psmodel`) / *Utiliser un modèle enregistré* : scorer de nouveaux animaux sans
  réapprendre. Chaque modèle appris est aussi gardé automatiquement : *Dernier modèle
  appris* le recharge, même après la fermeture de la fenêtre ou de SnooPy.
- **Animaux à scorer** : les fichiers, et le **résultat** : nouvelles pistes dans
  l'enregistrement, ou nouveau fichier `<nom>_autoscored.exp` (avec, au choix, la copie
  de la piste de référence pour comparer). Un ancien `.exp` (v1) donne toujours un
  nouveau fichier. Case *Hypnodensité*.
- **Voies** : EEG (une ou plusieurs), EMG, accéléromètre X / Y / Z et PPG (pouls,
  facultatif) pour chaque enregistrement ; proposées d'après les noms (`eeg…`, `emg…`,
  `accX…`, `ppg…`). *Appliquer les voies de la ligne choisie aux autres fichiers (par nom)*.
  Chaque voie EEG garde ses propres mesures : un modèle demande **le même nombre de voies
  EEG, dans le même ordre** (EEG1, EEG2…), quels que soient leurs noms. Si un enregistrement
  appris n'a pas d'accéléromètre (ou pas de PPG), le modèle ne s'en sert pas.
- **Règles** (modifiables ; tout le reste est **fixe**, voir le tableau plus bas) :
  - *Normalisation* : référence de la normalisation (voir *Normalisation*) ;
  - *Lissage de l'activité* : seulement pour la normalisation « Piste d'activité » ;
  - *Éveil calme (QW)* : comment l'éveil calme est séparé de l'éveil actif (voir *Éveil
    calme*) ;
  - *Mouvement* : d'où vient le mouvement : **Calculé : VeDBA > 0,05 g, ≥ 1 s** (défaut,
    rien à préparer) ou **Piste de l'enregistrement :** suivi du nom de la piste
    d'événements (créée par *Outils ▸ Détection de l'activité*, avec vos réglages) ;
  - *Lissage temporel* : force du HMM (0 = aucun lissage, 0,1 = léger, défaut, 1 = fort) ;
  - *Notch EEG* (aucun / 50 / 60 Hz) ; *Pouls attendu* (seulement si une voie PPG est
    choisie) ; *Rééchantillonner toutes les voies*.

  Un champ **sans effet** avec les choix actuels est **grisé**, et la raison est écrite sous
  les règles (ex. *Lissage de l'activité* sans la normalisation « Piste d'activité »,
  *Pouls attendu* sans voie PPG, *Mouvement* avec un éveil calme « Appris (sans le
  mouvement) »). Un modèle chargé garde les règles de son apprentissage (normalisation,
  éveil calme, lissage de l'activité, notch, pouls, rééchantillonnage) ; le lissage temporel
  et la source du mouvement restent modifiables.
- **Rapport** : précision hors échantillon de la forêt, puis, sur les heures scorées **non
  apprises** : kappa par fichier et global, F1 par état, matrice de confusion (heures). La
  comparaison se fait **sur les époques du scorage manuel** (voir *Comparaison au scorage
  manuel*).

**Ce qui est fait, étape par étape (les deux scorages)**

Les deux outils partagent la **chaîne commune** (mesures, filtres, normalisation, contexte,
HMM) ; seule la décision diffère.

| Étape | Scorage automatique (supervisé) | Scorage non supervisé (§ 10.7) | Réglable ? |
|---|---|---|---|
| Voies | EEG (1 ou plus), EMG, accéléromètre, PPG | idem + autres (température, position…) | rôle de chaque voie |
| Fréquence | chaque voie à sa fréquence d'origine | idem | *Rééchantillonner* (décoché) |
| Résolution | fenêtre de **2 s** centrée sur chaque seconde ; **une décision par seconde** | idem | non |
| Filtre EEG | passe-haut **0,3 Hz** (Butterworth ordre 2, aller-retour) | idem | notch 50 / 60 Hz |
| Filtre EMG | passe-haut **10 Hz** (Butterworth ordre 4, aller-retour) | idem | non |
| Spectre EEG | multitaper (3 tapers), **puissance absolue en log**, bandes de **1 Hz de 0,5 à 45 Hz**, chaque voie séparément | idem | non |
| Autres mesures | voir *Mesures de chaque seconde* | idem | non |
| Normalisation | médiane / écart interquartile par enregistrement, **sur la référence** | idem | *Normalisation* |
| Ajouts | EMG relatif (±2,5 min), écart local des mesures « 1 s » (±30 s) | idem | non |
| Contexte | moyennes glissantes **±5 s et ±30 s** des mesures de synthèse | ±5 s et ±30 s de toutes les composantes | non (non supervisé : case) |
| Poids des modalités | aucun : la forêt choisit ses mesures | variance de chaque modalité = son poids (posture 0) | non supervisé : oui |
| Réduction | aucune | ACP par voie, puis ACP ou UMAP (8 dimensions) | *Réduction* |
| Décision | **forêt aléatoire** (400 arbres) apprise sur le scorage manuel | **mélange de gaussiennes** ; noms donnés par vous | nombre de clusters |
| Lissage temporel | **HMM**, transitions comptées sur le scorage de référence, force 0,1 | HMM, transitions comptées sur l'enregistrement, force 0,1 | force |
| Éveil calme | 4 états appris, puis AW / QW **à la seconde** selon le mouvement | aucune règle | *Éveil calme (QW)* |
| Résultat | hypnogramme + hypnodensité à la seconde | idem | — |

**Mesures de chaque seconde** (fenêtre de 2 s centrée sur la seconde) :

- **EEG, chaque voie séparément** :
  - **spectre** : log10 de la puissance **absolue** (multitaper, 3 tapers) moyennée par
    **bande de 1 Hz de 0,5 à 45 Hz** (45 valeurs). Pas de spectre relatif (bande / total),
    pas de 1/f retiré du spectre lui-même : les deux ont été essayés sur 5 rats, sans gain
    pour le sommeil paradoxal. La normalisation (plus bas) retire les écarts d'amplitude
    entre animaux et électrodes, mais garde la **forme** du spectre ;
  - **pente 1/f** : droite log-log sur 20–40 Hz ;
  - **pic spectral sans le 1/f** : la droite log-log du spectre (1–45 Hz) est retirée ; la
    bande la plus au-dessus de cette droite donne la **fréquence du pic** et sa
    **proéminence**. On retrouve ainsi le thêta du sommeil paradoxal chez le rongeur,
    l'alpha ou les fuseaux chez l'humain, sans nommer de bande ;
  - **SEF90** : fréquence sous laquelle se trouvent 90 % de la puissance ;
  - **entropie spectrale** : spectre plat (proche de 1) ou concentré (proche de 0) ;
  - **Hjorth** : activité (variance), mobilité (Hz), complexité ; **longueur de ligne** et
    **passages à zéro** par seconde ; **asymétrie** et **aplatissement** ; **entropie de
    permutation** (ordre 3, délai ≈ 1/128 s) ;
  - sur **la seconde elle-même** : puissance et SEF90 (épisodes brefs).

  Aucune bande nommée (delta, thêta…), aucun rapport de bandes, pas de cohérence entre
  voies (sans effet sur les rats testés).
- **EMG** : **tonus** = RMS sur la fenêtre après le passe-haut 10 Hz ; log-puissance par
  **octave** de 10 Hz à la moitié de la fréquence (au plus 1 kHz) ; **bouffées**
  (twitches : 95e centile / médiane du RMS sur des tranches de 250 ms) ; tonus sur la
  seconde elle-même.
- **Accéléromètre** : gravité = moyenne glissante sur 2 s ; **mouvement** (VeDBA) = norme du
  reste : moyenne, variabilité, 90e centile, **part du temps au-dessus de 0,02 g** (unité de
  la voie convertie : g, mg, m/s²), mouvement sur la seconde ; **posture** : élévation et
  inclinaison latérale (mêmes formules et même signe que clic droit ▸ *Angles / activité (X, Y, Z)*, § 6.2).
- **PPG** (si une voie est choisie) : filtré dans la plage attendue, sur 8 s centrées :
  **fréquence cardiaque** (pic du spectre, bpm), **régularité** (part de la puissance autour
  du pic), **amplitude**.
- **Autres voies** (non supervisé : température, position…) : moyenne et variabilité.

**Normalisation** (réglage *Normalisation*, mêmes choix dans les deux outils)

Chaque mesure est centrée sur sa **médiane** et divisée par son **écart interquartile**
(÷ 1,349 : unités d'écart-type robustes), puis bornée à ±8. **Toutes les mesures** (EEG,
EMG, mouvement, posture, pouls) sont normalisées sur les **mêmes secondes de référence** :

- *Phases d'inactivité (automatique)* — **défaut** : le mouvement (VeDBA ; sans
  accéléromètre : le tonus EMG) est lissé sur 10 s (médiane), puis séparé en deux groupes
  par un mélange de deux gaussiennes appris sur l'enregistrement (aucun seuil) ; le groupe
  bas, en périodes d'au moins 10 s, est la référence ;
- *Phases d'inactivité, par 24 h* : les mêmes secondes, mais **chaque heure** est normalisée
  sur l'inactivité des **24 h centrées sur elle** (fenêtre décalée pour rester dans
  l'enregistrement). Pour les expériences de **plusieurs jours** : une dérive d'un jour à
  l'autre (électrode, état de l'animal) est corrigée. Un enregistrement de 24 h ou moins
  donne exactement le même résultat que le défaut ;
- *Piste d'activité* : secondes sans mouvement d'après le mouvement (voir *Mouvement*),
  chaque mouvement élargi du *Lissage de l'activité* (10 s) de chaque côté ;
- *Tout l'enregistrement*.

Moins de 10 min de référence (dans l'enregistrement, ou dans la fenêtre de 24 h) : tout
l'enregistrement. La référence « inactivité » rend la normalisation indépendante de la part
d'éveil actif de chaque animal et garde fin l'écart entre tonus bas et **atonie** :
normaliser l'EMG sur tout l'enregistrement, dominé par l'éveil actif, faisait perdre du
sommeil paradoxal (sensibilité 0,81 au lieu de 0,90 sur 5 rats). L'éveil actif dépasse alors
souvent la borne (+8) : sans conséquence, il reste « très au-dessus du repos ».

Ensuite :

1. **EMG relatif** : tonus moins sa médiane des ±2,5 min (le tonus dépend de la posture ;
   c'est la variation qui compte, notamment l'atonie du sommeil paradoxal).
2. **Écart au niveau local** des mesures « seconde elle-même » : moins leur médiane des
   ±30 s ; un changement bref ressort même si le niveau de base varie.
3. **Contexte** : chaque mesure de synthèse (toutes sauf les 45 bandes de 1 Hz) est jointe à
   ses **moyennes glissantes sur ±5 s et ±30 s**. La forêt voit donc, pour chaque seconde,
   la seconde elle-même et ce qui l'entoure. Ce contexte est **fixe**.

**Comment la décision est prise (scorage automatique)**

1. **Étiquettes** : chaque seconde reçoit l'état de la piste de référence **au milieu de la
   seconde** (une époque de 5 s donne 5 secondes du même état). Seules les secondes de la
   période apprise servent.
2. **Forêt aléatoire** : 400 arbres, au moins 2 secondes par feuille, √(nombre de mesures)
   mesures tirées à chaque nœud ; les classes sont **équilibrées** dans chaque arbre (le
   sommeil paradoxal, rare, n'est pas noyé). Elle donne, pour chaque seconde, la
   **probabilité de chaque état**.
3. **Lissage temporel : modèle de Markov caché (HMM).** Les probabilités de passer d'un état
   à l'autre d'une seconde à la suivante sont **comptées sur le scorage de référence**, avec
   un pseudo-compte : **aucune transition n'est interdite**. Le réglage *Lissage temporel*
   est le poids de ces transitions :
   - **0** : aucun lissage, chaque seconde prend l'état le plus probable (beaucoup
     d'épisodes d'1–2 s quand deux états sont proches) ;
   - **0,1** (défaut) : léger ; un changement d'état demande que le nouvel état soit environ
     **2 fois** plus probable (au lieu de quelques centaines de fois à 1) ; les épisodes
     brefs bien marqués restent ;
   - **1** : fort ; les épisodes brefs disparaissent.

   **Automatic hypnogram** = la **séquence la plus probable** (Viterbi). **Automatic
   hypnodensity** = la **probabilité de chaque état** à chaque seconde, compte tenu de toute
   la séquence (avant-arrière), avec le même lissage.
4. **Éveil calme (QW)** (réglage fixé à l'apprentissage) :
   - **Appris, puis AW / QW selon le mouvement** (**défaut**) : les quatre états (AW, QW,
     SWS, PS) sont appris sur le scorage de référence. Apprendre l'éveil calme comme un état
     à part apprend au modèle ce qui le distingue du **sommeil paradoxal** (tous deux
     immobiles). Ensuite, **chaque seconde prédite éveil** (AW ou QW) devient **AW si
     l'animal bouge pendant toute cette seconde** (VeDBA > 0,05 g pendant la seconde
     entière, voir *Mouvement*), **QW sinon** : une seconde où le mouvement ne fait que
     commencer ou finir reste QW. **À la seconde, sans époque.**
     SWS et PS ne sont jamais modifiés ; l'hypnodensité suit (la probabilité d'éveil va
     entièrement à AW ou à QW) ;
   - **Appris (sans le mouvement)** : les quatre états appris, rien d'autre ;
   - **Éveil appris en bloc, puis AW / QW selon le mouvement** : AW et QW appris comme un
     seul état « éveil », puis la même règle. Le modèle n'apprend plus l'éveil immobile à
     part : du sommeil paradoxal immobile est pris pour de l'éveil calme (PS 0,84 au lieu de
     0,90) ;
   - **Un seul éveil (AW et QW fusionnés, sans séparation)** : pour qui ne score pas
     l'éveil calme. Le QW du scorage de référence est compté comme AW (QW n'est plus un
     état appris) et le résultat n'a qu'un éveil, jamais séparé.

   **Sans état d'éveil calme** parmi les états appris (un seul éveil scoré, par exemple
   `Wake / NREM / REM`, ou des noms non reconnus), l'éveil n'est pas séparé : les deux
   réglages « … selon le mouvement » deviennent « Appris (sans le mouvement) », avec un
   message dans le rapport. Noms reconnus (sans tenir compte des majuscules) : éveil actif
   `AW`, `Wake`, `W`, `EA`, `Awake`, `Active wake` ; éveil calme `QW`, `EC`, `Quiet wake`.
5. **Mouvement** (pour la règle AW / QW et la normalisation « Piste d'activité ») :
   - **Calculé : VeDBA > 0,05 g, ≥ 1 s** (défaut) : calculé sur l'accéléromètre de chaque
     enregistrement, pendant le calcul, avec les réglages par défaut de *Outils ▸ Détection
     de l'activité* (§ 6) : VeDBA (moyenne glissante de 2 s retirée de chaque axe) au-dessus
     de 0,05 g, mouvements d'au moins 1 s, deux mouvements à moins de 0,3 s réunis. Rien à
     préparer ;
   - **Piste de l'enregistrement** : la piste d'événements nommée (ex. « Activity ») de
     chaque enregistrement, créée avec *Outils ▸ Détection de l'activité* et **vos**
     réglages. Le calcul s'arrête si un enregistrement ne l'a pas.
6. **Aucun seuil** n'est fixé sur un signal pour décider des états de sommeil : tout ce qui
   les sépare est appris sur le scorage de référence ; seule la séparation AW / QW suit le
   mouvement.

**Comparaison au scorage manuel**

Le scorage automatique est à la seconde ; un scorage manuel est souvent par époques
(5 s). Pour **comparer** (rapport, `tools/autoscore_rat.py`), l'hypnogramme automatique est
ramené aux **époques du scorage manuel** : chaque époque prend l'état majoritaire, l'éveil
(AW + QW) compté comme un seul état ; une époque d'éveil est **AW si elle contient au moins
1 s d'AW**, QW sinon (convention du scorage manuel par époques). Cette conversion sert
**seulement à la comparaison** : les pistes créées restent à la seconde.

Les modèles appris avec une version précédente (anciennes mesures, ou chaîne commune avec
cohérence et EMG normalisé sur tout l'enregistrement) ne sont plus acceptés : entraîner un
nouveau modèle.

**Performances** (5 rats scorés à la main par époques de 5 s ; chaque rat scoré par un
modèle appris sur 2 h de jour + 2 h de nuit des 4 **autres** rats ; réglages par défaut ;
comparé sur les époques de 5 s) : kappa **0,857** (0,83 à 0,88 selon le rat).

| État | Sensibilité | Spécificité |
|---|---|---|
| AW | 0,95 | 0,98 |
| QW | 0,67 | 0,95 |
| SWS | 0,93 | 0,94 |
| PS | 0,90 | 0,99 |

L'**éveil calme** reste le moins bien reconnu (une partie du QW manuel est scorée SWS) : il
est aussi le plus incertain entre scoreurs. Sans la règle du mouvement (« Appris (sans le
mouvement) ») : kappa 0,838, QW 0,53 ; avec AW dès le moindre mouvement dans la seconde :
kappa 0,853, QW 0,59 ; SWS et PS identiques. Ajouter des heures scorées de
l'animal à l'apprentissage améliore encore le résultat. Pour un lot d'animaux avec rapport
détaillé (matrices de confusion en %, kappa, sensibilité, spécificité, épisodes par état),
voir le script `tools/autoscore_rat.py` (il lit seulement le dossier des données et écrit
tout dans un dossier de sortie).

**Sans ouvrir SnooPy** : `tools/autoscore_batch.py` entraîne un modèle (`train`) et score des
dizaines d'enregistrements (`score`) en ligne de commande, avec le même code et les mêmes
fichiers `.psmodel` que la fenêtre (un modèle se passe de l'un à l'autre). Cache des mesures,
calcul en parallèle, résultat en nouvelles pistes ou en nouveaux `.exp`, `.csv` à la seconde.
Exemples :

```powershell
# apprendre sur tous les animaux scorés d'un dossier, plages 12:00-14:00 et 00:00-02:00 chaque jour
python tools\autoscore_batch.py train D:\Modeles\cohorte1.psmodel D:\Data\Cohorte1 --cache D:\Cache\autoscore
# autres plages horaires (autant qu'on veut, séparées par des virgules)
python tools\autoscore_batch.py train D:\Modeles\cohorte1.psmodel D:\Data\Cohorte1 `
    --times "10:00-11:30, 16:00-17:30, 02:00-03:30" --cache D:\Cache\autoscore
# scorer de nouveaux animaux avec ce modèle
python tools\autoscore_batch.py score D:\Modeles\cohorte1.psmodel D:\Data\Cohorte1\rat8 D:\Data\Cohorte1\rat9
```

Guide complet (en anglais) : `docs/AUTOSCORE.md`. Pour mesurer l'accord avec le scorage
manuel : *Analyse ▸ Comparer des scorages…* (§ 10.8) ou `tools/scoring_report.py`.
Exemple, 6 rats ISIKOU de 24 h, chacun scoré par un modèle appris sur les 5 autres
(2026-12-08) : kappa **0,862** sur les époques de 5 s avec la convention ci-dessus (0,809
avec le simple vote majoritaire).

**Résultat** : deux pistes à la seconde, **Automatic hypnogram** et **Automatic
hypnodensity** (aires empilées aux couleurs des états : passages ambigus et transitions
progressives). On affiche l'une, l'autre ou les deux (case œil du panneau Voies ; cases du
navigateur). *Options ▸ Scorage ▸ Afficher l'hypnodensité* : décocher pour voir la piste
d'hypnodensité en couleurs simples.

### 10.5 Détection des micro-éveils et des micromouvements
**Outils ▸ Détection des micro-éveils…** : cherche dans le sommeil les **micro-éveils**
(éveil cortical bref) et les **micromouvements** (activité musculaire ou mouvement bref),
**indépendamment les uns des autres**, sous forme d'**événements**, en continu. C'est un outil séparé du scorage : l'hypnogramme
garde les grands états, les micro-éveils se comptent comme des événements.

![Détection des micro-éveils](manual/img/microarousal.png)

**La fenêtre**

- **Enregistrements** : les fichiers et l'hypnogramme de chacun (manuel ou
  automatique) ; nom de la piste d'événements créée (*Micro-arousals*).
- **Voies** : comme pour le scorage automatique (EMG et accéléromètre facultatifs).
- **Réglages** :
  - *Chercher les micro-éveils pendant* (ex. SWS, PS) ;
  - *Éveil (signature corticale)* (ex. AW, QW) et *Éveil actif (signature motrice)*
    (ex. AW) : les états qui servent d'exemples d'éveil ;
  - *Exiger aussi une hausse de l'EMG ou du mouvement pendant* : voir plus bas (sommeil
    paradoxal) ;
  - **durées** (ce sont des choix de définition, pas des seuils sur un signal) :
    **minimale d'un micro-éveil** (1 s), **minimale d'un micromouvement** (0,5 s : les
    mouvements sont souvent plus brefs), maximale (15 s : au-delà, c'est un épisode
    d'éveil), fusion de deux événements séparés de moins de 0,5 s, **sommeil stable
    minimal avant un micro-éveil** (0 s ; 10 s = critère AASM humain) ;
  - *Détecter aussi les micromouvements*.
- **Rapport** : par état de sommeil, heures, nombre de micro-éveils par heure, part avec
  mouvement, durée médiane, micromouvements par heure.

**Comment ça marche**

1. **Mesures continues, tous les 0,25 s** (signaux rééchantillonnés à 128 Hz), sur une
   fenêtre de Hann d'1 s centrée :
   - **EEG** (moyenne des voies choisies, log-puissance) : delta 1–4 Hz, thêta 6–9 Hz,
     sigma 10–15 Hz (fuseaux), bêta 16–30 Hz, gamma 30–45 Hz, puissance totale, spectre
     détaillé par bandes de 2 Hz de 1 à 45 Hz, pente 1/f (20–45 Hz) ;
   - **EMG** : amplitude (RMS au-dessus de 10 Hz) sur les 0,25 s ;
   - **mouvement** : norme de l'accéléromètre filtrée au-dessus de 1 Hz (sans la gravité,
     donc sans la posture) sur les 0,25 s.

   Chaque mesure est utilisée de trois façons : **normalisée** sur l'enregistrement
   (médiane / écart interquartile), **lissée sur 1 s**, et **rapportée au sommeil
   environnant** (moins la médiane des secondes de sommeil des ±30 s) : c'est la
   *variation* par rapport au sommeil de ce moment qui compte.
2. **Apprentissage sur l'enregistrement lui-même**, d'après son hypnogramme : seuls les
   instants **sûrs** servent d'exemples, au cœur des épisodes d'au moins 20 s et à plus
   de 3 s d'une transition (les bords d'épisodes et les épisodes courts sont ambigus).
   Chaque animal a ainsi sa propre référence : pas de seuil commun à tous.
3. **Signature corticale** : **une forêt aléatoire par état de sommeil**, qui apprend
   *éveil contre cet état* avec les mesures **EEG seulement** (150 arbres, au plus 60 000
   instants par classe, classes équilibrées). Pour le SWS, elle oppose l'éveil au
   sommeil lent ; pour le PS, l'éveil au sommeil paradoxal. Elle donne, tous les
   0,25 s, la probabilité que l'EEG soit celui de l'éveil.
4. **Signature motrice** : une autre forêt aléatoire apprend *éveil actif contre
   sommeil* avec les mesures **EMG et mouvement seulement**. Elle donne la probabilité
   que l'activité motrice soit celle de l'éveil actif.
5. **Où chercher** : dans le sommeil (états cochés), et aussi dans les **épisodes d'éveil
   courts** (au plus la durée maximale) entourés de sommeil : un éveil bref scoré à la
   main est un candidat. Chacun est rattaché à l'état de sommeil qui le précède.
6. **Micro-éveil** : un passage où la probabilité d'éveil cortical (lissée sur 0,5 s)
   dépasse 0,5, c'est-à-dire où l'EEG ressemble plus à l'éveil qu'au sommeil de ce
   moment. Passages séparés de moins de la durée de fusion : réunis ; durée gardée
   entre le minimum et le maximum ; **rejeté** s'il touche (à 1 s près) un épisode
   d'éveil (c'est alors le début ou la fin d'un vrai éveil) ou le bord de
   l'enregistrement ; avec un *sommeil stable minimal avant*, rejeté si le sommeil n'a
   pas été continu (et sans autre micro-éveil) pendant ce temps.
   - **Avec mouvement** : si la signature motrice dépasse aussi 0,5 pendant
     l'événement, noté en commentaire (*with movement*).
   - Commentaire `p=` : la probabilité d'éveil cortical la plus haute de l'événement.
7. **Micromouvement** : un passage du sommeil où la **signature motrice** dépasse 0,5,
   **indépendamment de l'EEG** : un mouvement pendant un micro-éveil donne aussi un
   micromouvement (on voit ainsi si le mouvement précède, accompagne ou suit l'éveil
   cortical). Durée minimale propre (0,5 s par défaut), même durée maximale et même
   fusion que les micro-éveils. Sans accéléromètre, seul l'EMG est utilisé ; sans EMG ni
   accéléromètre, il n'y a pas de micromouvements. Les **twitches** du sommeil
   paradoxal assez longs peuvent apparaître comme micromouvements en PS.

**Le cas du sommeil paradoxal.** L'EEG du PS (thêta régulier, peu de delta) ressemble à
celui de l'éveil. Le classifieur *éveil contre PS* s'appuie sur ce qui les distingue chez
cet animal (régularité et amplitude du thêta, delta, hautes fréquences), mais il se
trompe plus souvent qu'en SWS : on trouve davantage de micro-éveils en PS. Pour
n'accepter en PS que les éveils accompagnés d'une hausse du tonus musculaire, cocher PS
dans **Exiger aussi une hausse de l'EMG ou du mouvement pendant** (critère inspiré de la
règle AASM humaine pour le REM ; il n'existe pas de standard équivalent chez le rongeur).

**Limites.** Le scorage manuel par époques de 5 s ne contient pas d'éveils de moins de
5 s : la détection retrouve 86 à 95 % des éveils brefs scorés à la main dans le sommeil,
mais le nombre de fausses détections ne peut pas être mesuré sans micro-éveils annotés à
la seconde. Vérifier à l'écran ; pour une validation, marquer quelques dizaines de
micro-éveils à la main et comparer les deux pistes d'événements.

**Résultat** : une piste d'événements (*Micro-arousals*) avec deux types indépendants
(ils peuvent se chevaucher) : **Micro-arousal** et **Micro-movement**.

### 10.6 Calibration IMU
**Outils ▸ Calibration IMU…** : calibration de l'accéléromètre, du magnétomètre et du
gyroscope (reprise de l'outil AccMagnCalibration de SlipAnalysis).

![Calibration IMU](manual/img/imucalib.png)

1. **Données** : l'**enregistrement ouvert** (données collectées, sans phase de
   calibration ; période choisie *de* … *à*, en minutes) ou un **fichier de calibration**
   (`.exp` où le boîtier a été tourné dans toutes les directions).
2. **Voies** : les trois voies X, Y, Z de chaque capteur, devinées d'après leurs noms
   (*AccX Onboard*, *MagnY*…), et la **méthode** de chaque capteur :
   - **Statique** : un offset et un gain par axe (comme avec le min et le max de chaque
     axe) ; accéléromètre : moments calmes seulement ;
   - **Dynamique** : ellipsoïde (Merayo) affiné ; corrige en plus l'alignement des axes ; tout
     le signal ; il faut avoir tourné le boîtier dans presque toutes les directions ;
   - gyroscope : *Automatique* (offset + gains + axes d'après les rotations entre positions
     immobiles d'un fichier de calibration, ≥ 12 positions ; sinon offset seul) ou *Offset
     seul*.

   Pour le magnétomètre, l'intensité du champ local (sinon norme 1).
3. **Calculer** : le tableau donne, par capteur, la méthode, l'offset, les gains, la
   **couverture** (part des directions vues), l'écart à la sphère et le nombre de points ;
   les graphiques (2D : norme et projections ; 3D : à tourner à la souris) montrent les
   mesures brutes (gris) et calibrées (couleur), et la sphère visée (vert). Un capteur dont
   les mesures ne dessinent pas une sphère (trop peu d'orientations, ou capteur perturbé :
   sol ou objet magnétique pour le magnétomètre) est signalé par son nom ; les **autres
   capteurs sont calibrés quand même**. Magnétomètre perturbé une partie du temps : le
   calibrer sur une période propre (*de* … *à*).
4. **Position de référence** (orientation du logger, facultatif) : l'**instant** (bouton
   *Curseur* : celui de l'enregistrement ouvert) où le logger est dans la position voulue,
   et le **mode** : *À plat (cap conservé)* — la pesanteur de la référence devient l'axe Z —
   ou *Tout à zéro (cap compris)* — en plus, le cap de X devient 0 (magnétomètre calibré
   nécessaire). **Définir la position de référence** calcule la correction (affichée en
   roll / pitch / yaw) ; elle est retirée si la calibration est recalculée.

**Enregistrer la calibration…** / **Charger une calibration…** : fichier `.pscalib`,
réutilisable sur d'autres enregistrements ; la position de référence y est enregistrée
aussi : tous les enregistrements faits avec le même logger reçoivent la même correction,
sans la refaire. **Appliquer à l'enregistrement ouvert** crée des voies calibrées « … cal »
(voies dérivées : les fichiers de données ne sont pas modifiés), exprimées dans le repère de
référence s'il y en a un. À la réouverture de la fenêtre, la calibration déjà appliquée (et
sa référence) est rechargée.

### 10.7 Scorage non supervisé
**Outils ▸ Scorage non supervisé…** : découvre les états **sans scorage manuel ni seuil**, à
partir de toutes les voies utiles (plusieurs EEG, EMG, accéléromètre, pouls,
température, position…). Fonctionne chez le rongeur comme chez l'humain ou d'autres
espèces : aucune bande de fréquence nommée (delta, thêta…), aucun ratio, aucune durée propre
à une espèce n'est imposée ; mêmes mesures et mêmes valeurs fixes pour toutes les espèces
(chaîne commune avec le scorage automatique : tableau *Ce qui est fait, étape par étape*,
§ 10.4). Approche inspirée de Nyx (BoccaraLab), réécrite et étendue aux mesures
multimodales.

**La fenêtre**

- **Voies** : le **rôle** de chaque voie : EEG, EMG, Acc X / Y / Z, PPG
  (pouls), Autre (température, position, vitesse…), ou « — » (ignorée). Le rôle est
  proposé d'après le nom et mémorisé. Pour donner le même rôle à plusieurs voies (16 EEG) :
  les sélectionner (Maj / Ctrl + clic) puis choisir le rôle sur l'une d'elles.
- **Réglages** (modifiables ; tout le reste est fixe, chaîne commune § 10.4) :
  - *Préréglage* (Rongeur, Humain) : noms d'états proposés et plage de pouls de départ
    (chaque préréglage garde la sienne) ;
  - *Normalisation* : mêmes choix que le scorage automatique (§ 10.4) : phases
    d'inactivité (défaut), phases d'inactivité par 24 h, piste d'activité, tout
    l'enregistrement ;
  - *Réduction* : **ACP** ou **UMAP** (si `umap-learn` est installé) ;
  - *Clusters* : nombre **fixe**, ou **automatique** (critère BIC, de 2 au maximum choisi,
    8 par défaut) ;
  - *Lissage HMM* (0,1 par défaut, comme le scorage automatique ; 0 = aucun) ;
  - *Contexte temporel* (moyennes glissantes sur ±5 s et ±30 s) : coché par défaut ;
  - **Poids des modalités** : EEG, EMG, Mouvement, Posture, Pouls, Autres ; **1** par
    défaut, sauf **Posture 0** (voir *Équilibre des modalités*) ; 0 = modalité ignorée ;
  - *Notch EEG* (aucun / 50 / 60 Hz), *Pouls attendu* (voie PPG), *Rééchantillonner toutes
    les voies* (décoché) ;
  - *Piste d'activité* et *Lissage de l'activité* : pour la normalisation « Piste
    d'activité » et pour *Retirer l'activité soutenue du clustering* (voir plus bas).
- **Calcul par étapes** : **1 · Mesures** (le plus long), **2 · Réduction**,
  **3 · Clustering**, ou **Tout calculer**. Chaque étape garde ses réglages et n'est refaite
  que s'ils changent : passer de l'ACP à UMAP ou changer un poids ne recalcule pas les
  mesures ; changer le nombre de clusters ne refait que l'étape 3 (moins d'une seconde). Une
  ligne indique l'état de chaque étape (✓, *à refaire*, —).
- **Nuage** (à droite) : chaque point est un pas de temps, placé selon les deux premières
  dimensions de la réduction ; un clic va à cet instant dans les signaux. Menu **Couleurs** :
  *Clusters*, *Hypnogramme : \<piste\>* (couleur de l'état d'un hypnogramme existant, gris =
  non scoré) ou *Variable : \<mesure\>* (dégradé du 5e au 95e centile). Après l'étape 2, le
  nuage s'affiche **avant le clustering** : colorer par un hypnogramme montre tout de suite
  si la réduction sépare les états.
- **Graphe à côté du nuage** : le **spectre EEG** moyen, ou la **distribution d'une mesure**
  (tonus, pouls, mouvement, posture, puissance et SEF90 de l'EEG…) en **violon** (densité),
  **tous les points** (petits, transparents, au plus 1500 par groupe) et **boîte** (quartiles,
  moustaches 5e–95e centile, trait épais = médiane). Groupes : *Clusters*, *États
  (regroupés)* ou les états d'un hypnogramme existant. Tonus, mouvement et rotation sont en
  échelle log.
- **Tableau des clusters** : couleur, numéro, % du temps, épisode moyen, état majoritaire
  de l'hypnogramme choisi dans *Couleurs* (ex. « SWS 59 %, PS 41 % » : un cluster mélangé),
  et l'**état** à donner. Un nom est proposé ; donner le **même nom** à plusieurs clusters
  les regroupe en un seul état.
- **Créer la piste** : deux **nouvelles** pistes, *Unsupervised hypnogram* et son
  hypnodensité ; les couleurs et touches des états sont reprises d'une piste existante qui a
  les mêmes états. Rien n'est écrasé.
- **Enregistrer… / Charger…** : le résultat (nuage, clusters, noms, réglages dont les poids,
  réduction) dans un fichier `<enregistrement>_unsupervised.npz` (format : `docs/FORMAT.md`).
  Un fichier enregistré avant les poids se recharge avec tous les poids à 1 (son réglage
  d'alors). Après chargement, le clustering peut être refait sans recalcul ; les mesures, elles,
  ne sont pas enregistrées (trop volumineuses). La fenêtre fermée puis rouverte sur le même
  enregistrement garde aussi son résultat.

**Comment ça marche, étape par étape**

1. **Mesures et normalisation** : chaîne commune (§ 10.4) : fenêtre de 2 s par seconde,
   filtres, spectre EEG absolu en log par bandes de 1 Hz, autres mesures, normalisation sur la
   référence choisie, EMG relatif, écart local. Chaque voie garde ses mesures (les noms des
   voies servent de noms aux mesures). Les secondes d'activité soutenue (option) sont
   exclues de la référence.
2. **Équilibre des modalités** : les mesures normalisées de chaque voie (bloc) sont
   résumées par une ACP (90 % de la variance, 12 composantes au plus). Chaque **modalité**
   (EEG, EMG, mouvement, posture, pouls, autres) reçoit une **variance totale égale à son
   poids**, quel que soit son nombre de voies : 16 EEG ne noient pas l'EMG ; au sein d'une
   modalité, chaque voie pèse autant. **Posture 0 par défaut** : sur 5 rats, avec la posture
   au même poids que l'EEG, le sommeil se coupait en **îlots, un par position de sommeil**,
   et **aucun cluster n'était du sommeil paradoxal** (sensibilité 0) ; sans la posture, le
   SWS forme un seul bloc et le sommeil paradoxal un îlot à part (voir *Résultats sur 5
   rats*).
3. **Continuité** (fixe) : chaque composante est pondérée par son autocorrélation à 5 s :
   une mesure qui ne varie qu'au hasard d'une seconde à l'autre (bruit) pèse peu, une
   mesure qui suit les états pèse pleinement. Critère sans seuil.
4. **Contexte temporel** (case) : les composantes de chaque pas sont jointes à leurs
   moyennes glissantes sur ±5 s et ±30 s. Nuage plus net, états lents mieux séparés ; en
   contrepartie, les événements brefs (micro-éveils) sont dilués. À ne pas confondre avec le
   lissage HMM (étape 7), qui agit après le clustering.
5. **Réduction** à 8 dimensions (pour le clustering ; le nuage montre 2 dimensions) :
   - **ACP** : projection linéaire ; le nuage montre les 2 premières composantes. Rapide,
     reproductible, interprétable ;
   - **UMAP** : projection non linéaire (8 dimensions pour le clustering, 2 apprises à part
     pour le nuage), apprise sur au plus 30 000 pas puis appliquée à tous (30 voisins,
     distance minimale 0, fixes). Sépare mieux les états (voir *Résultats*), mais plus lent et
     sans lecture directe des axes : colorer le nuage par une variable montre ce que porte
     chaque région.
6. **Clustering** : **mélange de gaussiennes** (covariances complètes, 3 initialisations)
   appris sur au plus 30 000 pas. Nombre de clusters fixé, ou choisi par le **BIC** (le plus
   petit BIC entre 2 et le maximum). Le BIC propose souvent **le maximum** : l'éveil et le
   SWS se découpent en plusieurs clusters. C'est voulu : ils se regroupent par leur nom.
7. **Hypnodensité** : pour chaque pas, probabilité de chaque cluster ∝ exp(−d²/2), *d* =
   **distance de Mahalanobis** au centre du cluster, normalisée. **Lissage HMM** : même
   algorithme que le scorage automatique, mais les transitions sont **comptées sur
   l'enregistrement lui-même** (état le plus probable de chaque pas ; aucune n'est
   interdite) ; 0 = aucun lissage.
8. **Noms proposés** : les clusters sont numérotés du plus « éveillé » au moins éveillé
   (tonus et mouvement). Les noms sont proposés par **classement** des clusters (jamais par
   seuil) sur le tonus, le mouvement, la puissance et la SEF90 de l'EEG : le plus actif =
   éveil ; tonus le plus bas et EEG rapide et peu ample = PS / R ; EEG le plus ample et le
   plus lent = SWS / N3 ; etc. Un cluster en trop reçoit le nom du cluster nommé le plus
   proche. **C'est une proposition** : vérifier avec le nuage, les distributions et, si
   possible, un hypnogramme manuel.
9. **Activité soutenue** (option) : d'après la piste d'activité, chaque mouvement est élargi
   (*Lissage de l'activité*), puis les périodes d'au moins *Période active d'au moins*
   deviennent un état à part (AW par défaut), **retiré du clustering** : les clusters ne
   décrivent que les périodes calmes. Seulement des durées, aucun seuil sur un signal.
10. **Pas de règle AW / QW** : contrairement au scorage automatique, rien ne sépare l'éveil
    calme de l'éveil actif d'après le mouvement ; ce sont les clusters qui le font, ou pas.

**Résultats sur 5 rats** (scorés à la main ; chaque cluster nommé par l'état manuel
majoritaire, le meilleur nommage possible ; sans lissage HMM) :

| Réglage | kappa | Sommeil paradoxal (sensibilité) |
|---|---|---|
| ACP, posture au poids 1 | 0,54 – 0,74 | 0 (aucun cluster de PS) |
| UMAP, posture au poids 1 | 0,59 – 0,74 | 0 (aucun cluster de PS) |
| ACP, posture 0 | 0,61 – 0,84 | 0,48 – 0,78 |
| **UMAP, posture 0** | **0,72 – 0,85** | **0,73 – 0,92** |

L'**éveil calme** est mal séparé quel que soit le réglage (souvent mêlé à l'éveil ou au
SWS). Pour ces rats, **UMAP avec la posture à 0** est le meilleur choix.

**Conseils**

- Colorer le nuage par un hypnogramme manuel s'il en existe un : on voit tout de suite si la
  réduction sépare les états, avant même le clustering.
- Essayer **UMAP** (étape 2 seulement) ; garder la **posture à 0** sauf si la position du
  corps est elle-même l'objet de l'étude.
- Un cluster dont l'état majoritaire est partagé (« SWS 50 %, PS 50 % ») : augmenter le
  nombre de clusters ; deux clusters du même état : leur donner le même nom.
- Épisodes très courts recherchés : décocher le *Contexte* et garder un lissage HMM faible.
- Changer la normalisation, la réduction, les poids ou le contexte ne refait que l'étape 2 ;
  le notch, le pouls ou le rééchantillonnage refont l'étape 1.
- Avec des voies à haute fréquence (EMG, ephys à 1–20 kHz), l'étape 1 est longue mais ne se
  fait qu'une fois ; *Rééchantillonner* l'accélère au prix des hautes fréquences.

### 10.8 Comparer des scorages
**Analyse ▸ Comparer des scorages…** (*Analysis ▸ Compare scorings…*) : accord d'un ou
plusieurs scorages (automatique, autre scoreur…) avec une **référence** (en général le
scorage manuel).

- **Référence**, **Comptage** : *À la seconde* (chaque seconde scorée des deux côtés) ou
  *Par époque de la référence (vote majoritaire)* ; **Scorages à comparer** (cases).
- **Autres enregistrements réunis** : *Ajouter des .exp…* ; leurs pistes de même nom sont
  comptées avec celles de l'enregistrement ouvert (résultats réunis, puis par
  enregistrement). Ces fichiers sont seulement lus.
- **Calculer** : matrices de confusion, sensibilité, spécificité, VPP, F1 par état, kappa.
  **Enregistrer le rapport…** : rapport à la seconde et par époque ; choisir le **type** dans
  la boîte d'enregistrement : *PDF* (défaut), *Markdown* (`.md`), *Tableau CSV* (`.csv`), ou
  *PDF + Markdown + CSV* (les trois, même nom). SnooPy retient le dernier type choisi.
  Aucune piste n'est modifiée.

Même calcul en ligne de commande : `tools/scoring_report.py`.

### 10.9 Orientation 3D (IMU)
**Outils ▸ Orientation 3D (IMU)…** : position du logger dans l'espace à l'instant du
curseur (panneau **Orientation 3D**), et voies d'angles calculées avec les autres voies.

![Orientation 3D : réglages](manual/img/imu3d.png)

1. **Capteurs et axes** : les voies X, Y, Z de l'accéléromètre (obligatoire), du
   **magnétomètre** (cap) et du **gyroscope** (fusion), avec un signe par axe (axe inversé
   ou recâblé). Les voies calibrées « … cal » (§ 10.6) sont proposées d'abord. Repère du
   logger : X vers l'avant, Z vers le haut (+ 1 g à plat).
   Avec le gyroscope, l'orientation est **fusionnée** (filtre de Mahony ; *Filtre* : réactif
   / équilibré / lisse) : juste même pendant les mouvements rapides. Elle est calculée
   **une fois** sur tout l'enregistrement, en tâche de fond (progression dans le panneau),
   et gardée en cache sur le PC.
2. **Position de référence** : placer le curseur sur un moment où le logger est dans la
   position voulue (animal immobile, à plat…) ; *Mise à plat* (le cap réel est gardé) ou
   *Tout à zéro* (le cap de la référence devient 0). Les angles sont ensuite comptés depuis
   elle.
3. **Voies d'angles**, par famille (à cocher librement) :

   | Famille | Voies |
   |---|---|
   | Angles d'Euler (Z-Y-X) | Roll, Pitch, cap |
   | Inclinaison | *Tilt from vertical* (écart à la verticale, 0–180°, sans le problème des angles d'Euler vers ±90°), *Tilt direction* (vers où le logger penche : 0° = +X vers le bas, 90° = +Y vers le bas) |
   | Élévation des axes | angle de X, Y et Z avec l'horizontale (+ = vers le haut) |
   | Quaternion / rotation | quaternion w, x, y, z (corps → monde Est, Nord, Haut ; sans unité, pour l'export), *Rotation from reference* (référence *Tout à zéro*) |

   **Signes** : *Biologging* (pitch + = nez vers le haut, roll + = côté droit vers le bas ;
   défaut) ou *SnooPy* (pitch + = X vers le bas, comme clic droit ▸ *Angles / activité (X, Y, Z)*) ; seul le
   pitch change, et son nom le dit : « Pitch (nose up +) » ou « Pitch (nose down +) ».
   Le nom du **cap** dit ce qu'il est possible de calculer : avec le magnétomètre,
   *Magnetic heading* (depuis le nord magnétique) ; avec le gyroscope seul, *Relative yaw
   (gyroscope, drifts)* (pas de nord, dérive lentement) ; avec l'accéléromètre seul, pas de
   cap ni de quaternion (cases grisées, la raison s'affiche au survol).

Le **panneau** montre le logger (boîtier, ou un **modèle 3D** STL / OBJ : clic droit ▸
*Modèle 3D* ▸ *Importer un modèle…*, aligné sur ses axes à l'import — le plus long vers
l'avant, le plus court vers le haut —, *Orienter…*, *Couleur…*), ses axes X (rouge), Y
(vert), Z (bleu), le nord (N) et l'est (E) au sol, et les angles au curseur. Clic droit ▸
*Définir la position au curseur comme référence*, *Réglages…*. Le fichier du modèle n'est
jamais modifié ; réglages et référence sont gardés dans le `.pysleep`.

## 11. Générer une vidéo
**Outils ▸ Générer une vidéo…** (équivalent de VideoGeneration de SlipAnalysis) :

- **Source** : les morceaux (*bouts*) des états d'un hypnogramme ou des types d'une piste
  d'événements (durée minimale), ou toute une plage début → fin.
- **Contenu de l'image** : caméras, voies (avec les échelles et filtres de l'affichage)
  et durée de leur fenêtre, horloge, bandeau d'hypnogramme, marqueurs (traits
  verticaux), événements superposés.
- **Sortie** : paysage / portrait / personnalisé, un fichier par morceau ou un seul
  fichier (*AllBouts*), son de la 1re caméra, dossier, préfixe, format, images/s.

La génération tourne en tâche de fond, avec progression et annulation.

![Générer une vidéo](manual/img/videogen.png)

## 12. Options et plugins
**Fichier ▸ Options…** : *Général* (langue, thème, mode de lecture, fréquence et plage
dans la liste des voies), *Affichage* (dont la largeur maximale des noms à gauche des
tracés), *Scorage* (affichage des pistes, hauteur du bandeau, **afficher
l'hypnodensité**, **sauvegarde automatique** et son délai), *Navigateur*.

![Options](manual/img/options.png)

Les réglages (préréglages de filtres et d'états, couleurs, unités) sont propres à chaque
PC ; pour les transporter, exporter / importer les préréglages (`.psfilters`, `.psstates`)
ou un layout (`.pslayout`).

### Plugins
Les imports (Phynitty, GPS, BORIS, SleepWorks, YouSleep), les outils (scorage automatique,
scorage non supervisé, micro-éveils, artefacts, calibration IMU, orientation 3D, génération de
vidéo) et les analyses (quantification, spectres par état, comparaison de scorages) sont des
**plugins** : des modules qui ajoutent leurs
entrées aux menus *Fichier*, *Signaux*, *Scorage ▸ Importer / Exporter*, *Analyse* et
*Outils*, ou un panneau. **Outils ▸ Plugins…** (Tools ▸ Plugins…) les liste avec leur
**type** (*Import*, *Export*, *Traitement de voie*, *Analyse*, *Outil*, *Menu*, *Panneau*,
*Lecteur* : d'après ce que le plugin ajoute), leur version, leur origine (*fourni*,
*utilisateur*, *paquet*) et leur état. La liste se filtre par type (menu *Type*) ou par
un mot (champ *Rechercher*, dans le nom, l'identifiant ou la description) ; la description
du plugin sélectionné indique les entrées qu'il ajoute. Décocher un plugin le désactive
(ses menus disparaissent) ; l'effet est appliqué au **prochain démarrage**. Un plugin en
erreur est signalé ici sans empêcher SnooPy de démarrer.

![Plugins](manual/img/plugins.png)

**Ajouter un plugin** : **Installer un plugin (.zip)…** (une archive de plugin, ou l'archive
d'un dépôt GitHub qui en contient plusieurs) ; ou copier son dossier (ou son fichier `.py`)
dans le dossier des plugins de l'utilisateur, `%APPDATA%\SnooPy\plugins` (bouton *Ouvrir le
dossier des plugins*). Puis redémarrer. Une version déjà installée est gardée dans
`plugins_backup`. **Désinstaller** (plugins installés seulement, pas ceux fournis avec
SnooPy) le déplace dans `plugins_backup\<nom>_<date>_uninstalled` (récupérable) ; effet au
prochain démarrage.

Des plugins supplémentaires (import de profondeur / température d'un TDR…) sont publiés à
part : https://github.com/palibourel0/snoopy.plugin. Écrire un plugin : guide
`docs/PLUGINS.md` et modèle `docs/plugin_template/`.

## 13. Problèmes fréquents

| Problème | Solution |
|---|---|
| L'hypnogramme du haut est vide par endroits | partie pas encore scorée (ou piste vide) |
| Une vidéo n'apparaît pas au bon moment | § 9 Synchronisation ; vérifier le fuseau (*Informations sur l'enregistrement*) |
| Des événements BORIS tombent hors de l'enregistrement | fuseau du « time offset » ou *Décalage* à l'import ; après coup : *Gestionnaire des pistes ▸ Décaler les temps…* |
| Des états importés apparaissent dans toutes les sessions | ne cocher « Enregistrer aussi comme définition » que pour une liste à réutiliser ; supprimer un préréglage dans *Définitions des événements* |
| `Build_SnooPy.bat` échoue (PermissionError) | fermer `SnooPy.exe` (et l'explorateur ouvert dans `dist`) puis relancer |
| Ouverture lente la première fois | création du cache d'index (`%LOCALAPPDATA%\PySleep\cache`), une seule fois par PC |
| ± SEM invisible dans les spectres par état | normal avec des milliers de fenêtres (SEM plus fine que la courbe) ; choisir ± écart-type |
| Scorage automatique : trop d'éveil calme (QW) confondu | vérifier à l'écran (hypnodensité) ; ajouter des heures scorées de l'animal à l'apprentissage |
| Beaucoup de micro-éveils en sommeil paradoxal | cocher PS dans *Exiger aussi une hausse de l'EMG ou du mouvement pendant* |
| Scorage automatique / micro-éveils indisponibles | l'environnement doit contenir scikit-learn (`conda env update -f environment.yml`) |
| Calibration IMU : « Ajustement impossible : les mesures ne dessinent pas une sphère » | trop peu d'orientations, ou capteur perturbé (magnétomètre près d'un sol ou d'un objet magnétique) : choisir une période propre (*de* … *à*), ou un fichier de calibration ; les autres capteurs sont calibrés quand même |
| Un plugin installé et un plugin fourni ont le même identifiant (erreur « identifiant déjà utilisé par un autre plugin ») | *Outils ▸ Plugins…* ▸ *Désinstaller* la copie installée (ex. l'ancienne *Orientation 3D (IMU)*, fournie depuis la 0.9.7) |
| Une entrée de menu (import, outil, analyse) a disparu | plugin désactivé ou en erreur : *Outils ▸ Plugins…*, le recocher (prochain démarrage) ou lire son erreur |

## 14. Raccourcis clavier (résumé)

*Aide ▸ Raccourcis clavier* (F1) affiche aussi cette liste.

| Touches | Action |
|---|---|
| Ctrl+O / Ctrl+I | ouvrir / importer Phynitty |
| Ctrl+W · Ctrl+Q | fermer l'enregistrement · quitter |
| Ctrl+Maj+I · Ctrl+, | informations sur l'enregistrement · options |
| Ctrl+L / Ctrl+Maj+L | charger / enregistrer un layout |
| ← → · Ctrl+← → · Maj+← → | époque · fenêtre · petit pas |
| + − · ↑ ↓ | durée de fenêtre · amplitude |
| PgUp PgDn · Début Fin | fichier · début / fin |
| Alt+A · Alt+C · Alt+T · Alt+E | échelle auto · clip · mode d'heure suivant · fenêtre = 1 époque |
| Ctrl+G | aller à un instant |
| Espace | lecture / pause |
| touche d'état | scorer l'époque puis avancer · ouvrir / fermer un événement · marqueur |
| Retour arrière | effacer l'époque précédente et y revenir |
| Ctrl+Maj+touche d'état | scorer toute la fenêtre affichée |
| Échap | abandonner un événement ouvert au clavier |
| Maj+glisser · Maj+clic · Maj+clic droit | événement · marqueur · supprimer |
| molette · Alt+molette · Ctrl+molette · Maj+molette | époque · fenêtre · zoom temporel · amplitude |
| navigateur : molette · Ctrl+molette | défiler · zoom |
| Ctrl+Z · Ctrl+S | annuler · enregistrer le scorage |
| Ctrl+E · Ctrl+T · F6 | liste des événements · pistes · quantification |
| Ctrl+A · Échap · F2 | tout sélectionner · désélectionner · renommer |

---

## Mettre à jour ce manuel

`docs/MANUAL.md` (français, référence) et `docs/MANUAL_en.md` (anglais) sont les
sources ; `docs/MANUAL.pdf` et `docs/MANUAL_en.pdf` en sont générés.

1. Modifier les deux fichiers en même temps que le code (même commit).
2. Si l'interface a changé, refaire les captures :
   `python tools/manual_shots.py <enregistrement.exp>` (français, `docs/manual/img`) et
   `python tools/manual_shots.py <enregistrement.exp> --lang en` (anglais,
   `docs/manual/img_en`) ; rien n'est écrit dans les données.
3. Régénérer les PDF : `python tools/build_manual.py` (les deux langues).
