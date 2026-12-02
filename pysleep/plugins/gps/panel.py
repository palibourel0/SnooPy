"""Brique « GPS » : carte de la trace GPS, alignée sur la fenêtre de scorage.

  * trace complète (colorée par état de l'hypnogramme, au choix) ;
  * en orange, la portion de la fenêtre affichée ; gros point = position à
    l'instant courant (curseur s'il est dans la fenêtre, sinon milieu de la fenêtre) ;
  * clic sur la carte : aller à cet instant ; molette : zoom ; glisser : déplacer ;
  * « Suivre » garde le point au centre ; fond de carte optionnel : satellite
    (Esri World Imagery, couvre l'Antarctique) ou plan (OpenStreetMap). Internet :
    la zone affichée est demandée au serveur de cartes ; désactivé par défaut.
Projection Web Mercator : distances et angles respectés localement.
"""
from __future__ import annotations

import math
import os
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPixmap, QTransform
from PySide6.QtWidgets import QComboBox, QGraphicsPixmapItem, QHBoxLayout, QLabel, QToolButton, QVBoxLayout

# Fonds de carte : clé -> (libellé, URL, attribution, zoom max, taille max d'une image « vide » en octets)
# Esri n'a pas d'images détaillées partout (Antarctique : zoom <= 14 environ) : au-delà il renvoie
# une petite image grise « Map data not yet available » ; on affiche alors l'image du meilleur
# zoom disponible, agrandie.
BASEMAPS = {
    "satellite": ("Satellite (Esri)",
                  "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                  "Esri, Maxar, Earthstar Geographics, GIS User Community", 19, 3000),
    "osm": ("Plan (OpenStreetMap)", "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            "© OpenStreetMap contributors", 19, 0),
}
MAX_OVERZOOM = 7                    # on remonte au plus de 7 niveaux (1 px source -> 128 px)

from pysleep.io.gps import haversine, mercator
from pysleep.gui.i18n import tr
from pysleep.gui.timeaxis import fmt_clock
from pysleep.gui.panels import Panel
from pysleep.gui.theme import css, ink

R = 6378137.0
MAX_POINTS = 60000                  # points de la trace complète affichés (décimée)


def _inv_lon(x):
    return np.degrees(np.asarray(x) / R)


def _inv_lat(y):
    return np.degrees(2 * np.arctan(np.exp(np.asarray(y) / R)) - np.pi / 2)


class _DegAxis(pg.AxisItem):
    """Graduations en degrés (la vue est en mètres Web Mercator)."""

    def __init__(self, kind, **kw):
        super().__init__(**kw)
        self.kind = kind

    def tickStrings(self, values, scale, spacing):
        f = _inv_lon if self.kind == "lon" else _inv_lat
        dec = max(0, min(6, int(math.ceil(-math.log10(max(abs(float(f(spacing) - f(0))), 1e-9)))) + 1))
        return [f"{float(f(v)):.{dec}f}°" for v in values]


class _MapBox(pg.ViewBox):
    clicked = Signal(float, float)

    def mouseClickEvent(self, ev):
        if ev.button() == Qt.LeftButton and not ev.double():
            p = self.mapSceneToView(ev.scenePos())
            self.clicked.emit(p.x(), p.y())
            ev.accept()
        else:
            super().mouseClickEvent(ev)


# ---------------------------------------------------------------------------
# Fond de carte (tuiles OpenStreetMap, cache disque)
# ---------------------------------------------------------------------------
class _TileBridge(QObject):
    ready = Signal(int, int, int, object, int)    # tuile demandée (z, x, y), QImage, zoom de l'image


def _decode(path):
    """Image (JPEG Esri / PNG OSM) -> QImage, décodée hors de Qt : la version de Qt de
    l'environnement peut ne pas avoir le module JPEG. Pillow, sinon PyAV (FFmpeg)."""
    from PySide6.QtGui import QImage
    try:
        from PIL import Image
        with Image.open(path) as im:
            a = np.asarray(im.convert("RGB"))
    except Exception:                             # noqa: BLE001
        import av
        with av.open(path) as c:
            a = next(c.decode(video=0)).to_ndarray(format="rgb24")
    a = np.ascontiguousarray(a)
    return QImage(a.data, a.shape[1], a.shape[0], 3 * a.shape[1], QImage.Format_RGB888).copy()


class TileLayer:
    UA = "PySleep/1.0 (sleep-scoring viewer)"       # identification générique (politiques des serveurs)
    MAX_TILES = 48

    def __init__(self, vb):
        self.vb = vb
        self.items = {}
        self.enabled = False
        self.source = "satellite"
        self.cache_root = os.path.join(os.path.expanduser("~"), ".pysleep", "tiles")
        self.pool = ThreadPoolExecutor(max_workers=6)
        self.bridge = _TileBridge()
        self.bridge.ready.connect(self._add)
        self.pending = set()
        self.lock = threading.Lock()
        self.timer = QTimer(singleShot=True, interval=300)
        self.timer.timeout.connect(self.update)
        vb.sigRangeChanged.connect(lambda *_: self.enabled and self.timer.start())
        self.zoom = None

    def set_source(self, key):
        """key : clé de BASEMAPS, ou None (pas de fond)."""
        self.clear()
        self.enabled = key in BASEMAPS
        if self.enabled:
            self.source = key
            self.update()

    @property
    def max_zoom(self):
        return BASEMAPS[self.source][3]

    def clear(self):
        for it in self.items.values():
            self.vb.removeItem(it)
        self.items.clear()
        self.pending.clear()
        self.zoom = None

    def update(self):
        if not self.enabled:
            return
        (x0, x1), (y0, y1) = self.vb.viewRange()
        px = max(100, self.vb.width())
        world = 2 * math.pi * R
        z = int(round(math.log2(max(1e-9, world * px / (256 * max(x1 - x0, 1e-3))))))
        z = max(1, min(self.max_zoom, z))
        if z != self.zoom:
            self.clear()
            self.zoom = z
        n = 2 ** z
        tx = lambda x: int(math.floor((x + world / 2) / world * n))            # noqa: E731
        ty = lambda y: int(math.floor((world / 2 - y) / world * n))            # noqa: E731
        xs = range(max(0, tx(x0)), min(n - 1, tx(x1)) + 1)
        ys = range(max(0, ty(y1)), min(n - 1, ty(y0)) + 1)
        if len(xs) * len(ys) > self.MAX_TILES:
            return
        for x in xs:
            for y in ys:
                key = (z, x, y)
                if key not in self.items and key not in self.pending:
                    self.pending.add(key)
                    self.pool.submit(self._fetch, self.source, z, x, y)

    def _get(self, source, z, x, y):
        """Chemin de l'image (z, x, y) en cache (téléchargée si besoin) ; None si le serveur
        n'a pas d'image à ce zoom (image « vide »)."""
        path = os.path.join(self.cache_root, source, str(z), str(x), f"{y}.img")
        empty = BASEMAPS[source][4]
        if os.path.isfile(path + ".none"):
            return None
        if os.path.isfile(path):
            return None if empty and os.path.getsize(path) < empty else path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        url = BASEMAPS[source][1].format(z=z, x=x, y=y)
        req = urllib.request.Request(url, headers={"User-Agent": self.UA})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = r.read()
        if empty and len(data) < empty:
            open(path + ".none", "wb").close()      # mémorisé : on ne redemande pas
            return None
        with open(path + ".tmp", "wb") as f:
            f.write(data)
        os.replace(path + ".tmp", path)
        return path

    def _fetch(self, source, z, x, y):
        try:
            for d in range(0, MAX_OVERZOOM + 1):      # zoom demandé, puis les zooms moins détaillés
                zz = z - d
                if zz < 0:
                    break
                path = self._get(source, zz, x >> d, y >> d)
                if path is not None:
                    if source == self.source:
                        self.bridge.ready.emit(z, x, y, _decode(path), zz)
                        return
                    break
        except Exception:                         # noqa: BLE001
            pass
        self.pending.discard((z, x, y))

    def _add(self, z, x, y, img, zz):
        self.pending.discard((z, x, y))
        if not self.enabled or z != self.zoom or (z, x, y) in self.items:
            return
        pm = QPixmap.fromImage(img)
        if pm.isNull():
            return
        if zz < z:                                # image d'un zoom moins détaillé : on en prend le morceau voulu
            k = 2 ** (z - zz)
            sp = pm.width() / k
            ox, oy = (x - (x >> (z - zz)) * k) * sp, (y - (y >> (z - zz)) * k) * sp
            pm = pm.copy(int(ox), int(oy), max(1, int(round(sp))), max(1, int(round(sp))))
        world = 2 * math.pi * R
        size = world / 2 ** z
        it = QGraphicsPixmapItem(pm)
        it.setTransformationMode(Qt.SmoothTransformation)
        it.setTransform(QTransform(size / pm.width(), 0, 0, -size / pm.height(),
                                   -world / 2 + x * size, world / 2 - y * size))
        it.setZValue(-100)
        self.vb.addItem(it, ignoreBounds=True)
        self.items[(z, x, y)] = it


# ---------------------------------------------------------------------------
class GpsPanel(Panel):
    title = "GPS"
    area = "right"
    visible_by_default = False

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.s = QSettings("PySleep", "PySleep")
        self.vb = _MapBox()
        self.vb.setAspectLocked(True)
        self.plot = pg.PlotWidget(viewBox=self.vb, axisItems={"bottom": _DegAxis("lon", orientation="bottom"),
                                                              "left": _DegAxis("lat", orientation="left")})
        self.plot.showGrid(x=True, y=True, alpha=0.15)
        self.plot.hideButtons()
        self.combo = QComboBox()
        self.combo.currentIndexChanged.connect(lambda *_: self.rebuild())
        b_all = QToolButton(text=tr("Tout voir"))
        b_all.clicked.connect(self.show_all)
        b_win = QToolButton(text=tr("Fenêtre"))
        b_win.setToolTip(tr("Zoomer sur la portion de la fenêtre affichée"))
        b_win.clicked.connect(self.show_window)
        self.b_follow = QToolButton(text=tr("Suivre"), checkable=True)
        self.b_follow.setToolTip(tr("Garder la position courante au centre de la carte"))
        self.b_follow.setChecked(self.s.value("gps/follow", True, type=bool))
        self.b_follow.toggled.connect(lambda on: (self.s.setValue("gps/follow", on), self.update_pos()))
        self.b_state = QToolButton(text=tr("États"), checkable=True)
        self.b_state.setToolTip(tr("Colorer la trace selon l'état de l'hypnogramme"))
        self.b_state.setChecked(self.s.value("gps/color_state", True, type=bool))
        self.b_state.toggled.connect(lambda on: (self.s.setValue("gps/color_state", on), self.rebuild()))
        self.b_tiles = QComboBox()
        self.b_tiles.addItem(tr("Pas de fond"), None)
        for key, (lab, *_r) in BASEMAPS.items():
            self.b_tiles.addItem(tr(lab), key)
        self.b_tiles.setToolTip(tr("Fond de carte (internet) : la zone affichée est demandée au serveur de cartes. "
                                   "Images gardées en cache dans ~/.pysleep/tiles."))
        self.info = QLabel()
        self.info.setStyleSheet(css("color:#a9b1d6;"))
        self.attrib = pg.TextItem("", color=ink("#e6e9f5"), fill=pg.mkBrush(0, 0, 0, 140), anchor=(1, 1))
        top = QHBoxLayout()
        for w in (self.combo, b_all, b_win, self.b_follow, self.b_state, self.b_tiles):
            top.addWidget(w)
        top.addStretch()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.addLayout(top)
        lay.addWidget(self.plot, 1)
        lay.addWidget(self.info)

        self.tiles = TileLayer(self.vb)
        self.b_tiles.currentIndexChanged.connect(lambda *_: self._tiles_toggled(self.b_tiles.currentData()))
        self.trace_items = []
        self.win_curve = pg.PlotCurveItem(pen=pg.mkPen(ink("#ff9e64"), width=3))
        self.win_curve.setZValue(10)
        self.vb.addItem(self.win_curve)
        self.point = pg.ScatterPlotItem(size=14, brush=pg.mkBrush("#ff3b30"), pen=pg.mkPen("w", width=2))
        self.point.setZValue(20)
        self.vb.addItem(self.point)
        self.vb.clicked.connect(self._clicked)
        self.vb.sigRangeChanged.connect(lambda *_: self.b_tiles.currentData() is not None and self._place_attrib())
        self.gx = self.gy = None                 # mercator complet de la trace choisie
        self._upd = QTimer(self, singleShot=True, interval=0)
        self._upd.timeout.connect(self.update_pos)
        self._recolor = QTimer(self, singleShot=True, interval=800)
        self._recolor.timeout.connect(self.rebuild)
        ctx.recordingOpened.connect(self._on_open)
        ctx.viewChanged.connect(lambda *_: self._upd.start())
        ctx.cursorMoved.connect(lambda *_: self._upd.start())
        ctx.tracksChanged.connect(self._recolor.start)
        ctx.scoring.changed.connect(lambda: self.b_state.isChecked() and self._recolor.start())

    # ------------------------------------------------------------------ données
    def track(self):
        return self.combo.currentData()

    def _on_open(self, rec):
        self.refresh_tracks()

    def refresh_tracks(self, select=None):
        rec = self.ctx.rec
        self.combo.blockSignals(True)
        self.combo.clear()
        for g in (getattr(rec, "gps", []) if rec is not None else []):
            self.combo.addItem(g.name, g)
        if select is not None:
            self.combo.setCurrentIndex(max(0, self.combo.findText(select.name)))
        self.combo.blockSignals(False)
        self.combo.setVisible(self.combo.count() > 1)
        self.rebuild()
        if self.combo.count():
            self.show_all()

    def _tiles_toggled(self, key):
        self.tiles.set_source(key)
        if self.attrib.scene() is not None:
            self.vb.removeItem(self.attrib)
        if key in BASEMAPS:
            self.attrib.setText(BASEMAPS[key][2])
            self.attrib.setZValue(30)
            self.vb.addItem(self.attrib, ignoreBounds=True)
            self._place_attrib()

    def _place_attrib(self):
        (x0, x1), (y0, y1) = self.vb.viewRange()
        self.attrib.setPos(x1, y0)

    def rebuild(self):
        """Trace complète (décimée), colorée par état si demandé."""
        for it in self.trace_items:
            self.vb.removeItem(it)
        self.trace_items = []
        g = self.track()
        if g is None or not len(g.t):
            self.gx = self.gy = None
            self.win_curve.setData([], [])
            self.point.setData([], [])
            self.info.setText(tr("Aucune trace GPS : menu GPS > Importer une trace GPS (CSV)…"))
            return
        self.gx, self.gy = mercator(g.lon, g.lat)
        step = max(1, len(g.t) // MAX_POINTS)
        x, y, t = self.gx[::step], self.gy[::step], g.t[::step]
        base = pg.PlotCurveItem(x, y, pen=pg.mkPen(QColor(g.color).darker(150), width=1))
        self.trace_items.append(base)
        rec = self.ctx.rec
        ep = None
        if self.b_state.isChecked() and rec is not None:
            act = self.ctx.scoring.active
            from pysleep.scoring.tracks import EpochTrack
            ep = act if isinstance(act, EpochTrack) else next((tt for tt in rec.tracks if isinstance(tt, EpochTrack)), None)
        if ep is not None and len(ep.values):
            idx = np.floor((t - ep.origin) * ep.rate).astype(np.int64)
            inside = (idx >= 0) & (idx < len(ep.values))
            codes = np.full(len(t), ep.default, np.int64)
            codes[inside] = ep.values[idx[inside]]
            for st in ep.states:
                if st.code == ep.default and st.label.upper() in ("ND", ""):
                    continue
                m = codes == st.code
                if not m.any():
                    continue
                # segments de cet état seulement (NaN = coupure)
                keep = m | np.r_[m[1:], False]
                xx = np.where(keep, x, np.nan)
                yy = np.where(keep, y, np.nan)
                it = pg.PlotCurveItem(xx, yy, pen=pg.mkPen(st.color, width=2), connect="finite")
                self.trace_items.append(it)
        else:
            base.setPen(pg.mkPen(g.color, width=1.5))
        for it in self.trace_items:
            self.vb.addItem(it)
        self.update_pos()

    # ------------------------------------------------------------------ position courante
    def current_time(self):
        c = self.ctx
        return c.cursor if c.t0 <= c.cursor < c.t1 else (c.t0 + c.t1) / 2

    def update_pos(self):
        g = self.track()
        if g is None or self.gx is None:
            return
        c = self.ctx
        sl = g.slice(c.t0, c.t1)
        n = sl.stop - sl.start
        st = max(1, n // 5000)
        self.win_curve.setData(self.gx[sl][::st], self.gy[sl][::st])
        t = self.current_time()
        pos = g.position(t)
        if pos is None:
            self.point.setData([], [])
            a, b = g.span
            where = tr("avant le début") if t < a else tr("après la fin") if t > b else tr("trou dans la trace")
            self.info.setText(f"{fmt_clock(c.rec.start, t)} — {tr('pas de position GPS')} ({where})")
            return
        x, y = mercator(np.array([pos[0]]), np.array([pos[1]]))
        self.point.setData(x, y)
        if self.b_follow.isChecked():
            (x0, x1), (y0, y1) = self.vb.viewRange()
            w, h = x1 - x0, y1 - y0
            if not (x0 + 0.2 * w < x[0] < x1 - 0.2 * w and y0 + 0.2 * h < y[0] < y1 - 0.2 * h):
                self.vb.setRange(xRange=(x[0] - w / 2, x[0] + w / 2), yRange=(y[0] - h / 2, y[0] + h / 2), padding=0)
        v = g.speed(t)
        sp = f" · {v * 3.6:.1f} km/h" if v is not None else ""
        lat, lon = pos[1], pos[0]
        self.info.setText(f"{fmt_clock(c.rec.start, t)} · {abs(lat):.5f}°{'S' if lat < 0 else 'N'} "
                          f"{abs(lon):.5f}°{'W' if lon < 0 else 'E'}{sp}")
        if self.b_tiles.currentData() is not None:
            self._place_attrib()

    # ------------------------------------------------------------------ vues
    def show_all(self):
        if self.gx is None:
            return
        self.vb.setRange(xRange=(np.nanmin(self.gx), np.nanmax(self.gx)),
                         yRange=(np.nanmin(self.gy), np.nanmax(self.gy)), padding=0.05)

    def show_window(self):
        g = self.track()
        if g is None or self.gx is None:
            return
        sl = g.slice(self.ctx.t0, self.ctx.t1)
        if sl.stop - sl.start < 2:
            return
        x, y = self.gx[sl], self.gy[sl]
        cx, cy = (x.min() + x.max()) / 2, (y.min() + y.max()) / 2
        half = max(x.max() - x.min(), y.max() - y.min(), 40.0) / 2      # au moins ~40 m de côté
        self.vb.setRange(xRange=(cx - half, cx + half), yRange=(cy - half, cy + half), padding=0.15)

    def _clicked(self, x, y):
        """Clic sur la carte : aller à l'instant du point de trace le plus proche."""
        g = self.track()
        if g is None or self.gx is None:
            return
        step = max(1, len(g.t) // 200000)
        d = (self.gx[::step] - x) ** 2 + (self.gy[::step] - y) ** 2
        i = int(np.argmin(d)) * step
        (x0, x1), _yr = self.vb.viewRange()
        if math.sqrt(d[i // step]) > 0.05 * (x1 - x0):          # trop loin de la trace : on ignore
            return
        t = float(g.t[i])
        c = self.ctx
        if c.rec is None or not (0 <= t <= c.rec.duration):
            return
        w = c.t1 - c.t0
        c.set_view(t - w / 2, t + w / 2)
        c.set_cursor(t)

    def distance_view_m(self):
        (x0, x1), (y0, y1) = self.vb.viewRange()
        return haversine(float(_inv_lon(x0)), float(_inv_lat((y0 + y1) / 2)),
                         float(_inv_lon(x1)), float(_inv_lat((y0 + y1) / 2)))
