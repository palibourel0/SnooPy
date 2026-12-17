"""API publique des plugins SnooPy.

Un plugin ne doit importer QUE ce module (et les bibliothèques de calcul : numpy, scipy,
scikit-learn, PySide6, pyqtgraph). Le reste de SnooPy est interne et peut changer ;
cette API, elle, est versionnée (API_VERSION) : on ne la casse pas sans changer de version.

Guide complet : docs/PLUGINS.md ; modèle : docs/plugin_template/.

    from snoopy.plugin import Plugin, Menu

    class MonPlugin(Plugin):
        id = "mon_plugin"
        name = "Mon plugin"
        version = "1.0"
        author = "Moi"
        description = "Ce qu'il fait, en une phrase."

        def activate(self, app):
            app.add_action(Menu.TOOLS, "Mon outil…", self.run, needs="recording")

        def run(self, app):
            app.message(f"{app.rec.duration / 3600:.1f} h")
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

API_VERSION = 1


class Menu:
    """Emplacements où un plugin peut ajouter une action (voir docs/PLUGINS.md, § Niveaux)."""
    FILE_IMPORT = "file.import"          # Fichier ▸ Importer des signaux : CRÉER un enregistrement (.exp)
    FILE_ADD = "file.add"                # Fichier ▸ Importer des signaux : AJOUTER des données à un .exp
    SIGNALS = "signals"                  # Signaux : traitement des voies sélectionnées
    TRACK_IMPORT = "scoring.import"      # Scorage ▸ Importer : hypnogrammes, événements
    TRACK_EXPORT = "scoring.export"      # Scorage ▸ Exporter
    ANALYSIS = "analysis"                # Analyse : quantification, spectres, statistiques
    TOOLS = "tools"                      # Outils : détection, scorage automatique, calibration…
    ALL = (FILE_IMPORT, FILE_ADD, SIGNALS, TRACK_IMPORT, TRACK_EXPORT, ANALYSIS, TOOLS)


# Types de plugin (Outils ▸ Gérer les plugins, colonne Type et filtre), déduits de ce qu'il enregistre
KINDS = ("import", "export", "process", "analysis", "tool", "menu", "panel", "reader")
KIND_OF_MENU = {Menu.FILE_IMPORT: "import", Menu.FILE_ADD: "import", Menu.TRACK_IMPORT: "import", Menu.TRACK_EXPORT: "export",
                Menu.SIGNALS: "process", Menu.ANALYSIS: "analysis", Menu.TOOLS: "tool"}


# Parties du menu Outils pour les plugins fournis (Plugin.category), dans l'ordre ; inconnue : « other »
CATEGORIES = {"scoring": "Scorage du sommeil", "detection": "Détection d'événements",
              "sensors": "Capteurs de mouvement (IMU)", "video": "Vidéo et synchronisation",
              "other": "Autres"}


# Conditions d'activation d'une action (paramètre `needs`)
NEEDS = {
    None: lambda app: True,
    "recording": lambda app: app.rec is not None,               # un enregistrement ouvert
    "tracks": lambda app: bool(app.rec is not None and app.scoring.tracks),   # au moins une piste
    "selection": lambda app: bool(app.selected),                # des voies sélectionnées
    "videos": lambda app: bool(app.rec is not None and getattr(app.rec, "videos", None)),
}


class Plugin:
    """Classe de base d'un plugin : métadonnées + activate(app)."""
    id: str = ""                 # identifiant unique, minuscules (défaut : nom du module)
    name: str = ""               # nom affiché
    version: str = "1.0"
    author: str = ""
    description: str = ""
    api: int = 1                 # version de l'API pour laquelle le plugin est écrit
    requires: tuple = ()         # id des plugins nécessaires (sinon celui-ci n'est pas activé)
    category: str = "other"      # plugin fourni : partie du menu Outils (CATEGORIES)
    # traductions de ses libellés : {"en": {"Mon outil…": "My tool…"}, "fr": {...}}
    translations: dict = {}

    def activate(self, app: "PluginAPI") -> None:
        """Appelé une fois au démarrage : le plugin y déclare ce qu'il apporte."""


