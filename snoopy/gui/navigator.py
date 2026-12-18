"""Navigateur global : toute la durée de l'enregistrement (tous les .bin, plusieurs jours).

Lignes (de haut en bas) :
  * hypnogramme de la 1re piste Epoch (couleurs des états) ;
  * une ligne par groupe d'acquisition : les fichiers collectés (trous visibles) ;
  * une ligne par groupe vidéo ;
  * des lignes d'aperçu au choix (clic droit > Ajouter une ligne) : temps-fréquence
    de toute la voie, ou n'importe quelle voie en courbe / code couleur
    (température, lumière...). Voir navrows.py.
La zone claire = fenêtre visible : la faire glisser = slider principal ; tirer
un bord l'étire (si la zone est trop étroite à l'écran, glisser la déplace :
Ctrl + glisser pour l'étirer).
Clic = centrer la vue ; molette = zoom de la timeline ; double-clic = tout voir.
"""
from __future__ import annotations

import os

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFontMetricsF, QPainter, QPen, QPicture
from PySide6.QtWidgets import QHBoxLayout, QToolButton, QVBoxLayout, QWidget

from .display import GROUP_COLORS
from .i18n import tr
from .timeaxis import TimeAxis
from .theme import ink


class RectsItem(pg.GraphicsObject):
    """Rectangles (x0, x1, y0, y1, couleur) dessinés dans une QPicture : très rapide."""

    def __init__(self):
        super().__init__()
        self.picture = QPicture()
        self._rect = QRectF()

    def set_rects(self, rects):
        self.picture = QPicture()
        p = QPainter(self.picture)
        p.setPen(Qt.NoPen)
        xs, ys = [], []
        for x0, x1, y0, y1, col in rects:
            p.setBrush(QBrush(QColor(col)))
            p.drawRect(QRectF(x0, y0, max(x1 - x0, 1e-9), y1 - y0))
            xs += [x0, x1]
            ys += [y0, y1]
        p.end()
        self._rect = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)) if xs else QRectF()
        self.prepareGeometryChange()
        self.update()

    def paint(self, p, *args):
        p.drawPicture(0, 0, self.picture)

    def boundingRect(self):
        return self._rect


class NavViewBox(pg.ViewBox):
    clicked = Signal(float)
    doubleClicked = Signal()

    def __init__(self):
        super().__init__(enableMenu=False)
        self.setMouseEnabled(x=True, y=False)

    menuRequested = Signal(float, float)

    def mouseClickEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            if ev.double():
                self.doubleClicked.emit()
            else:
                self.clicked.emit(self.mapSceneToView(ev.scenePos()).x())
            ev.accept()
        elif ev.button() == Qt.RightButton:
            pt = self.mapSceneToView(ev.scenePos())
            self.menuRequested.emit(pt.x(), pt.y())
            ev.accept()

    def wheelEvent(self, ev, axis=None):
        """Comme la fenêtre des voies : molette = déplacer (10 % de la largeur par cran),
        Ctrl + molette = zoom / dézoom autour de la souris."""
        d = ev.delta() / 120.0
        a, b = self.viewRange()[0]
        w = b - a
        if ev.modifiers() & Qt.ControlModifier:
            x = self.mapSceneToView(ev.scenePos()).x()
            f = 0.8 ** d
            na, nb = x - (x - a) * f, x + (b - x) * f
        else:
            s = -0.1 * d * w
            na, nb = a + s, b + s
        lim = self.state["limits"]["xLimits"]
        lo = lim[0] if lim[0] is not None else -float("inf")
        hi = lim[1] if lim[1] is not None else float("inf")
        if nb - na >= hi - lo:                       # dézoom maximal : tout l'enregistrement
            na, nb = lo, hi
        elif na < lo:                                # déplacement : garder la largeur, buter au bord
            na, nb = lo, lo + (nb - na)
        elif nb > hi:
            na, nb = hi - (nb - na), hi
        self.setXRange(na, nb, padding=0)
        ev.accept()

    drag_hook = None                       # fonction(ev) -> True si le glissé est pris (recalage)

    def mouseDragEvent(self, ev, axis=None):
        if ev.button() == Qt.LeftButton:
            if self.drag_hook is not None and self.drag_hook(ev):
                return
            super().mouseDragEvent(ev, axis=0)
        else:
            ev.ignore()


OVERLAP_COLOR = "#f7768e"
LABEL_W_MIN, LABEL_W_MAX = 92, 190  # px : colonne des noms (à gauche)
PX_UNIT = 16                       # px d'une rangée (ligne de piste) à la hauteur naturelle
SCALE_MIN = 0.6                    # panneau réduit : lignes jusqu'à 60 % de leur hauteur naturelle


def fmt_shift(s: float) -> str:
    """+12,345 s / −1 min 05,200 s"""
    sign = "−" if s < 0 else "+"
    a = abs(s)
    if a >= 60:
        m, r = divmod(a, 60)
        return f"{sign}{int(m)} min {r:06.3f} s".replace(".", ",")
    return f"{sign}{a:.3f} s".replace(".", ",")


class NavRegion(pg.LinearRegionItem):
    """Zone de la fenêtre visible. Sur un long enregistrement elle ne fait que
    quelques pixels et ses deux bords la recouvrent : on attrapait toujours un
    bord (= étirer). Ici, saisir un bord étire seulement si la zone est assez
    large à l'écran ; sinon le glissé déplace la fenêtre. Ctrl + glisser étire
    toujours (bord gauche si l'on tire vers la gauche, droit vers la droite)."""
    MIN_PX = 16                    # largeur à l'écran en dessous de laquelle un bord = déplacer

    def __init__(self, **kw):
        super().__init__(**kw)
        self._drag = None          # (mode, positions de départ, ligne étirée)
        for ln in self.lines:
            ln.mouseDragEvent = lambda ev, ln=ln: self._line_drag(ln, ev)

    def width_px(self) -> float:
        vb = self.getViewBox()
        if vb is None:
            return 1e9
        a, b = self.getRegion()
        pa, pb = vb.mapViewToDevice(pg.Point(a, 0)), vb.mapViewToDevice(pg.Point(b, 0))
        return abs(pb.x() - pa.x()) if pa is not None and pb is not None else 1e9

    def _x(self, scene_pos):
        return self.mapFromScene(scene_pos).x()

    def _line_drag(self, line, ev):
        if ev.button() != Qt.LeftButton:
            ev.ignore()
            return
        ev.accept()
        dx = self._x(ev.scenePos()) - self._x(ev.buttonDownScenePos())
        if ev.isStart():
            start = [ln.value() for ln in self.lines]
            ctrl = bool(ev.modifiers() & Qt.ControlModifier)
            if ctrl or self.width_px() >= self.MIN_PX:
                target = line
                if line is None or (ctrl and self.width_px() < self.MIN_PX):   # le sens du glissé choisit le bord
                    target = self.lines[0] if dx < 0 else self.lines[1]
                self._drag = ("edge", start, target)
            else:
                self._drag = ("move", start, None)
        if self._drag is None:
            return
        mode, start, target = self._drag
        self.blockLineSignal = True
        if mode == "move":
            for ln, s in zip(self.lines, start):
                ln.setValue(s + dx)
        else:
            i = self.lines.index(target)
            v = start[i] + dx
            v = min(v, start[1] - 1e-3) if i == 0 else max(v, start[0] + 1e-3)
            target.setValue(v)
        self.blockLineSignal = False
        self.prepareGeometryChange()
        self.sigRegionChanged.emit(self)
        if ev.isFinish():
            self._drag = None
            self.sigRegionChangeFinished.emit(self)

    def mouseDragEvent(self, ev):
        # Ctrl + glisser dans la zone : étirer aussi (vers le bord le plus proche du sens du glissé)
        if ev.button() == Qt.LeftButton and (ev.isStart() and ev.modifiers() & Qt.ControlModifier
                                             or (self._drag is not None and self._drag[0] == "edge")):
            self._line_drag(None, ev)
            return
        super().mouseDragEvent(ev)
        if ev.isFinish():                  # pyqtgraph n'émet pas la position finale
            self.sigRegionChanged.emit(self)


