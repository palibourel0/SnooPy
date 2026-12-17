"""Fenêtre principale : signaux au centre, toutes les briques en panneaux dockables /
détachables / redimensionnables ; affichage mémorisé par fichier."""
from __future__ import annotations

import base64
import os

from PySide6.QtCore import QByteArray, QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QComboBox, QDockWidget, QFileDialog, QLabel, QMainWindow, QMenu,
                               QMessageBox, QProgressBar, QToolBar, QWidgetAction)

from ..io import open_recording
from . import panels
from .context import AppContext
from ..plugin import CATEGORIES
from ..core.derived import DerivedFactory
import json

from . import lanes as lane_actions
from . import process as proc
from .dialogs import RangeDialog, SettingsDialog
from .groups import DisplayGroup, GroupManager, fill_group_menu
from .display import build_lanes
from .i18n import tr
from .navigator import Navigator
from .session import lanes_from_json, lanes_to_json, load_session, save_session
from .timeaxis import fmt_clock, fmt_day, fmt_day_range, fmt_duration
from .traceview import TraceView
from .theme import css, ink

SHORTCUTS = """Molette : époque suivante / précédente · Alt+molette : fenêtre suivante / précédente · Ctrl+molette : zoom temporel · Maj+molette : amplitude
← / → : époque précédente / suivante · Ctrl+← / → : fenêtre précédente / suivante · Maj+← / → : petit pas
+ / − : durée de fenêtre · ↑ / ↓ : amplitude ×2 / ÷2
PgUp / PgDn : fichier précédent / suivant · Début / Fin
Alt+A : échelle automatique · Alt+C : clip · Alt+T : mode d'heure suivant · Ctrl+G : aller à un instant
Clic : curseur · glisser : se déplacer · Navigateur : molette = défiler · Ctrl+molette = zoom
Noms des voies : clic = sélection · Ctrl+clic = multi-sélection (menu au relâchement de Ctrl)
  glisser-déposer = réordonner · double-clic / F2 = renommer · clic droit = menu
Échelle de droite : double-clic = plage d'affichage
Ctrl+A : tout sélectionner · Échap : désélectionner
Ctrl+L / Ctrl+Maj+L : charger / enregistrer un layout
Scorage : touche d'un état = scorer l'époque puis avancer · Alt+E : fenêtre = 1 époque
  Retour arrière = effacer l'époque précédente et y revenir
  Ctrl+Maj+touche d'un état = scorer TOUTE la fenêtre affichée (la vue ne bouge pas)
  (les touches de scorage sont prioritaires sur les raccourcis sans modificateur)
  touche d'un état d'événement = ouvrir au curseur, même touche = fermer · touche de marqueur = marqueur
  Échap = abandonner un événement ouvert
  Maj+glisser = nouvel événement · Maj+clic = marqueur · Maj+clic droit = supprimer
  Ctrl+Z : annuler · Ctrl+S : enregistrer · Ctrl+E : liste des événements"""

WINDOWS = [1, 2, 5, 10, 20, 30, 60, 120, 300, 600, 1800, 3600, 2 * 3600, 4 * 3600, 8 * 3600,
           12 * 3600, 24 * 3600, 48 * 3600]
