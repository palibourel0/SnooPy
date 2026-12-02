"""Outils ▸ Détection des micro-éveils : événements « Micro-arousal » (éveil cortical bref dans le
sommeil) et « Micro-movement » (signature motrice sans éveil cortical), en continu
(pas de 0,25 s), appris sur chaque enregistrement d'après son hypnogramme (manuel ou automatique).
Aucun seuil sur un signal : seuls des réglages de définition (durées). Résultat : une
NOUVELLE piste d'événements (les données ne sont jamais modifiées).
"""
from __future__ import annotations

import json
import os
import time

import numpy as np
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from pysleep.plugins.autoscore import job as J
from . import detect as M
from pysleep.plugins.autoscore.dialog import FilesChannelsMixin, _checked, _Worker, fit_to_screen, saved_name, scrolled
from pysleep.gui.i18n import tr

WAKE_DEFAULT = {"AW", "QW", "WAKE", "W", "EA", "EC", "AWAKE"}
ACTIVE_DEFAULT = {"AW", "EA", "ACTIVE WAKE"}
SLEEP_DEFAULT = J.SLEEP_LABELS


def _check_list(items, checked):
    w = QListWidget()
    for lab in items:
        it = QListWidgetItem(lab)
        it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
        it.setCheckState(Qt.Checked if lab in checked else Qt.Unchecked)
        w.addItem(it)
    w.setMaximumHeight(max(60, min(6, max(3, len(items))) * (w.fontMetrics().height() + 6) + 6))
    return w


