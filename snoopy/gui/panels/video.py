"""Brique « Vidéo » : image de chaque caméra (groupe vidéo) à l'instant du
curseur — pendant le scorage, le curseur est au milieu de l'époque à scorer.

Le décodage (PyAV / FFmpeg) tourne dans un fil à part et seule la dernière
demande compte : la vidéo ne ralentit jamais le scorage, elle « saute » au
dernier instant demandé. Lecture continue possible (▶, vitesse réglable).
"""
from __future__ import annotations

import bisect
import os
import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from ..i18n import tr
from ..timeaxis import fmt_clock
from . import Panel, register
from ..theme import css


class _Bridge(QObject):
    frame = Signal(int, object, str)          # groupe, QImage (ou None), texte


class _Decoder:
    """Décodeur d'un groupe vidéo, dans son propre fil."""

    def __init__(self, gi, group, bridge):
        self.gi, self.group, self.bridge = gi, group, bridge
        self.files = sorted(group.files, key=lambda f: f.start)
        self.starts = [f.start for f in self.files]
        self._req = None                      # (t, w, h) : dernière demande
        self._cv = threading.Condition()
        self._stop = False
        self._open = {}                       # chemin -> (container, stream)
        self._last = {}                       # chemin -> temps (s) de la dernière image décodée
        self._iters = {}
        self.opts = dict(DEFAULT_OPTS)        # réglages d'image (lus par le fil à chaque image)
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()

    def request(self, t, w, h):
        with self._cv:
            self._req = (t, w, h)
            self._cv.notify()

    def close(self):
        with self._cv:
            self._stop = True
            self._cv.notify()

    # --- fil de décodage
    def _run(self):
        while True:
            with self._cv:
                while self._req is None and not self._stop:
                    self._cv.wait()
                if self._stop:
                    break
                req, self._req = self._req, None
            try:
                img, txt = self._frame(*req)
            except Exception as e:            # noqa: BLE001
                img, txt = None, f"{tr('Erreur vidéo')} : {e}"
            self.bridge.frame.emit(self.gi, img, txt)
        for c, _s in self._open.values():
            try:
                c.close()
            except Exception:                 # noqa: BLE001
                pass

    def _file_at(self, t):
        i = bisect.bisect_right(self.starts, t) - 1
        if i >= 0:
            f = self.files[i]
            if t < f.start + max(f.span, 0.001):
                return f
        return None

    def _stream(self, path):
        if path not in self._open:
            import av
            c = av.open(path)
            s = c.streams.video[0]
            s.thread_type = "AUTO"
            self._open[path] = (c, s)
        return self._open[path]

    def _frame(self, t, w, h):
        f = self._file_at(t)
        if f is None:
            return None, tr("Pas de vidéo à cet instant")
        if not os.path.isfile(f.path):
            return None, f"{tr('Introuvable')} : {os.path.basename(f.path)}"
        c, s = self._stream(f.path)
        fps = float(s.average_rate or self.group.fps or 25)
        half = 0.5 / fps
        local = (t - f.start) / (f.scale or 1.0)        # étirement : correction de dérive
        stamp = ""
        if f.timestamps:                            # _Timers.txt : image dont l'heure correspond
            from ...io.videotimers import frame_at, read_timers
            times = read_timers(f.timestamps)
            if times is not None and len(times):
                i = frame_at(times, local)
                stamp = f" · {tr('image')} {i}"
                local = (i + 0.25) / fps            # temps dans le fichier vidéo de cette image
        last = self._last.get(f.path)               # (temps, image) de la dernière image décodée
        it = self._iters.get(f.path)
        if last is not None and abs(local - last[0]) <= half:
            fr = last[1]                            # même image (redimensionnement, réaffichage)
        else:
            # lecture continue : on avance sans seek si l'image demandée est juste après
            if it is None or last is None or not (last[0] < local <= last[0] + 2.0):
                from ...io.videoseek import seek_decode
                it = seek_decode(c, s, local)          # (index sans image clé : AVI de certains enregistreurs)
                self._iters[f.path] = it
            fr = None
            for fr in it:
                if fr.time is None or fr.time >= local - half:
                    break
            if fr is None:
                self._iters.pop(f.path, None)
                return None, tr("Fin du fichier vidéo")
            self._last[f.path] = (fr.time if fr.time is not None else local, fr)
        local = self._last[f.path][0]
        return render_frame(fr, w, h, dict(self.opts)), f"{os.path.basename(f.path)} · {local:.2f} s{stamp}"


