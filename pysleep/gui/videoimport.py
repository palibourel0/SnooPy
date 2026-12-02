"""Fichier ▸ Ajouter des vidéos… : ajoute des vidéos à un enregistrement existant.

Pour chaque fichier : début (fichier d'horodatage _Timers.txt > date du nom de fichier >
début de l'enregistrement) et fréquence d'images, modifiables avant l'ajout. Avec un fichier
d'horodatage, il fait foi (début et cadence grisés). Une fréquence différente de celle du
fichier vidéo est enregistrée comme étirement (<TimeScale>) : t enregistrement = début +
t vidéo × (fréquence du fichier / fréquence choisie). Aucun fichier n'est copié ni déplacé.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta

from PySide6.QtCore import QDateTime, Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDateTimeEdit, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from .i18n import tr
from .theme import css

VIDEO_FILTER = "Vidéos (*.avi *.mp4 *.mkv *.mov *.m4v *.wmv *.mpg *.mpeg *.h264);;Tous (*.*)"
COLS = ("Fichier", "Début", "Début d'après", "Images/s", "Durée", "État", "Groupe vidéo")
C_GROUP = 6


def guess_group(path, default="Camera"):
    """Nom de groupe (caméra) d'après le nom du fichier : …_cam1… -> Cam1 ; sinon `default`."""
    import re
    m = re.search(r"cam(?:era)?[ _-]?(\d+)", os.path.basename(path), re.I)
    return f"Cam{int(m.group(1))}" if m else default


def detect(path, rec):
    """{start, source, fps_file, duration, timer} pour un fichier vidéo."""
    from ..io.exp import _timers_for
    from ..io.videoinfo import video_info
    from ..io.videotimers import timer_bounds
    ts, dur, fps = video_info(path)
    tz = rec.start.tzinfo if rec.start is not None else None
    timer = _timers_for(path)
    if timer:
        b = timer_bounds(timer)
        if b is not None:
            return {"start": b[0].replace(tzinfo=tz), "source": tr("fichier timer"), "fps_file": fps,
                    "duration": (b[1] - b[0]).total_seconds() + 1 / max(fps, 1e-3), "timer": timer}
    if ts is not None:
        return {"start": ts.replace(tzinfo=tz) if ts.tzinfo is None else ts, "source": tr("nom du fichier"),
                "fps_file": fps, "duration": dur, "timer": ""}
    return {"start": rec.start, "source": tr("introuvable : début de l'enregistrement"), "fps_file": fps,
            "duration": dur, "timer": ""}


