"""Barre de couleur verticale à DEUX limites (basse / haute), commune à tous les
temps-fréquence (voies TF de la vue principale, lignes TF et codes couleur du
navigateur).

La barre couvre la plage des données (élargie pour contenir les limites, avec une
marge) ; deux poignées horizontales placent la limite basse et la limite haute de la
palette (valeurs écrites à côté). Glisser une poignée = nouvelle limite (appliquée en
direct) ; la poignée reste où on l'a lâchée. En limites automatiques, les poignées suivent
les limites calculées. Double-clic sur la barre = limites automatiques (géré par
l'appelant via le signal de sa ViewBox).
"""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFont
from .theme import ink


def data_range(values, levels):
    """Plage couverte par la barre : données (0,5–99,9 %) élargies, contenant les limites."""
    v = np.asarray(values, np.float64)
    v = v[np.isfinite(v)]
    if v.size == 0:
        lo, hi = levels
    else:
        if v.size > 400_000:
            v = v[:: v.size // 400_000 + 1]
        lo, hi = float(np.percentile(v, 0.5)), float(np.percentile(v, 99.9))
    lo, hi = min(lo, levels[0]), max(hi, levels[1])
    pad = 0.08 * max(hi - lo, 1e-12)
    return lo - pad, hi + pad


BAR_MARGIN = 0.15          # marge (fraction de max − min) au-dessus et au-dessous des limites choisies


def _fmt(v):
    a = abs(v)
    return f"{v:.0f}" if 100 <= a < 1e5 else f"{v:.3g}"


class LevelBar:
    """Barre + 2 poignées dans une ViewBox dont l'axe X va de 0 à 1."""

    def __init__(self, vb, on_change, on_finish=None):
        self.vb, self.on_change, self.on_finish = vb, on_change, on_finish
        self.items = []
        self.dragging = False
        self.y0 = self.y1 = 0.0
        self.drange = (0.0, 1.0)
        self.levels = (0.0, 1.0)
        self.img = None
        self.lines = ()
        self.labels = ()
        self.unit = ""
        self.x0, self.sx = 0.0, 1.0       # place dans la colonne : x0 + sx × (position d'origine)

    # ------------------------------------------------------------------
    def clear(self):
        for it in self.items:
            self.vb.removeItem(it)
        self.items = []
        self.img, self.lines, self.labels = None, (), ()

    def _add(self, it, z):
        it.setZValue(z)
        self.vb.addItem(it, ignoreBounds=True)
        self.items.append(it)
        return it

    def v2y(self, v):
        a, b = self.drange
        return self.y0 + (v - a) / max(1e-12, b - a) * (self.y1 - self.y0)

    def y2v(self, y):
        a, b = self.drange
        return a + (y - self.y0) / max(1e-12, self.y1 - self.y0) * (b - a)

    def set(self, y0, y1, drange, levels, cmap, unit="", labels=True):
        """(Re)construit la barre sur [y0, y1] (unités Y de la ViewBox)."""
        if self.dragging:
            return
        self.clear()
        if y1 <= y0:
            return
        self.y0, self.y1, self.unit = y0, y1, unit
        lo, hi = float(levels[0]), float(levels[1])
        self.levels = (lo, hi)
        # la barre couvre la plage des DONNÉES (stable tant qu'elles ne changent pas), élargie
        # pour contenir les limites avec une marge (on peut glisser au-delà) : les poignées sont
        # à la valeur des limites -> elles suivent les limites automatiques, et une poignée
        # lâchée reste où on l'a mise (avant : barre recentrée, poignées toujours au même endroit)
        m = BAR_MARGIN * max(hi - lo, 1e-12)
        a, b = (float(drange[0]), float(drange[1])) if drange is not None else (lo, hi)
        self.drange = (min(a, lo - m), max(b, hi + m))
        cm = cmap if not isinstance(cmap, str) else _cmap(cmap)
        img = pg.ImageItem(axisOrder="row-major")
        img.setImage(np.linspace(*self.drange, 128)[:, None], autoLevels=False, levels=(lo, hi))
        img.setColorMap(cm)
        X = lambda x: self.x0 + self.sx * x                    # noqa: E731
        img.setRect(QRectF(X(0.08), y0, self.sx * 0.30, y1 - y0))
        self.img = self._add(img, 1)
        pens = (pg.mkPen(ink("#c0caf5"), width=2), pg.mkPen(ink("#ff9e64"), width=3))
        lines = []
        for v in (lo, hi):
            ln = pg.InfiniteLine(pos=self.v2y(v), angle=0, movable=True, bounds=(y0, y1),
                                 pen=pens[0], hoverPen=pens[1], span=(X(0.04), X(0.42)))   # trait court, sur la barre
            ln.setCursor(Qt.SizeVerCursor)
            ln.sigPositionChanged.connect(self._moved)
            ln.sigPositionChangeFinished.connect(self._finished)
            lines.append(self._add(ln, 5))
        self.lines = tuple(lines)
        f = QFont()
        f.setPointSizeF(7.0)
        show, labels = labels, []
        for v, anchor in (((lo, (0, 0)), (hi, (0, 1))) if show else ()):
            t = pg.TextItem(_fmt(v), color=ink("#a9b1d6"), anchor=anchor)
            t.setFont(f)
            t.setPos(X(0.40), self.v2y(v))
            labels.append(self._add(t, 6))
        self.labels = tuple(labels)

    def _current(self):
        a, b = sorted(self.y2v(ln.value()) for ln in self.lines)
        if b - a < 1e-9 * max(1.0, abs(b)):
            b = a + 1e-6
        return a, b

    def _moved(self, *_):
        if len(self.lines) != 2:
            return
        self.dragging = True
        lo, hi = self._current()
        self.levels = (lo, hi)
        self.img.setLevels((lo, hi))
        for t, v in zip(self.labels, (lo, hi)):
            t.setText(_fmt(v))
            t.setPos(self.x0 + self.sx * 0.40, self.v2y(v))
        self.on_change(lo, hi)

    def _finished(self, *_):
        self.dragging = False
        if self.on_finish:
            self.on_finish(*self.levels)


CMAP_ALIASES = {"grey": "CET-L1", "gray": "CET-L1"}      # « grey » n'existe pas dans pyqtgraph : noir -> blanc


def get_cmap(name, default="inferno"):
    """Palette pyqtgraph par nom (alias « grey » = niveaux de gris) ; inconnue -> `default`."""
    name = name or default
    try:
        return pg.colormap.get(CMAP_ALIASES.get(name, name))
    except Exception:       # noqa: BLE001
        return pg.colormap.get(default)


_cmap = get_cmap
