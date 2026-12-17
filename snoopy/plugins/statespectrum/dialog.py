"""Analyse ▸ Spectres par état : power spectrum moyen (ou médian) par état de l'hypnogramme,
par voie (voies de la liste des canaux : brutes, prétraitées, différentielles…), avec ou
sans les fenêtres d'artefact (types choisis) et de transition. Trois vues : états par voie,
voies par état, puissance par bande (bar graph). Export CSV au format long (R, Python, Excel).
"""
from __future__ import annotations

import math
import os
import threading

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QSettings, Qt, QThread, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QListWidget,
                               QListWidgetItem, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSplitter,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .compute import compute, to_csv
from snoopy.scoring.tracks import EpochTrack, EventTrack
from snoopy.gui.i18n import tr
from snoopy.gui.theme import css, ink

VIEWS = (("spectra", "Spectres"), ("bands", "Puissance par bande (barres)"))
BY = (("channel", "voie (courbes = états)"), ("state", "état (courbes = voies)"))
DASHES = [Qt.SolidLine, Qt.DashLine, Qt.DotLine, Qt.DashDotLine, Qt.DashDotDotLine]
STATS = (("mean", "Moyenne"), ("median", "Médiane"))
ERRORS = (("sem", "± SEM"), ("sd", "± écart-type"), ("none", "sans"))
YSCALES = (("lin", "Linéaire"), ("log", "Log"), ("db", "dB"), ("pct", "% de la puissance totale"))
LANE_COLORS = ["#7aa2f7", "#f7768e", "#9ece6a", "#e0af68", "#bb9af7", "#2ac3de", "#ff9e64", "#c0caf5"]


class _Worker(QThread):
    progress = Signal(float)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, kw):
        super().__init__()
        self.kw, self.cancel = kw, threading.Event()

    def run(self):
        try:
            r = compute(**self.kw, progress=self.progress.emit, cancel=self.cancel)
            self.done.emit(r)
        except Exception as e:      # noqa: BLE001
            import traceback
            self.failed.emit(f"{e}\n{traceback.format_exc()}")


def _fit_rows(w, min_rows=3, max_rows=6):
    """Hauteur d'une liste : au moins min(n, max_rows) lignes visibles (le panneau de gauche
    défile au lieu d'écraser la liste à une ligne), au plus max_rows lignes."""
    row = w.sizeHintForRow(0) if w.count() else 0
    row = max(row, w.fontMetrics().height() + 6)
    n = max(min_rows, min(max_rows, w.count()))
    frame = 2 * w.frameWidth() + 4
    w.setMinimumHeight(row * n + frame)
    w.setMaximumHeight(row * max(n, max_rows) + frame)
    w.setTextElideMode(Qt.ElideMiddle)                 # noms longs abrégés (nom complet en infobulle)
    w.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    for i in range(w.count()):
        it = w.item(i)
        if not it.toolTip():
            it.setToolTip(it.text())


def _checklist(items, checked=lambda _d: True):
    w = QListWidget()
    for label, data in items:
        it = QListWidgetItem(label)
        it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
        it.setCheckState(Qt.Checked if checked(data) else Qt.Unchecked)
        it.setData(Qt.UserRole, data)
        w.addItem(it)
    _fit_rows(w)
    return w


def _checked(w):
    return [w.item(i).data(Qt.UserRole) for i in range(w.count()) if w.item(i).checkState() == Qt.Checked]


class StateSpectrumDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx, self.rec = ctx, ctx.rec
        self.res, self.worker = None, None
        self.st = QSettings("SnooPy", "SnooPy")
        self.setWindowTitle(tr("Spectres par état"))
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)

        # ------------------------------------------------------------ réglages
        self.hyp = QComboBox()
        self.epochs = [t for t in self.rec.tracks if isinstance(t, EpochTrack)]
        for t in self.epochs:
            self.hyp.addItem(t.name, t)
        act = ctx.scoring.active
        if act in self.epochs:
            self.hyp.setCurrentIndex(self.epochs.index(act))
        self.states = QListWidget()
        self.hyp.currentIndexChanged.connect(lambda *_: self._fill_states())

        self.lanes = [l for l in ctx.lanes if len(l.traces) == 1 and l.mode != "tf"]
        self.chans = _checklist([(l.name + ("  ƒ" if l.traces[0].spec.get("op") != "ch" else ""), l) for l in self.lanes],
                                lambda l: l in ctx.selected or (not ctx.selected and l.visible))
        self.chans.setToolTip(tr("Voies de la liste des canaux, telles qu'affichées (prétraitements, voies "
                                 "différentielles / calculées compris)"))

        self.window = QDoubleSpinBox(decimals=1, minimum=0.5, maximum=600, singleStep=1, suffix=" s",
                                     value=float(self.st.value("statespec/window", 5.0)))
        self.window.setToolTip(tr("Durée d'une fenêtre d'analyse (un spectre par fenêtre), placée à l'intérieur "
                                  "d'un épisode"))
        self.trans = QDoubleSpinBox(decimals=1, minimum=0, maximum=600, singleStep=5, suffix=" s",
                                    value=float(self.st.value("statespec/transition", 0.0)))
        self.trans.setSpecialValueText(tr("non (garder)"))
        self.trans.setToolTip(tr("Retirer les fenêtres à moins de ce délai d'un changement d'état"))
        self.art = QComboBox()
        self.art.addItem(tr("Aucune (ne rien exclure)"), None)
        for t in self.rec.tracks:
            if isinstance(t, EventTrack):
                self.art.addItem(t.name, t)
        i = next((k for k in range(self.art.count()) if self.art.itemData(k) is not None
                  and "artef" in self.art.itemText(k).lower()), 0)
        self.art.setCurrentIndex(i)
        self.art_types = QListWidget()
        self.art.currentIndexChanged.connect(lambda *_: self._fill_art_types())

        from snoopy.gui.livedlg import TFParamsEdit
        p0 = self.st.value("statespec/params", None)
        import json
        try:
            p0 = json.loads(p0) if p0 else {"method": "welch", "fmin": 0.5, "fmax": 30.0, "welch_sub": 2.0}
        except ValueError:
            p0 = None
        self.tfp = TFParamsEdit(p0, context="psd")
        self.tfp.form.setRowVisible(self.tfp.w["win"], False)       # la fenêtre = la fenêtre d'analyse
        self.tfp.method.currentIndexChanged.connect(
            lambda *_: self.tfp.form.setRowVisible(self.tfp.w["win"], False))
        from snoopy.gui.process import get_bands
        self.bands = _checklist([(f"{n}  {a:g}–{b:g} Hz", (n, a, b)) for n, a, b in get_bands()])

        self.b_run = QPushButton(tr("Calculer"))
        self.b_run.setDefault(True)
        self.b_run.clicked.connect(self._run)
        self.b_stop = QPushButton(tr("Arrêter"))
        self.b_stop.setEnabled(False)
        self.b_stop.clicked.connect(self._stop)
        self.prog = QProgressBar()
        self.prog.setRange(0, 1000)
        self.prog.setTextVisible(False)
        self.prog.setMaximumHeight(8)

        left = QWidget()
        lf = QVBoxLayout(left)
        g1 = QGroupBox(tr("Piste d'états et liste d'états"))
        f1 = QFormLayout(g1)
        f1.addRow(tr("Piste d'états"), self.hyp)
        f1.addRow(tr("États"), self.states)
        g2 = QGroupBox(tr("Voies"))
        QVBoxLayout(g2).addWidget(self.chans)
        g3 = QGroupBox(tr("Fenêtres"))
        f3 = QFormLayout(g3)
        f3.addRow(tr("Fenêtre d'analyse"), self.window)
        f3.addRow(tr("Retirer les transitions"), self.trans)
        f3.addRow(tr("Artefacts (piste)"), self.art)
        f3.addRow(tr("Types d'artefact exclus"), self.art_types)
        # --- limites de l'analyse : période et heures de la journée
        from PySide6.QtCore import QDateTime, QTime
        from PySide6.QtWidgets import QDateTimeEdit, QTimeEdit
        g0 = QGroupBox(tr("Période analysée"))
        f0 = QFormLayout(g0)
        self.all_time = QCheckBox(tr("Tout l'enregistrement"), checked=True)
        a = self.rec.start
        b = a + __import__("datetime").timedelta(seconds=self.rec.duration)

        def dte(dt):
            w = QDateTimeEdit(QDateTime(dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second))
            w.setDisplayFormat("dd/MM/yyyy HH:mm:ss")
            w.setCalendarPopup(True)
            return w
        self.t_from, self.t_to = dte(a), dte(b)
        self.use_daily = QCheckBox(tr("Seulement certaines heures de la journée"))
        self.use_daily.setToolTip(tr("Ex. 20:00 → 08:00 : la nuit (la plage peut passer minuit)"))
        self.h_from, self.h_to = QTimeEdit(QTime(20, 0)), QTimeEdit(QTime(8, 0))
        for w_ in (self.h_from, self.h_to):
            w_.setDisplayFormat("HH:mm")
        hh = QHBoxLayout()
        hh.addWidget(self.h_from)
        hh.addWidget(QLabel("→"))
        hh.addWidget(self.h_to)
        f0.addRow(self.all_time)
        f0.addRow(tr("Du"), self.t_from)
        f0.addRow(tr("Au"), self.t_to)
        f0.addRow(self.use_daily)
        f0.addRow(tr("Heures"), hh)

        def lim_vis():
            for w_ in (self.t_from, self.t_to):
                w_.setEnabled(not self.all_time.isChecked())
            for w_ in (self.h_from, self.h_to):
                w_.setEnabled(self.use_daily.isChecked())
        self.all_time.toggled.connect(lambda *_: lim_vis())
        self.use_daily.toggled.connect(lambda *_: lim_vis())
        lim_vis()
        g4 = QGroupBox(tr("Paramètres spectraux"))
        QVBoxLayout(g4).addWidget(self.tfp)
        g5 = QGroupBox(tr("Bandes (Signals > Définition des bandes de fréquence)"))
        QVBoxLayout(g5).addWidget(self.bands)
        for g in (g1, g2, g0, g3, g4, g5):
            lf.addWidget(g)
        # pistes / voies ajoutées, renommées ou retirées (ex. nouvelle détection d'artefacts) :
        # les listes suivent, la sélection est gardée
        self._stale = False
        ctx.tracksChanged.connect(self._lists_changed)
        ctx.channelsChanged.connect(self._lists_changed)
        run = QHBoxLayout()
        run.addWidget(self.b_run, 1)
        run.addWidget(self.b_stop)
        lf.addLayout(run)
        lf.addWidget(self.prog)
        lf.addStretch()
        scroll = QScrollArea()
        scroll.setWidget(left)
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(340)

        # ------------------------------------------------------------ résultats
        self.view = QComboBox()                      # quoi : spectres / puissance par bande
        for k, lbl in VIEWS:
            self.view.addItem(tr(lbl), k)
        self.by = QComboBox()                        # un graphe par voie / par état
        for k, lbl in BY:
            self.by.addItem(tr(lbl), k)
        self.by.currentIndexChanged.connect(lambda *_: self._draw())
        self.stat = QComboBox()
        for k, lbl in STATS:
            self.stat.addItem(tr(lbl), k)
        self.err = QComboBox()
        for k, lbl in ERRORS:
            self.err.addItem(tr(lbl), k)
        self.yscale = QComboBox()
        for k, lbl in YSCALES:
            self.yscale.addItem(tr(lbl), k)
        self.yscale.setCurrentIndex(1)
        self.logx = QCheckBox(tr("Fréquence en log"))
        for w in (self.view, self.stat, self.err, self.yscale):
            w.currentIndexChanged.connect(lambda *_: self._draw())
        self.logx.toggled.connect(lambda *_: self._draw())
        self.b_csv = QPushButton(tr("Exporter (Excel)…"))
        self.b_csv.setEnabled(False)
        self.b_csv.clicked.connect(self._export)
        self.b_save = QPushButton(tr("Enregistrer l'analyse…"))
        self.b_save.setEnabled(False)
        self.b_save.setToolTip(tr("Réglages + résultats dans un fichier .psspec (à rouvrir sans recalculer)"))
        self.b_save.clicked.connect(self._save)
        b_open = QPushButton(tr("Ouvrir une analyse…"))
        b_open.clicked.connect(self._open)
        bar = QHBoxLayout()
        for lbl, w in ((tr("Afficher"), self.view), (tr("Un graphe par"), self.by), (tr("Statistique"), self.stat),
                       ("", self.err), (tr("Échelle"), self.yscale)):
            if lbl:
                bar.addWidget(QLabel(lbl))
            bar.addWidget(w)
        bar.addWidget(self.logx)
        bar.addStretch()
        for w in (b_open, self.b_save, self.b_csv):
            bar.addWidget(w)
        # légende commune, cliquable : voies et états affichés
        self.leg = QWidget()
        self.leg_lay = QVBoxLayout(self.leg)
        self.leg_lay.setContentsMargins(0, 0, 0, 0)
        self.leg_lay.setSpacing(2)
        self.shown_ch, self.shown_st = set(), set()
        self.glw = pg.GraphicsLayoutWidget()
        self.msg = QLabel(tr("Choisissez les réglages puis « Calculer »."))
        self.msg.setStyleSheet(css("color:#7f88b5;"))
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels([tr("Voie"), tr("État"), tr("Fenêtres"), tr("Transition"),
                                              tr("Artefact"), tr("Trou"), tr("Retenues"), tr("Durée retenue")])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        rs = QSplitter(Qt.Vertical)
        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addLayout(bar)
        tl.addWidget(self.msg)
        tl.addWidget(self.leg)
        tl.addWidget(self.glw, 1)
        rs.addWidget(top)
        rs.addWidget(self.table)
        rs.setSizes([600, 160])

        sp = QSplitter(Qt.Horizontal)
        sp.addWidget(scroll)
        sp.addWidget(rs)
        sp.setSizes([360, 1000])
        lay = QVBoxLayout(self)
        lay.addWidget(sp)
        self.resize(1400, 860)
        self._fill_states()
        self._fill_art_types()

    # ------------------------------------------------------------------ listes à jour
    def _lists_changed(self, *_):
        if self.ctx.rec is not self.rec:
            return
        if self.isVisible():
            self._refresh_lists()
        else:
            self._stale = True

    def showEvent(self, ev):
        super().showEvent(ev)
        if self._stale:
            self._refresh_lists()

    def _refresh_lists(self):
        """Hypnogrammes, pistes d'artefacts et voies actuels ; ce qui était choisi le reste."""
        self._stale = False
        # hypnogrammes
        cur = self.hyp.currentData()
        st_codes = [d[0] for d in _checked(self.states)]
        self.epochs = [t for t in self.rec.tracks if isinstance(t, EpochTrack)]
        self.hyp.blockSignals(True)
        self.hyp.clear()
        for t in self.epochs:
            self.hyp.addItem(t.name, t)
        if cur in self.epochs:
            self.hyp.setCurrentIndex(self.epochs.index(cur))
        self.hyp.blockSignals(False)
        self._fill_states()
        if cur in self.epochs:
            for i in range(self.states.count()):
                it = self.states.item(i)
                it.setCheckState(Qt.Checked if it.data(Qt.UserRole)[0] in st_codes else Qt.Unchecked)
        # pistes d'artefacts
        cur_art = self.art.currentData()
        types = _checked(self.art_types)
        evs = [t for t in self.rec.tracks if isinstance(t, EventTrack)]
        new = [t for t in evs if t not in [self.art.itemData(i) for i in range(self.art.count())]]
        self.art.blockSignals(True)
        self.art.clear()
        self.art.addItem(tr("Aucune (ne rien exclure)"), None)
        for t in evs:
            self.art.addItem(t.name, t)
        if cur_art in evs:
            self.art.setCurrentIndex(evs.index(cur_art) + 1)
        elif new:                                   # nouvelle piste (ex. détection refaite) : proposée
            self.art.setCurrentIndex(evs.index(new[-1]) + 1)
        self.art.blockSignals(False)
        self._fill_art_types()
        if self.art.currentData() is cur_art and cur_art is not None:
            for i in range(self.art_types.count()):
                it = self.art_types.item(i)
                it.setCheckState(Qt.Checked if it.data(Qt.UserRole) in types else Qt.Unchecked)
        # voies (celles de la liste des canaux)
        checked = {l.name for l in _checked(self.chans)}
        self.lanes = [l for l in self.ctx.lanes if len(l.traces) == 1 and l.mode != "tf"]
        self.chans.clear()
        for l in self.lanes:
            it = QListWidgetItem(l.name + ("  ƒ" if l.traces[0].spec.get("op") != "ch" else ""))
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if l.name in checked else Qt.Unchecked)
            it.setData(Qt.UserRole, l)
            self.chans.addItem(it)

    def _limits(self):
        """(t_range en s relatifs à l'enregistrement | None, heures (s depuis minuit) | None)."""
        t_range = None
        if not self.all_time.isChecked():
            def rel(w):
                q = w.dateTime()
                d, t = q.date(), q.time()
                import datetime as _dt
                dt = _dt.datetime(d.year(), d.month(), d.day(), t.hour(), t.minute(), t.second(),
                                  tzinfo=self.rec.start.tzinfo)
                return (dt - self.rec.start).total_seconds()
            t_range = (rel(self.t_from), rel(self.t_to))
        daily = None
        if self.use_daily.isChecked():
            daily = tuple(w.time().hour() * 3600 + w.time().minute() * 60 for w in (self.h_from, self.h_to))
        return t_range, daily

    # ------------------------------------------------------------------ réglages
    def _fill_states(self):
        self.states.clear()
        h = self.hyp.currentData()
        if h is None:
            return
        used = set(np.unique(h.values).tolist()) if len(h.values) else set()
        for s in h.states:
            if s.code == h.default and s.label.upper() in ("ND", ""):
                continue
            it = QListWidgetItem(f"{s.label}  ({s.code})")
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if s.code in used else Qt.Unchecked)
            it.setData(Qt.UserRole, (s.code, s.label, s.color))
            it.setForeground(pg.mkColor(s.color))
            self.states.addItem(it)
        _fit_rows(self.states)

    def _fill_art_types(self):
        self.art_types.clear()
        t = self.art.currentData()
        self.art_types.setEnabled(t is not None)
        _fit_rows(self.art_types, min_rows=1 if t is None else 3)
        if t is None:
            return
        used = {e.code for e in t.events}
        for s in t.states:
            it = QListWidgetItem(f"{s.label}  ({sum(1 for e in t.events if e.code == s.code)})")
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if s.code in used else Qt.Unchecked)
            it.setData(Qt.UserRole, s.code)
            self.art_types.addItem(it)
        _fit_rows(self.art_types)

    def _run(self):
        hyp = self.hyp.currentData()
        states = _checked(self.states)
        lanes = _checked(self.chans)
        if hyp is None or not states or not lanes:
            QMessageBox.information(self, self.windowTitle(),
                                    tr("Choisissez une piste d'états, au moins un état et au moins une voie."))
            return
        from snoopy.gui.scoring import base_channel_names
        chans = [(l.name, l.traces[0].channel, sorted(base_channel_names(l.traces[0].channel)) or [l.name],
                  l.unit) for l in lanes]
        self._lane_colors = {l.name: l.color for l in lanes}
        art = self.art.currentData()
        p = self.tfp.values()
        import json
        self.st.setValue("statespec/window", self.window.value())
        self.st.setValue("statespec/transition", self.trans.value())
        self.st.setValue("statespec/params", json.dumps(p))
        t_range, daily = self._limits()
        if t_range is not None and t_range[1] <= t_range[0]:
            QMessageBox.information(self, self.windowTitle(), tr("La fin de la période doit être après le début."))
            return
        kw = dict(channels=chans, hyp=hyp, duration=self.rec.duration, states=states, window=self.window.value(),
                  transition=self.trans.value(), artefacts=art, params=p, bands=_checked(self.bands),
                  artefact_codes=set(_checked(self.art_types)) if art is not None else None,
                  t_range=t_range, daily=daily, rec_start=self.rec.start)
        self.worker = _Worker(kw)
        self.worker.progress.connect(lambda f: self.prog.setValue(int(f * 1000)))
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.b_run.setEnabled(False)
        self.b_stop.setEnabled(True)
        self.prog.setValue(0)
        self.msg.setText(tr("Calcul en cours…"))
        self.worker.start()

    def _stop(self):
        if self.worker is not None:
            self.worker.cancel.set()

    def _finish(self):
        self.b_run.setEnabled(True)
        self.b_stop.setEnabled(False)

    def _failed(self, txt):
        self._finish()
        self.msg.setText(tr("Erreur") + " : " + txt.splitlines()[0])
        print(txt)

    def _done(self, res):
        self._finish()
        if res is None:
            self.msg.setText(tr("Calcul arrêté."))
            return
        self._show_result(res)

    def _show_result(self, res):
        self.res = res
        self.b_csv.setEnabled(True)
        self.b_save.setEnabled(True)
        n = sum(st.n for st in res.psd.values())
        p = res.params
        self.msg.setText(f"{n} {tr('fenêtres analysées')} · {tr('fenêtres de')} {p.get('window', 0):g} s · "
                         f"{p.get('method', '')} · {p.get('fmin', 0):g}–{p.get('fmax', 0):g} Hz")
        self.shown_ch = set(res.channels)
        self.shown_st = {c for c, _l, _col in res.states}
        self._build_legend()
        self._fill_table()
        self._draw()

    def closeEvent(self, ev):
        self._stop()
        if self.worker is not None:
            self.worker.wait(3000)
        super().closeEvent(ev)

    # ------------------------------------------------------------------ légende commune (cliquable)
    def _states_with_data(self):
        res = self.res
        return [s for s in res.states if any(res.n(ch, s[0]) for ch in res.channels)]

    def _ch_style(self, k):
        return DASHES[k % len(DASHES)]

    def _ch_shade(self, color, k):
        """Couleur de l'état, plus claire / plus foncée selon la voie (vue par état)."""
        c = pg.mkColor(color)
        return c.lighter(100 + 35 * (k % 3)) if k % 2 == 0 else c.darker(100 + 30 * (k % 3))

    def _build_legend(self):
        from PySide6.QtGui import QIcon, QPainter, QPen, QPixmap
        while self.leg_lay.count():
            it = self.leg_lay.takeAt(0)
            w = it.widget() or it.layout()
            if it.widget():
                it.widget().deleteLater()
            elif w is not None:
                while w.count():
                    c = w.takeAt(0)
                    if c.widget():
                        c.widget().deleteLater()
        res = self.res

        def icon(color, style=Qt.SolidLine):
            pm = QPixmap(28, 12)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            pen = QPen(pg.mkColor(color), 3)
            pen.setStyle(style)
            p.setPen(pen)
            p.drawLine(1, 6, 27, 6)
            p.end()
            return QIcon(pm)

        def row(title, items, shown, key):
            h = QHBoxLayout()
            h.setSpacing(10)
            lab = QLabel(f"<b>{title}</b>")
            lab.setMinimumWidth(60)
            h.addWidget(lab)
            for data, text, ic in items:
                cb = QCheckBox(text)
                cb.setIcon(ic)
                cb.setChecked(data in shown)
                cb.setToolTip(tr("Cliquer : afficher / masquer"))
                cb.toggled.connect(lambda on, d=data, s=shown: (s.add(d) if on else s.discard(d), self._draw()))
                h.addWidget(cb)
            h.addStretch()
            self.leg_lay.addLayout(h)
        sts = self._states_with_data()
        row(tr("États"), [(c, l, icon(col)) for c, l, col in sts], self.shown_st, "st")
        row(tr("Voies"), [(ch, ch, icon(ink("#c0caf5"), self._ch_style(k))) for k, ch in enumerate(res.channels)],
            self.shown_ch, "ch")

    # ------------------------------------------------------------------ résultats
    def _fill_table(self):
        res = self.res
        lab = {c: l for c, l, _ in res.states}
        rows = sorted(res.counts.items(), key=lambda kv: (res.channels.index(kv[0][0])
                                                          if kv[0][0] in res.channels else 0, kv[0][1]))
        self.table.setRowCount(len(rows))
        w = res.params.get("window", 0) or 0
        for r, ((ch, c), d) in enumerate(rows):
            vals = (ch, lab.get(c, c), d["total"], d["transition"], d["artefact"], d["gap"], d["kept"],
                    f"{d['kept'] * w / 60:.1f} min")
            for k, v in enumerate(vals):
                it = QTableWidgetItem(str(v))
                if k >= 2:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(r, k, it)

    def _factor(self, ch):
        """Unité affichée : V -> µV²."""
        u = self.res.units.get(ch, "")
        from snoopy.gui.display import parse_unit
        canon, _, _, inh = parse_unit(u)
        if canon == "V":                                  # V, mV, v… -> µV²
            return (inh / 1e-6) ** 2, "µV²"
        return (1.0, f"{u}²" if u else "")

    def _series(self, ch, code, which="psd"):
        """(valeur centrale, erreur) selon statistique / échelle, ou None."""
        res = self.res
        st = (res.psd if which == "psd" else res.band).get((ch, code))
        if st is None or st.n == 0:
            return None
        k, _u = self._factor(ch)
        y = (st.median() if self.stat.currentData() == "median" else st.mean()) * k
        e = {"sem": st.sem(), "sd": st.sd()}.get(self.err.currentData())
        e = None if e is None else e * k
        if self.yscale.currentData() == "pct":
            # % de la puissance totale (entre f min et f max) de cet état sur cette voie
            df = float(np.median(np.diff(res.freqs))) if len(res.freqs) > 1 else 1.0
            ref = (res.psd[(ch, code)].mean() * k).sum() * df if which == "band" else np.nansum(y) * df
            y = 100 * y / ref if ref > 0 else y * np.nan
            e = None if e is None else 100 * e / ref
        return y, e

    def _ylabel(self, ch, which):
        _k, u = self._factor(ch)
        ys = self.yscale.currentData()
        if ys == "pct":
            return "%"
        base = f"{u}/Hz" if which == "psd" else u
        return f"dB ({base})" if ys == "db" else base

    @staticmethod
    def _cols(n):
        return max(1, int(math.ceil(math.sqrt(n))))

    def _panels(self):
        """(graphes, courbes) selon « Un graphe par » : [(clé, titre)], [(voie, état, couleur, style)]."""
        res = self.res
        sts = [s for s in self._states_with_data() if s[0] in self.shown_st]
        chs = [ch for ch in res.channels if ch in self.shown_ch]
        kidx = {ch: k for k, ch in enumerate(res.channels)}
        if self.by.currentData() == "channel":
            panels = [(ch, ch) for ch in chs]

            def series(pk):
                return [(pk, c, col, Qt.SolidLine, lab) for c, lab, col in sts]
        else:
            panels = [(c, lab) for c, lab, _col in sts]
            colors = {c: col for c, _l, col in sts}

            def series(pk):
                return [(ch, pk, self._ch_shade(colors[pk], kidx[ch]), self._ch_style(kidx[ch]), ch) for ch in chs]
        return panels, series

    def _draw(self):
        self.glw.clear()
        if self.res is None:
            return
        if self.view.currentData() == "bands":
            self._draw_bands()
            return
        res = self.res
        panels, series = self._panels()
        cols = self._cols(len(panels))
        ys = self.yscale.currentData()
        first = None
        for i, (pk, title) in enumerate(panels):
            p = self.glw.addPlot(row=i // cols, col=i % cols, title=title)
            p.showGrid(x=True, y=True, alpha=0.15)
            p.setLogMode(x=self.logx.isChecked(), y=ys == "log")
            p.setLabel("bottom", tr("Fréquences (Hz)"))
            unit_ch = pk if self.by.currentData() == "channel" else next(iter(self.shown_ch), res.channels[0])
            p.setLabel("left", self._ylabel(unit_ch, "psd"))
            for ch, code, col, style, _lab in series(pk):
                s = self._series(ch, code)
                if s is None:
                    continue
                y, e = s
                f = res.freqs
                if ys == "db":
                    if e is not None:
                        e = (10 * np.log10(np.maximum(y - e, y * 1e-3)), 10 * np.log10(y + e))
                    y = 10 * np.log10(np.maximum(y, 1e-300))
                elif e is not None:
                    e = (np.maximum(y - e, y * 1e-3) if ys == "log" else y - e, y + e)
                if e is not None:                       # SEM / écart-type : bande ombrée sous la courbe
                    # bornes avec un stylo TRANSPARENT (pen=None : pyqtgraph ne remplit pas la courbe
                    # interne et la bande reste vide)
                    nopen = pg.mkPen((0, 0, 0, 0))
                    c1 = p.plot(f, e[0], pen=nopen)
                    c2 = p.plot(f, e[1], pen=nopen)
                    qc = pg.mkColor(col)
                    qc.setAlpha(70)
                    fill = pg.FillBetweenItem(c1, c2, brush=pg.mkBrush(qc))
                    fill.setZValue(-5)
                    p.addItem(fill)
                pen = pg.mkPen(col, width=2)
                pen.setStyle(style)
                p.plot(f, y, pen=pen)
            if first is None:
                first = p
            else:
                p.setXLink(first)

    def _draw_bands(self):
        res = self.res
        if not res.bands:
            self.glw.addLabel(tr("Aucune bande choisie : cochez des bandes puis recalculez."))
            return
        panels, series = self._panels()
        cols = self._cols(len(panels))
        ys = self.yscale.currentData()
        logy = ys in ("log", "db")
        nb = len(res.bands)

        def conv(v):
            v = np.maximum(v, 1e-300)
            return 10 * np.log10(v) if ys == "db" else np.log10(v)
        for i, (pk, title) in enumerate(panels):
            p = self.glw.addPlot(row=i // cols, col=i % cols, title=title)
            p.showGrid(y=True, alpha=0.15)
            p.getAxis("bottom").setTicks([[(b, res.bands[b][0]) for b in range(nb)]])
            ser = series(pk)
            wbar = 0.8 / max(1, len(ser))
            data = []
            for k, (ch, code, col, _style, _lab) in enumerate(ser):
                s = self._series(ch, code, "band")
                if s is None:
                    continue
                y, e = s
                x = np.arange(nb) - 0.4 + wbar * (k + 0.5)
                if logy:
                    yv = conv(y)
                    top = None if e is None else conv(y + e) - yv
                    # pas de moustache basse quand valeur − erreur ≤ 0 (impossible en log)
                    bot = None if e is None else np.where(y - e > 0, yv - conv(np.where(y - e > 0, y - e, y)), 0.0)
                else:
                    yv, top, bot = y, e, e
                data.append((x, yv, top, bot, col))
            if not data:
                continue
            if logy:                                     # même base pour toutes les barres du graphe
                allv = np.concatenate([d[1] for d in data])
                allv = allv[np.isfinite(allv)]
                y0 = (float(allv.min()) if allv.size else 0.0) - (3.0 if ys == "db" else 0.3)
            else:
                y0 = 0.0
            for x, yv, top, bot, col in data:
                p.addItem(pg.BarGraphItem(x=x, height=yv - y0, y0=y0, width=wbar, brush=col,
                                          pen=pg.mkPen(ink("#1a1b26"))))
                if top is not None:
                    p.addItem(pg.ErrorBarItem(x=x, y=yv, top=top, bottom=bot, beam=wbar * 0.5,
                                              pen=pg.mkPen(ink("#c0caf5"))))
            unit_ch = pk if self.by.currentData() == "channel" else next(iter(self.shown_ch), res.channels[0])
            yl = self._ylabel(unit_ch, "band")
            p.setLabel("left", ("log10 " + yl) if ys == "log" else yl)

    # ------------------------------------------------------------------ réglages <-> fichier
    def _settings(self):
        hyp = self.hyp.currentData()
        art = self.art.currentData()
        return {"recording": os.path.basename(self.rec.path), "hypnogram": hyp.name if hyp else "",
                "states": [s[0] for s in _checked(self.states)], "channels": [l.name for l in _checked(self.chans)],
                "window": self.window.value(), "transition": self.trans.value(),
                "artefacts": art.name if art is not None else "",
                "artefact_types": _checked(self.art_types) if art is not None else [],
                "params": self.tfp.values(), "bands": [list(b) for b in _checked(self.bands)],
                "all_time": self.all_time.isChecked(),
                "from": self.t_from.dateTime().toString("yyyy-MM-ddTHH:mm:ss"),
                "to": self.t_to.dateTime().toString("yyyy-MM-ddTHH:mm:ss"),
                "daily": self.use_daily.isChecked(),
                "hours": [self.h_from.time().toString("HH:mm"), self.h_to.time().toString("HH:mm")]}

    def _apply_settings(self, s):
        def check(w, keep):
            for i in range(w.count()):
                w.item(i).setCheckState(Qt.Checked if keep(w.item(i).data(Qt.UserRole)) else Qt.Unchecked)
        i = self.hyp.findText(s.get("hypnogram", ""))
        if i >= 0:
            self.hyp.setCurrentIndex(i)
        check(self.states, lambda d: d[0] in s.get("states", []))
        check(self.chans, lambda l: l.name in s.get("channels", []))
        self.window.setValue(float(s.get("window", 5.0)))
        self.trans.setValue(float(s.get("transition", 0.0)))
        i = self.art.findText(s.get("artefacts", "")) if s.get("artefacts") else 0
        self.art.setCurrentIndex(max(0, i))
        check(self.art_types, lambda c: c in s.get("artefact_types", []))
        p = s.get("params") or {}
        if p.get("method"):
            self.tfp.method.setCurrentIndex(max(0, self.tfp.method.findData(p["method"])))
        for k, sp in self.tfp.w.items():
            if k in p:
                sp.setValue(p[k])
        bands = [tuple(b) for b in s.get("bands", [])]
        check(self.bands, lambda b: tuple(b) in bands)
        from PySide6.QtCore import QDateTime, QTime
        self.all_time.setChecked(bool(s.get("all_time", True)))
        for w_, k in ((self.t_from, "from"), (self.t_to, "to")):
            q = QDateTime.fromString(s.get(k, ""), "yyyy-MM-ddTHH:mm:ss")
            if q.isValid():
                w_.setDateTime(q)
        self.use_daily.setChecked(bool(s.get("daily", False)))
        for w_, v in zip((self.h_from, self.h_to), s.get("hours", [])):
            q = QTime.fromString(v, "HH:mm")
            if q.isValid():
                w_.setTime(q)

    def _save(self):
        if self.res is None:
            return
        from .compute import save
        d = os.path.dirname(os.path.abspath(self.rec.path))
        stem = os.path.splitext(os.path.basename(self.rec.path))[0] + "_state_spectra"
        p, _ = QFileDialog.getSaveFileName(self, tr("Enregistrer l'analyse…"), os.path.join(d, stem + ".psspec"),
                                           "SnooPy (*.psspec)")
        if not p:
            return
        if not p.lower().endswith(".psspec"):
            p += ".psspec"
        save(self.res, p, self._settings())
        self.msg.setText(f"{tr('Analyse enregistrée')} : {p}")

    def _open(self):
        from .compute import load
        d = os.path.dirname(os.path.abspath(self.rec.path))
        p, _ = QFileDialog.getOpenFileName(self, tr("Ouvrir une analyse…"), d, "SnooPy (*.psspec)")
        if not p:
            return
        try:
            res, s = load(p)
        except Exception as e:      # noqa: BLE001
            QMessageBox.critical(self, self.windowTitle(), f"{p}\n\n{e}")
            return
        self._apply_settings(s)
        self._show_result(res)
        if s.get("recording") and s["recording"] != os.path.basename(self.rec.path):
            self.msg.setText(self.msg.text() + f"  ·  {tr('analyse de')} {s['recording']}")

    # ------------------------------------------------------------------ export
    def _export(self):
        if self.res is None:
            return
        from .compute import to_xlsx
        d = os.path.dirname(os.path.abspath(self.rec.path))
        stem = os.path.splitext(os.path.basename(self.rec.path))[0] + "_state_spectra"
        p, _ = QFileDialog.getSaveFileName(self, tr("Exporter (Excel)…"), os.path.join(d, stem + ".xlsx"),
                                           "Excel (*.xlsx)")
        if not p:
            return
        if not p.lower().endswith(".xlsx"):
            p += ".xlsx"
        try:
            to_xlsx(self.res, p, self._settings())
        except OSError as e:
            QMessageBox.critical(self, self.windowTitle(), f"{p}\n\n{e}")
            return
        self.msg.setText(f"{tr('Exporté')} : {p}")
