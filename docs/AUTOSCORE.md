# Scorage automatique — guide technique et travail en lot

Ce document explique comment **apprendre** un modèle de scorage et **scorer** des
enregistrements **sans ouvrir SnooPy**, en ligne de commande ou depuis vos propres scripts
Python, pour traiter des dizaines d'animaux d'un coup.

Il complète :

- le manuel (§ 10.4) pour la fenêtre *Outils ▸ Scorage automatique* ;
- [FORMAT.md](FORMAT.md) pour le détail des fichiers.

Le code est le même partout : le plugin `snoopy/plugins/autoscore/`. Un modèle `.psmodel`
appris en ligne de commande s'ouvre dans la fenêtre (*Utiliser un modèle enregistré*), et
inversement.

---

## Sommaire

1. [Vue d'ensemble](#1-vue-densemble)
2. [Préparer l'environnement](#2-préparer-lenvironnement)
3. [Les données d'entrée](#3-les-données-dentrée)
4. [Travailler en lot : `tools/autoscore_batch.py`](#4-travailler-en-lot--toolsautoscore_batchpy)
5. [Recettes](#5-recettes)
6. [Les fichiers produits](#6-les-fichiers-produits)
7. [L'algorithme](#7-lalgorithme)
8. [Appeler le code depuis Python](#8-appeler-le-code-depuis-python)
9. [Limites et pièges](#9-limites-et-pièges)
10. [Les autres outils](#10-les-autres-outils)

---

## 1. Vue d'ensemble

```
          APPRENTISSAGE (une fois)                         SCORAGE (chaque nouvel animal)

 .exp scorés à la main ──► descripteurs (1 / s) ─┐      .exp à scorer ──► descripteurs (1 / s)
 (piste « Hypnogram »)     + mouvement           │                        + mouvement
                                                 ▼                              │
                          forêt aléatoire + HMM ──► modèle.psmodel ─────────────┤
                                                                                ▼
                                                    hypnogramme à la seconde + hypnodensité
                                                    -> nouvelles pistes / nouveau .exp / .csv
```

Trois points à retenir :

- **Une décision par seconde.** Les époques du scorage manuel (5 s, par exemple) ne servent
  qu'à la comparaison.
- **Les données ne sont jamais modifiées.** Les `.bin`, les `.H` et le `.exp` d'origine
  restent intacts. Le résultat est écrit dans de **nouvelles** pistes ou un **nouveau**
  fichier, sans jamais écraser un fichier existant.
- **Un modèle se réutilise.** Le modèle s'applique à des animaux dont les voies ont d'autres
  noms, pourvu qu'ils aient les **mêmes rôles** : même nombre de voies EEG, dans le même
  ordre, un EMG, et l'accéléromètre et le PPG si le modèle s'en sert.

## 2. Préparer l'environnement

Tout se lance avec le Python de l'environnement conda `pysleep`. Il contient numpy, scipy,
scikit-learn et les autres dépendances.

```powershell
conda activate pysleep
cd D:\Python\SnooPy
python tools\autoscore_batch.py -h
```

Le script trouve SnooPy tout seul, à partir de son propre dossier. Vous pouvez donc le
lancer de n'importe où avec son chemin complet, par exemple
`python D:\Python\SnooPy\tools\autoscore_batch.py …`.

Sans activer l'environnement, appelez directement son Python :
`%USERPROFILE%\.conda\envs\pysleep\python.exe` ou
`%LOCALAPPDATA%\miniforge3\envs\pysleep\python.exe`, selon le PC.

> **PowerShell et le caractère `@`.** Une liste de fichiers s'écrit `@liste.txt` (voir § 4.1).
> En PowerShell, `@` en début de mot a un autre sens : mettez l'argument **entre
> guillemets**, `"@D:\listes\train.txt"`.

## 3. Les données d'entrée

### Enregistrements

- Fichiers `.exp` SnooPy (v2 ou v3) et leurs `.bin`.
- Un ancien `.exp` v1 (SlipAnalysis) se score aussi : le résultat est alors toujours un
  nouveau fichier, et l'ancien n'est pas converti.
- Chaque enregistrement peut avoir sa propre fréquence d'échantillonnage par voie.

### Voies, par rôle

| Rôle | Obligatoire | Deviné d'après le nom | Option pour le forcer |
|---|---|---|---|
| EEG (une ou plusieurs) | oui | commence par `eeg` | `--eeg "EEG1,EEG2"` (dans l'ordre) |
| EMG | oui | commence par `emg` | `--emg "EMG"` |
| Accéléromètre X, Y, Z | non, mais nécessaire pour le mouvement (voir § 7) | `accX…`, `accY…`, `accZ…` | `--acc "AccX,AccY,AccZ"`, ou `--acc none` |
| PPG (pouls) | non | contient `ppg` ou `pleth`, ou commence par `pulse` | `--ppg "PPG"`, ou `--ppg none` |

L'outil affiche, pour chaque fichier, les voies retenues. Vérifiez-les à la première
utilisation.

### Piste de référence (apprentissage seulement)

C'est une piste d'**époques** (hypnogramme) scorée à la main, par exemple « Hypnogram ».

- Par défaut, l'outil prend la première piste d'époques qui contient des valeurs scorées.
  `--track "Hypnogram"` la nomme explicitement.
- Les états appris sont ceux de la piste, hors état par défaut et `ND`.
  `--states "AW,QW,SWS,PS"` les choisit.
- Les époques non scorées sont ignorées, ainsi que les états non appris.
- Les états de **sommeil** servent à repérer le jour pour la période apprise. Ils sont
  devinés d'après leur nom (SWS, PS, NREM, REM…) ; `--sleep "SWS,PS"` les impose.

### Organisation conseillée

```
D:\Data\Cohorte1\
    rat1\rat1.exp, *.bin, Events\…        (scoré à la main)
    rat2\rat2.exp …
    rat7\rat7.exp …                        (à scorer)
D:\Modeles\                                (modèles .psmodel)
D:\Resultats\                              (résultats, hors du dossier des données)
D:\Cache\autoscore\                        (cache des descripteurs)
```

## 4. Travailler en lot : `tools/autoscore_batch.py`

```
python tools\autoscore_batch.py train <modèle.psmodel> <entrées…> [options]
python tools\autoscore_batch.py score <modèle.psmodel> <entrées…> [options]
python tools\autoscore_batch.py info  <modèle.psmodel>
```

### 4.1 Les entrées

Les entrées se combinent librement :

- un fichier `.exp` ;
- un **dossier** : tous les `.exp` qu'il contient, sous-dossiers compris, sauf les
  résultats `*_autoscored*.exp` et les fichiers dont le nom commence par un point (les
  anciens `.exp` de SlipAnalysis, nommés `.exp`) ;
- une **liste** `@liste.txt` : un chemin (fichier ou dossier) par ligne ; les lignes qui
  commencent par `#` sont des commentaires. Un chemin relatif s'entend par rapport au dossier
  de la liste.

Un même fichier n'est traité qu'une fois.

### 4.2 Apprendre un modèle (`train`)

```powershell
# tous les animaux scorés d'un dossier, réglages par défaut (ceux de la fenêtre)
python tools\autoscore_batch.py train D:\Modeles\cohorte1.psmodel D:\Data\Cohorte1 --cache D:\Cache\autoscore

# animaux choisis, états choisis, 3 calculs en parallèle
python tools\autoscore_batch.py train D:\Modeles\cohorte1.psmodel "@D:\listes\train.txt" `
    --states "AW,QW,SWS,PS" --track "Hypnogram" --jobs 3 --cache D:\Cache\autoscore
```

Au fil du calcul, l'outil affiche :

- les voies de chaque fichier ;
- les heures apprises par état ;
- la précision « hors échantillon » de la forêt aléatoire ;
- le **kappa** sur les heures scorées **non apprises**, par fichier puis au total, comparé
  sur les époques du scorage manuel.

Le modèle n'est jamais écrasé : s'il existe déjà, l'outil s'arrête. `--overwrite` le
remplace.

**Période apprise** (`--period`, `--hours N`) :

| Valeur | Secondes apprises | Usage |
|---|---|---|
| `phases` (défaut) | N h au milieu du jour + N h au milieu de la nuit (jour = les 12 h les plus riches en sommeil) | enregistrements de 24 h ou plus, scorés en entier |
| `first` | les N premières heures scorées | scorage manuel partiel, au début |
| `all` | tout le scoré | peu de données ; pas de mesure de concordance |

Les heures scorées non apprises servent à mesurer la concordance. Un état absent de la
période apprise est retiré, avec un message.

### 4.3 Scorer (`score`)

```powershell
# nouvelles pistes « Automatic hypnogram » + « Automatic hypnodensity » dans chaque enregistrement
python tools\autoscore_batch.py score D:\Modeles\cohorte1.psmodel D:\Data\Cohorte2

# nouveaux .exp dans un dossier de résultats (le dossier des données n'est pas touché),
# avec la copie du scorage manuel pour comparer, et un .csv seconde par seconde
python tools\autoscore_batch.py score D:\Modeles\cohorte1.psmodel D:\Data\Cohorte1 `
    --out-dir D:\Resultats\cohorte1 --copy-track "Hypnogram" --csv --jobs 4 --cache D:\Cache\autoscore
```

Il y a trois façons d'écrire le résultat :

| Option | Résultat | Où |
|---|---|---|
| `--out tracks` (défaut) | nouvelles pistes dans l'enregistrement | `Events\` de l'enregistrement ; le `.exp` n'est pas réécrit |
| `--out file` | nouveau `<nom>_autoscored.exp` | à côté de l'original |
| `--out-dir DOSSIER` | nouveau `DOSSIER\<nom>\<nom>_autoscored.exp` | où vous voulez ; il lit les `.bin` d'origine sur place, sans les copier |

Un nom déjà pris reçoit un suffixe : `_2` pour un fichier, `(2)` ou `_v2` pour une piste.
Rien n'est écrasé.

Un fichier en erreur (voie manquante, voies incompatibles…) n'arrête pas le lot. L'erreur
est affichée, et à la fin la commande se termine avec le **code 1**, utile dans un script.
Un fichier auquel il manque l'accéléromètre ou le PPG demandé par le modèle est ignoré, avec
un message.

### 4.4 Décrire un modèle (`info`)

```powershell
python tools\autoscore_batch.py info D:\Modeles\cohorte1.psmodel
```

Affiche les états, les voies attendues, les règles, les fichiers appris, la date et le kappa.

### 4.5 Cache et calcul en parallèle

- **Durée du calcul.** Le calcul des descripteurs est l'étape longue. Les apprendre ou les
  prédire prend peu de temps.
- **Cache** (`--cache DOSSIER`). Les descripteurs et le mouvement de chaque enregistrement y
  sont gardés (`feat_*.npz`, `act_*.npz`). Relancer un apprentissage, par exemple avec
  d'autres états, une autre période ou un autre lissage, ou scorer les mêmes fichiers, ne
  les recalcule pas.
  - Le cache est invalidé automatiquement si le `.exp` change (sa date), ou si les voies ou
    les réglages du signal changent (normalisation, notch, pouls, rééchantillonnage).
  - Sans `--cache`, un dossier temporaire est utilisé, puis effacé.
  - Le cache peut être vidé à tout moment : il sera recalculé.
- **Parallèle** (`--jobs N`). N enregistrements sont calculés en même temps, dans des
  processus séparés. Comptez la mémoire d'un enregistrement par processus ; 3 ou 4 suffisent
  sur un PC de bureau. La forêt aléatoire utilise déjà tous les cœurs.

### 4.6 Toutes les options

Communes à `train` et `score` :

| Option | Défaut | Rôle |
|---|---|---|
| `--eeg`, `--emg`, `--acc`, `--ppg` | devinées | voies (§ 3) |
| `--cache DOSSIER` | temporaire | cache des descripteurs |
| `--jobs N` | 1 | enregistrements calculés en parallèle |
| `--activity compute\|track` | `compute` | mouvement calculé (VeDBA > 0,05 g, ≥ 1 s) ou lu dans une piste d'événements |
| `--activity-track NOM` | `Activity` | piste de mouvement (créée par *Outils ▸ Détection de l'activité*) |
| `--strength X` | 0,1 | lissage HMM : 0 = aucun, 1 = fort |

Au scorage, ces trois dernières options ne sont pas obligatoires : elles remplacent celles
du modèle. Toutes les autres règles sont **fixées par le modèle**.

`train` seulement :

| Option | Défaut | Rôle |
|---|---|---|
| `--track NOM` | première piste scorée | piste de référence |
| `--states` / `--sleep` | tous / d'après les noms | états appris / états de sommeil |
| `--period phases\|first\|all`, `--hours N` | `phases`, 2 | période apprise |
| `--norm inactive\|inactive_daily\|activity\|all` | `inactive` | référence de la normalisation (§ 7) |
| `--qw split\|learnt\|activity` | `split` | séparation de l'éveil calme (§ 7) |
| `--activity-smooth S` | 10 | s, pour `--norm activity` |
| `--notch 0\|50\|60` | 0 | notch secteur de l'EEG |
| `--pulse "MIN,MAX"` | `200,700` | plage du pouls en bpm (rat ; humain : `40,180`) |
| `--resample HZ` | aucun | fréquence commune (sinon chaque voie à sa fréquence) |
| `--overwrite` | non | remplacer un modèle existant |

`score` seulement :

| Option | Défaut | Rôle |
|---|---|---|
| `--out tracks\|file`, `--out-dir DOSSIER` | `tracks` | où écrire (§ 4.3) |
| `--name NOM` | `Automatic hypnogram` | nom de la piste ; l'hypnodensité s'appelle alors `NOM (hypnodensity)` |
| `--no-density` | non | sans piste d'hypnodensité |
| `--copy-track NOM` | aucune | nouveau `.exp` : y copier cette piste (« NOM (manual copy) ») |
| `--csv` | non | aussi un `.csv` seconde par seconde (§ 6) |

## 5. Recettes

### 5.1 Un modèle par cohorte, puis chaque nouvel animal

```powershell
python tools\autoscore_batch.py train D:\Modeles\cohorte1.psmodel D:\Data\Cohorte1 --cache D:\Cache\autoscore
python tools\autoscore_batch.py score D:\Modeles\cohorte1.psmodel D:\Data\Cohorte1\rat8 D:\Data\Cohorte1\rat9
```

Ouvrez ensuite l'animal dans SnooPy : les pistes « Automatic hypnogram » et « Automatic
hypnodensity » sont là. Fermez d'abord l'enregistrement dans SnooPy s'il était ouvert pendant
le scorage (voir § 9).

### 5.2 Évaluer honnêtement : transfert, un animal laissé de côté

Chaque animal est scoré par un modèle appris sur **les autres**. C'est la situation réelle
d'un nouvel animal. Le cache évite de recalculer les descripteurs à chaque tour.

```powershell
$data  = "D:\Data\Cohorte1"
$rats  = "rat1", "rat2", "rat3", "rat4", "rat5"
foreach ($r in $rats) {
    $train = $rats | Where-Object { $_ -ne $r } | ForEach-Object { "$data\$_" }
    python tools\autoscore_batch.py train "D:\Modeles\transfert\sans_$r.psmodel" $train `
        --cache D:\Cache\autoscore --overwrite
    python tools\autoscore_batch.py score "D:\Modeles\transfert\sans_$r.psmodel" "$data\$r" `
        --out-dir D:\Resultats\transfert --copy-track "Hypnogram" --cache D:\Cache\autoscore
}
# rapport de concordance : tous les animaux réunis, puis un par un
$res = (Get-ChildItem D:\Resultats\transfert -Recurse -Filter *_autoscored*.exp).FullName
python tools\scoring_report.py D:\Resultats\transfert\rapport.md $res --ref "manual copy"
```

`scoring_report.py` compare chaque piste à la référence, ici la copie du manuel. Le rapport
`rapport.md`, avec un `.csv` à côté, contient :

- les matrices de concordance ;
- la sensibilité, la spécificité, la VPP et le F1 par état ;
- le kappa, à la seconde et par époque du manuel.

**Deux façons de compter les époques.** `scoring_report.py` donne à chaque époque l'état
majoritaire de ses secondes. Le kappa affiché à la fin de `train` suit la convention d'un
scorage manuel rongeur : une époque d'éveil est AW dès qu'elle contient au moins 1 s d'AW
(`J.to_epochs`). Le second est plus élevé, car beaucoup d'époques AW du manuel n'ont que
quelques secondes de mouvement. Exemple, 6 rats ISIKOU de 24 h en transfert (2026-12-08) :
kappa 0,809 avec la majorité, **0,862** avec la convention (F1 AW 0,96, QW 0,70, SWS 0,92,
PS 0,91). Pour obtenir ce second chiffre sur vos résultats, voir § 8.3.

### 5.3 Comparer des réglages

```powershell
foreach ($n in "inactive", "all") {
    python tools\autoscore_batch.py train "D:\Modeles\essai_$n.psmodel" D:\Data\Cohorte1 `
        --norm $n --cache D:\Cache\autoscore --overwrite
}
```

Le kappa sur les heures non apprises s'affiche à la fin de chaque apprentissage. Pour une
comparaison par transfert, reprenez § 5.2 avec chaque réglage.

### 5.4 Voies aux noms différents selon les animaux

Faites un appel `score` par groupe de fichiers, avec les options de voies de ce groupe :

```powershell
python tools\autoscore_batch.py score D:\Modeles\m.psmodel "@D:\listes\boitier_A.txt" --eeg "EEG L,EEG R" --emg "EMG1"
python tools\autoscore_batch.py score D:\Modeles\m.psmodel "@D:\listes\boitier_B.txt" --eeg "ECoG1,ECoG2" --emg "Neck"
```

### 5.5 Lancer un long lot et garder le journal

```powershell
python tools\autoscore_batch.py score D:\Modeles\m.psmodel D:\Data\Cohorte2 --out-dir D:\Resultats\c2 `
    --csv --jobs 4 --cache D:\Cache\autoscore 2>&1 | Tee-Object D:\Resultats\c2\journal.txt
if ($LASTEXITCODE -ne 0) { Write-Host "au moins un fichier en erreur : voir le journal" }
```

## 6. Les fichiers produits

| Fichier | Contenu |
|---|---|
| `modèle.psmodel` | modèle appris : forêt aléatoire, HMM, états, règles, noms des descripteurs, informations d'apprentissage (fichiers, heures, kappa). Pickle Python : n'ouvrez que des modèles venant de SnooPy. Voir [FORMAT.md](FORMAT.md#modèle-de-scorage-automatique-psmodel). |
| `Events\<nom>_Automatic_hypnogram.epochs.tsv` + `.H` | hypnogramme à la seconde (époque 1 s), mêmes états, codes et couleurs que la piste de référence apprise |
| `Events\<nom>_Automatic_hypnodensity.epochs.tsv` + `_density.bin` | la même décision, plus la probabilité de chaque état à chaque seconde (float32, voir [FORMAT.md](FORMAT.md#pistes-de-scorage-events)) |
| `<nom>_autoscored.exp` | nouvel enregistrement qui lit les `.bin` d'origine ; il contient seulement les pistes du résultat (+ la copie du manuel avec `--copy-track`) |
| `<…>_<piste>.csv` (`--csv`) | une ligne par seconde (colonnes ci-dessous) |

Colonnes du `.csv` :

- `second` : secondes depuis le début de l'enregistrement ;
- `clock` : heure de la seconde ;
- `state` : état choisi ;
- `probability` : sa probabilité ;
- `p_AW`, `p_QW`… : probabilité de chaque état, dans l'ordre des états du modèle ;
- `movement_s` : temps de mouvement dans la seconde, si le modèle se sert du mouvement.

Lecture rapide en Python :

```python
import pandas as pd
d = pd.read_csv(r"D:\Resultats\c2\rat8\rat8_autoscored_Automatic_hypnogram.csv")
print(d["state"].value_counts(normalize=True))          # part du temps par état
incertain = d["probability"] < 0.6                        # secondes à vérifier
```

## 7. L'algorithme

Il est décrit en détail dans le manuel, § 10.4. En résumé :

1. **Descripteurs, une ligne par seconde** (fenêtre d'analyse de 2 s, pas de 1 s). C'est la
   **chaîne commune** au scorage non supervisé (`snoopy/core/vigilance.py`). Chaque voie est
   traitée à sa fréquence et nommée par son **rôle** (`EEG1`, `EEG2`, `EMG1`, `Movement`…).
   - **EEG**, par voie (passe-haut 0,3 Hz, notch en option) : spectre par bandes de 1 Hz, pente
     1/f, pic spectral sans le 1/f, SEF90, entropie spectrale, paramètres de Hjorth… ; aucune
     bande nommée ni rapport.
   - **EMG** (passe-haut 10 Hz) : tonus, octaves, bouffées.
   - **Accéléromètre** : VeDBA (moyenne, variabilité, part du temps > 0,02 g) et posture.
   - **PPG** : pouls.
2. **Normalisation par enregistrement** : médiane et écart interquartile, calculés sur une
   **référence** (`--norm`) :

   | `--norm` | Référence |
   |---|---|
   | `inactive` (défaut) | phases d'inactivité détectées automatiquement |
   | `inactive_daily` | inactivité des 24 h centrées sur chaque heure (expériences de plusieurs jours) |
   | `activity` | secondes sans mouvement d'après la piste d'activité |
   | `all` | tout l'enregistrement |

   Viennent ensuite l'EMG relatif et le **contexte** : moyennes sur ± 5 s et ± 30 s.
3. **Forêt aléatoire** : 400 arbres, classes pondérées pour que les états rares, comme le PS,
   comptent autant que les autres.
4. **Lissage HMM** : transitions apprises, aucune interdite, force `--strength` (0,1).
5. **Éveil calme** (`--qw`) :

   | `--qw` | Méthode |
   |---|---|
   | `split` (défaut) | les 4 états appris ; ensuite, chaque seconde prédite AW ou QW devient AW si l'animal bouge pendant toute la seconde (VeDBA > 0,05 g, mouvements d'au moins 1 s), QW sinon |
   | `learnt` | le QW appris comme les autres états, sans le mouvement |
   | `activity` | 3 états appris (éveil, SWS, PS), puis la même séparation |

   `split` et `activity` demandent le mouvement :
   - `--activity compute` : calculé sur l'accéléromètre ;
   - `--activity track` : lu dans une piste d'événements.

**Fixe** (pas d'option) : fenêtre 2 s, pas 1 s, filtres, descripteurs, contexte, 400 arbres.

**Fixé à l'apprentissage** (gardé par le modèle) : normalisation, éveil calme, notch, pouls,
rééchantillonnage.

**Modifiable au scorage** : lissage et source du mouvement.

## 8. Appeler le code depuis Python

SnooPy n'est pas un paquet installé. Ajoutez son dossier au chemin Python avec `sys.path`
(comme ci-dessous) ou avec la variable `PYTHONPATH`, puis importez le plugin. Ce code
n'utilise pas Qt : il tourne dans un script, un notebook ou sur un serveur de calcul.

### 8.1 Apprendre, enregistrer, scorer

```python
import sys
sys.path.insert(0, r"D:\Python\SnooPy")

import numpy as np
from snoopy.io.exp import load_exp
from snoopy.plugins.autoscore import job as J, scorer as A

CLASSES = ["AW", "QW", "SWS", "PS"]
rules = dict(J.DEFAULT_RULES)                  # mêmes défauts que la fenêtre

def prepare(path, rules, use_acc=True, use_ppg=False):
    """Descripteurs (n secondes × descripteurs) et mouvement d'un enregistrement."""
    rec = load_exp(path)
    cm = J.ChannelMap.guess(rec)               # ou J.ChannelMap(["EEG1"], "EMG", ["AccX", "AccY", "AccZ"], "")
    n = int(rec.duration // 1)
    act = J.resolve_reference(J.reference(rec, rules, n), path, rules)   # None si inutile
    eeg, emg, acc = cm.resolve(rec)
    inact = act["inactive"] if (J.norm_of(rules) == "activity" and act) else None
    X, names = A.features(rec, (eeg, emg, acc if use_acc else None, cm.ppg_channel(rec) if use_ppg else None),
                          pulse=rules["pulse"], resample=rules["resample"], notch=rules["notch"],
                          norm=J.norm_of(rules), ref=inact)
    return rec, X, names, act

# --- apprentissage
train = [r"D:\Data\Cohorte1\rat1\rat1.exp", r"D:\Data\Cohorte1\rat2\rat2.exp"]
Xs, ys = [], []
for p in train:
    rec, X, names, act = prepare(p, rules)
    ref = next(t for t in J.epoch_tracks(rec) if t.name == "Hypnogram")
    y = J.track_labels(ref, len(X), CLASSES)                 # indice d'état par seconde, -1 = non scoré
    m = J.train_mask(y, "phases", 2.0, sleep_idx=[2, 3])     # 2 h jour + 2 h nuit
    Xs.append(X)
    ys.append(np.where(m, y, -1))
states = [(s.code, s.label, s.key, s.color) for s in ref.states]
model = J.Model(CLASSES, states, ref.default, rules, names, has_acc=True).fit(Xs, ys)
model.save(r"D:\Modeles\cohorte1.psmodel")

# --- scorage
model = J.Model.load(r"D:\Modeles\cohorte1.psmodel")
p = r"D:\Data\Cohorte1\rat7\rat7.exp"
rec, X, names, act = prepare(p, model.rules, model.has_acc, model.has_ppg)
assert names == model.names                                   # mêmes rôles de voies que le modèle
pred, conf, post = model.predict(X, full=True, ref=act)       # indices d'états, probabilité, hypnodensité
print({c: f"{np.mean(pred == k):.0%}" for k, c in enumerate(model.classes)})
J.write_result(p, model, pred, post, mode="file", copy_track="Hypnogram",
               dest=r"D:\Resultats\rat7\rat7_autoscored.exp")
```

### 8.2 Fonctions utiles

| Fonction | Rôle |
|---|---|
| `J.ChannelMap.guess(rec)` / `.resolve(rec)` | voies devinées / objets voies |
| `A.features(rec, (eeg, emg, acc, ppg), …)` | descripteurs `(X, noms)`, une ligne par seconde |
| `J.reference(rec, rules, n)` + `J.resolve_reference(…)` | mouvement : `{"inactive", "active_s"}` ou `None` |
| `J.track_labels(piste, n, classes)` | étiquettes par seconde d'une piste d'époques |
| `J.train_mask(y, mode, heures, sleep_idx)` | secondes apprises (`phases`, `first`, `all`) |
| `J.Model(…).fit(Xs, ys)`, `.predict(X, full=True, ref=act)` | apprentissage / prédiction |
| `J.Model.save(path)` / `J.Model.load(path)` | modèle `.psmodel` |
| `J.write_result(path, model, pred, post, mode, name, copy_track, dest)` | écriture du résultat (§ 6) |
| `J.to_epochs(pred, classes, *J.track_grid(piste_manuelle))` | ramener la prédiction aux époques du manuel, pour comparer |
| `J.scoring_metrics(y_ref, y_test, classes)` | kappa, confusion, sensibilité, spécificité, F1… |

### 8.3 Comparer au scorage manuel

```python
man = next(t for t in J.epoch_tracks(rec) if t.name == "Hypnogram")
y_man = J.track_labels(man, len(pred), model.classes)
y_auto = J.to_epochs(pred, model.classes, *J.track_grid(man))       # sur les époques du manuel
m = J.scoring_metrics(y_man, y_auto, model.classes)
print(f"kappa {m['kappa']:.3f}", {c: round(v["f1"], 2) for c, v in m["per_class"].items()})
```

## 9. Limites et pièges

- **Mêmes rôles de voies.** Le modèle attend le même nombre de voies EEG, dans le même ordre
  (EEG1, EEG2…), un EMG, et l'accéléromètre et le PPG s'il a été appris avec. Sinon :
  « voies incompatibles avec le modèle ».
- **Pas d'accéléromètre.** L'éveil calme par défaut (`--qw split`) demande le mouvement.
  Dans ce cas, apprenez avec `--qw learnt`, ou fournissez une piste de mouvement
  (`--activity track`).
- **Proportions d'états très différentes.** La normalisation est faite par enregistrement.
  Elle suppose que chaque animal a des proportions d'états à peu près comparables :
  - par défaut (`inactive`), sur ses phases d'inactivité ;
  - avec `all`, sur tout l'enregistrement.

  Un animal dont le sommeil contient beaucoup plus de PS que les animaux appris, par exemple
  après un traitement, voit ses mesures décalées, et le PS peut être pris pour du SWS.
  Vérifiez la part de chaque état ; si besoin, comparez avec un modèle `--norm all` (§ 5.3).
- **Enregistrement ouvert dans SnooPy.** Avec `--out tracks`, fermez d'abord l'enregistrement
  dans SnooPy, ou rouvrez-le après le scorage pour voir les nouvelles pistes. Pour ne rien
  écrire du tout dans le dossier des données, utilisez `--out-dir`.
- **Scorage manuel incomplet.** Un animal dont la piste est presque vide (scorage pas encore
  fait) n'apporte rien à l'apprentissage : l'outil le signale (« seulement N min scorées »).
  Retirez-le de la liste d'apprentissage et scorez-le avec le modèle. Le kappa d'un fichier
  n'est affiché qu'avec au moins 30 min scorées hors de la période apprise.
- **Période `phases`** : pensée pour des enregistrements d'au moins 24 h. Pour un
  enregistrement court ou partiellement scoré, prenez `first` ou `all`.
- **Anciens modèles.** Les modèles des versions 1 et 2 (anciennes mesures) sont refusés : il
  faut réapprendre.
- **Sécurité.** Un `.psmodel` est un pickle Python : n'ouvrez que des modèles venant de SnooPy.

## 10. Les autres outils

| Outil | Rôle |
|---|---|
| `tools/autoscore_batch.py` | ce document : apprendre et scorer en lot |
| `tools/scoring_report.py` | rapport de concordance (Markdown + CSV) d'un ou plusieurs scorages avec une référence ; même calcul que *Analyse ▸ Comparer des scorages* |
| `tools/autoscore_rat.py` | évaluation complète d'un dossier d'animaux (un sous-dossier par animal) : transfert pour chaque animal scoré, modèle commun pour les autres, rapport ; réglages par défaut uniquement |
| *Outils ▸ Détection de l'activité* (SnooPy) | crée la piste « Activity » utilisée par `--activity track` |
