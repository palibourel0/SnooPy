"""Scorage ▸ Exporter ▸ Toutes les pistes (.csv, format BORIS)… : choix des pistes et du
fichier ; hypnogrammes exportés par épisodes (voir pysleep.io.csvexport)."""
from __future__ import annotations

import os

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..io.csvexport import TRACK_TYPE, episodes, write_events_csv
from .i18n import tr
from .theme import css

KIND = {"Epoch": "hypnogramme", "Event": "événements", "Marker": "marqueurs"}


class ExportCsvDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx, self.rec = ctx, ctx.rec
        self.setWindowTitle(tr("Exporter les pistes (.csv, format BORIS)"))
        self.tracks = [t for t in self.rec.tracks if t.kind in TRACK_TYPE]
        self.table = QTableWidget(len(self.tracks), 3)
        self.table.setHorizontalHeaderLabels([tr("Piste"), tr("Type"), tr("Lignes")])
        self.table.verticalHeader().hide()
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        self.unscored = QCheckBox(tr("Hypnogrammes : exporter aussi les époques non scorées"))
        self.unscored.toggled.connect(self._counts)
        for i, t in enumerate(self.tracks):
            it = QTableWidgetItem(t.name)
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.table.setItem(i, 0, it)
            self.table.setItem(i, 1, QTableWidgetItem(tr(KIND[t.kind])))
        self._counts()
        stem = os.path.splitext(self.rec.path)[0] if self.rec.path else "pysleep"
        d = QSettings("PySleep", "PySleep").value("export_csv_dir", os.path.dirname(stem))
        self.path = QLineEdit(os.path.join(d, os.path.basename(stem) + "_events.csv"))
        b = QPushButton("…")
        b.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Fichier")))
        row.addWidget(self.path, 1)
        row.addWidget(b)
        hint = QLabel(tr("Une ligne par épisode d'hypnogramme (époques consécutives de même état regroupées), par "
                         "événement (STATE) et par marqueur (POINT). Colonnes des exports BORIS (Start abs / Stop abs "
                         "à l'heure de l'enregistrement) : le fichier se relit par Scorage ▸ Importer ▸ Événements "
                         "BORIS (.csv). Subject = nom de la piste."))
        hint.setWordWrap(True)
        hint.setStyleSheet(css("color:#565f89;"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("Exporter"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.unscored)
        lay.addLayout(row)
        lay.addWidget(hint)
        lay.addWidget(bb)
        self.resize(640, 440)

    def _counts(self, *_):
        for i, t in enumerate(self.tracks):
            if t.kind == "Epoch":
                n = f"{len(episodes(t, self.unscored.isChecked()))} {tr('épisodes')}"
            elif t.kind == "Event":
                n = f"{len(t.events)} {tr('événements')}"
            else:
                n = f"{len(t.markers)} {tr('marqueurs')}"
            self.table.setItem(i, 2, QTableWidgetItem(n))

    def _browse(self):
        p, _ = QFileDialog.getSaveFileName(self, self.windowTitle(), self.path.text(), "CSV (*.csv)")
        if p:
            self.path.setText(p)

    def selected(self):
        return [t for i, t in enumerate(self.tracks) if self.table.item(i, 0).checkState() == Qt.Checked]

    def _ok(self):
        tracks, p = self.selected(), self.path.text().strip()
        if not tracks or not p:
            QMessageBox.information(self, self.windowTitle(), tr("Choisissez au moins une piste et un fichier."))
            return
        if not p.lower().endswith(".csv"):
            p += ".csv"
        if os.path.exists(p) and QMessageBox.question(
                self, self.windowTitle(), f"{p}\n\n{tr('existe déjà. Le remplacer ?')}") != QMessageBox.Yes:
            return
        try:
            st = write_events_csv(p, self.rec, tracks, self.unscored.isChecked())
        except OSError as e:
            QMessageBox.critical(self, self.windowTitle(), f"{p}\n\n{e}")
            return
        QSettings("PySleep", "PySleep").setValue("export_csv_dir", os.path.dirname(p))
        self.result = (p, st)
        QMessageBox.information(
            self, self.windowTitle(),
            f"{p}\n\n{st['episodes']} {tr('épisodes')}, {st['events']} {tr('événements')}, "
            f"{st['markers']} {tr('marqueurs')} ({st['rows']} {tr('lignes')})")
        self.accept()


def export_csv_dialog(ctx, parent=None):
    if ctx.rec is None or not any(t.kind in TRACK_TYPE for t in ctx.rec.tracks):
        return None
    d = ExportCsvDialog(ctx, parent)
    return getattr(d, "result", None) if d.exec() else None
