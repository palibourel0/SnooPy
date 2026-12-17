"""Scorage ▸ Exporter ▸ Exporter les pistes… : choix des pistes et du format :
* pistes SnooPy (un fichier par piste, hypnogrammes compris ; snoopy.io.exp.export_track_files),
  relues par Scorage ▸ Importer ▸ Pistes SnooPy ;
* CSV au format BORIS (pistes d'états par épisodes ; snoopy.io.csvexport) ;
* CSV d'une ligne par époque, ou .H de SlipAnalysis (pistes d'états seulement)."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QRadioButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout)

from ..io.csvexport import TRACK_TYPE, episodes, write_events_csv
from .i18n import tr
from .theme import css

KIND = {"Epoch": "états", "Event": "événements", "Marker": "marqueurs"}


class ExportCsvDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx, self.rec = ctx, ctx.rec
        self.setWindowTitle(tr("Exporter les pistes"))
        self.tracks = [t for t in self.rec.tracks if t.kind in TRACK_TYPE]
        self.table = QTableWidget(len(self.tracks), 3)
        self.table.setHorizontalHeaderLabels([tr("Piste"), tr("Type"), tr("Lignes")])
        self.table.verticalHeader().hide()
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        self.unscored = QCheckBox(tr("Pistes d'états : exporter aussi les époques non scorées"))
        self.unscored.toggled.connect(self._counts)
        for i, t in enumerate(self.tracks):
            it = QTableWidgetItem(t.name)
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.table.setItem(i, 0, it)
            self.table.setItem(i, 1, QTableWidgetItem(tr(KIND[t.kind])))
        self._counts()
        stem = os.path.splitext(self.rec.path)[0] if self.rec.path else "snoopy"
        self.csv_path = stem + "_events.csv"                         # dossier du .exp ouvert
        self.dir_path = os.path.join(os.path.dirname(self.rec.path) if self.rec.path else "", "Export")
        self.r_pysleep = QRadioButton(tr("Pistes SnooPy (un fichier par piste, pistes d'états comprises)"))
        self.r_csv = QRadioButton(tr("CSV BORIS (toutes les pistes dans un tableau)"))
        self.r_table = QRadioButton(tr("CSV, une ligne par époque (pistes d'états)"))
        self.r_h = QRadioButton(tr("SlipAnalysis (.H, pistes d'états)"))
        self.step = QDoubleSpinBox(minimum=0, maximum=3600, decimals=2, suffix=" s")
        self.step.setSpecialValueText(tr("époque de la piste"))
        self.step.setToolTip(tr("Pas plus long que celui du scorage : état majoritaire de chaque ligne"))
        self.r_pysleep.setChecked(True)
        self.path = QLineEdit(self.dir_path)
        self.path_lbl = QLabel(tr("Dossier"))
        b = QPushButton("…")
        b.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.path_lbl)
        row.addWidget(self.path, 1)
        row.addWidget(b)
        self.hint = hint = QLabel()
        hint.setWordWrap(True)
        hint.setStyleSheet(css("color:#565f89;"))
        for r in (self.r_pysleep, self.r_csv, self.r_table, self.r_h):
            r.toggled.connect(self._format_changed)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("Exporter"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.table, 1)
        lay.addWidget(QLabel(tr("Format")))
        lay.addWidget(self.r_pysleep)
        lay.addWidget(self.r_csv)
        rt = QHBoxLayout()
        rt.addWidget(self.r_table)
        rt.addWidget(self.step)
        rt.addStretch(1)
        lay.addLayout(rt)
        lay.addWidget(self.r_h)
        lay.addWidget(self.unscored)
        lay.addLayout(row)
        lay.addWidget(hint)
        lay.addWidget(bb)
        self._format_changed()
        self.resize(640, 500)

    def is_csv(self):
        return self.r_csv.isChecked()

    def _format_changed(self, *_):
        csv_ = self.is_csv()
        cur = self.path.text().strip()
        was = getattr(self, "_was_csv", None)
        if cur and was is not None and was != csv_:  # garde le choix fait pour l'autre format
            if was:
                self.csv_path = cur
            else:
                self.dir_path = cur
        self._was_csv = csv_
        self.path.setText(self.csv_path if csv_ else self.dir_path)
        self.path_lbl.setText(tr("Fichier") if csv_ else tr("Dossier"))
        self.unscored.setVisible(csv_)
        self.step.setEnabled(self.r_table.isChecked())
        self.hint.setText(tr(
            "Un fichier par piste d'états : début, durée, heure, code et état de chaque époque, non scorées "
            "comprises. Rien n'est écrasé.") if self.r_table.isChecked() else tr(
            "Un .H par .bin du premier groupe (uint16, 1 valeur par seconde), pour l'ancien logiciel MATLAB. "
            "Rien n'est écrasé.") if self.r_h.isChecked() else tr(
            "Une ligne par épisode des pistes d'états (époques consécutives de même état regroupées), par "
            "événement (STATE) et par marqueur (POINT). Colonnes des exports BORIS (Start abs / Stop abs "
            "à l'heure de l'enregistrement) : le fichier se relit par Scorage ▸ Importer ▸ Événements "
            "BORIS (.csv) (plugin boris). Subject = nom de la piste.") if csv_ else tr(
            "Copie de chaque piste au format SnooPy, avec ses états et ses heures absolues : états "
            "(.epochs.tsv, hypnodensité .density.tsv comprise), événements (.events.tsv), marqueurs (.markers.tsv). "
            "Se relit par Scorage ▸ Importer ▸ Pistes SnooPy, sur cet enregistrement ou un autre (placée aux "
            "mêmes date et heure). Rien n'est écrasé."))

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
        if self.is_csv():
            p, _ = QFileDialog.getSaveFileName(self, self.windowTitle(), self.path.text(), "CSV (*.csv)")
        else:
            p = QFileDialog.getExistingDirectory(self, self.windowTitle(), self.path.text())
        if p:
            self.path.setText(p)

    def selected(self):
        return [t for i, t in enumerate(self.tracks) if self.table.item(i, 0).checkState() == Qt.Checked]

    def _ok(self):
        tracks, p = self.selected(), self.path.text().strip()
        if not tracks or not p:
            QMessageBox.information(self, self.windowTitle(), tr("Choisissez au moins une piste et un fichier."))
            return
        if not self.is_csv():
            from ..io.csvexport import export_epoch_tables, export_h_files
            from ..io.exp import export_track_files
            if not self.r_pysleep.isChecked():
                tracks = [t for t in tracks if t.kind == "Epoch"]
                if not tracks:
                    QMessageBox.information(self, self.windowTitle(), tr("Choisissez au moins une piste d'états."))
                    return
            try:
                files = export_epoch_tables(self.rec, tracks, p, self.step.value()) if self.r_table.isChecked() \
                    else export_h_files(self.rec, tracks, p) if self.r_h.isChecked() \
                    else export_track_files(self.rec, tracks, p)
            except (OSError, ValueError) as e:
                QMessageBox.critical(self, self.windowTitle(), f"{p}\n\n{e}")
                return
            self.result = (p, files)
            QMessageBox.information(self, self.windowTitle(),
                                    f"{p}\n\n{len(files)} {tr('fichier(s)')} :\n"
                                    + "\n".join(os.path.basename(f) for f in files))
            self.accept()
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
