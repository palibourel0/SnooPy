"""Liens entre sources (Outils ▸ Liens entre sources…) : un bloc par source et par piste de scorage, en
trois colonnes (signaux ; vidéos et GPS ; scorage) ; un trait = liés, donc recalés ensemble.

Clic sur une source puis sur une autre : les lier, ou les délier si elles le sont déjà. Pistes de
scorage : on peut en choisir plusieurs (clic sur chacune, ou « Choisir des pistes »), puis cliquer sur
la source qu'elles suivent toutes. Une piste ne suit qu'une source à la fois."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QMenu, QMessageBox, QPushButton,
                               QScrollArea, QToolTip, QVBoxLayout, QWidget)

from ..core import timesync as TS
from .i18n import tr
from .theme import css, ink

COLORS = ("#7aa2f7", "#9ece6a", "#bb9af7", "#2ac3de", "#f7768e", "#73daca")      # un par ensemble lié
FREE = "#e0af68"                                                                    # scorage non lié
BOX_H, GAP, TOP, MARGIN = 38, 10, 30, 26


class LinkMap(QWidget):
    linkAsked = Signal(object, object, bool)          # source, autre source, lier (sinon délier)
    tracksAsked = Signal(object, object, bool)        # source, [pistes], lier (sinon délier)
    chosenChanged = Signal()
    message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rec = None
        self.picked = None                            # source cliquée en premier
        self.chosen = []                              # pistes de scorage choisies
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.ClickFocus)

    def set_recording(self, rec):
        if rec is not self.rec:
            self.picked, self.chosen = None, []
        self.rec = rec
        groups, others, tracks = self.columns()
        if not any(self.picked is x for x in groups + others):
            self.picked = None
        self.chosen = [t for t in tracks if any(t is x for x in self.chosen)]
        self.updateGeometry()
        self.setMinimumHeight(self.sizeHint().height())
        self.update()
        self._say()
        self.chosenChanged.emit()

    def choose(self, tracks):
        """Pistes choisies (bouton « Choisir des pistes ») ; la source cliquée est oubliée."""
        self.picked, self.chosen = None, list(tracks)
        self.update()
        self._say()
        self.chosenChanged.emit()

    # ------------------------------------------------------------------ contenu
    def columns(self):
        r = self.rec
        return ([], [], []) if r is None else (list(r.groups), list(r.videos) + list(r.gps), list(r.tracks))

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
            return {"Epoch": tr("États"), "Event": tr("Événements"), "Marker": tr("Marqueurs")}.get(x.kind, "")
        if any(x is g for g in self.rec.gps):
            return f"GPS, {len(x.t)} {tr('point(s)')}"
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
        mid = " / ".join([tr("Vidéos")] * bool(self.rec and self.rec.videos or not (self.rec and self.rec.gps))
                         + ["GPS"] * bool(self.rec and self.rec.gps))
        for c, t in enumerate((tr("Signaux"), mid, tr("Scorage"))):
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
        on = it is self.picked or any(it is t for t in self.chosen)
        pen = QPen(line, 3 if on else 1.5)
        if free:
            pen.setStyle(Qt.DashLine)
        fill = QColor(line)
        fill.setAlpha(70 if on else 28)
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
        if self.chosen:
            names = ", ".join(t.name for t in self.chosen[:4]) + (f"… ({len(self.chosen)})" if len(self.chosen) > 4 else "")
            txt = f"{names} : {tr('cliquez sur la source à suivre (signal, vidéo ou GPS), ou sur d’autres pistes pour les ajouter (Échap : annuler)')}"
        elif self.picked is not None:
            txt = f"{self.picked.name} : {tr('cliquez sur le bloc à lier ou à délier (Échap : annuler)')}"
        else:
            txt = tr("Cliquez sur un bloc, puis sur un autre, pour les lier ou les délier. Les blocs reliés sont recalés "
                     "ensemble ; un scorage non lié ne bouge pas. Plusieurs pistes de scorage : cliquez sur chacune, puis "
                     "sur la source.")
        self.message.emit(txt)

    def mousePressEvent(self, ev):
        if ev.button() != Qt.LeftButton or self.rec is None:
            return
        b = self.at(ev.position())
        if b is None:
            self.choose([])
        elif self.is_track(b):
            if self.picked is not None:               # source puis piste
                a, self.picked = self.picked, None
                self._ask(a, [b])
            elif any(b is t for t in self.chosen):
                self.choose([t for t in self.chosen if t is not b])
            else:
                self.choose(self.chosen + [b])
        elif self.chosen:                             # pistes puis source
            tracks, self.chosen = self.chosen, []
            self._ask(b, tracks)
        else:
            a, self.picked = self.picked, (b if self.picked is None else None)
            self.update()
            self._say()
            if a is not None and a is not b:
                self.linkAsked.emit(a, b, not self.linked(a, b))

    def _ask(self, src, tracks):
        self.choose([])
        self.tracksAsked.emit(src, tracks, not all(self.leader(t) is src for t in tracks))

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
        if ev.key() == Qt.Key_Escape and (self.picked is not None or self.chosen):
            self.choose([])
        else:
            super().keyPressEvent(ev)


class LinkDialog(QDialog):
    """Fenêtre non modale : le schéma, et des boutons pour lier beaucoup de pistes d'un coup.
    link_fn(source, autre source, lier) ; tracks_fn(source ou None, [pistes], lier)."""

    def __init__(self, ctx, link_fn, tracks_fn, parent=None):
        super().__init__(parent)
        self.ctx, self.tracks_fn = ctx, tracks_fn
        self._seen = None
        self.setWindowTitle(tr("Liens entre sources"))
        self.map = LinkMap()
        self.map.linkAsked.connect(link_fn)
        self.map.tracksAsked.connect(tracks_fn)
        self.map.chosenChanged.connect(self._buttons)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setWidget(self.map)
        info = QLabel()
        info.setWordWrap(True)
        info.setStyleSheet(css("color:#7f88b5;"))
        self.map.message.connect(info.setText)
        self.b_choose = QPushButton(tr("Choisir des pistes"))
        self.b_choose.setToolTip(tr("Choisir d'un coup plusieurs pistes de scorage (par type, non liées…)"))
        self.b_choose.setMenu(QMenu(self))
        self.b_choose.menu().aboutToShow.connect(self._fill_choose)
        self.b_link = QPushButton()
        self.b_link.setMenu(QMenu(self))
        self.b_link.menu().aboutToShow.connect(self._fill_link)
        row = QHBoxLayout()
        row.addWidget(self.b_choose)
        row.addWidget(self.b_link)
        row.addStretch()
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        row.addWidget(bb)
        lay = QVBoxLayout(self)
        lay.addWidget(area, 1)
        lay.addWidget(info)
        lay.addLayout(row)
        self.resize(860, 560)
        ctx.sync.changed.connect(self.refresh)
        ctx.recordingOpened.connect(self.refresh)
        ctx.recordingClosed.connect(self.refresh)
        ctx.tracksChanged.connect(self.refresh)
        self.refresh()

    def showEvent(self, ev):
        super().showEvent(ev)
        self.refresh()

    def refresh(self, *_):
        """Appelée aussi à chaque époque scorée : ne fait rien si les blocs et les liens sont les mêmes."""
        if self._seen is not None and not self.isVisible():
            return
        rec = self.ctx.rec
        seen = (id(rec), [(id(x), x.name, x.link) for c in self.map_columns(rec) for x in c])
        if seen != self._seen:
            self._seen = seen
            self.map.set_recording(rec)

    @staticmethod
    def map_columns(rec):
        return () if rec is None else (rec.groups, rec.videos, rec.gps, rec.tracks)

    # ------------------------------------------------------------------ plusieurs pistes
    def _buttons(self):
        n = len(self.map.chosen)
        self.b_link.setText(f"{tr('Lier les pistes choisies')} ({n})" if n else tr("Lier tout le scorage"))
        for b in (self.b_choose, self.b_link):
            b.setEnabled(bool(self.ctx.rec is not None and self.ctx.rec.tracks))

    def _fill_choose(self):
        m, tracks = self.b_choose.menu(), self.map.columns()[2]
        m.clear()
        sets = [(tr("Toutes"), tracks), (tr("Non liées"), [t for t in tracks if self.map.leader(t) is None])]
        sets += [(tr(lab), [t for t in tracks if t.kind == k])
                 for k, lab in (("Epoch", "États"), ("Event", "Événements"), ("Marker", "Marqueurs"))]
        for s in TS.linkable(self.ctx.rec):
            sets.append((f"{tr('Suivent')} {s.name}", [t for t in tracks if self.map.leader(t) is s]))
        for lab, sel in sets:
            if sel:
                m.addAction(f"{lab} ({len(sel)})", lambda sel=sel: self.map.choose(sel))
        if self.map.chosen:
            m.addSeparator()
            m.addAction(tr("Aucune"), lambda: self.map.choose([]))

    def _fill_link(self):
        from .sync import short_name
        m, rec = self.b_link.menu(), self.ctx.rec
        m.clear()
        for s in TS.linkable(rec):
            m.addAction(f"{tr('à')} {short_name(TS.source_key(rec, s))}", lambda s=s: self.link_many(s))
        m.addSeparator()
        m.addAction(tr("à aucune source (ne bouge plus)"), lambda: self.link_many(None))

    def link_many(self, src):
        """Pistes choisies, sinon toutes, liées à `src` (None : déliées). Sans choix, les pistes qui
        suivent déjà une autre source ne changent qu'après confirmation."""
        tracks = list(self.map.chosen)
        if not tracks:
            tracks = list(self.ctx.rec.tracks)
            others = [t for t in tracks if self.map.leader(t) not in (None, src)]
            if others:
                keep = self._ask_others(src, others, len(tracks) - len(others))
                if keep is None:
                    return
                if keep:
                    tracks = [t for t in tracks if not any(t is o for o in others)]
        self.map.choose([])
        if tracks:
            self.tracks_fn(src, tracks, src is not None)

    def _ask_others(self, src, others, n_free):
        """True : garder les liens actuels de `others` ; False : les remplacer ; None : annuler."""
        box = QMessageBox(QMessageBox.Question, tr("Liens entre sources"),
                          tr("Ces pistes suivent déjà une autre source :") + "\n"
                          + "\n".join(f"  {t.name} → {self.map.leader(t).name}" for t in others[:12])
                          + (f"\n  … ({len(others)})" if len(others) > 12 else ""), parent=self)
        if src is not None and n_free:
            keep = box.addButton(tr("Garder leurs liens"), QMessageBox.AcceptRole)
        else:
            keep = None
        change = box.addButton(tr("Les lier aussi") if src is not None else tr("Les délier"), QMessageBox.DestructiveRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        hit = box.clickedButton()
        return True if keep is not None and hit is keep else False if hit is change else None
