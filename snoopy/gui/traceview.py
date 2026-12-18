"""Vue multi-bandes, conçue pour un défilement fluide.

* Une seule ViewBox ; les bandes sont empilées (hauteur réglable, 1 par
  défaut). Translater la vue = changer une transformation : aucune donnée
  n'est recalculée ni renvoyée à Qt tant qu'on reste dans le tampon.
* Tampon par trace : vue ± 0,5 fenêtre via la pyramide, 1 min/max par pixel,
  préchargé en tâche de fond à l'approche du bord.
* Modes d'affichage par bande : ligne, carte d'intensité (couleur = valeur),
  temps-fréquence (multitaper / ondelettes, calculé en tâche de fond).

Interactions :
  molette = défilement · Ctrl+molette = zoom temps · Maj+molette = amplitude
  glisser dans les tracés = se déplacer · clic = curseur
  noms à gauche : glisser-déposer = réordonner · clic = sélectionner ·
  double-clic = renommer · Ctrl+clic = sélection multiple (menu au relâchement
  de Ctrl) · clic droit = menu · double-clic sur l'échelle de droite = plage
"""
from __future__ import annotations

import time

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, QRectF, QRunnable, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics

from ..core.derived import PROCESS, channel_problem
from ..core.pyramid import query
from . import lanes as lane_actions
from .display import STACK_MODES, fmt_amp, robust_scale, scale_from_pyramid, trace_color
from .i18n import tr
from .timeaxis import TimeAxis
from .theme import ink

BUFFER_FACTOR = 0.5       # marge de chaque côté, en fenêtres
REZOOM = 1.4              # relecture si le zoom change de plus de ce facteur
PREFETCH_EDGE = 0.3       # préchargement en tâche de fond quand il reste < 30 % de fenêtre
TF_BUFFER = 1.5           # temps-fréquence : marge de chaque côté (en fenêtres), préchargé lui aussi
SEL_BRUSH = (122, 162, 247, 38)
_CMAPS: dict[str, object] = {}


def lut(name):
    if name not in _CMAPS:
        from .levelbar import get_cmap
        _CMAPS[name] = get_cmap(name, "viridis").getLookupTable(nPts=256)
    return _CMAPS[name]


class _Buf:
    __slots__ = ("lo", "hi", "w", "x", "y", "has_nan", "ver", "env", "npx", "chan")


def fetch_buffer(trace, t0, t1, npx, pyramid):
    """Lit le tampon d'une trace (appelable depuis un thread)."""
    w = t1 - t0
    lo, hi = t0 - BUFFER_FACTOR * w, t1 + BUFFER_FACTOR * w
    r = query(trace.channel, lo, hi, int(npx * (1 + 2 * BUFFER_FACTOR)), pyramid, per_px=1)
    b = _Buf()
    b.lo, b.hi, b.w = lo, hi, w
    b.npx = npx                     # largeur (px) pour laquelle le tampon est calculé
    b.chan = id(trace.channel)      # voie lue : si la trace change de voie (filtre…), on relit
    b.env = r["mode"] == "env"
    if b.env:
        n = len(r["x"])
        b.x = np.repeat(r["x"], 2)
        b.y = np.empty(2 * n, np.float32)
        b.y[0::2], b.y[1::2] = r["ymin"], r["ymax"]
    else:
        b.x, b.y = r["x"], np.asarray(r["y"], np.float32)
    b.has_nan = bool(np.isnan(b.y).any())
    b.ver = 0
    return b