@dataclass
class Action:
    plugin: str
    menu: str
    label: str
    callback: Callable
    needs: str | None = None
    shortcut: str | None = None
    tooltip: str = ""


@dataclass
class ProcessDef:
    """Traitement d'une voie (voie dérivée, calculée à la volée)."""
    op: str
    func: Callable                       # func(x, fs, **p) -> np.ndarray, même longueur que x
    label: Callable = None               # label(p) -> str (texte court affiché sur la voie)
    pad: Callable = None                 # pad(p, fs) -> nombre d'échantillons de marge de chaque côté


@dataclass
class CombineDef:
    """Voie calculée à partir de plusieurs voies (ex. angles d'une centrale inertielle)."""
    op: str
    func: Callable                       # func(ys, fs, **p) -> np.ndarray ; ys : liste d'entrées
    label: Callable = None               # label(p, noms des entrées) -> str
    unit: object = ""                    # unité (str) ou unit(p, unité commune des entrées) -> str
    index: bool = False                  # True : func reçoit aussi s0 (1er échantillon) et step (pas)


@dataclass
class MenuDef:
    plugin: str
    title: str
    fill: Callable                       # fill(app, menu)


@dataclass
class _Registered:
    """Ce qu'un plugin a déclaré (pour l'annuler si son activation échoue)."""
    actions: list = field(default_factory=list)
    menus: list = field(default_factory=list)
    panels: list = field(default_factory=list)
    undo: list = field(default_factory=list)
    kinds: list = field(default_factory=list)      # types (KINDS), dans l'ordre d'enregistrement

    def kind(self, k):
        if k not in self.kinds:
            self.kinds.append(k)


class PluginSettings:
    """Réglages d'un plugin, gardés d'une séance à l'autre (groupe plugins/<id>/)."""

    def __init__(self, plugin_id: str):
        self._prefix = f"plugins/{plugin_id}/"

    def _qs(self):
        from PySide6.QtCore import QSettings
        return QSettings("SnooPy", "SnooPy")

    def value(self, key, default=None, type=None):
        kw = {"type": type} if type is not None else {}
        return self._qs().value(self._prefix + key, default, **kw)

    def setValue(self, key, value):
        self._qs().setValue(self._prefix + key, value)


