# PySleep

Visualisation et scorage d'enregistrements longs (EXP v2, EDF) : lecture sans
chargement en RAM, défilement fluide de la seconde à plusieurs jours, filtres,
temps-fréquence (MTT, Welch, ondelettes, superlets), scorage multi-pistes,
navigateur avec lignes d'aperçu, quantification des états avec export pour R.
Réécriture Python de SlipAnalysis (MATLAB).

**Manuel d'utilisation : [docs/MANUAL.pdf](docs/MANUAL.pdf)** (source :
[docs/MANUAL.md](docs/MANUAL.md) ; aussi dans PySleep : Aide ▸ Manuel d'utilisation).

## Installation sur un nouveau PC

1. **Miniforge** (Python + conda) : <https://conda-forge.org/download/> — installation
   « pour l'utilisateur » (dossier par défaut `%LOCALAPPDATA%\miniforge3` ou `%USERPROFILE%\miniforge3`).
2. **Récupérer le code** :
   ```bash
   git clone <adresse-du-dépôt> PySleep
   cd PySleep
   ```
3. **Créer l'environnement** (Miniforge Prompt, dans le dossier du projet) :
   ```bash
   conda env create -f environment.yml
   ```
4. **Lancer** : double-clic sur `PySleep.bat` (ou glisser un `.exp` / `.edf` dessus).
   Le script trouve tout seul l'environnement `pysleep` de Miniforge / Miniconda / Anaconda ;
   sinon, indiquer son Python : `set PYSLEEP_PYTHON=C:\...\envs\pysleep\python.exe`.

## Travailler sur plusieurs PC

```bash
git pull                     # avant de commencer : récupérer les changements
git add -A
git commit -m "..."          # après une séance de travail
git push
```

Après un `git pull` qui modifie `environment.yml` :
```bash
conda env update -f environment.yml --prune
```

**Ce qui n'est pas dans Git** (voir `.gitignore`) :
- les **données** (`Exemple/`, `.bin`, `.edf`, vidéos) : à garder sur un disque réseau ou un
  dossier synchronisé. Le scorage (dossier `Events/`) et l'analyse (`*.pysleep`) sont à
  côté des données et voyagent avec elles (voir [docs/FORMAT.md](docs/FORMAT.md)) ;
- `_ref/` : dépôts MATLAB de référence (SlipAnalysis), à cloner à part si besoin ;
- les **réglages de PySleep** (préréglages de filtres / états, espaces de travail, couleurs
  de groupes, unités) : stockés dans le registre Windows de chaque PC. Pour les
  transporter : exporter / importer les préréglages (`.psfilters`, `.psstates`, `.psworkspace`).

Le cache des index multi-échelles (`%LOCALAPPDATA%\PySleep\cache`) est recréé
automatiquement sur chaque PC à la première ouverture d'un enregistrement.

## Version autonome (sans Python sur le poste)

`Build_PySleep.bat` construit `dist\PySleep-<version>\PySleep.exe` et l'archive
`dist\PySleep-<version>-win64.zip` (à décompresser sur un autre PC). Il faut PyInstaller dans
l'environnement :

```bash
conda install -n pysleep -c conda-forge pyinstaller
```

La version est dans `pysleep/__init__.py` (`__version__`). Vérifier une version construite
(sans fenêtre, écrit un rapport OK / ERREUR) :

```bash
dist\PySleep-0.9.4\PySleep.exe --selftest chemin\vers\enregistrement.exp rapport.txt
```

## Tests

```bash
conda activate pysleep
python -m pytest -q tests
```

Les scripts `tools/gui_*.py` testent l'interface hors écran sur de vraies données :
`python tools/gui_live.py <fichier.exp> <dossier de sortie>`. Ils ne modifient pas les
fichiers de données (les fichiers `*.pysleep` touchés sont restaurés).

## Organisation du code

| Dossier | Contenu |
|---|---|
| `pysleep/io` | lecture EXP (v1 / v2), EDF, `.bin` en memmap, import Phynitty, conversion v1 → v2 |
| `pysleep/core` | index multi-échelles (pyramide min/max), voies dérivées et filtres, moteur spectral |
| `pysleep/scoring` | pistes Epoch / Event / Marker |
| `pysleep/analysis` | quantification des états (épisodes, latences, cosinor, export tidy) |
| `pysleep/gui` | interface (Qt / pyqtgraph) : vue des voies, navigateur, panneaux, dialogues |
| `docs` | format EXP v2 |
| `tests`, `tools` | tests unitaires, tests d'interface hors écran |
