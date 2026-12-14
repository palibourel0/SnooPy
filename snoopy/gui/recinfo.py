"""Fichier > Informations sur l'enregistrement… : ce que décrit le .exp, et ce qu'on
peut y corriger — fuseau horaire / horloge, nom, noms et fréquences des groupes,
noms et unités des voies. Seul le .exp (et la vue mémorisée) est réécrit ; les
fichiers de données ne sont jamais modifiés."""
from __future__ import annotations

import json
import os
from datetime import timedelta

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from .i18n import tr
from .timeaxis import fmt_duration
from .theme import css


def _ro(text):
    it = QTableWidgetItem(str(text))
    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
    return it


class RecordingInfoDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        rec = self.rec = ctx.rec
        self.editable = rec.meta.get("format", "").startswith("exp")
        self.setWindowTitle(tr("Informations sur l'enregistrement"))
        lay = QVBoxLayout(self)

        # ---------------- général
        start = rec.start
        off_h = (start.utcoffset().total_seconds() / 3600) if start is not None and start.utcoffset() else 0.0
        gen = QGroupBox(tr("Général"))
        fg = QFormLayout(gen)
        path = QLabel(rec.path)
        path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        path.setWordWrap(True)
        self.name = QLineEdit(rec.meta.get("name", ""))
        fg.addRow(tr("Fichier"), path)
        fg.addRow(tr("Format"), QLabel(rec.meta.get("format", "?")))
        fg.addRow(tr("Nom (animal)"), self.name)
        self.lbl_start = QLabel()
        fg.addRow(tr("Début"), self.lbl_start)
        fg.addRow(tr("Durée"), QLabel(fmt_duration(round(rec.duration))))
        lay.addWidget(gen)

        # ---------------- heure
        gt = QGroupBox(tr("Heure de l'enregistrement"))
        ft = QFormLayout(gt)
        self.tz = QDoubleSpinBox(decimals=2, minimum=-14, maximum=14, singleStep=0.5, value=off_h, prefix="UTC ",
                                 suffix=" h")
        self.tz.setToolTip(tr("Fuseau des heures du fichier : l'heure affichée ne change pas, seul le fuseau change "
                              "(utile pour caler GPS et autres données en UTC)."))
        self.shift = QDoubleSpinBox(decimals=3, minimum=-1e8, maximum=1e8, singleStep=1, value=0.0, suffix=" s")
        self.shift.setToolTip(tr("Correction d'horloge : avance (+) ou recule (−) toutes les heures de "
                                 "l'enregistrement (données, scorage, vidéos)."))
        self.lbl_new = QLabel()
        self.lbl_new.setStyleSheet(css("color:#7f88b5;"))
        ft.addRow(tr("Fuseau horaire"), self.tz)
        ft.addRow(tr("Décalage d'horloge"), self.shift)
        ft.addRow("", self.lbl_new)
        lay.addWidget(gt)
        self.tz.valueChanged.connect(self._preview)
        self.shift.valueChanged.connect(self._preview)
        self._off0 = off_h

        # ---------------- groupes d'acquisition
        gg = QGroupBox(tr("Groupes d'acquisition"))
        vg = QVBoxLayout(gg)
        self.groups = QTableWidget(len(rec.groups), 8)
        self.groups.setHorizontalHeaderLabels([tr("Nom"), tr("Fréquence (Hz)"), tr("Type"), tr("Voies"),
                                               tr("Fichiers"), tr("Durée"), tr("Début"), tr("Base de temps")])
        self.groups.horizontalHeaderItem(7).setToolTip(
            tr("Fréquence fixe : échantillon i à début + i / fréquence. Fichier de temps : instant de chaque "
               "échantillon stocké (s depuis le début du fichier), lu sur une grille régulière à la fréquence "
               "du groupe"))
        self.groups.verticalHeader().hide()
        self.groups.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.groups.setSelectionMode(QAbstractItemView.SingleSelection)
        for r, g in enumerate(rec.groups):
            segs = getattr(g, "segments", [])
            g0 = (rec.start + timedelta(seconds=segs[0].start_sample / g.fs)) if segs and rec.start else None
            self.groups.setItem(r, 0, QTableWidgetItem(g.name))
            self.groups.setItem(r, 1, QTableWidgetItem(f"{getattr(g, 'fs_nominal', g.fs):g}"))
            for c, v in ((2, g.dtype), (3, len(g.channels)), (4, len(segs)),
                         (5, fmt_duration(round(g.duration))), (6, f"{g0:%d/%m/%Y %H:%M:%S}" if g0 else "")):
                self.groups.setItem(r, c, _ro(v))
            timed = [s_ for s_ in segs if getattr(s_, "time_path", "")]
            it = _ro(tr("Fréquence fixe") if not timed else
                     f"{tr('Fichier de temps')}" + (f" ({len(timed)}/{len(segs)})" if len(timed) != len(segs) else ""))
            if timed:
                it.setToolTip("\n".join(f"{os.path.basename(s_.time_path)} : {s_.n_raw} {tr('instants')}"
                                         for s_ in timed))
            self.groups.setItem(r, 7, it)
        self.groups.resizeColumnsToContents()
        self.groups.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.groups.currentCellChanged.connect(lambda *_: self._show_channels())
        vg.addWidget(self.groups)
        # voies du groupe choisi
        self.chans = QTableWidget(0, 3)
        self.chans.setHorizontalHeaderLabels([tr("Colonne"), tr("Nom"), tr("Unité")])
        self.chans.verticalHeader().hide()
        self.chans.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.lbl_chans = QLabel()
        vg.addWidget(self.lbl_chans)
        vg.addWidget(self.chans)
        lay.addWidget(gg, 1)
        # mémoire des modifications de voies (par groupe)
        self._ch_names = [[c.name for c in g.channels] for g in rec.groups]
        self._ch_units = [[c.unit for c in g.channels] for g in rec.groups]
        self._cur_g = None

        # ---------------- le reste (résumé)
        lines = []
        if rec.videos:
            lines.append(f"{tr('Vidéos')} : " + ", ".join(f"{v.name} ({len(v.files)}, {v.fps:g} i/s)" for v in rec.videos))
        if rec.tracks:
            lines.append(f"{tr('Pistes de scorage')} : " + ", ".join(t.name for t in rec.tracks))
        if getattr(rec, "gps", []):
            lines.append("GPS : " + ", ".join(f"{g.name} ({g.tz})" for g in rec.gps))
        cfg = rec.meta.get("config_file")
        if cfg:
            lines.append(f"{tr('Configuration')} : {cfg}")
        other = QLabel("<br>".join(lines))
        other.setWordWrap(True)
        other.setStyleSheet(css("color:#a9b1d6;"))
        lay.addWidget(other)
        note = QLabel(tr("OK réécrit le .exp (un ancien .exp v1 est enregistré en v2) et rouvre l'enregistrement. "
                         "Les fichiers de données ne sont jamais modifiés.") if self.editable else
                      tr("Modifiable seulement pour les .exp."))
        note.setWordWrap(True)
        note.setStyleSheet(css("color:#7f88b5;"))
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        for w in (self.name, self.tz, self.shift, self.groups, self.chans):
            w.setEnabled(self.editable)
        if rec.groups:
            self.groups.selectRow(0)
            self._show_channels()
        self._preview()
        self.resize(820, 720)

    # ------------------------------------------------------------------
    def _preview(self, *_):
        st = self.rec.start
        if st is None:
            self.lbl_start.setText("—")
            return
        self.lbl_start.setText(st.isoformat(sep=" ", timespec="milliseconds"))
        from datetime import timezone
        new = st.replace(tzinfo=timezone(timedelta(hours=self.tz.value()))) + timedelta(seconds=self.shift.value())
        changed = abs(self.tz.value() - self._off0) > 1e-9 or self.shift.value() != 0
        self.lbl_new.setText(f"{tr('Nouveau début')} : {new.isoformat(sep=' ', timespec='milliseconds')}"
                             if changed else tr("Inchangé"))

    def _save_channels(self):
        g = self._cur_g
        if g is None:
            return
        for r in range(self.chans.rowCount()):
            self._ch_names[g][r] = (self.chans.item(r, 1).text() or "").strip() or self._ch_names[g][r]
            self._ch_units[g][r] = (self.chans.item(r, 2).text() or "").strip()

    def _show_channels(self):
        self._save_channels()
        r = self.groups.currentRow()
        if not (0 <= r < len(self.rec.groups)):
            return
        self._cur_g = r
        g = self.rec.groups[r]
        self.lbl_chans.setText(f"{tr('Voies du groupe')} {g.name}")
        self.chans.setRowCount(len(g.channels))
        for i, c in enumerate(g.channels):
            self.chans.setItem(i, 0, _ro(c.index + 1))
            self.chans.setItem(i, 1, QTableWidgetItem(self._ch_names[r][i]))
            self.chans.setItem(i, 2, QTableWidgetItem(self._ch_units[r][i]))

    # ------------------------------------------------------------------
    def _ok(self):
        if not self.editable:
            self.reject()
            return
        self._save_channels()
        rec = self.rec
        names = [(self.groups.item(r, 0).text() or "").strip() for r in range(self.groups.rowCount())]
        fs = []
        for r in range(self.groups.rowCount()):
            try:
                fs.append(float(self.groups.item(r, 1).text().replace(",", ".")))
            except ValueError:
                QMessageBox.warning(self, self.windowTitle(), f"{tr('Fréquence invalide')} : {names[r]}")
                return
        if len(set(names)) != len(names) or not all(names):
            QMessageBox.warning(self, self.windowTitle(), tr("Les groupes doivent avoir des noms différents et non vides."))
            return
        changed_fs = [g.name for g, f in zip(rec.groups, fs) if abs(f - getattr(g, 'fs_nominal', g.fs)) > 1e-9]
        if changed_fs and QMessageBox.question(
                self, self.windowTitle(),
                tr("Changer la fréquence d'échantillonnage modifie la durée et l'heure de chaque échantillon. "
                   "À ne faire que si le .exp est faux. Continuer ?") + "\n" + ", ".join(changed_fs)) != QMessageBox.Yes:
            return
        tz_changed = abs(self.tz.value() - self._off0) > 1e-9
        nothing = (not tz_changed and self.shift.value() == 0 and self.name.text() == rec.meta.get("name", "")
                   and names == [g.name for g in rec.groups] and not changed_fs
                   and self._ch_names == [[c.name for c in g.channels] for g in rec.groups]
                   and self._ch_units == [[c.unit for c in g.channels] for g in rec.groups])
        if nothing:
            self.accept()
            return
        # où écrire : .exp v2 sur place, v1 -> nouveau fichier v2
        out = rec.path
        if rec.meta.get("version", 1) < 2:
            from ..io.exp import converted_path
            out, _ = QFileDialog.getSaveFileName(self, tr("Enregistrer un .exp v2"), converted_path(rec.path),
                                                 "EXP (*.exp)")
            if not out:
                return
        from ..io.exp import edit_recording, rename_keys_in_session, save_exp
        from .session import load_session, save_session
        sess = load_session(rec.path)
        keymap = edit_recording(rec, offset_h=self.tz.value() if tz_changed else None, shift_s=self.shift.value(),
                                name=self.name.text().strip(), group_names=names, group_fs=fs,
                                channel_names=self._ch_names, channel_units=self._ch_units)
        try:
            save_exp(rec, out, save_tracks=True)
            if sess:
                save_session(out, rename_keys_in_session(json.loads(json.dumps(sess)), keymap))
        except Exception as e:                        # noqa: BLE001
            QMessageBox.critical(self, self.windowTitle(), str(e))
            return
        self.result_path = out
        self.accept()