class PluginAPI:
    """Ce que voit un plugin (« app ») : accès à l'enregistrement ouvert et points de branchement.

    Une instance par plugin ; ses déclarations sont retirées si son activation échoue."""

    def __init__(self, manager, plugin: Plugin):
        self._manager = manager
        self._plugin = plugin
        self._reg = _Registered()
        self.settings = PluginSettings(plugin.id)

    # ------------------------------------------------------------------ état de l'application
    @property
    def ctx(self):
        """Bus de l'application (AppContext) : signaux recordingOpened, viewChanged(t0, t1),
        cursorMoved(t), tracksChanged, selectionChanged, channelsChanged…"""
        return self._manager.ctx

    @property
    def window(self):
        """Fenêtre principale (parent des dialogues du plugin)."""
        return self._manager.window

    @property
    def rec(self):
        """Enregistrement ouvert (Recording) ou None."""
        return self.ctx.rec

    @property
    def scoring(self):
        """Pistes de scorage : scoring.tracks (hypnogrammes, événements, marqueurs)."""
        return self.ctx.scoring

    @property
    def selected(self) -> list:
        """Voies sélectionnées dans la vue des signaux (clic / Ctrl+clic)."""
        return list(self.ctx.selected)

    @property
    def view(self) -> tuple[float, float]:
        """Fenêtre affichée (t0, t1), en secondes depuis le début de l'enregistrement."""
        return self.ctx.t0, self.ctx.t1

    # ------------------------------------------------------------------ points de branchement
    def add_action(self, menu: str, label: str, callback: Callable, *, needs: str | None = None,
                   shortcut: str | None = None, tooltip: str = "") -> None:
        """Ajoute une entrée de menu. menu : une constante de Menu ; callback(app) ;
        needs : None | "recording" | "tracks" | "selection" | "videos" (sinon grisée)."""
        if menu not in Menu.ALL:
            raise ValueError(f"menu inconnu : {menu!r} (voir snoopy.plugin.Menu)")
        if needs not in NEEDS:
            raise ValueError(f"needs inconnu : {needs!r} ({', '.join(map(str, NEEDS))})")
        if menu == Menu.FILE_IMPORT and self._plugin.id == "tdr":
            menu = Menu.FILE_ADD             # plugin externe écrit avant FILE_ADD : ajoute à un .exp
        a = Action(self._plugin.id, menu, label, callback, needs, shortcut, tooltip)
        self._reg.actions.append(a)
        self._reg.kind(KIND_OF_MENU[menu])
        self._manager.actions.append(a)

    def add_menu(self, title: str, fill: Callable) -> None:
        """Menu principal propre au plugin (placé avant Outils), pour une modalité ou un domaine
        qui a plusieurs commandes (ex. GPS). fill(app, menu) le remplit à chaque ouverture
        (menu : QMenu vidé ; libellés à traduire avec tr)."""
        m = MenuDef(self._plugin.id, title, fill)
        self._reg.menus.append(m)
        self._reg.kind("menu")
        self._manager.menus.append(m)

    def add_panel(self, cls) -> None:
        """Ajoute un panneau ancrable (classe dérivée de snoopy.plugin.Panel)."""
        self._reg.panels.append(cls)
        self._reg.kind("panel")
        self._manager.panels.append(cls)

    def add_reader(self, extensions, open_func: Callable, label: str = "") -> None:
        """Nouveau format d'enregistrement : open_func(path) -> Recording, pour ces extensions
        (« .edf », …) ; proposé dans Fichier ▸ Ouvrir."""
        from .io import register_reader
        self._reg.kind("reader")
        self._reg.undo.append(register_reader(extensions, open_func, label or self._plugin.name))

    def add_process(self, op: str, func: Callable, *, label: Callable | None = None,
                    pad: Callable | None = None) -> None:
        """Nouveau traitement de voie (voie dérivée) : func(x, fs, **p) -> y (même longueur).
        Appliqué par app.apply_process(voies, op, **p) ; gardé dans l'affichage et les layouts."""
        from .core.derived import register_process
        self._reg.kind("process")
        self._reg.undo.append(register_process(ProcessDef(op, func, label, pad)))

    def add_combine(self, op: str, func: Callable, *, label: Callable | None = None, unit="",
                    index: bool = False) -> None:
        """Voie calculée à partir de PLUSIEURS voies : func(ys, fs, **p) -> y (sans mémoire : chaque
        échantillon ne dépend que des entrées au même instant). Spec : {"op": op, "args": [specs
        des entrées], "p": {...}} ; créée par app.new_lane(spec), gardée dans l'affichage et les
        layouts. op : préfixer par l'id du plugin (« imu3d.angle »). index=True : func reçoit en plus
        s0 (n° du 1er échantillon, à la fréquence de la voie) et step (pas de lecture), par ex. pour
        lire un résultat calculé d'avance (cache_dir)."""
        from .core.derived import register_combine
        self._reg.kind("process")
        self._reg.undo.append(register_combine(CombineDef(op, func, label, unit, index)))

    def cache_dir(self) -> str:
        """Dossier de cache du plugin, sur ce poste (%LOCALAPPDATA%/PySleep/cache/plugins/<id>) :
        résultats longs à recalculer, jamais dans les dossiers de données. Créé au besoin."""
        import os
        d = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "PySleep", "cache", "plugins",
                         self._plugin.id)
        os.makedirs(d, exist_ok=True)
        return d

    def recording_state(self) -> dict:
        """Réglages du plugin POUR L'ENREGISTREMENT OUVERT (dict modifiable sur place), gardés
        dans le .pysleep avec l'affichage ; vide pour un nouvel enregistrement. Rechargés à
        l'ouverture, avant le signal recordingOpened."""
        return self.ctx.plugin_state.setdefault(self._plugin.id, {})

    def save_view(self) -> None:
        """Enregistre tout de suite l'affichage (.pysleep), dont recording_state()."""
        if self.rec is not None:
            self.window.save_view()

    # ------------------------------------------------------------------ outils pour les plugins
    def apply_process(self, lanes, op: str, **p) -> None:
        """Applique un traitement (natif ou ajouté par add_process) aux voies données."""
        from .gui import process
        process.apply_process(self.ctx, lanes, op, **p)

    def open_recording(self, path: str, ask_save: bool = True) -> None:
        """Ouvre un enregistrement à la place de celui affiché. ask_save=False : l'enregistrement
        courant a déjà été enregistré (app.save_current()), rien n'est redemandé."""
        if not ask_save and self.rec is not None:
            for t in self.rec.tracks:
                t.dirty = False
            self.rec._tracks_meta_changed = False
        self.window.open_file(path, save_current=ask_save)

    def panel(self, name, show: bool = False):
        """Panneau (widget) par nom de classe ou classe, ou None ; show=True : l'affiche et le
        met au premier plan."""
        key = name if isinstance(name, str) else name.__name__
        d = getattr(self.window, "docks", {}).get(key)
        if d is None:
            return None
        if show:
            d.show()
            d.raise_()
        return d.widget()

    def recording_changed(self) -> None:
        """Signale une modification de l'enregistrement ouvert hors pistes de scorage (trace GPS
        ajoutée / retirée, vidéo…) : réaffichage (navigateur…) et .exp à réenregistrer."""
        if self.rec is not None:
            self.rec._tracks_meta_changed = True
        self.ctx.tracksChanged.emit()

    def save_current(self) -> bool:
        """Enregistre le scorage (après confirmation de l'utilisateur) et l'affichage de
        l'enregistrement ouvert, par ex. avant de réécrire son .exp. False : annulé."""
        if self.rec is None:
            return True
        if not self.window._maybe_save_scoring():
            return False
        self.window.save_view()
        return True

    def new_event_track(self, name: str, states) -> object:
        """Crée une NOUVELLE piste d'événements dans l'enregistrement ouvert (nom rendu unique,
        fichier neuf dans Events/ : rien n'est écrasé). states : liste de State(code, label, …).
        Ajouter les événements par track.add(début_s, fin_s, code, commentaire), puis appeler
        app.tracks_changed(track). L'utilisateur l'enregistre avec le scorage (Ctrl+S)."""
        from .io.exp import new_event_track, unique_track_name
        return new_event_track(self.rec, unique_track_name(self.rec, name), list(states))

    def new_lane(self, spec: dict, after=None, name: str | None = None):
        """Ajoute à l'affichage une voie (dérivée) décrite par `spec`, par ex.
        {"op": "mon_plugin.op", "p": {...}, "args": [{"op": "ch", "key": channel_key(voie)}]},
        après la voie `after` (ou à la fin). Renvoie la voie affichée, ou None si impossible."""
        return new_lane(self.ctx, spec, after, name)

    def channel(self, spec: dict):
        """Voie (brute ou dérivée, ex. « … cal ») décrite par `spec`, pour lire ses données :
        ch.read(s0, s1) (échantillons, unités physiques), ch.fs, ch.unit ; None si introuvable."""
        f = getattr(self.ctx, "factory", None)
        return f.channel(spec) if f is not None else None

    def tracks_changed(self, track=None) -> None:
        """Signale des pistes ajoutées ou modifiées (affichage, navigateur, listes) ;
        `track` devient la piste active."""
        self.ctx.tracksChanged.emit()
        if track is not None:
            self.scoring.set_active(track)

    def tr(self, s: str) -> str:
        """Traduit un libellé dans la langue de l'interface (voir Plugin.translations)."""
        return tr(s)

    def message(self, text: str, ms: int = 6000) -> None:
        """Message dans la barre d'état."""
        w = self.window
        if w is not None:
            w.statusBar().showMessage(text, ms)