# ---------------------------------------------------------------------------
# réglages d'image par caméra : visible, zoom (+ centre), luminosité, contraste
DEFAULT_OPTS = {"visible": True, "zoom": 1.0, "cx": 0.5, "cy": 0.5, "brightness": 0, "contrast": 100}
ZOOM_MAX = 8.0


def crop_rect(opts):
    """Partie de l'image montrée, en coordonnées normalisées (x0, y0, largeur, hauteur)."""
    z = min(max(float(opts.get("zoom", 1.0)), 1.0), ZOOM_MAX)
    s = 1.0 / z
    x0 = min(max(float(opts.get("cx", 0.5)) - s / 2, 0.0), 1.0 - s)
    y0 = min(max(float(opts.get("cy", 0.5)) - s / 2, 0.0), 1.0 - s)
    return x0, y0, s, s


def _lut(opts):
    """Table luminosité (−100…100) / contraste (%, 100 = inchangé) ; None si neutre."""
    b, c = int(opts.get("brightness", 0)), int(opts.get("contrast", 100))
    if b == 0 and c == 100:
        return None
    import numpy as np
    x = np.arange(256, dtype=np.float32)
    return np.clip((x - 128.0) * (c / 100.0) + 128.0 + b * 1.28, 0, 255).astype(np.uint8)


