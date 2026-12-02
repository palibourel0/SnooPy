"""Assistant d'import (File → Import) : dossier de .bin Phynitty + fichier de
configuration (+ vidéos éventuelles) → nouveau .exp v2."""
from __future__ import annotations

import os

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QMessageBox,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from .importer import find_cfg, plan_import, write_import
from pysleep.gui.i18n import tr
from pysleep.gui.timeaxis import fmt_duration
from pysleep.gui.theme import css


class ImportDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Importer un enregistrement Phynitty"))
        self.settings = QSettings("PySleep", "PySleep")
        self.plan = None
        self.result_path = None

        self.folder = QLineEdit()
        self.cfg = QLineEdit()
        self.out = QLineEdit()
        b_folder, b_cfg, b_out = QPushButton("…"), QPushButton("…"), QPushButton("…")
        b_folder.clicked.connect(self._pick_folder)
        b_cfg.clicked.connect(self._pick_cfg)
        b_out.clicked.connect(self._pick_out)
        self.folder.editingFinished.connect(self._folder_changed)
        self.cfg.editingFinished.connect(self._refresh)

        def row(edit, btn):
            h = QHBoxLayout()
            h.addWidget(edit, 1)
            h.addWidget(btn)
            return h
        form = QFormLayout()
        form.addRow(tr("Dossier des fichiers .bin"), row(self.folder, b_folder))
        form.addRow(tr("Fichier de configuration"), row(self.cfg, b_cfg))

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels([tr("Groupe"), tr("Fréquence"), tr("Voies"), tr("Fichiers"), tr("Durée")])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.warn = QLabel()
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet(css("color:#e0af68;"))

        gv = QGroupBox(tr("Vidéos (optionnel)"))
        # une ligne par vidéo : fichier + groupe vidéo (caméra), deviné du nom (…_cam1…) et modifiable
        self.videos = QTableWidget(0, 2)
        self.videos.setHorizontalHeaderLabels([tr("Fichier"), tr("Groupe vidéo")])
        self.videos.verticalHeader().hide()
        self.videos.setSelectionBehavior(QTableWidget.SelectRows)
        self.videos.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.videos.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.videos.setMaximumHeight(130)
        self.vgroup = QLineEdit("Camera")
        self.vgroup.setToolTip(tr("Groupe des vidéos dont le nom n'indique pas la caméra (…_cam1… -> Cam1)"))
        b_vadd, b_vrem = QPushButton(tr("Ajouter…")), QPushButton(tr("Retirer"))
        b_vadd.clicked.connect(self._add_videos)
        b_vrem.clicked.connect(lambda: [self.videos.removeRow(r) for r in
                                        sorted({i.row() for i in self.videos.selectedIndexes()}, reverse=True)])
        lv = QVBoxLayout(gv)
        lv.addWidget(self.videos)
        hv = QHBoxLayout()
        hv.addWidget(QLabel(tr("Groupe par défaut")))
        hv.addWidget(self.vgroup, 1)
        hv.addWidget(b_vadd)
        hv.addWidget(b_vrem)
        lv.addLayout(hv)

        go = QGroupBox(tr("Fichier .exp v2 créé"))
        fo = QFormLayout(go)
        fo.addRow(tr("Fichier"), row(self.out, b_out))
        self.out_auto = True                # emplacement proposé automatiquement (tant qu'on ne le change pas)
        self.out.textEdited.connect(lambda *_: setattr(self, "out_auto", False))
        note = QLabel(tr("Les fichiers (.bin, vidéos, .cfg) restent où ils sont : le .exp mémorise leur chemin. "
                         "Il est proposé dans le dossier parent du dossier des .bin."))
        note.setWordWrap(True)
        note.setStyleSheet(css("color:#808080;"))
        self.hyp = QCheckBox(tr("Créer un hypnogramme vide, époques de"))
        self.epoch = QDoubleSpinBox(decimals=1, minimum=1, maximum=3600, value=30, suffix=" s")
        h = QHBoxLayout()
        h.addWidget(self.hyp)
        h.addWidget(self.epoch)
        h.addStretch()
        fo.addRow(note)
        fo.addRow(h)
        self.open_after = QCheckBox(tr("Ouvrir après l'import"), checked=True)
        fo.addRow(self.open_after)

        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.b_ok = bb.addButton(tr("Importer"), QDialogButtonBox.AcceptRole)
        self.want_append = False
        b_app = bb.addButton(tr("Ajouter à un .exp existant…"), QDialogButtonBox.ActionRole)
        b_app.setToolTip(tr("Ajouter des fichiers .bin à un enregistrement déjà importé"))
        b_app.clicked.connect(lambda: (setattr(self, "want_append", True), self.reject()))
        bb.accepted.connect(self._do)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.table)
        lay.addWidget(self.warn)
        lay.addWidget(gv)
        lay.addWidget(go)
        lay.addWidget(bb)
        self.resize(760, 620)
        self._refresh()

    # ------------------------------------------------------------------
    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, tr("Dossier des fichiers .bin"),
                                             self.folder.text() or self.settings.value("import_dir", ""))
        if d:
            self.folder.setText(d)
            self._folder_changed()

    def _folder_changed(self):
        d = self.folder.text().strip()
        if d and os.path.isdir(d):
            self.settings.setValue("import_dir", os.path.dirname(d))
            if not self.cfg.text().strip():
                c = find_cfg(d)
                if c:
                    self.cfg.setText(c)
        self._refresh()

    def _pick_cfg(self):
        p, _ = QFileDialog.getOpenFileName(self, tr("Fichier de configuration"), self.folder.text(),
                                           tr("Configuration (*.cfg *.csv);;Tous (*.*)"))
        if p:
            self.cfg.setText(p)
            self._refresh()

    def _pick_out(self):
        p, _ = QFileDialog.getSaveFileName(self, tr("Fichier .exp v2 créé"), self.out.text(), "EXP (*.exp)")
        if p:
            self.out.setText(p if p.lower().endswith(".exp") else p + ".exp")
            self.out_auto = False

    def _add_videos(self):
        ps, _ = QFileDialog.getOpenFileNames(self, tr("Vidéos"), self.folder.text(),
                                             tr("Vidéos (*.avi *.mp4 *.mkv *.mov *.mpg *.wmv);;Tous (*.*)"))
        from PySide6.QtWidgets import QComboBox
        from pysleep.gui.videoimport import guess_group
        for p in ps:
            r = self.videos.rowCount()
            self.videos.insertRow(r)
            it = QTableWidgetItem(os.path.basename(p))
            it.setData(Qt.UserRole, p)
            it.setToolTip(p)
            self.videos.setItem(r, 0, it)
            cb = QComboBox()
            cb.setEditable(True)
            cb.addItems(sorted(set(self._video_groups()) | {self.vgroup.text().strip() or "Camera"}))
            cb.setCurrentText(guess_group(p, self.vgroup.text().strip() or "Camera"))
            self.videos.setCellWidget(r, 1, cb)
        self._propose_out()

    def _video_groups(self):
        return [self.videos.cellWidget(r, 1).currentText().strip() for r in range(self.videos.rowCount())
                if self.videos.cellWidget(r, 1) is not None]

    def _video_items(self):
        """[(chemin, groupe vidéo)]."""
        out = []
        for r in range(self.videos.rowCount()):
            cb = self.videos.cellWidget(r, 1)
            g = (cb.currentText().strip() if cb is not None else "") or self.vgroup.text().strip() or "Camera"
            out.append((self.videos.item(r, 0).data(Qt.UserRole), g))
        return out

    def _refresh(self):
        self.plan = None
        self.table.setRowCount(0)
        d, c = self.folder.text().strip(), self.cfg.text().strip()
        msg = []
        if d and c and os.path.isdir(d) and os.path.isfile(c):
            try:
                self.plan = plan_import(d, c)
            except Exception as e:      # noqa: BLE001
                msg.append(f"{tr('Configuration illisible')} : {e}")
        if self.plan is not None:
            for gc, fl in self.plan.groups:
                r = self.table.rowCount()
                self.table.insertRow(r)
                frame = {"int16": 2, "uint16": 2, "int24": 3, "uint24": 3}.get(gc.dtype, 4) * len(gc.channels)
                dur = sum(os.path.getsize(b.path) / frame / gc.fs for b in fl)
                vals = (f"{gc.name} ({gc.dtype})", f"{gc.fs:g} Hz", ", ".join(ch["Name"] for ch in gc.channels),
                        str(len(fl)), fmt_duration(round(dur)))
                for col, v in enumerate(vals):
                    self.table.setItem(r, col, QTableWidgetItem(v))
            msg += self.plan.warnings
            if not self.plan.groups:
                msg.append(tr("Aucun fichier .bin reconnu ([préfixe_]Ephy/Aux/Imu/Oxym_AAAA-MM-JJ_hh-mm-ss-mmm.bin)"))
            self._propose_out()
        self.warn.setText("\n".join(msg))
        self.b_ok.setEnabled(bool(self.plan and self.plan.groups))

    def _propose_out(self):
        """.exp proposé dans le dossier PARENT du dossier des .bin (ex. 26ses04/bin -> 26ses04),
        à côté des dossiers de données (bin, vidéos…). Les chemins restent relatifs au .exp."""
        if self.plan is None or not self.plan.groups or (self.out.text().strip() and not self.out_auto):
            return
        folder = os.path.abspath(self.folder.text().strip() or os.path.dirname(self.plan.groups[0][1][0].path))
        root = os.path.dirname(folder.rstrip("\\/")) or folder
        self.out.setText(os.path.join(root, f"{self.plan.prefix}_{self.plan.start:%Y-%m-%d_%H-%M-%S}.exp"))
        self.out_auto = True

    def _do(self):
        out = self.out.text().strip()
        if not out:
            return
        if os.path.exists(out) and QMessageBox.question(
                self, tr("Importer"), f"{out}\n\n{tr('existe déjà. Le remplacer ?')}\n\n"
                + tr("Le scorage (dossier Events) et l'analyse (.pysleep) restent rattachés au fichier remplacé.")) \
                != QMessageBox.Yes:
            return
        vids = self._video_items()                       # [(chemin, groupe vidéo)]
        try:
            self.result_path = write_import(self.plan, out, vids, self.vgroup.text().strip(),
                                            cfg_path=self.cfg.text().strip(),
                                            hypnogram_epoch=self.epoch.value() if self.hyp.isChecked() else None)
        except Exception as e:      # noqa: BLE001
            QMessageBox.critical(self, tr("Importer"), str(e))
            return
        self.accept()