# ---------------------------------------------------------------------------
def tr(s: str) -> str:
    """Traduit un libellé dans la langue de l'interface (voir Plugin.translations)."""
    from .gui.i18n import tr as _tr
    return _tr(s)


def stage_states(labels, unscored=None):
    """Libellés de stades (« W », « N2 », « R »…) -> (états, {libellé: code}) pour une piste
    d'hypnogramme : 0 = non scoré, stades connus dans l'ordre, puis les autres."""
    from .scoring.stages import UNSCORED, stage_states as _ss
    return _ss(labels, UNSCORED if unscored is None else unscored)


def wall_seconds(rec, dt) -> float:
    """Heure murale (datetime) -> secondes depuis le début de l'enregistrement."""
    from .scoring.stages import wall_seconds as _ws
    return _ws(rec, dt)


def css(style: str) -> str:
    """Adapte une feuille de style Qt au thème (couleurs du thème sombre -> thème clair)."""
    from .gui.theme import css as _css
    return _css(style)


def ink(color):
    """Couleur adaptée au thème (« #rrggbb », nom Qt ou QColor ; renvoie le même type)."""
    from .gui.theme import ink as _ink
    return _ink(color)


def axis_colors() -> dict:
    """Couleurs des axes, les mêmes partout dans SnooPy : {"x": rouge, "y": vert, "z": bleu}
    (« #rrggbb » ; passer par ink() pour un graphe 2D qui suit le thème)."""
    from .gui.display import AXIS_COLORS
    return dict(AXIS_COLORS)


