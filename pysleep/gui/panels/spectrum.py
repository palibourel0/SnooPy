"""Brique « Power spectrum » : DSP de la voie sélectionnée sur la fenêtre affichée,
bandes de fréquence et puissance par bande (absolue / relative). Même moteur et
mêmes réglages que les temps-fréquence (MTT, STFT, Welch, ondelettes, superlets)."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

import json

from ...core.spectral import FULL_TF_DEFAULT, band_power, psd_channel
from ..i18n import tr
from ..process import get_bands
from . import Panel, register
from ..theme import css, ink

BAND_COLORS = [(122, 162, 247, 40), (158, 206, 106, 40), (224, 175, 104, 40), (247, 118, 142, 40),
               (187, 154, 247, 40), (42, 195, 222, 40), (255, 158, 100, 40)]


@register
class SpectrumPanel(Panel):
    title = "Power spectrum"
    area = "right"
    visible_by_default = False

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.source = QComboBox()
        self.source.setToolTip(tr("Voie analysée (par défaut : la voie sélectionnée)"))
        self.params = self._load_params()
        self.b_set = QPushButton()
        self.b_set.setToolTip(tr("Réglages spectraux (mêmes que le temps-fréquence)"))
        self.b_set.clicked.connect(self._settings)
        self._label_settings()
        self.logy = QCheckBox("log", checked=True)
        self.plot = pg.PlotWidget()
        self.plot.setLabel("bottom", "Hz")
        self.plot.showGrid(x=True, y=True, alpha=0.15)
        self.curve = self.plot.plot(pen=pg.mkPen(ink("#7aa2f7"), width=1.5))
        self.regions = []
        self.info = QLabel()
        self.info.setStyleSheet(css("color:#565f89;"))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([tr("Bande"), tr("Puissance"), "%"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setMaximumHeight(170)
        self.table.setMinimumHeight(0)
        show_tbl = QSettings("PySleep", "PySleep").value("spectrum/show_table", False, type=bool)
        self.show_table = QCheckBox(tr("Tableau"), checked=show_tbl)
        self.show_table.setToolTip(tr("Afficher le tableau des puissances par bande"))
        self.table.setVisible(show_tbl)
        self.show_table.toggled.connect(self._toggle_table)
        self.plot.setMinimumHeight(50)
        self.setMinimumHeight(80)
        for w in (self.source, self.b_set):
            w.setMinimumWidth(40)
        top = QHBoxLayout()
        for w in (self.source, self.b_set, self.logy, self.show_table):
            top.addWidget(w)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(top)
        lay.setSpacing(2)
        lay.addWidget(self.plot, 1)
        lay.addWidget(self.info)
        lay.addWidget(self.table)

        self._timer = QTimer(self, singleShot=True, interval=150)
        self._timer.timeout.connect(self.update_psd)
        for sig in (self.source.currentIndexChanged, self.logy.toggled):
            sig.connect(lambda *_: self._timer.start())
        ctx.viewChanged.connect(lambda *_: self._timer.start())
        ctx.selectionChanged.connect(self._timer.start)
        ctx.channelsChanged.connect(self._fill_sources)
        ctx.recordingOpened.connect(lambda _r: self._fill_sources())

    @staticmethod
    def _load_params():
        d = dict(FULL_TF_DEFAULT, method="welch", win=4.0, fmax=40.0)
        try:
            d.update(json.loads(QSettings("PySleep", "PySleep").value("spectrum/params", "") or "{}"))
        except (ValueError, TypeError):
            pass
        return d

    def _label_settings(self):
        from ...core.spectral import TF_METHODS
        m = tr(dict(TF_METHODS).get(self.params["method"], ""))
        extra = f" · {self.params['win']:g} s" if self.params["method"] in ("multitaper", "stft", "welch") else ""
        self.b_set.setText(f"⚙ {m.split(' (')[0]}{extra}")

    def _set_params(self, p):
        self.params = dict(self.params, **p)
        QSettings("PySleep", "PySleep").setValue("spectrum/params", json.dumps(self.params))
        self._label_settings()
        self.update_psd()

    def _settings(self):
        from ..livedlg import SpectralDialog, run_dialog
        run_dialog(SpectralDialog(self.params, self._set_params, tr("Power spectrum"), "psd", self))

    def _toggle_table(self, on):
        self.table.setVisible(on)
        QSettings("PySleep", "PySleep").setValue("spectrum/show_table", bool(on))

    def showEvent(self, e):
        super().showEvent(e)
        self._timer.start()

    def _fill_sources(self):
        cur = self.source.currentData()
        self.source.blockSignals(True)
        self.source.clear()
        self.source.addItem(tr("↳ voie sélectionnée"), None)
        for l in self.ctx.lanes:
            if l.mode != "tf":
                self.source.addItem(l.name, l.uid)
        i = self.source.findData(cur)
        self.source.setCurrentIndex(max(0, i))
        self.source.blockSignals(False)
        self._timer.start()

    def _lane(self):
        uid = self.source.currentData()
        if uid is None:
            sel = [l for l in self.ctx.selected if l.mode != "tf"]
            if sel:
                return sel[0]
            vis = [l for l in self.ctx.visible_lanes() if l.mode != "tf"]
            return vis[0] if vis else None
        return next((l for l in self.ctx.lanes if l.uid == uid), None)

    def update_psd(self):
        if not self.isVisible() or self.ctx.rec is None:
            return
        lane = self._lane()
        if lane is None:
            return
        ch = lane.traces[0].channel
        fs = ch.fs
        s0 = max(0, int(self.ctx.t0 * fs))
        s1 = min(ch.n_samples, int(self.ctx.t1 * fs))
        f, p = psd_channel(ch, s0, s1, self.params)
        if len(f) == 0:
            return
        fmax = float(self.params["fmax"])
        m = (f > 0) & (f <= min(fmax, fs / 2)) & np.isfinite(p)
        self.plot.setLogMode(y=self.logy.isChecked())
        self.curve.setData(f[m], np.maximum(p[m], 1e-30))
        self.plot.setXRange(0, f[m][-1] if m.any() else 1, padding=0.01)
        self.plot.enableAutoRange(axis="y")
        unit = ch.unit or "u"
        self.plot.setLabel("left", f"{unit}²/Hz")
        self.info.setText(f"{lane.name} · {(s1 - s0) / fs:.0f} s · {self.b_set.text()[2:]}")
        for r in self.regions:
            self.plot.removeItem(r)
        self.regions = []
        bands = get_bands()
        for i, (name, a, b) in enumerate(bands):
            if a >= fmax:
                continue
            r = pg.LinearRegionItem((a, min(b, fmax)), movable=False,
                                    brush=pg.mkBrush(*BAND_COLORS[i % len(BAND_COLORS)]), pen=pg.mkPen(None))
            r.setZValue(-10)
            self.plot.addItem(r)
            self.regions.append(r)
            lbl = pg.TextItem(name, color=ink("#a9b1d6"), anchor=(0.5, 0))
            lbl.setPos((a + min(b, fmax)) / 2, 0)
            self.plot.addItem(lbl)
            self.regions.append(lbl)
        bp = band_power(f, p, bands)
        self.table.setRowCount(len(bp))
        for r, (name, a, b, absp, rel) in enumerate(bp):
            for c, v in enumerate((f"{name} ({a:g}–{b:g})", f"{absp:.3g}", f"{100 * rel:.1f}")):
                self.table.setItem(r, c, QTableWidgetItem(v))