def render_frame(fr, w, h, opts):
    """Image PyAV -> QImage tenant dans w × h : zoom (recadrage), luminosité, contraste."""
    import numpy as np
    x0, y0, sw, sh = crop_rect(opts)
    if sw >= 0.999:
        # mise à l'échelle par FFmpeg (bien plus rapide qu'en Qt), proportions conservées
        k = min(w / fr.width, h / fr.height, 1.0)
        rgb = fr.reformat(width=max(2, int(fr.width * k)) // 2 * 2, height=max(2, int(fr.height * k)) // 2 * 2,
                          format="rgb24").to_ndarray()
    else:                                               # zoom : recadrage à la résolution d'origine
        full = fr.to_ndarray(format="rgb24")
        H, W = full.shape[:2]
        a, b = int(round(x0 * W)), int(round(y0 * H))
        rgb = full[b:b + max(2, int(round(sh * H))), a:a + max(2, int(round(sw * W)))]
    lut = _lut(opts)
    if lut is not None:
        rgb = lut[rgb]
    rgb = np.ascontiguousarray(rgb)                     # lignes FFmpeg parfois alignées (padding)
    hh, ww, _ = rgb.shape
    img = QImage(rgb.data, ww, hh, 3 * ww, QImage.Format_RGB888).copy()
    if sw < 0.999:
        img = img.scaled(max(2, int(w)), max(2, int(h)), Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return img


class _View(QLabel):
    """Image d'une caméra. Molette = zoom autour de la souris ; glisser = déplacer l'image
    zoomée ; double-clic = image entière."""

    def __init__(self, panel=None, gi=0):
        super().__init__()
        self.panel, self.gi = panel, gi
        self._drag = None
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(80, 60)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setStyleSheet(css("background:#000; color:#565f89;"))

    def _uv(self, pos):
        """Position de la souris dans l'image affichée (0…1), ou None hors image."""
        pm = self.pixmap()
        if pm is None or pm.isNull():
            return None
        pw, ph = pm.width(), pm.height()
        u = (pos.x() - (self.width() - pw) / 2) / max(pw, 1)
        v = (pos.y() - (self.height() - ph) / 2) / max(ph, 1)
        return min(max(u, 0.0), 1.0), min(max(v, 0.0), 1.0)

    def wheelEvent(self, ev):
        if self.panel is None:
            return super().wheelEvent(ev)
        uv = self._uv(ev.position()) or (0.5, 0.5)
        self.panel.zoom_at(self.gi, 1.25 if ev.angleDelta().y() > 0 else 1 / 1.25, *uv)
        ev.accept()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton and self.panel is not None:
            self._drag = ev.position()
            self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._drag is not None and self.panel is not None:
            pm = self.pixmap()
            if pm is not None and not pm.isNull():
                d = ev.position() - self._drag
                self._drag = ev.position()
                self.panel.pan(self.gi, -d.x() / max(pm.width(), 1), -d.y() / max(pm.height(), 1))
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        self._drag = None
        self.unsetCursor()
        super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        if self.panel is not None:
            self.panel.set_opts(self.gi, zoom=1.0, cx=0.5, cy=0.5)


class _CamBar(QWidget):
    """Barre d'une caméra, juste au-dessus de son image : visible, nom / état, luminosité,
    contraste, zoom, réinitialiser."""

    def __init__(self, panel, gi, name):
        super().__init__()
        from PySide6.QtWidgets import QCheckBox, QSlider
        self.panel, self.gi = panel, gi
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.vis = QCheckBox(name)
        self.vis.setChecked(True)
        self.vis.setToolTip(tr("Afficher / masquer cette caméra"))
        self.vis.setStyleSheet(css("color:#c0caf5; font-weight:bold;"))
        self.vis.toggled.connect(lambda on: panel.set_opts(gi, visible=bool(on)))
        self.info = QLabel()
        self.info.setStyleSheet(css("color:#a9b1d6;"))
        self.info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lay.addWidget(self.vis)
        lay.addWidget(self.info, 1)

        def slider(lo, hi, tip, key, icon):
            lab = QLabel(icon)
            lab.setToolTip(tip)
            s = QSlider(Qt.Horizontal, minimum=lo, maximum=hi)
            s.setFixedWidth(64)
            s.setToolTip(tip)
            s.valueChanged.connect(lambda v: panel.set_opts(gi, **{key: int(v)}))
            lay.addWidget(lab)
            lay.addWidget(s)
            return s, lab
        self.bright, lb = slider(-100, 100, tr("Luminosité"), "brightness", "☀")
        self.contrast, lc = slider(20, 300, tr("Contraste"), "contrast", "◐")

        def tb(text, tip, fn):
            b = QToolButton(text=text)
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.clicked.connect(fn)
            lay.addWidget(b)
            return b
        bm = tb("−", tr("Dézoomer"), lambda: panel.zoom_at(gi, 1 / 1.25))
        self.zoom = QLabel("×1")
        self.zoom.setToolTip(tr("Zoom : molette sur l'image ; glisser = déplacer ; double-clic = image entière"))
        lay.addWidget(self.zoom)
        bp = tb("+", tr("Zoomer"), lambda: panel.zoom_at(gi, 1.25))
        br = tb("↺", tr("Réinitialiser l'image (zoom, luminosité, contraste)"), lambda: panel.reset_opts(gi))
        self._adjust = [lb, self.bright, lc, self.contrast, bm, self.zoom, bp, br]

    def show_opts(self, o):
        """Réglages -> widgets, sans renvoyer de signal."""
        for wdg, v in ((self.vis, o["visible"]), (self.bright, o["brightness"]), (self.contrast, o["contrast"])):
            wdg.blockSignals(True)
            (wdg.setChecked if wdg is self.vis else wdg.setValue)(v)
            wdg.blockSignals(False)
        self.zoom.setText(f"×{o['zoom']:.2g}")
        for wdg in self._adjust:
            wdg.setEnabled(bool(o["visible"]))
        self.bright.setToolTip(f"{tr('Luminosité')} : {o['brightness']:+d}")
        self.contrast.setToolTip(f"{tr('Contraste')} : {o['contrast']} %")


@register
class VideoPanel(Panel):
    title = "Vidéo"
    area = "right"
    visible_by_default = False

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.bridge = _Bridge()
        self.bridge.frame.connect(self._show)
        self.decoders = []
        self.views, self.infos = [], []
        self.box = QVBoxLayout()
        self.box.setContentsMargins(0, 0, 0, 0)
        self.empty = QLabel(tr("Aucune vidéo dans cet enregistrement."))
        self.empty.setAlignment(Qt.AlignCenter)
        self.box.addWidget(self.empty)

        # lecture / vitesse / son : affichés dans la barre principale (lecture des signaux
        # même sans vidéo) ; la logique de lecture reste ici
        self.b_play = QToolButton(text="⏵")
        self.b_play.setToolTip(tr("Lecture / pause : le curseur avance, la vidéo suit (Espace)"))
        self.b_play.setCheckable(True)
        self.b_play.toggled.connect(self._play)
        self.speed = QComboBox()
        for s in (0.25, 0.5, 1, 2, 4, 8, 10, 15, 20, 30):
            self.speed.addItem(f"×{s:g}", s)
        self.speed.setCurrentIndex(2)
        self.speed.currentIndexChanged.connect(lambda *_: self._audio_stop())
        self.b_sound = QToolButton(text="🔊")
        self.b_sound.setCheckable(True)
        self.b_sound.setChecked(True)
        self.b_sound.setToolTip(tr("Son de la vidéo pendant la lecture (×1 seulement)"))
        self.b_sound.toggled.connect(self._sound_toggled)
        self.audio = None                     # (AudioPlayer, groupe, fichier)
        self._last_t = None                   # dernier instant posé par la lecture
        self._scroll, self._rel = False, 0.5   # lecture : signaux qui défilent / place du curseur
        self.clock = QLabel()
        self.b_prev = QToolButton(text="⏮")
        self.b_prev.setToolTip(tr("Aller au début de la vidéo précédente"))
        self.b_prev.clicked.connect(lambda: self.jump(-1))
        self.b_next = QToolButton(text="⏭")
        self.b_next.setToolTip(tr("Aller au début de la vidéo suivante"))
        self.b_next.clicked.connect(lambda: self.jump(+1))
        self.speed.setToolTip(tr("Vitesse de lecture"))
        bar = QHBoxLayout()
        bar.addWidget(self.b_prev)
        bar.addWidget(self.b_next)
        bar.addWidget(self.clock, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.addLayout(self.box, 1)
        lay.addLayout(bar)

        self.timer = QTimer(self, interval=40)
        self.timer.timeout.connect(self._tick)
        self._pending = QTimer(self, singleShot=True, interval=0)   # regroupe les demandes d'un même cycle
        self._pending.timeout.connect(self._request)
        ctx.recordingOpened.connect(self._on_open)
        ctx.recordingClosed.connect(self._clear)
        ctx.cursorMoved.connect(lambda _t: self._pending.start())
        ctx.viewChanged.connect(lambda *_: self._pending.start())   # navigation sans déplacer le curseur

    # --- enregistrement
    def _clear(self):
        self.b_play.setChecked(False)
        self._audio_stop()
        for d in self.decoders:
            d.close()
        self.decoders = []
        for w in self.views + self.infos:
            self.box.removeWidget(w)
            w.deleteLater()
        self.views, self.infos = [], []
        self.empty.show()

    def _on_open(self, rec):
        self._clear()
        groups = [g for g in getattr(rec, "videos", []) if g.files]
        self.empty.setVisible(not groups)
        for gi, g in enumerate(groups):
            bar = _CamBar(self, gi, g.name)
            v = _View(self, gi)
            v.setContextMenuPolicy(Qt.CustomContextMenu)
            v.customContextMenuRequested.connect(lambda _p, gi=gi: self._video_menu(gi))
            self.box.addWidget(bar)
            self.box.addWidget(v, 1)
            self.infos.append(bar)
            self.views.append(v)
            self.decoders.append(_Decoder(gi, g, self.bridge))
            bar.show_opts(self.decoders[gi].opts)
        if groups:
            self.ctx.panelRequested.emit(type(self).__name__)
            self._pending.start()

    # --- réglages d'image par caméra (mémorisés dans le .pysleep et les layouts)
    def set_opts(self, gi, **kw):
        if gi >= len(self.decoders):
            return
        d = self.decoders[gi]
        o = dict(d.opts)
        o.update(kw)
        o["zoom"] = min(max(float(o["zoom"]), 1.0), ZOOM_MAX)
        x0, y0, s, _s = crop_rect(o)                    # centre ramené dans l'image
        o["cx"], o["cy"] = x0 + s / 2, y0 + s / 2
        d.opts = o
        self.views[gi].setVisible(bool(o["visible"]))
        self.infos[gi].show_opts(o)
        self._pending.start()

    def reset_opts(self, gi):
        self.set_opts(gi, **{k: v for k, v in DEFAULT_OPTS.items() if k != "visible"})

    def zoom_at(self, gi, factor, u=0.5, v=0.5):
        """Zoom ×factor en gardant sous la souris (u, v : position dans l'image affichée)
        le même point de la vidéo."""
        if gi >= len(self.decoders):
            return
        o = self.decoders[gi].opts
        x0, y0, s, _s = crop_rect(o)
        fx, fy = x0 + u * s, y0 + v * s                  # point de la vidéo sous la souris
        z = min(max(o["zoom"] * factor, 1.0), ZOOM_MAX)
        s2 = 1.0 / z
        self.set_opts(gi, zoom=z, cx=fx - u * s2 + s2 / 2, cy=fy - v * s2 + s2 / 2)

    def pan(self, gi, du, dv):
        """Déplace l'image zoomée (du, dv : fraction de l'image affichée)."""
        o = self.decoders[gi].opts
        if o["zoom"] <= 1.0:
            return
        s = 1.0 / o["zoom"]
        self.set_opts(gi, cx=o["cx"] + du * s, cy=o["cy"] + dv * s)

    def settings_json(self):
        """{nom de caméra: réglages} (seulement ceux qui diffèrent des réglages par défaut)."""
        out = {}
        for d in self.decoders:
            o = {k: v for k, v in d.opts.items() if DEFAULT_OPTS.get(k) != v}
            if o:
                out[d.group.name] = o
        return out

    def apply_settings(self, data):
        """Réglages mémorisés (par nom de caméra) ; caméra absente : réglages par défaut."""
        data = data if isinstance(data, dict) else {}
        for gi, d in enumerate(self.decoders):
            o = dict(DEFAULT_OPTS)
            o.update({k: v for k, v in (data.get(d.group.name) or {}).items() if k in DEFAULT_OPTS})
            self.set_opts(gi, **o)

    def _video_menu(self, gi):
        from PySide6.QtGui import QCursor
        from PySide6.QtWidgets import QMenu
        from ..sync import video_point
        m = QMenu(self)
        vp = video_point(self, gi) if gi < len(self.decoders) else None
        a = m.addAction("⟷ " + tr("Synchro : marquer cette image"), lambda: self.ctx.sync.add_video(*vp))
        a.setEnabled(vp is not None)
        m.addAction(tr("Synchronisation…"), self.ctx.sync.dialogRequested.emit)
        m.addSeparator()
        m.addAction(tr("Réinitialiser l'image (zoom, luminosité, contraste)"), lambda: self.reset_opts(gi))
        m.addAction(tr("Masquer cette caméra"), lambda: self.set_opts(gi, visible=False))
        m.exec(QCursor.pos())

    def video_time(self):
        """Instant montré : le curseur s'il est dans la fenêtre affichée, sinon le
        milieu de la fenêtre (on a navigué sans déplacer le curseur)."""
        c = self.ctx
        return c.cursor if c.t0 <= c.cursor < c.t1 else (c.t0 + c.t1) / 2

    # --- navigation entre vidéos
    def _starts(self):
        return sorted({f.start for d in self.decoders for f in d.files})

    def jump(self, step):
        """Curseur (et fenêtre) au début de la vidéo suivante / précédente."""
        c = self.ctx
        st = self._starts()
        if c.rec is None or not st:
            return
        t = self.video_time()
        nxt = [s for s in st if s > t + 0.5] if step > 0 else [s for s in st if s < t - 0.5]
        if not nxt:
            return
        t = (nxt[0] if step > 0 else nxt[-1]) + 0.01
        w = c.t1 - c.t0
        c.set_view(t - w / 2, t + w / 2)
        c.set_cursor(t)

    def _no_video_text(self, gi):
        """« Pas de vidéo » + où se trouvent les vidéos de ce groupe."""
        c, d = self.ctx, self.decoders[gi]
        t = self.video_time()
        nxt = [f.start for f in d.files if f.start > t]
        prv = [f.start + f.span for f in d.files if f.start + f.span <= t]
        txt = tr("Pas de vidéo à cet instant")
        if nxt:
            txt += "\n" + f"{tr('Prochaine vidéo')} : {fmt_clock(c.rec.start, min(nxt))}  (⏭)"
        elif prv:
            txt += "\n" + f"{tr('Dernière vidéo finie à')} {fmt_clock(c.rec.start, max(prv))}  (⏮)"
        return txt

    # --- images
    def _request(self):
        if not self.decoders or not self.isVisible():
            return
        t = self.video_time()
        self.clock.setText(fmt_clock(self.ctx.rec.start, t) if self.ctx.rec is not None else "")
        for d, v in zip(self.decoders, self.views):
            if d.opts.get("visible", True):              # caméra masquée : rien à décoder
                d.request(t, max(16, v.width()), max(16, v.height()))

    def _show(self, gi, img, txt):
        if gi >= len(self.views):
            return
        v = self.views[gi]
        if img is None:
            if txt == tr("Pas de vidéo à cet instant") and self.ctx.rec is not None:
                txt = self._no_video_text(gi)
            v.setPixmap(QPixmap())
            v.setText(txt)
        else:
            v.setPixmap(QPixmap.fromImage(img))
        self.infos[gi].info.setText(f"— {txt}")
        self.infos[gi].info.setToolTip(txt)

    def showEvent(self, ev):
        super().showEvent(ev)
        self._pending.start()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._pending.start()

    # --- lecture
    def _play(self, on):
        self.b_play.setText("⏸" if on else "⏵")
        self.ctx.playing = bool(on)
        self._last_t = None
        if on:
            from PySide6.QtCore import QSettings
            self._scroll = QSettings("SnooPy", "SnooPy").value("play_mode", "cursor") == "scroll"
            c = self.ctx
            w = max(c.t1 - c.t0, 1e-9)
            # curseur fixe à sa place dans la fenêtre (au milieu s'il est hors de la fenêtre)
            self._rel = (c.cursor - c.t0) / w if c.t0 <= c.cursor < c.t1 else 0.5
            self.timer.start()
        else:
            self.timer.stop()
            self._audio_stop()

    def _tick(self):
        c = self.ctx
        if c.rec is None:
            return
        t0 = self.video_time()
        if self._last_t is not None and abs(t0 - self._last_t) > 0.25:
            self._audio_stop()                          # curseur déplacé à la main pendant la lecture
        t = t0 + self.timer.interval() / 1000 * self.speed.currentData()
        ta = self._audio_clock(t0)
        if ta is not None:
            t = ta                                      # le son est l'horloge : image et son synchrones
        if t >= c.rec.duration:
            self.b_play.setChecked(False)
            return
        w = c.t1 - c.t0
        if self._scroll:                                 # les signaux défilent sous un curseur fixe
            c.set_view(t - self._rel * w, t - self._rel * w + w)
        elif not (c.t0 <= t < c.t1):                   # le curseur sort de la fenêtre : on tourne la page
            c.set_view(t, t + w)
        self._last_t = t
        c.set_cursor(t)

    # --- son
    def _sound_toggled(self, on):
        self.b_sound.setText("🔊" if on else "🔇")
        if not on:
            self._audio_stop()

    def _audio_stop(self):
        if self.audio is not None:
            self.audio[0].stop()
            self.audio = None

    def _audio_for(self, t):
        """(groupe, fichier) avec du son à l'instant t (1re caméra qui en a)."""
        from ..audio import has_audio
        for gi, d in enumerate(self.decoders):
            f = d._file_at(t)
            if f is None or not os.path.isfile(f.path):
                continue
            if not hasattr(f, "_has_audio"):
                f._has_audio = has_audio(f.path)
            if f._has_audio:
                return gi, f
        return None

    def _audio_clock(self, t):
        """Lance / garde le son à t ; renvoie l'instant entendu (None : pas de son)."""
        if not self.b_sound.isChecked() or self.speed.currentData() != 1:
            self._audio_stop()
            return None
        from ..audio import AudioPlayer
        cur = self._audio_for(t)
        if self.audio is not None:
            pl, _gi, f = self.audio
            if cur is None or cur[1] is not f or pl.finished or pl.error:
                self._audio_stop()
            else:
                pos = pl.position()
                return None if pos is None else f.start + pos * (f.scale or 1.0)
        if cur is None:
            return None
        gi, f = cur
        self.audio = (AudioPlayer(f.path, (t - f.start) / (f.scale or 1.0)), gi, f)
        return None