def colormap(name: str, default: str = "inferno"):
    """Palette pyqtgraph par nom (« inferno », « viridis », « grey »…)."""
    from .gui.levelbar import get_cmap
    return get_cmap(name, default)


# ---------------------------------------------------------------- temps et unités
def fmt_clock(start, t: float, ms: bool = True) -> str:
    """Instant t (s depuis le début de l'enregistrement, qui débute à `start`) au format
    d'affichage choisi par l'utilisateur (heure murale ou temps écoulé)."""
    from .gui.timeaxis import fmt_clock as _f
    return _f(start, t, ms)


def fmt_duration(s: float) -> str:
    """Durée (s) en texte court (« 2 h 05 min », « 12,5 s »…)."""
    from .gui.timeaxis import fmt_duration as _f
    return _f(s)


def parse_unit(unit: str):
    """Unité d'une voie -> (unité de référence ou None, unité sans préfixe, préfixable, facteur)."""
    from .gui.display import parse_unit as _p
    return _p(unit)


# ---------------------------------------------------------------- enregistrements et fichiers
def open_recording(path: str):
    """Ouvre un enregistrement (.exp, .edf, ou format d'un plugin) en LECTURE : Recording."""
    from .io import open_recording as _o
    return _o(path)


def recording_dir(fallback: str = "") -> str:
    """Dossier du .exp ouvert (à proposer pour un export) ; sinon `fallback`."""
    from .gui.presets import current_rec_dir
    return current_rec_dir(fallback)


def signals_dir(exp_path: str) -> str:
    """Dossier où écrire les nouveaux .bin d'un .exp : Signals/ à côté de lui (Bin/ s'il existe déjà).
    Il n'est pas créé."""
    from .io.exp import signals_dir as _s
    return _s(exp_path)


def unique_path(path: str) -> str:
    """`path`, ou « nom_2.ext », « nom_3.ext »… s'il existe déjà : jamais d'écrasement."""
    from .io.exp import unique_path as _u
    return _u(path)


def write_xlsx(path: str, sheets) -> None:
    """Classeur Excel minimal : sheets = [(nom, [ligne, ...])], 1re ligne = en-tête."""
    from .io.xlsx import write_xlsx as _w
    _w(path, sheets)


def markdown_pdf(md: str, path: str, title: str = "", landscape=None) -> int:
    """Rapport Markdown -> PDF A4 (tableaux bordés ; paysage automatique si un tableau est large).
    Renvoie le nombre de pages. Demande une QApplication (fil principal)."""
    from .gui.mdpdf import markdown_pdf as _m
    return _m(md, path, title, landscape)


