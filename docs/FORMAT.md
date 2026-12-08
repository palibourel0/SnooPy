# Fichiers d'un enregistrement SnooPy

```
26ses04/
├── 26SES04.exp                     ← les données ENREGISTRÉES (XML, format v3)
├── 26SES04.pysleep                 ← l'analyse : voies, prétraitements, groupes, navigateur (JSON)
├── Events/                         ← le scorage : une piste = un fichier qui se décrit lui-même
│   ├── 26SES04_Hypnogram.epochs.tsv    (+ ses .H binaires)
│   ├── 26SES04_Breathing.events.tsv
│   ├── 26SES04_Stims.markers.tsv
│   └── Deleted/                        pistes retirées (récupérables)
├── Bin/ …  FFBatch/ …              ← données brutes et vidéos, jamais déplacées ni modifiées
```

Chaque fichier a un seul rôle :

| Fichier | Contenu | Écrit quand |
|---|---|---|
| `.exp` | voies, calibration, fichiers, vidéos, GPS, fuseau | import, *Fichier > Informations*, GPS ; seulement s'il change |
| `Events/*.tsv` | une piste de scorage avec ses états | à l'enregistrement du scorage |
| `.pysleep` | analyse partagée (montage, prétraitements, groupes, ordre des pistes) | changement d'affichage, fermeture |
| `%LOCALAPPDATA%\PySleep\views\*.local.json` | état du poste : fenêtre, panneaux, position, curseur | fermeture |
| `%LOCALAPPDATA%\PySleep\cache\` | pyramides multi-échelles (recalculables) | à la première ouverture |
| `*.pslayout` (où l'on veut) | layout réutilisable (JSON) : `lanes` (ordre, visibles, filtres / traitements, échelle Y, hauteur, mode), `groups`, `clip`, `video`, `nav_rows`, `nav_heights`, `nav_hidden_tracks`, `trace_hidden_tracks`, `track_display` (`shade` / `band` / `both` par nom de piste), `track_heights` (px dans le bandeau, par nom de piste) ; pistes absentes ignorées ; layouts anciens sans ces clés : navigateur et pistes inchangés | *Enregistrer le layout sous…* (Ctrl+Shift+L) |

> **Nom historique.** Le logiciel s'appelait PySleep avant SnooPy (2026-12-02). Les
> identifiants de format gardent l'ancien nom pour que les fichiers existants restent lisibles
> (et par les deux versions) : extension `.pysleep`, en-têtes `# PySleep events/markers/epochs`,
> dossiers locaux `%LOCALAPPDATA%\PySleep\…`, `.pscalib` (`pysleep-imu-calibration`).

Effacer le `.pysleep` ne fait perdre que l'affichage, jamais le scorage. Un enregistrement
s'ouvre sans `.pysleep` (EXP ou EDF) : ses pistes sont retrouvées dans `Events/`.

## Le .exp (v3)

XML UTF-8. Les chemins (`FileName`) sont relatifs au `<FileDir>` de leur bloc, lui-même
relatif au `.exp` (ou absolu / UNC). Les dates (`TStart`) sont en ISO 8601 avec millisecondes
et décalage : `2026-10-25T11:09:00.880+01:00`.