class _KeepOpenOnCheck(QObject):
    """Filtre d'événements d'un menu : un clic sur une case à cocher la bascule SANS fermer
    le menu (cocher / décocher plusieurs pistes d'affilée)."""

    def eventFilter(self, menu, ev):
        from PySide6.QtCore import QEvent
        if ev.type() == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton:
            a = menu.actionAt(ev.position().toPoint())
            if a is not None and a.isEnabled() and a.isCheckable() and a.menu() is None:
                a.trigger()
                return True
        return False


def keep_open_on_check(menu):
    """Les cases à cocher du menu ne le ferment plus (les autres entrées, si)."""
    f = _KeepOpenOnCheck(menu)
    menu.installEventFilter(f)
    menu._keep_open = f                               # (garder une référence)
    return menu


def pick_group_color(parent, ctx, group):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QColorDialog

    from .display import acq_color, set_group_color
    c = QColorDialog.getColor(QColor(acq_color(group, ctx.rec)), parent,
                              f"{tr('Couleur du groupe d acquisition')} {group.name}")
    if c.isValid():
        set_group_color(ctx, group, c.name())


def run_row_dialog(d):
    """Point d'entrée unique (remplaçable dans les tests hors écran)."""
    return d.exec()


class ScaleBox(pg.ViewBox):
    """Colonne d'échelle à droite (limites des lignes d'aperçu), réglable à la souris."""
    wheeled = Signal(float, float)                  # y, delta molette
    dragged = Signal(float, float, bool, bool)      # y de départ, dy, début, fin
    doubleClicked = Signal(float)
    rightClicked = Signal(float)

    def __init__(self):
        super().__init__(enableMenu=False)
        self.setMouseEnabled(x=False, y=False)
        self.setXRange(0, 1, padding=0)
        self.setCursor(Qt.SizeVerCursor)

    def wheelEvent(self, ev, axis=None):
        self.wheeled.emit(self.mapSceneToView(ev.scenePos()).y(), float(ev.delta()))
        ev.accept()

    def mouseDragEvent(self, ev, axis=None):
        if ev.button() != Qt.LeftButton:
            ev.ignore()
            return
        ev.accept()
        p0 = self.mapSceneToView(ev.buttonDownScenePos())
        p = self.mapSceneToView(ev.scenePos())
        self.dragged.emit(p0.y(), p.y() - p0.y(), ev.isStart(), ev.isFinish())

    def mouseClickEvent(self, ev):
        y = self.mapSceneToView(ev.scenePos()).y()
        if ev.button() == Qt.LeftButton and ev.double():
            self.doubleClicked.emit(y)
            ev.accept()
        elif ev.button() == Qt.RightButton:
            self.rightClicked.emit(y)
            ev.accept()


NAV_OPTIONS = [  # (clé, libellé, défaut)
    ("hyp_colors", "États (bandeau couleur)", True),
    ("hyp_steps", "États (escalier)", True),
    ("events", "Événements et marqueurs", True),
    ("files", "Fichiers de données (.bin)", True),
    ("videos", "Fichiers vidéo", True),
    ("gps", "Fichiers GPS", True),
    ("ygrid", "Sous-grille Y (temps-fréquence, courbes)", False),
]


GPS_GAP_S = 120.0                    # navigateur : trou entre deux positions GPS au-delà duquel la barre s'interrompt


def arrange_blocks(blocks, order):
    """Ordre vertical des lignes du navigateur. blocks : [(clé, x)] dans l'ordre par défaut ;
    clé = texte (« hyp:Nom », « track:Nom », « files:Groupe »…) ou objet (ligne d'aperçu).
    order : clés mémorisées, « nav » = emplacement de la ligne d'aperçu suivante (dans l'ordre
    de nav.rows). Une ligne absente de `order` (nouvelle) se place après celle qui la précède
    dans l'ordre par défaut."""
    if not order:
        return list(blocks)
    named = {k: b for b in blocks if isinstance((k := b[0]), str)}
    nav = iter([b for b in blocks if not isinstance(b[0], str)])
    out, used = [], set()
    for k in order:
        b = next(nav, None) if k == "nav" else named.get(k)
        if b is not None and id(b) not in used:
            out.append(b)
            used.add(id(b))
    for i, b in enumerate(blocks):
        if id(b) in used:
            continue
        pos = 0
        for prev in reversed(blocks[:i]):
            if id(prev) in used:
                pos = next(j for j, x in enumerate(out) if x is prev) + 1
                break
        out.insert(pos, b)
        used.add(id(b))
    return out


def moved_order(keys, src, dst, old_order=()):
    """Déplace la ligne n° src avant la ligne n° dst (0..len) -> (nouvel ordre mémorisé, lignes
    d'aperçu dans leur nouvel ordre). Les lignes masquées (dans old_order, pas dans keys)
    gardent leur place, après la ligne qui les précédait."""
    keys = list(keys)
    k = keys.pop(src)
    keys.insert(dst - 1 if dst > src else dst, k)
    new = ["nav" if not isinstance(x, str) else x for x in keys]
    old = list(old_order or [])
    for i, x in enumerate(old):
        if x == "nav" or x in new:
            continue
        prev = next((p for p in reversed(old[:i]) if p != "nav" and p in new), None)
        new.insert(new.index(prev) + 1 if prev is not None else 0, x)
    return new, [x for x in keys if not isinstance(x, str)]


class LabelAxis(pg.AxisItem):
    """Colonne des noms de lignes (à gauche) : glisser un nom vers le haut ou le bas =
    réordonner les lignes ; clic droit = menu de la ligne."""
    drag_hook = None                       # fonction(ev) -> True si le glissé est pris

    def mouseDragEvent(self, ev):
        if ev.button() == Qt.LeftButton and self.drag_hook is not None and self.drag_hook(ev):
            return
        ev.ignore()

    def mouseClickEvent(self, ev):
        if ev.button() == Qt.RightButton:
            super().mouseClickEvent(ev)
        else:
            ev.ignore()