def exp_problems(exp_path: str) -> list[str]:
    """Raisons d'empêcher l'ajout de signaux à ce .exp (ancien format, .bin introuvables) ;
    liste vide : add_signal_group est possible."""
    from .io.expedit import exp_problems as _p
    return _p(exp_path)


def free_group_name(base: str, taken) -> str:
    """`base`, ou « base 2 », « base 3 »… s'il est parmi les noms de groupes `taken`."""
    from .io.expedit import free_group_name as _f
    return _f(base, taken)


def add_signal_group(exp_path: str, name: str, fs: float, files, channels, dtype: str = "float32",
                     camera: str | None = None):
    """Ajoute à un .exp un NOUVEAU groupe d'acquisition fait de .bin que le plugin a écrits
    (nouveaux fichiers, données entrelacées sans en-tête) :
    files = [(chemin, heure de début datetime avec fuseau, nb d'échantillons[, fichier de temps])]
    (fichier de temps : float64, s écoulées depuis le début, un instant par échantillon : les données
    gardent leurs instants d'origine, SnooPy les lit sur une grille régulière à fs),
    channels = [(nom, unité)]. Copie de l'ancien .exp gardée (.bak), hypnogrammes prolongés.
    camera : nom de la caméra dont viennent les données ; le groupe lui est lié, donc il suit ses
    recalages (Outils ▸ Synchronisation…) (SnooPy > 0.9.8).
    Renvoie (enregistrement rechargé, chemin de la copie, nb de fichiers d'hypnogramme ajoutés).
    Le .exp ouvert dans SnooPy : appeler app.save_current() avant, app.open_recording() après."""
    from .io.expedit import add_signal_group as _a
    return _a(exp_path, name, fs, files, channels, dtype, camera)


def extend_signal_group(exp_path: str, name: str, files, drop=()):
    """Ajoute des .bin que le plugin a écrits à un groupe EXISTANT de mêmes voies, type et fréquence
    (files : comme add_signal_group ; heure de début ACTUELLE, durées ÷ group.scale si le groupe a une
    correction de dérive). drop : fichiers du groupe que le .exp ne référencera plus (ils restent sur
    le disque). Renvoie comme add_signal_group (SnooPy > 0.9.8)."""
    from .io.expedit import extend_signal_group as _e
    return _e(exp_path, name, files, drop)


def create_recording(exp_path: str, name: str, fs: float, files, channels, dtype: str = "float32") -> str:
    """Crée un NOUVEL enregistrement .exp avec un premier groupe fait de .bin que le plugin a écrits
    (files, channels, dtype : comme add_signal_group). Refuse un .exp existant (FileExistsError).
    Renvoie son chemin, à ouvrir avec app.open_recording()."""
    from .io.expedit import create_recording as _c
    return _c(exp_path, name, fs, files, channels, dtype)


# ---------------------------------------------------------------- pistes de scorage
def unique_track_name(rec, name: str) -> str:
    """`name`, ou « name 2 », « name 3 »… s'il est déjà pris par une piste de `rec`."""
    from .io.exp import unique_track_name as _u
    return _u(rec, name)


def new_event_track(rec, name: str, states, allow_overlap: bool = True):
    """NOUVELLE piste d'événements de `rec` (fichier neuf dans Events/). Le nom doit être
    libre : passer par unique_track_name. Remplir avec track.add(début, fin, code, commentaire)."""
    from .io.exp import new_event_track as _n
    return _n(rec, name, list(states), allow_overlap=allow_overlap)


def new_marker_track(rec, name: str, states):
    """NOUVELLE piste de marqueurs (instants) de `rec` ; track.add(t, code, commentaire)."""
    from .io.exp import new_marker_track as _n
    return _n(rec, name, list(states))


def new_epoch_track(rec, name: str, states, epoch: float = 30.0, rate: float = 1.0, default: int = 0,
                    per_file: bool = True):
    """NOUVELLE piste d'états de `rec` (époques de `epoch` s, état `default` partout ; fichier
    .epochs.tsv neuf). track.set_range(t0, t1, code) / track.set_epoch(t, code) pour le remplir."""
    from .io.exp import new_epoch_track as _n
    return _n(rec, name, list(states), epoch=epoch, rate=rate, default=default, per_file=per_file)


