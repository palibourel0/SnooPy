"""Navigateur global : toute la durée de l'enregistrement (tous les .bin, plusieurs jours).

Lignes (de haut en bas) :
  * hypnogramme de la 1re piste Epoch (couleurs des états) ;
  * une ligne par groupe d'acquisition : les fichiers collectés (trous visibles) ;
  * une ligne par groupe vidéo ;
  * des lignes d'aperçu au choix (clic droit > Ajouter une ligne) : temps-fréquence
    de toute la voie, ou n'importe quelle voie en courbe / code couleur
    (température, lumière...). Voir navrows.py.
La zone claire = fenêtre visible : la faire glisser = slider principal.
Clic = centrer la vue ; molette = zoom de la timeline ; double-clic = tout voir.
"""
from __future__ import annotations

import os

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPicture
from PySide6.QtWidgets import QHBoxLayout, QToolButton, QVBoxLayout, QWidget

from .display import GROUP_COLORS
from .i18n import tr
from .timeaxis import TimeAxis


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

    def mouseDragEvent(self, ev, axis=None):
        if ev.button() == Qt.LeftButton:
            super().mouseDragEvent(ev, axis=0)
        else:
            ev.ignore()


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
    ("hyp_colors", "Hypnogramme (bandeau couleur)", True),
    ("hyp_steps", "Hypnogramme chiffré (escalier)", True),
    ("events", "Événements et marqueurs", True),
    ("files", "Fichiers de données (.bin)", True),
    ("videos", "Fichiers vidéo", True),
]


