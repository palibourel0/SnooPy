"""Outils > Générer une vidéo… : fenêtre de réglages (rendu : render.py)
(équivalent de VideoGeneration de SlipAnalysis). La génération tourne dans un
fil à part, avec barre de progression et annulation."""
from __future__ import annotations

import json
import os
from datetime import timedelta

from PySide6.QtCore import QDateTime, QSettings, Qt, QThread, Signal
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDateTimeEdit, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QProgressDialog,
                               QPushButton, QRadioButton, QSlider, QSpinBox, QVBoxLayout)

from pysleep.scoring.tracks import EpochTrack, EventTrack, MarkerTrack
from .render import (RESOLUTIONS, Bout, VideoSettings, _Renderer, bouts_from_epochs, bouts_from_events,
                              even_size, find_resolution, generate)
from pysleep.gui.display import trace_color
from pysleep.gui.i18n import tr
from pysleep.gui.timeaxis import fmt_clock, fmt_duration
from .layout import LayoutPreview


def _checklist(items, checked=lambda x: True, height=110):
    w = QListWidget()
    w.setMaximumHeight(height)
    w.setMinimumHeight(min(height, 22 * max(1, len(items)) + 6))
    for label, data in items:
        it = QListWidgetItem(label)
        it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
        it.setCheckState(Qt.Checked if checked(data) else Qt.Unchecked)
        it.setData(Qt.UserRole, data)
        w.addItem(it)
    return w


def _checked(w):
    return [w.item(i).data(Qt.UserRole) for i in range(w.count()) if w.item(i).checkState() == Qt.Checked]


class _Worker(QThread):
    progress = Signal(float, str)
    finished_ok = Signal(list)
    failed = Signal(str)

    def __init__(self, st, rec):
        super().__init__()
        self.st, self.rec, self.stop = st, rec, False

    def run(self):
        try:
            out = generate(self.st, self.rec, progress=lambda f, s: self.progress.emit(f, s),
                           cancelled=lambda: self.stop)
            self.finished_ok.emit(out)
        except Exception as e:                    # noqa: BLE001
            import traceback
            traceback.print_exc()
            self.failed.emit(str(e))


class VideoGenDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        rec = ctx.rec
        self.rec = rec
        self.s = QSettings("PySleep", "PySleep")
        self.setWindowTitle(tr("Générer une vidéo"))
        root = QHBoxLayout(self)
        lay = QVBoxLayout()
        root.addLayout(lay)

        # ---------------- morceaux
        gb = QGroupBox(tr("Morceaux (bouts)"))
        fl = QFormLayout(gb)
        self.src = QComboBox()
        self.src.addItem(tr("Toute la plage (début → fin)"), "range")
        self.epochs = [t for t in rec.tracks if isinstance(t, EpochTrack)]
        self.events = [t for t in rec.tracks if isinstance(t, EventTrack)]
        if self.epochs:
            self.src.addItem(tr("États d'un hypnogramme"), "epoch")
        if self.events:
            self.src.addItem(tr("Types d'une piste d'événements"), "event")
        self.track = QComboBox()
        self.codes = QListWidget()
        self.codes.setMinimumHeight(90)
        self.codes.setMaximumHeight(140)
        start = rec.start
        self.t0 = QDateTimeEdit(displayFormat="dd/MM/yyyy HH:mm:ss")
        self.t1 = QDateTimeEdit(displayFormat="dd/MM/yyyy HH:mm:ss")
        for e in (self.t0, self.t1):
            e.setMinimumDateTime(QDateTime(start.replace(tzinfo=None)))
            e.setMaximumDateTime(QDateTime((start + timedelta(seconds=rec.duration)).replace(tzinfo=None)))
        hb = QHBoxLayout()
        hb.addWidget(self.t0)
        hb.addWidget(QLabel("→"))
        hb.addWidget(self.t1)
        for lab, fn in ((tr("Vue"), self._range_view), (tr("Vidéos"), self._range_videos), (tr("Tout"), self._range_all)):
            b = QPushButton(lab)
            b.clicked.connect(fn)
            hb.addWidget(b)
        self.min_dur = QDoubleSpinBox(decimals=1, maximum=1e6, suffix=" s")
        self.pad_b = QDoubleSpinBox(decimals=1, maximum=3600, suffix=" s")
        self.pad_a = QDoubleSpinBox(decimals=1, maximum=3600, suffix=" s")
        hp = QHBoxLayout()
        hp.addWidget(QLabel(tr("avant")))
        hp.addWidget(self.pad_b)
        hp.addWidget(QLabel(tr("après")))
        hp.addWidget(self.pad_a)
        self.count = QLabel()
        self.count.setStyleSheet("color:#7f88b5;")
        fl.addRow(tr("Source"), self.src)
        fl.addRow(tr("Piste"), self.track)
        fl.addRow(tr("États / types"), self.codes)
        fl.addRow(tr("Plage"), hb)
        fl.addRow(tr("Durée minimale"), self.min_dur)
        fl.addRow(tr("Marge"), hp)
        fl.addRow("", self.count)
        lay.addWidget(gb)

        # ---------------- contenu
        gc = QGroupBox(tr("Contenu de l'image"))
        gl = QGridLayout(gc)
        self.lanes = _checklist([(l.name, l) for l in ctx.lanes], checked=lambda l: l.visible, height=130)
        self.cams = _checklist([(v.name, v) for v in rec.videos], height=60)
        self.win = QDoubleSpinBox(decimals=1, minimum=0.5, maximum=3600, suffix=" s")
        self.clock = QCheckBox(tr("Horloge (date et heure)"), checked=True)
        self.hyp = QCheckBox(tr("Bandeau d'hypnogramme"), checked=bool(self.epochs))
        self.hyp.setEnabled(bool(self.epochs))
        hidden = getattr(ctx, "trace_hidden_tracks", set())
        self.ev = _checklist([(t.name, t) for t in self.events], checked=lambda t: t.name not in hidden, height=60)
        n_mk = sum(isinstance(t, MarkerTrack) for t in rec.tracks)
        self.mk = QCheckBox(tr("Marqueurs (stimulations…)") + (f" ({n_mk})" if n_mk else ""), checked=bool(n_mk))
        self.mk.setEnabled(bool(n_mk))
        self.mk.setToolTip(tr("Traits verticaux des pistes de marqueurs") if n_mk else
                           tr("Aucune piste de marqueurs dans cet enregistrement"))
        gl.addWidget(QLabel(tr("Voies (échelles et filtres de l'affichage)")), 0, 0)
        gl.addWidget(self.lanes, 1, 0, 5, 1)
        gl.addWidget(QLabel(tr("Caméras")), 0, 1)
        gl.addWidget(self.cams, 1, 1)
        hh = QHBoxLayout()
        hh.addWidget(self.hyp)
        hh.addWidget(self.clock)
        gl.addLayout(hh, 2, 1)
        f2 = QFormLayout()
        f2.addRow(tr("Fenêtre des voies"), self.win)
        gl.addLayout(f2, 3, 1)
        gl.addWidget(QLabel(tr("Événements superposés")), 4, 1)
        gl.addWidget(self.ev, 5, 1)
        gl.addWidget(self.mk, 6, 1)
        lay.addWidget(gc)

        # ---------------- sortie
        go = QGroupBox(tr("Sortie"))
        fo = QFormLayout(go)
        self.out_dir = QLineEdit(os.path.dirname(rec.path))
        bo = QPushButton("…")
        bo.clicked.connect(self._pick_dir)
        ho = QHBoxLayout()
        ho.addWidget(self.out_dir, 1)
        ho.addWidget(bo)
        self.prefix = QLineEdit()
        self.fmt = QComboBox()
        for key, lab in (("mp4", "MP4 (H.264)"), ("avi_mpeg4", "AVI (MPEG-4)"), ("avi_mjpeg", "AVI (MJPEG)")):
            self.fmt.addItem(lab, key)
        self.fps = QDoubleSpinBox(decimals=2, minimum=1, maximum=120, suffix=" " + tr("i/s"))
        # format de l'image : ratio d'écran, résolution standard, orientation (ou taille libre)
        self.ratio = QComboBox()
        for r in RESOLUTIONS:
            self.ratio.addItem(r, r)
        self.ratio.addItem(tr("Personnalisé"), None)
        self.res = QComboBox()
        self.orient = QComboBox()
        self.orient.addItem(tr("Paysage"), False)
        self.orient.addItem(tr("Portrait"), True)
        self.w = QSpinBox(minimum=160, maximum=7680, singleStep=2)
        self.h = QSpinBox(minimum=120, maximum=7680, singleStep=2)
        self.mpx = QLabel()
        self.mpx.setStyleSheet("color:#7f88b5;")
        hr0 = QHBoxLayout()
        hr0.addWidget(self.ratio)
        hr0.addWidget(self.res, 1)
        hr0.addWidget(self.orient)
        hs = QHBoxLayout()
        hs.addWidget(self.w)
        hs.addWidget(QLabel("×"))
        hs.addWidget(self.h)
        hs.addWidget(self.mpx)
        hs.addStretch()
        self.ratio.currentIndexChanged.connect(self._ratio_changed)
        self.res.currentIndexChanged.connect(self._apply_resolution)
        self.orient.currentIndexChanged.connect(self._apply_resolution)
        self.w.valueChanged.connect(self._size_edited)
        self.h.valueChanged.connect(self._size_edited)
        self.per_bout = QRadioButton(tr("Un fichier par morceau"))
        self.all_bouts = QRadioButton(tr("Un seul fichier (AllBouts)"))
        bg = QButtonGroup(self)
        bg.addButton(self.per_bout)
        bg.addButton(self.all_bouts)
        hr = QHBoxLayout()
        hr.addWidget(self.per_bout)
        hr.addWidget(self.all_bouts)
        self.audio = QCheckBox(tr("Son de la 1re caméra"))
        fo.addRow(tr("Dossier"), ho)
        fo.addRow(tr("Préfixe"), self.prefix)
        fo.addRow(tr("Format"), self.fmt)
        fo.addRow(tr("Images / s"), self.fps)
        fo.addRow(tr("Format d'écran"), hr0)
        fo.addRow(tr("Taille (px)"), hs)
        fo.addRow("", hr)
        fo.addRow("", self.audio)
        note = QLabel(tr("Lecture en temps réel. Un tableau « _Bouts Information.csv » (ouvrable dans Excel) "
                         "est écrit à côté des vidéos. Les fichiers sources ne sont pas modifiés."))
        note.setWordWrap(True)
        note.setStyleSheet("color:#7f88b5;")
        fo.addRow(note)
        lay.addWidget(go)

        gp = QGroupBox(tr("Aperçu et disposition"))
        vp = QVBoxLayout(gp)
        self.preview = LayoutPreview()
        hint = QLabel(tr("Glisser : déplacer · coins : redimensionner · molette sur une caméra : zoomer · "
                         "clic droit + glisser : déplacer le zoom · double-clic : image entière"))
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#7f88b5;")
        self.slider = QSlider(Qt.Horizontal, minimum=0, maximum=1000)
        self.slider.setToolTip(tr("Instant affiché dans l'aperçu (1er morceau)"))
        self.t_lab = QLabel()
        b_def = QPushButton(tr("Disposition par défaut"))
        b_def.clicked.connect(self._default_layout)
        hs2 = QHBoxLayout()
        hs2.addWidget(self.slider, 1)
        hs2.addWidget(self.t_lab)
        hs2.addWidget(b_def)
        vp.addWidget(self.preview, 1)
        vp.addLayout(hs2)
        vp.addWidget(hint)
        root.addWidget(gp, 1)
        self.resize(1500, 900)

        bb = QDialogButtonBox(QDialogButtonBox.Close)
        self.b_go = bb.addButton(tr("Générer"), QDialogButtonBox.AcceptRole)
        bb.accepted.connect(self._go)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self._load()
        self.src.currentIndexChanged.connect(self._src_changed)
        self.track.currentIndexChanged.connect(self._fill_codes)
        self.codes.itemChanged.connect(self._update_count)
        for wdg in (self.t0, self.t1):
            wdg.dateTimeChanged.connect(self._update_count)
        for wdg in (self.min_dur, self.pad_b, self.pad_a):
            wdg.valueChanged.connect(self._update_count)
        from PySide6.QtCore import QTimer
        self._prev_timer = QTimer(self, singleShot=True, interval=250)
        self._prev_timer.timeout.connect(self._rebuild_preview)
        for lst in (self.lanes, self.cams, self.ev, self.codes):
            lst.itemChanged.connect(lambda *_: self._prev_timer.start())
        for sig in (self.hyp.toggled, self.clock.toggled, self.mk.toggled, self.win.valueChanged, self.w.valueChanged,
                    self.h.valueChanged, self.src.currentIndexChanged, self.track.currentIndexChanged):
            sig.connect(lambda *_: self._prev_timer.start())
        self.slider.valueChanged.connect(self._slider_moved)
        self._src_changed()
        self._rebuild_preview()

    # ------------------------------------------------------------------ réglages mémorisés
    def _load(self):
        s = self.s
        g = lambda k, d, t=str: s.value(f"videogen/{k}", d, type=t)  # noqa: E731
        self.pad_b.setValue(g("pad_before", 2.0, float))
        self.pad_a.setValue(g("pad_after", 2.0, float))
        self.min_dur.setValue(g("min_dur", 0.0, float))
        self.win.setValue(min(3600.0, max(0.5, g("time_win", float(self.ctx.t1 - self.ctx.t0), float))))
        self.fps.setValue(g("fps", 30.0, float))
        self._set_size(g("width", 1920, int), g("height", 1080, int))
        self.prefix.setText(g("prefix", ""))
        i = self.fmt.findData(g("fmt", "mp4"))
        self.fmt.setCurrentIndex(max(0, i))
        (self.per_bout if g("per_bout", True, bool) else self.all_bouts).setChecked(True)
        self.audio.setChecked(g("audio", True, bool))
        i = self.src.findData(g("source", "epoch"))
        self.src.setCurrentIndex(max(0, i))
        self.hyp.setChecked(bool(self.epochs) and g("hypno", True, bool))
        self.clock.setChecked(g("clock", True, bool))
        try:
            self._layout = json.loads(g("layout", "{}") or "{}")
            self.preview.crops = {k: tuple(v) for k, v in json.loads(g("crops", "{}") or "{}").items()}
        except (ValueError, TypeError):
            self._layout = {}
        if self.rec.videos:                         # par défaut : la période filmée
            self._range_videos()
        else:
            self._range_all()

    def _save(self):
        s = self.s
        for k, v in (("pad_before", self.pad_b.value()), ("pad_after", self.pad_a.value()),
                     ("min_dur", self.min_dur.value()), ("time_win", self.win.value()), ("fps", self.fps.value()),
                     ("width", self.w.value()), ("height", self.h.value()), ("prefix", self.prefix.text()),
                     ("fmt", self.fmt.currentData()), ("per_bout", self.per_bout.isChecked()),
                     ("audio", self.audio.isChecked()), ("source", self.src.currentData()),
                     ("hypno", self.hyp.isChecked()), ("clock", self.clock.isChecked()),
                     ("layout", json.dumps(self.preview.layout_fracs())),
                     ("crops", json.dumps(self.preview.crops))):
            s.setValue(f"videogen/{k}", v)

    # ------------------------------------------------------------------ format de l'image
    def _set_size(self, w, h):
        """Taille donnée : sélectionne le ratio / la résolution / l'orientation correspondants."""
        self._sizing = True
        found = find_resolution(w, h)
        if found:
            ratio, i, portrait = found
            self.ratio.setCurrentIndex(self.ratio.findData(ratio))
            self._fill_res()
            self.res.setCurrentIndex(i)
            self.orient.setCurrentIndex(1 if portrait else 0)
        else:
            self.ratio.setCurrentIndex(self.ratio.count() - 1)
            self._fill_res()
        self.w.setValue(w)
        self.h.setValue(h)
        self._sizing = False
        self._update_mpx()

    def _fill_res(self):
        self.res.blockSignals(True)
        self.res.clear()
        ratio = self.ratio.currentData()
        for name, w, h in RESOLUTIONS.get(ratio, []):
            self.res.addItem(f"{name}  ({w} × {h})", (w, h))
        self.res.setEnabled(ratio is not None)
        self.orient.setEnabled(ratio is not None and ratio != "1:1")
        self.res.blockSignals(False)

    def _ratio_changed(self, *_):
        if getattr(self, "_sizing", False):
            return
        cur = (self.w.value(), self.h.value())
        self._fill_res()
        if self.ratio.currentData() is None:
            return
        # même ordre de grandeur que la taille actuelle
        target = max(cur)
        sizes = [max(w, h) for _n, w, h in RESOLUTIONS[self.ratio.currentData()]]
        self.res.setCurrentIndex(min(range(len(sizes)), key=lambda i: abs(sizes[i] - target)))
        self._apply_resolution()

    def _apply_resolution(self, *_):
        if getattr(self, "_sizing", False):
            return
        wh = self.res.currentData()
        if wh is None:
            return
        w, h = wh
        if self.orient.currentData():
            w, h = h, w
        self._sizing = True
        self.w.setValue(w)
        self.h.setValue(h)
        self._sizing = False
        self._update_mpx()
        self._prev_timer.start()

    def _size_edited(self, *_):
        if getattr(self, "_sizing", False):
            return
        self._set_size(self.w.value(), self.h.value())     # standard ? sinon « Personnalisé »

    def _update_mpx(self):
        w, h = self.w.value(), self.h.value()
        from math import gcd
        g = gcd(w, h) or 1
        self.mpx.setText(f"{w * h / 1e6:.1f} Mpx · {w // g}:{h // g}")

    # ------------------------------------------------------------------ plage
    def _rel(self, edit):
        dt = edit.dateTime().toPython().replace(tzinfo=self.rec.start.tzinfo)
        return (dt - self.rec.start).total_seconds()

    def _set_range(self, a, b):
        st = self.rec.start
        self.t0.setDateTime(QDateTime((st + timedelta(seconds=max(0.0, a))).replace(tzinfo=None)))
        self.t1.setDateTime(QDateTime((st + timedelta(seconds=min(self.rec.duration, b))).replace(tzinfo=None)))

    def _range_view(self):
        self._set_range(self.ctx.t0, self.ctx.t1)

    def _range_all(self):
        self._set_range(0, self.rec.duration)

    def _range_videos(self):
        fs = [f for v in self.rec.videos for f in v.files]
        if fs:
            self._set_range(min(f.start for f in fs), max(f.start + f.duration for f in fs))

    # ------------------------------------------------------------------ morceaux
    def _src_changed(self):
        kind = self.src.currentData()
        self.track.blockSignals(True)
        self.track.clear()
        for t in (self.epochs if kind == "epoch" else self.events if kind == "event" else []):
            self.track.addItem(t.name, t)
        self.track.blockSignals(False)
        self.track.setEnabled(kind != "range")
        self.codes.setEnabled(kind != "range")
        self._fill_codes()

    def _fill_codes(self):
        self.codes.blockSignals(True)
        self.codes.clear()
        t = self.track.currentData()
        if t is not None:
            for s in t.states:
                if isinstance(t, EpochTrack) and s.code == t.default and s.label.upper() in ("ND", ""):
                    continue
                it = QListWidgetItem(f"{s.code}  {s.label}")
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Unchecked)
                it.setData(Qt.UserRole, s.code)
                it.setForeground(Qt.white)
                self.codes.addItem(it)
        self.codes.blockSignals(False)
        self._update_count()

    def bouts(self):
        a, b = self._rel(self.t0), self._rel(self.t1)
        kind = self.src.currentData()
        if b <= a:
            return []
        if kind == "range":
            return [Bout(a, b, "")]
        t = self.track.currentData()
        codes = _checked(self.codes)
        if t is None or not codes:
            return []
        fn = bouts_from_epochs if kind == "epoch" else bouts_from_events
        return fn(t, codes, a, b, self.min_dur.value())

    def _update_count(self, *_):
        bs = self.bouts()
        pad = self.pad_b.value() + self.pad_a.value()
        tot = sum(x.end - x.start + pad for x in bs)
        self.count.setText(f"{len(bs)} {tr('morceau(x)')} · {tr('durée totale')} {fmt_duration(round(tot))}")
        self.b_go.setEnabled(bool(bs))

    # ------------------------------------------------------------------ sortie
    def _pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, tr("Dossier des vidéos"), self.out_dir.text())
        if d:
            self.out_dir.setText(d)

    def _epoch_track(self):
        if not self.hyp.isChecked() or not self.epochs:
            return None
        act = self.ctx.scoring.active
        return act if isinstance(act, EpochTrack) else self.epochs[0]

    def _settings(self, preview=False):
        cams = _checked(self.cams)
        crops = dict(self.preview.crops)
        layout = self.preview.layout_fracs() if self.preview.ren is not None else dict(self._layout)
        kind = self.src.currentData()
        t = self.track.currentData()
        title = "-".join(t.label(c) for c in _checked(self.codes)) if kind != "range" and t is not None else \
            f"Video from {self.t0.dateTime().toString('HHmmss')} to {self.t1.dateTime().toString('HHmmss')}"
        return VideoSettings(
            bouts=self.bouts(), lanes=_checked(self.lanes), out_dir=self.out_dir.text().strip(),
            exp_name=os.path.splitext(os.path.basename(self.rec.path))[0], prefix=self.prefix.text(),
            pad_before=self.pad_b.value(), pad_after=self.pad_a.value(), time_win=self.win.value(),
            fps=self.fps.value(), width=self.w.value(), height=self.h.value(), fmt=self.fmt.currentData(),
            one_file_per_bout=self.per_bout.isChecked(), audio=self.audio.isChecked(), video_groups=cams,
            colors={t.uid: trace_color(self.ctx.groups, l, t) for l in _checked(self.lanes) for t in l.traces},
            crops=crops, epoch_track=self._epoch_track(), event_tracks=_checked(self.ev),
            marker_tracks=[m for m in self.rec.tracks if isinstance(m, MarkerTrack)] if self.mk.isChecked() else [],
            title=title, layout=layout, show_clock=self.clock.isChecked())

    # ------------------------------------------------------------------ aperçu
    def _preview_span(self):
        bs = self.bouts()
        if bs:
            return bs[0].padded(self.pad_b.value(), self.pad_a.value(), self.rec.duration)
        return self._rel(self.t0), max(self._rel(self.t0) + 1, self._rel(self.t1))

    def _preview_time(self):
        a, b = self._preview_span()
        return a + (b - a) * self.slider.value() / 1000

    def _rebuild_preview(self, *_):
        """Recrée le moteur d'aperçu (contenu, taille, fenêtre changés) en gardant la disposition."""
        if self.preview.ren is not None:
            self._layout = self.preview.layout_fracs()
        st = self._settings(preview=True)
        st.layout = dict(self._layout)
        st.width, st.height = even_size(st.width, st.height)
        t = self._preview_time()
        try:
            ren = _Renderer(st, self.rec)
            ren.prepare(t, t)
        except Exception as e:                    # noqa: BLE001
            self.preview.close_renderer()
            self.preview.message = str(e)
            self.preview.update()
            return
        self.preview.set_renderer(ren, t)
        self.t_lab.setText(fmt_clock(self.rec.start, t))

    def _slider_moved(self, *_):
        t = self._preview_time()
        self.t_lab.setText(fmt_clock(self.rec.start, t))
        self._prev_timer.start()

    def _default_layout(self):
        self._layout = {}
        self.preview.crops.clear()
        if self.preview.ren is not None:
            self.preview.ren.set_layout({})
        self._rebuild_preview()

    def done(self, r):
        self.preview.close_renderer()
        super().done(r)

    def _go(self):
        try:
            st = self._settings()
        except ValueError as e:
            QMessageBox.warning(self, self.windowTitle(), str(e))
            return
        if not st.lanes and not st.video_groups:
            QMessageBox.warning(self, self.windowTitle(), tr("Choisissez au moins une voie ou une caméra."))
            return
        self._save()
        dlg = QProgressDialog(tr("Génération des vidéos…"), tr("Annuler"), 0, 1000, self)
        dlg.setWindowTitle(self.windowTitle())
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        wk = _Worker(st, self.rec)
        self._wk = wk
        wk.progress.connect(lambda f, s: (dlg.setValue(int(f * 1000)), dlg.setLabelText(f"{tr('Génération')} {s}")))
        dlg.canceled.connect(lambda: setattr(wk, "stop", True))

        def done(paths):
            dlg.close()
            msg = (tr("Génération annulée.") + "\n") if wk.stop else ""
            msg += f"{len(paths)} {tr('fichier(s) créé(s) dans')}\n{st.out_dir}\n\n" + \
                "\n".join(os.path.basename(p) for p in paths[:12]) + ("\n…" if len(paths) > 12 else "")
            r = QMessageBox.information(self, self.windowTitle(), msg, QMessageBox.Open | QMessageBox.Ok)
            if r == QMessageBox.Open:
                os.startfile(st.out_dir)                # noqa: S606 (Windows : ouvre le dossier)

        def fail(err):
            dlg.close()
            QMessageBox.critical(self, self.windowTitle(), err)
        wk.finished_ok.connect(done)
        wk.failed.connect(fail)
        wk.start()
