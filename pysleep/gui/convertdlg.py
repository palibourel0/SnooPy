"""Conversion d'un ancien .exp (v1) en v2, en choisissant ce que l'on reprend :
vidéos, hypnogramme, liste d'états (codes), et le nom du nouveau fichier."""
from __future__ import annotations

import os

from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout)

from ..io.exp import load_exp, save_exp
from ..scoring.tracks import EpochTrack, State
from .i18n import tr
from .theme import css


def _found(paths):
    ok = sum(os.path.isfile(p) for p in paths)
    return f"{ok}/{len(paths)} {tr('fichier(s) trouvé(s)')}"


class ConvertDialog(QDialog):
    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.path = path
        self.rec = load_exp(path)
        self.setWindowTitle(f"{tr('Convertir en v2')} — {os.path.basename(path)}")
        lay = QVBoxLayout(self)

        # --- nouveau fichier
        # proposé à la racine commune des fichiers référencés (.bin, .H, vidéos) ; rien n'est déplacé
        from ..io.exp import data_root, recording_files
        root = data_root(recording_files(self.rec)) or os.path.dirname(path)
        self.out = QLineEdit(os.path.join(root, os.path.splitext(os.path.basename(path))[0] + "_v2.exp"))
        b = QPushButton("…")
        b.clicked.connect(self._pick_out)
        h = QHBoxLayout()
        h.addWidget(self.out, 1)
        h.addWidget(b)
        form = QFormLayout()
        form.addRow(tr("Nouveau fichier .exp"), h)
        acq = ", ".join(f"{g.name} {g.fs:g} Hz ({len(g.segments)} .bin)" for g in self.rec.groups)
        form.addRow(tr("Acquisition (toujours reprise)"), QLabel(acq or "—"))
        note = QLabel(tr("Aucun fichier n’est déplacé ni copié : le nouveau .exp mémorise leur chemin."))
        note.setStyleSheet(css("color:#808080;"))
        lay.addLayout(form)
        lay.addWidget(note)

        # --- pistes de scorage (hypnogramme) + leur liste d'états
        self.track_rows = []
        gb = QGroupBox(tr("Hypnogramme et états"))
        fl = QVBoxLayout(gb)
        epochs = [t for t in self.rec.tracks if isinstance(t, EpochTrack)]
        if not epochs:
            fl.addWidget(QLabel(tr("Aucun hypnogramme dans ce fichier.")))
        for t in epochs:
            cb_h = QCheckBox(f"{tr('Importer l’hypnogramme')} ({tr('époque')} {t.epoch:g} s, "
                             f"{_found([f.path for f in t.files])})", checked=True)
            name = QLineEdit(t.name)
            codes = ", ".join(f"{s.code}={s.label}" for s in t.states) or tr("aucun")
            cb_s = QCheckBox(f"{tr('Importer la liste d’états')} ({len(t.states)})", checked=bool(t.states))
            lbl_codes = QLabel(codes)
            lbl_codes.setWordWrap(True)
            lbl_codes.setStyleSheet(css("color:#808080; margin-left:22px;"))
            cb_s.setEnabled(bool(t.states))
            cb_p = QCheckBox(tr("Enregistrer aussi la liste d’états comme préréglage :"), checked=False)
            cb_p.setEnabled(bool(t.states))
            pname = QLineEdit(os.path.splitext(os.path.basename(path))[0])
            fl.addWidget(cb_h)
            r = QFormLayout()
            r.addRow(tr("Nom de la piste"), name)
            fl.addLayout(r)
            fl.addWidget(cb_s)
            fl.addWidget(lbl_codes)
            hp = QHBoxLayout()
            hp.addWidget(cb_p)
            hp.addWidget(pname, 1)
            fl.addLayout(hp)
            cb_h.toggled.connect(name.setEnabled)
            cb_p.toggled.connect(pname.setEnabled)
            pname.setEnabled(False)
            self.track_rows.append((t, cb_h, name, cb_s, cb_p, pname))
        lay.addWidget(gb)

        # --- vidéos (une case par caméra)
        self.video_rows = []
        gv = QGroupBox(tr("Vidéos"))
        vl = QVBoxLayout(gv)
        if not self.rec.videos:
            vl.addWidget(QLabel(tr("Aucune vidéo déclarée dans ce fichier.")))
        for v in self.rec.videos:
            paths = [f.path for f in v.files]
            cb = QCheckBox(f"{v.name} ({v.fps:g} i/s, {_found(paths)})", checked=True)
            missing = [os.path.basename(p) for p in paths if not os.path.isfile(p)]
            if missing:
                cb.setToolTip(tr("Introuvables") + " :\n" + "\n".join(missing))
            vl.addWidget(cb)
            self.video_rows.append((v, cb))
        lay.addWidget(gv)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("Convertir"))
        bb.accepted.connect(self._do)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.result_path = None

    def _pick_out(self):
        p, _ = QFileDialog.getSaveFileName(self, tr("Nouveau fichier .exp"), self.out.text(), "EXP (*.exp)")
        if p:
            self.out.setText(p)

    def _do(self):
        out = self.out.text().strip()
        if not out:
            return
        if not out.lower().endswith(".exp"):
            out += ".exp"
        if os.path.abspath(out) == os.path.abspath(self.path):
            QMessageBox.warning(self, self.windowTitle(), tr("Choisissez un autre nom : l’ancien fichier est conservé."))
            return
        if os.path.exists(out) and QMessageBox.question(
                self, self.windowTitle(), f"{out}\n\n{tr('existe déjà. Le remplacer ?')}") != QMessageBox.Yes:
            return
        rec = self.rec
        keep = []
        from .presets import save_preset, states_to_data
        from .scoring import DEFAULT_STATES
        for t, cb_h, name, cb_s, cb_p, pname in self.track_rows:
            if cb_p.isChecked() and pname.text().strip():
                save_preset("states", pname.text().strip(), states_to_data(t.states))
            if not cb_h.isChecked():
                continue
            t.name = name.text().strip() or t.name
            if not cb_s.isChecked():
                t.states = [State(*s) for s in DEFAULT_STATES["Epoch"]]
            keep.append(t)
        rec.tracks = [t for t in rec.tracks if not isinstance(t, EpochTrack) or t in keep]
        rec.videos = [v for v, cb in self.video_rows if cb.isChecked()]
        try:
            save_exp(rec, out, save_tracks=False)
        except Exception as e:      # noqa: BLE001
            QMessageBox.critical(self, self.windowTitle(), str(e))
            return
        self.result_path = out
        self.accept()