```xml
<Animal>
  <FormatVersion>3</FormatVersion>
  <Id>3f2a…</Id>                          <!-- identifiant unique : propriétaire des pistes de Events/ -->
  <Name>PA</Name>
  <UtcOffset>+01:00</UtcOffset>           <!-- fuseau de toutes les heures (modifiable) -->

  <AcquisitionGroups>                     <!-- 1 groupe = 1 fréquence -->
    <Group>
      <Name>Ephy</Name>
      <Format>bin</Format>                <!-- lecteur : bin (fichiers entrelacés) ; son, EDF… à venir -->
      <TimeShift>12.5</TimeShift>         <!-- recalage du groupe (s), optionnel ; 0 = position d'origine -->
      <Locked>false</Locked>              <!-- optionnel : déverrouillé = déplaçable dans le navigateur -->
      <TimeScale>1.0002</TimeScale>       <!-- optionnel : correction de dérive (horloge), 1 = aucune -->
      <TimeAnchor>…</TimeAnchor>          <!-- avec TimeScale : heure d'origine qui ne bouge pas (début du 1er fichier) -->
      <ScaleGaps>false</ScaleGaps>        <!-- optionnel (défaut true) : false = chaque fichier s'étire depuis son début -->
      <SyncLink>L1</SyncLink>             <!-- optionnel : groupes de même étiquette recalés ensemble -->
      <SamplingRate>256</SamplingRate>    <!-- fréquence NOMINALE (celle de l'enregistreur), jamais modifiée -->
      <AcquisitionType>int16</AcquisitionType>  <!-- int16 uint16 int24 uint24 int32 uint32 float32 -->
      <NbChan>16</NbChan>                 <!-- nb de colonnes du .bin -->
      <HeaderOffset>0</HeaderOffset>      <!-- octets à sauter en début de fichier -->
      <Files>
        <FileDir>Bin</FileDir>
        <File><FileName>PA_Ephy_….bin</FileName><TStart>…</TStart>
              <TimeShift>-2</TimeShift></File>      <!-- recalage d'un seul fichier, optionnel -->
      </Files>
      <Channels>                          <!-- dans l'ordre des colonnes -->
        <Channel>
          <Name>D1</Name><Unit>V</Unit>
          <Offset>0</Offset><Gain>1</Gain>
          <AcquisitionRangeMax>0.0128</AcquisitionRangeMax>  <!-- plage totale -->
          <AdcZero>0</AdcZero>
        </Channel>
      </Channels>
    </Group>
  </AcquisitionGroups>

  <VideoGroups>                           <!-- 1 groupe = 1 caméra ; plusieurs en simultané -->
    <Group>
      <Name>Top</Name>
      <FrameRate>30</FrameRate>
      <Files>
        <File><FileName>top_001.avi</FileName><TStart>…</TStart><Duration>…</Duration>
              <TimestampFile>top_001_Timers.txt</TimestampFile></File>   <!-- optionnel -->
      </Files>
    </Group>
  </VideoGroups>

  <GpsTracks>                             <!-- CSV lus sur place -->
    <Track><Name>…</Name><TimeColumn>…</TimeColumn><LonColumn>…</LonColumn><LatColumn>…</LatColumn>
           <TimeZone>local</TimeZone><Color>#7dcfff</Color>
           <TimeShift>…</TimeShift><TimeScale>…</TimeScale><TimeAnchor>…</TimeAnchor>  <!-- recalage, optionnels -->
           <Locked>false</Locked>      <!-- optionnel -->
           <Files>…</Files></Track>
  </GpsTracks>
  <ConfigFile>…</ConfigFile>              <!-- configuration d'acquisition d'origine (.cfg), optionnel -->
</Animal>
```

**Fuseau** : `<UtcOffset>` fait foi. Modifié (à la main ou dans *Fichier > Informations*), il
change le fuseau sans changer les heures affichées ; données, vidéos et pistes restent alignées.