class Navigator(QWidget):
    ROW_H = 1.0
    shiftRequested = Signal(object, object, float)   # groupe / caméra, fichier (ou None), recalage (s)
    lockToggled = Signal(object)                     # groupe / caméra
    shiftReset = Signal(object)                      # groupe / caméra : retour à l'origine
    linkRequested = Signal(object, object, bool)     # groupe, autre groupe, lier (sinon délier)
    undoSyncRequested = Signal()                     # annuler le dernier recalage (historique)
    videoRemoveRequested = Signal(object, object)    # caméra, fichier vidéo (None = toute la caméra)
    binRemoveRequested = Signal(object, object)      # groupe, segment .bin (None = tout le groupe)

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.vb = NavViewBox()
        self.taxis = TimeAxis(orientation="bottom")
        self.laxis = LabelAxis(orientation="left")
        self.laxis.drag_hook = self._label_drag
        self.laxis.setCursor(Qt.OpenHandCursor)
        self.laxis.setToolTip(tr("Glisser le nom d'une ligne vers le haut ou le bas pour la déplacer ; "
                                 "clic droit : menu de la ligne"))
        self.plot = pg.PlotWidget(viewBox=self.vb, axisItems={"bottom": self.taxis, "left": self.laxis})
        self.plot.hideButtons()
        self.plot.setMinimumHeight(70)
        self.plot.getPlotItem().getAxis("left").setWidth(LABEL_W_MIN)
        self.plot.getPlotItem().getAxis("left").setStyle(tickLength=0)
        # colonne d'échelle (à droite) : limites Y / couleur des lignes d'aperçu
        self.svb = ScaleBox()
        self.plot.getPlotItem().layout.addItem(self.svb, 2, 3)
        self.svb.setYLink(self.vb)
        self._scale_width(False)
        self.svb.setToolTip(tr("Limites de la ligne : glisser la poignée du haut = max, du bas = min, "
                               "le milieu = décaler ; molette = zoom ; double-clic = auto ; clic droit = saisir"))
        self.svb.wheeled.connect(self._scale_wheel)
        self.svb.dragged.connect(self._scale_drag)
        self.svb.doubleClicked.connect(self._scale_auto)
        self.svb.rightClicked.connect(self._scale_edit)
        self._drag = None
        self.rects = RectsItem()
        self.plot.addItem(self.rects)
        # recalage : fantôme de la ligne glissée + décalage affiché
        self.ghost = RectsItem()
        self.ghost.setZValue(8)
        self.ghost.setOpacity(0.75)
        self.ghost.hide()
        self.plot.addItem(self.ghost, ignoreBounds=True)
        self.ghost_txt = pg.TextItem("", color=ink("#ff9e64"), anchor=(0, 1))
        self.ghost_txt.setZValue(9)
        self.ghost_txt.hide()
        self.plot.addItem(self.ghost_txt, ignoreBounds=True)
        self._sdrag = None
        self._sync_rows = []                 # (y0, y1, groupe / caméra, [(x0, x1, fichier)])
        self.vb.drag_hook = self._shift_drag
        from .hypnoplot import HypnoItem
        self.hyp_item = HypnoItem()
        self.plot.addItem(self.hyp_item)
        self.hyp_items = [self.hyp_item]          # un hypnogramme chiffré par piste d'époques affichée
        self.hidden_tracks = set()                # noms des pistes de scorage masquées (mémorisé avec la vue)
        self.heights = {}                         # hauteur des lignes en px ({clé: px}, voir row_keys)
        self.region = NavRegion(brush=pg.mkBrush(255, 255, 255, 40),
                                          hoverBrush=pg.mkBrush(255, 255, 255, 70),
                                          pen=pg.mkPen(ink("#ff9e64"), width=1))
        self.region.setZValue(10)
        self.plot.addItem(self.region)
        self.cursor = pg.InfiniteLine(angle=90, pen=pg.mkPen(ink("#2ac3de"), width=1, style=Qt.DashLine))
        self.cursor.setZValue(40)          # devant les lignes d'aperçu (spectrogramme z=1, courbes z=3), la zone…
        self.plot.addItem(self.cursor, ignoreBounds=True)
        self._sync = False
        self.rows = []                      # RowRenderer (lignes d'aperçu)
        self.order = []                     # ordre vertical des lignes (voir arrange_blocks), mémorisé avec la vue
        self._blocks = []                   # (clé, y haut, y bas) des lignes dessinées
        self._ldrag = None                  # glissé d'une ligne (réordonner)
        self.drop_line = pg.InfiniteLine(angle=0, pen=pg.mkPen(ink("#ff9e64"), width=2))
        self.drop_line.setZValue(50)
        self.drop_line.hide()
        self.plot.addItem(self.drop_line, ignoreBounds=True)
        self._scale = 1.0                   # étirement de TOUTES les lignes quand le panneau est agrandi
        self._units = 0.0                   # rangées à la hauteur naturelle (somme des lignes)

        prev_b, next_b = QToolButton(text="◀"), QToolButton(text="▶")
        prev_b.setToolTip(tr("Fichier précédent (PgUp)"))
        next_b.setToolTip(tr("Fichier suivant (PgDn)"))
        prev_b.clicked.connect(lambda: self.jump_file(-1))
        next_b.clicked.connect(lambda: self.jump_file(+1))
        side = QVBoxLayout()
        side.addWidget(prev_b)
        side.addWidget(next_b)
        side.addStretch()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.plot, 1)
        lay.addLayout(side)

        self.region.sigRegionChanged.connect(self._region_moved)
        self.vb.clicked.connect(self._center_on)
        self.vb.doubleClicked.connect(self.show_all)
        self.vb.menuRequested.connect(self._menu)
        from PySide6.QtWidgets import QSizePolicy
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        ctx.recordingOpened.connect(self._on_open)
        ctx.viewChanged.connect(self._on_view)
        ctx.cursorMoved.connect(self.cursor.setValue)
        ctx.tracksChanged.connect(self._draw)
        ctx.settingsChanged.connect(self._draw)
        from PySide6.QtCore import QTimer
        self._redraw = QTimer(self, singleShot=True, interval=250)
        self._redraw.timeout.connect(self._draw)
        ctx.scoring.changed.connect(self._redraw.start)
        ctx.scoring.activeChanged.connect(self._redraw.start)
        self._zoom = QTimer(self, singleShot=True, interval=150)
        self._zoom.timeout.connect(self._after_zoom)
        self.vb.sigXRangeChanged.connect(self._timeline_changed)
        self._resize = QTimer(self, singleShot=True, interval=60)
        self._resize.timeout.connect(self._rescale)
        self.vb.sigResized.connect(lambda *_: self._resize.start())
        ctx.pyramidReady.connect(self._on_pyramid)

    # ------------------------------------------------------------------
    def _on_open(self, rec):
        self.hidden_tracks = set()                # rétabli ensuite depuis la vue mémorisée
        self.heights = {}                         # idem (hauteurs des lignes en px)
        self.order = []                           # idem (ordre des lignes)
        for rr in self.rows:
            rr.stop()
            rr.clear()
        self.rows = []
        self.taxis.set_start(rec.start)
        self._draw()
        self.vb.setLimits(xMin=-0.02 * rec.duration, xMax=rec.duration * 1.02)
        self.show_all()
        self._on_view(self.ctx.t0, self.ctx.t1)

    def show_all(self):
        if self.ctx.rec is not None:
            self.vb.setXRange(0, self.ctx.rec.duration, padding=0)     # les lignes touchent leur échelle (à droite)

    def file_starts(self):
        """Débuts (s) de tous les fichiers d'acquisition, triés et dédoublonnés."""
        rec = self.ctx.rec
        s = sorted({round(seg.start_sample / g.fs, 3) for g in rec.groups for seg in g.segments})
        return s or [0.0]

    def jump_file(self, step):
        t0, t1 = self.ctx.t0, self.ctx.t1
        w = t1 - t0
        starts = np.array(self.file_starts())
        if step > 0:
            nxt = starts[starts > t0 + 1e-6]
            t = nxt[0] if len(nxt) else None
        else:
            prv = starts[starts < t0 - 1e-6]
            t = prv[-1] if len(prv) else None
        if t is not None:
            self.ctx.set_view(t, t + w)

    # --- options d'affichage (mémorisées)
    def opt(self, key):
        from PySide6.QtCore import QSettings
        d = next(x[2] for x in NAV_OPTIONS if x[0] == key)
        return QSettings("SnooPy", "SnooPy").value(f"nav/{key}", d, type=bool)

    def set_opt(self, key, on):
        from PySide6.QtCore import QSettings
        QSettings("SnooPy", "SnooPy").setValue(f"nav/{key}", bool(on))
        self._draw()

    # --- hauteur des lignes (px à la hauteur naturelle ; le panneau étiré les agrandit toutes
    # dans la même proportion : Hauteur des lignes… les règle en relatif, ×1 = hauteur par défaut)
    def units(self, key, default):
        px = (self.heights or {}).get(key) if key else None
        return max(0.25, float(px) / PX_UNIT) if px else default

    def row_keys(self):
        """[(clé, libellé, px par défaut)] des lignes présentes dans le navigateur."""
        from .hypnoplot import hypno_levels
        rec = self.ctx.rec
        if rec is None:
            return []
        out = []
        shown = [t for t in rec.tracks if t.name not in self.hidden_tracks]
        for t in shown:
            if t.kind == "Epoch":
                if self.opt("hyp_colors"):
                    out.append((f"hyp:{t.name}", f"{t.name} — {tr('bandeau')}", PX_UNIT))
                if self.opt("hyp_steps"):
                    out.append((f"steps:{t.name}", f"{t.name} — {tr('marches')}",
                                round(PX_UNIT * max(2.0, 0.8 * max(2, len(hypno_levels(t)))))))
        for i, rr in enumerate(self.rows):                # lignes d'aperçu (hauteur gardée dans la ligne)
            out.append((f"nav:{i}", f"{rr.row.name or rr.label()} — {tr('aperçu')}",
                        PX_UNIT * {"tf": 4, "curve": 2, "color": 1}.get(rr.row.kind, 2)))
        for t in shown:
            if t.kind in ("Event", "Marker"):
                out.append((f"track:{t.name}", t.name, PX_UNIT))
        if self.opt("files") and rec.groups:
            out.append(("files", tr("Fichiers de données (chaque groupe)"), PX_UNIT))
        if self.opt("videos") and rec.videos:
            out.append(("videos", tr("Vidéos (chaque caméra)"), PX_UNIT))
        if self.opt("gps") and getattr(rec, "gps", None):
            out.append(("gps", tr("GPS (chaque trace)"), PX_UNIT))
        return out

    def height_px(self, key, default):
        """Hauteur actuelle (px) d'une ligne de row_keys()."""
        if key.startswith("nav:"):
            i = int(key[4:])
            return int(round(self.rows[i].row.height * PX_UNIT)) if i < len(self.rows) else default
        return int(self.heights.get(key, default))

    def set_height(self, key, px, default=None):
        if key.startswith("nav:"):                        # ligne d'aperçu : hauteur dans la ligne (nav_rows)
            i = int(key[4:])
            if i < len(self.rows):
                self.rows[i].row.height = max(0.25, float(px if px is not None else default) / PX_UNIT)
                self._draw()
                self.grow()
                self.rows_changed()
            return
        if px is None or (default is not None and int(round(px)) == int(default)):
            self.heights.pop(key, None)
        else:
            self.heights[key] = int(round(px))
        self._draw()
        self.grow()

    def heights_dialog(self):
        HeightsDialog(self).exec()

    def set_track_shown(self, name, on):
        (self.hidden_tracks.discard if on else self.hidden_tracks.add)(name)
        self._draw()

    def fill_options_menu(self, m):
        """Seulement ce qui existe dans l'enregistrement : une case par piste de scorage
        (hypnogrammes, événements, marqueurs), le style d'hypnogramme s'il y a des pistes
        d'époques, les fichiers, les vidéos s'il y en a."""
        rec = self.ctx.rec
        tracks = list(rec.tracks) if rec is not None else []
        kinds = {"Epoch": tr("états"), "Event": tr("événements"), "Marker": tr("marqueurs")}

        def check(label, checked, slot):
            a = m.addAction(label)
            a.setCheckable(True)
            a.setChecked(checked)
            # signal « toggled » explicite : addAction(texte, lambda on: …) ne transmet pas l'état coché
            a.toggled.connect(slot)
        if tracks:
            m.addSection(tr("Pistes de scorage"))
            for t in tracks:
                check(f"{t.name}  ({kinds.get(t.kind, t.kind)})", t.name not in self.hidden_tracks,
                      lambda on, n=t.name: self.set_track_shown(n, on))
        avail = {"hyp_colors": any(t.kind == "Epoch" for t in tracks),
                 "hyp_steps": any(t.kind == "Epoch" for t in tracks),
                 "files": bool(rec is not None and rec.groups),
                 "videos": bool(rec is not None and rec.videos),
                 "gps": bool(rec is not None and getattr(rec, "gps", None)),
                 "ygrid": bool(self.rows)}
        keys = [(k, lbl) for k, lbl, _d in NAV_OPTIONS if avail.get(k)]
        if keys:
            m.addSection(tr("Afficher"))
            for key, label in keys:
                check(tr(label), self.opt(key), lambda on, key=key: self.set_opt(key, on))
        if rec is not None:
            m.addAction(tr("Hauteur des lignes…"), self.heights_dialog)
        return m

    def _menu(self, x=0.0, y=0.0):
        from PySide6.QtGui import QCursor
        from PySide6.QtWidgets import QMenu
        m = keep_open_on_check(QMenu(self))         # pistes : plusieurs cases d'affilée
        grp = next((g for a, b, g in getattr(self, "_grp_rows", []) if a <= y <= b), None)
        if grp is not None:
            m.addSection(f"{tr('Groupe d acquisition')} {grp.name}")
            m.addAction(tr("Couleur du groupe…"), lambda: pick_group_color(self, self.ctx, grp))
        sr = self.sync_row_at(y)
        if sr is not None:
            self._fill_sync_menu(m, sr, x)
        rr = self.row_at(y)
        if rr is not None:
            i = self.rows.index(rr)
            m.addSection(rr.tooltip())
            m.addAction(tr("Modifier…"), lambda: self.edit_row(rr))
            if rr.row.uses_tf():
                m.addAction(tr("Recalculer le temps-fréquence"), lambda: self.recompute(rr))
            a = m.addAction(tr("Monter"), lambda: self.move_row(rr, -1))
            a.setEnabled(i > 0)
            a = m.addAction(tr("Descendre"), lambda: self.move_row(rr, 1))
            a.setEnabled(i < len(self.rows) - 1)
            m.addAction(tr("Supprimer la ligne"), lambda: self.remove_row(rr))
        m.addSection(tr("Lignes d'aperçu"))
        m.addAction(tr("Ajouter une ligne…"), self.add_row)
        a = m.addAction(tr("Ordre des lignes par défaut"), self.reset_order)
        a.setEnabled(bool(self.order))
        a.setToolTip(tr("Glisser le nom d'une ligne vers le haut ou le bas pour la déplacer ; "
                        "clic droit : menu de la ligne"))
        m.addSection(tr("Afficher dans le navigateur"))
        self.fill_options_menu(m)
        m.exec(QCursor.pos())

    # ------------------------------------------------------------------ recalage (resynchronisation)
    @staticmethod
    def _shifted(target, files):
        return bool(getattr(target, "shift", 0.0)) or getattr(target, "scale", 1.0) != 1.0             or any(getattr(f, "shift", 0.0) or getattr(f, "scale", 1.0) != 1.0 for f in files)

    def _sync_label(self, target, name, files):
        lock = "🔒" if getattr(target, "locked", True) else "🔓"
        link = " 🔗" if getattr(target, "link", "") else ""
        return f"{lock} {name}{' Δ' if self._shifted(target, files) else ''}{link}"

    def _fit_labels(self, ticks):
        """Colonne des noms à la largeur du plus long (bornée) ; au-delà, nom raccourci par le milieu.
        pyqtgraph n'affiche pas du tout une étiquette plus large que la colonne."""
        fm = QFontMetricsF(self.laxis.style.get("tickFont") or self.laxis.font())
        margin = self.laxis.style["tickTextOffset"][0] + 4
        need = max((fm.horizontalAdvance(s) for _y, s in ticks), default=0.0) + margin
        w = int(np.ceil(min(LABEL_W_MAX, max(LABEL_W_MIN, need))))
        if w != self.laxis.width():
            self.laxis.setWidth(w)
        return [(y, fm.elidedText(s, Qt.ElideMiddle, w - margin)) for y, s in ticks]

    def sync_row_at(self, y):
        return next((r for r in self._sync_rows if r[0] <= y <= r[1]), None)

    @staticmethod
    def _file_at(row, x):
        return next((f for a, b, f in row[3] if a <= x < b), None)

    def _shift_drag(self, ev):
        """Glisser une ligne déverrouillée = la recaler (Maj : seulement le fichier saisi)."""
        if ev.isStart():
            p = self.vb.mapSceneToView(ev.buttonDownScenePos())
            row = self.sync_row_at(p.y())
            if row is None or getattr(row[2], "locked", True):
                return False
            one = self._file_at(row, p.x()) if ev.modifiers() & Qt.ShiftModifier else None
            if ev.modifiers() & Qt.ShiftModifier and one is None:
                return False
            holder = one if one is not None else row[2]
            spans = [(a, b) for a, b, f in row[3] if one is None or f is one]
            # tout ce qui dépend du groupe bouge avec lui : groupes liés, lignes d'aperçu de ses
            # voies, pistes de scorage (premier groupe)
            self.ghost.set_rects([(a, b, row[0], row[1], row[4]) for a, b in spans]
                                 + self._dependent_rects(row[2], one, spans))
            self.ghost.setPos(0, 0)
            self.ghost.show()
            self.ghost_txt.show()
            self._sdrag = (row, one, p.x(), float(getattr(holder, "shift", 0.0) or 0.0))
        if self._sdrag is None:
            return False
        ev.accept()
        row, one, x0, base = self._sdrag
        dx = self.vb.mapSceneToView(ev.scenePos()).x() - x0
        self.ghost.setPos(dx, 0)
        name = getattr(row[2], "name", "")
        self.ghost_txt.setText(f"{name}{' (' + tr('fichier') + ')' if one is not None else ''} : {fmt_shift(dx)}"
                               f"   → {tr('recalage')} {fmt_shift(base + dx)}")
        self.ghost_txt.setPos(self.vb.mapSceneToView(ev.scenePos()).x(), row[1])
        if ev.isFinish():
            self._sdrag = None
            self.ghost.hide()
            self.ghost_txt.hide()
            if abs(dx) > 1e-6:
                self.shiftRequested.emit(row[2], one, base + dx)
        return True

    def _dependent_rects(self, target, one, spans):
        """Rectangles fantômes des lignes qui suivent un recalage de `target` (aperçu du glissé)."""
        from ..core.timesync import linked_sources, source_key
        rec = self.ctx.rec
        if rec is None:
            return []
        groups = [target] + (linked_sources(rec, target) if one is None else [])
        out = []
        for y0, y1, g, fl, col in self._sync_rows:
            if g is not target and any(g is x for x in groups):
                out += [(a, b, y0, y1, col) for a, b, _f in fl]
        faint = ink("#7aa2f7")
        moved = {source_key(rec, g) for g in groups}
        follow = {t.name for t in rec.tracks if t.link in moved}
        for key, top, bot in self._blocks:
            if isinstance(key, str):
                if key.startswith(("hyp:", "steps:", "track:")) and key.partition(":")[2] in follow:
                    out.append((0.0, rec.duration, bot, top, faint))     # scorage lié à une source déplacée
                continue
            try:
                ch = key.channel()
            except Exception:  # noqa: BLE001
                ch = None
            g = getattr(ch, "group", None)
            if g is not None and any(g is x for x in groups):
                own = spans if g is target else [(a, b) for y0, y1, gg, fl, c in self._sync_rows
                                                 if gg is g for a, b, _f in fl]
                out += [(a, b, bot, top, faint) for a, b in own]
        return out

    def _ask_shift(self, target, one=None):
        from PySide6.QtWidgets import QInputDialog
        holder = one if one is not None else target
        what = os.path.basename(getattr(one, "path", "")) if one is not None else target.name
        v, ok = QInputDialog.getDouble(self, tr("Recalage"),
                                       f"{what}\n{tr('Recalage par rapport à la position d origine (s) :')}",
                                       float(getattr(holder, "shift", 0.0) or 0.0), -1e8, 1e8, 3)
        if ok:
            self.shiftRequested.emit(target, one, v)

    def _fill_sync_menu(self, m, row, x):
        target, files = row[2], [f for _a, _b, f in row[3]]
        is_video = not hasattr(target, "segments")
        if is_video:
            m.addSection(f"{tr('Caméra')} {target.name}")
        locked = getattr(target, "locked", True)
        m.addAction(tr("Déverrouiller pour recaler (glisser la ligne)") if locked else tr("Verrouiller"),
                    lambda: self.lockToggled.emit(target))
        m.addAction(f"{tr('Recalage du groupe…')}  ({fmt_shift(target.shift)})", lambda: self._ask_shift(target))
        one = self._file_at(row, x)
        if one is not None:
            m.addAction(f"{tr('Recalage du fichier')} {os.path.basename(one.path)[:40]}…  "
                        f"({fmt_shift(getattr(one, 'shift', 0.0))})", lambda: self._ask_shift(target, one))
        m.addAction(tr("Synchronisation…"), self.ctx.sync.dialogRequested.emit)
        rec = self.ctx.rec
        m.addAction(tr("Liens entre sources…"), self.ctx.sync.linksRequested.emit)
        if rec is not None and len(rec.groups) + len(rec.videos) + len(rec.gps) + len(rec.tracks) > 1:
            from .sync import fill_link_menu
            fill_link_menu(m.addMenu(tr("Lier à (recalés ensemble)")), rec, target, self.linkRequested.emit)
        if not is_video and getattr(target, "scale", 1.0) != 1.0:
            m.addAction(f"{tr('Dérive corrigée')} : {(target.scale - 1) * 3600:+.3f} s/h").setEnabled(False)
        a = m.addAction(tr("Revenir à la position d'origine"), lambda: self.shiftReset.emit(target))
        a.setEnabled(self._shifted(target, files))
        last = self.ctx.sync.undo[-1] if self.ctx.sync.undo else None
        a = m.addAction(tr("Annuler le dernier recalage") + (f"  ({last['label'][:50]})" if last else ""),
                        self.undoSyncRequested.emit)
        a.setEnabled(last is not None)
        from .timeaxis import fmt_clock
        ov = target.overlaps()
        if ov:
            sub = m.addMenu(f"⚠ {len(ov)} {tr('superposition(s) de fichiers')}")
            for a_, b_ in ov[:30]:
                sub.addAction(f"{fmt_clock(self.ctx.rec.start, a_)}  ({b_ - a_:.3f} s)", lambda a_=a_: self.ctx.set_view(
                                  a_ - (self.ctx.t1 - self.ctx.t0) / 2, a_ + (self.ctx.t1 - self.ctx.t0) / 2))
        # caméra déverrouillée : on peut retirer une vidéo (ou la caméra) de l'enregistrement
        if is_video and not locked:
            m.addSeparator()
            if one is not None:
                m.addAction(f"✕ {tr('Retirer la vidéo')} {os.path.basename(one.path)[:40]}…",
                            lambda: self.videoRemoveRequested.emit(target, one))
            m.addAction(f"✕ {tr('Retirer la caméra')} {target.name} ({len(files)} {tr('vidéo(s)')})…",
                        lambda: self.videoRemoveRequested.emit(target, None))
        # groupe déverrouillé : on peut retirer un fichier .bin (ou le groupe) de l'enregistrement
        if not is_video and not locked and self.ctx.rec is not None:
            n_all = sum(len(g.segments) for g in self.ctx.rec.groups)
            m.addSeparator()
            if one is not None:
                a = m.addAction(f"✕ {tr('Retirer le fichier')} {os.path.basename(one.path)[:40]}…",
                                lambda: self.binRemoveRequested.emit(target, one))
                a.setEnabled(n_all > 1)
            a = m.addAction(f"✕ {tr('Retirer le groupe')} {target.name} ({len(files)} {tr('fichier(s)')})…",
                            lambda: self.binRemoveRequested.emit(target, None))
            a.setEnabled(n_all > len(files))

    # ------------------------------------------------------------------ échelle (colonne de droite)
    def _scale_width(self, on, width=78):
        w = width if on else 0
        self.svb.setMinimumWidth(w)
        self.svb.setMaximumWidth(w)
        self.svb.setVisible(on)

    def _scale_wheel(self, y, delta):
        rr = self.row_at(y)
        if rr is None:
            return
        lo, hi = rr.levels()
        frac = min(1.0, max(0.0, (y - rr.y0) / max(1e-9, rr.y1 - rr.y0)))
        v = lo + frac * (hi - lo)
        f = 0.85 ** (delta / 120.0)
        rr.apply_levels((v - (v - lo) * f, v + (hi - v) * f))

    def _scale_drag(self, y0, dy, start, finish):
        """Glisser dans la colonne d'échelle d'une courbe : près du haut = déplace le
        max seul, près du bas = le min seul, au milieu = décale les deux."""
        if start or self._drag is None:
            rr = self.row_at(y0)
            mode = "shift"
            if rr is not None and rr.row.kind == "curve":
                frac = (y0 - rr.y0) / max(1e-9, rr.y1 - rr.y0)
                mode = "hi" if frac >= 0.75 else "lo" if frac <= 0.25 else "shift"
            self._drag = (rr, rr.levels(), mode) if rr is not None else None
        if self._drag is None:
            return
        rr, (lo, hi), mode = self._drag
        span = hi - lo
        h = max(1e-9, rr.y1 - rr.y0)
        if mode == "shift":
            sh = -dy / h * span
            rr.apply_levels((lo + sh, hi + sh))
        else:
            # la poignée suit la souris : valeur sous la souris dans l'échelle de départ
            dv = dy / (0.88 * h) * span
            eps = 0.02 * max(abs(span), 1e-30)          # écart minimal entre min et max
            if mode == "hi":
                rr.apply_levels((lo, max(hi + dv, lo + eps)))
            else:
                rr.apply_levels((min(lo + dv, hi - eps), hi))
        if finish:
            self._drag = None
            self.rows_changed()

    def _scale_auto(self, y):
        rr = self.row_at(y)
        if rr is not None:
            rr.apply_levels(None)
            self.rows_changed()

    def _scale_edit(self, y):
        rr = self.row_at(y)
        if rr is not None:
            self.edit_row(rr)

    # ------------------------------------------------------------------ ordre vertical des lignes
    def block_at(self, y):
        return next((i for i, (_k, top, bot) in enumerate(self._blocks) if bot <= y <= top), None)

    def _drop_index(self, y):
        """Emplacement (0..n) le plus proche de y : nombre de lignes dont le milieu est au-dessus."""
        return sum(1 for _k, top, bot in self._blocks if (top + bot) / 2 > y)

    def _label_drag(self, ev):
        """Glisser le nom d'une ligne (colonne de gauche) = la déplacer verticalement ; seule la
        ligne fantôme et le trait d'insertion bougent pendant le glissé (rien n'est recalculé)."""
        y = self.vb.mapSceneToView(ev.scenePos()).y()
        if ev.isStart():
            y0 = self.vb.mapSceneToView(ev.buttonDownScenePos()).y()
            i = self.block_at(y0)
            if i is None or len(self._blocks) < 2:
                return False
            _k, top, bot = self._blocks[i]
            a, b = self.vb.viewRange()[0]
            self.ghost.set_rects([(a, b, bot, top, ink("#7aa2f7"))])
            self.ghost.setOpacity(0.35)
            self.ghost.setPos(0, 0)
            self.ghost.show()
            self._ldrag = (i, y0)
            self.laxis.setCursor(Qt.ClosedHandCursor)
        if self._ldrag is None:
            return False
        ev.accept()
        src, y0 = self._ldrag
        self.ghost.setPos(0, y - y0)
        dst = self._drop_index(y)
        edge = self._blocks[dst - 1][2] if dst > 0 else self._blocks[0][1]
        self.drop_line.setValue(edge)
        self.drop_line.setVisible(dst not in (src, src + 1))
        if ev.isFinish():
            self._ldrag = None
            self.ghost.hide()
            self.ghost.setOpacity(0.75)
            self.drop_line.hide()
            self.laxis.setCursor(Qt.OpenHandCursor)
            if dst not in (src, src + 1):
                self.move_block(src, dst)
        return True

    def move_block(self, src, dst):
        """Déplace la ligne n° src avant la ligne n° dst (indices de l'ordre affiché)."""
        keys = [k for k, _t, _b in self._blocks]
        if not (0 <= src < len(keys)) or not (0 <= dst <= len(keys)):
            return
        self.order, rows = moved_order(keys, src, dst, self.order)
        self.rows = rows + [rr for rr in self.rows if rr not in rows]
        self._draw()
        self.rows_changed()

    def reset_order(self):
        self.order = []
        self._draw()
        self.rows_changed()

    # ------------------------------------------------------------------ lignes d'aperçu
    def row_at(self, y):
        return next((rr for rr in self.rows if rr.y0 <= y <= rr.y1), None)

    def add_row(self, kind=None, lane=None):
        from .navrows import NavRow, NavRowDialog
        if self.ctx.rec is None:
            return None
        row = None
        if kind or lane:
            row = NavRow(kind=kind or "tf")
            if lane is not None:
                row.spec, row.name = lane.traces[0].spec, lane.name
            row.height = {"tf": 4, "curve": 2, "color": 1}[row.kind]
        d = NavRowDialog(self.ctx, row, self)
        if not d.exec():
            return None
        return self.insert_row(d.result_row())

    def insert_row(self, row):
        from .navrows import RowRenderer
        rr = RowRenderer(self, row)
        self.rows.append(rr)
        self._draw()
        self.grow()
        self.rows_changed()
        return rr

    def grow(self):
        """Agrandit le dock du navigateur à sa hauteur naturelle (s'il est plus petit)."""
        from PySide6.QtWidgets import QDockWidget, QMainWindow
        dock, win = self.parent(), self.window()
        if isinstance(dock, QDockWidget) and isinstance(win, QMainWindow) and not dock.isFloating():
            if self.height() < self._h:
                win.resizeDocks([dock], [self._h + 24], Qt.Vertical)

    def edit_row(self, rr):
        """Modifie une ligne : chaque changement est appliqué en direct (Annuler rétablit)."""
        from .navrows import NavRow, NavRowDialog
        orig = rr.row.to_json()
        d = NavRowDialog(self.ctx, rr.row, self, auto_levels=rr.auto_levels)
        t = QTimer(d, singleShot=True, interval=400)

        def preview():
            if rr not in self.rows:
                return
            new = NavRow.from_json(d.result_row().to_json())
            old_path = rr.tf_path() if rr.row.uses_tf() else None
            rr.row = new
            if new.uses_tf() and rr.tf_path() != old_path:
                rr.stop()                       # réglages TF changés : ancien calcul annulé
            rr.data = None
            self._draw()
        self._preview = preview
        d.changed.connect(t.start)
        t.timeout.connect(preview)
        ok = run_row_dialog(d)
        t.stop()
        if rr not in self.rows:
            return
        if ok:
            preview()
            self.rows_changed()
        else:
            rr.stop()
            rr.row = NavRow.from_json(orig)
            rr.data = None
            self._draw()

    def recompute(self, rr):
        p = rr.tf_path()
        rr.tf = None
        if p and os.path.isfile(p):
            try:
                os.remove(p)
            except OSError:
                pass
        self._draw()

    def move_row(self, rr, step):
        i = self.rows.index(rr)
        j = min(max(0, i + step), len(self.rows) - 1)
        self.rows.insert(j, self.rows.pop(i))
        self._draw()
        self.rows_changed()

    def remove_row(self, rr):
        rr.stop()
        rr.clear()
        self.rows.remove(rr)
        self._draw()
        self.rows_changed()

    def rows_changed(self):
        """Les lignes d'aperçu sont mémorisées avec l'affichage (session)."""
        self.ctx.status.emit(tr("Lignes du navigateur modifiées (mémorisées avec l'affichage)"))

    def rows_to_json(self):
        return [rr.row.to_json() for rr in self.rows]

    def set_rows(self, data):
        from .navrows import NavRow, RowRenderer
        for rr in self.rows:
            rr.stop()
            rr.clear()
        self.rows = []
        for d in data or []:
            try:
                self.rows.append(RowRenderer(self, NavRow.from_json(d)))
            except Exception as e:      # noqa: BLE001
                print(f"[navigateur] ligne ignorée : {e}")
        self._draw()
        if self.rows:
            QTimer.singleShot(0, self.grow)

    def row_status_changed(self):
        if not self._redraw.isActive():
            self._redraw.start()

    def redraw_rows(self):
        self._draw()

    def _px(self):
        return max(200, int(self.vb.width() or 800))

    def _refetch(self):
        """Zoom / déplacement de la timeline : recalcule ce qui dépend de la partie
        visible (hypnogramme au pixel, lignes de signal), en UNE seule passe — une
        ligne ajoutée pendant un zoom est recalculée quand on dézoome ou se déplace."""
        rec = self.ctx.rec
        if rec is None:
            return
        a, b = self.vb.viewRange()[0]
        a, b = max(0.0, a), min(rec.duration, b)
        if b <= a:
            return
        npx = self._px()
        tol = 0.05 * (b - a)

        def stale(sp):
            return sp is None or abs(sp[0] - a) > tol or abs(sp[1] - b) > tol or sp[2] != npx
        changed = stale(getattr(self, "_hyp_span", None))
        for rr in self.rows:
            if rr.row.uses_tf():
                if rr.row.kind != "tf":
                    changed = True          # séries de bande : réduites à la partie visible
                continue
            if stale(rr.data_span):
                rr.data = None              # recalculée sur la nouvelle partie visible
                changed = True
        if changed:
            self._draw()

    def _on_pyramid(self, *_):
        for rr in self.rows:
            if not rr.row.uses_tf():
                rr.data = None
        if self.rows:
            self._redraw.start()

    def _rescale(self):
        """Panneau agrandi (ou réduit) : toutes les lignes (hypnogrammes, aperçus, pistes,
        fichiers...) suivent la hauteur, dans la même proportion."""
        if self._units <= 0:
            return
        units = max(1.0, (self.vb.height() - 2) / PX_UNIT)
        sc = max(SCALE_MIN, units / self._units)
        if abs(sc - self._scale) > 0.02 * self._scale:
            self._scale = sc
            self._draw(rescale=False)

    def _draw(self, rescale=True):
        rec = self.ctx.rec
        if rec is None:
            return
        rects, ticks = [], []
        row = 0

        def lane(label, key=None):
            """Une ligne de `units` rangées (1 rangée = PX_UNIT px à la hauteur naturelle)."""
            nonlocal row
            u = self.units(key, 1.0) * self._scale
            y0 = -row - 0.88 * u
            ticks.append((-row - 0.5 * u, label))
            row += u
            return y0, y0 + 0.76 * u

        hyp_ticks = []
        from .dialogs import show_density
        from .hypnoplot import HypnoItem, hypno_levels
        # hypnogrammes : ~1 plage par pixel (un long enregistrement scoré a des
        # dizaines de milliers de plages : les dessiner toutes rend tout lent)
        ha, hb = self.vb.viewRange()[0]
        if hb - ha <= 0 or ha >= rec.duration or hb <= 0:
            ha, hb = 0.0, rec.duration
        hspan = (max(0.0, ha), min(rec.duration, hb), self._px())
        self._hyp_span = hspan
        px2 = 2.0 * (hspan[1] - hspan[0]) / max(1, hspan[2])    # 2 pixels, en secondes, au zoom actuel
        epochs = [t for t in rec.tracks if t.kind == "Epoch" and t.name not in self.hidden_tracks]
        n_steps = 0
        a_x, b_x = self.vb.viewRange()[0]
        if b_x - a_x <= 0 or a_x >= rec.duration or b_x <= 0:
            a_x, b_x = 0.0, rec.duration
        self._sync_rows = []
        self._grp_rows = []
        min_w = px2                                     # une superposition brève reste visible (2 px)

        # --- chaque ligne est un bloc (clé, dessin) : l'ordre vertical se règle en glissant
        # son nom (colonne de gauche) ; ordre par défaut = celui de la liste ci-dessous
        def band(ep):
            if getattr(ep, "density", None) is not None and show_density():
                y0, y1 = lane(ep.name[:12], f"hyp:{ep.name}")
                cols = [ep.state(c).color if ep.state(c) else "#808080" for c in ep.density_codes]
                for a, b, pr in ep.density_bins(*hspan):      # ~1 case par pixel, probabilités empilées
                    y = y0
                    for col, v in zip(cols, pr):
                        if v > 0.002:
                            rects.append((a, b, y, y + (y1 - y0) * float(v), col))
                        y += (y1 - y0) * float(v)
                return
            y0, y1 = lane(ep.name[:12], f"hyp:{ep.name}")
            for a, b, code in ep.overview_segments(*hspan):
                st = ep.state(code)
                if code == ep.default and (st is None or st.label in ("ND", "")):
                    continue                    # non scoré : on laisse le fond
                rects.append((a, b, y0, y1, st.color if st else "#808080"))

        def steps(ep):
            # hypnogramme chiffré (escalier) : ~0,8 rangée par état
            nonlocal row, n_steps, hyp_ticks
            if n_steps >= len(self.hyp_items):
                it = HypnoItem()
                self.plot.addItem(it)
                self.hyp_items.append(it)
            it = self.hyp_items[n_steps]
            n_steps += 1
            nlev = max(2, len(hypno_levels(ep)))
            h = self.units(f"steps:{ep.name}", max(2.0, 0.8 * nlev)) * self._scale
            top, bot = -row - 0.05, -row - h + 0.05
            it.set_track(ep, top, bot, span=hspan)
            it.show()
            hyp_ticks += it.ticks()
            row += h

        def overview(rr):
            # lignes d'aperçu (temps-fréquence, courbes, codes couleur)
            nonlocal row
            hh = rr.row.height * self._scale
            y1_, y0_ = -row - 0.04, -row - hh + 0.04
            if rr.row.kind == "tf":
                rr.ensure_tf()
            elif rr.data is None:
                try:
                    rr.update_data(max(0.0, a_x), min(rec.duration, b_x), self._px())
                except Exception as e:      # noqa: BLE001
                    rr.status, rr.data = str(e), None
            rr.draw(y0_, y1_)
            ticks.append((-row - hh / 2, rr.label()))
            ticks.extend(rr.y_ticks())                  # TF : fréquences à gauche
            row += hh

        def events(tr_):
            y0, y1 = lane(tr_.name[:12], f"track:{tr_.name}")
            # aperçu au pixel (des centaines de milliers d'événements restent instantanés) ;
            # un état par tranche de hauteur : deux états qui se chevauchent restent visibles
            from .scoring import event_slots
            slots = event_slots(tr_)
            h = (y1 - y0) / max(1, len(slots))
            for code, (k, _n) in slots.items():
                st = tr_.state(code)
                col = st.color if st else "#808080"
                s0 = y0 + k * h
                for a, b, _c in tr_.overview(hspan[0], hspan[1], hspan[2], codes=[code]):
                    rects.append((a, b, s0, s0 + h, col))

        def markers(tr_):
            # un marqueur est un instant : trait de 2 pixels quel que soit le zoom (pas une durée)
            y0, y1 = lane(tr_.name[:12], f"track:{tr_.name}")
            for m in tr_.markers:
                st = tr_.state(m.code)
                rects.append((m.time, m.time + px2, y0, y1, st.color if st else "#e0af68"))

        def files(g):
            # une ligne par groupe d'acquisition (nom à gauche) : un groupe absent ou
            # incomplet se voit tout de suite (fond gris = pas de données) ; rouge = deux
            # fichiers se superposent ; cadenas ouvert = la ligne se glisse pour recaler
            from .display import acq_color
            col = acq_color(g, rec)
            y0, y1 = lane(self._sync_label(g, g.name, g.segments), "files")
            self._grp_rows.append((y0, y1, g))
            m_ = 0.12 * (y1 - y0) / 0.76
            ya, yb = y0 + m_, y1 - m_
            rects.append((0.0, rec.duration, ya, yb, ink("#2a2e42")))          # fond : absence de données
            fl = []
            for seg in g.segments:
                a = seg.start_sample / g.fs
                rects.append((a, a + seg.n_samples / g.fs, ya, yb, col))
                fl.append((a, a + seg.n_samples / g.fs, seg))
            for a, b in g.overlaps():
                rects.append((a, max(b, a + min_w), y0, y1, OVERLAP_COLOR))
            self._sync_rows.append((y0, y1, g, fl, col))

        def video(v):
            y0, y1 = lane(self._sync_label(v, "▶ " + v.name, v.files), "videos")
            fl = []
            for f in v.files:
                rects.append((f.start, f.start + max(f.span, 1.0), y0, y1, ink("#565f89")))
                fl.append((f.start, f.start + max(f.span, 1.0), f))
            for a, b in v.overlaps():
                rects.append((a, max(b, a + min_w), y0 + 0.26 * (y1 - y0), y1 - 0.26 * (y1 - y0), OVERLAP_COLOR))
            self._sync_rows.append((y0, y1, v, fl, ink("#565f89")))

        def gps(g):
            # traces GPS : où sont les positions (une barre par période sans trou de plus de 2 min)
            y0, y1 = lane("⌖ " + g.name, "gps")
            t = np.asarray(g.t, float)
            if len(t):
                cut = np.flatnonzero(np.diff(t) > GPS_GAP_S) + 1
                for a_, b_ in zip(np.r_[0, cut], np.r_[cut, len(t)]):
                    rects.append((t[a_], max(t[b_ - 1], t[a_] + min_w), y0, y1, g.color))

        blocks = []
        for ep in epochs:
            if self.opt("hyp_colors"):
                blocks.append((f"hyp:{ep.name}", lambda ep=ep: band(ep)))
            if self.opt("hyp_steps"):
                blocks.append((f"steps:{ep.name}", lambda ep=ep: steps(ep)))
        for rr in self.rows:
            blocks.append((rr, lambda rr=rr: overview(rr)))
        for tr_ in [t for t in rec.tracks if t.name not in self.hidden_tracks]:
            if tr_.kind == "Event":
                blocks.append((f"track:{tr_.name}", lambda t=tr_: events(t)))
            elif tr_.kind == "Marker":
                blocks.append((f"track:{tr_.name}", lambda t=tr_: markers(t)))
        if self.opt("files"):
            for g in rec.groups:
                blocks.append((f"files:{g.name}", lambda g=g: files(g)))
        if self.opt("videos"):
            for v in rec.videos:
                blocks.append((f"videos:{v.name}", lambda v=v: video(v)))
        if self.opt("gps"):
            for g in getattr(rec, "gps", []) or []:
                blocks.append((f"gps:{g.name}", lambda g=g: gps(g)))
        self._blocks = []
        for key, fn in arrange_blocks(blocks, self.order):
            r0 = row
            fn()
            self._blocks.append((key, -r0, -row))          # (clé ou ligne d'aperçu, haut, bas)
        for it in self.hyp_items[n_steps:]:
            it.set_track(None)
            it.hide()
        if row == 0:
            lane("")                                  # au moins une ligne (pour le curseur et la zone)
        self.rects.set_rects(rects)
        self._cache_static()
        self.vb.setYRange(-row, 0, padding=0.02)
        from .display import ygrid_on
        wide = ygrid_on("nav") and any(rr.row.kind == "tf" for rr in self.rows)
        self._scale_width(bool(self.rows), 124 if wide else 78)
        for rr in self.rows:                # étiquettes de l'échelle selon la hauteur finale
            rr.draw_scale()
        self.plot.getPlotItem().getAxis("left").setTicks([self._fit_labels(ticks + hyp_ticks), []])
        self._units = row / self._scale
        self._h = int(30 + PX_UNIT * self._units)
        self._h_min = int(30 + PX_UNIT * self._units * SCALE_MIN)
        self.apply_height()
        if rescale:
            self._resize.start()

    def _static_items(self):
        moving = {self.region, self.cursor, *self.region.lines}
        todo = list(self.vb.addedItems)
        while todo:
            it = todo.pop()
            if it in moving:
                continue
            yield it
            todo.extend(it.childItems())

    def _cache_static(self):
        """Contenu du navigateur mis en cache (pixmap) : déplacer la fenêtre ne
        redessine que la zone claire et le curseur, pas les lignes."""
        from PySide6.QtWidgets import QGraphicsItem
        for it in self._static_items():
            if it.cacheMode() != QGraphicsItem.DeviceCoordinateCache:
                it.setCacheMode(QGraphicsItem.DeviceCoordinateCache)

    def _uncache_static(self):
        """Zoom / défilement de la timeline : le cache en coordonnées écran n'est pas
        fiable quand l'échelle change (Qt réutilisait une image périmée : barres vidéo,
        hypnogramme décalés après la molette) -> rendu direct jusqu'à la fin du zoom."""
        from PySide6.QtWidgets import QGraphicsItem
        for it in self._static_items():
            if it.cacheMode() != QGraphicsItem.NoCache:
                it.setCacheMode(QGraphicsItem.NoCache)

    def _timeline_changed(self, *_):
        self._uncache_static()
        self._zoom.start()

    def _after_zoom(self):
        self._refetch()
        self._cache_static()                 # cache neuf, à la nouvelle échelle

    def apply_height(self):
        """Panneau toujours redimensionnable (tirer le bord du dock) : au minimum _h_min (lignes
        à SCALE_MIN de leur hauteur naturelle) ; plus haut, toutes les lignes s'étirent."""
        from PySide6.QtWidgets import QSizePolicy
        h = getattr(self, "_h", 46)
        hmin = getattr(self, "_h_min", h)
        self.plot.setMinimumHeight(hmin)
        self.plot.setMaximumHeight(16777215)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.setMinimumHeight(hmin)
        self.setMaximumHeight(16777215)

    def sizeHint(self):
        from PySide6.QtCore import QSize
        return QSize(800, getattr(self, "_h", 46))

    # ------------------------------------------------------------------
    def _on_view(self, t0, t1):
        self._sync = True
        self.region.setRegion((t0, t1))
        self._sync = False
        # garder la fenêtre visible dans la timeline si on y a zoomé
        a, b = self.vb.viewRange()[0]
        if t0 < a or t1 > b:
            w = b - a
            c = (t0 + t1) / 2
            self.vb.setXRange(c - w / 2, c + w / 2, padding=0)

    def _region_moved(self):
        if self._sync:
            return
        a, b = self.region.getRegion()
        w = self.ctx.t1 - self.ctx.t0
        # glisser la zone = translation (on conserve la largeur de fenêtre sauf si on tire un bord)
        if abs((b - a) - w) > 1e-6 * max(1, w):
            self.ctx.set_view(a, b)
        else:
            self.ctx.set_view(a, a + w)
        self._cursor_in_view()

    def _center_on(self, t):
        w = self.ctx.t1 - self.ctx.t0
        self.ctx.set_view(t - w / 2, t + w / 2)
        self._cursor_in_view()

    def _cursor_in_view(self):
        """Fenêtre déplacée depuis le navigateur : le curseur (vidéo) reste dans la
        fenêtre ; s'il n'y était pas, il va au milieu (l'instant montré par la vidéo)."""
        c = self.ctx
        if not (c.t0 <= c.cursor < c.t1):
            c.set_cursor((c.t0 + c.t1) / 2)


