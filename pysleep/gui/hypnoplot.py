"""Hypnogramme « chiffré » classique : escalier (un niveau par état, état de
plus haut code en bas par défaut) + code couleur de chaque palier."""
from __future__ import annotations

import pyqtgraph as pg
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPicture


def hypno_levels(track):
    """États affichés (codes) de haut en bas : ordre des codes, sans l'état « non scoré »."""
    return [s for s in track.states if not (s.code == track.default and s.label.upper() in ("ND", "", "NS"))]


class HypnoItem(pg.GraphicsObject):
    """Dessine une piste Epoch entre y_top et y_bottom (coordonnées de la vue)."""

    def __init__(self, y_top=0.0, y_bottom=-1.0):
        super().__init__()
        self.track = None
        self.y_top, self.y_bottom = y_top, y_bottom
        self.picture = QPicture()
        self._rect = QRectF()
        self.span = None            # (t0, t1, n) : aperçu réduit à n cases (navigateur)

    def set_track(self, track, y_top=None, y_bottom=None, span=None):
        self.track = track
        self.span = span
        if y_top is not None:
            self.y_top, self.y_bottom = y_top, y_bottom
        self.redraw()

    def level_y(self, i, n):
        h = (self.y_top - self.y_bottom) / max(1, n)
        return self.y_top - (i + 0.5) * h

    def ticks(self):
        if self.track is None:
            return []
        lv = hypno_levels(self.track)
        return [(self.level_y(i, len(lv)), s.label) for i, s in enumerate(lv)]

    def redraw(self):
        self.picture = QPicture()
        t = self.track
        if t is None or len(t.values) == 0:
            self._rect = QRectF()
            self.prepareGeometryChange()
            self.update()
            return
        lv = hypno_levels(t)
        idx = {s.code: i for i, s in enumerate(lv)}
        segs = t.overview_segments(*self.span) if self.span else t.segments()
        if not segs:
            self._rect = QRectF()
            self.prepareGeometryChange()
            self.update()
            return
        p = QPainter(self.picture)
        line = QPen(QColor(192, 202, 245, 170))
        line.setCosmetic(True)
        prev_y = None
        prev_x = None
        for a, b, code in segs:
            if code not in idx:
                prev_y = None
                continue
            y = self.level_y(idx[code], len(lv))
            if prev_y is not None and prev_x is not None and abs(prev_x - a) < 1e-6:
                p.setPen(line)
                p.drawLine(QPointF(a, prev_y), QPointF(a, y))       # transition verticale
            st = lv[idx[code]]
            pen = QPen(QColor(st.color))
            pen.setCosmetic(True)
            pen.setWidth(4)
            pen.setCapStyle(Qt.FlatCap)
            p.setPen(pen)
            p.drawLine(QPointF(a, y), QPointF(b, y))                # palier coloré
            prev_y, prev_x = y, b
        p.end()
        x0, x1 = segs[0][0], segs[-1][1]
        self._rect = QRectF(x0, self.y_bottom, x1 - x0, self.y_top - self.y_bottom)
        self.prepareGeometryChange()
        self.update()

    def paint(self, p, *args):
        p.drawPicture(0, 0, self.picture)

    def boundingRect(self):
        return self._rect
