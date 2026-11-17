"""Scoring ▸ Importer ▸ Événements BORIS (.csv) : export « aggregated events » de BORIS
avec heures absolues. États -> une piste d'événements, événements ponctuels -> une piste
de marqueurs (nouvelle ou existante : les états de même nom sont réutilisés)."""
from __future__ import annotations

import os

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..io.boriscsv import behaviors, import_rows, read_boris_csv
from ..scoring.tracks import EventTrack, MarkerTrack
from .i18n import tr
from .theme import css


class BorisCsvDialog(QDialog):
    def __init__(self, scoring, data, parent=None):
        super().__init__(parent)
        self.sc, self.data, self.rec = scoring, data, scoring.ctx.rec
        self.setWindowTitle(tr("Importer des événements BORIS (.csv)"))
        rows = data.rows
        tz = self.rec.start.tzinfo
        inside = sum(1 for r in rows if 0 <= (r.start.replace(tzinfo=tz) - self.rec.start).total_seconds()
                     <= self.rec.duration)
        info = QLabel(f"<b>{os.path.basename(data.path)}</b><br>"
                      f"{len(rows)} {tr('événements')} · {tr('du')} {rows[0].start:%d/%m/%Y %H:%M:%S} "
                      f"{tr('au')} {rows[-1].stop:%d/%m/%Y %H:%M:%S}<br>"
                      f"{tr('Heures')} : « {data.time_column} » · {inside} {tr('dans l enregistrement')}"
                      if rows else tr("Aucun événement daté dans ce fichier."))
        info.setWordWrap(True)
        self.bs = behaviors(data)
        self.table = QTableWidget(len(self.bs), 5)
        self.table.setHorizontalHeaderLabels([tr("Comportement"), tr("Type"), tr("Nombre"), tr("Touche"),
                                              tr("Description")])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        for i, (name, kind, n, key, desc, _cat) in enumerate(self.bs):
            it = QTableWidgetItem(name)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.table.setItem(i, 0, it)
            for c, v in enumerate((tr("état (durée)") if kind == "STATE" else tr("ponctuel"), str(n), key, desc), 1):
                self.table.setItem(i, c, QTableWidgetItem(v))
        stem = os.path.splitext(os.path.basename(data.path))[0].split("_events")[0] or "BORIS"

        def target(kind, cls, default_name):
            cb = QComboBox()
            cb.addItem(tr("Nouvelle piste"), "new")
            for t in self.rec.tracks:
                if isinstance(t, cls):
                    cb.addItem(f"{tr('Ajouter à')} « {t.name} »", t)
            cb.addItem(tr("Ne pas importer"), None)
            name = QLineEdit(default_name)
            cb.currentIndexChanged.connect(lambda *_: name.setEnabled(cb.currentData() == "new"))
            if not any(b[1] == kind for b in self.bs):
                cb.setCurrentIndex(cb.count() - 1)
            return cb, name
        self.ev_cb, self.ev_name = target("STATE", EventTrack, stem)
        self.mk_cb, self.mk_name = target("POINT", MarkerTrack, stem + " markers")
        form = QFormLayout()
        form.addRow(tr("États (avec durée) →"), self.ev_cb)
        form.addRow(tr("Nom de la nouvelle piste"), self.ev_name)
        form.addRow(tr("Événements ponctuels →"), self.mk_cb)
        form.addRow(tr("Nom de la nouvelle piste"), self.mk_name)
        hint = QLabel(tr("Heures du fichier = heures de l'enregistrement (même fuseau). Dans une piste existante, "
                         "un comportement de même nom réutilise son état ; sinon un état est créé avec la touche et "
                         "la description de l'éthogramme. Ctrl+Z annule ; Ctrl+S enregistre."))
        hint.setWordWrap(True)
        hint.setStyleSheet(css("color:#565f89;"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("Importer"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(info)
        lay.addWidget(self.table, 1)
        lay.addLayout(form)
        lay.addWidget(hint)
        lay.addWidget(bb)
        self.resize(760, 520)

    def _ok(self):
        from ..io.exp import new_event_track, new_marker_track
        keep = {self.bs[i][0] for i in range(self.table.rowCount())
                if self.table.item(i, 0).checkState() == Qt.Checked}
        rec, sc = self.rec, self.sc
        ev, mk = self.ev_cb.currentData(), self.mk_cb.currentData()
        existing = [t for t in (ev, mk) if isinstance(t, (EventTrack, MarkerTrack))]
        if existing:
            sc._snapshot_many(existing)                  # Ctrl+Z rend les pistes d'avant
        if ev == "new":
            ev = new_event_track(rec, self.ev_name.text().strip() or "BORIS", [], allow_overlap=True)
        if mk == "new":
            mk = new_marker_track(rec, self.mk_name.text().strip() or "BORIS markers", [])
        st = import_rows(rec, self.data, ev, mk, keep)
        for t in (ev, mk):                               # piste neuve restée vide : on la retire
            if isinstance(t, (EventTrack, MarkerTrack)) and t not in existing and \
                    not (getattr(t, "events", None) or getattr(t, "markers", None)):
                rec.tracks.remove(t)
        rec._tracks_meta_changed = True
        sc.ctx.tracksChanged.emit()
        sc.changed.emit()
        msg = f"{st['states']} {tr('états')}, {st['points']} {tr('événements ponctuels')} {tr('importés')}"
        if st["outside"]:
            msg += f" · {st['outside']} {tr('hors de l enregistrement (ignorés)')}"
        QMessageBox.information(self, self.windowTitle(), msg + "\n\n" + tr("Ctrl+S pour enregistrer les pistes."))
        self.accept()


def import_boris_csv_dialog(scoring, parent=None):
    if scoring.ctx.rec is None:
        return
    st = QSettings("PySleep", "PySleep")
    d = st.value("boris_csv_dir", os.path.dirname(scoring.ctx.rec.path))
    p, _ = QFileDialog.getOpenFileName(parent, tr("Importer des événements BORIS (.csv)"), d, "CSV (*.csv *.tsv)")
    if not p:
        return
    st.setValue("boris_csv_dir", os.path.dirname(p))
    try:
        data = read_boris_csv(p)
    except Exception as e:      # noqa: BLE001
        QMessageBox.critical(parent, tr("Importer des événements BORIS (.csv)"), f"{p}\n\n{e}")
        return
    BorisCsvDialog(scoring, data, parent).exec()
