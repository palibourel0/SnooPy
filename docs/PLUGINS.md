# Écrire un plugin SnooPy

SnooPy est une **plateforme de visualisation** : un cœur (ouvrir un enregistrement,
afficher signaux, vidéos, GPS et pistes de scorage, naviguer, scorer à la main) et des
**plugins** qui ajoutent des formats, des traitements, des analyses et des outils.

Ce guide s'adresse à toute personne qui veut écrire son propre plugin. Il suffit de
connaître Python et numpy ; Qt (PySide6) n'est nécessaire que pour les fenêtres.

- API publique : `snoopy/plugin.py` (**le seul module de SnooPy qu'un plugin importe**)
- Plugin modèle, à copier : `docs/plugin_template/`
- Exemples réels : `snoopy/plugins/` — `yousleep` (import simple), `boris` (deux imports),
  `phynitty` (création d'un `.exp`), `gps` (menu propre + panneau carte), `artefacts`
  (outil qui crée une piste d'événements), `quantif` et `statespectrum` (analyses),
  `microarousal` (outil qui dépend d'un autre plugin : `requires`)
- Version actuelle de l'API : **1**

---

## 1. Démarrage rapide

1. Copier le dossier `docs/plugin_template` dans le dossier des plugins de l'utilisateur :
   `%APPDATA%\SnooPy\plugins\` (sous Windows ; **Outils ▸ Plugins… ▸ Ouvrir le dossier des
   plugins** l'ouvre et le crée au besoin).
2. Le renommer, par exemple `mon_plugin`, puis dans `__init__.py` changer `id`, `name`,
   `author`, `description`.
3. Relancer SnooPy. Le plugin apparaît dans **Outils ▸ Plugins…**, avec son état
   (actif / désactivé / erreur) et, en cas d'erreur, le message complet. Sa colonne *Type*
   (import, export, traitement de voie, analyse, outil, menu, panneau, lecteur) est déduite
   de ce que `activate` enregistre (`snoopy.plugin.KINDS`) : rien à déclarer.

Pendant le développement, plutôt que de copier le dossier à chaque modification, on peut
pointer SnooPy vers le dossier de travail avec la variable d'environnement
`SNOOPY_PLUGIN_PATH` (plusieurs dossiers séparés par `;`), puis relancer SnooPy :

```powershell
$env:SNOOPY_PLUGIN_PATH = "D:\dev\mes_plugins"; python -m snoopy
```

La version autonome (`SnooPy.exe`) charge aussi les plugins du dossier de l'utilisateur.
Ils peuvent utiliser les bibliothèques incluses : **numpy, scipy, scikit-learn, PySide6,
pyqtgraph, h5py**. Une autre bibliothèque nécessite de lancer SnooPy depuis Python
(environnement `pysleep`) où elle est installée.

---

## 2. Structure d'un plugin

Un plugin est **un fichier `.py`** (petit plugin) ou **un dossier avec `__init__.py`**
(recommandé). Organisation conseillée :

```
mon_plugin/
    __init__.py      la classe Plugin : métadonnées + activate() (déclarations seulement)
    compute.py       les calculs, SANS interface (numpy/scipy) : testables seuls
    dialog.py        les fenêtres (PySide6), importées seulement quand on en a besoin
    tests/           tests pytest des calculs (facultatif, recommandé)
    README.md        ce que fait le plugin, ses réglages, ses références
```

Séparer calcul et interface : le calcul se teste sans ouvrir SnooPy et peut servir dans
un script (traitement d'un dossier entier). Dans un dossier, les imports relatifs
fonctionnent (`from .compute import detect`).

### La classe Plugin

```python
from snoopy.plugin import Menu, Plugin

class SpindlePlugin(Plugin):
    id = "spindles"                  # unique, minuscules, sans espace ; ne plus le changer
    name = "Spindle detection"       # nom affiché
    version = "1.0"
    author = "Nom, laboratoire"
    description = "Détecte les fuseaux du sommeil sur une voie EEG."
    api = 1                          # version de l'API pour laquelle il est écrit
    requires = ()                    # id des plugins nécessaires, ex. ("autoscore",)
    translations = {"en": {"Détection des fuseaux…": "Spindle detection…"}}

    def activate(self, app):
        app.add_action(Menu.TOOLS, "Détection des fuseaux…", self.run, needs="recording")

    def run(self, app):
        from .dialog import SpindleDialog       # import tardif : démarrage rapide
        SpindleDialog(app).exec()
```

- `activate(app)` est appelé **une fois**, au démarrage. Il ne fait que **déclarer** ce que
  le plugin apporte (menus, traitements, panneaux, formats) : aucun calcul, aucune fenêtre.
- Les actions reçoivent `app` (voir § 4) : `def run(self, app)`.
- Un fichier peut contenir plusieurs classes `Plugin` ; toutes sont chargées.
- `requires` : si un plugin nécessaire est absent, désactivé ou en erreur, celui-ci n'est
  pas activé (message dans Outils ▸ Plugins). Il peut alors importer les modules de l'autre
  (`from snoopy.plugins.autoscore import job`, ou `snoopy_user_plugins.<nom>` pour un
  plugin de l'utilisateur).

---

## 3. Les niveaux de branchement

Un plugin se branche à un ou plusieurs niveaux. Un même plugin peut en combiner plusieurs
(ex. GPS : lecteur + panneau carte + menu ; calibration IMU : outil + traitement de voie).

| Niveau | Déclaration | Où ça apparaît | Exemples |
|---|---|---|---|
| **Lecteur d'enregistrement** | `app.add_reader(".ext", ouvrir, "Libellé")` | Fichier ▸ Ouvrir | EDF, autres formats d'acquisition |
| **Création / conversion** | `app.add_action(Menu.FILE_IMPORT, …)` | menu Fichier | import Phynitty, conversion d'anciens fichiers |
| **Import de pistes** | `app.add_action(Menu.TRACK_IMPORT, …)` | Scorage ▸ Importer | YouSleep, SleepWorks, BORIS |
| **Export de pistes** | `app.add_action(Menu.TRACK_EXPORT, …)` | Scorage ▸ Exporter | CSV, formats d'autres logiciels |
| **Traitement de voie** | `app.add_process(op, f)` + action `Menu.SIGNALS` | menu Signaux | filtres, enveloppes, angles |
| **Voie à plusieurs entrées** | `app.add_combine(op, f)` + `app.new_lane(spec)` | voies affichées | angles d'une centrale inertielle (imu3d) |
| **Analyse** | `app.add_action(Menu.ANALYSIS, …)` | menu Analyse | quantification, spectres par état, SWA |
| **Outil** | `app.add_action(Menu.TOOLS, …)` | menu Outils | détections, scorage automatique, calibration |
| **Panneau** | `app.add_panel(Classe)` | fenêtre ancrable (menu Vue) | carte GPS, vidéo, spectre |
| **Menu propre** | `app.add_menu("Titre", remplir)` | menu principal, avant Outils | GPS (une entrée par trace) |

### add_action — une entrée de menu

```python
app.add_action(Menu.TOOLS, "Mon outil…", callback, needs="recording", shortcut="Ctrl+Alt+M",
               tooltip="Ce que fait l'outil")
```

`needs` grise l'entrée tant que la condition n'est pas remplie :
`None` (toujours active), `"recording"` (un enregistrement ouvert), `"tracks"` (au moins une
piste de scorage), `"selection"` (des voies sélectionnées), `"videos"` (des vidéos).
Libellés : terminer par « … » quand l'action ouvre une fenêtre.

### add_process — un traitement de voie (voie dérivée)

Une voie dérivée n'est **jamais écrite sur le disque** : elle est recalculée à la volée sur
la portion affichée. SnooPy mémorise seulement sa description (dans l'affichage et les
layouts), par exemple `{"op": "spindles.sigma_env", "p": {"win": 0.5}, "args": [voie]}`.

```python
def sigma_envelope(x, fs, win=0.5):          # fonction pure : x (float), fs (Hz), paramètres
    ...                                       # renvoie un tableau de MÊME longueur que x
    return y

app.add_process("spindles.sigma_env", sigma_envelope,
                label=lambda p: f"σ env {p.get('win', 0.5):g}s",       # texte affiché sur la voie
                pad=lambda p, fs: int(2 * fs))   # marge (échantillons) lue de chaque côté
app.add_action(Menu.SIGNALS, "Enveloppe sigma", lambda app: app.apply_process(
               app.selected, "spindles.sigma_env", win=0.5), needs="selection")
```

- **Nom de l'opération préfixé par l'`id` du plugin** (`spindles.…`) : pas de collision.
- `pad` : marge nécessaire pour que le résultat soit juste au bord de la fenêtre
  (filtres : quelques périodes de la fréquence de coupure ; moyenne glissante : la moitié
  de la fenêtre).
- La fonction doit être **rapide** : elle est appelée à chaque déplacement de la vue.
  Un calcul long (sur tout l'enregistrement) relève d'un outil, pas d'un traitement de voie.
- Les paramètres doivent être des valeurs JSON simples (nombres, textes, listes).

### add_combine — une voie calculée à partir de plusieurs voies

Comme `add_process`, mais avec plusieurs entrées (même fréquence : les plus lentes sont
rééchantillonnées) et sans marge : chaque échantillon ne dépend que des entrées au même instant.

```python
def angle(ys, fs, out="roll", **p):          # ys : liste des voies d'entrée (même longueur)
    return np.degrees(np.arctan2(ys[1], ys[2]))

app.add_combine("imu3d.angle", angle, label=lambda p, noms: p.get("name", "angle"), unit="°")
app.new_lane({"op": "imu3d.angle", "args": [spec_x, spec_y, spec_z], "p": {"out": "roll"}}, nom="Roll")
```

`unit` : texte, ou `unit(p, unité commune des entrées)`. Pour lire une voie (brute ou
dérivée, par ex. « AccX cal ») : `ch = app.channel(spec)`, puis `ch.read(s0, s1)`, `ch.fs`.

`index=True` : la fonction reçoit aussi `s0` (premier échantillon lu) et `step` (pas de
décimation de l'affichage), pour lire un résultat **précalculé** au bon endroit — par ex.
l'orientation calculée une fois sur tout l'enregistrement par un fil de fond (imu3d).

### Cache du plugin

`app.cache_dir()` : dossier propre au plugin sur ce poste
(`%LOCALAPPDATA%\PySleep\cache\plugins\<id>`), créé au besoin. Pour les résultats longs à
recalculer ; jamais dans les dossiers de données de l'utilisateur.

### Réglages par enregistrement

`app.recording_state()` : un dict propre au plugin **pour l'enregistrement ouvert**, gardé dans
le `.pysleep` avec l'affichage (vide pour un nouvel enregistrement, rechargé avant
`recordingOpened`). Valeurs JSON simples. `app.save_view()` l'enregistre tout de suite.
Pour des préférences générales (toutes les données) : `app.settings` (QSettings).

### add_reader — un format d'enregistrement

```python
app.add_reader([".abc"], open_abc, "Format ABC")
```

`open_abc(path)` renvoie un objet `Recording` (voir `snoopy/io/base.py` et l'exemple
`snoopy/io/edf.py`). Les extensions déjà prises en charge (`.exp`, `.edf`) sont refusées.
Pour un format qu'on veut **convertir** une fois pour toutes en `.exp` (et garder ses
pistes, vidéos…), préférer une action `Menu.FILE_IMPORT` qui écrit un `.exp`.

### add_menu — un menu principal propre au plugin

Pour une modalité ou un domaine qui a plusieurs commandes, dont certaines dépendent de
l'enregistrement ouvert (ex. le menu GPS : importer, puis un sous-menu par trace).

```python
app.add_menu("GPS", self.fill_menu)

def fill_menu(self, app, m):           # appelé à chaque ouverture ; m : QMenu vidé
    a = m.addAction(tr("Importer une trace GPS (CSV)…"), lambda: self.import_gps(app))
    a.setEnabled(app.rec is not None)
    for g in (app.rec.gps if app.rec else []):
        m.addMenu(g.name).addAction(tr("Retirer…"), lambda g=g: self.remove(app, g))
```

À réserver aux vrais besoins : une seule commande va dans un emplacement existant
(`add_action`).

### add_panel — une fenêtre ancrable

```python
from snoopy.plugin import Panel

class MonPanneau(Panel):
    title = "Mon panneau"
    area = "right"                 # left | right | bottom | float
    visible_by_default = False

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        ctx.viewChanged.connect(self.on_view)       # s'abonner au bus (§ 5)

    def on_view(self, t0, t1):
        ...
```

Le panneau peut être déplacé, détaché, masqué (menu Vue) ; sa position est mémorisée.

---

## 4. L'objet `app`

Chaque action reçoit `app` (`snoopy.plugin.PluginAPI`) :

| Membre | Rôle |
|---|---|
| `app.rec` | enregistrement ouvert (`Recording`) ou `None` |
| `app.scoring.tracks` | pistes de scorage (hypnogrammes, événements, marqueurs) |
| `app.selected` | voies sélectionnées dans la vue des signaux |
| `app.view` | `(t0, t1)` fenêtre affichée, en s depuis le début |
| `app.window` | fenêtre principale : parent des dialogues |
| `app.ctx` | bus de l'application (§ 5) |
| `app.settings` | réglages du plugin gardés d'une séance à l'autre : `value(clé, défaut, type=float)`, `setValue(clé, v)` |
| `app.apply_process(voies, op, **p)` | applique un traitement de voie |
| `app.new_event_track(nom, états)` | crée une **nouvelle** piste d'événements (§ 6) |
| `app.tracks_changed(piste)` | signale une piste ajoutée / modifiée ; elle devient active |
| `app.recording_changed()` | signale une autre modification de l'enregistrement (trace GPS, vidéo…) : réaffichage, .exp à réenregistrer |
| `app.panel("NomDeClasse", show=True)` | le panneau (widget) d'un plugin, affiché au premier plan |
| `app.save_current()` | enregistre le scorage (après confirmation) et l'affichage ; `False` si annulé — avant de réécrire un `.exp` |
| `app.open_recording(chemin, ask_save=True)` | ouvre un enregistrement (par ex. celui qu'un import vient de créer) |
| `app.message(texte)` | message dans la barre d'état |
| `app.tr(texte)` | traduction (§ 8) |

`app.new_lane(spec, after=None, nom=None)` ajoute à l'affichage une voie dérivée décrite
par `spec` (voir `add_process`).

### Fonctions et classes du module `snoopy.plugin`

Tout ce dont un plugin a besoin est importé de `snoopy.plugin` (et rien d'autre de SnooPy) :

| Domaine | Noms |
|---|---|
| Base | `Plugin`, `Menu`, `Panel`, `PluginAPI`, `API_VERSION`, `tr` |
| Pistes | `State`, `Event`, `EventTrack`, `EpochTrack`, `MarkerTrack`, `new_event_track(rec, nom, états)`, `new_marker_track(rec, nom, états)`, `new_epoch_track(rec, nom, états, epoch=30)`, `unique_track_name(rec, nom)`, `save_tracks(rec)`, `save_states_preset(type, nom, états)` |
| Stades | `stage_states(libellés)` (états d'un hypnogramme d'après « W », « N2 », « R »…), `STAGE_ORDER`, `STAGE_COLORS`, `UNSCORED` |
| Temps | `wall_seconds(rec, datetime)` (heure murale -> s depuis le début), `fmt_clock(rec.start, t)`, `fmt_duration(s)` |
| Fichiers | `open_recording(chemin)` (lecture d'un autre .exp / .edf), `recording_dir()` (dossier du .exp ouvert, pour les exports), `unique_path(chemin)` (jamais d'écrasement), `write_xlsx(chemin, feuilles)` |
| Ajout de signaux | `add_signal_group(exp, nom, fs, fichiers, voies, dtype)` (nouveau groupe d'acquisition fait de .bin écrits par le plugin : copie .bak du .exp, hypnogrammes prolongés), `exp_problems(exp)` (ajout possible ?), `free_group_name(nom, pris)` |
| Voies | `channel_key(voie)`, `base_channel_names(voie)`, `acquisition_range(voie)`, `parse_unit(unité)`, `frequency_bands()`, `new_lane(ctx, spec, after, nom)` |
| Interface | `css(style)`, `ink(couleur)` (adaptées au thème clair / sombre), `colormap(nom)` |

Un test de SnooPy (`tests/test_plugin_api.py`) vérifie que les plugins fournis (hors plugins
« du cœur ») n'importent rien d'autre : ces noms ne changent pas sans changer
`API_VERSION`.

---

## 5. Le bus de l'application (`app.ctx`)

Les briques de SnooPy ne se connaissent pas : elles communiquent par les signaux Qt de
`ctx`. Un plugin s'y abonne (`ctx.viewChanged.connect(f)`) :

| Signal | Quand |
|---|---|
| `recordingOpened(rec)` / `recordingClosed()` | ouverture / fermeture d'un enregistrement |
| `viewChanged(t0, t1)` | la fenêtre affichée change |
| `cursorMoved(t)` | curseur, lecture vidéo |
| `selectionChanged()` | sélection de voies |
| `channelsChanged()` | voies ajoutées, masquées, traitées |
| `tracksChanged()` | pistes de scorage modifiées |
| `settingsChanged()` | options modifiées |

Les fonctions abonnées doivent être **rapides** (pas de calcul sur tout l'enregistrement à
chaque déplacement de la vue).

---

## 6. Les données

### Enregistrement, groupes, voies

```
Recording           rec.path, rec.start (datetime), rec.duration (s)
 ├─ groups          un groupe = un enregistreur / une fréquence d'échantillonnage
 │   └─ channels    Channel : name, unit, fs
 ├─ videos          vidéos synchronisées
 ├─ gps             traces GPS
 └─ tracks          pistes de scorage
```

Lire un signal (unités physiques, float32, `NaN` là où il n'y a pas de données) :

```python
ch = app.rec.channel("EEG1")                     # ou: for ch in app.rec.channels
s0, x = ch.read_time(t0, t1)                     # entre deux temps (s)
x = ch.read(s0, s1)                              # entre deux indices d'échantillons
```

Les fichiers peuvent dépasser la mémoire : lire **par blocs** (par ex. une heure à la fois)
pour un calcul sur tout l'enregistrement.

### Pistes de scorage

- **Hypnogramme** (`EpochTrack`) : un état par époque ; `value_at(t)`, `segments(t0, t1)`.
- **Événements** (`EventTrack`) : intervalles `Event(start, end, code, comment)` ;
  `in_window(t0, t1)`, `add(start, end, code, comment)`.
- **Marqueurs** (`MarkerTrack`) : instants.
- Les états d'une piste : `track.states`, liste de `State(code, label, key, color, description)`.

Créer une piste de résultats :

```python
from snoopy.plugin import State
t = app.new_event_track("Spindle", [State(1, "Spindle", color="#e0af68")])
for a, b, p in detections:
    t.add(a, b, 1, f"p={p:.2f}")
app.tracks_changed(t)          # affichée ; enregistrée avec le scorage (Ctrl+S)
```

---

## 7. Règles à respecter

1. **Ne jamais modifier les données de l'utilisateur** (`.bin`, vidéos, `.exp`, pistes
   existantes). Un plugin crée de NOUVELLES pistes ou de NOUVEAUX fichiers, jamais
   d'écrasement (`app.new_event_track` rend le nom unique).
2. **Ne pas bloquer l'interface.** Un calcul de plus d'une ou deux secondes tourne dans un
   fil d'exécution (`QThread` / `QThreadPool`) avec une barre de progression et un bouton
   Annuler ; le résultat revient à l'interface par un signal Qt.
3. **Rester rapide là où l'utilisateur navigue** : traitements de voie, panneaux, signaux
   du bus.
4. **Noms écrits dans les fichiers en anglais, sans abréviation** (pistes, états,
   événements : « Spindle », « Micro-arousal »).
5. **Libellés de l'interface traduits** (§ 8).
6. **Importer seulement `snoopy.plugin`** dans SnooPy. Le reste est interne et peut
   changer sans prévenir ; si une fonction manque à l'API, demander qu'elle y soit ajoutée.
7. Les dépendances lourdes s'importent **dans les fonctions** qui en ont besoin, pas en
   tête de fichier : le démarrage de SnooPy reste rapide.

---

## 8. Traductions

L'interface existe en français et en anglais (Fichier ▸ Options). Chaque libellé passe par
`tr()` / `app.tr()`. Le plugin fournit ses traductions dans `translations` :

```python
translations = {
    "en": {"Détection des fuseaux…": "Spindle detection…"},   # libellés écrits en français
    "fr": {},                                                  # ou l'inverse
}
```

On peut écrire les libellés en anglais et fournir le français dans `"fr"`.

---

## 9. Erreurs et débogage

- Un plugin qui échoue (erreur à l'import, dans `activate`, version d'API trop récente) est
  **isolé** : ses déclarations sont retirées, SnooPy démarre normalement, l'erreur
  complète est dans **Outils ▸ Plugins…**.
- Une erreur dans une action affiche un message avec le détail (traceback) ; SnooPy
  continue.
- `print()` s'affiche dans la console quand SnooPy est lancé depuis Python
  (`python -m snoopy`).
- Activer / désactiver un plugin (Outils ▸ Plugins) prend effet au prochain démarrage.

---

## 10. Développer et distribuer hors de SnooPy

### Où vivent les plugins

- **Dans SnooPy** (`snoopy/plugins/`, liste `BUILTIN`, inclus dans `SnooPy.exe`) : les plugins
  utiles à tous. Certains sont « du cœur » (scorage automatique et non supervisé,
  micro-éveils, import Phynitty, GPS, spectres par état, génération de vidéo) : ils
  réutilisent la chaîne de calcul interne et restent dans SnooPy.
- **Dans le dépôt des plugins** (https://github.com/palibourel0/snoopy.plugin) : les plugins
  en développement, propres à un projet ou à un laboratoire. Un dossier par plugin, avec ses
  tests. Exemple complet : `tdr` (voies d'un CSV TDR ajoutées à un `.exp` avec
  `add_signal_group`). Un plugin mûr et utile à tous peut entrer dans SnooPy : on déplace son dossier dans
  `snoopy/plugins/` et on l'ajoute à `BUILTIN`.
- **Dans un dépôt privé** : les plugins qui ne doivent pas être publiés, même organisation.

### Développer

Le dépôt des plugins se place à côté de SnooPy (`D:\Python\SnooPy` et
`D:\Python\snoopy.plugin`), avec l'environnement `pysleep` :

```powershell
$env:SNOOPY_PLUGIN_PATH = "D:\Python\snoopy.plugin"; python -m snoopy     # depuis D:\Python\SnooPy
python -m pytest D:\Python\snoopy.plugin                                # tests des plugins
```

SnooPy charge alors les plugins directement depuis le dépôt : une modification prend
effet au prochain démarrage, sans rien copier. Les tests trouvent SnooPy dans le dossier
voisin `../SnooPy` (ou dans le dossier donné par la variable `SNOOPY_SRC`).

### Distribuer

- **Outils ▸ Plugins… ▸ Installer un plugin (.zip)…** : un `.zip` d'un plugin (son dossier
  ou son fichier `.py`) ou l'archive d'un dépôt entier (GitHub ▸ Code ▸ Download ZIP : on
  choisit le plugin, ou tous). Ils sont copiés dans `%APPDATA%\SnooPy\plugins\` ; une version
  déjà installée est gardée dans `%APPDATA%\SnooPy\plugins_backup\`. Prend effet au prochain
  démarrage, y compris avec `SnooPy.exe`.
- **Mettre à jour** : réinstaller le `.zip` de la nouvelle version (l'ancienne est mise de côté,
  pas besoin de la désinstaller avant).
- **Outils ▸ Plugins… ▸ Désinstaller** : retire le plugin choisi (installé dans
  `%APPDATA%\SnooPy\plugins\` seulement) ; il est déplacé dans `plugins_backup\<nom>_<date>_uninstalled`
  (récupérable). Prend effet au prochain démarrage. Pour seulement le désactiver : décocher « Actif ».
- À la main : décompresser dans `%APPDATA%\SnooPy\plugins\`.
- **Paquet Python** (pip), pour ceux qui lancent SnooPy depuis Python : déclarer la classe
  dans le groupe d'entry points `snoopy.plugins` :

  ```toml
  # pyproject.toml
  [project.entry-points."snoopy.plugins"]
  spindles = "snoopy_spindles:SpindlePlugin"
  ```

**Bibliothèques** : `SnooPy.exe` contient numpy, scipy, scikit-learn, umap-learn, PySide6,
pyqtgraph, h5py. Un plugin qui a besoin d'une autre bibliothèque (torch, opencv…) ne
fonctionne qu'avec SnooPy lancé depuis Python où elle est installée, ou après l'ajout de
cette bibliothèque à la version autonome.

Indiquer dans le README du plugin la version de l'API (`api = 1`) et celle de SnooPy testée.

## 11. Versions de l'API

`snoopy.plugin.API_VERSION` augmente quand l'API change de façon incompatible. Un plugin
déclarant une version plus récente que celle de SnooPy est marqué « incompatible » (il
faut mettre SnooPy à jour). Les ajouts compatibles (nouvelles fonctions) ne changent pas
la version : un plugin écrit pour l'API 1 reste valable.

---

## 12. Feuille de route : au-delà des signaux

Les voies (courbes) ne sont pas toujours la donnée première : un projet peut réunir
électrophysiologie, GPS et vidéo, ou **seulement de la vidéo**, et des plugins de
traitement d'image en extraire des courbes (position, mouvement, posture…). Prévu dans
une prochaine version de l'API :

- **Producteurs de voies** : un plugin calcule de nouvelles voies (ex. à partir d'une
  vidéo) et SnooPy les écrit comme un **nouveau groupe** de l'enregistrement (nouveaux
  fichiers, jamais d'écrasement), affiché, traité et scoré comme n'importe quel signal.
- **Enregistrement sans signaux** : créer un `.exp` à partir de vidéos seules (ou de GPS
  seul) ; la vidéo, le GPS et les signaux deviennent des modalités de même rang.
- **Accès aux images d'une vidéo** pour les plugins (lecture d'une image à un instant
  donné, par blocs).
- **Tâches en arrière-plan** fournies par l'API (progression, annulation) pour les longs
  calculs.

Les plugins écrits pour l'API 1 resteront valables.
