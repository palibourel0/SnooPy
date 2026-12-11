"""Outils ▸ Scorage automatique : apprentissage sur des enregistrements scorés à la main,
puis scorage (résolution 1 s) d'autres animaux. Fenêtre non modale à onglets :

  * Apprentissage : enregistrements scorés, piste de référence, période apprise, états ;
    ou un modèle enregistré (.psmodel) ;
  * Animaux à scorer : fichiers et sortie (nouvelles pistes ou nouveau fichier _autoscored) ;
  * Voies : EEG (une ou plusieurs), EMG, accéléromètre X / Y / Z, PPG, par enregistrement ;
  * Règles : normalisation, éveil calme, lissage HMM, notch, pouls, rééchantillonnage (le reste est
    fixe : chaîne commune, snoopy/core/vigilance.py) ;
  * Rapport : déroulement, concordance (kappa) sur les heures scorées non apprises.

Les calculs tournent dans un fil séparé ; les données ne sont jamais modifiées : le
résultat est une NOUVELLE piste (ou un nouveau .exp à côté de l'original).
"""
from __future__ import annotations

import json
import os
import threading
import time

import numpy as np
from PySide6.QtCore import QSettings, Qt, QThread, QTime, Signal
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QProgressBar,
                               QPushButton, QRadioButton, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget,
                               QTimeEdit, QToolButton, QVBoxLayout, QWidget, QWidgetAction)

from . import job as J
from snoopy.core import vigilance as V
from snoopy.core.vigilance import NORM_TIP
from snoopy.gui.i18n import tr
from snoopy.gui.theme import css

PERIODS = (("times", "plages horaires choisies (chaque jour)"),
           ("first", "les N premières heures scorées"),
           ("all", "tout le scoré"))
OUTPUTS = (("tracks", "Nouvelles pistes dans l'enregistrement"),
           ("file", "Nouveau fichier <nom>_autoscored.exp"))


