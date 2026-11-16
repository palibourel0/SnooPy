"""Fenêtre « Quantification du sommeil » (Analysis → States quantification…).

Réglages à gauche (sujets / groupes, regroupement des états, lumière,
tranches, période, épisodes, latences), graphiques à droite :
  Paramètres         : violon par catégorie (un point par sujet) pour n'importe quel paramètre
  Durée des épisodes : violon de toutes les durées d'épisodes, points bruts, échelle log
  Dynamique          : paramètre par tranche au fil de l'enregistrement (moyenne ± SEM par groupe)
  Circadien          : profil 24 h (heure d'horloge ou ZT) + ajustement cosinor
  Transitions        : matrice de transitions (probabilités par époque)
  Hypnogrammes       : un hypnogramme par sujet (catégories)
  Tableau            : une ligne par sujet (export « large »)
Export : tables « tidy » CSV (+ table large et réglages JSON) pour R / Python / SPSS.
"""
from __future__ import annotations

import os

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QSettings, Qt, QTime
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QHeaderView, QLabel, QMainWindow, QMessageBox, QPushButton,
                               QScrollArea, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QTimeEdit,
                               QVBoxLayout, QWidget)

from ..analysis.sleepstats import PARAMS, SCOPE_PARAMS, QuantSettings, analyse, default_settings, export
from ..scoring.tracks import EpochTrack
from . import quantplots as QP
from .i18n import tr
from .theme import css, ink

BIN_CHOICES = [(900, "15 min"), (1800, "30 min"), (3600, "1 h"), (7200, "2 h"), (3 * 3600, "3 h"),
               (6 * 3600, "6 h"), (12 * 3600, "12 h")]
GROUP_COLORS = ["#7aa2f7", "#f7768e", "#9ece6a", "#e0af68", "#bb9af7", "#2ac3de"]


def load_with_tracks(path):
    """Ouvre un enregistrement avec ses pistes (EXP : dans le fichier ; EDF : session)."""
    from ..io import open_recording
    rec = open_recording(path)
    if not rec.meta.get("format", "").startswith("exp"):
        from ..scoring.tracks import track_from_json
        from .session import load_session
        for tj in load_session(path).get("tracks", []):
            try:
                rec.tracks.append(track_from_json(tj, rec.start))
            except Exception:       # noqa: BLE001
                pass
    return rec


def _plot(title=None):
    w = pg.PlotWidget()
    w.showGrid(x=True, y=True, alpha=0.15)
    w.addLegend(offset=(10, 10))
    if title:
        w.setTitle(title)
    return w