def save_tracks(rec, folder: str | None = None) -> int:
    """Écrit les pistes modifiées de `rec` (un enregistrement ouvert par open_recording, PAS
    celui affiché : celui-là s'enregistre avec le scorage). Renvoie le nombre de pistes écrites."""
    from .io.exp import save_tracks as _s
    return _s(rec, folder)


def save_states_preset(kind: str, name: str, states) -> None:
    """Enregistre des états comme préréglage (kind : « Epoch », « Event » ou « Marker »),
    proposé ensuite dans les définitions de pistes."""
    from .gui.presets import save_preset, states_to_data
    save_preset(kind, name, states_to_data(states))


# ---------------------------------------------------------------- voies
def channel_key(channel) -> str:
    """Identifiant stable d'une voie, pour une spec de voie dérivée {"op": "ch", "key": …}."""
    from .core.derived import channel_key as _k
    return _k(channel)


def new_lane(ctx, spec: dict, after=None, name: str | None = None):
    """Comme app.new_lane, depuis une fenêtre qui n'a que le bus `ctx` (app.ctx)."""
    from .gui.process import new_lane_from
    return new_lane_from(ctx, spec, after, name)


def base_channel_names(channel) -> set:
    """Noms des voies d'origine d'une voie (une voie dérivée : celles qu'elle combine)."""
    from .gui.scoring import base_channel_names as _b
    return _b(channel)


def acquisition_range(channel):
    """(min, max) de la pleine échelle d'acquisition en unités physiques, ou None."""
    from .gui.display import acquisition_range as _a
    return _a(channel)


def filter_sos(p: dict, fs: float):
    """Filtre Butterworth de SnooPy (sections du 2e ordre), mêmes réglages `p` que l'opération
    « filter » des voies : {"type": "hp" | "lp" | "bp" | "bs" | "notch", "f1", "f2", "order"}."""
    from .core.derived import _sos
    return _sos(p, fs)


def frequency_bands():
    """Bandes de fréquence définies par l'utilisateur (Signaux ▸ Définition des bandes)."""
    from .gui.process import get_bands
    return get_bands()


def _panel_base():
    from .gui.panels import Panel as _P
    return _P


# classes et constantes importées à la demande (évite de charger Qt pour les plugins sans interface)
_LAZY = {
    "Panel": (".gui.panels", "Panel"),                # panneau ancrable
    "State": (".scoring.tracks", "State"),            # état : State(code, label, key, color, description)
    "Event": (".scoring.tracks", "Event"),            # événement : Event(start, end, code, comment)
    "EventTrack": (".scoring.tracks", "EventTrack"),
    "EpochTrack": (".scoring.tracks", "EpochTrack"),  # hypnogramme
    "MarkerTrack": (".scoring.tracks", "MarkerTrack"),
    "STAGE_ORDER": (".scoring.stages", "STAGE_ORDER"),   # ordre usuel des stades
    "STAGE_COLORS": (".scoring.stages", "STAGE_COLORS"),
    "UNSCORED": (".scoring.stages", "UNSCORED"),         # libellés lus comme « non scoré » (?, NE…)
}


def __getattr__(name):
    if name in _LAZY:
        import importlib
        mod, attr = _LAZY[name]
        return getattr(importlib.import_module(mod, __package__), attr)
    raise AttributeError(name)


__all__ = ["API_VERSION", "Menu", "Plugin", "PluginAPI", "PluginSettings", "tr", "css", "ink", "axis_colors", "colormap",
           "stage_states", "wall_seconds", "fmt_clock", "fmt_duration", "parse_unit", "open_recording",
           "recording_dir", "signals_dir", "unique_path", "write_xlsx", "markdown_pdf", "exp_problems", "free_group_name", "add_signal_group", "create_recording", "unique_track_name", "new_event_track",
           "new_marker_track", "new_epoch_track", "save_tracks", "save_states_preset", "channel_key", "new_lane",
           "base_channel_names", "acquisition_range", "filter_sos", "frequency_bands", *_LAZY]