class _Entry:
    """Un enregistrement de la liste (apprentissage et / ou scorage)."""

    def __init__(self, path, rec, is_open=False):
        self.path, self.rec, self.is_open = os.path.abspath(path), rec, is_open
        self.cmap = J.ChannelMap.guess(rec)
        eps = J.epoch_tracks(rec)
        scored = [t for t in eps if np.any(np.asarray(t.values) != t.default)]
        self.ref = (scored or eps or [None])[0]
        self.ref = self.ref.name if self.ref is not None else ""

    @property
    def name(self):
        return os.path.relpath(self.path, os.path.dirname(os.path.dirname(self.path)))

    @property
    def channels(self):
        return list(dict.fromkeys(c.name for g in self.rec.groups for c in g.channels))

    def ref_track(self):
        return next((t for t in J.epoch_tracks(self.rec) if t.name == self.ref), None)

    @property
    def n_sec(self):
        return int(self.rec.duration // 1)

    @property
    def version(self):
        return self.rec.meta.get("version", 1)


class _Worker(QThread):
    log = Signal(str)
    progress = Signal(float)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn, self.cancel = fn, threading.Event()

    def run(self):
        try:
            self.done.emit(self.fn(self))
        except InterruptedError:
            self.done.emit(None)
        except Exception as e:      # noqa: BLE001
            import traceback
            self.failed.emit(f"{e}\n{traceback.format_exc()}")


def scrolled(page):
    """Onglet dans une zone qui défile : la fenêtre peut être plus petite que son contenu
    (petit écran, mise à l'échelle Windows) sans que ses bords sortent de l'écran."""
    from PySide6.QtWidgets import QFrame, QScrollArea
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    sa.setWidget(page)
    return sa


def fit_to_screen(win, margin=24):
    """Taille et position de la fenêtre ramenées dans la zone utile de son écran."""
    scr = win.screen() or (win.parentWidget().screen() if win.parentWidget() else None)
    if scr is None:
        return
    ag = scr.availableGeometry()
    w = min(win.width(), ag.width() - 2 * margin)
    h = min(win.height(), ag.height() - 2 * margin)
    win.resize(max(200, w), max(150, h))
    g = win.frameGeometry()
    x = max(ag.left() + margin // 2, min(g.left(), ag.right() - g.width() - margin // 2))
    y = max(ag.top() + margin // 2, min(g.top(), ag.bottom() - g.height() - margin // 2))
    win.move(x, y)


LEGACY_NAMES = {"Hypnogram AUTO", "Micro-éveils", "Micro-eveils", "MA"}


def saved_name(st, key, default):
    """Nom de piste mémorisé ; un ancien nom par défaut (français, abrégé) -> le nom actuel."""
    v = (st.value(key, default) or default).strip()
    return default if v in LEGACY_NAMES else v


def _checked(w):
    return [w.item(i).text() for i in range(w.count()) if w.item(i).checkState() == Qt.Checked]


class FilesChannelsMixin:
    """Liste d'enregistrements (.exp) et tableau des voies (EEG / EMG / accéléromètre),
    partagés par les outils de scorage automatique et de détection des micro-éveils.
    Attend : self.ctx, self.st, self.entries, self.train_paths, self.score_paths,
    self._refresh_all() ; le tableau des voies est self.t_ch. CHAN_PPG : colonne PPG (pouls)."""
    CHAN_PPG = False

    # ------------------------------------------------------------------ fichiers
    def _entry(self, path):
        path = os.path.abspath(path)
        if path in self.entries:
            return self.entries[path]
        rec = self.ctx.rec
        try:
            if rec is not None and rec.path and os.path.normcase(os.path.abspath(rec.path)) == os.path.normcase(path):
                e = _Entry(path, rec, is_open=True)
            else:
                from snoopy.io.exp import load_exp
                e = _Entry(path, load_exp(path))
        except Exception as ex:      # noqa: BLE001
            QMessageBox.warning(self, self.windowTitle(), f"{os.path.basename(path)} : {ex}")
            return None
        self.entries[path] = e
        return e

    def _ask_files(self, title):
        d = self.st.value("autoscore/last_dir", "") or (os.path.dirname(self.ctx.rec.path) if self.ctx.rec else "")
        paths, _ = QFileDialog.getOpenFileNames(self, title, d, "EXP (*.exp)")
        if paths:
            self.st.setValue("autoscore/last_dir", os.path.dirname(paths[0]))
        return paths

    def _ask_folder(self):
        d = QFileDialog.getExistingDirectory(self, tr("Dossier (sous-dossiers compris)"),
                                             self.st.value("autoscore/last_dir", "") or "")
        if not d:
            return []
        self.st.setValue("autoscore/last_dir", d)
        out = []
        for root, _dirs, files in os.walk(d):
            if os.path.basename(root).lower() in ("events", "deleted"):
                continue
            exps = [f for f in files if f.lower().endswith(".exp") and "_auto" not in f.lower()]
            # un ancien « .exp » converti à côté (<nom>_v2.exp ou autre .exp v3) : garder le converti
            if ".exp" in exps and len(exps) > 1:
                exps.remove(".exp")
            out += [os.path.join(root, f) for f in sorted(exps)]
        return out

    def _add(self, which, paths):
        lst = self.train_paths if which == "train" else self.score_paths
        for p in paths:
            e = self._entry(p)
            if e is not None and e.path not in lst:
                lst.append(e.path)
        self._refresh_all()

    def _remove(self, which, table):
        lst = self.train_paths if which == "train" else self.score_paths
        rows = sorted({i.row() for i in table.selectedIndexes()}, reverse=True)
        for r in rows:
            if 0 <= r < len(lst):
                lst.pop(r)
        self._refresh_all()

    def _file_buttons(self, which, table):
        h = QHBoxLayout()
        for lab, fn in ((tr("Ajouter des fichiers…"), lambda: self._add(which, self._ask_files(tr("Enregistrements")))),
                        (tr("Ajouter un dossier…"), lambda: self._add(which, self._ask_folder())),
                        (tr("Ajouter l'enregistrement ouvert"),
                         lambda: self.ctx.rec is not None and self._add(which, [self.ctx.rec.path])),
                        (tr("Retirer"), lambda: self._remove(which, table))):
            b = QPushButton(lab)
            b.clicked.connect(fn)
            h.addWidget(b)
        h.addStretch(1)
        return h

    # ------------------------------------------------------------------ onglet Voies
    def _tab_chans(self):
        w = QWidget()
        v = QVBoxLayout(w)
        lab = QLabel(tr("Voies utilisées pour chaque enregistrement (proposées d'après leur nom : eeg…, emg…, "
                        "accX/Y/Z…, ppg…). Chaque voie EEG garde ses propres mesures : un modèle demande le "
                        "même nombre de voies EEG, dans le même ordre. Sans accéléromètre (ou sans PPG) pour un "
                        "des enregistrements appris, le modèle ne s'en sert pas.") if self.CHAN_PPG else
                    tr("Voies utilisées pour chaque enregistrement (proposées d'après leur nom : eeg…, emg…, "
                       "accX/Y/Z…). Plusieurs voies EEG : leurs spectres sont moyennés. Sans accéléromètre "
                       "pour un des enregistrements appris, le modèle n'utilise pas l'accéléromètre."))
        lab.setWordWrap(True)
        v.addWidget(lab)
        heads = [tr("Fichier"), "EEG", "EMG", "Acc X", "Acc Y", "Acc Z"] + (["PPG"] if self.CHAN_PPG else [])
        self.t_ch = QTableWidget(0, len(heads))
        self.t_ch.setHorizontalHeaderLabels(heads)
        self.t_ch.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.t_ch.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.t_ch.verticalHeader().setVisible(False)
        v.addWidget(self.t_ch, 1)
        b = QPushButton(tr("Appliquer les voies de la ligne choisie aux autres fichiers (par nom)"))
        b.clicked.connect(self._copy_chans)
        h = QHBoxLayout()
        h.addWidget(b)
        h.addStretch(1)
        v.addLayout(h)
        return w

    def _all_paths(self):
        return list(dict.fromkeys(self.train_paths + self.score_paths))

    def _fill_chans(self):
        paths = self._all_paths()
        t = self.t_ch
        t.setRowCount(len(paths))
        for r, p in enumerate(paths):
            e = self.entries[p]
            it = QTableWidgetItem(e.name)
            it.setToolTip(e.path)
            it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            t.setItem(r, 0, it)
            t.setCellWidget(r, 1, self._eeg_button(e))
            for c, role in ((2, "emg"), (3, 0), (4, 1), (5, 2)) + (((6, "ppg"),) if self.CHAN_PPG else ()):
                cb = QComboBox()
                cb.addItem(tr("(aucune)") if c > 2 else "", "")
                for n in e.channels:
                    cb.addItem(n, n)
                cur = (e.cmap.emg if role == "emg" else e.cmap.ppg if role == "ppg" else
                       (e.cmap.acc[role] if len(e.cmap.acc) == 3 else ""))
                cb.setCurrentIndex(max(0, cb.findData(cur)))
                cb.currentIndexChanged.connect(lambda _i, e=e, role=role, cb=cb: (
                    self._set_role(e, role, cb.currentData()), self._chans_changed()))
                t.setCellWidget(r, c, cb)
        self._chans_changed()

    def _eeg_button(self, e):
        b = QToolButton()
        b.setPopupMode(QToolButton.InstantPopup)
        b.setText(", ".join(e.cmap.eeg) or tr("(aucune)"))
        b.setToolTip(b.text())
        m = QMenu(b)
        lst = QListWidget()
        for n in e.channels:
            it = QListWidgetItem(n)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if n in e.cmap.eeg else Qt.Unchecked)
            lst.addItem(it)
        lst.setMinimumWidth(200)
        lst.setMinimumHeight(min(12, max(3, lst.count())) * (lst.fontMetrics().height() + 6) + 6)

        def changed(_it, e=e, b=b, lst=lst):
            e.cmap.eeg = _checked(lst)
            b.setText(", ".join(e.cmap.eeg) or tr("(aucune)"))
            b.setToolTip(b.text())
        lst.itemChanged.connect(changed)
        wa = QWidgetAction(m)
        wa.setDefaultWidget(lst)
        m.addAction(wa)
        b.setMenu(m)
        return b

    @staticmethod
    def _set_role(e, role, name):
        if role == "emg":
            e.cmap.emg = name or ""
        elif role == "ppg":
            e.cmap.ppg = name or ""
        else:
            acc = list(e.cmap.acc) if len(e.cmap.acc) == 3 else ["", "", ""]
            acc[role] = name or ""
            e.cmap.acc = acc if any(acc) else []

    def _chans_changed(self):
        """Voies modifiées (les fenêtres peuvent en dépendre)."""

    def _copy_chans(self):
        r = self.t_ch.currentRow()
        paths = self._all_paths()
        if not 0 <= r < len(paths):
            QMessageBox.information(self, self.windowTitle(), tr("Choisissez d'abord une ligne."))
            return
        src = self.entries[paths[r]].cmap
        miss = []
        for p in paths:
            e = self.entries[p]
            names = set(e.channels)
            want = src.eeg + [src.emg] + list(src.acc) + [src.ppg]
            if all(n in names for n in want if n):
                e.cmap = src.copy()
            else:
                miss.append(e.name)
        self._fill_chans()
        if miss:
            QMessageBox.information(self, self.windowTitle(),
                                    tr("Voies absentes (non modifiés) :") + "\n" + "\n".join(miss))


class AutoScoreDialog(FilesChannelsMixin, QDialog):
    CHAN_PPG = True
    def __init__(self, ctx, parent=None, cache_dir=None):
        super().__init__(parent)
        self.ctx, self.mw = ctx, parent
        # copie du dernier modèle appris (retrouvée après fermeture de la fenêtre ou de SnooPy)
        self.last_path = os.path.join(cache_dir or J.default_cache_dir(), J.LAST_MODEL)
        self.setWindowTitle(tr("Scorage automatique"))
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.resize(980, 680)
        self.st = QSettings("SnooPy", "SnooPy")
        self.entries: dict[str, _Entry] = {}
        self.train_paths: list[str] = []
        self.score_paths: list[str] = []
        self.cache: dict = {}                     # descripteurs déjà calculés
        self.model = None
        self.worker = None
        try:
            saved = json.loads(self.st.value("autoscore/rules", "{}") or "{}")
        except (TypeError, ValueError):
            saved = {}
        if saved.pop("_version", None) != J.MODEL_VERSION:   # réglages d'une version précédente : nouveaux défauts
            for k in ("qw", "norm"):
                saved.pop(k, None)
        self.rules = {**J.DEFAULT_RULES, **saved}

        self.tabs = QTabWidget()
        self.tabs.addTab(scrolled(self._tab_train()), tr("Apprentissage"))
        self.tabs.addTab(scrolled(self._tab_score()), tr("Animaux à scorer"))
        self.tabs.addTab(scrolled(self._tab_chans()), tr("Voies"))
        self.tabs.addTab(scrolled(self._tab_rules()), tr("Règles"))
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.tabs.addTab(self.report, tr("Rapport"))

        self.prog = QProgressBar()
        self.prog.setRange(0, 1000)
        self.msg = QLabel("")
        self.b_train = QPushButton(tr("Apprendre"))
        self.b_score = QPushButton(tr("Scorer"))
        self.b_stop = QPushButton(tr("Arrêter"))
        self.b_stop.setEnabled(False)
        b_close = QPushButton(tr("Fermer"))
        self.b_train.clicked.connect(lambda: self._start(score=False))
        self.b_score.clicked.connect(lambda: self._start(score=True))
        self.b_stop.clicked.connect(lambda: self.worker is not None and self.worker.cancel.set())
        b_close.clicked.connect(self.close)
        bar = QHBoxLayout()
        bar.addWidget(self.prog, 1)
        for b in (self.b_train, self.b_score, self.b_stop, b_close):
            bar.addWidget(b)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs, 1)
        lay.addWidget(self.msg)
        lay.addLayout(bar)

        rec = ctx.rec
        if rec is not None and rec.path and rec.path.lower().endswith(".exp"):
            e = self._entry(rec.path)
            if e is not None:
                (self.train_paths if e.ref_track() is not None and e.ref else self.score_paths).append(e.path)
        self._refresh_all()

    # ------------------------------------------------------------------ onglet Apprentissage
    def _tab_train(self):
        w = QWidget()
        v = QVBoxLayout(w)
        src = QHBoxLayout()
        self.r_new = QRadioButton(tr("Apprendre un modèle sur des enregistrements scorés"))
        self.r_load = QRadioButton(tr("Utiliser un modèle enregistré"))
        self.r_new.setChecked(True)
        g = QButtonGroup(w)
        g.addButton(self.r_new)
        g.addButton(self.r_load)
        self.b_load = QPushButton(tr("Charger un modèle…"))
        self.b_last = QPushButton(tr("Dernier modèle appris"))
        self.b_last.clicked.connect(lambda: self._load_model(self.last_path))
        self.b_save = QPushButton(tr("Enregistrer le modèle…"))
        self.b_save.setEnabled(False)
        self.b_load.clicked.connect(lambda: self._load_model())
        self.b_save.clicked.connect(self._save_model)
        self.r_new.toggled.connect(self._mode_changed)
        src.addWidget(self.r_new)
        src.addWidget(self.r_load)
        src.addStretch(1)
        src.addWidget(self.b_last)
        src.addWidget(self.b_load)
        src.addWidget(self.b_save)
        v.addLayout(src)
        self.model_lab = QLabel(tr("Aucun modèle."))
        v.addWidget(self.model_lab)
        self._update_last()

        self.train_box = QGroupBox(tr("Enregistrements scorés à la main"))
        tv = QVBoxLayout(self.train_box)
        self.t_train = QTableWidget(0, 3)
        self.t_train.setHorizontalHeaderLabels([tr("Fichier"), tr("Piste de référence"), tr("Scoré")])
        self.t_train.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.t_train.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.t_train.verticalHeader().setVisible(False)
        tv.addWidget(self.t_train, 1)
        tv.addLayout(self._file_buttons("train", self.t_train))
        f = QFormLayout()
        ph = QHBoxLayout()
        self.period = QComboBox()
        for k, lab in PERIODS:
            self.period.addItem(tr(lab), k)
        per = self.st.value("autoscore/period", "times")
        self.period.setCurrentIndex(max(0, self.period.findData("times" if per == "phases" else per)))
        self.hours = QDoubleSpinBox()
        self.hours.setRange(0.5, 48)
        self.hours.setDecimals(1)
        self.hours.setSuffix(" h")
        self.hours.setValue(float(self.st.value("autoscore/hours", 2.0)))
        self.hours_lab = QLabel("N =")
        ph.addWidget(self.period, 1)
        ph.addWidget(self.hours_lab)
        ph.addWidget(self.hours)
        f.addRow(tr("Période apprise"), ph)
        # jours appris (N-ième jour de l'enregistrement, pas une date) : vide = tous
        self.days = QLineEdit(str(self.st.value("autoscore/days", "") or ""))
        self.days.setPlaceholderText(tr("tous (ex. 2 ou 1, 3-4)"))
        self.days.setMaximumWidth(320)
        self.days.setToolTip(tr("Jours de l'enregistrement appris : jour 1 = date du début de l'enregistrement, "
                                "jour 2 = le lendemain… (jours du calendrier, heure de l'enregistrement). "
                                "Une plage horaire compte pour le jour où elle commence (22:00 à 02:00 du "
                                "jour 2 va jusqu'à 02:00 du jour 3). Vide : tous les jours. Les autres jours "
                                "scorés servent à mesurer la concordance (kappa)."))
        f.addRow(tr("Jours appris"), self.days)
        # plages horaires apprises (heure de l'enregistrement), autant qu'on veut, chaque jour
        self.times = QTableWidget(0, 2)
        self.times.setHorizontalHeaderLabels([tr("de"), tr("à")])
        self.times.verticalHeader().setVisible(False)
        self.times.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.times.setMaximumWidth(320)
        self.times.setToolTip(tr("Heures de l'enregistrement ; une plage peut passer minuit (ex. 22:00 à 02:00). "
                                 "Chaque plage est prise chaque jour de l'enregistrement."))
        try:
            saved = J.parse_times(self.st.value("autoscore/times", J.DEFAULT_TIMES) or J.DEFAULT_TIMES)
        except ValueError:
            saved = J.parse_times(J.DEFAULT_TIMES)
        for a, b in saved:
            self._add_time_row(a, b)
        tb = QVBoxLayout()
        self.b_time_add, self.b_time_del = QPushButton("+"), QPushButton("−")
        self.b_time_add.setToolTip(tr("Ajouter une plage"))
        self.b_time_del.setToolTip(tr("Retirer la plage choisie"))
        self.b_time_add.clicked.connect(lambda: self._add_time_row("12:00", "14:00"))
        self.b_time_del.clicked.connect(self._del_time_row)
        tb.addWidget(self.b_time_add)
        tb.addWidget(self.b_time_del)
        tb.addStretch(1)
        th = QHBoxLayout()
        th.addWidget(self.times)
        th.addLayout(tb)
        th.addStretch(1)
        f.addRow(tr("Plages horaires"), th)

        def _period_state(*_):
            per = self.period.currentData()
            self.hours.setEnabled(per == "first")
            self.hours_lab.setEnabled(per == "first")
            for w_ in (self.times, self.b_time_add, self.b_time_del):
                w_.setEnabled(per == "times")
        self.period.currentIndexChanged.connect(_period_state)
        _period_state()
        hint = QLabel(tr("Plages horaires : heures de l'enregistrement apprises, chaque jour (toute espèce). Les "
                         "heures scorées non apprises servent à mesurer la concordance (kappa)."))
        hint.setWordWrap(True)
        f.addRow("", hint)
        self.cls_list = QListWidget()
        f.addRow(tr("États appris"), self.cls_list)
        tv.addLayout(f)
        v.addWidget(self.train_box, 1)
        return w

    def _mode_changed(self):
        new = self.r_new.isChecked()
        self.train_box.setEnabled(new)
        self.b_train.setEnabled(new)
        for wdg in (self.norm, self.qw, self.notch, self.pulse_min, self.pulse_max, self.resample,
                    self.resample_hz):                              # fixés par le modèle chargé
            wdg.setEnabled(new)
        self.resample_hz.setEnabled(new and self.resample.isChecked())
        if hasattr(self, "rules_hint"):
            self._activity_enabled()

    def _fill_train(self):
        t = self.t_train
        t.setRowCount(len(self.train_paths))
        for r, p in enumerate(self.train_paths):
            e = self.entries[p]
            it = QTableWidgetItem(e.name + ("  ★" if e.is_open else ""))
            it.setToolTip(e.path)
            it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            t.setItem(r, 0, it)
            cb = QComboBox()
            for tk in J.epoch_tracks(e.rec):
                cb.addItem(tk.name)
            cb.setCurrentText(e.ref)
            cb.currentTextChanged.connect(lambda txt, e=e: (setattr(e, "ref", txt), self._fill_states(),
                                                            self._fill_scored(e)))
            t.setCellWidget(r, 1, cb)
            self._fill_scored(e, r)

    def _fill_scored(self, e, row=None):
        row = self.train_paths.index(e.path) if row is None else row
        tk = e.ref_track()
        txt = "—"
        if tk is not None:
            y = np.asarray(tk.values)
            txt = f"{np.count_nonzero(y != tk.default) / tk.rate / 3600:.1f} h"
        it = QTableWidgetItem(txt)
        it.setFlags(it.flags() & ~Qt.ItemIsEditable)
        self.t_train.setItem(row, 2, it)

    def _labels(self):
        labs = []
        for p in self.train_paths:
            tk = self.entries[p].ref_track()
            if tk is not None:
                labs += [s.label.strip() for s in J.track_states(tk)]
        return list(dict.fromkeys(labs))

    def _fill_states(self):
        if self.model is not None and self.r_load.isChecked():
            labs, keep = self.model.classes, set(self.model.classes)
        else:
            labs = self._labels()
            seen = getattr(self, "_seen", set())
            # états déjà vus : choix de l'utilisateur gardé ; nouveaux états : cochés
            keep = {lab for lab in labs if (lab in _checked(self.cls_list)) or lab not in seen}
            self._seen = seen | set(labs)
        for w, items, chk in ((self.cls_list, labs, keep),):
            w.clear()
            for lab in items:
                it = QListWidgetItem(lab)
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked if lab in chk else Qt.Unchecked)
                w.addItem(it)
            w.setMaximumHeight(max(60, min(6, max(3, len(items))) * (w.fontMetrics().height() + 6) + 6))

    # ------------------------------------------------------------------ onglet Animaux à scorer
    def _tab_score(self):
        w = QWidget()
        v = QVBoxLayout(w)
        self.t_score = QTableWidget(0, 2)
        self.t_score.setHorizontalHeaderLabels([tr("Fichier"), tr("Format")])
        self.t_score.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.t_score.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.t_score.verticalHeader().setVisible(False)
        v.addWidget(self.t_score, 1)
        v.addLayout(self._file_buttons("score", self.t_score))
        f = QFormLayout()
        self.out = QComboBox()
        for k, lab in OUTPUTS:
            self.out.addItem(tr(lab), k)
        self.out.setCurrentIndex(max(0, self.out.findData(self.st.value("autoscore/output", "tracks"))))
        f.addRow(tr("Résultat"), self.out)
        self.track_name = QLineEdit(saved_name(self.st, "autoscore/track_name", J.TRACK_NAME))
        f.addRow(tr("Nom de la piste"), self.track_name)
        self.conf = QCheckBox(tr("Hypnodensité (probabilité de chaque état, seconde par seconde)"))
        self.conf.setChecked(self.st.value("autoscore/density", True, type=bool))
        f.addRow("", self.conf)
        self.copy_ref = QCheckBox(tr("Nouveau fichier : y copier la piste de référence (comparaison)"))
        self.copy_ref.setChecked(self.st.value("autoscore/copy_ref", True, type=bool))
        f.addRow("", self.copy_ref)
        hint = QLabel(tr("Ancien format (.exp v1) : résultat dans un nouveau fichier _autoscored.exp. "
                         "Les fichiers de données ne sont jamais modifiés."))
        hint.setWordWrap(True)
        f.addRow("", hint)
        v.addLayout(f)
        return w

    def _fill_score(self):
        t = self.t_score
        t.setRowCount(len(self.score_paths))
        for r, p in enumerate(self.score_paths):
            e = self.entries[p]
            for c, txt in enumerate((e.name + ("  ★" if e.is_open else ""), f"exp v{e.version}")):
                it = QTableWidgetItem(txt)
                it.setToolTip(e.path)
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                t.setItem(r, c, it)

    # ------------------------------------------------------------------ onglet Règles
    def _tab_rules(self):
        w = QWidget()
        outer = QVBoxLayout(w)
        f = QFormLayout()
        outer.addLayout(f)
        outer.addStretch(1)                     # le texte d'aide ne s'étire pas en hauteur
        r = self.rules
        note = QLabel(tr("Mesures, fenêtre (2 s), pas (1 s), filtres (EEG passe-haut 0,3 Hz, EMG passe-haut "
                         "10 Hz), contexte (±5 s, ±30 s) et forêt aléatoire (400 arbres) : fixes, communs au "
                         "scorage non supervisé (manuel § 10.4)."))
        note.setWordWrap(True)
        note.setStyleSheet(css("color:#7f88b5;"))
        f.addRow(note)
        self.norm = QComboBox()
        for k, lab in (("inactive", "Phases d'inactivité (automatique)"),
                       ("inactive_daily", "Phases d'inactivité, par 24 h"), ("activity", "Piste d'activité"),
                       ("all", "Tout l'enregistrement")):
            self.norm.addItem(tr(lab), k)
        self.norm.setCurrentIndex(max(0, self.norm.findData(r.get("norm", "inactive"))))
        self.norm.setToolTip(tr(NORM_TIP) + " " + tr("Fixé à l'apprentissage du modèle."))
        f.addRow(tr("Normalisation"), self.norm)
        self.act_smooth = QDoubleSpinBox()
        self.act_smooth.setRange(0.0, 300.0)
        self.act_smooth.setDecimals(1)
        self.act_smooth.setSuffix(" s")
        self.act_smooth.setValue(float(r.get("activity_smooth_s", J.DEFAULT_RULES["activity_smooth_s"])))
        self.act_smooth.setToolTip(tr("Lissage de la piste d'activité pour la normalisation : une seconde est "
                                      "inactive s'il n'y a aucun mouvement à moins de cette durée."))
        f.addRow("    " + tr("Lissage de l'activité"), self.act_smooth)
        self.qw = QComboBox()
        for k, lab in (("split", "Appris, puis AW / QW selon le mouvement"), ("learnt", "Appris (sans le mouvement)"),
                       ("activity", "Éveil appris en bloc, puis AW / QW selon le mouvement"),
                       ("wake", "Un seul éveil (AW et QW fusionnés, sans séparation)")):
            self.qw.addItem(tr(lab), k)
        self.qw.setCurrentIndex(max(0, self.qw.findData(J.qw_of(r))))
        self.qw.setToolTip(tr("Comment l'éveil calme (QW) est séparé de l'éveil actif (AW). « Appris, puis AW / QW selon le mouvement » (défaut) : les 4 états (AW, QW, SWS, PS) sont appris sur le scorage de référence ; ensuite, chaque seconde prédite éveil (AW ou QW) devient AW si l'animal bouge pendant toute cette seconde (VeDBA > 0,05 g pendant la seconde entière), QW sinon ; SWS et PS ne changent pas. « Appris (sans le mouvement) » : les 4 états appris, rien d'autre. « Éveil appris en bloc, puis AW / QW selon le mouvement » : AW et QW appris comme un seul état « éveil », puis la même règle. « Un seul éveil (AW et QW fusionnés, sans séparation) » : le QW du scorage de référence est compté comme AW, le résultat n'a qu'un éveil. À la seconde, sans époque ; la comparaison au scorage manuel se fait sur ses époques. Sans état d'éveil calme (un seul éveil scoré, ou noms non reconnus), l'éveil n'est jamais séparé. Fixé à l'apprentissage du modèle."))
        f.addRow(tr("Éveil calme (QW)"), self.qw)
        self.act_src = QComboBox()
        self.act_src.addItem(tr("Calculé : VeDBA > 0,05 g, ≥ 1 s"), "compute")
        self.act_src.addItem(tr("Piste de l'enregistrement :"), "track")
        self.act_src.setCurrentIndex(max(0, self.act_src.findData(r.get("activity_source", J.DEFAULT_RULES["activity_source"]))))
        self.act_src.setToolTip(tr("D'où vient le mouvement (éveil calme selon le mouvement, normalisation « Piste d'activité ») : calculé sur l'accéléromètre de chaque enregistrement avec les réglages par défaut de Outils ▸ Détection de l'activité (VeDBA > 0,05 g, mouvements d'au moins 1 s), sans rien préparer ; ou lu dans la piste d'événements nommée de chaque enregistrement (créée avec Outils ▸ Détection de l'activité, vos réglages)."))
        self.act_track = QLineEdit(str(r.get("activity_track", J.DEFAULT_RULES["activity_track"])))
        self.act_track.setToolTip(tr("Nom de la piste d'événements de mouvement de chaque enregistrement "
                                     "(Outils ▸ Détection de l'activité)."))
        ah = QHBoxLayout()
        ah.addWidget(self.act_src)
        ah.addWidget(self.act_track, 1)
        f.addRow("    " + tr("Mouvement"), ah)
        self.act_src.currentIndexChanged.connect(self._activity_enabled)
        self.norm.currentIndexChanged.connect(self._activity_enabled)
        self.qw.currentIndexChanged.connect(self._activity_enabled)
        self._activity_enabled()
        self.strength = QDoubleSpinBox()
        self.strength.setRange(0.0, 1.0)
        self.strength.setSingleStep(0.05)
        self.strength.setDecimals(2)
        self.strength.setValue(float(r["strength"]))
        self.strength.setToolTip(tr("Chaque seconde est d'abord jugée par la forêt aléatoire avec son contexte (moyennes glissantes de ses mesures sur ±5 s et ±30 s, fixe). Puis la continuité temporelle (HMM) choisit la suite d'états la plus probable, avec les transitions comptées sur le scorage de référence : 0 = chaque seconde indépendante ; 0,1 (défaut) = léger : un changement d'état demande environ 2 fois plus de probabilité au nouvel état ; 1 = fort : épisodes brefs effacés. Aucune transition n'est interdite."))
        sh = QHBoxLayout()
        sh.addWidget(self.strength)
        ctx_lab = QLabel(tr("HMM : 0 = aucun lissage, 0,1 = léger (défaut), 1 = fort ; contexte de chaque seconde : ±5 s et ±30 s (fixe)"))
        ctx_lab.setStyleSheet(css("color:#7f88b5;"))
        ctx_lab.setWordWrap(True)
        ctx_lab.setToolTip(self.strength.toolTip())
        sh.addWidget(ctx_lab, 1)
        f.addRow(tr("Lissage temporel"), sh)
        self.notch = QComboBox()
        for v in V.NOTCH_CHOICES:
            self.notch.addItem(tr("aucun") if not v else f"{v} Hz", v)
        self.notch.setToolTip(tr("Filtre du secteur sur l'EEG (en plus du passe-haut 0,3 Hz, toujours appliqué). "
                                 "Fixé à l'apprentissage du modèle."))
        f.addRow(tr("Notch EEG"), self.notch)
        self.pulse_min = QDoubleSpinBox(minimum=5.0, maximum=2000.0, decimals=0)
        self.pulse_max = QDoubleSpinBox(minimum=5.0, maximum=2000.0, decimals=0)
        self.pulse_min.setToolTip(tr("Pouls le plus lent attendu (battements par minute) ; voie PPG seulement"))
        self.pulse_max.setToolTip(tr("Pouls le plus rapide attendu (battements par minute) ; voie PPG seulement"))
        ph = QHBoxLayout()
        ph.addWidget(self.pulse_min)
        ph.addWidget(QLabel("–"))
        ph.addWidget(self.pulse_max)
        f.addRow(tr("Pouls attendu (bpm)"), ph)
        self.resample = QCheckBox(tr("Rééchantillonner toutes les voies (plus rapide, perd les hautes fréquences)"))
        self.resample_hz = QDoubleSpinBox(minimum=32.0, maximum=20000.0, decimals=0, suffix=" Hz", value=256.0)
        self.resample.toggled.connect(self.resample_hz.setEnabled)
        f.addRow(self.resample)
        f.addRow(tr("Fréquence commune"), self.resample_hz)
        self._set_signal_rules(r)
        b = QPushButton(tr("Valeurs par défaut"))
        b.clicked.connect(self._default_rules)
        f.addRow("", b)
        self.rules_hint = QLabel()
        self.rules_hint.setWordWrap(True)
        self.rules_hint.setStyleSheet(css("color:#7f88b5;"))
        f.addRow("", self.rules_hint)
        self._activity_enabled()
        return w

    def _default_rules(self):
        d = J.DEFAULT_RULES
        self.strength.setValue(d["strength"])
        self._set_signal_rules(d)
        self.norm.setCurrentIndex(max(0, self.norm.findData(d["norm"])))
        self.qw.setCurrentIndex(max(0, self.qw.findData(d["qw"])))
        self._set_activity_rules(d)

    def _set_signal_rules(self, r):
        d = J.DEFAULT_RULES
        self.notch.setCurrentIndex(max(0, self.notch.findData(int(r.get("notch", d["notch"]) or 0))))
        pmin, pmax = r.get("pulse", d["pulse"])
        self.pulse_min.setValue(float(pmin))
        self.pulse_max.setValue(float(pmax))
        rs = r.get("resample", d["resample"])
        self.resample.setChecked(bool(rs))
        if rs:
            self.resample_hz.setValue(float(rs))
        self.resample_hz.setEnabled(bool(rs))

    def _set_activity_rules(self, r):
        d = J.DEFAULT_RULES
        self.act_src.setCurrentIndex(max(0, self.act_src.findData(r.get("activity_source", d["activity_source"]))))
        self.act_track.setText(str(r.get("activity_track", d["activity_track"])))
        self.act_smooth.setValue(float(r.get("activity_smooth_s", d["activity_smooth_s"])))

    def _activity_enabled(self, *_):
        """Champs sans effet avec les choix actuels, ou fixés par le modèle chargé : désactivés
        (grisés), et la raison est écrite sous les règles."""
        a, q = self.norm.currentData() == "activity", self.qw.currentData() in J.SPLIT_MODES
        new = self.r_new.isChecked() if hasattr(self, "r_new") else True
        ppg = self._has_ppg()
        self.act_src.setEnabled(a or q)
        self.act_track.setEnabled((a or q) and self.act_src.currentData() == "track")
        self.act_smooth.setEnabled(a and new)
        for wdg in (getattr(self, "pulse_min", None), getattr(self, "pulse_max", None)):
            if wdg is not None:
                wdg.setEnabled(new and ppg)
        why = []
        if not new:
            why.append(tr("Modèle chargé : normalisation, éveil calme, lissage de l'activité, notch, pouls et "
                          "rééchantillonnage sont ceux de son apprentissage (pour les changer : entraîner un "
                          "nouveau modèle)."))
        if not (a or q):
            why.append(tr("Mouvement et lissage : seulement avec la normalisation « Piste d'activité » ou "
                          "un éveil calme selon le mouvement."))
        elif not a:
            why.append(tr("Lissage de l'activité : seulement avec la normalisation « Piste d'activité »."))
        if new and not ppg:
            why.append(tr("Pouls attendu : seulement si une voie PPG est choisie pour chaque enregistrement appris."))
        if hasattr(self, "rules_hint"):
            self.rules_hint.setText("\n".join("• " + w for w in why))

    def _has_ppg(self):
        """Voie PPG choisie pour chaque enregistrement appris (sinon le modèle ne s'en sert pas)."""
        paths = getattr(self, "train_paths", [])
        return bool(paths) and all(self.entries[p].cmap.has_ppg for p in paths if p in self.entries)

    def _chans_changed(self):
        if hasattr(self, "rules_hint"):
            self._activity_enabled()

    def _classes(self):
        if self.r_load.isChecked() and self.model is not None:
            return list(self.model.classes)
        return _checked(self.cls_list)

    def _read_rules(self):
        pmin = self.pulse_min.value()
        r = {"n_trees": J.DEFAULT_RULES["n_trees"], "strength": self.strength.value(),
             "norm": self.norm.currentData(), "qw": self.qw.currentData(),
             "activity_source": self.act_src.currentData(),
             "activity_track": self.act_track.text().strip() or J.DEFAULT_RULES["activity_track"],
             "activity_smooth_s": self.act_smooth.value(), "pulse": [pmin, max(self.pulse_max.value(), pmin + 1)],
             "notch": int(self.notch.currentData() or 0),
             "resample": self.resample_hz.value() if self.resample.isChecked() else None}
        self.rules = r
        self.st.setValue("autoscore/rules", json.dumps({**r, "_version": J.MODEL_VERSION}))
        return r

    # ------------------------------------------------------------------ rafraîchissement
    def _refresh_all(self):
        self._fill_train()
        self._fill_states()
        self._fill_score()
        self._fill_chans()
        self._mode_changed()

    # ------------------------------------------------------------------ modèle
    def _describe_model(self):
        m = self.model
        if m is None:
            self.model_lab.setText(tr("Aucun modèle."))
            return
        i = m.info
        txt = (f"{tr('Modèle')} : {', '.join(m.classes)} | {tr('appris sur')} {i.get('hours', 0):.1f} h, "
               f"{i.get('n_files', 0)} {tr('enregistrement(s)')} | {tr('accéléromètre')} : "
               f"{tr('oui') if m.has_acc else tr('non')} | PPG : {tr('oui') if getattr(m, 'has_ppg', False) else tr('non')}"
               f" | EEG : {sum(1 for n in m.names if n.endswith(' 0.5Hz'))}")
        if J.norm_of(m.rules) == "activity":
            txt += f" | {tr('normalisation')} : {m.rules.get('activity_track', 'Activity')} " \
                   f"({tr('lissage')} {float(m.rules.get('activity_smooth_s', 10)):g} s)"
        if J.qw_of(m.rules) == "activity":
            txt += f" | QW : {tr("Éveil appris en bloc, puis AW / QW selon le mouvement")}"
        elif J.qw_of(m.rules) == "wake":
            txt += f" | QW : {tr("Un seul éveil (AW et QW fusionnés, sans séparation)")}"
        elif J.qw_of(m.rules) == "split":
            txt += f" | QW : {tr("Appris, puis AW / QW selon le mouvement")}"
        if i.get("kappa") is not None:
            txt += f" | kappa {i['kappa']:.3f}"
        if i.get("last"):
            txt += f"\n{tr('Dernier modèle appris')} ({i['last']}) : {tr('enregistrez-le pour le garder')}"
        elif i.get("path"):
            txt += f"\n{i['path']}"
        self.model_lab.setText(txt)
        self.b_save.setEnabled(True)

    def _update_last(self):
        """Bouton « Dernier modèle appris » : actif s'il y a une copie, date en info-bulle."""
        when = J.last_model_time(self.last_path)
        self.b_last.setEnabled(when is not None)
        self.b_last.setToolTip(f"{tr('Modèle du dernier apprentissage, gardé automatiquement')} ({when})" if when
                               else tr("Aucun apprentissage encore : le modèle de chaque apprentissage est "
                                       "gardé ici automatiquement"))

    def _load_model(self, p=None):
        last = p is not None
        if not last:
            d = self.st.value("autoscore/model_dir", "") or ""
            p, _ = QFileDialog.getOpenFileName(self, tr("Charger un modèle"), d, f"SnooPy model (*{J.MODEL_EXT})")
            if not p:
                return
        try:
            m = J.Model.load(p)
        except Exception as ex:      # noqa: BLE001
            QMessageBox.warning(self, self.windowTitle(), f"{tr('Modèle illisible')} : {ex}")
            return
        if last:
            m.info["path"], m.info["last"] = "", J.last_model_time(p)
        else:
            self.st.setValue("autoscore/model_dir", os.path.dirname(p))
            m.info["path"] = p
            m.info.pop("last", None)
        self.model = m
        r = m.rules
        self.strength.setValue(r["strength"])
        self._set_signal_rules(r)
        self.norm.setCurrentIndex(max(0, self.norm.findData(J.norm_of(r))))
        self.qw.setCurrentIndex(max(0, self.qw.findData(J.qw_of(r))))
        self._set_activity_rules(r)
        self.r_load.setChecked(True)
        self.rules.update(r)
        self._fill_states()
        self._describe_model()

    def _save_model(self):
        if self.model is None:
            return
        d = self.st.value("autoscore/model_dir", "") or ""
        p, _ = QFileDialog.getSaveFileName(self, tr("Enregistrer le modèle"), os.path.join(d, "automatic-scoring-model" + J.MODEL_EXT),
                                           f"SnooPy model (*{J.MODEL_EXT})")
        if not p:
            return
        if not p.lower().endswith(J.MODEL_EXT):
            p += J.MODEL_EXT
        mr = self.model.rules
        self.model.rules = self._read_rules() | {k: mr.get(k, J.DEFAULT_RULES[k]) for k in J.FIXED_RULES} | {
            "norm": J.norm_of(mr), "qw": J.qw_of(mr)}
        self.model.info.pop("last", None)
        self.model.save(p)
        self.st.setValue("autoscore/model_dir", os.path.dirname(p))
        self.model.info["path"] = p
        self._describe_model()

    # ------------------------------------------------------------------ calcul
    def _say(self, txt):
        self.report.appendPlainText(txt)

    def _start(self, score):
        if self.worker is not None:
            return
        rules = self._read_rules()
        for k, v in (("period", self.period.currentData()), ("hours", self.hours.value()),
                     ("times", ", ".join(f"{a}-{b}" for a, b in self._times_list())),
                     ("days", self.days.text().strip()),
                     ("output", self.out.currentData()), ("track_name", self.track_name.text()),
                     ("density", self.conf.isChecked()), ("copy_ref", self.copy_ref.isChecked())):
            self.st.setValue(f"autoscore/{k}", v)
        train = self.r_new.isChecked() and (not score or self.model is None or self._train_dirty())
        if not train and self.model is None:
            QMessageBox.information(self, self.windowTitle(), tr("Chargez d'abord un modèle."))
            return
        spec = None
        if train:
            self.report.clear()
            spec = self._train_spec(rules)
            if spec is None:
                return
        jobs = []
        if score:
            if not self.score_paths:
                QMessageBox.information(self, self.windowTitle(), tr("Ajoutez des enregistrements à scorer."))
                self.tabs.setCurrentIndex(1)
                return
            eff = rules if train else (dict(self.model.rules) | {k: v for k, v in rules.items() if k not in J.FIXED_RULES})
            for p in self.score_paths:
                e = self.entries[p]
                act = self._activity_ref(e, eff)
                if act is False:
                    return
                jobs.append((p, e.cmap.copy(), e.is_open,
                             e.ref if self.copy_ref.isChecked() else None, act))
        out = dict(mode=self.out.currentData(), name=self.track_name.text().strip() or J.TRACK_NAME,
                   density=self.conf.isChecked())
        model = self.model
        cache = self.cache

        def run(w):
            t0 = time.perf_counter()
            m = model
            if spec is not None:
                m = self._train(w, spec, rules, cache)
                if m is not None:                 # copie gardée : retrouvée même sans « Enregistrer »
                    try:
                        J.save_last_model(m, self.last_path)
                        w.log.emit(tr("Modèle gardé : bouton « Dernier modèle appris » (pensez à l'enregistrer)."))
                    except OSError as ex:
                        w.log.emit(f"{tr('Copie du modèle impossible')} : {ex}")
            if m is not None and not train:
                m.rules.update({k: v for k, v in rules.items() if k not in J.FIXED_RULES})
            results = []
            for i, (p, cmap, is_open, ref, act) in enumerate(jobs):
                act = self._resolve_act(w, p, act, m.rules)
                X, names = self._features(w, p, cmap, m.rules, cache, m.has_acc, getattr(m, "has_ppg", False),
                                          i, len(jobs), act=act)
                if list(names) != list(m.names):
                    n_eeg = sum(1 for n in m.names if n.endswith(" 0.5Hz"))
                    raise ValueError(f"{os.path.basename(p)} : " + tr("voies incompatibles avec le modèle") +
                                     f" ({tr('attendu')} : {n_eeg} EEG, EMG"
                                     f"{', ' + tr('accéléromètre') if m.has_acc else ''}"
                                     f"{', PPG' if getattr(m, 'has_ppg', False) else ''})")
                pred, _conf, post = m.predict(X, full=True, ref=act)
                post = post if out["density"] else None
                share = ", ".join(f"{c} {np.mean(pred == k):.0%}" for k, c in enumerate(m.classes))
                if is_open and out["mode"] == "tracks":
                    results.append((p, pred, post))
                    w.log.emit(f"{os.path.basename(p)} : {share} -> {tr('enregistrement ouvert (pistes ajoutées)')}")
                else:
                    mode = out["mode"]
                    if mode == "tracks" and self.entries[p].version < 3:
                        mode = "file"
                    dest = J.write_result(p, m, pred, post, mode=mode, name=out["name"], copy_track=ref)
                    w.log.emit(f"{os.path.basename(p)} : {share} -> {dest}")
            w.log.emit(f"{tr('Terminé en')} {time.perf_counter() - t0:.0f} s.")
            return m, results

        self.tabs.setCurrentWidget(self.report)
        self.worker = _Worker(run)
        self.worker.log.connect(self._say)
        self.worker.progress.connect(lambda f: self.prog.setValue(int(f * 1000)))
        self.worker.done.connect(lambda res: self._done(res, out))
        self.worker.failed.connect(self._failed)
        for b in (self.b_train, self.b_score):
            b.setEnabled(False)
        self.b_stop.setEnabled(True)
        self.prog.setValue(0)
        self.msg.setText(tr("Calcul en cours…"))
        self.worker.start()

    def _train_dirty(self):
        return getattr(self, "_trained_key", None) != self._train_key()

    def _train_key(self):
        return (tuple(self.train_paths), tuple(self.entries[p].ref for p in self.train_paths),
                tuple(self.entries[p].cmap.key() for p in self.train_paths), self.period.currentData(),
                self.hours.value(), self._times_key(), self._days_key(), tuple(_checked(self.cls_list)),
                self.norm.currentData(),
                self.qw.currentData(), self.act_src.currentData(), self.act_track.text().strip(), self.act_smooth.value(),
                self.notch.currentData(),
                self.pulse_min.value(), self.pulse_max.value(),
                self.resample_hz.value() if self.resample.isChecked() else None)

    # --- plages horaires apprises
    def _add_time_row(self, a, b):
        r = self.times.rowCount()
        self.times.insertRow(r)
        for c, txt in enumerate((a, b)):
            te = QTimeEdit()
            te.setDisplayFormat("HH:mm")
            te.setTime(QTime(0, 0).addSecs(int(J.parse_clock(txt))))
            te.setFrame(False)
            self.times.setCellWidget(r, c, te)
        self._fit_times()

    def _fit_times(self):
        """Hauteur du tableau des plages : toutes les lignes visibles (jusqu'à 6)."""
        rows = min(6, max(1, self.times.rowCount()))
        self.times.setFixedHeight(rows * self.times.verticalHeader().defaultSectionSize()
                                  + self.times.horizontalHeader().sizeHint().height() + 2 * self.times.frameWidth() + 2)

    def _del_time_row(self):
        r = self.times.currentRow()
        if r < 0:
            r = self.times.rowCount() - 1
        if r >= 0 and self.times.rowCount() > 1:            # au moins une plage
            self.times.removeRow(r)
            self._fit_times()

    def _times_list(self):
        return [(self.times.cellWidget(r, 0).time().toString("HH:mm"), self.times.cellWidget(r, 1).time().toString("HH:mm"))
                for r in range(self.times.rowCount())
                if self.times.cellWidget(r, 0).time() != self.times.cellWidget(r, 1).time()]

    def _times_key(self):
        if self.period.currentData() != "times":
            return None
        return tuple(self._times_list())

    def _days_key(self):
        """Jours appris ([1, 3…]) ; None = tous ; False si illisible."""
        try:
            d = J.parse_days(self.days.text())
        except ValueError:
            return False
        return tuple(d) if d else None

    def _times_for(self, e):
        """Plages pour l'enregistrement `e` (train_mask) ; None si la période apprise n'en a pas
        besoin ; False = impossible (message affiché)."""
        k = self._times_key()
        if k is None:
            return None
        if not k:
            QMessageBox.warning(self, self.windowTitle(), tr("Ajoutez au moins une plage horaire (de ≠ à)."))
            return False
        try:
            return J.times_for(e.rec, k)
        except ValueError:
            QMessageBox.warning(self, self.windowTitle(), f"{os.path.basename(e.path)} : "
                                + tr("heure de début inconnue : plages horaires impossibles"))
            return False

    def _train_spec(self, rules):
        """Étiquettes (lues ici, dans le fil de l'interface : la piste de l'enregistrement ouvert
        peut avoir des modifications non enregistrées) et voies des enregistrements appris."""
        classes = _checked(self.cls_list)
        if self._days_key() is False:
            QMessageBox.warning(self, self.windowTitle(), tr("Jours appris illisibles (ex. 2 ou 1, 3-4)."))
            return None
        if not self.train_paths or len(classes) < 2:
            QMessageBox.information(self, self.windowTitle(),
                                    tr("Ajoutez au moins un enregistrement scoré et choisissez au moins deux états."))
            self.tabs.setCurrentIndex(0)
            return None
        aliases = {}
        if J.qw_of(rules) == "wake":     # un seul éveil : le QW du scorage compté comme AW
            classes, aliases = J.merge_wake(classes)
        q, fell = J.fallback_qw(rules, classes)
        if fell:
            rules["qw"] = q
            self._say(tr("Pas d'éveil actif et d'éveil calme parmi les états appris : l'éveil n'est pas séparé "
                         "selon le mouvement"))
        dropped = []
        for _pass in range(2):           # 2e passage : sans les états absents de la période apprise
            items = []
            for p in self.train_paths:
                e = self.entries[p]
                tk = e.ref_track()
                if tk is None:
                    continue
                y = J.track_labels(tk, e.n_sec, classes, aliases)
                times = self._times_for(e)
                if times is False:
                    return None
                days = self._days_key()
                try:
                    m = J.train_mask(y, self.period.currentData(), self.hours.value(), times=times, days=days,
                                     start=J.clock_seconds(getattr(e.rec, "start", None)))
                except ValueError:               # jours choisis sans heure de début connue
                    QMessageBox.warning(self, self.windowTitle(), f"{os.path.basename(e.path)} : "
                                        + tr("heure de début inconnue : choix des jours impossible"))
                    return None
                items.append((p, e.cmap.copy(), y, m))
            if not items:
                QMessageBox.information(self, self.windowTitle(), tr("Aucune piste de référence."))
                return None
            present = {int(k) for _p, _c, y, m in items for k in np.unique(y[m & (y >= 0)])}
            absent = [c for k, c in enumerate(classes) if k not in present]
            if not absent:
                break
            dropped += absent
            classes = [c for c in classes if c not in absent]
        if len(classes) < 2:
            QMessageBox.information(self, self.windowTitle(),
                                    tr("Ajoutez au moins un enregistrement scoré et choisissez au moins deux états."))
            return None
        if dropped:
            self._say(tr("États absents de la période apprise (non appris)") + " : " + ", ".join(dropped))
        acts = {}
        for p, *_ in items:
            acts[p] = self._activity_ref(self.entries[p], rules)
            if acts[p] is False:
                return None
        first = self.entries[self.train_paths[0]].ref_track()
        states = [(s.code, s.label, s.key, s.color) for s in first.states]
        grids = {p: J.track_grid(self.entries[p].ref_track()) for p, *_ in items}   # comparaison : époques du manuel
        return {"times": self._times_key(), "days": self._days_key(), "items": items, "classes": classes, "states": states, "default": first.default, "grids": grids,
                "key": self._train_key(), "acts": acts}

    def _resolve_act(self, w, path, act, rules):
        """Mouvement calculé (VeDBA > 0,05 g, ≥ 1 s) si demandé ; dans le fil de calcul. Mis en cache."""
        if not (isinstance(act, dict) and "compute" in act):
            return act
        key = ("activity", path, act["compute"], float(rules.get("activity_smooth_s", 10.0)))
        if key not in self.cache:
            w.log.emit(f"{os.path.basename(path)} : " + tr("mouvement calculé (VeDBA > 0,05 g, ≥ 1 s)…"))
            self.cache[key] = J.resolve_reference(act, path, rules, cancel=w.cancel)
        return self.cache[key]

    def _activity_ref(self, e, rules):
        """Piste d'activité de l'enregistrement (lue ici : la piste de l'enregistrement ouvert peut
        ne pas être enregistrée) -> job.reference, None si les règles ne s'en servent pas, False
        (message affiché) si elle manque."""
        try:
            return J.reference(e.rec, rules, e.n_sec)
        except ValueError as ex:
            QMessageBox.information(self, self.windowTitle(), f"{e.name} : {ex}")
            return False

    def _features(self, w, path, cmap, rules, cache, use_acc, use_ppg, i=0, n=1, act=None):
        from . import scorer as A
        from snoopy.io.exp import load_exp
        norm = J.norm_of(rules)
        inact = act["inactive"] if (norm == "activity" and act is not None) else None
        sig = tuple((k, json.dumps(rules.get(k, J.DEFAULT_RULES.get(k)))) for k in ("pulse", "notch", "resample"))
        key = (path, cmap.key()[:2] + ((cmap.key()[2],) if use_acc else ()) + ((cmap.key()[3],) if use_ppg else ()),
               norm, None if inact is None else hash(inact.tobytes()), sig)
        if key in cache:
            return cache[key]                       # (X, noms)
        rec = load_exp(path)                        # copie à part : lecture dans ce fil
        eeg, emg, acc = cmap.resolve(rec)
        if use_acc and acc is None:
            raise ValueError(f"{os.path.basename(path)} : " + tr("voies de l'accéléromètre non choisies"))
        ppg = cmap.ppg_channel(rec) if use_ppg else None
        if use_ppg and ppg is None:
            raise ValueError(f"{os.path.basename(path)} : " + tr("voie PPG non choisie"))
        w.log.emit(f"{tr('Descripteurs')} : {os.path.basename(path)} ({rec.duration / 3600:.1f} h)…")
        X, names = A.features(rec, (eeg, emg, acc if use_acc else None, ppg),
                              pulse=rules.get("pulse", J.DEFAULT_RULES["pulse"]),
                              resample=rules.get("resample"), notch=rules.get("notch", 0), norm=norm, ref=inact,
                              cancel=w.cancel, progress=lambda f: w.progress.emit((i + f) / max(n, 1)))
        cache[key] = (X, names)
        return X, names

    def _train(self, w, spec, rules, cache):
        items, classes = spec["items"], spec["classes"]
        use_acc = all(cm.has_acc for _p, cm, _y, _m in items)
        use_ppg = all(cm.has_ppg for _p, cm, _y, _m in items)
        n_eeg = {len(cm.eeg) for _p, cm, _y, _m in items}
        if len(n_eeg) > 1:
            raise ValueError(tr("les enregistrements appris doivent avoir le même nombre de voies EEG"))
        w.log.emit(f"{tr('Apprentissage')} : {len(items)} {tr('enregistrement(s)')} ; {tr('états')} "
                   f"{', '.join(classes)} ; {tr('accéléromètre')} {tr('oui') if use_acc else tr('non')}"
                   + (f" ; {tr('plages')} " + ", ".join(f"{a}–{b}" for a, b in spec["times"]) if spec.get("times") else "")
                   + (f" ; {tr('jours')} {J.format_days(list(spec['days']))}" if spec.get("days") else ""))
        Xs, ys, tests = [], [], []
        names = None
        for i, (p, cm, y, m) in enumerate(items):
            spec["acts"][p] = self._resolve_act(w, p, spec["acts"].get(p), rules)
            X, names = self._features(w, p, cm, rules, cache, use_acc, use_ppg, i, len(items),
                                      act=spec["acts"].get(p))
            n = min(len(X), len(y))
            Xs.append(X[:n])
            ys.append(np.where(m[:n], y[:n], -1))
            tests.append((p, X[:n], np.where(~m[:n], y[:n], -1), spec["acts"].get(p)))
        cnt = {c: int(sum(np.count_nonzero(yy == k) for yy in ys)) for k, c in enumerate(classes)}
        tot = sum(cnt.values())
        if tot == 0:
            raise ValueError(tr("aucune seconde scorée dans la période apprise"))
        w.log.emit(f"{tr('Secondes apprises')} : {tot / 3600:.1f} h (" +
                   ", ".join(f"{c} {v / 3600:.2f} h" for c, v in cnt.items()) + ")")
        if w.cancel.is_set():
            raise InterruptedError
        model = J.Model(classes, spec["states"], spec["default"], rules, names, use_acc, use_ppg).fit(Xs, ys)
        model.info = {"hours": tot / 3600, "n_files": len(items), "files": [p for p, *_ in items],
                      "trained": time.strftime("%Y-%m-%d %H:%M"), "key": spec["key"]}
        if spec.get("days"):
            model.info["days"] = list(spec["days"])
        w.log.emit(f"{tr('Forêt aléatoire')} : {tr('précision hors échantillon')} {model.scorer.rf.oob_score_:.3f}")
        # concordance sur les heures scorées non apprises
        yt, pt = [], []
        for p, X, y, act in tests:
            if np.any(y >= 0):
                pred, _c = model.predict(X, ref=act)
                pred = J.to_epochs(pred, classes, *spec["grids"][p])   # comparé sur les époques du scorage manuel
                yt.append(y)
                pt.append(pred)
                rep = J.kappa_report(y, pred, classes)
                w.log.emit(f"  {os.path.basename(p)} : kappa {rep['kappa']:.3f} ({np.count_nonzero(y >= 0) / 3600:.1f} h)")
        if yt:
            rep = J.kappa_report(np.concatenate(yt), np.concatenate(pt), classes)
            model.info["kappa"] = rep["kappa"]
            w.log.emit(tr("Comparaison sur les époques du scorage manuel (époque d'éveil = AW si au moins 1 s d'AW)."))
            w.log.emit(f"{tr('Concordance avec le scorage manuel (heures non apprises)')} : kappa {rep['kappa']:.3f}, "
                       f"{tr('exactitude')} {rep['accuracy']:.1%}")
            w.log.emit("  F1 : " + ", ".join(f"{c} {v:.2f}" for c, v in zip(classes, rep["f1"])))
            w.log.emit("  " + tr("Confusion (lignes = manuel, colonnes = automatique), heures :"))
            w.log.emit("        " + "".join(f"{c:>8s}" for c in classes))
            for c, row in zip(classes, rep["confusion"]):
                w.log.emit(f"  {c:6s}" + "".join(f"{v / 3600:8.2f}" for v in row))
        else:
            w.log.emit(tr("Tout le scoré a été appris : pas de mesure de concordance."))
        return model

    def _failed(self, txt):
        self._finish()
        self.msg.setText(tr("Erreur") + " : " + txt.splitlines()[0])
        self._say(txt)

    def _finish(self):
        self.worker = None
        self.b_train.setEnabled(self.r_new.isChecked())
        self.b_score.setEnabled(True)
        self.b_stop.setEnabled(False)

    def _done(self, res, out):
        self._finish()
        if res is None:
            self.msg.setText(tr("Calcul arrêté."))
            return
        model, results = res
        if model is not self.model:
            self.model = model
            self._trained_key = model.info.get("key")
        self._describe_model()
        self._update_last()
        for p, pred, post in results:
            self._add_to_open(p, model, pred, post, out)
        self.prog.setValue(1000)
        self.msg.setText(tr("Terminé."))

    def _add_to_open(self, path, model, pred, post, out):
        """Enregistrement ouvert : pistes ajoutées dans SnooPy (enregistrées comme le scorage)."""
        rec = self.ctx.rec
        if rec is None or os.path.normcase(os.path.abspath(rec.path)) != os.path.normcase(path):
            self._say(tr("L'enregistrement n'est plus ouvert : résultat non ajouté."))
            return
        from snoopy.scoring.tracks import State
        sc = self.ctx.scoring
        vals = J.result_arrays(model, pred)
        t = sc.new_track("Epoch", J.unique_track_name(rec, out["name"]), [State(*s) for s in model.states], 1.0, 1.0)
        t.default = model.default_code
        J.put(t, vals)
        if post is not None:
            td = sc.new_track("Epoch", J.unique_track_name(rec, J.density_name(t.name)),
                              [State(*s) for s in model.states], 1.0, 1.0)
            td.default = model.default_code
            J.put(td, vals)
            td.set_density(post, J.class_codes(model))
            sc.set_active(t)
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
