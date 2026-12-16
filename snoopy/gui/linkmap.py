"""Schéma des liens (Synchronisation ▸ onglet Liens) : un bloc par source et par piste de scorage, en
trois colonnes (signaux, vidéos, scorage) ; un trait = liés, donc recalés ensemble. Clic sur un bloc
puis sur un autre : les lier, ou les délier s'ils le sont déjà."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from ..core import timesync as TS
from .i18n import tr
from .theme import ink

COLORS = ("#7aa2f7", "#9ece6a", "#bb9af7", "#2ac3de", "#f7768e", "#73daca")      # un par ensemble lié
FREE = "#e0af68"                                                                    # scorage non lié
BOX_H, GAP, TOP, MARGIN = 38, 10, 30, 26


class LinkMap(QWidget):
    linkAsked = Signal(object, object, bool)          # source, autre source ou piste, lier (sinon délier)
    message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rec = None
        self.picked = None                            # premier bloc cliqué
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)

    def set_recording(self, rec):
        if rec is not self.rec:
            self.picked = None
        self.rec = rec
        if self.picked is not None and not any(self.picked is x for c in self.columns() for x in c):
            self.picked = None
        self.updateGeometry()
        self.setMinimumHeight(self.sizeHint().height())
        self.update()
        self._say()

    # ------------------------------------------------------------------ contenu
    def columns(self):
        r = self.rec
        return ([], [], []) if r is None else (list(r.groups), list(r.videos), list(r.tracks))

    def is_track(self, x) -> bool:
        return any(x is t for t in self.columns()[2])

    def leader(self, track):
        """Source suivie par une piste (None : aucune, ou disparue de l'enregistrement)."""
        return TS.source(self.rec, track.link)[1] if track.link else None

    def linked(self, a, b) -> bool:
        if self.is_track(a):
            a, b = b, a
        if self.is_track(b):
            return not self.is_track(a) and self.leader(b) is a
        return bool(a.link) and a.link == b.link

    def edges(self) -> list:
        """Traits à dessiner : les membres d'un même lien à la suite, et chaque piste avec sa source."""
        out, sets = [], {}
        groups, cams, tracks = self.columns()
        for x in groups + cams:
            if x.link:
                sets.setdefault(x.link, []).append(x)
        for m in sets.values():
            out += list(zip(m, m[1:]))
        out += [(s, t) for t in tracks if (s := self.leader(t)) is not None]
        return out

    def colors(self) -> dict:
        """{id(bloc): couleur} des blocs liés : une couleur par ensemble recalé ensemble."""
        col, keys = {}, {}
        groups, cams, tracks = self.columns()
        srcs = groups + cams
        for x in srcs:
            alone = not (x.link and sum(y.link == x.link for y in srcs) > 1)
            if alone and all(self.leader(t) is not x for t in tracks):
                continue
            k = id(x) if alone else x.link
            col[id(x)] = keys.setdefault(k, COLORS[len(keys) % len(COLORS)])
        for t in tracks:
            s = self.leader(t)
            if s is not None:
                col[id(t)] = col[id(s)]
        return col

    # ------------------------------------------------------------------ géométrie
    def sizeHint(self):
        n = max([1] + [len(c) for c in self.columns()])
        return QSize(640, TOP + n * (BOX_H + GAP) + 6)

    def rects(self) -> list:
        """[(bloc, rectangle)] ; de la place entre les colonnes pour les traits."""
        w = self.width() - 2 * MARGIN
        bw = w * 0.25
        out = []
        for c, items in enumerate(self.columns()):
            x = MARGIN + c * (w - bw) / 2
            out += [(it, QRectF(x, TOP + i * (BOX_H + GAP), bw, BOX_H)) for i, it in enumerate(items)]
        return out

    def at(self, pos):
        return next((it for it, r in self.rects() if r.contains(pos)), None)

    def describe(self, x) -> str:
        if self.is_track(x):
            return {"Epoch": tr("Hypnogramme"), "Event": tr("Événements"), "Marker": tr("Marqueurs")}.get(x.kind, "")
        if any(x is c for c in self.columns()[1]):
            return f"{len(x.files)} {tr('vidéo(s)')}"
        return f"{x.fs:.6g} Hz, {len(x.segments)} {tr('fichier(s)')}"

    # ------------------------------------------------------------------ dessin
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rects = self.rects()
        where = {id(it): r for it, r in rects}
        col = self.colors()
        w = self.width() - 2 * MARGIN
        p.setPen(QColor(ink("#7f88b5")))
        for c, t in enumerate((tr("Signaux"), tr("Vidéos"), tr("Scorage"))):
            p.drawText(QRectF(MARGIN + c * w * 0.375, 4, w * 0.25, TOP - 8), Qt.AlignCenter, t)
        for a, b in self.edges():
            p.setPen(QPen(QColor(ink(col[id(a)])), 2))
            p.drawPath(self._path(where[id(a)], where[id(b)]))
        for it, r in rects:
            self._box(p, it, r, col.get(id(it)))
        p.end()

    @staticmethod
    def _path(a, b):
        """Trait entre deux blocs : boucle à gauche dans une même colonne ; sinon d'un bord à l'autre,
        la courbe passant entre les blocs de la colonne du milieu."""
        if abs(a.left() - b.left()) < 1:
            s, e = QPointF(a.left(), a.center().y() + 6), QPointF(b.left(), b.center().y() - 6)
            path = QPainterPath(s)
            path.cubicTo(s - QPointF(20, 0), e - QPointF(20, 0), e)
            return path
        s, e = QPointF(a.right(), a.center().y()), QPointF(b.left(), b.center().y())
        path = QPainterPath(s)
        if e.x() - s.x() > a.width():                                # signaux -> scorage : passe la colonne vidéo
            gap = (e.x() - s.x() - a.width()) / 2
            y = TOP + round((e.y() - TOP) / (BOX_H + GAP)) * (BOX_H + GAP) - GAP / 2
            m, n = QPointF(s.x() + gap, y), QPointF(e.x() - gap, y)
            path.cubicTo(QPointF(s.x() + gap / 2, s.y()), QPointF(m.x() - gap / 2, y), m)
            path.lineTo(n)
            path.cubicTo(QPointF(n.x() + gap / 2, y), QPointF(e.x() - gap / 2, e.y()), e)
            return path
        d = (e.x() - s.x()) / 2
        path.cubicTo(s + QPointF(d, 0), e - QPointF(d, 0), e)
        return path

    def _box(self, p, it, r, color):
        free = self.is_track(it) and color is None
        line = QColor(ink(color or (FREE if free else "#565f89")))
        pen = QPen(line, 3 if it is self.picked else 1.5)
        if free:
            pen.setStyle(Qt.DashLine)
        fill = QColor(line)
        fill.setAlpha(70 if it is self.picked else 28)
        p.setPen(pen)
        p.setBrush(fill)
        p.drawRoundedRect(r, 6, 6)
        p.setBrush(Qt.NoBrush)
        fm, t = p.fontMetrics(), r.adjusted(8, 3, -8, -3)
        p.setPen(QColor(ink("#c0caf5")))
        p.drawText(t, Qt.AlignLeft | Qt.AlignTop, fm.elidedText(it.name, Qt.ElideMiddle, int(t.width())))
        p.setPen(QColor(ink(FREE if free else "#7f88b5")))
        sub = self.describe(it) + (f" · {tr('non lié')}" if free else "")
        p.drawText(t, Qt.AlignLeft | Qt.AlignBottom, fm.elidedText(sub, Qt.ElideRight, int(t.width())))

    # ------------------------------------------------------------------ souris
    def _say(self):
        self.message.emit(
            tr("Cliquez sur un bloc, puis sur un autre, pour les lier ou les délier. Les blocs reliés sont recalés "
               "ensemble ; un scorage non lié ne bouge pas.") if self.picked is None else
            f"{self.picked.name} : {tr('cliquez sur le bloc à lier ou à délier (Échap : annuler)')}")

    def _pick(self, x):
        self.picked = x
        self.update()
        self._say()

    def mousePressEvent(self, ev):
        if ev.button() != Qt.LeftButton or self.rec is None:
            return
        b, a = self.at(ev.position()), self.picked
        if b is None or a is None or b is a:
            self._pick(b if b is not a else None)
            return
        if self.is_track(a):
            a, b = b, a
        if self.is_track(a):                          # deux pistes : le choix passe à la seconde
            self._pick(a)
            self.message.emit(tr("Deux pistes ne se lient pas entre elles : choisissez un signal ou une vidéo."))
            return
        self._pick(None)
        self.linkAsked.emit(a, b, not self.linked(a, b))

    def mouseMoveEvent(self, ev):
        it = self.at(ev.position())
        self.setCursor(Qt.PointingHandCursor if it is not None else Qt.ArrowCursor)
        if it is None:
            QToolTip.hideText()
            return
        mates = [x.name for x, _r in self.rects() if x is not it and self.linked(it, x)]
        QToolTip.showText(ev.globalPosition().toPoint(), f"{it.name}\n{self.describe(it)}"
                          + (f"\n{tr('lié à')} : {', '.join(mates)}" if mates else ""), self)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape and self.picked is not None:
            self._pick(None)
        else:
            super().keyPressEvent(ev)
