"""Fichier ▸ Ajouter des fichiers .bin à un .exp : nouveaux .bin (heure de début lue dans
le nom, comme à l'import), soit à la suite d'un groupe d'acquisition existant, soit dans
un NOUVEAU groupe (autre enregistreur, simultané : réglages de sa configuration).
Vérifiés (groupe, taille, configuration, doublons, chevauchements) ; hypnogrammes prolongés."""
from __future__ import annotations

import os

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (QButtonGroup, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QRadioButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from .appendbin import append_bins, plan_append
from pysleep.gui.i18n import tr
from pysleep.gui.theme import css
from pysleep.gui.timeaxis import fmt_duration


class AppendBinDialog(QDialog):
    def __init__(self, exp_path="", bin_dir="", parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Ajouter des fichiers .bin à un .exp"))
        self.settings = QSettings("PySleep", "PySleep")
        self.plan = None
        self.result = None                  # (enregistrement, sauvegarde, nb de fichiers d'hypnogramme)
        self.before_apply = None            # appelé avant d'écrire (False : abandon), ex. enregistrer le scorage
        self.paths: list[str] = []
        self.bin_dir = bin_dir
        self.mode = "auto"                  # auto tant que l'utilisateur n'a pas choisi

        self.exp = QLineEdit(exp_path)
        self.cfg = QLineEdit()
        b_exp, b_cfg = QPushButton("…"), QPushButton("…")
        b_exp.clicked.connect(self._pick_exp)
        b_cfg.clicked.connect(self._pick_cfg)
        self.exp.editingFinished.connect(self._refresh)
        self.cfg.editingFinished.connect(self._refresh)

        def row(edit, btn):
            h = QHBoxLayout()
            h.addWidget(edit, 1)
            h.addWidget(btn)
            return h
        form = QFormLayout()
        form.addRow(tr("Enregistrement (.exp)"), row(self.exp, b_exp))
        form.addRow(tr("Configuration des nouveaux fichiers"), row(self.cfg, b_cfg))

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([tr("Fichier"), tr("Groupe"), tr("Début"), tr("Durée")])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        b_add, b_rem = QPushButton(tr("Ajouter…")), QPushButton(tr("Retirer"))
        b_add.clicked.connect(self._add)
        b_rem.clicked.connect(self._remove)
        hb = QHBoxLayout()
        hb.addStretch()
        hb.addWidget(b_add)
        hb.addWidget(b_rem)

        # où ranger les fichiers : suite d'un groupe existant, ou nouveau groupe (autre enregistreur)
        gm = QGroupBox(tr("Ranger les fichiers"))
        self.rb_append = QRadioButton(tr("À la suite du groupe existant du même type (enregistrement prolongé)"))
        self.rb_new = QRadioButton(tr("Dans un nouveau groupe (autre enregistreur, en même temps)"))
        self.modes = QButtonGroup(self)
        self.modes.addButton(self.rb_append)
        self.modes.addButton(self.rb_new)
        self.rb_append.setChecked(True)
        self.rb_append.clicked.connect(lambda: self._set_mode("append"))
        self.rb_new.clicked.connect(lambda: self._set_mode("new"))
        self.group_name = QLineEdit()
        self.group_name.setToolTip(tr("Nom du nouveau groupe d'acquisition (modifiable ensuite dans "
                                      "Fichier ▸ Informations sur l'enregistrement)"))
        self.group_name.editingFinished.connect(self._refresh)
        self.reason = QLabel()
        self.reason.setWordWrap(True)
        self.reason.setStyleSheet(css("color:#7aa2f7;"))
        lm = QVBoxLayout(gm)
        lm.addWidget(self.rb_append)
        lm.addWidget(self.rb_new)
        hn = QHBoxLayout()
        hn.addSpacing(24)
        hn.addWidget(QLabel(tr("Nom du nouveau groupe")))
        hn.addWidget(self.group_name, 1)
        lm.addLayout(hn)
        lm.addWidget(self.reason)

        self.err = QLabel()
        self.err.setWordWrap(True)
        self.err.setStyleSheet(css("color:#f7768e;"))
        self.warn = QLabel()
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet(css("color:#e0af68;"))
        note = QLabel(tr("Les .bin restent où ils sont et ne sont pas modifiés : le .exp mémorise leur chemin. "
                         "Une copie du .exp est gardée (.before_append_….bak) ; les hypnogrammes sont "
                         "prolongés sur les nouveaux fichiers.") + " "
                      + tr("Un décalage d'horloge entre enregistreurs se corrige ensuite par le recalage du "
                           "groupe (navigateur : le déverrouiller puis glisser sa ligne)."))
        note.setWordWrap(True)
        note.setStyleSheet(css("color:#808080;"))

        bb = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.b_ok = bb.addButton(tr("Ajouter au .exp"), QDialogButtonBox.AcceptRole)
        bb.accepted.connect(self._do)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.table)
        lay.addLayout(hb)
        lay.addWidget(gm)
        lay.addWidget(self.err)
        lay.addWidget(self.warn)
        lay.addWidget(note)
        lay.addWidget(bb)
        self.resize(780, 600)
        self._refresh()

    # ------------------------------------------------------------------
    def _set_mode(self, mode):
        self.mode = mode
        self._refresh()

    def _pick_exp(self):
        p, _ = QFileDialog.getOpenFileName(self, tr("Enregistrement (.exp)"),
                                           self.exp.text() or self.settings.value("last_dir", ""), "EXP (*.exp)")
        if p:
            self.exp.setText(p)
            self._refresh()

    def _pick_cfg(self):
        p, _ = QFileDialog.getOpenFileName(self, tr("Configuration des nouveaux fichiers"),
                                           self.bin_dir or os.path.dirname(self.exp.text()),
                                           tr("Configuration (*.cfg *.csv);;Tous (*.*)"))
        if p:
            self.cfg.setText(p)
            self._refresh()

    def _add(self):
        start = self.bin_dir or self.settings.value("import_dir", "") or os.path.dirname(self.exp.text())
        ps, _ = QFileDialog.getOpenFileNames(self, tr("Fichiers .bin à ajouter"), start, "BIN (*.bin)")
        if not ps:
            return
        self.bin_dir = os.path.dirname(ps[0])
        known = {os.path.normcase(os.path.abspath(p)) for p in self.paths}
        self.paths += [p for p in ps if os.path.normcase(os.path.abspath(p)) not in known]
        self._refresh()

    def _remove(self):
        rows = {i.row() for i in self.table.selectedIndexes()}
        drop = {self.table.item(r, 0).toolTip() for r in rows if self.table.item(r, 0)}
        self.paths = [p for p in self.paths if os.path.abspath(p) not in drop]
        self._refresh()

    def _refresh(self):
        self.plan = None
        self.table.setRowCount(0)
        exp = self.exp.text().strip()
        errs, warns = [], []
        if self.paths and exp and os.path.isfile(exp):
            try:
                self.plan = plan_append(exp, self.paths, self.cfg.text().strip(), mode=self.mode,
                                        group_name=self.group_name.text().strip())
                errs, warns = self.plan.errors, self.plan.warnings
            except Exception as e:      # noqa: BLE001
                errs = [f"{tr('Enregistrement illisible')} : {e}"]
        elif exp and not os.path.isfile(exp):
            errs = [tr("Fichier .exp introuvable")]
        plan = self.plan
        # configuration utilisée (trouvée dans le dossier des fichiers, ou celle de l'enregistrement)
        self.cfg.setPlaceholderText(f"{tr('automatique')} : {os.path.basename(plan.cfg_path)}"
                                    if plan is not None and plan.cfg_path
                                    else tr("celle du dossier des fichiers, sinon celle de l'enregistrement"))
        new = plan is not None and plan.mode == "new"
        for rb, on in ((self.rb_new, new), (self.rb_append, not new)):
            rb.blockSignals(True)
            rb.setChecked(on)
            rb.blockSignals(False)
        self.group_name.setEnabled(new)
        self.group_name.setPlaceholderText(", ".join(plan.new_groups) if new and plan.new_groups else "")
        self.reason.setText(f"{tr('Nouveau groupe proposé')} : {plan.reason}" if new and plan.reason else "")
        self.reason.setVisible(bool(self.reason.text()))
        planned = {os.path.normcase(b.path): b for b in (plan.items if plan else [])}
        for p in self.paths:
            b = planned.get(os.path.normcase(os.path.abspath(p)))
            r = self.table.rowCount()
            self.table.insertRow(r)
            grp = "—"
            if b is not None:
                grp = f"{b.group} ({tr('nouveau')})" if b.group in plan.new_groups else b.group
            vals = (os.path.basename(p), grp,
                    f"{b.tstart:%d/%m/%Y %H:%M:%S}" if b else "—", fmt_duration(round(b.duration)) if b else "—")
            for col, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if col == 0:
                    it.setToolTip(os.path.abspath(p))
                self.table.setItem(r, col, it)
        self.err.setText("\n".join(errs))
        self.err.setVisible(bool(errs))
        self.warn.setText("\n".join(warns))
        self.warn.setVisible(bool(warns))
        self.b_ok.setEnabled(bool(plan and plan.ok))

    def _do(self):
        if not (self.plan and self.plan.ok):
            return
        if self.plan.warnings and QMessageBox.question(
                self, tr("Ajouter au .exp"), "\n".join(self.plan.warnings) + "\n\n" + tr("Continuer ?")) \
                != QMessageBox.Yes:
            return
        if self.before_apply is not None and not self.before_apply():
            return
        try:
            self.result = append_bins(self.plan)
        except Exception as e:      # noqa: BLE001
            QMessageBox.critical(self, tr("Ajouter au .exp"), str(e))
            return
        self.accept()