def compute_tf(channel, t0, t1, p, npx):
    """Temps-fréquence de [t0, t1] (appelable depuis un thread) : moteur spectral
    commun (mêmes méthodes et réglages que le navigateur et le power spectrum).
    Pas = p["step"] s, ou automatique (0) d'après la largeur en pixels."""
    from ..core.spectral import FULL_TF_DEFAULT, WINDOW_METHODS, tf_channel
    fs = channel.fs
    s0 = max(0, int(np.floor(t0 * fs)))
    s1 = min(channel.n_samples, int(np.ceil(t1 * fs)))
    span = (s1 - s0) / fs
    pp = dict(FULL_TF_DEFAULT, **{k: v for k, v in (p or {}).items() if k in FULL_TF_DEFAULT})
    pp["fmax"] = min(float(pp["fmax"]), fs / 2 * 0.95)
    if s1 - s0 < 32 or pp["fmax"] <= float(pp["fmin"]):
        return None
    finest = span / max(100, min(int(npx), 2000))          # jamais plus de colonnes que de pixels
    step = float((p or {}).get("step") or 0)
    if step <= 0:
        step = max(float(pp["win"]) / 4, finest) if pp["method"] in WINDOW_METHODS else finest
    step = max(step, finest)
    st = max(1, int(round(step * fs)))
    centers = np.arange(s0 + st // 2, s1, st)
    if len(centers) < 2:
        return None
    r = tf_channel(channel, centers, pp, avg=st)
    if r is None:
        return None
    f, P = r
    t = centers / fs
    if P.size == 0 or len(t) < 2:
        return None
    from ..core.spectral import tf_apply_scale, tf_reference, tf_scale
    scale = tf_scale(p)
    ref = tf_reference(channel, pp) if scale == "zscore" else None
    P = tf_apply_scale(P, f, scale, float((p or {}).get("alpha", 1.0)), ref)
    fin = P[np.isfinite(P)]
    lv = (float(np.percentile(fin, 3)), float(np.percentile(fin, 99.5))) if fin.size else (0, 1)
    return {"t": t, "f": f, "P": np.nan_to_num(P, nan=lv[0]).astype(np.float32), "levels": lv,
            "lo": t0, "hi": t1}


class FastCurve(pg.PlotCurveItem):
    """Courbe dont les bornes sont calculées une seule fois (à setData) au lieu
    d'être recalculées à chaque image par pyqtgraph : gros gain au défilement."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._br = QRectF()

    def set_fast(self, x, y, connect):
        self.setData(x, y, connect=connect)
        self.prepareGeometryChange()
        if len(x) and np.isfinite(y).any():
            y0, y1 = float(np.nanmin(y)), float(np.nanmax(y))
            self._br = QRectF(float(x[0]), y0 - 0.01, max(float(x[-1] - x[0]), 1e-9), (y1 - y0) + 0.02)
        else:
            self._br = QRectF()

    def boundingRect(self):
        return self._br

    def dataBounds(self, ax, frac=1.0, orthoRange=None):
        r = self._br
        return (r.left(), r.right()) if ax == 0 else (r.top(), r.bottom())


class _Signals(QObject):
    done = Signal(object, int)


class _Job(QRunnable):
    def __init__(self, fn, token):
        super().__init__()
        self.fn, self.token = fn, token
        self.signals = _Signals()

    def run(self):
        try:
            out = self.fn()
        except Exception as e:      # noqa: BLE001
            print(f"[tâche de fond] {e}")
            out = None
        self.signals.done.emit(out, self.token)


class SignalViewBox(pg.ViewBox):
    wheelScroll = Signal(float)
    wheelEpoch = Signal(int)                            # molette seule : nombre de crans entiers
    wheelZoom = Signal(float, float)
    wheelGain = Signal(float, float)
    clicked = Signal(float, float, object, object)      # x, y, modifiers, bouton
    shiftDrag = Signal(float, float, bool)              # x départ, x courant, fini

    def __init__(self):
        super().__init__(enableMenu=False)
        self.setMouseEnabled(x=True, y=False)
        self._wheel_acc = 0.0

    def wheelEvent(self, ev, axis=None):
        d = ev.delta() / 120.0
        mods = ev.modifiers()
        pos = self.mapSceneToView(ev.scenePos())
        if mods & Qt.AltModifier:                     # Alt+molette : une fenêtre entière par cran
            self.wheelScroll.emit(-d)
        elif mods & Qt.ControlModifier:
            self.wheelZoom.emit(0.8 ** d, pos.x())
        elif mods & Qt.ShiftModifier:
            self.wheelGain.emit(1.25 ** d, pos.y())
        else:                                         # une époque par cran, comme ← / →
            self._wheel_acc += d                      # crans partiels (pavé tactile, molette fine)
            n = int(self._wheel_acc)                  # crans entiers, arrondis vers zéro
            self._wheel_acc -= n
            if n:
                self.wheelEpoch.emit(-n)
        ev.accept()

    def mouseDragEvent(self, ev, axis=None):
        if ev.button() == Qt.LeftButton and ev.modifiers() & Qt.ShiftModifier:
            ev.accept()                       # Maj+glisser : création d'événement
            x0 = self.mapSceneToView(ev.buttonDownScenePos()).x()
            self.shiftDrag.emit(x0, self.mapSceneToView(ev.scenePos()).x(), ev.isFinish())
        elif ev.button() == Qt.LeftButton:
            super().mouseDragEvent(ev, axis=0)
        else:
            ev.ignore()

    def mouseClickEvent(self, ev):
        p = self.mapSceneToView(ev.scenePos())
        self.clicked.emit(p.x(), p.y(), ev.modifiers(), ev.button())
        ev.accept()


class LaneAxis(pg.AxisItem):
    """Axe gauche : noms des bandes, cliquables et déplaçables."""
    laneClicked = Signal(float, object, object, bool)   # y, modifiers, bouton, double
    laneDrag = Signal(float, float, bool)                # y départ, y courant, fini

    def __init__(self):
        super().__init__("left")
        self.setCursor(Qt.OpenHandCursor)
        self._y0 = None

    def _y(self, ev):
        return self.linkedView().mapSceneToView(ev.scenePos()).y()

    def mouseClickEvent(self, ev):
        self.laneClicked.emit(self._y(ev), ev.modifiers(), ev.button(), ev.double())
        ev.accept()

    def mouseDragEvent(self, ev):
        if ev.button() != Qt.LeftButton:
            ev.ignore()
            return
        ev.accept()
        if ev.isStart():
            self._y0 = self.linkedView().mapSceneToView(ev.buttonDownScenePos()).y()
            self.setCursor(Qt.ClosedHandCursor)
        if self._y0 is None:
            return
        self.laneDrag.emit(self._y0, self._y(ev), ev.isFinish())
        if ev.isFinish():
            self._y0 = None
            self.setCursor(Qt.OpenHandCursor)

    def wheelEvent(self, ev):
        ev.ignore()


SCALE_TOP, SCALE_BOTTOM = "​", "‌"   # marques invisibles : étiquette sous / sur son trait


class ScaleAxis(pg.AxisItem):
    """Axe droit : plage de chaque bande. Double-clic = dialogue de plage.
    Les limites de la plage sont placées EXACTEMENT au bord de la bande (là où le signal
    atteint cette valeur) ; l'étiquette du haut est écrite sous son trait, celle du bas
    au-dessus (marques SCALE_TOP / SCALE_BOTTOM), pour rester dans la bande sans chevaucher
    celles de la bande voisine."""
    laneDoubleClicked = Signal(float)

    def __init__(self):
        super().__init__("right")
        try:                    # limites de deux bandes voisines au même y avant décalage : ne pas en masquer
            self.setStyle(hideOverlappingLabels=False)
        except Exception:       # noqa: BLE001  (anciennes versions de pyqtgraph)
            pass

    def generateDrawSpecs(self, p):
        specs = super().generateDrawSpecs(p)
        if specs is None:
            return specs
        axis, ticks, texts = specs
        out = []
        for rect, flags, text in texts:
            if text.endswith(SCALE_TOP) or text.endswith(SCALE_BOTTOM):
                rect = QRectF(rect)
                rect.translate(0, (0.5 if text.endswith(SCALE_TOP) else -0.5) * rect.height())
            out.append((rect, flags, text))
        return axis, ticks, out

    def mouseClickEvent(self, ev):
        if ev.double():
            self.laneDoubleClicked.emit(self.linkedView().mapSceneToView(ev.scenePos()).y())
        ev.accept()

    def mouseDragEvent(self, ev):
        ev.ignore()

    def wheelEvent(self, ev):
        ev.ignore()


class TraceView(pg.PlotWidget):
    renderTime = Signal(float)

    def __init__(self, ctx, parent=None):
        self.ctx = ctx
        self.vb = SignalViewBox()
        self.taxis = TimeAxis(orientation="bottom")
        self.laxis = LaneAxis()
        self.raxis = ScaleAxis()
        super().__init__(parent, viewBox=self.vb,
                         axisItems={"bottom": self.taxis, "left": self.laxis, "right": self.raxis})
        self.setFocusPolicy(Qt.StrongFocus)
        pi = self.getPlotItem()
        pi.hideButtons()
        pi.showGrid(x=True, y=False, alpha=0.12)
        self.laxis.setWidth(100)
        self.laxis.setStyle(tickLength=0)
        pi.showAxis("right")
        f = QFont(self.font())
        f.setPointSizeF(max(6.5, f.pointSizeF() - 1.5))
        self.raxis.setStyle(tickLength=4, tickFont=f)
        self.laxis.setStyle(tickFont=f)                      # noms des voies : même petite police
        self.raxis.setWidth(64)
        self.raxis.setTextPen(pg.mkPen(ink("#7f88b5")))
        self.sep_curve = FastCurve(pen=pg.mkPen((86, 95, 137, 70), width=1))
        self.sep_curve.setZValue(-20)
        self.addItem(self.sep_curve, ignoreBounds=True)
        # sous-grille Y (Affichage ▸ Sous-grille Y des voies) : valeurs rondes de chaque voie
        self.ygrid_curve = FastCurve(pen=pg.mkPen((122, 130, 170, 45), width=1, style=Qt.DashLine))
        self.ygrid_curve.setZValue(-21)            # au-dessus des images temps-fréquence (-5), sous les courbes
        self.addItem(self.ygrid_curve, ignoreBounds=True)
        self.ygrid_tf_curve = FastCurve()               # sous-grille des voies temps-fréquence : PAR-DESSUS l'image
        self.ygrid_tf_curve.setZValue(-4)
        self.addItem(self.ygrid_tf_curve, ignoreBounds=True)
        self.setAntialiasing(False)

        self.curves: dict[int, FastCurve] = {}            # trace.uid -> courbe
        self.images: dict[int, pg.ImageItem] = {}          # lane.uid -> image (carte / TF)
        self.bufs: dict[int, _Buf] = {}                    # trace.uid -> tampon
        self.drawn: dict[int, tuple] = {}                  # uid -> état déjà envoyé à Qt
        self.tf: dict[int, dict] = {}                      # lane.uid -> résultat TF
        self.tf_pending: dict[int, int] = {}               # lane.uid -> jeton
        self.geo = []                                      # [(lane, haut, bas, centre, hauteur)]
        self.sel_items = []
        self.clip = True
        self._syncing = False
        self._prefetching = False
        self._token = 0
        self._jobs = set()
        self._ver = 0                       # change quand échelles / positions changent
        self._bufver = 0
        self._ctrl_selecting = False

        self.cursor_line = pg.InfiniteLine(angle=90, movable=True, pen=pg.mkPen(ink("#2ac3de"), width=1, style=Qt.DashLine),
                                           hoverPen=pg.mkPen(ink("#7dcfff"), width=2))
        self.cursor_line.setToolTip(tr("Curseur : instant courant (clic pour le placer, glisser pour le déplacer) ; "
                                       "l'époque qui le contient est celle qui sera scorée"))
        self.cursor_line.setZValue(100)
        self.addItem(self.cursor_line, ignoreBounds=True)
        self.cursor_line.sigPositionChanged.connect(lambda l: self._cursor_dragged(l.value()))
        self.drop_line = pg.InfiniteLine(angle=0, pen=pg.mkPen(ink("#ff9e64"), width=2))
        self.drop_line.setZValue(200)
        self.drop_line.hide()
        self.addItem(self.drop_line, ignoreBounds=True)

        self._problems = {}                 # uid de voie -> (nom, problème de calcul) : ⚠ devant le nom
        self._timer = QTimer(self, singleShot=True, interval=0)
        self._timer.timeout.connect(self._refresh)
        self.vb.sigXRangeChanged.connect(self._on_xrange)
        self.vb.sigResized.connect(self.schedule)
        self.vb.sigResized.connect(self._ticks)
        self.vb.wheelScroll.connect(self.scroll)
        self.vb.wheelEpoch.connect(lambda n: self.step_epoch(n, wheel=True))
        self.vb.wheelZoom.connect(self.zoom)
        self.vb.wheelGain.connect(lambda f, y: self.zoom_amp(f))
        self.vb.clicked.connect(self._plot_clicked)
        self.laxis.laneClicked.connect(self._label_clicked)
        self.laxis.laneDrag.connect(self._label_drag)
        self.raxis.laneDoubleClicked.connect(self._scale_double_clicked)

        ctx.settingsChanged.connect(self._apply_settings)
        ctx.recordingOpened.connect(self._on_open)
        ctx.viewChanged.connect(self._on_ctx_view)
        ctx.cursorMoved.connect(self._on_cursor)
        ctx.channelsChanged.connect(self._layout)
        ctx.selectionChanged.connect(self._draw_selection)
        ctx.pyramidReady.connect(self._on_pyramid)
        self._apply_settings()

        # scorage : surcouche + gestes
        from .scoring import ScoringOverlay
        self.sc = ctx.scoring
        self.overlay = ScoringOverlay(self, self.sc)
        self.addItem(self.overlay, ignoreBounds=True)
        self.addItem(self.overlay.frame, ignoreBounds=True)          # cadre de l'époque : devant les images TF
        # barres de couleur à deux limites des voies TF (colonne à droite des échelles)
        from .navigator import ScaleBox
        self.cbox = ScaleBox()
        self.getPlotItem().layout.addItem(self.cbox, 2, 3)
        self.cbox.setYLink(self.vb)
        self.cbox.setToolTip(tr("Limites de couleur : glisser les poignées ; double-clic = auto ; "
                                "clic droit = réglages du temps-fréquence"))
        self.cbox.doubleClicked.connect(self._cbar_auto)
        self.cbox.rightClicked.connect(self._cbar_menu)
        self.cbars = {}
        self._cbox_width(False)
        self.vb.sigResized.connect(self._on_resized)
        ctx.tracksChanged.connect(self._set_yrange)
        self.ev_region = pg.LinearRegionItem(movable=False, brush=pg.mkBrush(255, 158, 100, 60),
                                             pen=pg.mkPen(ink("#ff9e64")))
        self.ev_region.setZValue(150)
        self.ev_region.hide()
        self.addItem(self.ev_region, ignoreBounds=True)
        self.vb.shiftDrag.connect(self._shift_drag)
        self.sc.pendingChanged.connect(self._show_pending)
        ctx.cursorMoved.connect(lambda *_: self._show_pending())
        ctx.viewChanged.connect(lambda *_: self.overlay.refresh())
        self._sync_lines = []
        ctx.sync.changed.connect(self._draw_sync)
        ctx.recordingOpened.connect(lambda _r: self._draw_sync())
        ctx.cursorMoved.connect(lambda *_: (self.overlay.update(), self.overlay.frame.update()))
        ctx.tracksChanged.connect(self.overlay.invalidate)
        self.sc.changed.connect(self.overlay.invalidate)
        self.sc.activeChanged.connect(self.overlay.invalidate)

    # ------------------------------------------------------------------ ouverture
    def _on_open(self, rec):
        self.taxis.set_start(rec.start)
        for c in self.curves.values():
            self.removeItem(c)
        for im in self.images.values():
            self.removeItem(im)
        self.curves.clear()
        self.images.clear()
        self.bufs.clear()
        self.drawn.clear()
        self.tf.clear()
        t0, t1 = self.ctx.t0, self.ctx.t1          # vue voulue (éventuellement restaurée)
        self._syncing = True                        # ne pas renvoyer la plage par défaut au contexte
        self.vb.setLimits(xMin=-0.05 * rec.duration, xMax=rec.duration * 1.05,
                          minXRange=0.05, maxXRange=rec.duration * 1.1)
        self._layout()
        self._syncing = False
        self._set_xrange(t0, t1)
        self.ctx.set_view(t0, t1)
        QTimer.singleShot(0, self._initial_scale)

    def visible(self):
        return self.ctx.visible_lanes()

    def _geometry(self):
        geo, top = [], 0.5
        for l in self.visible():
            h = max(0.25, float(getattr(l, "height", 1.0) or 1.0))
            geo.append((l, top, top - h, top - h / 2, h))
            top -= h
        self.geo = geo
        return geo

    def _layout(self):
        """(Re)crée courbes / images selon bandes visibles, ordre, mode, hauteur."""
        if self.ctx.rec is None:
            return
        geo = self._geometry()
        vis = [g[0] for g in geo]
        keep = {t.uid for l in vis if l.mode in ("line",) + STACK_MODES for t in l.traces}
        for k in list(self.curves):
            if k not in keep:
                self.removeItem(self.curves.pop(k))
                self.drawn.pop(k, None)
        keep_im = {l.uid for l in vis if l.mode in ("map", "tf")}
        for k in list(self.images):
            if k not in keep_im:
                self.removeItem(self.images.pop(k))
                self.drawn.pop(-k - 1, None)
        for l in vis:
            if l.mode in ("line",) + STACK_MODES:
                for i, t in enumerate(l.traces):
                    c = self.curves.get(t.uid)
                    if c is None:
                        c = FastCurve(connect="finite", skipFiniteCheck=True)
                        self.addItem(c)
                        self.curves[t.uid] = c
                    col = QColor(trace_color(self.ctx.groups, l, t))
                    col = col if t.user_color else QColor(ink(col))
                    if l.mode in STACK_MODES:           # aire : contour fin + remplissage
                        fill = QColor(col)
                        fill.setAlpha(225)
                        c.setPen(pg.mkPen(col.darker(130), width=1))
                        c.setBrush(pg.mkBrush(fill))
                        c.setZValue(-1 - 0.01 * i)      # les cumuls les plus hauts derrière
                    else:
                        c.setPen(pg.mkPen(col, width=1))
                        c.setBrush(None)
                        c.setFillLevel(None)
                        c.setZValue(0)
            elif l.uid not in self.images:
                im = pg.ImageItem(axisOrder="col-major")
                im.setZValue(-5)
                self.addItem(im, ignoreBounds=True)
                self.images[l.uid] = im
        self._set_yrange()
        self._ver += 1
        self._draw_selection()
        if hasattr(self, "overlay"):
            self.overlay.invalidate()
        if any(l.amp <= 0 and l.mode != "tf" for l in vis):
            QTimer.singleShot(0, self._initial_scale)
        self.schedule()

    EV_ROW_PX = 7                    # hauteur (px) d'une ligne d'événements au-dessus des voies
    MK_ROW_PX = 11                   # hauteur (px) d'une ligne de marqueurs (une par piste Marker)

    def band_layout(self):
        """Bandeau au-dessus de la voie la plus haute : les pistes affichées en bandeau, de haut
        en bas dans l'ORDRE DE LA LISTE des pistes (panneau Voies) : une ligne par hypnogramme,
        par piste de marqueurs, et par type d'événement (dans l'ordre des états de la piste).
        Renvoie {"rows": [(piste, code, bas, haut)], "markers": [(piste, bas, haut)],
        "hyps": [(piste, bas, haut)], "hyp": (bas, haut) de l'hypnogramme actif | None,
        "units": hauteur}."""
        from .dialogs import score_style
        lay = {"rows": [], "markers": [], "hyps": [], "hyp": None, "units": 0.0, "px": {}}
        rec = self.ctx.rec
        if not self.geo or rec is None or not rec.tracks:
            return lay
        hidden = getattr(self.ctx, "trace_hidden_tracks", set())
        _style, px, _a = score_style()
        sc = self.ctx.scoring
        shown = [t for t in rec.tracks if t.name not in hidden]
        band = lambda t: sc.display_of(t) in ("band", "both")     # noqa: E731
        ae = sc.active_epoch()                       # hypnogramme actif (ombrage, grille), sinon le 1er affiché
        ep = ae if ae is not None and ae in shown else next((t for t in shown if t.kind == "Epoch"), None)
        hyps = [t for t in shown if t.kind == "Epoch" and band(t)]      # tous ceux en bandeau
        # « Hauteur du bandeau » (Options ▸ Scorage) : hauteur commune ; clic droit sur une piste
        # (panneau Voies) : hauteur propre à la piste (événements : chaque ligne de type)
        ev_px, mk_px = max(4, round(px * self.EV_ROW_PX / 12)), max(5, round(px * self.MK_ROW_PX / 12))
        own = sc.height_of if hasattr(sc, "height_of") else (lambda t: None)
        h_hyp = {id(t): own(t) or px for t in hyps}
        rows = []
        for t in shown:
            if t.kind == "Event" and band(t) and t.events:
                present = set(np.unique(t.arrays()[2]).tolist())
                rows += [(t, s.code) for s in t.states if s.code in present]
                rows += [(t, c) for c in sorted(present - {s.code for s in t.states})]
        mks = [t for t in shown if t.kind == "Marker" and getattr(t, "markers", None) and band(t)]
        h_ev = {id(t): own(t) or ev_px for t, _c in rows}
        h_mk = {id(t): own(t) or mk_px for t in mks}
        lay["px"] = {"hyp": px, "ev": min(h_ev.values(), default=ev_px), "mk": mk_px}
        tot_px = (sum(h_hyp.values()) + sum(h_ev[id(t)] for t, _c in rows) + sum(h_mk.values())
                  + (2 if rows or mks else 0))
        if tot_px == 0:
            return lay
        total = 0.5 - self.geo[-1][2]
        hpx = max(50.0, float(self.vb.height() or 400))
        u = total / max(10.0, hpx - tot_px)          # unités Y par pixel
        y = 0.5 + (2 * u if rows or mks else 0.0)
        gap = lambda h: 1 if h > 2 else 0            # noqa: E731  (1 px entre deux lignes, sauf lignes très fines)
        # Y croît vers le HAUT : parcours inversé (pistes, puis types d'événement de chaque piste)
        # pour que le bandeau se lise de haut en bas comme la liste des pistes (panneau Voies)
        ids_hyp, ids_mk = {id(t) for t in hyps}, {id(t) for t in mks}
        for t in reversed(shown):
            if id(t) in ids_hyp:                     # une ligne par hypnogramme
                h = h_hyp[id(t)]
                row = (y + 0.12 * h * u, y + 0.94 * h * u) if h > 3 else (y, y + h * u)
                lay["hyps"].append((t, *row))
                if t is ep:
                    lay["hyp"] = row
                y += h * u
            elif id(t) in ids_mk:                    # une ligne par piste de marqueurs
                h = h_mk[id(t)]
                lay["markers"].append((t, y, y + (h - gap(h)) * u))
                y += h * u
            else:                                    # événements : une ligne par type
                for c in reversed([c for t_, c in rows if t_ is t]):
                    h = h_ev[id(t)]
                    lay["rows"].append((t, c, y, y + (h - gap(h)) * u))
                    y += h * u
        lay["units"] = y - 0.5
        return lay

    def band_units(self):
        """Hauteur (unités Y) du bandeau au-dessus des voies (0 si absent)."""
        self.band_lay = self.band_layout()
        return self.band_lay["units"]

    def _set_yrange(self):
        bottom = self.geo[-1][2] if self.geo else -0.5
        self._band_u = self.band_units()
        self.vb.setYRange(bottom, 0.5 + self._band_u, padding=0.005)
        if hasattr(self, "laxis"):
            self._ticks()                            # noms des lignes du bandeau

    def _on_resized(self, *_):
        def sig(lay):
            lay = lay or {"rows": [], "markers": []}
            lines = ([(r[2], id(r[0]), r[1]) for r in lay["rows"]]
                     + [(r[1], id(r[0]), None) for r in lay.get("markers", []) + lay.get("hyps", [])])
            return [ln[1:] for ln in sorted(lines, key=lambda ln: ln[0])]         # de bas en haut
        old = sig(getattr(self, "band_lay", None))
        bu = self.band_units()
        if abs(bu - getattr(self, "_band_u", 0.0)) > 1e-6 or old != sig(self.band_lay):
            self._set_yrange()
            if hasattr(self, "overlay"):
                self.overlay.invalidate()

    def _apply_settings(self):
        from .dialogs import settings
        self.getPlotItem().showAxis("right", settings().value("right_scale", True, type=bool))
        self._set_yrange()
        if hasattr(self, "overlay"):
            self.overlay.invalidate()
        self._ticks()

    def _band_ticks(self, fm):
        """Noms à gauche des lignes du bandeau : hypnogrammes et marqueurs (nom de la piste),
        lignes d'événements (nom de l'état) ; lignes trop fines pour du texte : le nom de la
        piste une seule fois, au milieu de ses lignes."""
        lay = getattr(self, "band_lay", None) or {}
        px = lay.get("px") or {}
        fh = fm.height()
        out = [((a + b) / 2, t.name) for t, a, b in lay.get("hyps", []) + lay.get("markers", [])]
        rows = lay.get("rows", [])
        if px.get("ev", 0) >= 0.7 * fh:
            for t, code, a, b in rows:
                lab = next((s.label for s in t.states if s.code == code), str(code))
                out.append(((a + b) / 2, lab))
        else:
            groups = {}
            for t, _code, a, b in rows:
                lo, hi = groups.get(id(t), (t, a, b))[1:]
                groups[id(t)] = (t, min(lo, a), max(hi, b))
            for t, a, b in groups.values():
                out.append(((a + b) / 2, t.name))
        return out

    def _ticks(self, *_):
        geo = self.geo
        sel = set(map(id, self.ctx.selected))
        fm = QFontMetrics(self.laxis.style.get("tickFont") or self.font())
        # noms seuls (la sélection est surlignée ; filtre / type sont dans la liste des voies)
        # voies : coupées à la fin ; lignes du bandeau : au milieu (plusieurs hypnogrammes aux noms
        # proches restent distincts : « Hypno…AUTO », « Hypn…ance »)
        ticks = [(g[3], ("⚠ " if g[0].uid in self._problems else "") + g[0].name, Qt.ElideRight) for g in geo]
        ticks += [(y, t, Qt.ElideMiddle) for y, t in self._band_ticks(fm)]
        from .dialogs import settings
        cap = int(settings().value("lane_label_px", 80, type=int))
        width = min(cap, max(36, max((fm.horizontalAdvance(t) for _y, t, _m in ticks), default=36) + 8))
        self.laxis.setWidth(width)
        self.laxis.setTicks([[(y, fm.elidedText(t, m, width - 6)) for y, t, m in ticks], []])
        del sel

        # échelle Y à droite : max en haut / min en bas (ou ±x si bande basse), et la valeur du
        # centre pour une voie non centrée sur 0 assez haute ; Hz pour le TF
        total_h = (0.5 - geo[-1][2]) if geo else 1
        unit_px = self.vb.height() / max(total_h, 1e-9)
        fmr = QFontMetrics(self.raxis.style.get("tickFont") or self.font())
        rt = []
        from .display import nice_ticks, ygrid_on
        grid = ygrid_on("trace")
        gy = []                                         # sous-grille : y des lignes
        gy_tf = []                                      # (temps-fréquence : au-dessus de l'image)

        def sub(lo_, hi_, c_, h_, fmt, out=gy):
            """Lignes de sous-grille de la voie (valeurs rondes entre lo_ et hi_) et leurs
            étiquettes, s'il y a la place (loin des étiquettes du haut et du bas)."""
            px_ = unit_px * h_
            vals = nice_ticks(lo_, hi_, max(2, min(8, int(px_ / 28))))
            lab_ok = px_ >= 3 * fmr.height() and len(vals) * (fmr.height() + 2) <= 0.8 * px_
            for v in vals:
                y = c_ + ((v - lo_) / (hi_ - lo_) - 0.5) * h_
                out.append(y)
                if lab_ok and abs(y - (c_ + 0.5 * h_)) * unit_px > 1.6 * fmr.height() and                         abs(y - (c_ - 0.5 * h_)) * unit_px > 1.6 * fmr.height():
                    rt.append((y, fmt(v)))
        for l, top, bot, c, h in geo:
            big = unit_px * h >= 34                     # assez haut pour deux étiquettes (max / min)
            if l.mode == "stackpct":
                rt += [(top - 0.12 * h, "100 %"), (bot + 0.12 * h, "0 %")] if big else [(c, "0–100 %")]
                if grid:
                    sub(0.0, 100.0, c, h, lambda v: f"{v:g} %")
                continue
            if l.mode == "tf":
                p = l.tf or {}
                a, b = p.get("fmin", 0), p.get("fmax", 0)
                res = 1 / max(float(p.get("win", 2.0)), 1e-9) if p.get("method", "multitaper") in ("multitaper", "welch") \
                    else float(p.get("df", 0.25))
                if b - a < res:                                # aucune fréquence à afficher : le signaler
                    rt += ([(top - 0.12 * h, f"⚠ {b:g} Hz"), (bot + 0.12 * h, f"{a:g} Hz")] if big
                           else [(c, "⚠ Hz")])
                else:
                    rt += ([(top - 0.12 * h, f"{b:g} Hz"), (bot + 0.12 * h, f"{a:g} Hz")] if big
                           else [(c, f"{a:g}–{b:g} Hz")])
                    if grid:
                        sub(float(a), float(b), c, h, lambda v: f"{v:g}", gy_tf)
                continue
            from .display import fmt_num, unit_prefix
            lo, hi = l.range
            u, ref, pf = l.unit, max(abs(lo), abs(hi)), l.amp_unit
            fct, uu = unit_prefix(ref, u, pf)
            centred = abs(lo + hi) <= 1e-9 * max(ref, 1e-30)
            if big:                                     # unité seulement sur l'étiquette du haut
                # aux bords exacts de la bande : là où le signal vaut hi / lo (k = 0,5 h / amplitude)
                rt += [(c + 0.5 * h, fmt_amp(hi, u, ref, pf) + SCALE_TOP),
                       (c - 0.5 * h, fmt_num(lo / fct) + SCALE_BOTTOM)]
                if grid and l.mode not in ("map",):
                    sub(lo, hi, c, h, lambda v, f_=fct: fmt_num(v / f_))
                elif not centred and unit_px * h >= 3 * fmr.height() + 4:      # place pour le centre
                    rt.append((c, "– " + fmt_num((lo + hi) / 2 / fct)))
            elif centred:
                rt.append((c, "±" + fmt_amp(hi, u, ref, pf)))
            else:                                       # compact : unité écrite une seule fois
                rt.append((c, f"{fmt_num(lo / fct)}…{fmt_num(hi / fct)} {uu}".strip()))
        need = max((fmr.horizontalAdvance(t) for _y, t in rt), default=40) + 12
        self.raxis.setWidth(int(min(96, max(44, need))))   # sinon pyqtgraph masque les étiquettes trop larges
        self.raxis.setTicks([rt, []])
        if hasattr(self, "cbox"):
            self._update_cbars()

        from .display import ygrid_pen
        for cv, ys, tf in ((self.ygrid_curve, gy, False), (self.ygrid_tf_curve, gy_tf, True)):
            if self.ctx.rec is not None and ys:
                d = self.ctx.rec.duration
                cv.setPen(ygrid_pen("trace", tf))               # couleur : Options ▸ Affichage
                cv.set_fast(np.tile([-d, 2 * d], len(ys)), np.repeat(ys, 2), "pairs")
            else:
                cv.set_fast(np.empty(0), np.empty(0), "pairs")
        # séparateurs entre bandes : UNE seule courbe statique (segments)
        if self.ctx.rec is not None and len(geo) > 1:
            d = self.ctx.rec.duration
            ys = np.repeat([g[2] for g in geo[:-1]], 2)
            xs = np.tile([-d, 2 * d], len(geo) - 1)
            self.sep_curve.set_fast(xs, ys, "pairs")
        else:
            self.sep_curve.set_fast(np.empty(0), np.empty(0), "pairs")

    # ------------------------------------------------------------------ barres de couleur TF
    def _cbox_width(self, on):
        w = 46 if on else 0
        self.cbox.setMinimumWidth(w)
        self.cbox.setMaximumWidth(w)
        self.cbox.setVisible(on)

    def _update_cbars(self):
        from functools import partial

        from .levelbar import LevelBar, data_range
        tfl = [g for g in self.geo if g[0].mode == "tf"]
        self._cbox_width(bool(tfl))
        total_h = (0.5 - self.geo[-1][2]) if self.geo else 1
        ppu = self.vb.height() / max(total_h, 1e-9)
        seen = set()
        for l, top, bot, c, h in tfl:
            r = self.tf.get(l.uid)
            if r is None:
                continue
            seen.add(l.uid)
            if "drange" not in r:
                r["drange"] = data_range(r["P"], r["levels"])
            clim = (l.tf or {}).get("clim") or r["levels"]
            dr = (min(r["drange"][0], clim[0]), max(r["drange"][1], clim[1]))
            bar = self.cbars.get(l.uid)
            if bar is None:
                from PySide6.QtCore import QTimer
                bar = self.cbars[l.uid] = LevelBar(self.cbox, partial(self._cbar_change, l),
                                                   lambda *_: QTimer.singleShot(0, self._update_cbars))   # à jour
            pad = 0.05 * h
            bar.set(bot + pad, top - pad, dr, clim, (l.tf or {}).get("cmap", "inferno"), labels=h * ppu >= 45)
        for uid in list(self.cbars):
            if uid not in seen:
                self.cbars.pop(uid).clear()

    def _cbar_change(self, l, lo, hi):
        l.tf = dict(l.tf or {}, clim=[lo, hi])
        im = self.images.get(l.uid)
        if im is not None:
            im.setLevels((lo, hi))

    def _cbar_auto(self, y):
        l = self.lane_at(y)
        if l is None or l.mode != "tf":
            return
        l.tf = dict(l.tf or {}, clim=None)
        r, im = self.tf.get(l.uid), self.images.get(l.uid)
        if r is not None and im is not None:
            im.setLevels(r["levels"])
        self._update_cbars()

    def _cbar_menu(self, y):
        l = self.lane_at(y)
        if l is not None and l.mode == "tf":
            from .process import edit_tf
            edit_tf(self.ctx, [l], self, self)

    def _scale_double_clicked(self, y):
        lane = self.lane_at(y)
        if lane is not None:
            if lane.mode == "tf":
                from .process import tf_colors
                tf_colors(self.ctx, [lane], self, self)
            else:
                self.ctx.rangeDialogRequested.emit([lane])

    def _draw_selection(self):
        for it in self.sel_items:
            self.removeItem(it)
        self.sel_items = []
        sel = set(map(id, self.ctx.selected))
        for l, top, bot, c, h in self.geo:
            if id(l) in sel:
                r = pg.LinearRegionItem(values=(bot, top), orientation="horizontal",
                                        movable=False, brush=pg.mkBrush(*SEL_BRUSH), pen=pg.mkPen(None))
                r.setZValue(-10)
                self.addItem(r, ignoreBounds=True)
                self.sel_items.append(r)
        self._ticks()

    # ------------------------------------------------------------------ sélection / menus
    def lane_at(self, y):
        for l, top, bot, c, h in self.geo:
            if bot <= y < top:
                return l
        return None

    def _label_clicked(self, y, mods, button, double):
        lane = self.lane_at(y)
        if lane is None:
            return
        if button == Qt.RightButton:
            if lane not in self.ctx.selected:
                self.ctx.set_selected([lane])
            self.show_menu()
        elif double:
            lane_actions.rename(self.ctx, lane, self)
        elif mods & Qt.ControlModifier:
            self._ctrl_selecting = True
            self.ctx.toggle_selected(lane)
        else:
            self.ctx.set_selected([] if self.ctx.selected == [lane] else [lane])

    def _tol(self):
        return 6 * (self.ctx.t1 - self.ctx.t0) / max(1, self.vb.width())   # ~6 pixels

    def _plot_clicked(self, x, y, mods, button):
        lane = self.lane_at(y)
        if button == Qt.LeftButton and mods & Qt.ShiftModifier:
            self.sc.add_marker(x)
            return
        if button == Qt.RightButton and mods & Qt.ShiftModifier:
            for track, it in self.sc.items_at(x, self._tol()):
                self.sc.remove_item(track, it)
                break
            return
        if button == Qt.RightButton:
            if lane is not None and lane not in self.ctx.selected:
                self.ctx.set_selected([lane])
            self.show_menu(t=x, lane=lane)
        elif button == Qt.LeftButton and mods & Qt.ControlModifier and lane is not None:
            self._ctrl_selecting = True
            self.ctx.toggle_selected(lane)
        elif button == Qt.LeftButton:
            self.ctx.set_cursor(x)

    def keyReleaseEvent(self, ev):
        if ev.key() == Qt.Key_Control and self._ctrl_selecting:
            self._ctrl_selecting = False
            if len(self.ctx.selected) >= 2:
                self.show_menu()
        super().keyReleaseEvent(ev)

    def show_menu(self, pos=None, t=None, lane=None):
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        if t is not None:
            self.sc.item_menu(m, t, self._tol(), self)
        sub = lane_actions.build_menu(self.ctx, list(self.ctx.selected), self, view=self)
        for a in sub.actions():
            m.addAction(a)
        # repère de synchro (n'importe quelle source) : tout en bas du menu ; la fenêtre de
        # synchronisation est dans Outils ▸ Synchronisation
        if t is not None and lane is not None and self.ctx.rec is not None:
            from .sync import signal_point
            sp = signal_point(self.ctx, lane, t)
            m.addSeparator()
            a = m.addAction(f"⟷ {tr('Synchro : marquer ici')}" + (f"  ({sp[0].name})" if sp else ""),
                            lambda: self.ctx.sync.add_signal(*sp))
            a.setEnabled(sp is not None)
        if not m.actions():
            return
        m.exec(pos or QCursor.pos())

    def _draw_sync(self):
        """Repères de synchro : un trait par marque, là où elle est actuellement ; même numéro =
        même repère. Trait plein = groupe d'acquisition, tirets = vidéo, pointillé = GPS."""
        for ln in self._sync_lines:
            self.removeItem(ln)
        self._sync_lines = []
        from .sync import SYNC_COLOR
        sync = self.ctx.sync
        if not sync.visible:
            return
        styles = {"group": (Qt.SolidLine, ""), "camera": (Qt.DashLine, "▶"), "gps": (Qt.DotLine, "⌖")}
        for n, mk in enumerate(sync.markers):
            for key in mk["marks"]:
                t = sync.time(n, key)
                if t is None:
                    continue
                style, sfx = styles.get(key.split(":", 1)[0], (Qt.SolidLine, ""))
                lab = f"{n + 1}{sfx}"
                ln = pg.InfiniteLine(t, angle=90, movable=False, pen=pg.mkPen(SYNC_COLOR, width=2, style=style),
                                     label=lab, labelOpts={"position": 0.97, "color": SYNC_COLOR})
                ln.setZValue(30)
                self.addItem(ln, ignoreBounds=True)
                self._sync_lines.append(ln)

    def _show_pending(self):
        """Événement commencé au clavier : zone du début jusqu'au curseur."""
        p = self.sc.pending
        if p is None:
            if not getattr(self, "_dragging_event", False):
                self.ev_region.hide()
            return
        self.ev_region.setRegion(tuple(sorted((p[2], self.ctx.cursor))))
        self.ev_region.show()

    def _shift_drag(self, x0, x, finished):
        from ..scoring.tracks import EventTrack
        if not isinstance(self.sc.active, EventTrack):
            if finished:
                self.ctx.status.emit(tr("Maj+glisser : choisir d'abord une piste d'événements (panneau Scoring)"))
            return
        if not finished:
            self._dragging_event = True
            self.ev_region.setRegion((min(x0, x), max(x0, x)))
            self.ev_region.show()
            return
        self._dragging_event = False
        self.ev_region.hide()
        self.sc.add_event(x0, x)

    def _label_drag(self, y0, y, finished):
        geo = self.geo
        n = len(geo)
        src = self.lane_at(y0)
        k = sum(1 for g in geo if g[3] > y)                 # insertion avant la bande k
        if not finished:
            self.drop_line.setValue(geo[k][1] if k < n else (geo[-1][2] if geo else 0))
            self.drop_line.show()
            return
        self.drop_line.hide()
        if src is None:
            return
        vis = [g[0] for g in geo]
        before = vis[k] if k < n else None
        if before is src or (k > 0 and vis[k - 1] is src):
            return
        self.ctx.move_lane(src, before)

    # ------------------------------------------------------------------ navigation
    def _set_xrange(self, t0, t1):
        self._syncing = True
        self.vb.setXRange(t0, t1, padding=0)
        self._syncing = False

    def _on_xrange(self, *_):
        if not self._syncing:
            t0, t1 = self.vb.viewRange()[0]
            self.ctx.set_view(t0, t1)
        if self.ctx.rec is not None and self.geo:
            self._refresh()                 # immédiat : évite une image où la zone nouvelle est vide
        else:
            self.schedule()

    def _on_ctx_view(self, t0, t1):
        a, b = self.vb.viewRange()[0]
        if abs(a - t0) > 1e-9 or abs(b - t1) > 1e-9:
            self._set_xrange(t0, t1)
            self.schedule()

    def step_epoch(self, n, wheel=False):
        """← / → et molette : avance de n époques de la piste d'époques active, curseur
        compris (placé au milieu de l'époque). Sans piste d'époques : n fenêtres (flèches,
        comme Ctrl+← / →) ou n dixièmes de fenêtre (molette)."""
        from ..scoring.tracks import EpochTrack
        c = self.ctx
        if c.rec is None:
            return
        tr_ = c.scoring.active_epoch() or next((t for t in c.rec.tracks if isinstance(t, EpochTrack)), None)
        if tr_ is None:
            self.scroll(0.1 * n if wheel else n)
            return
        e = tr_.epoch * n
        cur = c.cursor if c.t0 <= c.cursor < c.t1 else c.t0 + 1e-6
        a, _b = tr_.epoch_bounds(cur)
        c.set_view(c.t0 + e, c.t1 + e)
        c.set_cursor(a + e + tr_.epoch / 2)            # milieu de l'époque (image vidéo affichée)

    def scroll(self, frac):
        """Défilement (molette, fenêtre précédente / suivante) : le curseur, donc le cadre de
        l'époque de scorage, avance avec la vue et garde sa place à l'écran."""
        c = self.ctx
        t0, t1 = c.t0, c.t1
        w = t1 - t0
        cur = c.cursor
        inside = t0 <= cur <= t1
        c.set_view(t0 + frac * w, t1 + frac * w)
        dt = c.t0 - t0                                 # décalage réel (bornes de l'enregistrement)
        if inside and dt:
            c.set_cursor(min(max(cur + dt, c.t0), c.t1))

    def zoom(self, factor, pivot=None):
        t0, t1 = self.ctx.t0, self.ctx.t1
        if pivot is None:
            pivot = (t0 + t1) / 2
        w = min(max((t1 - t0) * factor, 0.05), self.ctx.rec.duration)
        a = pivot - (pivot - t0) * w / (t1 - t0)
        self.ctx.set_view(a, a + w)

    def set_window(self, w):
        c = (self.ctx.t0 + self.ctx.t1) / 2
        if self.ctx.t1 - self.ctx.t0 >= self.ctx.rec.duration - 1e-6:
            c = self.ctx.cursor if self.ctx.cursor > 0 else w / 2
        self.ctx.set_view(c - w / 2, c + w / 2)

    # ------------------------------------------------------------------ curseur
    def _on_cursor(self, t):
        if abs(self.cursor_line.value() - t) > 1e-9:
            self.cursor_line.blockSignals(True)
            self.cursor_line.setValue(t)
            self.cursor_line.blockSignals(False)

    def _cursor_dragged(self, t):
        self.ctx.cursor = t
        self.ctx.cursorMoved.emit(t)

    # ------------------------------------------------------------------ amplitude
    def zoom_amp(self, f, lanes=None):
        """Multiplie l'amplitude affichée (gain) des bandes sélectionnées, ou de
        toutes les bandes visibles s'il n'y a pas de sélection. ×2 = plage ÷2."""
        targets = lanes if lanes is not None else (self.ctx.selected or self.visible())
        for l in targets:
            l.gain = float(np.clip(l.gain * f, 1e-4, 1e4))
        self._ver += 1
        self.ctx.channelsChanged.emit()

    def reset_amp(self, lanes=None):
        for l in (lanes if lanes is not None else (self.ctx.selected or self.visible())):
            l.gain = 1.0
        self._ver += 1
        self.ctx.channelsChanged.emit()

    def fit_range(self, lane):
        """(min − 5 %, max + 5 %) de la bande sur la fenêtre affichée (comme l'échelle automatique)."""
        self._refresh(force_fetch=True, draw=False)
        r = self.window_range(lane)
        if r is None:
            base, amp = robust_scale(self._lane_values(lane))
            return base - amp, base + amp
        return r

    def set_clip(self, on: bool):
        self.clip = on
        self._ver += 1
        self.schedule()

    def _lane_values(self, lane):
        if lane.mode in STACK_MODES:                   # aires empilées : le total (ou 0–100 %)
            _x, cum = self._stack_values(lane)
            return cum[-1] if cum is not None else np.empty(0, np.float32)
        ys = [self.bufs[t.uid].y for t in lane.traces if t.uid in self.bufs]
        return np.concatenate(ys) if ys else np.empty(0, np.float32)

    AUTO_PAD = 0.05                  # échelle automatique : marge de 5 % de (max − min) de chaque côté

    def _window_values(self, lane):
        """Valeurs de la voie dans la fenêtre AFFICHÉE seulement (les tampons débordent de
        part et d'autre pour le défilement)."""
        t0, t1 = self.ctx.t0, self.ctx.t1
        if lane.mode in STACK_MODES:
            x, cum = self._stack_values(lane)
            if cum is None:
                return np.empty(0, np.float32)
            return cum[-1][(x >= t0) & (x <= t1)]
        ys = []
        for t in lane.traces:
            b = self.bufs.get(t.uid)
            if b is not None and len(b.x):
                ys.append(b.y[(b.x >= t0) & (b.x <= t1)])
        return np.concatenate(ys) if ys else np.empty(0, np.float32)

    def window_range(self, lane):
        """(min − 5 %, max + 5 %) de la voie sur la fenêtre affichée (5 % de max − min) ;
        None sans valeur. Signal plat : ± 5 % de sa valeur (ou ± 1)."""
        v = self._window_values(lane)
        v = v[np.isfinite(v)]
        if not v.size:
            return None
        lo, hi = float(v.min()), float(v.max())
        d = hi - lo
        if d <= 0:
            d = abs(lo) or 1.0 / self.AUTO_PAD
            return lo - self.AUTO_PAD * d, hi + self.AUTO_PAD * d
        return lo - self.AUTO_PAD * d, hi + self.AUTO_PAD * d

    def _stack_scale(self, l):
        """Aires empilées : de 0 au total (99,5e percentile) ; 0–100 % en « stackpct »."""
        if l.mode == "stackpct":
            l.set_range(0.0, 100.0)
            return
        tot = self._lane_values(l)
        tot = tot[np.isfinite(tot)]
        l.set_range(0.0, float(np.percentile(tot, 99.5)) if tot.size and np.percentile(tot, 99.5) > 0 else 1.0)

    def autoscale(self, lanes=None):
        """Échelle automatique sur la fenêtre affichée (touche A : toutes les bandes) : du min
        − 5 % au max + 5 % de (max − min) ; aires empilées : de 0 au max + 5 % ; 0–100 % fixe."""
        self._refresh(force_fetch=True, draw=False)
        for l in (lanes if lanes is not None else self.visible()):
            if l.mode == "tf":
                if l.tf is not None:
                    l.tf["clim"] = None
                    self.tf.pop(l.uid, None)
                continue
            if l.mode == "stackpct":
                l.set_range(0.0, 100.0)
                continue
            r = self.window_range(l)
            if r is None:
                continue
            lo, hi = r
            if l.mode in STACK_MODES:
                lo = 0.0
            l.set_range(lo, hi)                     # (gain remis à 1, échelle définitive)
        self._ver += 1
        self.schedule()
        self.ctx.channelsChanged.emit()

    def autoscale_all(self):
        self.autoscale(None)

    def _initial_scale(self):
        """Bandes sans échelle : sur toute la nuit via la pyramide si prête,
        sinon sur la fenêtre (et recalcul quand la pyramide sera prête)."""
        todo = [l for l in self.visible() if l.amp <= 0 and l.mode != "tf"]
        if not todo:
            return
        self._refresh(force_fetch=False, draw=False)
        for l in todo:
            self._scale_lane(l)
        self._ver += 1
        self.schedule()
        self.ctx.channelsChanged.emit()

    def _scale_lane(self, l):
        if l.mode in STACK_MODES:
            if not all(t.uid in self.bufs for t in l.traces):
                self._refresh(force_fetch=True, draw=False)
            self._stack_scale(l)
            return
        res = [scale_from_pyramid(t.channel, self.ctx.pyramids.get(id(t.channel.group))) for t in l.traces]
        if all(r is not None for r in res):
            l.base = float(np.median([r[0] for r in res]))
            l.amp = float(max(abs(r[0] - l.base) + r[1] for r in res))
            l.auto = False
        else:
            if not any(t.uid in self.bufs for t in l.traces):
                self._refresh(force_fetch=True, draw=False)
            l.base, l.amp = robust_scale(self._lane_values(l))
            l.auto = True                   # provisoire : à refaire quand la pyramide sera prête
        if l.mode == "map" and l.base - l.amp < 0 <= l.base:
            pass

    def _on_pyramid(self, _name):
        self._token += 1                    # invalide un éventuel préchargement en cours
        self.bufs.clear()                   # meilleure résolution disponible
        redo = [l for l in self.visible() if getattr(l, "auto", False)]
        for l in redo:
            self._scale_lane(l)
        if redo:
            self._ver += 1
            self.ctx.channelsChanged.emit()
        self.schedule()

    def invalidate(self):
        self._token += 1
        self.bufs.clear()
        self.tf.clear()
        self.schedule()

    # ------------------------------------------------------------------ rendu
    def schedule(self, *_):
        if not self._timer.isActive():
            self._timer.start()

    def _fetch(self, t, t0, t1, npx):
        b = fetch_buffer(t, t0, t1, npx, self.ctx.pyramid_for(t.channel))
        self._bufver += 1
        b.ver = self._bufver
        return b

    def _start(self, fn, token, slot):
        job = _Job(fn, token)
        job.signals.done.connect(slot)
        self._jobs.add(job)
        QThreadPool.globalInstance().start(job)

    def _maybe_prefetch(self, t0, t1, npx):
        if self._prefetching:
            return
        w = t1 - t0
        traces = [t for l in self.visible() if l.mode != "tf" for t in l.traces]
        need = any(t.uid in self.bufs and (t0 - self.bufs[t.uid].lo < PREFETCH_EDGE * w
                                           or self.bufs[t.uid].hi - t1 < PREFETCH_EDGE * w) for t in traces)
        if not need:
            return
        self._prefetching = True
        self._token += 1
        jobs = [(t, self.ctx.pyramid_for(t.channel)) for t in traces]
        self._start(lambda: {t.uid: fetch_buffer(t, t0, t1, npx, p) for t, p in jobs}, self._token, self._prefetched)

    def _prefetched(self, bufs, token):
        self._prefetching = False
        self._jobs = {j for j in self._jobs if j.token != token}
        if not bufs or token != self._token or self.ctx.rec is None:
            return
        t0, t1 = self.vb.viewRange()[0]
        w = max(t1 - t0, 1e-6)
        for uid, b in bufs.items():
            if b.lo <= t0 and b.hi >= t1 and 1 / REZOOM < b.w / w < REZOOM:
                self._bufver += 1
                b.ver = self._bufver
                self.bufs[uid] = b
        self.schedule()

    # --- temps-fréquence (asynchrone)
    def _tf_key(self, l):
        p = l.tf or {}
        return tuple(sorted((k, str(v)) for k, v in p.items() if k not in ("clim", "cmap"))) + (l.traces[0].spec.__repr__(),)

    def _request_tf(self, l, t0, t1, npx):
        w = t1 - t0
        lo, hi = max(0.0, t0 - TF_BUFFER * w), min(self.ctx.rec.duration, t1 + TF_BUFFER * w)
        self._tf_token = getattr(self, "_tf_token", 0) + 1
        tok = self._tf_token
        self.tf_pending[l.uid] = tok
        ch, p, key, uid = l.traces[0].channel, dict(l.tf or {}), self._tf_key(l), l.uid
        n = int(npx * (hi - lo) / max(w, 1e-9))

        def job():
            r = compute_tf(ch, lo, hi, p, n)
            if r is not None:
                r["key"], r["w"], r["uid"] = key, w, uid
            return r
        self._start(job, tok, self._tf_done)

    def _tf_done(self, r, token):
        self._jobs = {j for j in self._jobs if j.token != token}
        if r is None:
            for k, v in list(self.tf_pending.items()):
                if v == token:
                    self.tf_pending.pop(k)
            return
        if self.tf_pending.get(r["uid"]) != token:
            return
        self.tf_pending.pop(r["uid"], None)
        self.tf[r["uid"]] = r
        self.schedule()
        self._update_cbars()

    def _stack_values(self, l):
        """(x, cumuls) des traces d'une voie en aires empilées : une ligne par trace, cumul
        des traces précédentes (valeurs négatives ramenées à 0) ; % du total en « stackpct »."""
        bs = [self.bufs.get(t.uid) for t in l.traces]
        if any(b is None or len(b.x) < 2 for b in bs):
            return None, None
        x = bs[0].x[0::2] if bs[0].env else bs[0].x
        V = []
        for b in bs:
            bx, by = (b.x[0::2], (b.y[0::2] + b.y[1::2]) / 2) if b.env else (b.x, b.y)
            v = by if len(bx) == len(x) and np.array_equal(bx, x) else np.interp(x, bx, by)
            V.append(np.clip(np.nan_to_num(v, nan=0.0), 0, None))
        cum = np.cumsum(np.array(V, dtype=np.float64), axis=0)
        if l.mode == "stackpct":
            tot = cum[-1]
            cum = np.where(tot > 0, 100.0 * cum / np.where(tot > 0, tot, 1.0), np.nan)
        return x, cum

    def _draw_stack(self, l, top, bot, c, h):
        state = (tuple(self.bufs[t.uid].ver for t in l.traces if t.uid in self.bufs), c, l.base, l.amp, l.gain,
                 l.mode, self._ver)
        if self.drawn.get(("stack", l.uid)) == state:
            return
        x, cum = self._stack_values(l)
        if x is None:
            return
        amp = l.amp if l.amp > 0 else 1.0
        k = 0.5 / amp * l.gain * h
        y0 = float(np.clip((0.0 - l.base) * k, -0.5 * h, 0.5 * h) + c)
        for t, yc in zip(l.traces, cum):
            cur = self.curves.get(t.uid)
            if cur is None:
                continue
            y = np.clip((yc - l.base) * k, -0.5 * h, 0.5 * h) + c
            cur.setFillLevel(y0)
            cur.set_fast(x, y.astype(np.float64), "finite")
            self.drawn[t.uid] = None
        self.drawn[("stack", l.uid)] = state

    def _draw_image(self, l, top, bot, h, t0, t1, w, npx):
        im = self.images.get(l.uid)
        if im is None:
            return
        if l.mode == "tf":
            r = self.tf.get(l.uid)
            ok = (r is not None and r["key"] == self._tf_key(l) and r["lo"] <= max(t0, 0) + 1e-6
                  and r["hi"] >= min(t1, self.ctx.rec.duration) - 1e-6 and 1 / REZOOM < r["w"] / w < REZOOM)
            near_edge = ok and (t0 - r["lo"] < PREFETCH_EDGE * w and r["lo"] > 0
                                or r["hi"] - t1 < PREFETCH_EDGE * w and r["hi"] < self.ctx.rec.duration - 1e-6)
            if (not ok or near_edge) and l.uid not in self.tf_pending:
                self._request_tf(l, t0, t1, npx)        # l'image actuelle reste affichée pendant le calcul
            if r is None:
                return
            clim = (l.tf or {}).get("clim") or r["levels"]
            state = (id(r), top, bot, tuple(clim), (l.tf or {}).get("cmap"))
            if self.drawn.get(-l.uid - 1) == state:
                return
            t = r["t"]
            dt = (t[-1] - t[0]) / max(1, len(t) - 1)
            im.setImage(r["P"].T, levels=clim, lut=lut((l.tf or {}).get("cmap", "inferno")), autoLevels=False)
            im.setRect(QRectF(t[0] - dt / 2, bot, dt * len(t), h))
            self.drawn[-l.uid - 1] = state
            return
        # carte d'intensité : couleur = valeur de la 1re trace, plage = plage de la bande
        tr0 = l.traces[0]
        b = self.bufs.get(tr0.uid)
        if b is None or len(b.x) < 2:
            return
        lo, hi = l.range
        state = (b.ver, top, bot, lo, hi, l.cmap)
        if self.drawn.get(-l.uid - 1) == state:
            return
        if b.env:
            x = b.x[0::2]
            v = b.y[1::2] if lo >= 0 else (b.y[0::2] + b.y[1::2]) / 2
        else:
            x, v = b.x, b.y
        dx = (x[-1] - x[0]) / max(1, len(x) - 1)
        v = np.nan_to_num(v, nan=lo).astype(np.float32)
        im.setImage(v[:, None], levels=(lo, hi), lut=lut(l.cmap or "inferno"), autoLevels=False)
        im.setRect(QRectF(x[0] - dx / 2, bot, dx * len(x), h))
        self.drawn[-l.uid - 1] = state

    def _check_problems(self):
        """⚠ devant le nom d'une voie dont un traitement ne peut pas être calculé (retrait de
        groupe sans groupe d'affichage, erreur de calcul) ; la raison dans la barre d'état."""
        probs = {}
        for l, *_r in self.geo:
            for t in l.traces:
                p = channel_problem(t.channel)
                if p:
                    probs[l.uid] = (l.name, p)
                    break
        if probs.keys() == self._problems.keys():
            return
        new = [v for k, v in probs.items() if k not in self._problems]
        self._problems = probs
        self._ticks()
        if new:
            name, p = new[0]
            why = (tr("la voie n'est dans aucun groupe d'affichage, ou y est seule : retrait de la moyenne "
                      "/ médiane du groupe sans effet") if p == "group"
                   else tr("erreur de calcul d'un traitement") + " : " + p[6:])
            self.ctx.status.emit(f"⚠ {name} : {why}")

    def _refresh(self, force_fetch=False, draw=True):
        rec = self.ctx.rec
        if rec is None:
            return
        tic = time.perf_counter()
        t0, t1 = self.vb.viewRange()[0]
        w = max(t1 - t0, 1e-6)
        npx = max(200, int(self.vb.width()))
        for l, top, bot, c, h in self.geo:
            if l.mode != "tf":
                for t in (l.traces if l.mode in ("line",) + STACK_MODES else l.traces[:1]):
                    b = self.bufs.get(t.uid)
                    if (force_fetch or b is None or b.chan != id(t.channel)       # traitement changé
                            or t0 < b.lo - 1e-9 or t1 > b.hi + 1e-9
                            or not (1 / REZOOM < b.w / w < REZOOM)
                            or (b.env and npx > 1.25 * b.npx)):   # vue élargie (fenêtre agrandie) : plus de détail
                        self.bufs[t.uid] = self._fetch(t, t0, t1, npx)
            if not draw:
                continue
            if l.mode in STACK_MODES:
                self._draw_stack(l, top, bot, c, h)
                continue
            if l.mode != "line":
                self._draw_image(l, top, bot, h, t0, t1, w, npx)
                continue
            amp = l.amp if l.amp > 0 else 1.0
            k = 0.5 / amp * l.gain * h
            clip = self.clip if l.clip is None else l.clip
            for t in l.traces:
                b = self.bufs[t.uid]
                state = (b.ver, c, k, l.base, clip, self._ver)
                if self.drawn.get(t.uid) == state:
                    continue                # rien n'a changé : simple translation de la vue
                y = (b.y - l.base) * k
                if clip:
                    np.clip(y, -0.5 * h, 0.5 * h, out=y)
                y += c
                cur = self.curves.get(t.uid)
                if cur is None:             # voie pas encore construite (reconstruction en attente)
                    continue
                cur.set_fast(b.x, y, "finite" if b.has_nan else "all")
                self.drawn[t.uid] = state
        self._check_problems()
        if draw:
            self.renderTime.emit((time.perf_counter() - tic) * 1000)
            self._maybe_prefetch(t0, t1, npx)
