# Format EXP v2

Fichier XML (UTF-8). Les chemins (`FileName`) sont relatifs au dossier du `.exp`.
Les dates (`TStart`) sont en ISO 8601 avec millisecondes et décalage GMT :
`2026-10-25T11:09:00.880+01:00` (`Z` accepté pour UTC). `Duration` est en ms (informatif).

```xml
<Animal>
  <FormatVersion>2</FormatVersion>
  <Name>PA</Name>

  <AcquisitionGroups>                     <!-- 1 groupe = 1 fréquence, fichiers .bin entrelacés -->
    <Group>
      <Name>Ephy</Name>
      <SamplingRate>256</SamplingRate>
      <AcquisitionType>int16</AcquisitionType>  <!-- int16 uint16 int24 uint24 int32 uint32 float32 -->
      <NbChan>16</NbChan>                 <!-- nb de colonnes du .bin -->
      <HeaderOffset>0</HeaderOffset>      <!-- octets à sauter en début de fichier -->
      <Files>
        <File><FileName>PA_Ephy_….bin</FileName><TStart>…</TStart><Duration>…</Duration></File>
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

  <ScoringTracks>                         <!-- autant de pistes que voulu -->
    <Track>
      <Name>Hypnogram</Name>
      <Type>Epoch</Type>                  <!-- discrète -->
      <SamplingRate>1</SamplingRate>      <!-- valeurs stockées par seconde (réglable) -->
      <EpochDuration>30</EpochDuration>   <!-- multiple de 1/SamplingRate -->
      <DataType>int16</DataType>
      <DefaultCode>0</DefaultCode>
      <Files><File><FileName>….H</FileName><TStart>…</TStart><Duration>…</Duration></File></Files>
      <Statuses>
        <Status><Level>1</Level><Label>AW</Label><Key>1</Key><Color>#0000ff</Color></Status>
      </Statuses>
    </Track>
    <Track>
      <Name>Evenements</Name>
      <Type>Event</Type>                  <!-- continue : intervalles [début, fin) -->
      <AllowOverlap>true</AllowOverlap>
      <Files><File><FileName>….events.tsv</FileName><TStart>…</TStart></File></Files>
      <Statuses>…</Statuses>
    </Track>
    <Track>
      <Name>Stimulations</Name>
      <Type>Marker</Type>                 <!-- événements discrets : instants sans durée -->
      <Files><File><FileName>stims.tsv</FileName><TStart>…</TStart></File></Files>
      <Statuses>…</Statuses>
    </Track>
  </ScoringTracks>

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

  <StimulationChannelId>0</StimulationChannelId>
</Animal>
```

## Conversion en unités physiques

    phys = ((ADC − AdcZero) × AcquisitionRangeMax / 2^bits − Offset) / Gain

`bits` = 16, 24 ou 32 selon `AcquisitionType` (pour `float32` : `phys = (valeur − Offset) / Gain`).
C'est la formule de `ADC2Real.m`, avec en plus `AdcZero` (utile pour les données 24 bits non signées).

## Pistes Epoch (discrètes)

* Fichier binaire little-endian (`DataType`), une valeur toutes les `1/SamplingRate` s.
  `int16` par défaut. Avec `SamplingRate=1`, c'est le format `.H` historique : les `.H` MATLAB (uint16) sont lus à l'identique tant que les codes restent < 32768.
* **Chaque fichier commence au premier multiple de `EpochDuration`** sur une grille
  ancrée à minuit (même règle que `CreateEmptyHypno.m`) et contient un nombre entier
  d'époques : les grilles de tous les fichiers et de tous les jours coïncident.

## Pistes Event (continues)

TSV UTF-8 avec en-tête :

| start_s | end_s | code | label | comment | start_time |
|---|---|---|---|---|---|
| 10.5000 | 11.2500 | 1 | Artefact | | 2026-10-25T11:09:11.380+01:00 |

`start_s` et `end_s` sont relatifs au `TStart` de la piste. `label` et `start_time` sont
informatifs : ils sont recalculés à chaque sauvegarde. La colonne optionnelle `channel` indique la ou les
voies de l'événement (noms séparés par `,`, vide pour toutes les voies).

Éléments optionnels d'une piste Event :

```xml
<Display>channel</Display>     <!-- all (toute la hauteur, défaut) | channel (sur la voie) | band (bandeau en haut) -->
<SaveFile>…events.tsv</SaveFile>  <!-- ancien : .mat lu sur place ; les imports .mat sont désormais convertis en TSV dans Events/ -->
```

Le `<File>` d'une piste Event peut pointer directement vers un `.mat` de détection SlipAnalysis
(`Data.Event.Deb/End/Type` en s depuis le début de l'enregistrement, `Data.Settings(Type+1).Chan` = numéro(s)
de voie à partir de 1). Il est lu sur place et jamais réécrit : une piste modifiée est enregistrée dans `SaveFile`.
Les `.mat` v7.3 (HDF5) demandent la bibliothèque `h5py`.

## Configuration d'acquisition

`<ConfigFile>` (optionnel, à la racine) : chemin du fichier de configuration d'origine (`.cfg` Phynitty),
laissé à sa place. Aucun fichier de données n'est déplacé ni copié par PySleep : le `.exp` mémorise les chemins
et il est de préférence placé à la racine commune des fichiers.

## Pistes Marker (événements discrets)

Ce sont des instants ponctuels : stimulations, TTL, triggers, marqueurs manuels. Le fichier est un TSV UTF-8 :

| time_s | code | label | comment | time |
|---|---|---|---|---|
| 12.500000 | 1 | Stim | | 2026-10-25T11:09:13.380+01:00 |

Seules les colonnes `time_s` et `code` sont obligatoires, ce qui permet de pointer directement vers
un export du système d'acquisition. Un fichier qui n'a pas été modifié dans PySleep n'est jamais réécrit.

## Compatibilité

PySleep lit encore les `.exp` v1 (`<Acquisition>`, `<Hypnogram>`, `<Videos>`, dates sans
fuseau interprétées en heure locale, couleurs ARGB décimales), mais écrit toujours en v2.

## Dossier `Events/` et fichiers de pistes PySleep

Toutes les pistes de scorage créées ou importées (hypnogrammes `.H`, événements
`.events.tsv`, marqueurs `.markers.tsv`) sont enregistrées dans un dossier
`Events/` à côté du `.exp`. Les imports (BORIS, `.mat` SlipAnalysis, hypnogrammes
d'un autre `.exp`) sont convertis : les fichiers d'origine ne sont jamais modifiés.
Un fichier existant n'est jamais écrasé (suffixe `_2`, `_v2`...). Les pistes plus
anciennes, dans `Scoring/`, restent lues à leur place.

Les TSV d'événements et de marqueurs sont auto-descriptifs : un en-tête `#`
précède l'en-tête de colonnes.

```
# PySleep events 1
# name	BORIS breathing
# source	\serveur\...\test.boris
# tstart	2026-01-24T11:50:00.566+01:00
# state	1	breathing	b	#ff0000	When one nostril is opened
start_s	end_s	code	label	comment	start_time	channel
529342.5420	529344.2750	1	breathing		2026-01-30T14:52:23.108+01:00
```

Marqueurs : `# PySleep markers 1`, puis colonnes `time_s code label comment time`.
Les temps (`start_s`, `time_s`) sont en secondes depuis `tstart`. Les descriptions
sont échappées (`\n`, `\`).