class MicroArousalDialog(FilesChannelsMixin, QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle(tr("Détection des micro-éveils"))
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.resize(940, 640)
        self.st = QSettings("PySleep", "PySleep")
        self.entries = {}
        self.train_paths: list[str] = []          # (pas d'apprentissage séparé : chaque fichier apprend seul)
        self.score_paths: list[str] = []
        self.cache: dict = {}
        self.worker = None
        try:
            self.prm = {**M.DEFAULTS, **json.loads(self.st.value("microarousal/params", "{}") or "{}")}
        except (TypeError, ValueError):
            self.prm = dict(M.DEFAULTS)

        self.tabs = QTabWidget()
        self.tabs.addTab(scrolled(self._tab_files()), tr("Enregistrements"))
        self.tabs.addTab(scrolled(self._tab_chans()), tr("Voies"))
        self.tabs.addTab(scrolled(self._tab_params()), tr("Réglages"))
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.tabs.addTab(self.report, tr("Rapport"))
        self.prog = QProgressBar()
        self.prog.setRange(0, 1000)
        self.msg = QLabel("")
        self.b_run = QPushButton(tr("Détecter"))
        self.b_stop = QPushButton(tr("Arrêter"))
        self.b_stop.setEnabled(False)
        b_close = QPushButton(tr("Fermer"))
        self.b_run.clicked.connect(self._start)
        self.b_stop.clicked.connect(lambda: self.worker is not None and self.worker.cancel.set())
        b_close.clicked.connect(self.close)
        bar = QHBoxLayout()
        bar.addWidget(self.prog, 1)
        for b in (self.b_run, self.b_stop, b_close):
            bar.addWidget(b)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs, 1)
        lay.addWidget(self.msg)
        lay.addLayout(bar)
        rec = ctx.rec
        if rec is not None and rec.path and rec.path.lower().endswith(".exp"):
            self._add("score", [rec.path])
        else:
            self._refresh_all()

    # ------------------------------------------------------------------ onglets
    def _tab_files(self):
        w = QWidget()
        v = QVBoxLayout(w)
        lab = QLabel(tr("Chaque enregistrement apprend sa propre signature éveil / sommeil d'après son "
                        "hypnogramme (manuel ou automatique), puis les micro-éveils y sont cherchés."))
        lab.setWordWrap(True)
        v.addWidget(lab)
        self.t_files = QTableWidget(0, 3)
        self.t_files.setHorizontalHeaderLabels([tr("Fichier"), tr("Hypnogramme"), tr("Format")])
        self.t_files.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.t_files.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.t_files.verticalHeader().setVisible(False)
        v.addWidget(self.t_files, 1)
        v.addLayout(self._file_buttons("score", self.t_files))
        f = QFormLayout()
        self.track_name = QLineEdit(saved_name(self.st, "microarousal/track_name", M.TRACK_NAME))
        f.addRow(tr("Nom de la piste d'événements"), self.track_name)
        hint = QLabel(tr("Résultat : une nouvelle piste d'événements dans l'enregistrement (format PySleep "
                         "actuel). Les fichiers de données ne sont jamais modifiés."))
        hint.setWordWrap(True)
        f.addRow("", hint)
        v.addLayout(f)
        return w

    def _tab_params(self):
        w = QWidget()
        outer = QVBoxLayout(w)
        f = QFormLayout()
        outer.addLayout(f)
        outer.addStretch(1)
        self.l_sleep = QListWidget()
        self.l_wake = QListWidget()
        self.l_active = QListWidget()
        self.l_aasm = QListWidget()
        f.addRow(tr("Chercher les micro-éveils pendant"), self.l_sleep)
        f.addRow(tr("Éveil (signature corticale)"), self.l_wake)
        f.addRow(tr("Éveil actif (signature motrice)"), self.l_active)
        f.addRow(tr("Exiger aussi une hausse de l'EMG ou du mouvement pendant"), self.l_aasm)
        hint = QLabel(tr("Utile pour le sommeil paradoxal, dont l'EEG ressemble à l'éveil (critère inspiré de la "
                         "règle AASM humaine ; pas de standard équivalent chez le rongeur). Vide par défaut : "
                         "micro-éveil purement cortical, un classifieur « éveil contre cet état » par état de "
                         "sommeil."))
        hint.setWordWrap(True)
        f.addRow("", hint)

        def dur(val, lo, hi):
            s = QDoubleSpinBox()
            s.setRange(lo, hi)
            s.setDecimals(2)
            s.setSingleStep(0.25)
            s.setSuffix(" s")
            s.setValue(float(val))
            return s
        self.min_s = dur(self.prm["min_s"], 0.25, 10)
        self.max_s = dur(self.prm["max_s"], 1, 120)
        self.merge_s = dur(self.prm["merge_s"], 0, 5)
        f.addRow(tr("Durée minimale d'un micro-éveil"), self.min_s)
        self.micro_min_s = dur(self.prm.get("micro_min_s", M.DEFAULTS["micro_min_s"]), 0.25, 10)
        f.addRow(tr("Durée minimale d'un micromouvement"), self.micro_min_s)
        f.addRow(tr("Durée maximale (au-delà : épisode d'éveil)"), self.max_s)
        f.addRow(tr("Fusionner deux événements séparés de moins de"), self.merge_s)
        self.before_s = dur(self.prm.get("sleep_before_s", 0.0), 0, 60)
        self.before_s.setToolTip(tr("Sommeil ininterrompu, sans autre micro-éveil, exigé avant chaque "
                                    "micro-éveil. Critère AASM humain : 10 s ; 0 = pas d'exigence."))
        f.addRow(tr("Sommeil stable minimal avant un micro-éveil"), self.before_s)
        self.micro = QCheckBox(tr("Détecter aussi les micromouvements (mouvement / EMG, indépendamment des "
                                  "micro-éveils)"))
        self.micro.setChecked(bool(self.prm.get("micro", True)))
        f.addRow("", self.micro)
        b = QPushButton(tr("Valeurs par défaut"))
        b.clicked.connect(self._defaults)
        f.addRow("", b)
        return w

    def _defaults(self):
        d = M.DEFAULTS
        self.min_s.setValue(d["min_s"])
        self.micro_min_s.setValue(d["micro_min_s"])
        self.max_s.setValue(d["max_s"])
        self.merge_s.setValue(d["merge_s"])
        self.micro.setChecked(d["micro"])
        self.before_s.setValue(d["sleep_before_s"])

    # ------------------------------------------------------------------ rafraîchissement
    def _refresh_all(self):
        self._fill_files()
        self._fill_state_lists()
        self._fill_chans()

    def _fill_files(self):
        t = self.t_files
        t.setRowCount(len(self.score_paths))
        for r, p in enumerate(self.score_paths):
            e = self.entries[p]
            it = QTableWidgetItem(e.name + ("  ★" if e.is_open else ""))
            it.setToolTip(e.path)
            it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            t.setItem(r, 0, it)
            cb = QComboBox()
            for tk in J.epoch_tracks(e.rec):
                cb.addItem(tk.name)
            cb.setCurrentText(e.ref)
            cb.currentTextChanged.connect(lambda txt, e=e: (setattr(e, "ref", txt), self._fill_state_lists()))
            t.setCellWidget(r, 1, cb)
            it = QTableWidgetItem(f"exp v{e.version}")
            it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            t.setItem(r, 2, it)

    def _labels(self):
        labs = []
        for p in self.score_paths:
            tk = self.entries[p].ref_track()
            if tk is not None:
                labs += [s.label.strip() for s in J.track_states(tk)]
        return list(dict.fromkeys(labs))

    def _fill_state_lists(self):
        labs = self._labels()
        seen = getattr(self, "_seen", set())
        for w, default in ((self.l_sleep, SLEEP_DEFAULT), (self.l_wake, WAKE_DEFAULT),
                           (self.l_active, ACTIVE_DEFAULT), (self.l_aasm, set())):
            keep = set(_checked(w))
            chk = {lab for lab in labs if lab in keep or (lab not in seen and lab.upper() in default)}
            w.clear()
            for lab in labs:
                it = QListWidgetItem(lab)
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked if lab in chk else Qt.Unchecked)
                w.addItem(it)
            w.setMaximumHeight(max(60, min(6, max(3, len(labs))) * (w.fontMetrics().height() + 6) + 6))
        self._seen = seen | set(labs)

    # ------------------------------------------------------------------ calcul
    def _say(self, txt):
        self.report.appendPlainText(txt)

    def _start(self):
        if self.worker is not None:
            return
        if not self.score_paths:
            QMessageBox.information(self, self.windowTitle(), tr("Ajoutez des enregistrements."))
            return
        sleep_l, wake_l = _checked(self.l_sleep), _checked(self.l_wake)
        active_l, aasm_l = _checked(self.l_active), _checked(self.l_aasm)
        if not sleep_l or not wake_l:
            QMessageBox.information(self, self.windowTitle(), tr("Choisissez au moins un état de sommeil et un état "
                                                                 "d'éveil."))
            self.tabs.setCurrentIndex(2)
            return
        prm = {"min_s": self.min_s.value(), "max_s": self.max_s.value(), "merge_s": self.merge_s.value(),
               "micro": self.micro.isChecked(), "sleep_before_s": self.before_s.value(),
               "micro_min_s": self.micro_min_s.value()}
        self.st.setValue("microarousal/params", json.dumps(prm))
        name = self.track_name.text().strip() or M.TRACK_NAME
        self.st.setValue("microarousal/track_name", name)
        jobs = []
        for p in self.score_paths:
            e = self.entries[p]
            tk = e.ref_track()
            if tk is None:
                self._say(f"{e.name} : " + tr("pas d'hypnogramme, ignoré"))
                continue
            n = int(e.rec.duration // M.STEP)
            codes = M.frame_states(tk, n)                 # lu ici : piste ouverte peut-être modifiée
            by = {s.label.strip().upper(): s.code for s in tk.states}
            sets = [[by[x.upper()] for x in lst if x.upper() in by] for lst in (sleep_l, wake_l, active_l, aasm_l)]
            names = {s.code: s.label for s in tk.states}
            jobs.append((p, J.ChannelMap(list(e.cmap.eeg), e.cmap.emg, list(e.cmap.acc)), codes, sets, names,
                         e.is_open, e.version))
        cache = self.cache

        def run(w):
            t0 = time.perf_counter()
            results = []
            for i, (p, cmap, codes, (sl, wk, ac, aasm), labels, is_open, version) in enumerate(jobs):
                base = os.path.basename(p)
                if not is_open and version < 3:
                    w.log.emit(f"{base} : " + tr("ancien format : convertir d'abord l'enregistrement (ouvrir puis "
                                                  "enregistrer au format PySleep)"))
                    continue
                if not sl or not wk:
                    w.log.emit(f"{base} : " + tr("états de sommeil / d'éveil absents de cet hypnogramme, ignoré"))
                    continue
                key = (p, cmap.key())
                if key not in cache:
                    from pysleep.io.exp import load_exp
                    rec = load_exp(p)
                    eeg, emg, acc = cmap.resolve(rec, need_emg=False)
                    w.log.emit(f"{tr('Mesures continues')} : {base} ({rec.duration / 3600:.1f} h)…")
                    cache[key] = M.frame_features(rec, (eeg, emg, acc), cancel=w.cancel,
                                                  progress=lambda f, i=i: w.progress.emit((i + f) / len(jobs)))
                F, fn = cache[key]
                n = min(len(F), len(codes))
                w.log.emit(f"{base} :")
                ev, info = M.detect(F[:n], fn, codes[:n], sl, wk, ac, min_s=prm["min_s"], max_s=prm["max_s"],
                                    merge_s=prm["merge_s"], micro=prm["micro"], motor_required=aasm,
                                    sleep_before_s=prm["sleep_before_s"], micro_min_s=prm["micro_min_s"],
                                    log=lambda m: w.log.emit("  " + m))
                st = M.summary(ev, info["context"], sl, labels=labels)
                for lab, v in st.items():
                    ma, mi = v["n"][M.MA], v["n"][M.MICRO]
                    w.log.emit(f"  {lab} ({v['hours']:.1f} h) : {tr('micro-éveils')} {ma} ({v['rate'][M.MA]:.1f}/h, "
                               f"{tr('dont avec mouvement')} {v['ma_motor']}, {tr('durée médiane')} "
                               f"{v['median_s']:.2f} s) | {tr('micromouvements')} {mi} ({v['rate'][M.MICRO]:.1f}/h)")
                if is_open:
                    results.append((p, ev))
                else:
                    from pysleep.io.exp import load_exp, new_event_track, save_tracks
                    from pysleep.scoring.tracks import State
                    rec = load_exp(p)
                    tr_ = new_event_track(rec, J.unique_track_name(rec, name), [State(*s) for s in M.TYPES])
                    M.add_events(tr_, ev)
                    save_tracks(rec)
                    w.log.emit(f"  -> {tr('piste')} « {tr_.name} » : {tr_.path}")
                if w.cancel.is_set():
                    raise InterruptedError
            w.log.emit(f"{tr('Terminé en')} {time.perf_counter() - t0:.0f} s.")
            return results

        self.report.clear()
        self.tabs.setCurrentWidget(self.report)
        self.worker = _Worker(run)
        self.worker.log.connect(self._say)
        self.worker.progress.connect(lambda f: self.prog.setValue(int(f * 1000)))
        self.worker.done.connect(lambda res: self._done(res, name))
        self.worker.failed.connect(self._failed)
        self.b_run.setEnabled(False)
        self.b_stop.setEnabled(True)
        self.prog.setValue(0)
        self.msg.setText(tr("Calcul en cours…"))
        self.worker.start()

    def _finish(self):
        self.worker = None
        self.b_run.setEnabled(True)
        self.b_stop.setEnabled(False)

    def _failed(self, txt):
        self._finish()
        self.msg.setText(tr("Erreur") + " : " + txt.splitlines()[0])
        self._say(txt)

    def _done(self, res, name):
        self._finish()
        if res is None:
            self.msg.setText(tr("Calcul arrêté."))
            return
        for p, ev in res:
            self._add_to_open(p, ev, name)
        self.prog.setValue(1000)
        self.msg.setText(tr("Terminé."))

    def _add_to_open(self, path, events, name):
        rec = self.ctx.rec
        if rec is None or os.path.normcase(os.path.abspath(rec.path)) != os.path.normcase(path):
            self._say(tr("L'enregistrement n'est plus ouvert : résultat non ajouté."))
            return
        from pysleep.scoring.tracks import State
        sc = self.ctx.scoring
        t = sc.new_track("Event", J.unique_track_name(rec, name), [State(*s) for s in M.TYPES])
        M.add_events(t, events)
        sc.changed.emit()
        self.ctx.tracksChanged.emit()
        self._say(tr("Pistes ajoutées à l'enregistrement ouvert") + f" : « {t.name} »")

    def showEvent(self, ev):
        super().showEvent(ev)
        fit_to_screen(self)

    def closeEvent(self, ev):
        if self.worker is not None:
            self.worker.cancel.set()
            self.worker.wait(5000)
        super().closeEvent(ev)
