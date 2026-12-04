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

MULTI_COLORS = ["#7aa2f7", "#ff9e64", "#9ece6a", "#f7768e", "#bb9af7", "#2ac3de", "#e0af68", "#c0caf5",
                "#73daca", "#ff007c"]      # une couleur par voie (plusieurs voies sur le graphe)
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
        # échelle : automatique tant que l'utilisateur ne zoome pas ; son zoom est gardé quand la
        # vue se déplace ; le bouton « A » (en bas à gauche) revient à l'échelle automatique
        self._manual = False
        self.plot.getViewBox().sigRangeChangedManually.connect(self._zoomed)
        self.plot.getPlotItem().autoBtn.clicked.connect(self._auto_range)
        self.legend = self.plot.addLegend(offset=(-10, 10), labelTextColor=ink("#c0caf5"))
        self.curves = []                         # une courbe par voie
        self.regions = []
        self.info = QLabel()
        self.info.setStyleSheet(css("color:#565f89;"))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([tr("Bande"), tr("Puissance"), "%"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setMaximumHeight(170)
        self.table.setMinimumHeight(0)
        show_tbl = QSettings("SnooPy", "SnooPy").value("spectrum/show_table", False, type=bool)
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
        self.source.currentIndexChanged.connect(lambda *_: self._timer.start())
        self.logy.toggled.connect(lambda *_: self._auto_range())     # log / linéaire : échelle refaite
        ctx.viewChanged.connect(lambda *_: self._timer.start())
        ctx.selectionChanged.connect(self._timer.start)
        ctx.channelsChanged.connect(self._fill_sources)
        ctx.recordingOpened.connect(lambda _r: self._fill_sources())

    @staticmethod
    def _load_params():
        d = dict(FULL_TF_DEFAULT, method="welch", win=4.0, fmax=40.0)
        try:
            d.update(json.loads(QSettings("SnooPy", "SnooPy").value("spectrum/params", "") or "{}"))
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
        QSettings("SnooPy", "SnooPy").setValue("spectrum/params", json.dumps(self.params))
        self._label_settings()
        self.update_psd()

    def _settings(self):
        from ..livedlg import SpectralDialog, run_dialog
        run_dialog(SpectralDialog(self.params, self._set_params, tr("Power spectrum"), "psd", self))

    def _zoomed(self, *_):
        self._manual = True

    def _auto_range(self, *_):
        self._manual = False
        self.update_psd()

    def _toggle_table(self, on):
        self.table.setVisible(on)
        QSettings("SnooPy", "SnooPy").setValue("spectrum/show_table", bool(on))

    def showEvent(self, e):
        super().showEvent(e)
        self._timer.start()

    def _fill_sources(self):
        cur = self.source.currentData()
        self.source.blockSignals(True)
        self.source.clear()
        self.source.addItem(tr("↳ voie sélectionnée"), None)
        self.source.addItem(tr("↳ toutes les voies sélectionnées (même graphe)"), "__all__")
        for l in self.ctx.lanes:
            if l.mode != "tf":
                self.source.addItem(l.name, l.uid)
        i = self.source.findData(cur)
        self.source.setCurrentIndex(max(0, i))
        self.source.blockSignals(False)
        self._timer.start()

    def _lane(self):
        lanes = self._lanes()
        return lanes[0] if lanes else None

    def _lanes(self):
        """Voies analysées : la voie choisie, la 1re sélectionnée, ou TOUTES les sélectionnées."""
        uid = self.source.currentData()
        if uid in (None, "__all__"):
            sel = [l for l in self.ctx.selected if l.mode != "tf"]
            if sel:
                return sel if uid == "__all__" else sel[:1]
            vis = [l for l in self.ctx.visible_lanes() if l.mode != "tf"]
            return vis[:1]
        lane = next((l for l in self.ctx.lanes if l.uid == uid), None)
        return [lane] if lane is not None else []

    def _set_curves(self, n):
        while len(self.curves) < n:
            self.curves.append(self.plot.plot())
        while len(self.curves) > n:
            c = self.curves.pop()
            self.plot.removeItem(c)
        self.legend.clear()

    def update_psd(self):
        if not self.isVisible() or self.ctx.rec is None:
            return
        lanes = self._lanes()
        if not lanes:
            return
        fmax = float(self.params["fmax"])
        res = []                                     # (voie, f, p) de chaque voie
        for lane in lanes:
            ch = lane.traces[0].channel
            fs = ch.fs
            s0 = max(0, int(self.ctx.t0 * fs))
            s1 = min(ch.n_samples, int(self.ctx.t1 * fs))
            f, p = psd_channel(ch, s0, s1, self.params)
            if len(f):
                res.append((lane, f, p, (s1 - s0) / fs))
        if not res:
            return
        self.plot.setLogMode(y=self.logy.isChecked())
        self._set_curves(len(res))
        xmax = 1.0
        for i, (lane, f, p, _d) in enumerate(res):
            m = (f > 0) & (f <= min(fmax, lane.traces[0].channel.fs / 2)) & np.isfinite(p)
            col = ink("#7aa2f7") if len(res) == 1 else MULTI_COLORS[i % len(MULTI_COLORS)]
            self.curves[i].setData(f[m], np.maximum(p[m], 1e-30))
            self.curves[i].setPen(pg.mkPen(col, width=1.5))
            if len(res) > 1:
                self.legend.addItem(self.curves[i], lane.name)
            if m.any():
                xmax = max(xmax, float(f[m][-1]))
        if not self._manual:                         # zoom de l'utilisateur : gardé
            self.plot.setXRange(0, xmax, padding=0.01)
            self.plot.enableAutoRange(axis="y")
        units = {lane.traces[0].channel.unit or "u" for lane, *_r in res}
        self.plot.setLabel("left", f"{'/'.join(sorted(units))}²/Hz")
        names = ", ".join(lane.name for lane, *_r in res)
        self.info.setText(f"{names} · {res[0][3]:.0f} s · {self.b_set.text()[2:]}")
        lane, f, p, _d = res[0]
        for r in self.regions:
            self.plot.removeItem(r)
        self.regions = []
        bands = get_bands()
        # noms des bandes en haut des courbes, sans compter dans l'échelle (sinon, en log,
        # y = 0 -> 10^0 = 1 : l'axe montait jusqu'à 1 et écrasait les courbes)
        top = max((float(np.nanmax(p_[(f_ > 0) & (f_ <= fmax) & np.isfinite(p_)]))
                   for _l, f_, p_, _d in res if ((f_ > 0) & (f_ <= fmax) & np.isfinite(p_)).any()), default=1.0)
        ytxt = np.log10(max(top, 1e-30)) if self.logy.isChecked() else top
        for i, (name, a, b) in enumerate(bands):
            if a >= fmax:
                continue
            r = pg.LinearRegionItem((a, min(b, fmax)), movable=False,
                                    brush=pg.mkBrush(*BAND_COLORS[i % len(BAND_COLORS)]), pen=pg.mkPen(None))
            r.setZValue(-10)
            self.plot.addItem(r, ignoreBounds=True)
            self.regions.append(r)
            lbl = pg.TextItem(name, color=ink("#a9b1d6"), anchor=(0.5, 1))
            lbl.setPos((a + min(b, fmax)) / 2, ytxt)
            self.plot.addItem(lbl, ignoreBounds=True)
            self.regions.append(lbl)
        if len(res) == 1:
            bp = band_power(f, p, bands)
            self.table.setColumnCount(3)
            self.table.setHorizontalHeaderLabels([tr("Bande"), tr("Puissance"), "%"])
            self.table.setRowCount(len(bp))
            for r, (name, a, b, absp, rel) in enumerate(bp):
                for c, v in enumerate((f"{name} ({a:g}–{b:g})", f"{absp:.3g}", f"{100 * rel:.1f}")):
                    self.table.setItem(r, c, QTableWidgetItem(v))
            return
        # plusieurs voies : % de chaque bande par voie (puissance absolue en infobulle)
        bps = [band_power(f_, p_, bands) for _l, f_, p_, _d in res]
        self.table.setColumnCount(1 + len(res))
        self.table.setHorizontalHeaderLabels([tr("Bande")] + [f"{l.name} %" for l, *_r in res])
        self.table.setRowCount(len(bps[0]))
        for r, (name, a, b, _abs, _rel) in enumerate(bps[0]):
            self.table.setItem(r, 0, QTableWidgetItem(f"{name} ({a:g}–{b:g})"))
            for c, bp in enumerate(bps, 1):
                it = QTableWidgetItem(f"{100 * bp[r][4]:.1f}")
                it.setToolTip(f"{res[c - 1][0].name} : {bp[r][3]:.3g}")
                self.table.setItem(r, c, it)