class Navigator(QWidget):
    ROW_H = 1.0

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.vb = NavViewBox()
        self.taxis = TimeAxis(orientation="bottom")
        self.plot = pg.PlotWidget(viewBox=self.vb, axisItems={"bottom": self.taxis})
        self.plot.hideButtons()
        self.plot.setMinimumHeight(70)
        self.plot.getPlotItem().getAxis("left").setWidth(92)
        self.plot.getPlotItem().getAxis("left").setStyle(tickLength=0)
        # colonne d'échelle (à droite) : limites Y / couleur des lignes d'aperçu
        self.svb = ScaleBox()
        self.plot.getPlotItem().layout.addItem(self.svb, 2, 3)
        self.svb.setYLink(self.vb)
        self._scale_width(False)
        self.svb.setToolTip(tr("Limites de la ligne : molette = zoom, glisser = décaler, "
                               "double-clic = auto, clic droit = saisir"))
        self.svb.wheeled.connect(self._scale_wheel)
        self.svb.dragged.connect(self._scale_drag)
        self.svb.doubleClicked.connect(self._scale_auto)
        self.svb.rightClicked.connect(self._scale_edit)
        self._drag = None
        self.rects = RectsItem()
        self.plot.addItem(self.rects)
        from .hypnoplot import HypnoItem
        self.hyp_item = HypnoItem()
        self.plot.addItem(self.hyp_item)
        self.hyp_items = [self.hyp_item]          # un hypnogramme chiffré par piste d'époques affichée
        self.hidden_tracks = set()                # noms des pistes de scorage masquées (mémorisé avec la vue)
        self.region = pg.LinearRegionItem(brush=pg.mkBrush(255, 255, 255, 40),
                                          hoverBrush=pg.mkBrush(255, 255, 255, 70),
                                          pen=pg.mkPen("#ff9e64", width=1))
        self.region.setZValue(10)
        self.plot.addItem(self.region)
        self.cursor = pg.InfiniteLine(angle=90, pen=pg.mkPen("#2ac3de", width=1, style=Qt.DashLine))
        self.plot.addItem(self.cursor, ignoreBounds=True)
        self._sync = False
        self.rows = []                      # RowRenderer (lignes d'aperçu)
        self._ov_scale = 1.0                # étirement des lignes d'aperçu quand le panneau est agrandi
        self._fixed_units = 0.0
        self._ov_units = 0.0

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
        self._zoom.timeout.connect(self._refetch)
        self.vb.sigXRangeChanged.connect(lambda *_: self._zoom.start())
        self._resize = QTimer(self, singleShot=True, interval=60)
        self._resize.timeout.connect(self._rescale)
        self.vb.sigResized.connect(lambda *_: self._resize.start())
        ctx.pyramidReady.connect(self._on_pyramid)

    # ------------------------------------------------------------------
    def _on_open(self, rec):
        self.hidden_tracks = set()                # rétabli ensuite depuis la vue mémorisée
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
            self.vb.setXRange(0, self.ctx.rec.duration, padding=0.01)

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
        return QSettings("PySleep", "PySleep").value(f"nav/{key}", d, type=bool)

    def set_opt(self, key, on):
        from PySide6.QtCore import QSettings
        QSettings("PySleep", "PySleep").setValue(f"nav/{key}", bool(on))
        self._draw()

    def set_track_shown(self, name, on):
        (self.hidden_tracks.discard if on else self.hidden_tracks.add)(name)
        self._draw()

    def fill_options_menu(self, m):
        """Seulement ce qui existe dans l'enregistrement : une case par piste de scorage
        (hypnogrammes, événements, marqueurs), le style d'hypnogramme s'il y a des pistes
        d'époques, les fichiers, les vidéos s'il y en a."""
        rec = self.ctx.rec
        tracks = list(rec.tracks) if rec is not None else []
        kinds = {"Epoch": tr("hypnogramme"), "Event": tr("événements"), "Marker": tr("marqueurs")}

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
                 "videos": bool(rec is not None and rec.videos)}
        keys = [(k, lbl) for k, lbl, _d in NAV_OPTIONS if avail.get(k)]
        if keys:
            m.addSection(tr("Afficher"))
            for key, label in keys:
                check(tr(label), self.opt(key), lambda on, key=key: self.set_opt(key, on))
        return m

    def _menu(self, x=0.0, y=0.0):
        from PySide6.QtGui import QCursor
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        grp = next((g for a, b, g in getattr(self, "_grp_rows", []) if a <= y <= b), None)
        if grp is not None:
            m.addSection(f"{tr('Groupe d acquisition')} {grp.name}")
            m.addAction(tr("Couleur du groupe…"), lambda: pick_group_color(self, self.ctx, grp))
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
        m.addSection(tr("Afficher dans le navigateur"))
        self.fill_options_menu(m)
        m.exec(QCursor.pos())

    # ------------------------------------------------------------------ échelle (colonne de droite)
    def _scale_width(self, on):
        w = 78 if on else 0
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
        if start or self._drag is None:
            rr = self.row_at(y0)
            self._drag = (rr, rr.levels()) if rr is not None else None
        if self._drag is None:
            return
        rr, (lo, hi) = self._drag
        sh = -dy / max(1e-9, rr.y1 - rr.y0) * (hi - lo)
        rr.apply_levels((lo + sh, hi + sh))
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
        if any(rr.row.kind != "tf" and rr.row.uses_tf() for rr in self.rows):
            self._draw()                    # séries de bande : réduites à la partie visible
            return
        if all(rr.row.uses_tf() for rr in self.rows):
            return
        a, b = self.vb.viewRange()[0]
        npx = self._px()
        changed = False
        for rr in self.rows:
            if rr.row.uses_tf():
                continue
            sp = rr.data_span
            if sp is None or abs(sp[0] - a) > 0.05 * (b - a) or abs(sp[1] - b) > 0.05 * (b - a) or sp[2] != npx:
                rr.data = None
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
        """Panneau agrandi : la hauteur supplémentaire va aux lignes d'aperçu
        (hypnogramme, fichiers... gardent leur hauteur)."""
        if not self.rows or self._ov_units <= 0:
            return
        units = max(1.0, (self.vb.height() - 2) / 16.0)
        sc = max(0.25, (units - self._fixed_units) / self._ov_units)
        if abs(sc - self._ov_scale) > 0.03 * self._ov_scale:
            self._ov_scale = sc
            self._draw(rescale=False)

    def _draw(self, rescale=True):
        rec = self.ctx.rec
        if rec is None:
            return
        rects, ticks = [], []
        row = 0

        def lane(label):
            nonlocal row
            y0 = -row - 0.88
            ticks.append((-row - 0.5, label))
            row += 1
            return y0, y0 + 0.76

        hyp_ticks = []
        from .hypnoplot import HypnoItem, hypno_levels
        epochs = [t for t in rec.tracks if t.kind == "Epoch" and t.name not in self.hidden_tracks]
        n_steps = 0
        for ep in epochs:
            if self.opt("hyp_colors"):
                y0, y1 = lane(ep.name[:12])
                for a, b, code in ep.segments():
                    st = ep.state(code)
                    if code == ep.default and (st is None or st.label in ("ND", "")):
                        continue                    # non scoré : on laisse le fond
                    rects.append((a, b, y0, y1, st.color if st else "#808080"))
            if self.opt("hyp_steps"):
                # hypnogramme chiffré (escalier) : ~0,8 rangée par état
                if n_steps >= len(self.hyp_items):
                    it = HypnoItem()
                    self.plot.addItem(it)
                    self.hyp_items.append(it)
                it = self.hyp_items[n_steps]
                n_steps += 1
                nlev = max(2, len(hypno_levels(ep)))
                h = max(2.0, 0.8 * nlev)
                top, bot = -row - 0.05, -row - h + 0.05
                it.set_track(ep, top, bot)
                it.show()
                hyp_ticks += it.ticks()
                row += h
        for it in self.hyp_items[n_steps:]:
            it.set_track(None)
            it.hide()
        # lignes d'aperçu (temps-fréquence, courbes, codes couleur)
        a_x, b_x = self.vb.viewRange()[0]
        if b_x - a_x <= 0 or a_x >= rec.duration or b_x <= 0:
            a_x, b_x = 0.0, rec.duration
        ov_units = 0.0
        for rr in self.rows:
            hh = rr.row.height * self._ov_scale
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
            row += hh
            ov_units += rr.row.height
        # pistes d'événements / marqueurs
        for tr_ in [t for t in rec.tracks if t.name not in self.hidden_tracks]:
            if tr_.kind == "Event":
                y0, y1 = lane(tr_.name[:12])
                for e in tr_.events:
                    st = tr_.state(e.code)
                    rects.append((e.start, max(e.end, e.start + rec.duration / 2000), y0, y1, st.color if st else "#808080"))
            elif tr_.kind == "Marker":
                y0, y1 = lane(tr_.name[:12])
                for m in tr_.markers:
                    st = tr_.state(m.code)
                    rects.append((m.time, m.time + rec.duration / 2000, y0, y1, st.color if st else "#e0af68"))
        if self.opt("files") and rec.groups:
            # une ligne par groupe d'acquisition (nom à gauche) : un groupe absent ou
            # incomplet se voit tout de suite (fond gris = pas de données)
            from .display import acq_color
            self._grp_rows = []
            for gi, g in enumerate(rec.groups):
                col = acq_color(g, rec)
                y0, y1 = lane(g.name[:12])
                self._grp_rows.append((y0, y1, g))
                ya, yb = y0 + 0.12, y1 - 0.12
                rects.append((0.0, rec.duration, ya, yb, "#2a2e42"))          # fond : absence de données
                for seg in g.segments:
                    a = seg.start_sample / g.fs
                    rects.append((a, a + seg.n_samples / g.fs, ya, yb, col))
        if self.opt("videos"):
            for v in rec.videos:
                y0, y1 = lane("▶ " + v.name[:10])
                for f in v.files:
                    rects.append((f.start, f.start + max(f.duration, 1.0), y0, y1, "#565f89"))
        if row == 0:
            lane("")                                  # au moins une ligne (pour le curseur et la zone)
        self.rects.set_rects(rects)
        self.vb.setYRange(-row, 0, padding=0.02)
        self._scale_width(bool(self.rows))
        for rr in self.rows:                # étiquettes de l'échelle selon la hauteur finale
            rr.draw_scale()
        self.plot.getPlotItem().getAxis("left").setTicks([ticks + hyp_ticks, []])
        fixed_units = row - ov_units * self._ov_scale
        self._fixed_units, self._ov_units = fixed_units, ov_units
        self._h = int(30 + 16 * (fixed_units + ov_units))
        self._h_min = int(30 + 16 * (fixed_units + 1.0 * len(self.rows)))
        self.apply_height()
        if rescale and self.rows:
            self._resize.start()

    def apply_height(self):
        """Hauteur fixe quand le navigateur est seul dans son dock ; libre quand il est
        regroupé en onglets avec d'autres panneaux (sinon il bloque la hauteur du groupe)."""
        from PySide6.QtWidgets import QDockWidget, QMainWindow, QSizePolicy
        h = getattr(self, "_h", 46)
        dock, win = self.parent(), self.window()
        tabbed = (isinstance(dock, QDockWidget) and isinstance(win, QMainWindow)
                  and not dock.isFloating() and bool(win.tabifiedDockWidgets(dock)))
        if self.rows:                       # lignes d'aperçu : panneau redimensionnable
            hmin = getattr(self, "_h_min", h)
            self.plot.setMinimumHeight(hmin)
            self.plot.setMaximumHeight(16777215)
            self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
            self.setMinimumHeight(hmin)
            self.setMaximumHeight(16777215)
            return
        self._ov_scale = 1.0
        self.plot.setFixedHeight(h)
        if tabbed:
            self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
            self.setMinimumHeight(h)
            self.setMaximumHeight(16777215)
        else:
            self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
            self.setFixedHeight(h)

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

    def _center_on(self, t):
        w = self.ctx.t1 - self.ctx.t0
        self.ctx.set_view(t - w / 2, t + w / 2)