class AddVideosDialog(QDialog):
    def __init__(self, rec, parent=None):
        super().__init__(parent)
        self.rec = rec
        self.items = []                       # dicts detect() + path + widgets ; « existing » = déjà importée
        self.removed = []                     # (caméra, VideoFile) à retirer de l'enregistrement
        self.setWindowTitle(tr("Vidéos de l'enregistrement"))
        self.cam = QComboBox()
        self.cam.setEditable(True)
        names = [v.name for v in rec.videos]
        self.cam.addItems(names or ["Camera"])
        if names:
            self.cam.addItem(f"Cam{len(names) + 1}")
        self.cam.setToolTip(tr("Caméra existante (les fichiers s'y ajoutent) ou nom d'une nouvelle caméra"))
        self.cam.currentTextChanged.connect(lambda *_: self._load_existing())
        b_add, b_rem = QPushButton(tr("Ajouter des fichiers…")), QPushButton(tr("Retirer"))
        b_add.clicked.connect(self._pick)
        b_rem.clicked.connect(self._remove)
        self.all_fps = QDoubleSpinBox(decimals=3, minimum=0.1, maximum=10000, value=25.0, suffix=" i/s")
        b_all = QPushButton(tr("Appliquer à tous"))
        b_all.clicked.connect(self._fps_all)
        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Caméra")))
        top.addWidget(self.cam, 1)
        top.addWidget(b_add)
        top.addWidget(b_rem)
        fps_row = QHBoxLayout()
        fps_row.addStretch()
        fps_row.addWidget(QLabel(tr("Même fréquence pour tous")))
        fps_row.addWidget(self.all_fps)
        fps_row.addWidget(b_all)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels([tr(c) for c in COLS])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for c, wpx in ((1, 185), (3, 105)):          # champs de saisie : largeur fixe, le nom prend le reste
            hh.setSectionResizeMode(c, QHeaderView.Fixed)
            self.table.setColumnWidth(c, wpx)
        hint = QLabel(tr("Début : fichier timer (_Timers.txt) s'il existe, sinon la date du nom de fichier. "
                         "Avec un fichier timer, le début et la cadence sont fixés par le timer. Rien n'est "
                         "copié : le .exp mémorise le chemin. Recaler ensuite : Signals > Synchronisation."))
        hint.setWordWrap(True)
        hint.setStyleSheet(css("color:#565f89;"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("Appliquer"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        self.b_ok = bb.button(QDialogButtonBox.Ok)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.table, 1)
        lay.addLayout(fps_row)
        lay.addWidget(hint)
        lay.addWidget(bb)
        self.resize(980, 460)
        self._load_existing()

    def _load_existing(self):
        """Vidéos déjà dans l'enregistrement pour la caméra choisie (en gris, en tête de liste)."""
        cam = next((v for v in self.rec.videos if v.name == self.cam.currentText().strip()), None)
        gone = {id(f) for _c, f in self.removed}
        new = [it for it in self.items if it.get("existing") is None]
        old = []
        if cam is not None:
            for f in sorted(cam.files, key=lambda f: f.start):
                if id(f) in gone:
                    continue
                dt = self.rec.start + timedelta(seconds=f.start) if self.rec.start is not None else None
                old.append({"existing": f, "cam": cam, "path": f.path, "start": dt,
                            "duration": f.duration * (f.scale or 1.0), "timer": f.timestamps,
                            "fps_file": cam.fps, "source": tr("déjà dans l'enregistrement")})
        self.items = old + new
        self._fill()

    # ------------------------------------------------------------------
    def _pick(self):
        from PySide6.QtCore import QSettings
        st = QSettings("PySleep", "PySleep")
        d = st.value("video_dir", os.path.dirname(self.rec.path))
        ps, _ = QFileDialog.getOpenFileNames(self, tr("Ajouter des vidéos"), d, tr(VIDEO_FILTER))
        if not ps:
            return
        st.setValue("video_dir", os.path.dirname(ps[0]))
        gone = {id(f) for _c, f in self.removed}
        known = {os.path.normcase(os.path.abspath(f.path)) for v in self.rec.videos for f in v.files
                 if id(f) not in gone}
        known |= {os.path.normcase(it["path"]) for it in self.items}
        from PySide6.QtWidgets import QApplication
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for p in sorted(ps):
                p = os.path.abspath(p)
                if os.path.normcase(p) in known:
                    continue
                it = detect(p, self.rec)
                it["path"] = p
                it["group"] = guess_group(p, self.cam.currentText().strip() or "Camera")
                self.items.append(it)
        finally:
            QApplication.restoreOverrideCursor()
        self.items.sort(key=lambda it: it["start"] or datetime.min)
        self._fill()

    def _remove(self):
        """Retire les lignes choisies : vidéo ajoutée ici -> oubliée ; vidéo déjà importée ->
        retirée de l'enregistrement à « Appliquer » (le fichier reste sur le disque)."""
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            it = self.items.pop(r)
            if it.get("existing") is not None:
                self.removed.append((it["cam"], it["existing"]))
        self._fill()

    def _fps_all(self):
        for it in self.items:
            if not it["timer"] and it.get("existing") is None:
                it["fps_w"].setValue(self.all_fps.value())

    def _fill(self):
        self.table.clearContents()
        self.table.setRowCount(len(self.items))
        for r, it in enumerate(self.items):
            self.table.setItem(r, 0, QTableWidgetItem(os.path.basename(it["path"])))
            self.table.item(r, 0).setToolTip(it["path"])
            if it.get("existing") is not None:                # déjà importée : en lecture seule
                for c in (1, 3):
                    self.table.removeCellWidget(r, c)
                st = it["start"]
                vals = (f"{st:%d/%m/%Y %H:%M:%S}.{st.microsecond // 1000:03d}" if st else "", it["source"],
                        f"{it['fps_file']:g} i/s" + (" (timer)" if it["timer"] else ""),
                        self._dur(it["duration"]), tr("importée"), it["cam"].name)
                self.table.removeCellWidget(r, C_GROUP)
                for c, v in enumerate(vals, 1):
                    cell = QTableWidgetItem(v)
                    cell.setForeground(Qt.gray)
                    self.table.setItem(r, c, cell)
                self.table.item(r, 0).setForeground(Qt.gray)
                continue
            ed = QDateTimeEdit()
            ed.setDisplayFormat("dd/MM/yyyy HH:mm:ss.zzz")
            ed.setCalendarPopup(True)
            st = it["start"]
            ed.setDateTime(QDateTime(st.year, st.month, st.day, st.hour, st.minute, st.second,
                                     st.microsecond // 1000))
            ed.setEnabled(not it["timer"])
            ed.dateTimeChanged.connect(lambda *_: self._refresh_ok())
            self.table.setCellWidget(r, 1, ed)
            it["start_w"] = ed
            self.table.setItem(r, 2, QTableWidgetItem(it["source"]))
            fps = QDoubleSpinBox(decimals=3, minimum=0.1, maximum=10000, value=float(it["fps_file"] or 25.0),
                                 suffix=" i/s")
            fps.setEnabled(not it["timer"])
            fps.setToolTip(f"{tr('Fréquence du fichier vidéo')} : {it['fps_file']:g} i/s")
            fps.valueChanged.connect(lambda *_: self._refresh_ok())
            self.table.setCellWidget(r, 3, fps)
            it["fps_w"] = fps
            self.table.setItem(r, 4, QTableWidgetItem(self._dur(it["duration"])))
            self.table.setItem(r, 5, QTableWidgetItem(""))
            # groupe vidéo (caméra) de ce fichier : existant ou nouveau nom, modifiable
            gc = QComboBox()
            gc.setEditable(True)
            names = sorted({v.name for v in self.rec.videos} | {x.get("group") for x in self.items if x.get("group")})
            gc.addItems(names)
            gc.setCurrentText(it.get("group") or self.cam.currentText().strip() or "Camera")
            gc.setToolTip(tr("Groupe vidéo (caméra) : un nom existant pour l'y ajouter, ou un nouveau nom"))
            gc.currentTextChanged.connect(lambda txt, it=it: it.__setitem__("group", txt.strip()))
            self.table.setCellWidget(r, C_GROUP, gc)
            it["group_w"] = gc
        self._refresh_ok()

    @staticmethod
    def _dur(s):
        s = int(round(s or 0))
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"

    def start_of(self, it):
        q = it["start_w"].dateTime()
        d, t = q.date(), q.time()
        tz = self.rec.start.tzinfo if self.rec.start is not None else None
        return datetime(d.year(), d.month(), d.day(), t.hour(), t.minute(), t.second(), t.msec() * 1000, tzinfo=tz)

    def scale_of(self, it):
        """Étirement : fréquence du fichier / fréquence choisie (1 si identiques ou timer)."""
        if it["timer"]:
            return 1.0
        f_file, f_user = float(it["fps_file"] or 0), it["fps_w"].value()
        return f_file / f_user if f_file > 0 and abs(f_file - f_user) > 1e-6 else 1.0

    def _refresh_ok(self):
        end = self.rec.start + timedelta(seconds=self.rec.duration) if self.rec.start is not None else None
        n_out = 0
        for r, it in enumerate(self.items):
            if "start_w" not in it or it.get("existing") is not None:
                continue
            a = self.start_of(it)
            b = a + timedelta(seconds=(it["duration"] or 0) * self.scale_of(it))
            out = end is not None and (b <= self.rec.start or a >= end)
            n_out += out
            txt = tr("hors de l'enregistrement") if out else (tr("étirée") + f" ×{self.scale_of(it):.4f}"
                                                              if self.scale_of(it) != 1.0 else "OK")
            cell = self.table.item(r, 5)
            if cell is not None:
                cell.setText(txt)
                cell.setForeground(Qt.red if out else Qt.gray)
        self.b_ok.setEnabled(any(it.get("existing") is None for it in self.items) or bool(self.removed))

    def _ok(self):
        if not self.cam.currentText().strip():
            return
        self.accept()

    def chosen(self):
        """(nom de caméra, [(chemin, début, durée, horodatage, étirement, fps)] à ajouter,
        [(caméra, VideoFile)] à retirer)."""
        out = []
        for it in self.items:
            if it.get("existing") is not None:
                continue
            out.append((it["path"], self.start_of(it), float(it["duration"] or 0), it["timer"], self.scale_of(it),
                        it["fps_w"].value(), (it.get("group") or self.cam.currentText()).strip() or "Camera"))
        return self.cam.currentText().strip(), out, list(self.removed)


def add_videos(rec, cam_name, files):
    """Ajoute les fichiers à leur groupe vidéo (7e valeur de chaque fichier, sinon `cam_name`) ;
    un groupe absent est créé. Renvoie les groupes touchés."""
    from ..io.exp import VideoFile, VideoGroup
    touched = []
    for item in files:
        path, start, dur, timer, scale, fps = item[:6]
        name = (item[6] if len(item) > 6 and item[6] else cam_name) or "Camera"
        cam = next((v for v in rec.videos if v.name == name), None)
        if cam is None:
            cam = VideoGroup(name, fps or 25.0)
            rec.videos.append(cam)
        f = VideoFile(path, (start - rec.start).total_seconds() + cam.shift, dur, start, timer, 0.0, scale)
        cam.files.append(f)
        if cam not in touched:
            touched.append(cam)
    for cam in touched:
        cam.files.sort(key=lambda f: f.start)
    return touched
