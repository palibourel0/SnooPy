"""Prévisualisation interactive de l'image des vidéos générées.

  * glisser un élément (caméra, bandeau d'hypnogramme, voies) : le déplacer ;
  * glisser un coin : le redimensionner ;
  * molette sur une caméra : zoomer dans la vidéo (autour de la souris) ;
  * clic droit + glisser sur une caméra : déplacer la vue zoomée ;
  * double-clic sur une caméra : image entière.
La disposition est en fractions de l'image : elle vaut pour toute taille de sortie.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from pysleep.gui.i18n import tr

HANDLE = 9          # px (écran) des poignées de coin
MIN_FRAC = 0.03     # taille minimale d'un élément (fraction de l'image)


class LayoutPreview(QWidget):
    changed = Signal()                      # disposition ou zoom modifiés par l'utilisateur

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(360, 270)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self.ren = None
        self.img = None
        self.t = 0.0
        self.crops = {}                     # caméra -> (x0, y0, x1, y1) en fraction de l'image source
        self._drag = None
        self.message = ""
        self._render_timer = QTimer(self, singleShot=True, interval=15)
        self._render_timer.timeout.connect(self._render)

    # ------------------------------------------------------------------ rendu
    def set_renderer(self, ren, t):
        if self.ren is not None and self.ren is not ren:
            self.ren.close()
        self.ren, self.t = ren, t
        if ren is not None:
            ren.st.crops = self.crops
        self._render()

    def layout_fracs(self):
        return dict(self.ren.layout) if self.ren is not None else {}

    def _render(self):
        if self.ren is None:
            self.img = None
        else:
            try:
                self.img = self.ren.render(self.t).copy()
                self.message = ""
            except Exception as e:          # noqa: BLE001
                self.img, self.message = None, str(e)
        self.update()

    def close_renderer(self):
        if self.ren is not None:
            self.ren.close()
            self.ren = None

    # ------------------------------------------------------------------ géométrie
    def _frame(self):
        """(échelle, décalage x, décalage y) image -> widget."""
        if self.ren is None:
            return 1.0, 0.0, 0.0
        W, H = self.ren.W, self.ren.H
        s = min(self.width() / W, self.height() / H)
        return s, (self.width() - W * s) / 2, (self.height() - H * s) / 2

    def _wrect(self, frac):
        s, ox, oy = self._frame()
        W, H = self.ren.W, self.ren.H
        x, y, w, h = frac
        return QRectF(ox + x * W * s, oy + y * H * s, w * W * s, h * H * s)

    def _elements(self):
        """Éléments du dessus vers le dessous (pour cliquer d'abord celui du dessus)."""
        lay = self.ren.layout if self.ren is not None else {}
        order = [k for k in lay if k == "signals"] + [k for k in lay if k == "hypno"] + \
            [k for k in lay if k.startswith("video:")] + [k for k in lay if k == "clock"]
        return order[::-1]

    def _hit(self, pos):
        for k in self._elements():
            r = self._wrect(self.ren.layout[k])
            for corner, pt in (("tl", r.topLeft()), ("tr", r.topRight()), ("bl", r.bottomLeft()),
                               ("br", r.bottomRight())):
                if abs(pos.x() - pt.x()) <= HANDLE and abs(pos.y() - pt.y()) <= HANDLE:
                    return k, corner
        for k in self._elements():
            if self._wrect(self.ren.layout[k]).contains(pos):
                return k, "move"
        return None, None

    # ------------------------------------------------------------------ souris
    def mousePressEvent(self, ev):
        if self.ren is None:
            return
        k, mode = self._hit(ev.position())
        if k is None:
            return
        if ev.button() == Qt.RightButton:
            if k.startswith("video:"):
                self._drag = ("pan", k, ev.position(), self.crops.get(k[6:], (0, 0, 1, 1)))
            return
        if ev.button() == Qt.LeftButton:
            self._drag = (mode, k, ev.position(), self.ren.layout[k])

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        if self._drag is None:
            if self.ren is not None:
                k, mode = self._hit(pos)
                self.setCursor({"tl": Qt.SizeFDiagCursor, "br": Qt.SizeFDiagCursor, "tr": Qt.SizeBDiagCursor,
                                "bl": Qt.SizeBDiagCursor, "move": Qt.SizeAllCursor}.get(mode, Qt.ArrowCursor))
            return
        mode, k, p0, r0 = self._drag
        s, _ox, _oy = self._frame()
        dx = (pos.x() - p0.x()) / (self.ren.W * s)
        dy = (pos.y() - p0.y()) / (self.ren.H * s)
        if mode == "pan":
            x0, y0, x1, y1 = r0
            fr = self.ren.layout[k]
            kx, ky = (x1 - x0) / max(fr[2], 1e-6), (y1 - y0) / max(fr[3], 1e-6)
            mx, my = -dx * kx, -dy * ky
            mx = min(max(mx, -x0), 1 - x1)
            my = min(max(my, -y0), 1 - y1)
            self.crops[k[6:]] = (x0 + mx, y0 + my, x1 + mx, y1 + my)
        else:
            x, y, w, h = r0
            if mode == "move":
                x = min(max(x + dx, 0.0), 1 - w)
                y = min(max(y + dy, 0.0), 1 - h)
            else:
                x1, y1 = x + w, y + h
                if "l" in mode:
                    x = min(max(x + dx, 0.0), x1 - MIN_FRAC)
                if "r" in mode:
                    x1 = max(min(x1 + dx, 1.0), x + MIN_FRAC)
                if "t" in mode:
                    y = min(max(y + dy, 0.0), y1 - MIN_FRAC)
                if "b" in mode:
                    y1 = max(min(y1 + dy, 1.0), y + MIN_FRAC)
                w, h = x1 - x, y1 - y
            lay = dict(self.ren.layout)
            lay[k] = (x, y, w, h)
            self.ren.set_layout(lay)
        self._render_timer.start()

    def mouseReleaseEvent(self, ev):
        if self._drag is not None:
            self._drag = None
            self.changed.emit()

    def mouseDoubleClickEvent(self, ev):
        k, _m = self._hit(ev.position())
        if k and k.startswith("video:"):
            self.crops.pop(k[6:], None)
            self._render()
            self.changed.emit()

    def wheelEvent(self, ev):
        if self.ren is None:
            return
        k, _m = self._hit(ev.position())
        if not k or not k.startswith("video:"):
            return
        r = self._wrect(self.ren.layout[k])
        fx = min(max((ev.position().x() - r.x()) / max(r.width(), 1), 0), 1)
        fy = min(max((ev.position().y() - r.y()) / max(r.height(), 1), 0), 1)
        x0, y0, x1, y1 = self.crops.get(k[6:], (0, 0, 1, 1))
        f = 0.85 ** (ev.angleDelta().y() / 120)
        w = min(1.0, max(0.05, (x1 - x0) * f))
        h = min(1.0, max(0.05, (y1 - y0) * f))
        cx, cy = x0 + fx * (x1 - x0), y0 + fy * (y1 - y0)          # point sous la souris : reste en place
        nx0 = min(max(cx - fx * w, 0.0), 1 - w)
        ny0 = min(max(cy - fy * h, 0.0), 1 - h)
        self.crops[k[6:]] = (nx0, ny0, nx0 + w, ny0 + h)
        self._render()
        self.changed.emit()
        ev.accept()

    # ------------------------------------------------------------------ dessin
    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0b0c12"))
        if self.ren is None or self.img is None:
            p.setPen(QColor("#7f88b5"))
            p.drawText(self.rect(), Qt.AlignCenter, self.message or tr("Aperçu indisponible"))
            return
        s, ox, oy = self._frame()
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawImage(QRectF(ox, oy, self.ren.W * s, self.ren.H * s), self.img)
        names = {"hypno": tr("Hypnogramme"), "signals": tr("Voies"), "clock": tr("Horloge")}
        f = QFont(self.font())
        f.setPointSizeF(max(7.0, f.pointSizeF() - 1))
        p.setFont(f)
        for k in self._elements()[::-1]:
            r = self._wrect(self.ren.layout[k])
            pen = QPen(QColor("#ff9e64"), 1, Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)
            lab = names.get(k, k[6:] if k.startswith("video:") else k)
            if k.startswith("video:") and k[6:] in self.crops:
                c = self.crops[k[6:]]
                lab += f"  ×{1 / max(c[2] - c[0], 1e-6):.1f}"
            p.fillRect(QRectF(r.x(), r.y(), min(r.width(), 9 + 6.5 * len(lab)), 15), QColor(255, 158, 100, 200))
            p.setPen(QColor("#1a1b26"))
            p.drawText(QRectF(r.x() + 3, r.y(), r.width(), 15), Qt.AlignLeft | Qt.AlignVCenter, lab)
            p.setBrush(QColor("#ff9e64"))
            p.setPen(Qt.NoPen)
            for pt in (r.topLeft(), r.topRight(), r.bottomLeft(), r.bottomRight()):
                p.drawRect(QRectF(pt.x() - HANDLE / 2, pt.y() - HANDLE / 2, HANDLE, HANDLE))
        p.end()