class HeightsDialog:
    """Navigateur ▸ Hauteur des lignes… : une hauteur RELATIVE pour CHAQUE ligne du navigateur
    (hypnogrammes, lignes d'aperçu, pistes de scorage, fichiers, vidéos) : ×1 = hauteur par
    défaut ; agrandir le panneau agrandit toutes les lignes dans la même proportion (la hauteur
    actuelle en px est affichée à côté). Appliquée en direct ; Annuler rétablit."""

    def __new__(cls, nav):
        from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel,
                                       QPushButton, QVBoxLayout as VL)
        d = QDialog(nav)
        d.setWindowTitle(tr("Hauteur des lignes du navigateur"))
        orig = dict(nav.heights)
        orig_rows = [rr.row.height for rr in nav.rows]
        form = QFormLayout()
        spins = []

        def show_px():
            for sp, dflt, px in spins:
                px.setText(f"≈ {sp.value() * dflt * nav._scale:.0f} px")

        def changed(v, key, dflt):
            nav.set_height(key, v * dflt, dflt)
            show_px()
        for key, label, dflt in nav.row_keys():
            sp = QDoubleSpinBox(minimum=0.25, maximum=20.0, singleStep=0.25, decimals=2, suffix=" ×")
            sp.setValue(nav.height_px(key, dflt) / dflt)
            sp.setToolTip(tr("Hauteur relative : ×1 = hauteur par défaut"))
            sp.valueChanged.connect(lambda v, key=key, dflt=dflt: changed(v, key, dflt))
            px = QLabel()
            px.setMinimumWidth(64)
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(sp, 1)
            h.addWidget(px)
            form.addRow(label, row)
            spins.append((sp, dflt, px))
        show_px()
        nav._resize.timeout.connect(show_px)                # panneau redimensionné : px mis à jour
        d.finished.connect(lambda *_: nav._resize.timeout.disconnect(show_px))
        hint = QLabel(tr("Hauteurs relatives : agrandir le navigateur agrandit toutes les lignes."))
        hint.setWordWrap(True)
        lay = VL(d)
        lay.addWidget(hint)
        lay.addLayout(form)
        reset = QPushButton(tr("Hauteurs par défaut"))
        reset.clicked.connect(lambda: [sp.setValue(1.0) for sp, _dflt, _px in spins])
        lay.addWidget(reset)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)

        def cancel():
            nav.heights = orig
            for rr, h in zip(nav.rows, orig_rows):
                rr.row.height = h
            nav._draw()
            nav.rows_changed()
        d.rejected.connect(cancel)
        return d
