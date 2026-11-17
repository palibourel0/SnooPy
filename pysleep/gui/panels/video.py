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
                c.seek(max(0, int(local / s.time_base)), stream=s, backward=True, any_frame=False)
                it = c.decode(s)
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
        # mise à l'échelle par FFmpeg (bien plus rapide qu'en Qt), proportions conservées
        k = min(w / fr.width, h / fr.height, 1.0)
        rgb = fr.reformat(width=max(2, int(fr.width * k)) // 2 * 2, height=max(2, int(fr.height * k)) // 2 * 2,
                          format="rgb24").to_ndarray()
        import numpy as np
        rgb = np.ascontiguousarray(rgb)                  # lignes FFmpeg parfois alignées (padding)
        hh, ww, _ = rgb.shape
        img = QImage(rgb.data, ww, hh, 3 * ww, QImage.Format_RGB888).copy()
        return img, f"{os.path.basename(f.path)} · {local:.2f} s{stamp}"


class _View(QLabel):
    def __init__(self):
        super().__init__()
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(80, 60)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setStyleSheet(css("background:#000; color:#565f89;"))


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
            info = QLabel(g.name)
            info.setStyleSheet(css("color:#a9b1d6;"))
            v = _View()
            v.setContextMenuPolicy(Qt.CustomContextMenu)
            v.customContextMenuRequested.connect(lambda _p, gi=gi: self._video_menu(gi))
            self.box.addWidget(info)
            self.box.addWidget(v, 1)
            self.infos.append(info)
            self.views.append(v)
            self.decoders.append(_Decoder(gi, g, self.bridge))
        if groups:
            self.ctx.panelRequested.emit(type(self).__name__)
            self._pending.start()

    def _video_menu(self, gi):
        from PySide6.QtGui import QCursor
        from PySide6.QtWidgets import QMenu
        from ..sync import video_point
        m = QMenu(self)
        vp = video_point(self, gi) if gi < len(self.decoders) else None
        a = m.addAction("⟷ " + tr("Synchro : marquer cette image"), lambda: self.ctx.sync.add_video(*vp))
        a.setEnabled(vp is not None)
        m.addAction(tr("Synchronisation vidéo ↔ signaux…"), self.ctx.sync.dialogRequested.emit)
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
        self.infos[gi].setText(f"{self.decoders[gi].group.name} — {txt}")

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
            self._scroll = QSettings("PySleep", "PySleep").value("play_mode", "cursor") == "scroll"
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
