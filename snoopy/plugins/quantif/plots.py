"""Briques graphiques de la quantification (pyqtgraph) : violons avec points bruts,
courbes moyenne ± SEM, fonds jour / nuit, carte de transitions."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QPen, QPolygonF
from PySide6.QtWidgets import QGraphicsPolygonItem

GROUP_MARKERS = ["o", "s", "t", "d", "+", "x"]
MAX_POINTS = 3000          # au-delà : points sous-échantillonnés (le violon reste calculé sur tout)


def _kde(v, grid):
    from scipy.stats import gaussian_kde
    return gaussian_kde(v)(grid)


def violin(plot, x, values, color, width=0.8, show_points=True, log=False, label=None, marker="o",
           point_size=5, tooltips=None):
    """Violon (densité) + boîte (médiane, IQR) + points bruts en nuage."""
    v = np.asarray([a for a in values if a is not None and np.isfinite(a)], float)
    if log:
        v = np.log10(v[v > 0])
    if v.size == 0:
        return
    col = QColor(color)
    fill = QColor(col)
    fill.setAlpha(70)
    half = width / 2
    if v.size >= 3 and np.ptp(v) > 0:
        lo, hi = v.min(), v.max()
        pad = 0.05 * (hi - lo)
        grid = np.linspace(lo - pad, hi + pad, 120)
        d = _kde(v, grid)
        d = d / d.max() * half
        poly = QPolygonF([QPointF(x - w, y) for y, w in zip(grid, d)] +
                         [QPointF(x + w, y) for y, w in zip(grid[::-1], d[::-1])])
        it = QGraphicsPolygonItem(poly)
        pen = QPen(col)
        pen.setCosmetic(True)
        it.setPen(pen)
        it.setBrush(QBrush(fill))
        plot.addItem(it)
        dens = np.interp(v, grid, d)
    else:
        dens = np.full(v.size, half * 0.5)
    q1, med, q3 = np.percentile(v, [25, 50, 75])
    plot.plot([x, x], [q1, q3], pen=pg.mkPen(col.lighter(150), width=4))
    plot.plot([x - half * 0.45, x + half * 0.45], [med, med], pen=pg.mkPen("w", width=2))
    if show_points:
        idx = np.arange(v.size)
        if v.size > MAX_POINTS:
            idx = np.random.default_rng(0).choice(v.size, MAX_POINTS, replace=False)
        rng = np.random.default_rng(1)
        jx = x + (rng.random(idx.size) - 0.5) * 1.6 * dens[idx] * 0.9
        pc = QColor(col.lighter(130))
        pc.setAlpha(200 if v.size < 200 else 110)
        sp = pg.ScatterPlotItem(jx, v[idx], size=point_size, symbol=marker, pen=pg.mkPen(None), brush=pg.mkBrush(pc),
                                data=[tooltips[i] for i in idx] if tooltips else None, hoverable=bool(tooltips),
                                tip=(lambda x, y, data: str(data)) if tooltips else None)
        plot.addItem(sp)


def log_ticks(axis, lo, hi):
    """Graduations lisibles pour un axe en log10(secondes)."""
    cands = [1, 2, 5, 10, 20, 30, 60, 120, 300, 600, 1200, 1800, 3600, 7200, 14400]
    ticks = []
    for c in cands:
        y = np.log10(c)
        if lo - 0.2 <= y <= hi + 0.2:
            ticks.append((y, f"{c} s" if c < 60 else (f"{c // 60} min" if c < 3600 else f"{c // 3600} h")))
    axis.setTicks([ticks, []])


def mean_sem_curve(plot, x, Y, color, name=None, width=2):
    """Y : (n_sujets, n_points). Courbe de la moyenne + bande ± SEM."""
    Y = np.asarray(Y, float)
    m = np.nanmean(Y, axis=0)
    n = np.sum(np.isfinite(Y), axis=0)
    sem = np.nanstd(Y, axis=0, ddof=1) / np.sqrt(np.maximum(n, 1)) if Y.shape[0] > 1 else np.zeros_like(m)
    col = QColor(color)
    if Y.shape[0] > 1:
        fill = QColor(col)
        fill.setAlpha(60)
        up = pg.PlotDataItem(x, m + sem, pen=pg.mkPen(None))
        dn = pg.PlotDataItem(x, m - sem, pen=pg.mkPen(None))
        plot.addItem(up)
        plot.addItem(dn)
        plot.addItem(pg.FillBetweenItem(up, dn, brush=pg.mkBrush(fill)))
    plot.plot(x, m, pen=pg.mkPen(col, width=width), name=name, symbol="o", symbolSize=4, symbolBrush=col)


def shade_phases(plot, spans, y0=None, y1=None):
    """spans : [(x0, x1, light:bool)] -> fonds clairs (jour) / sombres (nuit)."""
    for a, b, light in spans:
        r = pg.LinearRegionItem((a, b), movable=False,
                                brush=pg.mkBrush(255, 230, 150, 18) if light else pg.mkBrush(20, 25, 60, 90),
                                pen=pg.mkPen(None))
        r.setZValue(-100)
        plot.addItem(r)


def heatmap(plot, M, labels, fmt="{:.2f}", cmap="viridis"):
    img = pg.ImageItem(np.asarray(M, float).T, axisOrder="col-major")
    from snoopy.plugin import colormap as get_cmap
    img.setLookupTable(get_cmap(cmap, "viridis").getLookupTable(nPts=256))
    img.setLevels((0, max(1e-9, float(np.nanmax(M)))))
    plot.addItem(img)
    K = len(labels)
    for i in range(K):
        for j in range(K):
            t = pg.TextItem(fmt.format(M[i][j]), color="w", anchor=(0.5, 0.5))
            t.setPos(j + 0.5, i + 0.5)
            plot.addItem(t)
    ax_b, ax_l = plot.getAxis("bottom"), plot.getAxis("left")
    ax_b.setTicks([[(j + 0.5, lab) for j, lab in enumerate(labels)], []])
    ax_l.setTicks([[(i + 0.5, lab) for i, lab in enumerate(labels)], []])
    plot.invertY(True)
    plot.setRange(xRange=(0, K), yRange=(0, K), padding=0.02)
    plot.setLabel("bottom", "→ vers")
    plot.setLabel("left", "de →")