_WINDOWS = []          # fenêtres recréées par Fichier ▸ Fermer (référence Python)
AREAS = {"left": Qt.LeftDockWidgetArea, "right": Qt.RightDockWidgetArea,
         "bottom": Qt.BottomDockWidgetArea, "top": Qt.TopDockWidgetArea}


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        from .. import __version__
        self.setWindowTitle(f"SnooPy {__version__}")
        self.resize(1500, 900)
        self.setDockNestingEnabled(True)
        self.setDockOptions(QMainWindow.AnimatedDocks | QMainWindow.AllowNestedDocks
                            | QMainWindow.AllowTabbedDocks | QMainWindow.GroupedDragging)
        self.setAcceptDrops(True)
        self.settings = QSettings("SnooPy", "SnooPy")
        self.ctx = AppContext()

        # --- centre : signaux
        self.trace = TraceView(self.ctx)
        self.setCentralWidget(self.trace)

        # --- briques
        self.docks: dict[str, QDockWidget] = {}
        self.nav = Navigator(self.ctx)
        self.nav.shiftRequested.connect(self.apply_time_shift)
        self.nav.lockToggled.connect(self.toggle_sync_lock)
        self.nav.shiftReset.connect(lambda t: self.apply_time_shift(t, None, None))
        self.nav.linkRequested.connect(self.link_groups)
        self.nav.undoSyncRequested.connect(self.undo_sync)
        self.nav.videoRemoveRequested.connect(self.remove_video)
        self.nav.binRemoveRequested.connect(self.remove_bin)
        self.ctx.sync.dialogRequested.connect(self.open_sync)
        self.ctx.sync.linksRequested.connect(self.open_links)
        self.setCorner(Qt.BottomLeftCorner, Qt.BottomDockWidgetArea)
        self.setCorner(Qt.BottomRightCorner, Qt.BottomDockWidgetArea)
        self._add_dock("navigator", tr("Navigateur"), self.nav, "bottom")
        self.nav.setMinimumWidth(500)
        panels.load_builtin()
        from ..plugin import Menu
        from .pluginmanager import PluginManager
        self.Menu = Menu
        self.plugins = PluginManager(self.ctx, self)      # plugins : avant les panneaux et les menus
        self.plugins.load_all()
        for cls in panels.PANELS + self.plugins.panels:
            w = cls(self.ctx)
            d = self._add_dock(cls.__name__, tr(cls.title), w, cls.area)
            d.setVisible(cls.visible_by_default)

        self.default_layout()
        self._build_toolbar()
        self._build_menu()
        self._build_status()
        self._connect()
        st = self.settings.value("default_state")
        if st is not None:
            self.restoreState(st)
            QTimer.singleShot(0, self.nav.apply_height)

    # ------------------------------------------------------------------ construction
    def _nav_height_later(self, *_):
        nav = getattr(self, "nav", None)
        if nav is not None:
            QTimer.singleShot(0, nav.apply_height)

    def _add_dock(self, name, title, widget, area):
        d = QDockWidget(title, self)
        d.setObjectName(name)                    # indispensable pour saveState/restoreState
        d.setWidget(widget)
        d.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable
                      | QDockWidget.DockWidgetClosable)
        if area == "float":
            self.addDockWidget(Qt.RightDockWidgetArea, d)
            d.setFloating(True)
        else:
            self.addDockWidget(AREAS[area], d)
        self.docks[name] = d
        for sig in (d.dockLocationChanged, d.topLevelChanged, d.visibilityChanged):
            sig.connect(self._nav_height_later)
        d.setAllowedAreas(Qt.AllDockWidgetAreas)
        d.setContextMenuPolicy(Qt.CustomContextMenu)            # clic droit sur la barre de titre
        d.customContextMenuRequested.connect(lambda _pos, d=d: self._dock_menu(d))
        return d

    def move_dock(self, d, where):
        """Déplace un panneau : left | right | top | bottom | float."""
        d.show()
        if where == "float":
            d.setFloating(True)
            d.raise_()
            return
        d.setFloating(False)
        self.removeDockWidget(d)
        self.addDockWidget(AREAS[where], d)
        d.show()
        d.raise_()

    def fill_position_menu(self, m, d):
        for key, label in (("left", "Gauche"), ("right", "Droite"), ("top", "Haut"), ("bottom", "Bas"),
                           ("float", "Fenêtre séparée")):
            a = m.addAction(tr(label), lambda key=key: self.move_dock(d, key))
            a.setCheckable(True)
            a.setChecked((d.isFloating() and key == "float") or
                          (not d.isFloating() and self.dockWidgetArea(d) == AREAS.get(key)))
        return m

    def _dock_menu(self, d):
        from PySide6.QtGui import QCursor
        m = QMenu(self)
        m.addSection(d.windowTitle())
        self.fill_position_menu(m.addMenu(tr("Déplacer vers")), d)
        m.addAction(tr("Masquer"), d.hide)
        m.exec(QCursor.pos())

    def _act(self, text, slot, key=None, checkable=False, tip=None):
        a = QAction(text, self)
        if key:
            a.setShortcuts([QKeySequence(k) for k in (key if isinstance(key, list) else [key])])
            a.setShortcutContext(Qt.WindowShortcut)
        a.setCheckable(checkable)
        if tip:
            a.setToolTip(tip)
        a.triggered.connect(slot)
        self.addAction(a)
        return a

    def _build_toolbar(self):
        tb = QToolBar(tr("Barre d'outils"), objectName="toolbar")
        tb.setMovable(False)
        self.addToolBar(tb)
        tb.addAction(self._act("⏮", lambda: self.nav.jump_file(-1), "PgUp", tip=tr("Fichier précédent (PgUp)")))
        tb.addAction(self._act("◀", lambda: self.trace.scroll(-1), "Ctrl+Left", tip=tr("Fenêtre précédente (Ctrl+←)")))
        self.win_combo = QComboBox()
        for w in WINDOWS:
            self.win_combo.addItem(fmt_duration(w), w)
        self.win_combo.addItem(tr("Tout"), -1)
        self.win_combo.setToolTip(tr("Durée de la fenêtre (+ / -)"))
        # tout choix de l'utilisateur (clic, molette, flèches) ; les mises à jour par le
        # programme (_on_view) bloquent les signaux
        self.win_combo.currentIndexChanged.connect(self._combo_window)
        self.win_combo.installEventFilter(self)
        tb.addWidget(self.win_combo)
        tb.addAction(self._act("▶", lambda: self.trace.scroll(1), "Ctrl+Right", tip=tr("Fenêtre suivante (Ctrl+→)")))
        tb.addAction(self._act("⏭", lambda: self.nav.jump_file(1), "PgDown", tip=tr("Fichier suivant (PgDn)")))
        # lecture (le curseur avance ; la vidéo et son son suivent s'il y en a)
        vp = self.docks.get("VideoPanel")
        if vp is not None:
            p = vp.widget()
            tb.addSeparator()
            for wdg in (p.b_play, p.speed, p.b_sound):
                tb.addWidget(wdg)
            self.play_panel = p
            self._act("", p.b_play.toggle, "Space")
        tb.addSeparator()
        tb.addAction(self._act(tr("A↕ Auto"), self.trace.autoscale_all, "Alt+A", tip=tr("Échelle automatique (Alt+A)")))
        tb.addAction(self._act("−", lambda: self.trace.zoom_amp(0.5), "Down",
                               tip=tr("Plage ×2 : signaux ÷2 (↓ ; Maj+molette)")))
        tb.addAction(self._act("+", lambda: self.trace.zoom_amp(2.0), "Up",
                               tip=tr("Plage ÷2 : signaux ×2 (↑ ; Maj+molette)")))
        self.clip_act = self._act(tr("✂ Clip"), lambda on: self.trace.set_clip(on), "Alt+C", checkable=True,
                                  tip=tr("Signaux bornés à leur bande (Alt+C)"))
        self.clip_act.setChecked(True)
        tb.addAction(self.clip_act)
        from .timeaxis import MODES
        self.time_combo = QComboBox()
        for k, lbl in MODES:
            self.time_combo.addItem("⏱ " + tr(lbl), k)
        self.time_combo.setToolTip(tr("Affichage du temps (Alt+T : mode suivant)"))
        self.time_combo.activated.connect(lambda i: self._set_time_mode(self.time_combo.itemData(i)))
        tb.addWidget(self.time_combo)
        from PySide6.QtWidgets import QLineEdit
        self.goto = QLineEdit()
        self.goto.setMaximumWidth(150)
        self.goto.setClearButtonEnabled(True)
        self.goto.returnPressed.connect(self._goto)
        tb.addWidget(self.goto)
        self._act("", lambda: self._set_time_mode(None), "Alt+T")          # mode suivant
        self._act("", lambda: (self.goto.setFocus(), self.goto.selectAll()), "Ctrl+G")
        self._goto_hint()
        # raccourcis sans bouton
        self._act("", lambda: self.step_epoch(-1), "Left")
        self._act("", lambda: self.step_epoch(1), "Right")
        self._act("", lambda: self.trace.scroll(-0.1), "Shift+Left")
        self._act("", lambda: self.trace.scroll(0.1), "Shift+Right")
        self._act("", lambda: self._step_window(-1), ["+", "="])
        self._act("", lambda: self._step_window(+1), "-")
        self._act("", lambda: self.ctx.set_view(0, self.ctx.t1 - self.ctx.t0), "Home")
        self._act("", lambda: self.ctx.set_view(self.ctx.rec.duration - (self.ctx.t1 - self.ctx.t0),
                                                self.ctx.rec.duration), "End")

    def _build_menu(self):
        mb = self.menuBar()
        # --- File
        m = mb.addMenu(tr("Fichier"))
        m.addAction(self._act(tr("Ouvrir…"), self.open_dialog, "Ctrl+O"))
        self.close_act = self._act(tr("Fermer l'enregistrement"), self.close_file, "Ctrl+W")
        m.addAction(self.close_act)
        m.addSeparator()
        im = m.addMenu(tr("Importer des signaux"))           # lecteurs / créateurs (plugins : Phynitty…)
        file_plugins = []                                    # deux parties titrées : créer / ajouter
        for where, title in ((self.Menu.FILE_IMPORT, "Créer un enregistrement (.exp)"),
                             (self.Menu.FILE_ADD, "Ajouter des données à un enregistrement")):
            if self.plugins.actions_for(where):
                self._menu_title(im, title)
                file_plugins += self.plugins.fill_menu(im, where, separator=False)
        im.aboutToShow.connect(lambda: self.plugins.refresh(file_plugins))
        m.addAction(self._act(tr("Importer des vidéos…"), self.add_videos_dialog))
        m.aboutToShow.connect(lambda: (self.close_act.setEnabled(self.ctx.rec is not None),
                                       im.menuAction().setEnabled(not im.isEmpty())))
        # (ancien .exp v1 : la conversion est proposée à l'ouverture)
        m.addSeparator()
        self.recent_menu = m.addMenu(tr("Récents"))
        self._fill_recent()
        m.addAction(self._act(tr("Informations sur l'enregistrement…"), self.recording_info, "Ctrl+Shift+I"))
        m.addSeparator()
        lm = m.addMenu(tr("Layout"))
        lm.addAction(self._act(tr("Enregistrer…"), self.save_layout, "Ctrl+Shift+L"))
        lm.addAction(self._act(tr("Charger…"), self.load_layout_dialog, "Ctrl+L"))
        self.recent_layouts = lm.addMenu(tr("Récents"))
        self._fill_recent_layouts()
        # (pas d'« Enregistrer l'affichage » : la vue est mémorisée à la fermeture, au changement
        #  d'enregistrement et à chaque enregistrement du scorage)
        m.addSeparator()
        m.addAction(self._act(tr("Options…"), self.open_settings, "Ctrl+,"))
        m.addSeparator()
        m.addAction(self._act(tr("Quitter"), self.close, "Ctrl+Q"))

        # --- View
        v = mb.addMenu(tr("Vue"))
        pn = v.addMenu(tr("Panneaux"))                 # afficher / masquer, rien de plus
        for d in self.docks.values():
            pn.addAction(d.toggleViewAction())
        # (position des panneaux : clic droit sur leur titre ; options du navigateur : clic droit
        #  sur le navigateur ; groupes d'affichage : clic droit sur les voies)
        v.addSeparator()
        v.addAction(self.clip_act)
        from .display import ygrid_on
        self.ygrid_acts = {}
        for where, lab in (("trace", "Sous-grille Y des voies"), ("nav", "Sous-grille Y du navigateur")):
            act = self._act(tr(lab), lambda on, w=where: self.set_ygrid(w, on), checkable=True,
                            tip=tr("Traits horizontaux aux valeurs rondes de chaque voie (temps-fréquence : "
                                   "fréquences), avec leurs valeurs s'il y a la place"))
            act.setChecked(ygrid_on(where))
            v.addAction(act)
            self.ygrid_acts[where] = act
        v.aboutToShow.connect(lambda: [a_.setChecked(ygrid_on(w_)) for w_, a_ in self.ygrid_acts.items()])
        tm = v.addMenu(tr("Affichage du temps"))
        tm.aboutToShow.connect(lambda: self._time_menu(tm))
        v.addAction(self._act(tr("Échelle automatique (Alt+A)"), self.trace.autoscale_all))
        v.addAction(self._act(tr("Afficher toutes les voies"), self._show_all_lanes))

        # --- Signaux / Scoring : remplis à l'ouverture (sélection courante)
        self.m_sig = mb.addMenu(tr("Signaux"))
        self.m_sig.aboutToShow.connect(self._fill_sig_menu)
        self.m_score = mb.addMenu(tr("Scorage"))
        self.m_score.aboutToShow.connect(self._fill_score_menu)
        self.m_analysis = an = mb.addMenu(tr("Analyse"))
        an.aboutToShow.connect(self._fill_analysis_menu)
        # --- Outils : un outil par entrée (génération de vidéos, … à venir), juste avant Help
        self.m_tools = mb.addMenu(tr("Outils"))
        self.m_tools.aboutToShow.connect(self._fill_tools_menu)
        self.plugins.install_menus(mb, self.m_tools.menuAction())      # menus des plugins (GPS…)

        # --- Help
        h = mb.addMenu(tr("Aide"))
        h.addAction(tr("Manuel d'utilisation (PDF)…"), self._show_manual)
        h.addAction(self._act(tr("Raccourcis clavier"), self._show_shortcuts, "F1"))
        h.addSeparator()
        h.addAction(tr("À propos de SnooPy…"), self._show_about)
        self.plugins.install_shortcuts(self)

        self._act("", self._rename_selected, "F2")
        self._act("", lambda: self.ctx.scoring.undo(), "Ctrl+Z")
        self._act("", self.track_manager, "Ctrl+T")
        self._act("", self.event_list, "Ctrl+E")
        self._act("", self.save_scoring, "Ctrl+S")
        self._act("", lambda: self.ctx.scoring.epoch_view(), "Alt+E")
        self._act("", lambda: self.ctx.scoring.cancel_pending() or self.ctx.set_selected([]), "Escape")
        self._act("", lambda: self.ctx.set_selected(self.ctx.visible_lanes()), "Ctrl+A")

    def _fill_sig_menu(self):
        """Menu « Signaux » : la liste des traitements (banque + chaîne de chaque voie), la
        définition des bandes et le gestionnaire des groupes d'affichage, rien d'autre. Les
        traitements d'une voie (spectral, taux, combiner, angles…) : clic droit sur la voie."""
        from .filterbank import FilterChainDialog
        m = self.m_sig
        m.clear()
        m.addAction(tr("Liste des traitements…"), lambda: FilterChainDialog(self.ctx, [], self, browse=True).exec())
        m.addAction(tr("Définition des bandes de fréquence…"), lambda: proc.BandsDialog(self).exec())
        m.addAction(tr("Gestionnaire de groupes…"), lambda: GroupManager(self.ctx, self).exec())
        if self.plugins.actions_for(self.Menu.SIGNALS):            # traitements ajoutés par des plugins
            m.addSection(tr("Plugins"))
            self.plugins.fill_menu(m, self.Menu.SIGNALS, separator=False)

    def _amp_menu(self, m):
        """View ▸ Unité d'amplitude : Auto / µV / mV / V (aussi dans Settings)."""
        from PySide6.QtGui import QActionGroup
        m.clear()
        cur = self.settings.value("amp_unit", "µ")
        g = QActionGroup(m)
        for k, lbl in (("auto", "Automatique"), ("µ", "µV"), ("m", "mV"), ("", "V")):
            a = m.addAction(tr(lbl), lambda k=k: self._set_amp_unit(k))
            a.setCheckable(True)
            a.setChecked(cur == k)
            g.addAction(a)

    def _set_amp_unit(self, k):
        from .display import set_amp_prefix
        self.settings.setValue("amp_unit", k)
        set_amp_prefix(k)
        self.ctx.settingsChanged.emit()

    def event_definitions(self):
        """Scoring ▸ Définitions des événements : états de toutes les pistes."""
        from .eventdefs import EventDefinitionsDialog
        EventDefinitionsDialog(self.ctx.scoring, self).exec()

    def _edit_states(self):
        """Les états de la piste active se modifient dans le panneau Scoring (double-clic,
        + état / − état) : on l'affiche et on y met le focus."""
        d = self.docks.get("ScoringPanel")
        if d is None:
            return
        d.show()
        d.raise_()
        st = getattr(d.widget(), "states", None)
        if st is not None:
            st.setFocus()
            if st.currentRow() < 0 and st.rowCount():
                st.selectRow(0)
        self.statusBar().showMessage(tr("États : double-clic pour modifier, « + état » / « − état » pour ajouter "
                                        "ou retirer"), 6000)

    def _fill_score_menu(self):
        m = self.m_score
        m.clear()
        sc = self.ctx.scoring
        d = self.docks.get("ScoringPanel")
        from .scoring import TrackManager, show_event_list, toggle_active
        # pistes actives = scorées au clavier (plusieurs, sans touche en double)
        am = m.addMenu(tr("Pistes actives (clavier)"))
        am.setEnabled(bool(sc.tracks))
        am.setToolTipsVisible(True)
        for t in sc.tracks:
            a = am.addAction(t.name, lambda t=t: toggle_active(sc, t, not sc.is_active(t), self))
            a.setCheckable(True)
            a.setChecked(sc.is_active(t))
            a.setToolTip(tr("Ses touches scorent au clavier ; plusieurs pistes possibles, sans touche en double"))
        # nouvelle piste, renommer, époque, propriétés, décalage, dupliquer, supprimer
        m.addAction(tr("Gestionnaire des pistes d'événements…") + "\tCtrl+T", lambda: TrackManager(sc, self).exec())
        a = m.addAction(tr("Définitions des événements…"), self.event_definitions)
        a.setEnabled(bool(sc.tracks))
        from ..scoring.tracks import EpochTrack
        from .hypnoedit import HypnoEditDialog       # toutes les opérations dans ses onglets
        a = m.addAction(tr("Édition des pistes d'états…"), lambda: HypnoEditDialog(sc, self).exec())
        a.setEnabled(any(isinstance(t, EpochTrack) for t in sc.tracks))
        m.addSeparator()
        im = m.addMenu(tr("Importer"))
        im.setEnabled(self.ctx.rec is not None)
        im.addAction(tr("Piste d'états (.exp)…"), lambda: sc.import_hypnogram(self))
        im.addAction(tr("Événements (.mat)…"), lambda: sc.import_events(self))
        im.addAction(tr("Pistes SnooPy (états, événements, marqueurs)…"),
                     lambda: sc.import_track_files(self))
        self.plugins.fill_menu(im, self.Menu.TRACK_IMPORT, separator=False)
        em = m.addMenu(tr("Exporter"))
        em.setEnabled(bool(sc.tracks))
        em.addAction(tr("Exporter les pistes…"),
                     lambda: __import__("snoopy.gui.csvexportdlg", fromlist=["x"]).export_csv_dialog(self.ctx, self))
        self.plugins.fill_menu(em, self.Menu.TRACK_EXPORT, separator=False)
        m.addSeparator()
        a = m.addAction(tr("Liste des événements…") + "\tCtrl+E", lambda: show_event_list(sc, self))
        a.setEnabled(any(t.kind in ("Event", "Marker") for t in sc.tracks))
        m.addSeparator()
        m.addAction(tr("Annuler le dernier scorage") + "\tCtrl+Z", sc.undo)
        m.addAction(tr("Enregistrer le scorage") + "\tCtrl+S", self.save_scoring)

    def recording_info(self):
        """Fichier > Informations : voir / corriger fuseau, horloge, groupes, voies (.exp)."""
        if self.ctx.rec is None:
            return
        from .recinfo import RecordingInfoDialog
        self.save_view()                      # vue à jour sur le disque (migrée si des voies sont renommées)
        d = RecordingInfoDialog(self.ctx, self)
        if d.exec() and getattr(d, "result_path", None):
            rec = self.ctx.rec
            rec._tracks_meta_changed = False
            for t in rec.tracks:
                t.dirty = False
            self.open_file(d.result_path, save_current=False)
            self.statusBar().showMessage(f"{tr('Enregistrement mis à jour')} : {d.result_path}", 6000)

    def _fill_tools_menu(self):
        m = self.m_tools
        m.clear()
        parts, added = self.plugins.tool_sections()
        for cat, title in CATEGORIES.items():                          # une partie titrée par type
            if cat not in parts and cat != "video":
                continue
            self._menu_title(m, title)
            if cat == "video":
                for lab, fn in (("Synchronisation…", self.open_sync), ("Liens entre sources…", self.open_links)):
                    m.addAction(tr(lab), fn).setEnabled(self.ctx.rec is not None)
            self.plugins.fill_menu(m, self.Menu.TOOLS, separator=False, actions=parts.get(cat, []))
        self._menu_title(m, "Plugins")                                 # plugins ajoutés, puis gestion
        self.plugins.fill_menu(m, self.Menu.TOOLS, separator=False, actions=added)
        m.addAction(tr("Gérer les plugins…"), self.plugin_manager)

    @staticmethod
    def _menu_title(m, title):
        """Titre d'une partie de menu (addSection : titre invisible avec le thème)."""
        if not m.isEmpty():
            m.addSeparator()
        head = QWidgetAction(m)
        lab = QLabel(tr(title))
        lab.setStyleSheet(css("color:#7f88b5; font-weight:bold; padding:4px 12px 2px 12px;"))
        head.setDefaultWidget(lab)
        head.setEnabled(False)
        m.addAction(head)

    def _fill_analysis_menu(self):
        m = self.m_analysis
        m.clear()
        self.plugins.fill_menu(m, self.Menu.ANALYSIS, separator=False)   # (Power spectrum : panneau, clic droit ▸ Spectral)

    def plugin_manager(self):
        """Outils ▸ Gérer les plugins : liste, activation, erreurs, dossier des plugins."""
        from .pluginmanager import PluginDialog
        PluginDialog(self.plugins, self).exec()

    def show_spectrum(self):
        """Signals ▸ Spectral ▸ Power spectrum : affiche le panneau (voie sélectionnée)."""
        d = self.docks.get("SpectrumPanel")
        if d is not None:
            d.show()
            d.raise_()

    def event_list(self):
        """Scorage > Liste des événements (Ctrl+E)."""
        if self.ctx.rec is not None:
            from .scoring import show_event_list
            show_event_list(self.ctx.scoring, self)

    def track_manager(self):
        if self.ctx.rec is not None:
            from .scoring import TrackManager
            TrackManager(self.ctx.scoring, self).exec()

    def step_epoch(self, n):
        """← / → : avance d'une époque (voir TraceView.step_epoch, partagé avec la molette)."""
        self.trace.step_epoch(n)

    def _rename_selected(self):
        if self.ctx.selected:
            lane_actions.rename(self.ctx, self.ctx.selected[0], self)

    def _show_all_lanes(self):
        for l in self.ctx.lanes:
            l.visible = True
        self.ctx.channelsChanged.emit()

    def _show_about(self):
        from .about import AboutDialog
        AboutDialog(self).exec()

    def _show_manual(self):
        """Aide ▸ Manuel : docs/MANUAL.pdf (généré par tools/build_manual.py, inclus dans la
        version autonome) dans le lecteur PDF du système."""
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from .about import manual_file
        MANUAL_FILE = manual_file()                   # langue de l'interface
        if not os.path.exists(MANUAL_FILE) or not QDesktopServices.openUrl(QUrl.fromLocalFile(MANUAL_FILE)):
            QMessageBox.information(self, tr("Manuel d'utilisation"),
                                    f"{tr('Manuel introuvable ou aucun lecteur PDF')} :\n{MANUAL_FILE}")

    def _show_shortcuts(self):
        QMessageBox.information(self, tr("Raccourcis clavier"), tr(SHORTCUTS))

    # ------------------------------------------------------------------ layouts (montages)
    def layout_json(self):
        """Layout : voies (ordre, visibles, filtres / traitements, échelle Y, hauteur, mode),
        groupes d'affichage, bornage, vidéos, navigateur (lignes, hauteurs, pistes masquées),
        pistes de scorage affichées sur les signaux (et leur affichage / hauteur)."""
        sc = self.ctx.scoring
        return {"pysleep_layout": 1, "lanes": lanes_to_json(self.ctx.lanes),
                "groups": [g.to_json() for g in self.ctx.groups], "clip": self.trace.clip,
                "video": self._video_settings(),
                "nav_rows": self.nav.rows_to_json(), "nav_heights": dict(self.nav.heights),
                "nav_order": list(self.nav.order),
                "nav_hidden_tracks": sorted(self.nav.hidden_tracks),
                "trace_hidden_tracks": sorted(self.ctx.trace_hidden_tracks),
                "track_display": {**sc.styles, **{t.name: sc.display_of(t) for t in self.ctx.rec.tracks
                                                  if t.kind == "Event"}} if self.ctx.rec else dict(sc.styles),
                "track_heights": dict(sc.heights)}

    def _video_settings(self, data=None):
        """Réglages d'image par caméra (visible, zoom, luminosité, contraste) : lus sans
        argument ; appliqués avec `data` ({nom de caméra: réglages})."""
        d = self.docks.get("VideoPanel")
        vp = d.widget() if d is not None else None
        if vp is None or not hasattr(vp, "settings_json"):
            return {}
        if data is None:
            return vp.settings_json()
        vp.apply_settings(data)
        return data

    def save_layout(self):
        if self.ctx.rec is None:
            return
        d = os.path.dirname(os.path.abspath(self.ctx.rec.path))      # exports : dossier du .exp ouvert
        p, _ = QFileDialog.getSaveFileName(self, tr("Enregistrer le layout sous…"), d, "SnooPy layout (*.pslayout)")
        if not p:
            return
        if not p.lower().endswith(".pslayout"):
            p += ".pslayout"
        with open(p, "w", encoding="utf-8") as f:
            json.dump(self.layout_json(), f, indent=1, ensure_ascii=False)
        self.settings.setValue("layout_dir", os.path.dirname(p))
        self._add_recent_layout(p)
        self.statusBar().showMessage(f"{tr('Layout enregistré')} : {p}", 4000)

    def load_layout_dialog(self):
        d = self.settings.value("layout_dir", "")
        p, _ = QFileDialog.getOpenFileName(self, tr("Charger un layout…"), d, "SnooPy layout (*.pslayout)")
        if p:
            self.load_layout(p)

    def load_layout(self, p):
        if self.ctx.rec is None:
            return
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, tr("Layout"), f"{p}\n\n{e}")
            return
        base = build_lanes(self.ctx.rec)
        lanes = lanes_from_json(data.get("lanes", []), base, self.ctx.factory, hide_rest=True)
        self.ctx.groups = [DisplayGroup.from_json(g) for g in data.get("groups", [])]
        self.ctx.lanes = lanes
        self._restore_missing_groups()
        for l in lanes:
            for t in l.traces:
                self.ctx._ensure_pyramid(t.channel.group)
        self.ctx.selected = []
        self.trace.clip = bool(data.get("clip", True))
        self.clip_act.setChecked(self.trace.clip)
        if "video" in data:                                  # layouts anciens : vidéos inchangées
            self._video_settings(data["video"])
        self._apply_layout_tracks(data)
        self.trace.invalidate()
        self.ctx.channelsChanged.emit()
        self.ctx.selectionChanged.emit()
        self.settings.setValue("layout_dir", os.path.dirname(p))
        self._add_recent_layout(p)
        self.statusBar().showMessage(f"{tr('Layout chargé')} : {os.path.basename(p)}", 4000)

    def _apply_layout_tracks(self, data):
        """Navigateur et pistes de scorage d'un layout (layouts anciens : inchangés). Pistes
        désignées par leur nom : celles absentes de cet enregistrement sont ignorées."""
        sc = self.ctx.scoring
        names = {t.name for t in self.ctx.rec.tracks}
        if "nav_heights" in data:
            self.nav.heights = {k: int(v) for k, v in (data.get("nav_heights") or {}).items()}
        if "nav_order" in data:
            self.nav.order = [str(k) for k in data.get("nav_order") or []]
        if "nav_hidden_tracks" in data:
            self.nav.hidden_tracks = set(data.get("nav_hidden_tracks") or []) & names
        if "trace_hidden_tracks" in data:
            self.ctx.trace_hidden_tracks = set(data.get("trace_hidden_tracks") or []) & names
        if "nav_rows" in data:                       # après les hauteurs : lignes dessinées tout de suite
            self.nav.set_rows(data.get("nav_rows") or [])
        if "track_display" in data:
            sc.styles = {t.name: v for t in self.ctx.rec.tracks if t.kind != "Event"
                         and (v := (data.get("track_display") or {}).get(t.name)) in ("shade", "band", "both")}
            from ..scoring.tracks import EventTrack
            for t in self.ctx.rec.tracks:            # événements : réglage dans la piste
                v = (data.get("track_display") or {}).get(t.name)
                if isinstance(t, EventTrack) and v in ("shade", "band", "both"):
                    sc.set_display(t, v)
        if "track_heights" in data:
            sc.heights = {n: int(v) for n, v in (data.get("track_heights") or {}).items()
                          if n in names and int(v) > 0}
        if any(k in data for k in ("nav_rows", "nav_heights", "nav_order", "nav_hidden_tracks", "trace_hidden_tracks",
                                   "track_display", "track_heights")):
            self.ctx.tracksChanged.emit()
            self.nav.redraw_rows()

    def set_ygrid(self, where, on):
        """Sous-grille Y des voies (where = "trace") ou du navigateur ("nav")."""
        key = "nav/ygrid" if where == "nav" else "ygrid/trace"
        self.settings.setValue(key, bool(on))
        if where == "nav":
            self.nav._draw()
        else:
            self.trace._ticks()

    def _add_recent_layout(self, p):
        r = [x for x in (self.settings.value("recent_layouts", []) or []) if x != p]
        self.settings.setValue("recent_layouts", [p] + r[:9])
        self._fill_recent_layouts()

    def _fill_recent_layouts(self):
        self.recent_layouts.clear()
        for p in self.settings.value("recent_layouts", []) or []:
            self.recent_layouts.addAction(os.path.basename(p), lambda p=p: self.load_layout(p))

    def _build_status(self):
        sb = self.statusBar()
        self.lbl_file = QLabel(tr("Glisser un fichier .exp / .edf ici, ou Ctrl+O"))
        self.lbl_view = QLabel()
        self.lbl_cursor = QLabel()
        self.lbl_perf = QLabel()
        self.progress = QProgressBar(maximumWidth=160)
        self.progress.setVisible(False)
        sb.addWidget(self.lbl_file, 1)
        sb.addPermanentWidget(self.progress)
        for w in (self.lbl_cursor, self.lbl_view, self.lbl_perf):
            sb.addPermanentWidget(w)

    def _connect(self):
        c = self.ctx
        # enregistrement automatique du scorage (Options > Scorage, activé par défaut)
        self._autosave_t = QTimer(self, singleShot=True)
        self._autosave_t.timeout.connect(self._autosave)
        self._autosave_since = None
        self._autosave_warned = False
        c.scoring.changed.connect(self._schedule_autosave)
        c.tracksChanged.connect(self._schedule_autosave)
        c.viewChanged.connect(self._on_view)
        c.cursorMoved.connect(self._show_cursor)
        c.pyramidProgress.connect(self._on_pyr_progress)
        c.pyramidReady.connect(lambda n: self._pyr_done.add(n) or self._update_progress())
        c.status.connect(lambda s: self.statusBar().showMessage(s, 4000))
        c.rangeDialogRequested.connect(self.open_range_dialog)
        c.panelRequested.connect(self.show_panel)
        from PySide6.QtWidgets import QApplication
        QApplication.instance().installEventFilter(self)
        self.trace.renderTime.connect(lambda ms: self.lbl_perf.setText(f"{ms:.1f} ms"))
        self._pyr_done, self._pyr_prog = set(), {}

    # ------------------------------------------------------------------ fichiers
    def convert_dialog(self, paths=None):
        """Pour chaque ancien .exp : une fenêtre propose quoi reprendre (hypnogramme,
        liste d'états, vidéos) et le nom du nouveau fichier."""
        from .convertdlg import ConvertDialog
        ps = list(paths or [])
        if not ps:
            ps, _ = QFileDialog.getOpenFileNames(self, tr("Convertir d'anciens EXP (v1)…"),
                                                 self.settings.value("last_dir", ""), "EXP (*.exp)")
        if not ps:
            return
        done, skipped, errors = [], [], []
        for p in ps:
            try:
                d = ConvertDialog(p, self)
                if d.rec.meta.get("version", 1) >= 2:
                    skipped.append(os.path.basename(p))
                    continue
                if d.exec() and d.result_path:
                    done.append(d.result_path)
            except Exception as e:      # noqa: BLE001
                errors.append(f"{os.path.basename(p)} : {e}")
        msg = [f"{tr('Convertis')} : {len(done)}"] + [f"  {os.path.basename(d)}" for d in done]
        if skipped:
            msg.append(f"{tr('Déjà au format SnooPy')} : " + ", ".join(skipped))
        if errors:
            msg += [tr("Erreurs") + " :"] + errors
        QMessageBox.information(self, tr("Convertir"), "\n".join(msg))
        for d in done:
            self._add_recent(d)
        if len(done) == 1:
            self.open_file(done[0])

    def open_dialog(self):
        d = self.settings.value("last_dir", "")
        from ..io import READERS
        extra = "".join(f" *.{e}" for e in READERS)
        flt = tr("Enregistrements (*.exp *.edf);;EXP (*.exp);;EDF (*.edf)").replace("*.edf)", "*.edf" + extra + ")", 1)
        flt += "".join(f";;{lab} (*.{e})" for e, (_f, lab) in READERS.items())
        p, _ = QFileDialog.getOpenFileName(self, tr("Ouvrir un enregistrement"), d, flt)
        if p:
            self.open_file(p)

    def open_file(self, path, save_current=True):
        self._autosave_warned = False
        try:
            rec = open_recording(path)
        except Exception as e:      # noqa: BLE001
            QMessageBox.critical(self, tr("Ouverture impossible"), f"{path}\n\n{e}")
            return
        if rec.meta.get("format", "").startswith("exp") and rec.meta.get("version", 1) < 2:
            # ancien .exp SlipAnalysis : il passe d'abord par l'outil de conversion
            r = QMessageBox.question(
                self, tr("Ancien fichier .exp (v1)"),
                f"{os.path.basename(path)}\n\n" + tr("C'est un ancien .exp (SlipAnalysis, v1). Il doit d'abord "
                                                     "être converti au format SnooPy (l'original n'est pas "
                                                     "modifié). Le convertir maintenant ?"),
                QMessageBox.Yes | QMessageBox.Cancel)
            if r == QMessageBox.Yes:
                self.convert_dialog([path])
            return
        if self.ctx.rec is not None and save_current:
            if not self._maybe_save_scoring():
                return
            self.save_view()
        self.settings.setValue("last_dir", os.path.dirname(path))
        self._add_recent(path)
        sess = load_session(path)
        order = {p: i for i, p in enumerate(sess.get("track_order", []))}     # ordre des pistes de la vue
        if order:
            rec.tracks.sort(key=lambda t: order.get(self._track_key(rec, t), len(order)))
        lanes = build_lanes(rec)
        factory = DerivedFactory(rec)
        if sess.get("lanes"):
            lanes = lanes_from_json(sess["lanes"], lanes, factory)
        w = float(sess.get("window", 0) or 0) or min(30.0, rec.duration)
        t0 = float(sess.get("t0", 0) or 0)
        self.ctx.t0, self.ctx.t1 = t0, t0 + w
        self.trace.clip = bool(sess.get("clip", True))
        self.clip_act.setChecked(self.trace.clip)
        self._pyr_done, self._pyr_prog = set(), {}
        # groupes d'affichage AVANT l'ouverture : les panneaux (Voies…) se construisent à
        # recordingOpened et doivent déjà les voir (sinon voies affichées sans leur groupe)
        self.ctx.groups = [DisplayGroup.from_json(g) for g in sess.get("groups", [])]
        ps = sess.get("plugin_state")
        self.ctx.plugin_state = dict(ps) if isinstance(ps, dict) else {}   # avant recordingOpened
        self.ctx.open(rec, lanes, factory)
        self._restore_missing_groups()
        self.ctx.channelsChanged.emit()
        names = {t.name for t in rec.tracks}
        self.ctx.scoring.locked = {n for n in sess.get("locked_tracks", []) if n in names}   # cadenas
        self.ctx.scoring.styles = {n: v for n, v in (sess.get("track_display") or {}).items()
                                   if n in names and v in ("shade", "band", "both")}     # hypnogrammes, marqueurs
        self.ctx.scoring.heights = {n: int(v) for n, v in (sess.get("track_heights") or {}).items()
                                    if n in names and str(v).isdigit() and int(v) > 0}
        self.ctx.scoring.lockChanged.emit()
        self.ctx.set_cursor(float(sess.get("cursor", t0)))
        self.nav.hidden_tracks = set(sess.get("nav_hidden_tracks", []))
        self.nav.heights = {k: int(v) for k, v in (sess.get("nav_heights") or {}).items()}
        self.nav.order = [str(k) for k in sess.get("nav_order") or []]
        self.ctx.trace_hidden_tracks = set(sess.get("trace_hidden_tracks", []))
        self.ctx.tracksChanged.emit()
        self.nav.set_rows(sess.get("nav_rows", []))
        self.ctx.sync.load(sess.get("sync_pairs", []), sess.get("sync_undo"))
        self._video_settings(sess.get("video", {}))
        if sess.get("state"):
            self.restoreState(QByteArray(base64.b64decode(sess["state"])))
            QTimer.singleShot(0, self.nav.apply_height)
        if sess.get("geometry"):
            self.restoreGeometry(QByteArray(base64.b64decode(sess["geometry"])))
        QTimer.singleShot(0, self._check_layout)
        self._set_time_mode(sess.get("time_mode") or ("hms" if sess.get("relative") else "clock"))
        from .. import __version__
        self.setWindowTitle(f"SnooPy {__version__} — {os.path.basename(path)}")
        n = len(rec.channels)
        info = (f"{os.path.basename(path)} · {rec.meta.get('format', '')} · "
                f"{len(rec.groups)} {tr('groupe(s)')}, {n} {tr('voies')} · {fmt_duration(round(rec.duration))}")
        if rec.start:
            info += f" · {tr('début')} {rec.start:%d/%m/%Y %H:%M:%S}"
        self.lbl_file.setText(info)
        self._update_progress()
        for title, text, pb in (
                (tr("Pistes de scorage"), tr("Pistes de Events/ illisibles ou incomplètes (leurs fichiers ne sont pas modifiés) :"),
                 getattr(rec, "track_problems", None)),
                ("GPS", tr("Traces GPS illisibles ou introuvables :"), getattr(rec, "gps_problems", None))):
            if not pb:
                continue
            box = QMessageBox(QMessageBox.Warning, title, text + "\n\n" + "\n".join(pb), QMessageBox.Ok, self)   # non bloquante
            box.setAttribute(Qt.WA_DeleteOnClose)
            box.open()

    def close_file(self):
        """Fichier ▸ Fermer l'enregistrement : propose d'enregistrer le scorage, mémorise la vue,
        puis remplace la fenêtre par une fenêtre vide (comme au démarrage) — aucun panneau ne
        garde de données de l'enregistrement fermé."""
        if self.ctx.rec is None:
            return False
        if not self._maybe_save_scoring():
            return False
        self.save_view()
        new = MainWindow()
        _WINDOWS.append(new)                              # garde la nouvelle fenêtre en vie
        new.setGeometry(self.geometry())
        new.showMaximized() if self.isMaximized() else new.show()
        self._closing_for_new = True                      # pas de 2e question à la fermeture
        self.close()
        if self in _WINDOWS:
            _WINDOWS.remove(self)
        self.deleteLater()
        return True

    @staticmethod
    def _track_key(rec, t):
        """Clé d'une piste dans le .pysleep : son fichier, relatif à l'enregistrement."""
        p = getattr(t, "path", "") or t.name
        try:
            return os.path.relpath(p, os.path.dirname(rec.path)).replace(os.sep, "/")
        except ValueError:
            return p

    def _restore_missing_groups(self):
        """Une voie rattachée à un groupe d'affichage absent de la liste (vue d'une version
        antérieure, layout…) : le groupe est recréé, la voie reste dans son groupe."""
        from .groups import GROUP_PALETTE
        names = {g.name for g in self.ctx.groups}
        for l in self.ctx.lanes:
            if l.group and l.group not in names:
                self.ctx.groups.append(DisplayGroup(l.group, GROUP_PALETTE[len(self.ctx.groups) % len(GROUP_PALETTE)]))
                names.add(l.group)

    def save_view(self):
        rec = self.ctx.rec
        if rec is None:
            return
        data = {"pysleep": 1,
                "lanes": lanes_to_json(self.ctx.lanes),
                "groups": [g.to_json() for g in self.ctx.groups],
                "track_order": [self._track_key(rec, t) for t in rec.tracks],
                "window": self.ctx.t1 - self.ctx.t0, "t0": self.ctx.t0, "cursor": self.ctx.cursor,
                "clip": self.trace.clip,
                "time_mode": self.time_combo.currentData(),
                "nav_hidden_tracks": sorted(self.nav.hidden_tracks),
                "trace_hidden_tracks": sorted(self.ctx.trace_hidden_tracks),
                "nav_rows": self.nav.rows_to_json(),
                "nav_heights": dict(self.nav.heights),
                "nav_order": list(self.nav.order),
                "locked_tracks": sorted(self.ctx.scoring.locked),
                "track_display": dict(self.ctx.scoring.styles),
                "track_heights": dict(self.ctx.scoring.heights),
                "sync_pairs": self.ctx.sync.to_json(),
                "sync_undo": self.ctx.sync.undo_json(),          # historique des recalages
                "plugin_state": self.ctx.plugin_state,           # réglages des plugins (recording_state)
                "video": self._video_settings(),
                "state": base64.b64encode(bytes(self.saveState())).decode(),
                "geometry": base64.b64encode(bytes(self.saveGeometry())).decode()}
        p = save_session(rec.path, data)
        self.settings.setValue("default_state", self.saveState())
        if p:
            self.statusBar().showMessage(f"{tr('Affichage mémorisé')} : {p}", 3000)

    def _add_recent(self, path):
        r = [p for p in (self.settings.value("recent", []) or []) if p != path]
        self.settings.setValue("recent", [path] + r[:9])
        self._fill_recent()

    def _fill_recent(self):
        self.recent_menu.clear()
        for p in self.settings.value("recent", []) or []:
            self.recent_menu.addAction(p, lambda p=p: self.open_file(p))

    # ------------------------------------------------------------------ vue
    def _on_view(self, t0, t1):
        w = t1 - t0
        st = self.ctx.rec.start if self.ctx.rec else None
        day = fmt_day_range(st, t0, t1)
        self.lbl_view.setText(f"{day}  {fmt_clock(st, t0, ms=False)} → {fmt_clock(st, t1, ms=False)}  "
                              f"({fmt_duration(round(w, 3))})")
        from .timeaxis import axis_label
        lbl = day or axis_label()
        if st is not None or lbl:
            self.trace.taxis.setLabel(lbl, color=ink("#a9b1d6"))
        i = min(range(len(WINDOWS)), key=lambda k: abs(WINDOWS[k] - w))
        cb = self.win_combo
        cb.blockSignals(True)
        n_fixed = len(WINDOWS) + 1                     # durées prédéfinies + « Tout »
        while cb.count() > n_fixed:                     # ancienne durée libre
            cb.removeItem(n_fixed)
        if w >= self.ctx.rec.duration - 1e-6:
            cb.setCurrentIndex(len(WINDOWS))
        elif abs(WINDOWS[i] - w) / w < 0.02:
            cb.setCurrentIndex(i)
        else:                                           # zoom libre (navigateur, molette...) : durée réelle
            cb.addItem(fmt_duration(round(w, 3) if w < 10 else round(w)), w)
            cb.setCurrentIndex(n_fixed)
        cb.blockSignals(False)

    def _combo_window(self, i):
        w = self.win_combo.itemData(i)
        if self.ctx.rec is None:
            return
        if w < 0:
            self.ctx.set_view(0, self.ctx.rec.duration)
        else:
            self.trace.set_window(w)

    def _step_window(self, step):
        if self.ctx.rec is None:
            return
        w = self.ctx.t1 - self.ctx.t0
        i = min(range(len(WINDOWS)), key=lambda k: abs(WINDOWS[k] - w))
        i = max(0, min(len(WINDOWS) - 1, i + step))
        self.trace.set_window(WINDOWS[i])

    def _show_cursor(self, t):
        from . import timeaxis
        c = self.ctx
        day = ""
        if c.rec and c.rec.start and not timeaxis.RELATIVE:
            day = fmt_day(c.rec.start + __import__("datetime").timedelta(seconds=t), year=False) + " "
        elif c.rec and c.rec.start and timeaxis.MODE == "hms":
            day = f"{tr('Jour')} {int(t // 86400) + 1} "
        self.lbl_cursor.setText("⌖ " + day + fmt_clock(c.rec.start if c.rec else None, t))

    def _set_time_mode(self, m=None):
        """Affichage du temps (heure d'horloge, ou depuis le début en h:min:s / h / min / s)
        pour tous les affichages : axes, navigateur, barre d'état, curseur, « Aller à ».
        m=None : mode suivant (Alt+T)."""
        from . import timeaxis
        keys = [k for k, _l in timeaxis.MODES]
        if m is None:
            m = keys[(keys.index(timeaxis.MODE) + 1) % len(keys)]
        timeaxis.set_mode(m)
        self.time_combo.blockSignals(True)
        self.time_combo.setCurrentIndex(keys.index(timeaxis.MODE))
        self.time_combo.blockSignals(False)
        for ax in (self.trace.taxis, self.nav.taxis):
            ax.relative = timeaxis.RELATIVE
            ax.picture = None
            ax.update()
        self._goto_hint()
        if self.ctx.rec is not None:
            self._on_view(self.ctx.t0, self.ctx.t1)
            self._show_cursor(self.ctx.cursor)

    def _toggle_relative(self, on):          # compatibilité (ancien bouton)
        self._set_time_mode("hms" if on else "clock")

    def _time_menu(self, m):
        from PySide6.QtGui import QActionGroup

        from . import timeaxis
        m.clear()
        g = QActionGroup(m)
        for k, lbl in timeaxis.MODES:
            a = m.addAction(tr(lbl), lambda k=k: self._set_time_mode(k))
            a.setCheckable(True)
            a.setChecked(k == timeaxis.MODE)
            g.addAction(a)

    def _goto_hint(self):
        from .timeaxis import goto_hint
        self.goto.setPlaceholderText(f"{tr('Aller à')}…  {tr(goto_hint())}")
        self.goto.setToolTip(f"{tr('Aller à un instant (Ctrl+G), au format de l affichage du temps')} : "
                             f"{tr(goto_hint())}")
        self.goto.setStyleSheet("")

    def _goto(self):
        from .timeaxis import parse_time
        c = self.ctx
        if c.rec is None:
            return
        t = parse_time(self.goto.text(), c.rec.start, near=(c.t0 + c.t1) / 2)
        if t is None or not (0 <= t <= c.rec.duration):
            self.goto.setStyleSheet(css("border: 1px solid #f7768e;"))
            self.statusBar().showMessage(tr("Valeur non reconnue ou hors de l'enregistrement"), 4000)
            return
        self.goto.setStyleSheet("")
        w = c.t1 - c.t0
        c.set_view(t - w / 2, t + w / 2)
        c.set_cursor(t)
        self.trace.setFocus()

    def _on_pyr_progress(self, name, f):
        self._pyr_prog[name] = f
        self._update_progress()

    def _update_progress(self):
        rec = self.ctx.rec
        if rec is None:
            return
        todo = [p for p in self.ctx.pyramids.values() if not p.ready]
        if not todo:
            self.progress.setVisible(False)
            return
        tot = sum(self._pyr_prog.get(p.group.name, 0) for p in todo) / len(todo)
        self.progress.setVisible(True)
        self.progress.setFormat(tr("Index multi-échelle %p%"))
        self.progress.setValue(int(tot * 100))

    def open_settings(self, tab=None):
        dlg = SettingsDialog(self, tab if isinstance(tab, str) else None)
        if dlg.exec():
            lang_changed = dlg.save()
            self.ctx.settingsChanged.emit()
            msgs = []
            if lang_changed:
                msgs.append(tr("La langue sera appliquée au prochain démarrage."))
            if getattr(dlg, "theme_changed", False):
                msgs.append(tr("Le thème sera appliqué au prochain démarrage."))
            if msgs:
                QMessageBox.information(self, tr("Réglages"), "\n".join(msgs))

    def open_range_dialog(self, lanes):
        lanes = [l for l in lanes if l is not None]
        if not lanes or self.ctx.rec is None:
            return
        RangeDialog(self.ctx, lanes, fit=self.trace.fit_range, parent=self).exec()

    # --- espaces de travail : disposition des panneaux + taille de fenêtre
    def workspace_data(self):
        return {"state": base64.b64encode(bytes(self.saveState())).decode(),
                "geometry": base64.b64encode(bytes(self.saveGeometry())).decode(),
                "visible": [n for n, d in self.docks.items() if d.isVisible()],
                "nav_rows": self.nav.rows_to_json()}

    def apply_workspace(self, data):
        self.restoreState(QByteArray(base64.b64decode(data["state"])))
        QTimer.singleShot(0, self.nav.apply_height)
        if data.get("geometry"):
            self.restoreGeometry(QByteArray(base64.b64decode(data["geometry"])))
        for n, d in self.docks.items():
            if n in data.get("visible", []):
                d.show()
        if "nav_rows" in data and self.ctx.rec is not None:
            self.nav.set_rows(data["nav_rows"])
        QTimer.singleShot(0, self._check_layout)

    def _fill_workspaces(self):
        from .presets import ask_name, delete_preset, export_file, import_file, library, save_preset
        m = self.ws_menu
        m.clear()
        lib = library("workspaces")

        def save():
            name = ask_name(self, tr("Enregistrer l'espace de travail…"))
            if name:
                save_preset("workspaces", name, self.workspace_data())

        def imp():
            r = import_file(self, "workspaces")
            if r:
                name = ask_name(self, tr("Importer"), r[0])
                if name:
                    save_preset("workspaces", name, r[1])
                    self.apply_workspace(r[1])
        for name in sorted(lib):
            m.addAction(name, lambda n=name: self.apply_workspace(lib[n]))
        if lib:
            m.addSeparator()
        m.addAction(tr("Enregistrer l'espace de travail…"), save)
        if lib:
            dm = m.addMenu(tr("Supprimer"))
            em = m.addMenu(tr("Exporter"))
            for name in sorted(lib):
                dm.addAction(name, lambda n=name: delete_preset("workspaces", n))
                em.addAction(name, lambda n=name: export_file(self, "workspaces", lib[n], n))
        m.addAction(tr("Importer…"), imp)
        m.addSeparator()
        m.addAction(tr("Réinitialiser la disposition"), self._reset_layout)

    def default_layout(self):
        """Disposition par défaut : Channels à gauche ; Scoring / Power spectrum
        en onglets à droite ; navigateur pleine largeur en bas ; temps-fréquence
        (nuit entière) juste au-dessus du navigateur."""
        D = self.docks
        for d in D.values():
            d.setFloating(False)
        if "ChannelsPanel" in D:
            self.addDockWidget(Qt.LeftDockWidgetArea, D["ChannelsPanel"])
        right = [D[n] for n in ("ScoringPanel", "SpectrumPanel") if n in D]
        for d in right:
            self.addDockWidget(Qt.RightDockWidgetArea, d)
        for d in right[1:]:
            self.tabifyDockWidget(right[0], d)
        if right:
            right[0].raise_()
        if "VideoPanel" in D:                  # vidéo au-dessus du scorage : les deux visibles en même temps
            self.addDockWidget(Qt.RightDockWidgetArea, D["VideoPanel"])
            if right:
                self.splitDockWidget(D["VideoPanel"], right[0], Qt.Vertical)
                self.resizeDocks([D["VideoPanel"], right[0]], [3, 2], Qt.Vertical)
        nav = D.get("navigator")
        self.addDockWidget(Qt.BottomDockWidgetArea, nav)
        nav.show()
        self.resizeDocks([nav], [nav.widget().sizeHint().height()], Qt.Vertical)

    def show_panel(self, name):
        d = self.docks.get(name)
        if d is None:
            return
        d.show()
        d.raise_()

    def _check_layout(self):
        """Disposition mémorisée qui écrase le navigateur (< ½ largeur) : on rétablit
        la disposition par défaut en gardant les panneaux ouverts."""
        nav = self.docks.get("navigator")
        if nav is None or not nav.isVisible() or nav.isFloating():
            return
        if nav.width() < 0.5 * self.width():
            visible = [n for n, d in self.docks.items() if d.isVisible()]
            self.default_layout()
            for n in visible:
                self.show_panel(n)

    def _reset_layout(self):
        self.default_layout()
        for n in ("ChannelsPanel", "ScoringPanel", "navigator"):
            if n in self.docks:
                self.docks[n].show()

    # ------------------------------------------------------------------ scorage
    def eventFilter(self, obj, ev):
        """Touches d'état (scorage) sans modificateur, sauf si on tape dans un champ."""
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QLineEdit, QTextEdit
        if self._combo_keys(obj, ev):
            return True
        t = ev.type()
        if t in (QEvent.ShortcutOverride, QEvent.KeyPress) and self.ctx.rec is not None and self._scoring_target(obj):
            fw = QApplication.focusWidget()
            if not isinstance(fw, (QLineEdit, QTextEdit, QAbstractSpinBox)) and \
                    not (ev.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)):
                if ev.key() == Qt.Key_Backspace and not (ev.modifiers() & Qt.ShiftModifier):
                    if t == QEvent.ShortcutOverride:
                        ev.accept()
                        return False
                    import time as _time               # touche maintenue : au plus toutes les 60 ms
                    now = _time.perf_counter()
                    if not (ev.isAutoRepeat() and now - getattr(self, "_last_score_t", 0.0) < 0.06):
                        self.ctx.scoring.unscore_previous()
                        self._last_score_t = _time.perf_counter()
                    return True
                hit = self.ctx.scoring.state_for_key(ev.text())
                if hit is not None:
                    if t == QEvent.ShortcutOverride:
                        ev.accept()               # empêche un raccourci (ex. « + ») de voler la touche
                        return False
                    if ev.isAutoRepeat() and hit[0].kind != "Epoch":
                        return True               # événements / marqueurs : une touche maintenue = un seul appui
                    # touche maintenue : chaque répétition score l'époque suivante, au plus toutes les 60 ms
                    # (les répétitions en trop sont ignorées, pour ne pas continuer après avoir relâché la touche)
                    import time as _time
                    now = _time.perf_counter()
                    if ev.isAutoRepeat() and now - getattr(self, "_last_score_t", 0.0) < 0.06:
                        return True
                    self.ctx.scoring.press(ev.text())
                    self._last_score_t = _time.perf_counter()
                    return True
            elif self._window_score_key(ev, t):
                return t == QEvent.KeyPress          # (ShortcutOverride : accepté, la touche arrive)
        return super().eventFilter(obj, ev)

    def _window_score_key(self, ev, t) -> bool:
        """Ctrl+Maj + touche d'un état d'hypnogramme : scorer TOUTE la fenêtre affichée.
        Toujours prioritaire (aucune touche d'état réservée) : les raccourcis Ctrl+Maj de
        l'application (Ctrl+Maj+L, Ctrl+Maj+I) cèdent la place si la lettre est celle d'un état."""
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QApplication, QAbstractSpinBox, QLineEdit, QTextEdit
        mods = ev.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier | Qt.AltModifier | Qt.MetaModifier)
        if mods != (Qt.ControlModifier | Qt.ShiftModifier) or ev.isAutoRepeat():
            return False
        if isinstance(QApplication.focusWidget(), (QLineEdit, QTextEdit, QAbstractSpinBox)):
            return False
        k = ev.key()                                   # touche physique (Maj : majuscule ou chiffre AZERTY)
        if not (Qt.Key_0 <= k <= Qt.Key_9 or Qt.Key_A <= k <= Qt.Key_Z):
            return False
        text = chr(k).lower()
        hit = self.ctx.scoring.state_for_key(text)
        if hit is None or hit[0].kind != "Epoch":
            return False
        if t == QEvent.ShortcutOverride:
            ev.accept()                                # passe avant les raccourcis de l'application
            return True
        self.ctx.scoring.press(text, window=True)
        return True

    def _combo_keys(self, obj, ev):
        """Flèches / Début / Fin sur le menu de durée : pour le menu, pas pour les
        raccourcis de la fenêtre (↑ / ↓ = zoom d'amplitude)."""
        from PySide6.QtCore import QEvent
        if obj is getattr(self, "win_combo", None) and ev.type() == QEvent.ShortcutOverride                 and ev.key() in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Home, Qt.Key_End, Qt.Key_PageUp, Qt.Key_PageDown):
            ev.accept()
            return True
        return False

    def _scoring_target(self, obj):
        """La touche vise la fenêtre principale ou un de ses panneaux détachés
        (et pas une boîte de dialogue ni une autre fenêtre)."""
        from PySide6.QtWidgets import QWidget
        if not isinstance(obj, QWidget):
            return False
        win = obj.window()
        if win is self:
            return True
        return any(d.isFloating() and win is d for d in self.docks.values())

    def _scoring_window_active(self):
        """Fenêtre principale ou un de ses panneaux détachés (pas une boîte de dialogue)."""
        if self.isActiveWindow():
            return True
        return any(d.isFloating() and d.isActiveWindow() for d in self.docks.values())

    # ------------------------------------------------------------------ enregistrement automatique
    AUTOSAVE_MAX_WAIT = 60.0           # s : en scorage continu, au moins un enregistrement par minute

    def _autosave_cfg(self):
        s = self.settings
        return s.value("score/autosave", True, type=bool), max(2, int(s.value("score/autosave_s", 10, type=int)))

    def _schedule_autosave(self, *_):
        """Après une modification du scorage : enregistrer après `délai` s sans nouvelle
        modification, et au plus tard AUTOSAVE_MAX_WAIT s après la première. Aucun calcul
        ni écriture à chaque touche (le scorage reste rapide)."""
        import time
        on, delay = self._autosave_cfg()
        rec = self.ctx.rec
        if not on or rec is None:
            return
        if rec.meta.get("format", "").startswith("exp") and rec.meta.get("version", 1) < 2:
            if not self._autosave_warned:            # ancien .exp : il faut choisir le nom une fois
                self._autosave_warned = True
                self.statusBar().showMessage(tr("Enregistrement automatique impossible sur un ancien .exp (v1) : "
                                                "Ctrl+S pour l'enregistrer une fois au format SnooPy"), 10000)
            return
        now = time.monotonic()
        if self._autosave_since is None:
            self._autosave_since = now
        if now - self._autosave_since >= self.AUTOSAVE_MAX_WAIT:
            self._autosave_t.stop()
            self._autosave()
            return
        self._autosave_t.start(delay * 1000)

    def _autosave(self):
        from datetime import datetime
        self._autosave_since = None
        if self.ctx.rec is None or not self.ctx.scoring.dirty():
            return
        if self.save_scoring(quiet=True, auto=True):
            self.statusBar().showMessage(f"{tr('Scorage enregistré automatiquement')} ({datetime.now():%H:%M:%S})",
                                         4000)

    def save_scoring(self, quiet=False, auto=False):
        """Enregistre les pistes dans Events/ (chacune se décrit elle-même) ; le .exp n'est
        réécrit que s'il a changé (GPS, informations...). Un .exp v1 (SlipAnalysis) n'est
        jamais modifié : un .exp au format actuel est proposé à côté."""
        rec = self.ctx.rec
        if rec is None:
            return True
        from ..io.exp import save_exp, save_tracks
        try:
            if rec.meta.get("format", "").startswith("exp"):
                if rec.meta.get("version", 1) >= 2:
                    n = save_tracks(rec)
                    save_exp(rec)
                elif auto:                               # ancien .exp : jamais de dialogue en automatique
                    return False
                else:
                    from ..io.exp import converted_path
                    p, _ = QFileDialog.getSaveFileName(
                        self, tr("Enregistrer au format SnooPy (.exp)"), converted_path(rec.path), "EXP (*.exp)")
                    if not p:
                        return False
                    n = save_tracks(rec, os.path.join(os.path.dirname(p), "Events"))
                    save_exp(rec, p)
                    self._add_recent(p)
                    self.save_view()
            else:
                n = save_tracks(rec)
                self.save_view()
            rec._tracks_meta_changed = False
        except OSError as e:
            if auto:                                     # pas de fenêtre bloquante pendant le scorage
                self.statusBar().showMessage(f"{tr('Enregistrement automatique impossible')} : {e}", 10000)
            else:
                QMessageBox.critical(self, tr("Enregistrer le scorage"), str(e))
            return False
        self._autosave_t.stop()
        self._autosave_since = None
        if not quiet:
            self.statusBar().showMessage(f"{tr('Scorage enregistré')} ({n} {tr('piste(s) écrite(s)')})", 4000)
        return True

    # ------------------------------------------------------------------ recalage (resynchronisation)
    def _sync_writable(self) -> bool:
        rec = self.ctx.rec
        if rec is None:
            return False
        if not rec.meta.get("format", "").startswith("exp") or rec.meta.get("version", 1) < 2:
            QMessageBox.information(self, tr("Recalage"),
                                    tr("Le recalage est enregistré dans le .exp : enregistrez d'abord "
                                       "l'enregistrement au format SnooPy (Ctrl+S)."))
            return False
        return True

    def toggle_sync_lock(self, target):
        """Cadenas d'un groupe / d'une caméra (mémorisé dans le .exp)."""
        if not self._sync_writable():
            return
        from ..io.exp import save_exp
        target.locked = not getattr(target, "locked", True)
        save_exp(self.ctx.rec, save_tracks=False)
        self.nav._draw()
        self.statusBar().showMessage(
            f"{target.name} : " + (tr("verrouillé") if target.locked else
                                   tr("déverrouillé — glisser sa ligne dans le navigateur pour le recaler "
                                      "(Maj : un seul fichier)")), 6000)

    def link_tracks(self, src, tracks, on=True):
        """Pistes de scorage liées à la source `src` (elles la suivent quand on la recale) ; on faux ou
        src None : déliées. Le lien est écrit dans l'en-tête de chaque piste."""
        if not self._sync_writable():
            return
        from ..core import timesync as TS
        from ..io.exp import events_dir, make_self_describing, save_header
        rec, key = self.ctx.rec, ""
        if on and src is not None:
            key = TS.source_key(rec, src)
        todo = [t for t in tracks if t.link != key]
        for t in todo:
            t.link = key
            make_self_describing(rec, t, events_dir(rec))
            if not t.dirty and not (getattr(t, "path", "") and os.path.isfile(t.path)):
                t.dirty = True                           # sinon écrit avec le scorage (Ctrl+S, auto)
            if not t.dirty:
                save_header(rec, t)
        self.nav._draw()
        self.ctx.sync.changed.emit()
        names = ", ".join(t.name for t in tracks) if len(tracks) < 5 else f"{len(tracks)} {tr('pistes')}"
        self.statusBar().showMessage(f"{names} : " + (f"{tr('suit')} {src.name}" if key else tr("n’est plus lié")), 8000)

    def link_groups(self, a, b, on):
        """Lie / délie deux sources (groupes d'acquisition, caméras, GPS), recalées ensemble ; mémorisé dans
        le .exp. b : aussi une piste de scorage."""
        if any(b is t for t in self.ctx.rec.tracks):
            self.link_tracks(a, [b], on)
            return
        if not self._sync_writable():
            return
        from ..core import timesync as TS
        from ..io.exp import save_exp
        rec = self.ctx.rec
        TS.set_link(rec, a, b, on)
        save_exp(rec, save_tracks=False)
        self.nav._draw()
        self.ctx.sync.changed.emit()
        names = ", ".join(g.name for g in [a] + TS.linked_sources(self.ctx.rec, a))
        self.statusBar().showMessage((f"{tr('Sources liées')} : {names}" if on else
                                      f"{b.name} : {tr('n’est plus lié')}"), 8000)

    def apply_time_shift(self, target, one, value):
        """Recale un groupe d'acquisition ou une caméra (ou un de ses fichiers) ; value=None :
        retour à la position d'origine. Les heures d'origine restent dans le .exp."""
        if not self._sync_writable():
            return
        from ..io.exp import VideoGroup, reset_time_shifts, save_exp, set_time_shift
        from .navigator import fmt_shift
        from ..core import timesync as TS
        rec = self.ctx.rec
        video = isinstance(target, VideoGroup)
        key = TS.source_key(rec, target)
        relative = TS.is_relative(target)                # caméra dans le lien : même correction pour tous
        reload_ = TS.touches_groups([key] + (TS.linked_keys(rec, key) if relative else []), rec)
        if reload_ and self.ctx.scoring.dirty():
            r = QMessageBox.question(self, tr("Recalage"),
                                     tr("Le recalage d'un groupe d'acquisition enregistre aussi le scorage "
                                        "(les pistes suivent le groupe de référence). Continuer ?"),
                                     QMessageBox.Yes | QMessageBox.Cancel)
            if r != QMessageBox.Yes:
                self.nav._draw()
                return
        before = TS.snapshot(rec)                        # historique des recalages (annulable)
        linked = [] if video or relative or one is not None else TS.linked_groups(rec, target)
        drifted = not video and getattr(target, "scale", 1.0) != 1.0
        from ..scoring.follow import saved, scoring_follows
        try:
            with scoring_follows(rec):                   # le scorage lié suit, dérive comprise
                if relative:
                    res = []
                    moved = TS.move_with_linked(rec, key, lambda: res.append(
                        TS.reset(rec, key) if value is None else set_time_shift(rec, target, value, one)),
                        one is not None)
                    delta = res[0] if value is not None else float(TS.snapshot(rec) != before)
                    linked = [TS.source(rec, k)[1] for k in moved]
                elif value is None:
                    delta = reset_time_shifts(rec, target)
                    if not video:
                        target.scale, target.anchor, target.scale_gaps = 1.0, None, True
                    for g in linked:                     # groupes liés : remis à l'origine avec lui
                        reset_time_shifts(rec, g)
                        g.scale, g.anchor, g.scale_gaps = 1.0, None, True
                else:
                    delta = set_time_shift(rec, target, value, one)
                    for g in linked:                     # groupes liés : même déplacement
                        set_time_shift(rec, g, g.shift + delta)
        except OSError as e:
            self._timing_failed(e)
            return
        if abs(delta) < 1e-9 and not drifted:
            return
        what0 = target.name + (f" ({os.path.basename(one.path)})" if one is not None else "")
        self.ctx.sync.push_undo(rec, f"{what0} : " + (tr("position d origine") if value is None
                                                      else tr("recalage à la main")), before, saved(rec))
        what = target.name + (f" ({os.path.basename(one.path)})" if one is not None else "")
        msg = f"{what} : {tr('recalé de')} {fmt_shift(delta)}" if value is not None else \
            f"{what} : {tr('position d origine')}"
        if linked:
            msg += f" — {tr('sources liées déplacées aussi')} : " + ", ".join(g.name for g in linked)
        if not reload_:
            save_exp(rec, save_tracks=False)
            d = self.docks.get("VideoPanel")
            if d is not None:
                d.widget()._on_open(rec)                 # décodeurs reconstruits avec les nouvelles positions
            self.nav._draw()
            self.ctx.cursorMoved.emit(self.ctx.cursor)
            self.save_view()                             # historique des recalages mémorisé
        else:
            try:
                save_exp(rec)                            # et les pistes liées, déplacées
            except OSError as e:
                QMessageBox.critical(self, tr("Recalage"), str(e))
                return
            self.save_view()
            self.open_file(rec.path, save_current=False)  # fichiers replacés au chargement
        self.statusBar().showMessage(msg, 8000)

    def add_videos_dialog(self):
        """Fichier ▸ Ajouter des vidéos… (enregistrement déjà ouvert, .exp au format SnooPy)."""
        if self.ctx.rec is None:
            QMessageBox.information(self, tr("Ajouter des vidéos"), tr("Ouvrez d'abord un enregistrement."))
            return
        if not self._sync_writable():
            return
        from .videoimport import AddVideosDialog, add_videos
        d = AddVideosDialog(self.ctx.rec, self)
        if not d.exec():
            return
        cam_name, files, removed = d.chosen()
        if not files and not removed:
            return
        if removed and QMessageBox.question(
                self, tr("Vidéos de l'enregistrement"),
                f"{tr('Retirer')} {len(removed)} {tr('vidéo(s)')} {tr('de l enregistrement ?')}\n\n"
                + "\n".join(os.path.basename(f.path) for _c, f in removed[:12])
                + "\n\n" + tr("Le .exp ne la référencera plus ; le fichier vidéo reste sur le disque "
                              "(Fichier > Ajouter des vidéos pour la remettre)."),
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return
        from ..io.exp import save_exp
        rec = self.ctx.rec
        for cam, f in removed:                       # retirées de l'enregistrement (fichiers gardés)
            if f in cam.files:
                cam.files.remove(f)
            if not cam.files and cam in rec.videos:
                rec.videos.remove(cam)
        if files:
            add_videos(rec, cam_name, files)
        try:
            save_exp(rec, save_tracks=False)
        except OSError as e:
            QMessageBox.critical(self, tr("Ajouter des vidéos"), str(e))
            return
        dv = self.docks.get("VideoPanel")
        if dv is not None:
            dv.widget()._on_open(rec)
        self.nav._draw()
        self.ctx.cursorMoved.emit(self.ctx.cursor)
        self.ctx.sync.changed.emit()
        msg = []
        if files:
            msg.append(f"{len(files)} {tr('vidéo(s) ajoutée(s) à')} {cam_name}")
        if removed:
            msg.append(f"{len(removed)} {tr('vidéo(s)')} {tr('retirée de l enregistrement')}")
        self.statusBar().showMessage(" · ".join(msg), 8000)

    def remove_video(self, cam, f=None):
        """Retire une vidéo (ou toute la caméra) de l'enregistrement : le .exp ne la référence
        plus ; le fichier vidéo n'est PAS supprimé du disque. Caméra déverrouillée seulement."""
        if not self._sync_writable() or getattr(cam, "locked", True):
            return
        rec = self.ctx.rec
        what = (f"{tr('la vidéo')} « {os.path.basename(f.path)} »" if f is not None
                else f"{tr('la caméra')} « {cam.name} » ({len(cam.files)} {tr('vidéo(s)')})")
        if QMessageBox.question(self, tr("Retirer"),
                                f"{tr('Retirer')} {what} {tr('de l enregistrement ?')}\n\n"
                                + tr("Le .exp ne la référencera plus ; le fichier vidéo reste sur le disque "
                                     "(Fichier > Ajouter des vidéos pour la remettre)."),
                                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return
        from ..io.exp import save_exp
        if f is not None and f in cam.files:
            cam.files.remove(f)
        if f is None or not cam.files:
            rec.videos.remove(cam)
        save_exp(rec, save_tracks=False)
        d = self.docks.get("VideoPanel")
        if d is not None:
            d.widget()._on_open(rec)
        self.nav._draw()
        self.ctx.sync.changed.emit()
        self.statusBar().showMessage(f"{what} {tr('retirée de l enregistrement')}", 8000)

    def remove_bin(self, grp, seg=None):
        """Retire un fichier .bin (ou tout le groupe) de l'enregistrement : le .exp ne le
        référence plus ; le .bin n'est PAS supprimé du disque. Groupe déverrouillé seulement.
        Copie <nom>.exp.before_remove_<date>.bak gardée ; scorage enregistré puis .exp rouvert."""
        if not self._sync_writable() or getattr(grp, "locked", True):
            return
        rec = self.ctx.rec
        what = (f"{tr('le fichier')} « {os.path.basename(seg.path)} »" if seg is not None
                else f"{tr('le groupe')} « {grp.name} » ({len(grp.segments)} {tr('fichier(s)')})")
        if QMessageBox.question(self, tr("Retirer"),
                                f"{tr('Retirer')} {what} {tr('de l enregistrement ?')}\n\n"
                                + tr("Le .exp ne le référencera plus ; le fichier .bin reste sur le disque, "
                                     "intact (Fichier > Importer des signaux > Ajouter des fichiers .bin à un .exp pour le remettre). "
                                     "Une copie de l'ancien .exp est gardée (.bak)."),
                                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return
        if not self._maybe_save_scoring():
            return
        self.save_view()
        from ..io.expedit import remove_signal_files
        try:
            _r, bak, n = remove_signal_files(rec.path, grp.name, None if seg is None else [seg.path])
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, tr("Retirer"), str(e))
            return
        del _r
        for t in rec.tracks:                             # déjà enregistré : ne rien redemander
            t.dirty = False
        rec._tracks_meta_changed = False
        self._reopen_keeping_view(rec.path)
        self.statusBar().showMessage(f"{what} {tr('retiré de l enregistrement')} · {tr('copie')} "
                                     f"{os.path.basename(bak)}", 10000)

    def _reopen_keeping_view(self, path):
        """Rouvre l'enregistrement (déjà enregistré) en gardant la fenêtre, le curseur et le
        zoom / la position du navigateur, aux MÊMES heures absolues (le début de
        l'enregistrement peut avoir changé, ex. premier fichier retiré)."""
        c = self.ctx
        old_start = c.rec.start
        t0, t1, cur = c.t0, c.t1, c.cursor
        na, nb = self.nav.vb.viewRange()[0]
        self.open_file(path, save_current=False)
        if c.rec is None:
            return
        d = (old_start - c.rec.start).total_seconds() if old_start and c.rec.start else 0.0

        def restore():
            if c.rec is None:
                return
            c.set_view(t0 + d, t1 + d)
            c.set_cursor(cur + d)
            self.nav.vb.setXRange(na + d, nb + d, padding=0)
        restore()
        QTimer.singleShot(0, restore)                    # après les réglages différés de l'ouverture

    def open_sync(self):
        """Outils ▸ Synchronisation (non modale : on continue à marquer pendant qu'elle est ouverte)."""
        if self.ctx.rec is None:
            return
        from .sync import SyncDialog
        if getattr(self, "_sync_dlg", None) is None:
            self._sync_dlg = SyncDialog(self.ctx, self.apply_sync, self, reset_fn=self.reset_sync,
                                        undo_fn=self.undo_sync, rate_fn=self.change_rates,
                                        start_fn=self.change_starts)
        self._sync_dlg.show()
        self._sync_dlg.raise_()

    def open_links(self):
        """Outils ▸ Liens entre sources : ce qui est recalé ensemble, et le scorage qui suit (non modale)."""
        if self.ctx.rec is None:
            return
        from .linkmap import LinkDialog
        if getattr(self, "_link_dlg", None) is None:
            self._link_dlg = LinkDialog(self.ctx, self.link_groups, self.link_tracks, self)
        self._link_dlg.show()
        self._link_dlg.raise_()

    def _timing_failed(self, e):
        """Copie du scorage impossible (disque plein...) : rien n'est enregistré, on relit le .exp."""
        QMessageBox.critical(self, tr("Recalage"), f"{tr('Recalage abandonné, rien n’est modifié')} :\n{e}")
        self.open_file(self.ctx.rec.path, save_current=False)

    def change_rates(self):
        """Fenêtre Synchronisation ▸ Fréquence d'acquisition… : fréquence écrite dans le .exp corrigée."""
        if self.ctx.rec is None or not self._sync_writable():
            return
        from ..core import timesync as TS
        from ..scoring.follow import saved
        from .ratedlg import RateDialog
        d = RateDialog(self.ctx.rec, self._sync_dlg or self)
        if not d.exec() or not d.rates():
            return
        rates, rec = d.rates(), self.ctx.rec
        keys = [TS.key_of("group", n) for n in rates]
        if not self._confirm_group_move(keys):
            return
        what = f"{tr('Fréquence d’acquisition')} : " + ", ".join(f"{n} {fs:.10g} Hz" for n, fs in rates.items())
        before = TS.snapshot(rec)
        try:
            TS.set_rates(rec, rates, d.gaps.isChecked())
        except OSError as e:
            self._timing_failed(e)
            return
        self.ctx.sync.push_undo(rec, what, before, saved(rec))
        self._commit_timing(keys, what)

    def change_starts(self):
        """Fenêtre Synchronisation ▸ Heures de début… : sources ou fichiers placés à une heure saisie."""
        if self.ctx.rec is None or not self._sync_writable():
            return
        from .startdlg import StartDialog
        d = StartDialog(self.ctx.rec, self._sync_dlg or self)
        if d.exec():
            self.apply_sync(d.actions(), tr("Heures de début"))

    def _commit_timing(self, keys, msg) -> bool:
        """Enregistre des recalages déjà appliqués en mémoire. Groupes d'acquisition / GPS : .exp
        enregistré puis rouvert (fichiers replacés) ; caméras seules : affichage rafraîchi."""
        from ..core import timesync as TS
        from ..io.exp import save_exp
        rec = self.ctx.rec
        if TS.touches_groups(keys, rec):
            try:
                save_exp(rec)                            # et les pistes liées, déplacées
            except OSError as e:
                QMessageBox.critical(self, tr("Recalage"), str(e))
                return False
            self.save_view()
            self.open_file(rec.path, save_current=False)
        else:
            save_exp(rec, save_tracks=False)
            d = self.docks.get("VideoPanel")
            if d is not None:
                d.widget()._on_open(rec)
            self.nav._draw()
            self.ctx.sync.changed.emit()
            self.ctx.cursorMoved.emit(self.ctx.cursor)
            self.save_view()                             # repères mémorisés
        self.statusBar().showMessage(msg, 10000)
        return True

    def _confirm_group_move(self, keys) -> bool:
        from ..core import timesync as TS
        if TS.touches_groups(keys, self.ctx.rec) and self.ctx.scoring.dirty() and QMessageBox.question(
                self, tr("Recalage"),
                tr("Le recalage d'un groupe d'acquisition enregistre aussi le scorage "
                   "(les pistes suivent le groupe de référence). Continuer ?"),
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return False
        return True

    def apply_sync(self, actions, label=""):
        """Applique les recalages de la fenêtre Synchronisation (enregistrés dans le .exp, heures
        d'origine gardées) ; l'état d'avant est gardé pour « Annuler le dernier recalage »."""
        if not actions or not self._sync_writable():
            return
        from ..core import timesync as TS
        keys = [a.key for a in actions]
        if not self._confirm_group_move(keys):
            return
        rec = self.ctx.rec
        names = ", ".join(dict.fromkeys(a.key.partition(":")[2] for a in actions))
        what = f"{label or tr('Recalé')} : {names}"
        from ..scoring.follow import saved
        before = TS.snapshot(rec)
        try:
            TS.apply(rec, actions)
        except OSError as e:
            self._timing_failed(e)
            return
        self.ctx.sync.push_undo(rec, what, before, saved(rec))
        self._commit_timing(keys, what)

    def undo_sync(self):
        """Revient à l'état d'avant le dernier recalage de la fenêtre Synchronisation."""
        rec = self.ctx.rec
        undo = self.ctx.sync.undo
        if rec is None or not undo or not self._sync_writable():
            return
        path, snap = undo[-1]["path"], undo[-1]["snap"]
        if path != rec.path:
            undo.clear()
            return
        from ..core import timesync as TS
        keys = TS.all_sources(rec)
        if not self._confirm_group_move(keys):
            return
        last = undo.pop()
        undo_label = last["label"]
        try:
            TS.restore(rec, snap, last.get("tracks"))
        except OSError as e:
            undo.append(last)
            self._timing_failed(e)
            return
        self._commit_timing(keys, f"{tr('Dernier recalage annulé')} : {undo_label}")

    def reset_sync(self, keys, linked=True):
        """Sources remises à leur position d'origine (et leurs groupes liés si demandé)."""
        if not keys or not self._sync_writable():
            return
        from ..core import timesync as TS
        rec = self.ctx.rec
        keys, follow = list(keys), []                    # follow : liées en position relative, même correction
        if linked:
            for k in list(keys):
                mates = [x for x in TS.linked_keys(rec, k) if x not in keys + follow]
                if TS.is_relative(TS.source(rec, k)[1]):
                    follow += mates
                else:
                    keys += mates
        if QMessageBox.question(self, tr("Revenir à l'origine"),
                                tr("Remettre à leur position d'origine (heures des fichiers)") + " :\n"
                                + ", ".join(k.partition(":")[2] for k in keys) + " ?"
                                + (f"\n\n{tr('Sources liées, déplacées d’autant')} : "
                                   + ", ".join(k.partition(":")[2] for k in follow) if follow else ""),
                                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return
        if not self._confirm_group_move(keys + follow):
            return
        from ..scoring.follow import saved, scoring_follows
        before = TS.snapshot(rec)
        try:
            with scoring_follows(rec):
                for k in keys:
                    if follow:
                        TS.move_with_linked(rec, k, lambda k=k: TS.reset(rec, k))
                    else:
                        TS.reset(rec, k)
        except OSError as e:
            self._timing_failed(e)
            return
        self.ctx.sync.push_undo(rec, f"{tr('Position d’origine')} : " + ", ".join(k.partition(":")[2] for k in keys),
                                before, saved(rec))
        self._commit_timing(keys + follow, f"{tr('Position d’origine')} : " + ", ".join(k.partition(":")[2] for k in keys))

    def _maybe_save_scoring(self) -> bool:
        if self.ctx.rec is None or not self.ctx.scoring.dirty():
            return True
        r = QMessageBox.question(self, tr("Scorage modifié"), tr("Enregistrer les modifications du scorage ?"),
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Cancel:
            return False
        if r == QMessageBox.Save:
            return self.save_scoring()
        return True

    # ------------------------------------------------------------------ événements
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            p = u.toLocalFile()
            if p.lower().endswith((".exp", ".edf")):
                self.open_file(p)
                break

    def closeEvent(self, e):
        if not getattr(self, "_closing_for_new", False):     # (Fermer : déjà demandé et mémorisé)
            if not self._maybe_save_scoring():
                e.ignore()
                return
            self.save_view()
        self.ctx.close()
        super().closeEvent(e)