**Recalage (resynchronisation).** `TStart` (et le fichier d'horodatage d'une vidéo, l'heure
d'un point GPS) restent les heures d'origine ; seuls des paramètres de recalage sont écrits
(`snoopy/core/timesync.py`) :

    décalage seul : t = t_orig + TimeShift
    dérive        : t = TimeAnchor + TimeShift + TimeScale × (t_orig − TimeAnchor)   (ScaleGaps true)
                    t = début du fichier + TimeShift + TimeScale × (t_orig − début du fichier)
                                                                                    (ScaleGaps false)

où `t_orig` = heure d'origine + `TimeShift` du fichier (recalage fichier par fichier). Avec
`ScaleGaps` (défaut), les intervalles entre fichiers sont corrigés aussi (horloge qui dérive en
continu). La fréquence d'échantillonnage effective d'un groupe est `SamplingRate / TimeScale` ;
`SamplingRate` reste la nominale. Fichier vidéo : `<TimeScale>` du fichier (t = début + t vidéo ×
TimeScale ; avec un fichier d'horodatage, ce sont les heures du timer qui sont étirées : dérive de
l'horloge qui a écrit le timer). Groupes de même `<SyncLink>` : recalés ensemble (même
enregistreur). Dans le navigateur : clic droit sur la ligne d'un groupe, d'une caméra ou d'une
trace GPS > *Déverrouiller*, puis glisser la ligne (Maj : un seul fichier), ou saisir le
recalage ; *Revenir à la position d'origine* remet décalages et dérives à 0 ; *Lier à* lie deux
groupes.

**Synchronisation par repères multi-sources.** Un repère = un même événement marqué dans
plusieurs sources (groupes d'acquisition, caméras, traces GPS) : clic droit sur une voie >
*Synchro : marquer ici*, dans l'image vidéo > *Synchro : marquer cette image*, menu GPS > trace >
*Synchro : marquer au curseur*. *Outils > Synchronisation…* choisit la référence (qui ne bouge
pas) et, par source, groupe entier ou fichier par fichier, décalage seul ou décalage + dérive
(2 repères éloignés ou plus), et si les intervalles entre fichiers sont corrigés. Le premier
groupe d'acquisition (référence du scorage) n'accepte pas de dérive. *Annuler le dernier
recalage* / *Revenir à l'origine*. Les repères sont mémorisés dans le `.pysleep` (clé
`"sync_pairs"`), chacun attaché au fichier de sa source, donc ils suivent le recalage :

```json
{"marks": {"group:Ephy":  {"file": "PA_Ephy_….bin", "i": 123456},     // n° d'échantillon
           "camera:Top":  {"file": "top_001.avi",   "v": 81.24},      // temps local de la vidéo (s)
           "gps:Collier": {"t": "2026-03-01T08:12:00.000+01:00"}}}    // heure d'origine du point
```

Réglages des plugins pour cet enregistrement (`app.recording_state()`) : clé `"plugin_state"`
du `.pysleep`, `{id du plugin: {…}}` ; par ex. `imu3d` (plugin externe Orientation 3D) : voies et
signes des axes, position de référence. Les voies calculées par un plugin (`{"op": "<id>.<nom>",
"args": [...], "p": {...}}`, par ex. `imu3d.angle`) sont gardées comme les autres voies
dérivées ; sans le plugin, elles ne s'affichent pas.

Anciennes paires `{"video": {"cam", "file", "v"}, "signal": {"group", "file", "i"}}` : converties
à la lecture. Historique des recalages (30 derniers, pour *Annuler le dernier recalage* même après
une relance) : clé `"sync_undo"` du `.pysleep`, `[{"label", "when", "snap"}]`, `snap` = état
d'AVANT le recalage (`groups` : nom -> [TimeShift, TimeScale, TimeAnchor, ScaleGaps, {fichier:
TimeShift}] ; `cameras` : nom -> [TimeShift, {fichier: [TimeShift, TimeScale]}] ; `gps` : nom ->
[TimeShift, TimeScale, TimeAnchor]). Effacer le `.pysleep` perd l'historique, pas le recalage :
*Revenir à l'origine* reste possible (heures d'origine dans le `.exp`). Les pistes de scorage suivent le groupe de référence (le premier groupe
d'acquisition) ; recaler un autre groupe, une caméra ou une trace GPS ne les déplace pas. En rouge dans le navigateur :
deux fichiers d'un même groupe (ou d'une même caméra) qui se superposent.

**Conversion en unités physiques**

    phys = ((ADC − AdcZero) × AcquisitionRangeMax / 2^bits − Offset) / Gain

`bits` = 16, 24 ou 32 selon `AcquisitionType` (pour `float32` : `phys = (valeur − Offset) / Gain`).

