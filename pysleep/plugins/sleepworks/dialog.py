"""Scorage ▸ Importer ▸ SleepWorks / NeuroWorks : hypnogrammes (_hypno.csv) et événements
(_events.txt) exportés par Natus, placés à leur heure dans l'enregistrement ouvert
(voir pysleep.io.sleepworks). Plusieurs scorages (un par jour : B1M1_D01, B1M1_D03…)
sont réunis dans les mêmes pistes ; les deux fichiers d'un scorage sont appariés par
leur préfixe."""
from __future__ import annotations

import os
from collections import Counter
from datetime import timedelta

from PySide6.QtCore import QDate, QSettings, Qt
from PySide6.QtWidgets import (QCheckBox, QDateEdit, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHeaderView, QLabel, QLineEdit, QMessageBox, QTableWidget, QTableWidgetItem,
                               QVBoxLayout)

from . import reader as S
from pysleep.gui.i18n import tr
from pysleep.gui.theme import css


class Session:
    """Un scorage : hypnogramme et / ou événements de même préfixe, et son jour."""

    def __init__(self, key):
        self.key, self.hypno, self.events, self.day, self.day_src = key, None, None, None, None


class SleepWorksDialog(QDialog):
    def __init__(self, scoring, sessions, parent=None):
        super().__init__(parent)
        self.scoring, self.rec = scoring, scoring.ctx.rec
        self.sessions = sessions
        self.setWindowTitle(tr("Importer un scorage SleepWorks / NeuroWorks"))
        hyp = [s for s in sessions if s.hypno is not None]
        evs = [s for s in sessions if s.events is not None]
        self.table = QTableWidget(len(sessions), 5)
        self.table.setHorizontalHeaderLabels([tr("Scorage"), tr("Hypnogramme"), tr("Événements"),
                                              tr("Date de la 1re heure"), tr("Recouvrement")])
        self.table.verticalHeader().hide()
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setStretchLastSection(True)
        self.dates = []
        for r, s in enumerate(sessions):
            self.table.setItem(r, 0, QTableWidgetItem(s.key))
            if s.hypno is not None:
                cnt = Counter(s.hypno.stages)
                it = QTableWidgetItem(f"{len(s.hypno.tod)} × {s.hypno.epoch:g} s")
                it.setToolTip(", ".join(f"{k} {n}" for k, n in cnt.most_common()))
            else:
                it = QTableWidgetItem("—")
            self.table.setItem(r, 1, it)
            if s.events is not None:
                nd = sum(1 for x in s.events.rows if x[1] > 0)
                it = QTableWidgetItem(f"{nd}")
                it.setToolTip(", ".join(f"{k} {n}" for k, n in
                                        Counter(x[3] for x in s.events.rows if x[1] > 0).most_common()))
            else:
                it = QTableWidgetItem("—")
            self.table.setItem(r, 2, it)
            de = QDateEdit(QDate(s.day.year, s.day.month, s.day.day))
            de.setCalendarPopup(True)
            de.setDisplayFormat("yyyy-MM-dd")
            de.setToolTip(tr("d'après « Date de création » du fichier d'événements") if s.day_src == "header" else
                          tr("pas de date dans le fichier : jour le plus proche du début de l'enregistrement"))
            de.dateChanged.connect(lambda _d, r=r: self._overlap(r))
            self.table.setCellWidget(r, 3, de)
            self.dates.append(de)
            self.table.setItem(r, 4, QTableWidgetItem(""))
        form = QFormLayout()
        self.h_name = QLineEdit("Hypnogram")
        self.h_name.setEnabled(bool(hyp))
        form.addRow(tr("Nom de la piste d'hypnogramme"), self.h_name)
        self.e_name = QLineEdit("Scored events")
        self.e_name.setEnabled(bool(evs))
        form.addRow(tr("Nom de la piste d'événements"), self.e_name)
        nn = sum(1 for s in evs for x in s.events.rows if x[1] <= 0)
        self.notes = QCheckBox(f"{tr('Notes sans durée (début, fin, analyseur…) en piste de marqueurs')} ({nn})")
        self.notes.setEnabled(nn > 0)
        form.addRow("", self.notes)
        self.total = QLabel()
        hint = QLabel(tr("Tous les scorages vont dans les mêmes pistes (un hypnogramme, une piste d'événements). "
                         "Heures murales placées à l'heure de l'enregistrement (passage de minuit suivi). "
                         "« ? » / « NE » = non scoré. Nouvelles pistes ; les fichiers SleepWorks ne sont pas "
                         "modifiés."))
        hint.setWordWrap(True)
        hint.setStyleSheet(css("color:#565f89;"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("Importer"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.total)
        lay.addLayout(form)
        lay.addWidget(hint)
        lay.addWidget(bb)
        for r in range(len(sessions)):
            self._overlap(r)
        self.resize(860, min(720, 330 + 32 * len(sessions)))

    def day(self, r):
        return self.dates[r].date().toPython()

    def _span(self, r):
        s = self.sessions[r]
        if s.hypno is not None:
            tods, extra = s.hypno.tod, s.hypno.epoch
        else:
            tods, extra = [x[0] for x in s.events.rows], 0.0
        ts = S.absolute_times(tods, self.day(r))
        return S._rel(self.rec, ts[0]), S._rel(self.rec, ts[-1] + timedelta(seconds=extra)), ts[0]

    def _ov(self, r):
        a, b, _t = self._span(r)
        return max(0.0, min(b, self.rec.duration) - max(a, 0.0)), b - a

    def _overlap(self, r):
        ov, span = self._ov(r)
        a, b, ta = self._span(r)
        if ov <= 0:
            it = QTableWidgetItem(f"{ta:%Y-%m-%d %H:%M} : {tr('aucun recouvrement (vérifiez la date)')}")
            it.setForeground(Qt.red)
        else:
            it = QTableWidgetItem(f"{ta:%Y-%m-%d %H:%M} : {ov / 3600:.1f} h ({100 * ov / max(span, 1e-9):.0f} %)")
        self.table.setItem(r, 4, it)
        n_ok = sum(1 for k in range(len(self.sessions)) if self._ov(k)[0] > 0) if len(self.dates) == len(
            self.sessions) else 0
        self.total.setText(f"{n_ok} / {len(self.sessions)} {tr('scorages dans l’enregistrement')}")

    def _ok(self):
        out = [s.key for r, s in enumerate(self.sessions) if self._ov(r)[0] <= 0]
        if out and QMessageBox.question(
                self, self.windowTitle(),
                f"{tr('Sans recouvrement avec l’enregistrement')} : {', '.join(out)}\n\n{tr('Importer quand même ?')}") \
                != QMessageBox.Yes:
            return
        hyp = [(s.hypno, self.day(r)) for r, s in enumerate(self.sessions) if s.hypno is not None]
        evs = [(s.events, self.day(r)) for r, s in enumerate(self.sessions) if s.events is not None]
        made, msg = [], []
        try:
            if hyp:
                t, n = S.import_hypnogram(self.rec, hyp, name=self.h_name.text().strip() or "Hypnogram")
                made.append(t)
                msg.append(f"{t.name} : {n / 3600:.1f} h {tr('scorées')}")
            if evs:
                ts, ne, nn = S.import_events(self.rec, evs, name=self.e_name.text().strip() or "Scored events",
                                             notes_name="Notes" if self.notes.isChecked() else None)
                made += ts
                msg.append(f"{ne} {tr('événement(s) importé(s)')}" + (f", {nn} notes" if nn else ""))
        except Exception as e:      # noqa: BLE001
            QMessageBox.critical(self, self.windowTitle(), str(e))
            return
        self.made = made
        if made:
            self.scoring.ctx.tracksChanged.emit()
            self.scoring.set_active(made[0])
        self.scoring.ctx.status.emit(" ; ".join(msg))
        self.accept()


def read_sessions(paths, rec_start, add_partners=True):
    """Fichiers choisis -> [Session] triés par jour (fichier voisin de même préfixe ajouté
    si `add_partners`) ; erreurs de lecture : [(fichier, message)]."""
    paths = list(dict.fromkeys(os.path.abspath(p) for p in paths))
    if add_partners:
        paths += [q for q in (S.partner(p) for p in paths) if q and os.path.abspath(q) not in paths]
    by, bad = {}, []
    for p in paths:
        s = by.setdefault(S.session_key(p), Session(S.session_key(p)))
        try:
            if S.is_hypno_file(p):
                s.hypno = S.read_hypno_csv(p)
            else:
                s.events = S.read_events_txt(p)
        except Exception as e:      # noqa: BLE001
            bad.append((os.path.basename(p), str(e)))
    out = []
    for s in by.values():
        if s.hypno is None and s.events is None:
            continue
        if s.hypno is not None and s.events is None:       # date : en-tête du fichier d'événements voisin
            q = S.partner(s.hypno.path)
            try:
                ev = S.read_events_txt(q) if q else None
            except Exception:       # noqa: BLE001
                ev = None
            s.day, s.day_src = S.default_day(s.hypno, ev, rec_start)
        else:
            s.day, s.day_src = S.default_day(s.hypno, s.events, rec_start)
        if s.day is None:
            bad.append((s.key, "date inconnue"))
            continue
        out.append(s)
    out.sort(key=lambda s: (s.day, s.key))
    return out, bad


def import_sleepworks_dialog(scoring, parent=None):
    """Un ou plusieurs scorages (Ctrl / Maj + clic) : hypnogrammes et / ou événements."""
    rec = scoring.ctx.rec
    if rec is None:
        return None
    st = QSettings("PySleep", "PySleep")
    d = st.value("sleepworks_dir", os.path.dirname(rec.path) if rec.path else "")
    title = tr("Importer un scorage SleepWorks / NeuroWorks")
    ps, _ = QFileDialog.getOpenFileNames(parent, title, d,
                                         tr("SleepWorks (*_hypno.csv *_events.txt *.csv *.txt);;Tous (*.*)"))
    if not ps:
        return None
    st.setValue("sleepworks_dir", os.path.dirname(ps[0]))
    partners = [q for q in (S.partner(p) for p in ps) if q and os.path.abspath(q) not in map(os.path.abspath, ps)]
    add = bool(partners) and QMessageBox.question(
        parent, title, f"{tr('Importer aussi les fichiers voisins de même préfixe')} ({len(partners)}) ?\n\n"
        + "\n".join(os.path.basename(q) for q in partners[:12]) + ("\n…" if len(partners) > 12 else "")) \
        == QMessageBox.Yes
    sessions, bad = read_sessions(ps, rec.start, add)
    if bad:
        QMessageBox.warning(parent, title, tr("Fichiers ignorés") + " :\n\n" + "\n".join(f"{a} : {b}" for a, b in bad))
    if not sessions:
        return None
    d = SleepWorksDialog(scoring, sessions, parent)
    return getattr(d, "made", None) if d.exec() else None
