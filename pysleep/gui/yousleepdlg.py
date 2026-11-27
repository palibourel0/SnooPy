"""Scorage ▸ Importer ▸ Hypnogramme YouSleep (.json) (voir pysleep.io.yousleep)."""
from __future__ import annotations

import os
from datetime import timedelta

from PySide6.QtCore import QDateTime, QSettings, Qt
from PySide6.QtWidgets import (QDateTimeEdit, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QLabel,
                               QLineEdit, QMessageBox, QVBoxLayout)

from ..io import yousleep as Y
from .i18n import tr
from .theme import css


class YouSleepDialog(QDialog):
    def __init__(self, scoring, h, parent=None):
        super().__init__(parent)
        self.scoring, self.rec, self.h = scoring, scoring.ctx.rec, h
        self.made = None
        self.setWindowTitle(tr("Importer un hypnogramme YouSleep"))
        f = QFormLayout()
        f.addRow(tr("Fichier"), QLabel(os.path.basename(h.path)))
        if h.model:
            f.addRow(tr("Modèle"), QLabel(h.model))
        if h.analysed_file:
            f.addRow(tr("Fichier analysé"), QLabel(h.analysed_file))
        cnt = h.counts()
        f.addRow(tr("Époques"), QLabel(f"{len(h.stages)} × {h.epoch:g} s  —  "
                                       + ", ".join(f"{k} {n}" for k, n in cnt.most_common())))
        start = h.start
        if start is None:
            st = self.rec.start
            start = st.replace(tzinfo=None) if st.tzinfo is not None else st
        self.start = QDateTimeEdit(QDateTime(start))
        self.start.setDisplayFormat("yyyy-MM-dd HH:mm:ss.zzz")
        self.start.setCalendarPopup(True)
        self.start.dateTimeChanged.connect(self._overlap)
        f.addRow(tr("Début (t = 0)"), self.start)
        src = {"file": tr("d'après le nom du fichier analysé"), "json": tr("d'après le nom du fichier JSON")}
        lab = QLabel(src.get(h.start_src, tr("heure inconnue : début de l'enregistrement par défaut, à vérifier")))
        lab.setStyleSheet(css("color:#565f89;"))
        f.addRow("", lab)
        self.ov = QLabel()
        f.addRow(tr("Recouvrement"), self.ov)
        self.name = QLineEdit("YouSleep hypnogram")
        f.addRow(tr("Nom de la piste"), self.name)
        hint = QLabel(tr("Temps du JSON comptés depuis le début du fichier analysé, placés à l'heure de "
                         "l'enregistrement. Nouvelle piste ; le fichier JSON n'est pas modifié."))
        hint.setWordWrap(True)
        hint.setStyleSheet(css("color:#565f89;"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("Importer"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(f)
        lay.addWidget(hint)
        lay.addWidget(bb)
        self._overlap()
        self.resize(560, 0)

    def t0(self):
        return self.start.dateTime().toPython()

    def _span(self):
        a = Y._rel(self.rec, self.t0() + timedelta(seconds=self.h.starts[0]))
        b = Y._rel(self.rec, self.t0() + timedelta(seconds=self.h.starts[-1] + self.h.epoch))
        return a, b

    def _overlap(self, *_):
        a, b = self._span()
        ov = max(0.0, min(b, self.rec.duration) - max(a, 0.0))
        if ov <= 0:
            self.ov.setText(tr("aucun recouvrement (vérifiez le début)"))
            self.ov.setStyleSheet("color:#f7768e;")
        else:
            self.ov.setText(f"{ov / 3600:.2f} h ({100 * ov / max(b - a, 1e-9):.0f} %)")
            self.ov.setStyleSheet("")

    def _ok(self):
        a, b = self._span()
        if min(b, self.rec.duration) - max(a, 0.0) <= 0 and QMessageBox.question(
                self, self.windowTitle(), tr("Aucun recouvrement avec l'enregistrement. Importer quand même ?")) \
                != QMessageBox.Yes:
            return
        try:
            t, n = Y.import_hypnogram(self.rec, self.h, self.t0(), name=self.name.text().strip() or "YouSleep hypnogram")
        except Exception as e:      # noqa: BLE001
            QMessageBox.critical(self, self.windowTitle(), str(e))
            return
        self.made = t
        self.scoring.ctx.tracksChanged.emit()
        self.scoring.set_active(t)
        self.scoring.ctx.status.emit(f"{t.name} : {n / 3600:.1f} h {tr('scorées')}")
        self.accept()


def import_yousleep_dialog(scoring, parent=None):
    rec = scoring.ctx.rec
    if rec is None:
        return None
    st = QSettings("PySleep", "PySleep")
    d = st.value("yousleep_dir", os.path.dirname(rec.path) if rec.path else "")
    title = tr("Importer un hypnogramme YouSleep")
    p, _ = QFileDialog.getOpenFileName(parent, title, d, tr("YouSleep (*.json);;Tous (*.*)"))
    if not p:
        return None
    st.setValue("yousleep_dir", os.path.dirname(p))
    try:
        h = Y.read_json(p)
    except Exception as e:      # noqa: BLE001
        QMessageBox.warning(parent, title, f"{os.path.basename(p)} : {e}")
        return None
    dlg = YouSleepDialog(scoring, h, parent)
    return dlg.made if dlg.exec() else None