**Données TDR (profondeur, température) ajoutées depuis un CSV** (plugin externe `tdr`, dépôt snoopy.plugin) : format du
`.exp` inchangé. Le CSV n'est pas lu à l'ouverture : ses mesures sont écrites une fois dans de
nouveaux `.bin` **float32** (une colonne par voie, Gain 1, Offset 0 : valeur = valeur physique),
dossier `Bin/` du `.exp`, nommés `<nom du CSV>_<AAAA-MM-JJ_hh-mm-ss-mmm>.bin` (un par morceau
régulier : un trou dans l'horodatage commence un nouveau fichier). Ils forment un groupe
d'acquisition à part (« Time-depth recorder » par défaut), `TStart` = heure du CSV dans le fuseau
choisi à l'import ; unités : profondeur `m`, température `°C`.

**Vidéos et fichier d'horodatage.** S'il existe un fichier d'horodatage (`<TimestampFile>`, ou
`<vidéo>_Timers.txt` à côté de la vidéo), il fait foi : la vidéo commence à la **première date
du fichier** et chaque image est affichée à sa propre heure. Sinon : `TStart` et la fréquence
d'images. Formats lus : SlipAnalysis (`TimerCnt  ImageBuff  Image TimeStamp …`, « No Date »
interpolé) et StreamPix / ViewPoint / PiCamera (2 lignes d'en-tête, puis `n°  date`), dates
`yyyy-mm-dd_HH-MM-SS.FFF` en heure murale (fuseau de l'enregistrement).

## Pistes de scorage (`Events/`)

Trois types, un fichier TSV UTF-8 chacun. Les lignes `#` du début décrivent la piste ;
viennent ensuite l'en-tête de colonnes et les données.

```
# PySleep events 1                       (events | markers | epochs)
# name	Breathing
# recording	3f2a…                            <Id> du .exp propriétaire (plusieurs .exp par dossier)
# source	\\serveur\…\test.boris           fichier d'origine d'un import (informatif)
# tstart	2026-01-24T11:50:00.566+01:00    origine des temps de la piste
# display	band                             (events) all | channel | band
# allow_overlap	true                     (events)
# state	1	breathing	b	#ff0000	description	catégorie
start_s	end_s	code	label	comment	start_time	channel
529342.5420	529344.2750	1	breathing		2026-01-30T14:52:23.108+01:00
```

Les champs des `# state` (code, libellé, touche, couleur, description, catégorie) sont
échappés (`\n`, `\\`). Les autres lignes `#` d'un import (offset BORIS…) sont conservées.

* **Événements** (`.events.tsv`) : intervalles `[start_s, end_s)` en s depuis `tstart` ;
  `channel` = voie(s) concernée(s), séparées par `,`, vide = toutes.
* **Marqueurs** (`.markers.tsv`) : instants ; colonnes `time_s code label comment time`.
* **Hypnogrammes** (`.epochs.tsv`) : l'en-tête ajoute `# epoch` (s), `# rate` (valeurs/s),
  `# dtype` (int16…) et `# default` ; les lignes listent les fichiers binaires
  (`file  tstart  n`, chemin relatif au `.epochs.tsv`). Chaque binaire (`.H`) contient une
  valeur toutes les `1/rate` s et commence au premier multiple de l'époque sur une grille
  ancrée à minuit : les grilles de tous les fichiers et de tous les jours coïncident.
  Un `.H` créé par SnooPy (un par `.bin`) s'appelle `<nom de la piste>_<heure de sa
  première époque>.H`, au format des `.bin` (ex. `Hypnogram_2026-01-01_00-00-00-000.H`) ;
  un nom déjà pris reçoit `_v2`, `_v3`… (jamais d'écrasement). Les anciens noms
  (`<enregistrement>_<piste>_001.H`…) restent lisibles : le `.epochs.tsv` les référence.
* **Hypnodensité** (option, scorage automatique) : deux lignes de plus dans l'en-tête d'un
  `.epochs.tsv`, `# density` (fichier, chemin relatif au `.epochs.tsv`, ex.
  `Rat1_autoscored_Automatic_hypnogram_density.bin`) et `# density_codes` (codes des états,
  séparés par `,`, ex. `1,2,3,4`). Le fichier contient, pour chaque valeur de l'hypnogramme
  (même origine, même `rate`), la probabilité de chaque état dans l'ordre de `density_codes` :
  float32 petit-boutiste, valeurs entrelacées (`n × nombre d'états`). Une version de SnooPy
  qui ne connaît pas l'hypnodensité garde ces deux lignes telles quelles.

`label`, `start_time` et `time` sont informatifs (recalculés à chaque sauvegarde).
Un fichier n'est jamais écrasé par une nouvelle piste (suffixe `_2`, `_v2`…). Une piste
retirée part dans `Events/Deleted/` à l'enregistrement.

## Résultat du scorage non supervisé (`*_unsupervised.npz`)

Écrit seulement sur demande (bouton « Enregistrer… » de la fenêtre), dans un fichier nouveau
(nom proposé : `<enregistrement>_unsupervised.npz`, suffixe `_2`… s'il existe). Archive NumPy
compressée, sans objet Python (`allow_pickle=False`) :

* `header` : texte JSON, `{version, step, origin, profile_keys, interp_keys, order_note, meta}` ;
  `meta` = réglages (rôle de chaque voie par nom, préréglage, fenêtre et pas (fixes : 2 s, 1 s),
  normalisation (`norm`), `notch`, `pulse`, rééchantillonnage, méthode, nombre de clusters, lissage,
  contexte, `weights` (poids de chaque modalité : `eeg`, `emg`, `movement`, `posture`, `pulse`,
  `other` ; défaut 1, posture 0), activité soutenue, nom de la piste) et `names` (état choisi pour
  chaque cluster). Un fichier sans `weights` se recharge avec tous les poids à 1 ; la clé ancienne
  `advanced` est ignorée.
* `labels` (n) cluster de chaque pas (`-1` activité soutenue, `-2` non classé) ; `proba` (n × k)
  hypnodensité des clusters ; `Z2` (n × 2) nuage UMAP ; `active` (n) ; `bic_k`, `bic_v` ;
  `profiles` (mesures × k) ; `interp` (mesures × n, mesures lisibles par pas) ; `spectra`
  (k × bandes, option) ; `Z` (n × 8, float32) réduction utilisée pour le clustering et `mask` (n) pas
  classés (option : refaire le clustering sans recalcul après chargement). Les mesures elles-mêmes
  ne sont pas enregistrées (trop volumineuses). Le pas `i` couvre `[origin + i·step, origin + (i+1)·step)` (s depuis le
  début de l'enregistrement).

## Modèle de scorage automatique (`*.psmodel`)

Écrit seulement sur demande (« Enregistrer le modèle… »). Fichier pickle Python
`{"version": 3, "model": job.Model}` : forêt aléatoire, transitions du HMM, états, règles
(`norm` : `inactive` (défaut) / `inactive_daily` / `activity` / `all`, `qw` : `split` (défaut) /
`learnt` / `activity` (décision AW / QW par seconde), `activity_source` : `compute` (VeDBA > 0,05 g,
≥ 1 s, défaut) / `track` (piste `activity_track`), `pulse`, `notch`, `resample`, lissage…)
et noms des descripteurs de la chaîne commune (`snoopy/core/vigilance.py`, nommés par rôle :
`EEG1 …`, `EMG1 …`, `Movement`, `PPG1 …` ; toutes les mesures normalisées sur la référence `norm`,
pas de cohérence EEG). Versions refusées au chargement (« entraîner un nouveau modèle ») :
2 (chaîne commune avec cohérence, EMG / mouvement normalisés sur tout l'enregistrement) et 1
(anciennes mesures : EEG moyenné, rapport thêta / delta, EMG 20–45 Hz). À n'ouvrir que s'il
vient de SnooPy (pickle).

## Imports et anciens fichiers

* `.exp` v1 (SlipAnalysis) : lu, jamais modifié ; l'enregistrement propose un `.exp` v3 à côté.
* `.exp` v2 : lu, puis migré en v3 au premier enregistrement (copie `<nom>.exp.v2.bak`) ;
  ses pistes sont réécrites dans `Events/` (les `.H` existants sont référencés sur place).
* Imports BORIS, `.mat` SlipAnalysis, hypnogrammes d'un autre `.exp` : convertis en pistes
  SnooPy dans `Events/` ; les fichiers d'origine ne sont pas modifiés.
* Aucun fichier de données (`.bin`, vidéos, `.H` d'origine) n'est déplacé ni copié.