class QuantWindow(QMainWindow):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle(tr("Quantification des états"))
        self.resize(1500, 900)
        self.subjects = []           # dicts : rec, path, name, group, track_name
        self.res = None
        self.settings = None

        # ================= réglages (gauche)
        left = QWidget()
        L = QVBoxLayout(left)
        # --- sujets
        g1 = QGroupBox(tr("Sujets"))
        l1 = QVBoxLayout(g1)
        self.subj = QTableWidget(0, 4)
        self.subj.setHorizontalHeaderLabels([tr("Sujet"), tr("Groupe"), tr("Piste"), tr("Fichier")])
        self.subj.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.subj.verticalHeader().hide()
        self.subj.setMinimumHeight(110)
        h = QHBoxLayout()
        for label, fn in ((tr("+ enregistrement ouvert"), self.add_current), (tr("+ fichiers…"), self.add_files),
                          ("−", self.remove_subject)):
            b = QPushButton(label)
            b.clicked.connect(fn)
            h.addWidget(b)
        l1.addWidget(self.subj)
        l1.addLayout(h)
        # --- catégories
        g2 = QGroupBox(tr("États → catégories (vide = exclu)"))
        l2 = QVBoxLayout(g2)
        self.cat = QTableWidget(0, 2)
        self.cat.setHorizontalHeaderLabels([tr("État"), tr("Catégorie")])
        self.cat.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.cat.verticalHeader().hide()
        self.cat.setMinimumHeight(120)
        hint = QLabel(tr("Ex. AW et QW → « Wake » ; LV-SWS et HV-SWS → « NREM »"))
        hint.setStyleSheet(css("color:#565f89;"))
        hint.setWordWrap(True)
        l2.addWidget(self.cat)
        l2.addWidget(hint)
        # --- temps
        g3 = QGroupBox(tr("Temps"))
        f3 = QFormLayout(g3)
        self.on = QTimeEdit(QTime(7, 0))
        self.off = QTimeEdit(QTime(19, 0))
        for te in (self.on, self.off):
            te.setDisplayFormat("HH:mm")
        self.bin = QComboBox()
        for v, lbl in BIN_CHOICES:
            self.bin.addItem(lbl, v)
        self.bin.setCurrentIndex(2)
        self.restrict = QCheckBox(tr("Limiter la période"))
        self.pstart = QTimeEdit(QTime(19, 0))
        self.pstart.setDisplayFormat("HH:mm")
        self.phours = QDoubleSpinBox(decimals=1, minimum=0, maximum=24 * 30, value=24, suffix=" h")
        f3.addRow(tr("Allumage (ZT0)"), self.on)
        f3.addRow(tr("Extinction"), self.off)
        f3.addRow(tr("Tranches (dynamique)"), self.bin)
        f3.addRow(self.restrict)
        f3.addRow(tr("Début de période"), self.pstart)
        f3.addRow(tr("Durée de période"), self.phours)
        # --- épisodes
        g4 = QGroupBox(tr("Épisodes et latences"))
        f4 = QFormLayout(g4)
        self.minb = QDoubleSpinBox(decimals=0, minimum=0, maximum=3600, value=0, suffix=" s")
        self.shortb = QDoubleSpinBox(decimals=0, minimum=0, maximum=3600, value=60, suffix=" s")
        self.latref = QComboBox()
        for k, lbl in (("start", "début de période"), ("lights_off", "extinction de la lumière"),
                       ("lights_on", "allumage de la lumière")):
            self.latref.addItem(tr(lbl), k)
        self.latmin = QDoubleSpinBox(decimals=0, minimum=0, maximum=3600, value=60, suffix=" s")
        f4.addRow(tr("Durée minimale d'un épisode"), self.minb)
        f4.addRow(tr("Épisode « court » si ≤"), self.shortb)
        f4.addRow(tr("Latence depuis"), self.latref)
        f4.addRow(tr("Latence : 1er épisode ≥"), self.latmin)
        # --- actions
        self.b_run = QPushButton(tr("Calculer"))
        self.b_run.setStyleSheet("font-weight:bold; padding:6px;")
        self.b_run.clicked.connect(self.compute)
        self.b_exp = QPushButton(tr("Exporter (CSV pour R / Python / SPSS)…"))
        self.b_exp.clicked.connect(self.export_dialog)
        self.b_exp.setEnabled(False)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet(css("color:#7f88b5;"))
        for g in (g1, g2, g3, g4):
            L.addWidget(g)
        L.addWidget(self.b_run)
        L.addWidget(self.b_exp)
        L.addWidget(self.status)
        L.addStretch()
        scroll = QScrollArea()
        scroll.setWidget(left)
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(380)

        # ================= graphiques (droite)
        self.tabs = QTabWidget()
        self._build_tabs()
        split = QSplitter()
        split.addWidget(scroll)
        split.addWidget(self.tabs)
        split.setStretchFactor(1, 1)
        self.setCentralWidget(split)
        if ctx.rec is not None:
            self.add_current()

    # ------------------------------------------------------------------ sujets
    def _add(self, rec, path):
        eps = [t for t in rec.tracks if isinstance(t, EpochTrack)]
        if not eps:
            QMessageBox.warning(self, tr("Quantification des états"),
                                f"{os.path.basename(path)} : {tr('aucune piste d époques (hypnogramme)')}")
            return
        name = os.path.splitext(os.path.basename(path))[0]
        self.subjects.append({"rec": rec, "path": path})
        r = self.subj.rowCount()
        self.subj.insertRow(r)
        self.subj.setItem(r, 0, QTableWidgetItem(name))
        self.subj.setItem(r, 1, QTableWidgetItem(tr("groupe 1")))
        cb = QComboBox()
        for t in eps:
            cb.addItem(t.name, t)
        act = self.ctx.scoring.active if rec is self.ctx.rec else None
        if act in eps:
            cb.setCurrentIndex(eps.index(act))
        cb.currentIndexChanged.connect(self._fill_categories)
        self.subj.setCellWidget(r, 2, cb)
        it = QTableWidgetItem(os.path.basename(path))
        it.setToolTip(path)
        it.setFlags(it.flags() & ~Qt.ItemIsEditable)
        self.subj.setItem(r, 3, it)
        self._fill_categories()

    def add_current(self):
        if self.ctx.rec is not None and all(s["rec"] is not self.ctx.rec for s in self.subjects):
            self._add(self.ctx.rec, self.ctx.rec.path)

    def add_files(self):
        d = QSettings("PySleep", "PySleep").value("last_dir", "")
        ps, _ = QFileDialog.getOpenFileNames(self, tr("Ajouter des enregistrements"), d,
                                             "Recordings (*.exp *.edf)")
        for p in ps:
            try:
                self._add(load_with_tracks(p), p)
            except Exception as e:      # noqa: BLE001
                QMessageBox.warning(self, tr("Quantification des états"), f"{p}\n\n{e}")

    def remove_subject(self):
        r = self.subj.currentRow()
        if 0 <= r < len(self.subjects):
            self.subjects.pop(r)
            self.subj.removeRow(r)
            self._fill_categories()

    def tracks(self):
        out = []
        for r, s in enumerate(self.subjects):
            out.append((self.subj.item(r, 0).text().strip() or f"S{r + 1}",
                        self.subj.item(r, 1).text().strip() or "-", self.subj.cellWidget(r, 2).currentData()))
        return out

    def _fill_categories(self):
        prev = {self.cat.item(r, 0).text(): (self.cat.item(r, 1).text() if self.cat.item(r, 1) else "")
                for r in range(self.cat.rowCount())}
        tracks = [t for _n, _g, t in self.tracks()]
        s = default_settings(tracks)
        self.colors = s.colors
        self.cat.setRowCount(len(s.categories))
        for r, (lab, c) in enumerate(s.categories.items()):
            it = QTableWidgetItem(lab)
            it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            self.cat.setItem(r, 0, it)
            self.cat.setItem(r, 1, QTableWidgetItem(prev.get(lab, c or "")))

    def current_settings(self) -> QuantSettings:
        s = QuantSettings()
        for r in range(self.cat.rowCount()):
            lab = self.cat.item(r, 0).text()
            c = (self.cat.item(r, 1).text() if self.cat.item(r, 1) else "").strip()
            s.categories[lab] = c or None
            if c and c not in s.order:
                s.order.append(c)
                s.colors[c] = self.colors.get(lab, self.colors.get(c, "#c0caf5"))
        s.lights_on, s.lights_off = self.on.time().toString("HH:mm"), self.off.time().toString("HH:mm")
        s.bin_s = float(self.bin.currentData())
        if self.restrict.isChecked():
            s.period_start, s.period_hours = self.pstart.time().toString("HH:mm"), self.phours.value()
        s.min_bout_s, s.short_bout_s = self.minb.value(), self.shortb.value()
        s.latency_ref, s.latency_min_bout_s = self.latref.currentData(), self.latmin.value()
        return s

    # ------------------------------------------------------------------ calcul / export
    def compute(self):
        tr_ = self.tracks()
        if not tr_:
            self.status.setText(tr("Ajouter au moins un enregistrement scoré."))
            return
        self.settings = self.current_settings()
        if not self.settings.order:
            self.status.setText(tr("Aucune catégorie : renseigner la colonne « Catégorie »."))
            return
        try:
            self.res = analyse(tr_, self.settings)
        except Exception as e:      # noqa: BLE001
            QMessageBox.critical(self, tr("Quantification des états"), str(e))
            return
        self.b_exp.setEnabled(True)
        n_b = sum(1 for b in self.res.bouts)
        self.status.setText(f"{len(tr_)} {tr('sujet(s)')} · {len(self.res.groups())} {tr('groupe(s)')} · "
                            f"{n_b} {tr('épisodes')} · {len(self.settings.order)} {tr('catégories')}")
        self._refill_combos()
        self.redraw_all()

    def export_dialog(self):
        if self.res is None:
            return
        d = QFileDialog.getExistingDirectory(self, tr("Dossier d'export"),
                                             os.path.dirname(self.subjects[0]["path"]) if self.subjects else "")
        if not d:
            return
        files = export(self.res, d, "pysleep")
        QMessageBox.information(self, tr("Exporter"), tr("Fichiers écrits :") + "\n" +
                                "\n".join(os.path.basename(p) for p in files.values()) + "\n\n" +
                                tr("Format « tidy » : une observation par ligne (read.csv / readr / pandas)."))

    # ------------------------------------------------------------------ onglets
    def _build_tabs(self):
        def tab(name, controls):
            w = QWidget()
            v = QVBoxLayout(w)
            h = QHBoxLayout()
            for c in controls:
                h.addWidget(c)
            h.addStretch()
            v.addLayout(h)
            self.tabs.addTab(w, tr(name))
            return v

        # Paramètres (1 point par sujet)
        self.p_param, self.p_scope = QComboBox(), QComboBox()
        for k, (lbl, u) in {**PARAMS, **SCOPE_PARAMS}.items():
            self.p_param.addItem(f"{tr(lbl)} ({u})", k)
        for k, lbl in (("total", "Total"), ("light", "Phase claire"), ("dark", "Phase sombre")):
            self.p_scope.addItem(tr(lbl), k)
        v = tab("Paramètres", [QLabel(tr("Paramètre")), self.p_param, QLabel(tr("Période")), self.p_scope])
        self.pl_param = _plot()
        v.addWidget(self.pl_param)
        # Durées d'épisodes (points bruts)
        self.b_scope = QComboBox()
        for k, lbl in (("total", "Total"), ("light", "Phase claire"), ("dark", "Phase sombre")):
            self.b_scope.addItem(tr(lbl), k)
        self.b_log = QCheckBox(tr("Échelle log"), checked=True)
        self.b_counted = QCheckBox(tr("Seulement les épisodes ≥ durée minimale"), checked=True)
        v = tab("Durée des épisodes", [QLabel(tr("Période")), self.b_scope, self.b_log, self.b_counted])
        self.pl_bouts = _plot()
        v.addWidget(self.pl_bouts)
        # Dynamique
        self.d_param, self.d_cat, self.d_x = QComboBox(), QComboBox(), QComboBox()
        for k, (lbl, u) in {**PARAMS, **SCOPE_PARAMS}.items():
            if k != "latency_min":
                self.d_param.addItem(f"{tr(lbl)} ({u})", k)
        for k, lbl in (("hours_from_start", "heures depuis le début"), ("clock", "heure d'horloge"), ("zt", "ZT")):
            self.d_x.addItem(tr(lbl), k)
        self.d_subj = QCheckBox(tr("Courbes individuelles"), checked=False)
        v = tab("Dynamique", [QLabel(tr("Paramètre")), self.d_param, QLabel(tr("Catégorie")), self.d_cat,
                              QLabel(tr("Axe X")), self.d_x, self.d_subj])
        self.pl_dyn = _plot()
        v.addWidget(self.pl_dyn)
        # Circadien
        self.c_cat, self.c_x = QComboBox(), QComboBox()
        for k, lbl in (("zt", "ZT"), ("clock", "heure d'horloge")):
            self.c_x.addItem(tr(lbl), k)
        v = tab("Circadien", [QLabel(tr("Catégorie")), self.c_cat, QLabel(tr("Axe X")), self.c_x])
        self.pl_circ = _plot()
        self.t_cos = QTableWidget(0, 8)
        self.t_cos.setHorizontalHeaderLabels([tr("Sujet"), tr("Groupe"), tr("Catégorie"), "Mesor (%)",
                                              tr("Amplitude (%)"), tr("Acrophase (h)"), "R²", "p"])
        self.t_cos.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.t_cos.setMaximumHeight(180)
        v.addWidget(self.pl_circ, 1)
        v.addWidget(self.t_cos)
        # Transitions
        self.t_who = QComboBox()
        v = tab("Transitions", [QLabel(tr("Sujet / groupe")), self.t_who])
        self.pl_trans = pg.PlotWidget()
        self.pl_trans.setAspectLocked(True)
        v.addWidget(self.pl_trans)
        # Hypnogrammes
        v = tab("Hypnogrammes", [])
        self.hyp_area = pg.GraphicsLayoutWidget()
        v.addWidget(self.hyp_area)
        # Tableau
        v = tab("Tableau", [])
        self.table = QTableWidget()
        v.addWidget(self.table)

        for cb in (self.p_param, self.p_scope):
            cb.currentIndexChanged.connect(lambda *_: self.draw_params())
        for w in (self.b_scope,):
            w.currentIndexChanged.connect(lambda *_: self.draw_bouts())
        for w in (self.b_log, self.b_counted):
            w.toggled.connect(lambda *_: self.draw_bouts())
        for cb in (self.d_param, self.d_cat, self.d_x):
            cb.currentIndexChanged.connect(lambda *_: self.draw_dynamics())
        self.d_subj.toggled.connect(lambda *_: self.draw_dynamics())
        for cb in (self.c_cat, self.c_x):
            cb.currentIndexChanged.connect(lambda *_: self.draw_circadian())
        self.t_who.currentIndexChanged.connect(lambda *_: self.draw_transitions())

    def _refill_combos(self):
        cats = self.settings.order
        for cb, extra in ((self.d_cat, [tr("(toutes)")]), (self.c_cat, [])):
            cb.blockSignals(True)
            cur = cb.currentText()
            cb.clear()
            for c in extra + cats:
                cb.addItem(c)
            i = cb.findText(cur)
            cb.setCurrentIndex(i if i >= 0 else (1 if extra and cats else 0))   # 1re catégorie par défaut
            cb.blockSignals(False)
        self.t_who.blockSignals(True)
        self.t_who.clear()
        for g in self.res.groups():
            self.t_who.addItem(f"{tr('groupe')} : {g}", ("group", g))
        for sb in self.res.subjects:
            self.t_who.addItem(sb.name, ("subject", sb.name))
        self.t_who.blockSignals(False)

    def redraw_all(self):
        self.draw_params()
        self.draw_bouts()
        self.draw_dynamics()
        self.draw_circadian()
        self.draw_transitions()
        self.draw_hypnos()
        self.fill_table()

    # --- placement catégorie x groupe
    def _xpos(self, ci, gi, ng):
        w = 0.8 / ng
        return ci + (gi - (ng - 1) / 2) * w, w * 0.95

    def _cat_axis(self, plot):
        plot.getAxis("bottom").setTicks([[(i, c) for i, c in enumerate(self.settings.order)], []])
        plot.setXRange(-0.6, len(self.settings.order) - 0.4, padding=0)

    def _legend_groups(self, plot, groups):
        if len(groups) > 1:
            for gi, g in enumerate(groups):
                plot.plot([], [], pen=None, symbol=QP.GROUP_MARKERS[gi % 6], symbolBrush=GROUP_COLORS[gi % 6], name=g)

    def draw_params(self):
        p = self.pl_param
        p.clear()
        if self.res is None:
            return
        param, scope = self.p_param.currentData(), self.p_scope.currentData()
        groups = self.res.groups()
        lbl, unit = {**PARAMS, **SCOPE_PARAMS}[param]
        if param in SCOPE_PARAMS:
            cats = ["(all)"]
            p.getAxis("bottom").setTicks([[(0, tr("toutes catégories"))], []])
            p.setXRange(-0.6, 0.6)
        else:
            cats = self.settings.order
            self._cat_axis(p)
        for ci, c in enumerate(cats):
            for gi, g in enumerate(groups):
                rows = [r for r in self.res.summary if r["parameter"] == param and r["period"] == scope
                        and r["state"] == c and r["group"] == g]
                x, w = self._xpos(ci, gi, len(groups))
                col = self.settings.colors.get(c, GROUP_COLORS[gi % 6]) if len(groups) == 1 else GROUP_COLORS[gi % 6]
                QP.violin(p, x, [r["value"] for r in rows], col, width=w, marker=QP.GROUP_MARKERS[gi % 6],
                          point_size=9, tooltips=[f"{r['subject']} : {r['value']:.3g} {unit}" for r in rows])
        self._legend_groups(p, groups)
        p.setLabel("left", f"{tr(lbl)} ({unit})")
        p.setTitle(f"{tr(lbl)} — {self.p_scope.currentText()} · {tr('un point par sujet')}")

    def draw_bouts(self):
        p = self.pl_bouts
        p.clear()
        if self.res is None:
            return
        scope, log = self.b_scope.currentData(), self.b_log.isChecked()
        groups = self.res.groups()
        allv = []
        for ci, c in enumerate(self.settings.order):
            for gi, g in enumerate(groups):
                rows = [b for b in self.res.bouts if b["state"] == c and b["group"] == g
                        and (scope == "total" or b["phase"] == scope)
                        and (b["counted"] or not self.b_counted.isChecked())]
                vals = [b["duration_s"] for b in rows]
                allv += vals
                x, w = self._xpos(ci, gi, len(groups))
                col = self.settings.colors.get(c, "#c0caf5") if len(groups) == 1 else GROUP_COLORS[gi % 6]
                QP.violin(p, x, vals, col, width=w, log=log, marker=QP.GROUP_MARKERS[gi % 6], point_size=4,
                          tooltips=[f"{b['subject']} · {b['start']} · {b['duration_s']:g} s" for b in rows])
                if vals:
                    t = pg.TextItem(f"n={len(vals)}", color=ink("#7f88b5"), anchor=(0.5, 0))
                    t.setPos(x, np.log10(max(min(vals), 1e-3)) if log else min(vals))
                    p.addItem(t)
        self._cat_axis(p)
        self._legend_groups(p, groups)
        if log and allv:
            lv = np.log10([v for v in allv if v > 0])
            QP.log_ticks(p.getAxis("left"), lv.min(), lv.max())
            p.setLabel("left", tr("Durée des épisodes (échelle log)"))
        else:
            p.getAxis("left").setTicks(None)
            p.setLabel("left", tr("Durée des épisodes"), "s")
        p.setTitle(tr("Chaque point = un épisode"))

    def _bins_x(self, rows):
        mode = self.d_x.currentData()
        if mode == "zt":
            return np.array([r["zt"] for r in rows])
        if mode == "clock":
            return np.array([int(r["bin_start"][11:13]) + int(r["bin_start"][14:16]) / 60 for r in rows])
        return np.array([r["hours_from_start"] for r in rows])

    def draw_dynamics(self):
        p = self.pl_dyn
        p.clear()
        if self.res is None:
            return
        param = self.d_param.currentData()
        cat = self.d_cat.currentText()
        cats = self.settings.order if cat == tr("(toutes)") else [cat]
        if param in SCOPE_PARAMS:
            cats = ["(all)"]
        groups = self.res.groups()
        mode = self.d_x.currentData()
        half = self.settings.bin_s / 7200
        # fonds jour / nuit (d'après le 1er sujet)
        rows0 = [r for r in self.res.bins if r["subject"] == self.res.subjects[0].name and r["state"] == "(all)"
                 and r["parameter"] == "scored_min"]
        xs0 = self._bins_x(rows0)
        if mode == "hours_from_start":
            QP.shade_phases(p, [(x - half, x + half, r["light"]) for x, r in zip(xs0, rows0)])
        else:
            on, off = [int(t[:2]) + int(t[3:]) / 60 for t in (self.settings.lights_on, self.settings.lights_off)]
            if mode == "zt":
                QP.shade_phases(p, [(0, (off - on) % 24, True), ((off - on) % 24, 24, False)])
            else:
                QP.shade_phases(p, [(on, off, True), (off, 24, False), (0, on, False)] if on < off else
                                [(on, 24, True), (0, off, True), (off, on, False)])
        lbl, unit = {**PARAMS, **SCOPE_PARAMS}[param]
        for c in cats:
            for gi, g in enumerate(groups):
                subs = [sb.name for sb in self.res.subjects if sb.group == g]
                series = []
                for sname in subs:
                    rows = [r for r in self.res.bins if r["subject"] == sname and r["state"] == c and r["parameter"] == param]
                    x = self._bins_x(rows)
                    y = np.array([r["value"] for r in rows], float)
                    if mode != "hours_from_start":            # moyenne des jours par position horaire
                        ux = np.unique(np.round(x, 4))
                        y = np.array([np.nanmean(y[np.round(x, 4) == u]) for u in ux])
                        x = ux
                    series.append((x, y))
                    if self.d_subj.isChecked() and len(subs) > 1:
                        p.plot(x, y, pen=pg.mkPen(QP.QColor(self._ccol(c, gi, len(groups))).darker(140), width=1))
                if not series:
                    continue
                grid = np.unique(np.concatenate([s[0] for s in series]))
                Y = np.full((len(series), len(grid)), np.nan)
                for k, (x, y) in enumerate(series):
                    Y[k, np.searchsorted(grid, x)] = y
                name = c if len(groups) == 1 else f"{c} · {g}"
                QP.mean_sem_curve(p, grid, Y, self._ccol(c, gi, len(groups)), name=name)
        p.setLabel("left", f"{tr(lbl)} ({unit})")
        p.setLabel("bottom", self.d_x.currentText(), "h")
        p.setTitle(f"{tr(lbl)} {tr('par tranche de')} {self.bin.currentText()}" +
                   (f" · {tr('moyenne ± SEM par groupe')}" if any(sum(sb.group == g for sb in self.res.subjects) > 1
                                                                   for g in groups) else ""))

    def _ccol(self, c, gi, ng):
        return self.settings.colors.get(c, GROUP_COLORS[gi % 6]) if ng == 1 else GROUP_COLORS[gi % 6]

    def draw_circadian(self):
        p = self.pl_circ
        p.clear()
        if self.res is None:
            return
        c, mode = self.c_cat.currentText(), self.c_x.currentData()
        on, off = [int(t[:2]) + int(t[3:]) / 60 for t in (self.settings.lights_on, self.settings.lights_off)]
        if mode == "zt":
            QP.shade_phases(p, [(0, (off - on) % 24, True), ((off - on) % 24, 24, False)])
        else:
            QP.shade_phases(p, [(on, off, True), (off, 24, False), (0, on, False)] if on < off else
                            [(on, 24, True), (0, off, True), (off, on, False)])
        groups = self.res.groups()
        from ..analysis.sleepstats import cosinor
        for gi, g in enumerate(groups):
            subs = [sb.name for sb in self.res.subjects if sb.group == g]
            Y = np.full((len(subs), 24), np.nan)
            for k, sname in enumerate(subs):
                for r in self.res.circadian:
                    if r["subject"] == sname and r["state"] == c:
                        h = int(r["zt"]) if mode == "zt" else r["clock_hour"]
                        Y[k, h % 24] = r["pct"]
                col = self._ccol(c, gi, len(groups))
                if len(subs) > 1:
                    p.plot(np.arange(24) + 0.5, Y[k], pen=None, symbol=QP.GROUP_MARKERS[gi % 6], symbolSize=5,
                           symbolBrush=QP.QColor(col).darker(130))
            x = np.arange(24) + 0.5
            QP.mean_sem_curve(p, x, Y, self._ccol(c, gi, len(groups)), name=g if len(groups) > 1 else c)
            m = np.nanmean(Y, axis=0)
            cz = cosinor(x, m)
            if np.isfinite(cz["mesor"]):
                tt = np.linspace(0, 24, 200)
                fit = cz["mesor"] + cz["amplitude"] * np.cos(2 * np.pi * (tt - cz["acrophase_h"]) / 24)
                p.plot(tt, fit, pen=pg.mkPen(self._ccol(c, gi, len(groups)), width=1, style=Qt.DashLine))
        p.setXRange(0, 24, padding=0.01)
        p.getAxis("bottom").setTicks([[(h, str(h)) for h in range(0, 25, 3)], []])
        p.setLabel("bottom", self.c_x.currentText(), "h")
        p.setLabel("left", f"% {c}")
        p.setTitle(f"{tr('Profil sur 24 h')} : % {c} · {tr('pointillés = ajustement cosinor')}")
        rows = [r for r in self.res.cosinor if r["state"] == c]
        self.t_cos.setRowCount(len(rows))
        for i, r in enumerate(rows):
            vals = [r["subject"], r["group"], r["state"], f"{r['mesor']:.1f}", f"{r['amplitude']:.1f}",
                    f"{r['acrophase_h']:.2f}", f"{r['r2']:.2f}", f"{r['p']:.3g}"]
            for j, v in enumerate(vals):
                self.t_cos.setItem(i, j, QTableWidgetItem(v))

    def draw_transitions(self):
        p = self.pl_trans
        p.clear()
        if self.res is None or self.t_who.currentData() is None:
            return
        kind, who = self.t_who.currentData()
        cats = self.settings.order
        K = len(cats)
        subs = [sb.name for sb in self.res.subjects if (sb.group == who if kind == "group" else sb.name == who)]
        Ms = []
        for sname in subs:
            M = np.zeros((K, K))
            for r in self.res.transitions:
                if r["subject"] == sname:
                    M[cats.index(r["from"]), cats.index(r["to"])] = r["prob"]
            Ms.append(M)
        QP.heatmap(p, np.mean(Ms, axis=0), cats)
        p.setTitle(f"{tr('Probabilité de transition par époque')} ({len(subs)} {tr('sujet(s)')})")

    def draw_hypnos(self):
        a = self.hyp_area
        a.clear()
        if self.res is None:
            return
        cats = self.settings.order
        first = None
        for k, sb in enumerate(self.res.subjects):
            pl = a.addPlot(row=k, col=0)
            pl.setMaximumHeight(140)
            pl.getAxis("left").setTicks([[(-i, c) for i, c in enumerate(cats)], []])
            pl.setTitle(f"{sb.name} · {sb.group}", size="9pt")
            x = sb.t_rel_h
            for i, c in enumerate(cats):
                m = sb.cat == i
                if not m.any():
                    continue
                xs = np.repeat(x[m], 2)
                xs[1::2] += sb.epoch / 3600
                ys = np.full(len(xs), -i, float)
                pl.plot(xs, ys, pen=pg.mkPen(self.settings.colors.get(c, "#c0caf5"), width=4), connect="pairs")
            pl.setYRange(-len(cats) + 0.5, 0.5, padding=0)
            if first is None:
                first = pl
            else:
                pl.setXLink(first)
            pl.setLabel("bottom", tr("heures depuis le début"))

    def fill_table(self):
        if self.res is None:
            return
        keys, rows = [], {}
        for r in self.res.summary:
            key = f"{r['period']} · {r['state']} · {r['parameter']}"
            if key not in keys:
                keys.append(key)
            rows.setdefault(r["subject"], {"group": r["group"]})[key] = r["value"]
        self.table.setColumnCount(2 + len(keys))
        self.table.setHorizontalHeaderLabels([tr("Sujet"), tr("Groupe")] + keys)
        self.table.setRowCount(len(rows))
        for i, (s, d) in enumerate(rows.items()):
            self.table.setItem(i, 0, QTableWidgetItem(s))
            self.table.setItem(i, 1, QTableWidgetItem(d["group"]))
            for j, k in enumerate(keys):
                v = d.get(k)
                self.table.setItem(i, 2 + j, QTableWidgetItem("" if v is None or not np.isfinite(v) else f"{v:.4g}"))
