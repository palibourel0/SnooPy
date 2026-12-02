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
    FILE_IMPORT = "file.import"          # Fichier : créer / convertir un enregistrement
    SIGNALS = "signals"                  # Signaux : traitement des voies sélectionnées
    TRACK_IMPORT = "scoring.import"      # Scorage ▸ Importer : hypnogrammes, événements
    TRACK_EXPORT = "scoring.export"      # Scorage ▸ Exporter
    ANALYSIS = "analysis"                # Analyse : quantification, spectres, statistiques
    TOOLS = "tools"                      # Outils : détection, scorage automatique, calibration…
    ALL = (FILE_IMPORT, SIGNALS, TRACK_IMPORT, TRACK_EXPORT, ANALYSIS, TOOLS)


# Types de plugin (Outils ▸ Plugins, colonne Type et filtre), déduits de ce qu'il enregistre
KINDS = ("import", "export", "process", "analysis", "tool", "menu", "panel", "reader")
KIND_OF_MENU = {Menu.FILE_IMPORT: "import", Menu.TRACK_IMPORT: "import", Menu.TRACK_EXPORT: "export",
                Menu.SIGNALS: "process", Menu.ANALYSIS: "analysis", Menu.TOOLS: "tool"}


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


def _panel_base():
    from .gui.panels import Panel as _P
    return _P


def __getattr__(name):
    # Panel : importé à la demande (évite de charger Qt pour les plugins sans interface)
    if name == "Panel":
        return _panel_base()
    if name == "State":                 # état d'une piste : State(code, label, key, color, description)
        from .scoring.tracks import State as _S
        return _S
    raise AttributeError(name)


__all__ = ["API_VERSION", "Menu", "Plugin", "PluginAPI", "PluginSettings", "Panel", "State", "tr", "css", "stage_states",
           "wall_seconds"]
