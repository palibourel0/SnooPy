"""Fenêtre principale : signaux au centre, toutes les briques en panneaux dockables /
détachables / redimensionnables ; affichage mémorisé par fichier."""
from __future__ import annotations

import base64
import os

from PySide6.QtCore import QByteArray, QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QComboBox, QDockWidget, QFileDialog, QLabel, QMainWindow, QMenu,
                               QMessageBox, QProgressBar, QToolBar)

from ..io import open_recording
from . import panels
from .context import AppContext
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

SHORTCUTS = """Molette : défiler · Ctrl+molette : zoom temporel · Maj+molette : amplitude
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
        self.setWindowTitle(f"PySleep {__version__}")
        self.resize(1500, 900)
        self.setDockNestingEnabled(True)
        self.setDockOptions(QMainWindow.AnimatedDocks | QMainWindow.AllowNestedDocks
                            | QMainWindow.AllowTabbedDocks | QMainWindow.GroupedDragging)
        self.setAcceptDrops(True)
        self.settings = QSettings("PySleep", "PySleep")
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
        self.nav.videoRemoveRequested.connect(self.remove_video)
        self.ctx.sync.dialogRequested.connect(self.open_sync)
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
        m.addAction(self._act(tr("Importer (Phynitty : .bin + .cfg)…"), self.import_dialog, "Ctrl+I"))
        m.addAction(self._act(tr("Ajouter des fichiers .bin à un .exp…"), self.append_bins_dialog))
        m.addAction(self._act(tr("Vidéos (ajouter / retirer)…"), self.add_videos_dialog))
        m.addAction(self._act(tr("Convertir d'anciens EXP (v1)…"), self.convert_dialog))
        file_plugins = self.plugins.fill_menu(m, self.Menu.FILE_IMPORT, separator=False)
        m.aboutToShow.connect(lambda: (self.close_act.setEnabled(self.ctx.rec is not None),
                                       self.plugins.refresh(file_plugins)))
        self.recent_menu = m.addMenu(tr("Récents"))
        self._fill_recent()
        m.addAction(self._act(tr("Informations sur l'enregistrement…"), self.recording_info, "Ctrl+Shift+I"))
        m.addSeparator()
        m.addAction(self._act(tr("Enregistrer l'affichage"), self.save_view, "Ctrl+Shift+S"))
        lm = m.addMenu(tr("Layout (montage)"))
        lm.addAction(self._act(tr("Enregistrer le layout sous…"), self.save_layout, "Ctrl+Shift+L"))
        lm.addAction(self._act(tr("Charger un layout…"), self.load_layout_dialog, "Ctrl+L"))
        self.recent_layouts = lm.addMenu(tr("Layouts récents"))
        self._fill_recent_layouts()
        m.addSeparator()
        m.addAction(self._act(tr("Options…"), self.open_settings, "Ctrl+,"))
        m.addSeparator()
        m.addAction(self._act(tr("Quitter"), self.close, "Ctrl+Q"))

        # --- View
        v = mb.addMenu(tr("Vue"))
        for d in self.docks.values():
            v.addAction(d.toggleViewAction())
        pm = v.addMenu(tr("Position des panneaux"))
        pm.aboutToShow.connect(lambda: (pm.clear(), [self.fill_position_menu(pm.addMenu(d.windowTitle()), d)
                                                      for d in self.docks.values()]))
        self.ws_menu = v.addMenu(tr("Espaces de travail"))
        self.ws_menu.aboutToShow.connect(self._fill_workspaces)
        nm = v.addMenu(tr("Navigateur"))
        nm.aboutToShow.connect(lambda: (nm.clear(), nm.addAction(tr("Ajouter une ligne…"), self.nav.add_row),
                                        nm.addSeparator(), self.nav.fill_options_menu(nm), nm.addSeparator(),
                                        nm.addAction(tr("Options du navigateur…"),
                                                     lambda: self.open_settings("navigator"))))
        v.addSeparator()
        v.addAction(self.clip_act)
        tm = v.addMenu(tr("Affichage du temps"))
        tm.aboutToShow.connect(lambda: self._time_menu(tm))
        v.addAction(self._act(tr("Échelle automatique (Alt+A)"), self.trace.autoscale_all))
        v.addAction(self._act(tr("Afficher toutes les voies"), self._show_all_lanes))
        if self.settings.value("opengl", False, type=bool):
            self._toggle_gl(True)

        # --- Signaux / Scoring : remplis à l'ouverture (sélection courante)
        self.m_sig = mb.addMenu(tr("Signaux"))
        self.m_sig.aboutToShow.connect(self._fill_sig_menu)
        self.m_score = mb.addMenu(tr("Scorage"))
        self.m_score.aboutToShow.connect(self._fill_score_menu)
        self.m_analysis = an = mb.addMenu(tr("Analyse"))
        an.aboutToShow.connect(self._fill_analysis_menu)
        # --- GPS : traces de position (CSV) et carte
        self.m_gps = mb.addMenu("GPS")
        self.m_gps.aboutToShow.connect(self._fill_gps_menu)
        # --- Outils : un outil par entrée (génération de vidéos, … à venir), juste avant Help
        self.m_tools = mb.addMenu(tr("Outils"))
        self.m_tools.aboutToShow.connect(self._fill_tools_menu)

        # --- Help
        h = mb.addMenu(tr("Aide"))
        h.addAction(tr("Manuel d'utilisation (PDF)…"), self._show_manual)
        h.addAction(self._act(tr("Raccourcis clavier"), self._show_shortcuts, "F1"))
        h.addSeparator()
        h.addAction(tr("À propos de PySleep…"), self._show_about)
        self.plugins.install_shortcuts(self)

        self._act("", self._rename_selected, "F2")
        self._act("", lambda: self.ctx.scoring.undo(), "Ctrl+Z")
        self._act("", self.track_manager, "Ctrl+T")
        self._act("", self.event_list, "Ctrl+E")
        self._act("", self.quantification, "F6")
        self._act("", self.save_scoring, "Ctrl+S")
        self._act("", lambda: self.ctx.scoring.epoch_view(), "Alt+E")
        self._act("", lambda: self.ctx.scoring.cancel_pending() or self.ctx.set_selected([]), "Escape")
        self._act("", lambda: self.ctx.set_selected(self.ctx.visible_lanes()), "Ctrl+A")

    def _fill_sig_menu(self):
        """Menu « Signaux » : traitements des voies sélectionnées (prétraitement, spectral,
        combinaisons) et groupes d'affichage."""
        from .filterbank import FilterChainDialog
        m = self.m_sig
        m.clear()
        sel = list(self.ctx.selected)
        if not sel:
            m.addAction(tr("(sélectionner des voies : clic / Ctrl+clic)")).setEnabled(False)
        m.addSection(tr("Prétraitement"))
        a = m.addAction(tr("Chaîne de prétraitement…"), lambda: FilterChainDialog(self.ctx, sel, self).exec())
        a.setEnabled(bool(sel))                  # (la banque de prétraitements est dans cette fenêtre)
        m.addSection(tr("Spectral"))
        a = m.addAction(tr("Puissance / amplitude de bande…"), lambda: proc.band_power(self.ctx, sel, self))
        a.setEnabled(bool(sel))
        a = m.addAction(tr("Toutes les bandes (aires empilées)"), lambda: proc.all_bands(self.ctx, sel))
        a.setEnabled(bool(sel))
        a = m.addAction(tr("Spectrogramme…"), lambda: proc.add_tf(self.ctx, sel, self))
        a.setEnabled(bool(sel))
        a = m.addAction(tr("Fréquence instantanée…"), lambda: proc.instant_frequency(self.ctx, sel, self))
        a.setEnabled(bool(sel))
        m.addAction(tr("Power spectrum"), self.show_spectrum)
        m.addAction(tr("Définition des bandes de fréquence…"), lambda: proc.BandsDialog(self).exec())
        if len(sel) >= 2:
            m.addSection(tr("Combiner"))
            proc.fill_combine_menu(m, self.ctx, sel)
        if self.plugins.actions_for(self.Menu.SIGNALS):
            m.addSection(tr("Plugins"))
            self.plugins.fill_menu(m, self.Menu.SIGNALS, separator=False)
        m.addSection(tr("Groupes d'affichage"))
        fill_group_menu(m, self.ctx, sel, self)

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
        a = m.addAction(tr("Liste des événements…") + "\tCtrl+E", lambda: show_event_list(sc, self))
        a.setEnabled(any(t.kind in ("Event", "Marker") for t in sc.tracks))
        im = m.addMenu(tr("Importer"))
        im.setEnabled(self.ctx.rec is not None)
        im.addAction(tr("Hypnogramme (.exp)…"), lambda: sc.import_hypnogram(self))
        im.addAction(tr("Événements (.mat)…"), lambda: sc.import_events(self))
        im.addAction(tr("Pistes PySleep (hypnogrammes, événements, marqueurs)…"),
                     lambda: sc.import_track_files(self))
        im.addAction(tr("Projet BORIS (.boris)…"), lambda: self._import_boris())
        im.addAction(tr("Événements BORIS (.csv)…"), lambda: __import__("pysleep.gui.boriscsvdlg", fromlist=["x"])
                     .import_boris_csv_dialog(sc, self))
        im.addAction(tr("SleepWorks / NeuroWorks (hypnogramme .csv, événements .txt)…"),
                     lambda: __import__("pysleep.gui.sleepworksdlg", fromlist=["x"]).import_sleepworks_dialog(sc, self))
        self.plugins.fill_menu(im, self.Menu.TRACK_IMPORT, separator=False)
        em = m.addMenu(tr("Exporter"))
        em.setEnabled(bool(sc.tracks))
        em.addAction(tr("Exporter les pistes…"),
                     lambda: __import__("pysleep.gui.csvexportdlg", fromlist=["x"]).export_csv_dialog(self.ctx, self))
        self.plugins.fill_menu(em, self.Menu.TRACK_EXPORT, separator=False)
        # nouvelle piste, renommer, époque, propriétés, décalage, dupliquer, supprimer
        m.addAction(tr("Gestionnaire des pistes d'événements…") + "\tCtrl+T", lambda: TrackManager(sc, self).exec())
        a = m.addAction(tr("Définitions des événements…"), self.event_definitions)
        a.setEnabled(bool(sc.tracks))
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
        a = m.addAction(tr("Générer une vidéo…"), self.video_generation)
        a.setEnabled(self.ctx.rec is not None)
        a = m.addAction(tr("Détection d'artefacts…"), self.artefact_detection)
        a.setEnabled(self.ctx.rec is not None)
        m.addAction(tr("Scorage automatique…"), self.auto_scoring)
        m.addAction(tr("Détection des micro-éveils…"), self.micro_arousals)
        m.addAction(tr("Calibration IMU…"),
                    lambda: __import__("pysleep.gui.imucalibdlg", fromlist=["x"]).calibration_dialog(self.ctx, self))
        m.addSeparator()
        a = m.addAction(tr("Synchronisation vidéo ↔ signaux…"), self.open_sync)
        a.setEnabled(bool(self.ctx.rec is not None and self.ctx.rec.videos))
        self.plugins.fill_menu(m, self.Menu.TOOLS)
        m.addSeparator()
        m.addAction(tr("Plugins…"), self.plugin_manager)

    def _fill_analysis_menu(self):
        m = self.m_analysis
        m.clear()
        m.addAction(tr("Quantification des états…") + "\tF6", self.quantification)
        m.addAction(tr("Spectres par état…"), self.state_spectra)
        self.plugins.fill_menu(m, self.Menu.ANALYSIS)

    def plugin_manager(self):
        """Outils ▸ Plugins : liste, activation, erreurs, dossier des plugins."""
        from .pluginmanager import PluginDialog
        PluginDialog(self.plugins, self).exec()

    def _fill_gps_menu(self):
        m = self.m_gps
        m.clear()
        rec = self.ctx.rec
        a = m.addAction(tr("Importer une trace GPS (CSV)…"), self.import_gps)
        a.setEnabled(rec is not None)
        tracks = getattr(rec, "gps", []) if rec is not None else []
        if tracks:
            m.addSeparator()
            tz_lab = {"local": tr("heure locale"), "UTC": "UTC +0 h"}
            for g in tracks:
                sm = m.addMenu(g.name)
                sm.addAction(f"{tr('Heure du fichier…')}  ({tz_lab.get(g.tz, 'UTC ' + g.tz + ' h')})",
                             lambda g=g: self._edit_gps_time(g))
                sm.addAction(tr("Retirer…"), lambda g=g: self._remove_gps(g))

    def import_gps(self):
        from .gpsdlg import import_gps
        g = import_gps(self.ctx, self)
        if g is not None:
            self.nav._draw()
            d = self.docks.get("GpsPanel")
            if d is not None:
                d.widget().refresh_tracks(select=g)
                d.show()
                d.raise_()

    def _edit_gps_time(self, g):
        from .gpsdlg import edit_gps_time
        if edit_gps_time(self.ctx, g, self):
            self.nav._draw()
            d = self.docks.get("GpsPanel")
            if d is not None:
                d.widget().refresh_tracks(select=g)

    def _remove_gps(self, g):
        rec = self.ctx.rec
        if rec is None or g not in rec.gps:
            return
        if QMessageBox.question(self, "GPS", f"{tr('Retirer la trace')} « {g.name} » ?\n"
                                f"{tr('Le fichier reste sur le disque.')}") != QMessageBox.Yes:
            return
        rec.gps.remove(g)
        rec._tracks_meta_changed = True
        self.nav._draw()
        d = self.docks.get("GpsPanel")
        if d is not None:
            d.widget().refresh_tracks()

    def artefact_detection(self):
        if self.ctx.rec is None:
            return
        from .artefactdlg import ArtefactDialog
        ArtefactDialog(self.ctx, self).exec()

    def show_spectrum(self):
        """Signals ▸ Spectral ▸ Power spectrum : affiche le panneau (voie sélectionnée)."""
        d = self.docks.get("SpectrumPanel")
        if d is not None:
            d.show()
            d.raise_()

    def auto_scoring(self):
        """Outils ▸ Scorage automatique (fenêtre non modale ; réutilisée tant qu'elle existe)."""
        try:
            import sklearn  # noqa: F401
        except ImportError:
            QMessageBox.warning(self, tr("Scorage automatique"),
                                tr("Le module scikit-learn est nécessaire (environnement à mettre à jour)."))
            return
        from .autoscoredlg import AutoScoreDialog
        d = getattr(self, "_autoscore", None)
        if d is None or not d.isVisible():
            d = self._autoscore = AutoScoreDialog(self.ctx, self)
        d.show()
        d.raise_()

    def micro_arousals(self):
        """Outils ▸ Détection des micro-éveils (fenêtre non modale)."""
        try:
            import sklearn  # noqa: F401
        except ImportError:
            QMessageBox.warning(self, tr("Détection des micro-éveils"),
                                tr("Le module scikit-learn est nécessaire (environnement à mettre à jour)."))
            return
        from .microarousaldlg import MicroArousalDialog
        d = getattr(self, "_microarousal", None)
        if d is None or not d.isVisible():
            d = self._microarousal = MicroArousalDialog(self.ctx, self)
        d.show()
        d.raise_()

    def video_generation(self):
        if self.ctx.rec is None:
            return
        from .videogendlg import VideoGenDialog
        VideoGenDialog(self.ctx, self).exec()

    def quantification(self):
        from .quantif import QuantWindow
        self._quant = QuantWindow(self.ctx, self)
        self._quant.show()
        self._quant.raise_()

    def state_spectra(self):
        """Analyse ▸ Spectres par état (fenêtre non modale, une par enregistrement ouvert)."""
        if self.ctx.rec is None:
            return
        if not any(t.kind == "Epoch" for t in self.ctx.rec.tracks):
            QMessageBox.information(self, tr("Spectres par état"), tr("Il faut un hypnogramme (piste d'époques)."))
            return
        from .statespectrumdlg import StateSpectrumDialog
        d = getattr(self, "_statespec", None)
        if d is None or d.rec is not self.ctx.rec:
            d = self._statespec = StateSpectrumDialog(self.ctx, self)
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
        """← / → : avance d'une époque (piste d'époques active), curseur compris.
        Sans piste d'époques : une fenêtre, comme Ctrl+← / →."""
        from ..scoring.tracks import EpochTrack
        c = self.ctx
        if c.rec is None:
            return
        tr_ = c.scoring.active_epoch() or next((t for t in c.rec.tracks if isinstance(t, EpochTrack)), None)
        if tr_ is None:
            self.trace.scroll(n)
            return
        e = tr_.epoch * n
        cur = c.cursor if c.t0 <= c.cursor < c.t1 else c.t0 + 1e-6
        a, _b = tr_.epoch_bounds(cur)
        c.set_view(c.t0 + e, c.t1 + e)
        c.set_cursor(a + e + tr_.epoch / 2)            # milieu de l'époque (image vidéo affichée)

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
        return {"pysleep_layout": 1, "lanes": lanes_to_json(self.ctx.lanes),
                "groups": [g.to_json() for g in self.ctx.groups], "clip": self.trace.clip,
                "video": self._video_settings()}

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
        p, _ = QFileDialog.getSaveFileName(self, tr("Enregistrer le layout sous…"), d, "PySleep layout (*.pslayout)")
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
        p, _ = QFileDialog.getOpenFileName(self, tr("Charger un layout…"), d, "PySleep layout (*.pslayout)")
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
        self.trace.invalidate()
        self.ctx.channelsChanged.emit()
        self.ctx.selectionChanged.emit()
        self.settings.setValue("layout_dir", os.path.dirname(p))
        self._add_recent_layout(p)
        self.statusBar().showMessage(f"{tr('Layout chargé')} : {os.path.basename(p)}", 4000)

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
    def import_dialog(self):
        from .importdlg import ImportDialog
        d = ImportDialog(self)
        ok = d.exec()
        if getattr(d, "want_append", False):             # « Ajouter à un .exp existant… »
            self.append_bins_dialog(bin_dir=d.folder.text().strip())
            return
        if ok and d.result_path:
            self.statusBar().showMessage(f"{tr('Importé')} : {d.result_path}", 5000)
            if d.open_after.isChecked():
                self.open_file(d.result_path)

    def append_bins_dialog(self, bin_dir=""):
        """Fichier ▸ Ajouter des fichiers .bin à un .exp (celui ouvert par défaut). L'enregistrement
        ouvert est d'abord enregistré (scorage, vue), puis rouvert avec les nouveaux fichiers."""
        from .appendbindlg import AppendBinDialog
        rec = self.ctx.rec
        cur = rec.path if rec is not None and rec.meta.get("format", "").startswith("exp") else ""
        d = AppendBinDialog(cur, bin_dir, self)
        is_open = lambda: bool(cur) and os.path.normcase(os.path.abspath(d.exp.text().strip())) \
            == os.path.normcase(os.path.abspath(cur))                                    # noqa: E731
        d.before_apply = lambda: (not is_open()) or (self._maybe_save_scoring() and (self.save_view() or True))
        if not d.exec() or d.result is None:
            return
        _rec, bak, n_h = d.result
        path = d.plan.exp_path
        msg = f"{len(d.plan.items)} {tr('fichier(s) .bin ajouté(s)')}"
        if n_h:
            msg += f" ; {n_h} {tr('fichier(s) d’hypnogramme ajouté(s)')}"
        if is_open():
            for t in rec.tracks:                       # déjà enregistré : rien à redemander
                t.dirty = False
            rec._tracks_meta_changed = False
            self.open_file(path, save_current=False)
        elif QMessageBox.question(self, tr("Ajouter au .exp"), f"{msg}\n\n{tr('Ouvrir cet enregistrement ?')}") \
                == QMessageBox.Yes:
            self.open_file(path)
        self.statusBar().showMessage(f"{msg} — {tr('copie de l’ancien .exp')} : {os.path.basename(bak)}", 8000)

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
            msg.append(f"{tr('Déjà au format PySleep')} : " + ", ".join(skipped))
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
                                                     "être converti au format PySleep (l'original n'est pas "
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
        self.ctx.open(rec, lanes, factory)
        self._restore_missing_groups()
        self.ctx.channelsChanged.emit()
        names = {t.name for t in rec.tracks}
        self.ctx.scoring.locked = {n for n in sess.get("locked_tracks", []) if n in names}   # cadenas
        self.ctx.scoring.styles = {n: v for n, v in (sess.get("track_display") or {}).items()
                                   if n in names and v in ("shade", "band", "both")}     # hypnogrammes, marqueurs
        self.ctx.scoring.lockChanged.emit()
        self.ctx.set_cursor(float(sess.get("cursor", t0)))
        self.nav.hidden_tracks = set(sess.get("nav_hidden_tracks", []))
        self.nav.heights = {k: int(v) for k, v in (sess.get("nav_heights") or {}).items()}
        self.ctx.trace_hidden_tracks = set(sess.get("trace_hidden_tracks", []))
        self.ctx.tracksChanged.emit()
        self.nav.set_rows(sess.get("nav_rows", []))
        self.ctx.sync.load(sess.get("sync_pairs", []))
        self._video_settings(sess.get("video", {}))
        if sess.get("state"):
            self.restoreState(QByteArray(base64.b64decode(sess["state"])))
            QTimer.singleShot(0, self.nav.apply_height)
        if sess.get("geometry"):
            self.restoreGeometry(QByteArray(base64.b64decode(sess["geometry"])))
        QTimer.singleShot(0, self._check_layout)
        self._set_time_mode(sess.get("time_mode") or ("hms" if sess.get("relative") else "clock"))
        from .. import __version__
        self.setWindowTitle(f"PySleep {__version__} — {os.path.basename(path)}")
        n = len(rec.channels)
        info = (f"{os.path.basename(path)} · {rec.meta.get('format', '')} · "
                f"{len(rec.groups)} {tr('groupe(s)')}, {n} {tr('voies')} · {fmt_duration(round(rec.duration))}")
        if rec.start:
            info += f" · {tr('début')} {rec.start:%d/%m/%Y %H:%M:%S}"
        self.lbl_file.setText(info)
        self._update_progress()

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
                "locked_tracks": sorted(self.ctx.scoring.locked),
                "track_display": dict(self.ctx.scoring.styles),
                "sync_pairs": self.ctx.sync.to_json(),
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

    def _toggle_gl(self, on):
        try:
            self.trace.useOpenGL(bool(on))
        except Exception as e:      # noqa: BLE001
            QMessageBox.warning(self, "OpenGL", f"{tr('OpenGL indisponible')} : {e}")
            on = False
        self.settings.setValue("opengl", bool(on))

    def _import_boris(self):
        from .borisdlg import import_boris_dialog
        import_boris_dialog(self.ctx.scoring, self)

    def open_settings(self, tab=None):
        dlg = SettingsDialog(self, tab if isinstance(tab, str) else None)
        if dlg.exec():
            lang_changed = dlg.save()
            self._toggle_gl(self.settings.value("opengl", False, type=bool))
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
        return super().eventFilter(obj, ev)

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
                                                "Ctrl+S pour l'enregistrer une fois au format PySleep"), 10000)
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
                        self, tr("Enregistrer au format PySleep (.exp)"), converted_path(rec.path), "EXP (*.exp)")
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
                                       "l'enregistrement au format PySleep (Ctrl+S)."))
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

    def apply_time_shift(self, target, one, value):
        """Recale un groupe d'acquisition ou une caméra (ou un de ses fichiers) ; value=None :
        retour à la position d'origine. Les heures d'origine restent dans le .exp."""
        if not self._sync_writable():
            return
        from ..io.exp import VideoGroup, reset_time_shifts, save_exp, set_time_shift
        from .navigator import fmt_shift
        rec = self.ctx.rec
        video = isinstance(target, VideoGroup)
        if not video and self.ctx.scoring.dirty():
            r = QMessageBox.question(self, tr("Recalage"),
                                     tr("Le recalage d'un groupe d'acquisition enregistre aussi le scorage "
                                        "(les pistes suivent le groupe de référence). Continuer ?"),
                                     QMessageBox.Yes | QMessageBox.Cancel)
            if r != QMessageBox.Yes:
                self.nav._draw()
                return
        if value is None:
            delta = reset_time_shifts(rec, target)
        else:
            delta = set_time_shift(rec, target, value, one)
        if abs(delta) < 1e-9:
            return
        what = target.name + (f" ({os.path.basename(one.path)})" if one is not None else "")
        msg = f"{what} : {tr('recalé de')} {fmt_shift(delta)}" if value is not None else \
            f"{what} : {tr('position d origine')}"
        if video:
            save_exp(rec, save_tracks=False)
            d = self.docks.get("VideoPanel")
            if d is not None:
                d.widget()._on_open(rec)                 # décodeurs reconstruits avec les nouvelles positions
            self.nav._draw()
            self.ctx.cursorMoved.emit(self.ctx.cursor)
        else:
            try:
                save_exp(rec)                            # pistes du groupe de référence décalées avec lui
            except OSError as e:
                QMessageBox.critical(self, tr("Recalage"), str(e))
                return
            self.save_view()
            self.open_file(rec.path, save_current=False)  # fichiers replacés au chargement
        self.statusBar().showMessage(msg, 8000)

    def add_videos_dialog(self):
        """Fichier ▸ Ajouter des vidéos… (enregistrement déjà ouvert, .exp au format PySleep)."""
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

    def open_sync(self):
        """Signals ▸ Synchronisation (non modale : on continue à marquer pendant qu'elle est ouverte)."""
        if self.ctx.rec is None:
            return
        from .sync import SyncDialog
        if getattr(self, "_sync_dlg", None) is None:
            self._sync_dlg = SyncDialog(self.ctx, self.apply_sync, self)
        self._sync_dlg.show()
        self._sync_dlg.raise_()

    def apply_sync(self, actions):
        """Applique un plan de la fenêtre Synchronisation (recalages enregistrés dans le .exp,
        heures d'origine gardées ; « Revenir à la position d'origine » dans le navigateur)."""
        if not self._sync_writable():
            return
        from ..io.exp import calibrate_video_file, save_exp, set_time_shift
        rec = self.ctx.rec
        logger = [a for a in actions if a[0] == "logger"]
        if logger:
            if self.ctx.scoring.dirty() and QMessageBox.question(
                    self, tr("Recalage"),
                    tr("Le recalage d'un groupe d'acquisition enregistre aussi le scorage "
                       "(les pistes suivent le groupe de référence). Continuer ?"),
                    QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
                return
            d = logger[0][3]
            for g in rec.groups:                    # le logger : tous ses groupes bougent ensemble
                set_time_shift(rec, g, g.shift + d)
            try:
                save_exp(rec)
            except OSError as e:
                QMessageBox.critical(self, tr("Recalage"), str(e))
                return
            self.save_view()
            self.open_file(rec.path, save_current=False)
            self.statusBar().showMessage(f"{tr('Signaux recalés de')} {d:+.3f} s", 10000)
            return
        msgs = []
        for kind, cam, f, shift, scale in actions:
            if kind == "file":
                calibrate_video_file(rec, cam, f, shift, scale)
                msgs.append(os.path.basename(f.path))
            else:
                set_time_shift(rec, cam, shift)
                msgs.append(cam.name)
        save_exp(rec, save_tracks=False)
        d = self.docks.get("VideoPanel")
        if d is not None:
            d.widget()._on_open(rec)
        self.nav._draw()
        self.ctx.sync.changed.emit()
        self.ctx.cursorMoved.emit(self.ctx.cursor)
        self.save_view()                             # paires mémorisées
        self.statusBar().showMessage(f"{tr('Recalé')} : " + ", ".join(msgs), 10000)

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
