"""Fenêtre du scorage non supervisé : voies par rôle, réglages, calcul en tâche de fond, nuage UMAP,
profils des clusters, nommage / regroupement des clusters, création de la piste."""
from __future__ import annotations

import os
import threading

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QMessageBox,
                               QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QProgressBar, QPushButton, QSpinBox, QSplitter, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget, QApplication)

from . import job as J
from . import model as M
from snoopy.plugin import css, tr

ROLE_CHOICES = (("", "—"), ("eeg", "EEG"), ("emg", "EMG"), ("accx", "Acc X"), ("accy", "Acc Y"), ("accz", "Acc Z"),
                ("magx", "Mag X"), ("magy", "Mag Y"), ("magz", "Mag Z"), ("ppg", "PPG (pouls)"),
                ("other", "Autre (température, position…)"))
MOD_LABELS = (("eeg", "EEG"), ("coherence", "Cohérence EEG"), ("emg", "EMG"), ("movement", "Mouvement"),
              ("posture", "Posture"), ("rotation", "Rotation (magnétomètre)"), ("pulse", "Pouls"),
              ("other", "Autres voies"))
# réglages propres à l'espèce : (min, max, décimales, suffixe, aide) ; valeurs de départ : job.PRESETS
ADVANCED = {
    "ctx_short": (0.0, 3600.0, 1, " s", "Contexte court : moyenne sur ± cette durée autour de chaque pas ; 0 = aucun"),
    "ctx_long": (0.0, 3600.0, 1, " s", "Contexte long : moyenne sur ± cette durée ; 0 = aucun"),
    "persist": (0.0, 3600.0, 1, " s", "Durée sur laquelle une mesure doit rester cohérente pour compter "
                                      "pleinement (autocorrélation à ce décalage) ; ordre de grandeur de "
                                      "l'épisode le plus court ; 0 = pas de pondération"),
    "pulse_min": (5.0, 2000.0, 0, "", "Pouls le plus lent attendu (battements par minute)"),
    "pulse_max": (5.0, 2000.0, 0, "", "Pouls le plus rapide attendu (battements par minute)"),
    "ppg_win": (2.0, 120.0, 1, " s", "Fenêtre d'estimation du pouls : au moins 4–5 battements au pouls le "
                                     "plus lent"),
    "emg_hp": (0.5, 2000.0, 1, " Hz", "Passe-haut de l'EMG avant le calcul du tonus (RMS) et des bouffées"),
    "neighbors": (2.0, 500.0, 0, "", "UMAP : nombre de voisins (structure locale ↔ globale)"),
    "min_dist": (0.0, 1.0, 2, "", "UMAP : distance minimale entre points du nuage (0 = groupes serrés)"),
}


def _adv_default(p, k):
    return {"ctx_short": p["context"][0], "ctx_long": p["context"][1], "persist": p["persist"],
            "pulse_min": p["pulse"][0], "pulse_max": p["pulse"][1], "ppg_win": p["ppg_win"],
            "neighbors": p["neighbors"], "min_dist": p["min_dist"], "emg_hp": p["emg_hp"]}[k]


CLUSTER_COLORS = ("#e0af68", "#f7768e", "#7aa2f7", "#9ece6a", "#bb9af7", "#7dcfff", "#ff9e64", "#c0caf5",
                  "#73daca", "#db4b4b", "#2ac3de", "#b4f9f8")


class _Worker(QThread):
    progress = Signal(float)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.cancel = threading.Event()

    def run(self):
        try:
            self.done.emit(self.fn(self.cancel, self.progress.emit))
        except InterruptedError:
            self.failed.emit(tr("Annulé."))
        except Exception as e:                                  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__} : {e}")


class UnsupervisedDialog(QDialog):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app, self.ctx = app, app.ctx
        self.setWindowTitle(tr("Scorage non supervisé"))
        self.worker = None
        self.meas = None                               # étape 1 : mesures (dict, en mémoire seulement)
        self.red = None                                # étape 2 : réduction (Z, Z2, masque)
        self.sig = {"meas": None, "red": None, "clu": None}   # réglages de chaque étape faite
        self.preview = False                           # nuage de la réduction, pas encore de clusters
        self.res = None
        self.ex = None
        st = app.settings
        rec = self.ctx.rec
        # ---- voies
        self.chans = J.all_channels(rec)
        self.table = QTableWidget(len(self.chans), 3)
        self.table.setHorizontalHeaderLabels([tr("Voie"), tr("Fréq. (Hz)"), tr("Rôle")])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setToolTip(tr("Sélectionner plusieurs lignes (Maj / Ctrl + clic) puis choisir le rôle sur "
                                 "l'une d'elles : il s'applique à toutes."))
        self.role_cb = []
        for i, c in enumerate(self.chans):
            self.table.setItem(i, 0, QTableWidgetItem(c.name))
            self.table.setItem(i, 1, QTableWidgetItem(f"{c.fs:g}"))
            cb = QComboBox()
            for k, lbl in ROLE_CHOICES:
                cb.addItem(tr(lbl), k)
            cb.setCurrentIndex(max(0, cb.findData(st.value(f"role/{c.name}", J.guess_role(c.name)))))
            self.table.setCellWidget(i, 2, cb)
            self.role_cb.append(cb)
            cb.activated.connect(lambda _=None, row=i: self._role_to_selection(row))
        gv = QGroupBox(tr("Voies (rôle de chaque voie ; plusieurs EEG, EMG, PPG, autres possibles)"))
        QVBoxLayout(gv).addWidget(self.table)
        # ---- réglages
        self.preset = QComboBox()
        self.preset.addItem(tr("Rongeur"), "rodent")
        self.preset.addItem(tr("Humain"), "human")
        self.preset.setCurrentIndex(max(0, self.preset.findData(st.value("preset", "rodent"))))
        self.win = QDoubleSpinBox(minimum=0.5, maximum=30.0, decimals=1, suffix=" s")
        self.step = QDoubleSpinBox(minimum=0.5, maximum=30.0, decimals=1, suffix=" s")
        self.preset.currentIndexChanged.connect(self._preset_changed)
        self.method = QComboBox()
        self.method.addItem("UMAP", "umap")
        self.method.addItem(tr("ACP seule"), "pca")
        if not M.has_umap():
            self.method.model().item(0).setEnabled(False)
            self.method.setCurrentIndex(1)
            self.method.setToolTip(tr("umap-learn absent : mettre à jour l'environnement (environment.yml)"))
        elif st.value("method", "pca") == "umap":           # ACP par défaut ; UMAP si choisi la dernière fois
            self.method.setCurrentIndex(0)
        else:
            self.method.setCurrentIndex(1)
        self.auto_k = QCheckBox(tr("Nombre de clusters automatique (BIC)"), checked=st.value("auto_k", True, type=bool))
        self.k = QSpinBox(minimum=2, maximum=12, value=int(st.value("k", 6, type=int)))
        self.kmax = QSpinBox(minimum=3, maximum=12, value=int(st.value("kmax", 8, type=int)), prefix="≤ ")
        self.auto_k.toggled.connect(lambda on: (self.k.setEnabled(not on), self.kmax.setEnabled(on)))
        self.k.setEnabled(not self.auto_k.isChecked())
        self.kmax.setEnabled(self.auto_k.isChecked())
        self.strength = QDoubleSpinBox(minimum=0.0, maximum=1.0, decimals=2, singleStep=0.1,
                                       value=float(st.value("strength", 0.3, type=float)))
        self.strength.setToolTip(tr("Lissage temporel (HMM, transitions apprises sur l'enregistrement) ; 0 = aucun"))
        self.context = QCheckBox(tr("Contexte temporel (moyennes glissantes, durées ci-dessous)"),
                                 checked=st.value("context", True, type=bool))
        # échelles de temps et réduction : propres à chaque espèce, gardées PAR PRÉRÉGLAGE
        self.adv = {}
        for key, (lo, hi, dec, suf, tip) in ADVANCED.items():
            sp = QDoubleSpinBox(minimum=lo, maximum=hi, decimals=dec, suffix=suf)
            sp.setToolTip(tr(tip))
            self.adv[key] = sp
        # fréquence : chaque voie à SA fréquence (défaut) ; rééchantillonnage commun en option (plus rapide)
        self.resample = QCheckBox(tr("Rééchantillonner toutes les voies (plus rapide, perd les hautes fréquences)"),
                                  checked=st.value("resample", False, type=bool))
        self.resample_hz = QDoubleSpinBox(minimum=32.0, maximum=20000.0, decimals=0, suffix=" Hz",
                                          value=float(st.value("resample_hz", 256.0, type=float)))
        self.resample_hz.setEnabled(self.resample.isChecked())
        self.resample.toggled.connect(self.resample_hz.setEnabled)
        self.context.toggled.connect(lambda on: (self.adv["ctx_short"].setEnabled(on),
                                                 self.adv["ctx_long"].setEnabled(on)))
        for k in ("ctx_short", "ctx_long"):
            self.adv[k].setEnabled(self.context.isChecked())
        self.weights = {}
        wbox = QWidget()
        wg = QGridLayout(wbox)
        wg.setContentsMargins(0, 0, 0, 0)
        for i, (mod, lbl) in enumerate(MOD_LABELS):
            sp = QDoubleSpinBox(minimum=0.0, maximum=5.0, decimals=1, singleStep=0.5,
                                value=float(st.value(f"w/{mod}", M.DEFAULT_WEIGHTS[mod], type=float)))
            wg.addWidget(QLabel(tr(lbl)), i // 2, 2 * (i % 2))
            wg.addWidget(sp, i // 2, 2 * (i % 2) + 1)
            self.weights[mod] = sp
        wbox.setToolTip(tr("Poids de chaque modalité (toutes ses voies réunies) ; 0 = ignorée"))
        # activité soutenue
        self.use_act = QCheckBox(tr("Retirer l'activité soutenue du clustering"),
                                 checked=st.value("use_act", False, type=bool))
        self.act_track = QComboBox()
        for t in self.ctx.scoring.tracks:
            if t.kind == "Event":
                self.act_track.addItem(t.name, t.name)
        self.act_track.setCurrentIndex(max(0, self.act_track.findData(st.value("act_track", "Activity"))))
        self.act_smooth = QDoubleSpinBox(minimum=0.0, maximum=600.0, decimals=0, suffix=" s",
                                         value=float(st.value("act_smooth", 10.0, type=float)))
        self.act_min = QDoubleSpinBox(minimum=0.0, maximum=3600.0, decimals=0, suffix=" s",
                                      value=float(st.value("act_min", 30.0, type=float)))
        self.act_state = QLineEdit(st.value("act_state", "AW"))
        for w in (self.act_track, self.act_smooth, self.act_min, self.act_state):
            self.use_act.toggled.connect(w.setEnabled)
            w.setEnabled(self.use_act.isChecked())
        if self.act_track.count() == 0:
            self.use_act.setChecked(False)
            self.use_act.setEnabled(False)
            self.use_act.setToolTip(tr("Aucune piste d'événements : Outils ▸ Détection de l'activité"))
        gs = QGroupBox(tr("Réglages"))
        f = QFormLayout(gs)
        f.addRow(tr("Préréglage"), self.preset)
        f.addRow(tr("Fenêtre / pas"), _hbox(self.win, self.step))
        f.addRow(tr("Réduction"), self.method)
        f.addRow(self.auto_k)
        f.addRow(tr("Clusters"), _hbox(QLabel(tr("fixe")), self.k, QLabel(tr("auto")), self.kmax))
        f.addRow(tr("Lissage HMM"), self.strength)
        f.addRow(self.context)
        f.addRow(tr("Contexte : court / long (±)"), _hbox(self.adv["ctx_short"], self.adv["ctx_long"]))
        f.addRow(tr("Continuité d'un état (pondération)"), self.adv["persist"])
        f.addRow(tr("Passe-haut EMG (tonus)"), self.adv["emg_hp"])
        f.addRow(self.resample)
        f.addRow(tr("Fréquence commune"), self.resample_hz)
        f.addRow(tr("Pouls attendu (bpm)"), _hbox(self.adv["pulse_min"], QLabel("–"), self.adv["pulse_max"]))
        f.addRow(tr("Fenêtre du pouls"), self.adv["ppg_win"])
        f.addRow(tr("UMAP : voisins / distance min."), _hbox(self.adv["neighbors"], self.adv["min_dist"]))
        f.addRow(tr("Poids"), wbox)
        f.addRow(self.use_act)
        f.addRow(tr("Piste d'activité"), self.act_track)
        f.addRow(tr("Élargir chaque mouvement de"), self.act_smooth)
        f.addRow(tr("Période active d'au moins"), self.act_min)
        f.addRow(tr("État des périodes actives"), self.act_state)
        note = QLabel(tr("Aucun seuil : mesures continues, réduction (UMAP), mélange de gaussiennes ; "
                         "hypnodensité = distance de Mahalanobis aux centroïdes."))
        note.setWordWrap(True)
        note.setStyleSheet(css("color:#7f88b5;"))
        f.addRow(note)
        self._preset_changed(restore=True)
        # ---- calcul
        self.run_btn = QPushButton(tr("Tout calculer"))
        self.run_btn.setToolTip(tr("Refait seulement les étapes dont les réglages ont changé"))
        self.run_btn.clicked.connect(lambda: self.start("clu"))
        self.b_meas = QPushButton(tr("1 · Mesures"))
        self.b_meas.setToolTip(tr("Mesures de chaque pas sur les voies choisies (le plus long). "
                                  "À refaire seulement si les rôles, la fenêtre, le pas ou le préréglage changent."))
        self.b_meas.clicked.connect(lambda: self.start("meas", force="meas"))
        self.b_red = QPushButton(tr("2 · Réduction"))
        self.b_red.setToolTip(tr("ACP ou UMAP sur les mesures déjà calculées (poids, contexte, activité "
                                 "soutenue) ; affiche le nuage avant clustering"))
        self.b_red.clicked.connect(lambda: self.start("red", force="red"))
        self.b_clu = QPushButton(tr("3 · Clustering"))
        self.b_clu.setToolTip(tr("Clusters (nombre fixé ou BIC), hypnodensité, lissage HMM, sur la "
                                 "réduction déjà calculée"))
        self.b_clu.clicked.connect(lambda: self.start("clu", force="clu"))
        self.stage_lbl = QLabel("")
        self.stage_lbl.setWordWrap(True)
        self.cancel_btn = QPushButton(tr("Arrêter"))
        self.cancel_btn.clicked.connect(lambda: self.worker and self.worker.cancel.set())
        self.cancel_btn.setEnabled(False)
        self.prog = QProgressBar(maximum=1000)
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        # ---- résultats
        self.scatter = pg.PlotWidget()
        self.scatter.setMinimumSize(200, 150)
        self.scatter.hideAxis("bottom")
        self.scatter.hideAxis("left")
        self.scatter.setToolTip(tr("Nuage UMAP (2D) ; clic : aller à cet instant"))
        self.color_by = QComboBox()
        self.color_by.setToolTip(tr("Couleur des points : clusters, ou états d'un hypnogramme existant "
                                    "(aide à choisir le nombre de clusters et à les nommer)"))
        self._fill_color_by()
        self.color_by.currentIndexChanged.connect(self._color_changed)
        self.legend = QLabel("")
        self.legend.setWordWrap(True)
        self.save_btn = QPushButton(tr("Enregistrer…"))
        self.save_btn.setToolTip(tr("Enregistrer le résultat (nuage, clusters, noms, réglages) dans un fichier .npz"))
        self.save_btn.clicked.connect(self.save_result)
        self.save_btn.setEnabled(False)
        self.load_btn = QPushButton(tr("Charger…"))
        self.load_btn.setToolTip(tr("Recharger un résultat enregistré (sans recalculer)"))
        self.load_btn.clicked.connect(self.load_result)
        self.spec = pg.PlotWidget()
        self.spec.setLabel("bottom", "Hz")
        self.spec.setLabel("left", "log P")
        self.spec.setMinimumHeight(100)
        self.spec.setMouseEnabled(x=False)
        self.dist_var = QComboBox()                    # spectre EEG ou distribution d'une mesure
        self.dist_var.setToolTip(tr("Spectre EEG moyen, ou distribution d'une mesure (violon, boîte, "
                                    "tous les points) par groupe"))
        self.dist_group = QComboBox()
        self.dist_group.setToolTip(tr("Groupes : clusters, états après regroupement, ou états d'un "
                                      "hypnogramme existant"))
        self.dist_var.currentIndexChanged.connect(self._show_dist)
        self.dist_group.currentIndexChanged.connect(self._show_dist)
        self.ctable = QTableWidget(0, 0)
        self.ctable.verticalHeader().setVisible(False)
        self.ctable.setSelectionMode(QAbstractItemView.NoSelection)
        self.name = QLineEdit(J.TRACK_NAME)
        self.make_btn = QPushButton(tr("Créer la piste"))
        self.make_btn.clicked.connect(self.make_track)
        self.make_btn.setEnabled(False)
        right = QWidget()
        rl = QVBoxLayout(right)
        top = QSplitter(Qt.Horizontal)
        sw = QWidget()
        sl = QVBoxLayout(sw)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.addWidget(_hbox(QLabel(tr("Couleurs")), self.color_by))
        sl.addWidget(self.scatter, 1)
        sl.addWidget(self.legend)
        top.addWidget(sw)
        dw = QWidget()
        dl = QVBoxLayout(dw)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.addWidget(_hbox(self.dist_var, QLabel(tr("par")), self.dist_group))
        dl.addWidget(self.spec, 1)
        top.addWidget(dw)
        rv = QSplitter(Qt.Vertical)                   # nuage / clusters / états : hauteur réglable
        rv.addWidget(top)
        cw = QWidget()
        cl = QVBoxLayout(cw)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.addWidget(QLabel(tr("Clusters : nommer chaque cluster (même nom = regroupés dans un même état)")))
        cl.addWidget(self.ctable, 1)
        rv.addWidget(cw)
        rv.setSizes([480, 300])
        rl.addWidget(rv, 1)
        rl.addWidget(_hbox(QLabel(tr("Nom de la piste")), self.name, self.make_btn, self.save_btn, self.load_btn))
        left = QWidget()
        ll = QVBoxLayout(left)
        vs = QSplitter(Qt.Vertical)                   # voies / réglages : hauteur réglable
        vs.addWidget(gv)
        from PySide6.QtWidgets import QScrollArea
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setWidget(gs)
        vs.addWidget(sa)
        vs.setSizes([300, 520])
        ll.addWidget(vs, 1)
        ll.addWidget(_hbox(self.b_meas, self.b_red, self.b_clu))
        ll.addWidget(self.stage_lbl)
        ll.addWidget(_hbox(self.run_btn, self.cancel_btn))
        ll.addWidget(self.prog)
        ll.addWidget(self.msg)
        sp = QSplitter(Qt.Horizontal)
        sp.addWidget(left)
        sp.addWidget(right)
        sp.setSizes([420, 700])
        QVBoxLayout(self).addWidget(sp)
        for w in [self.preset, self.method, self.act_track] + self.role_cb:
            w.currentIndexChanged.connect(self._update_status)
        for w in [self.win, self.step, self.k, self.kmax, self.strength, self.act_smooth, self.act_min,
                  *self.weights.values(), *self.adv.values()]:
            w.valueChanged.connect(self._update_status)
        self.resample_hz.valueChanged.connect(self._update_status)
        for w in (self.auto_k, self.context, self.use_act, self.resample):
            w.toggled.connect(self._update_status)
        self._update_status()
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint | Qt.WindowMinimizeButtonHint)
        self.setSizeGripEnabled(True)
        scr = (parent.screen() if parent is not None else None) or QApplication.primaryScreen()
        av = scr.availableGeometry() if scr is not None else None
        if av is not None:                              # jamais plus grande que l'écran
            self.resize(min(1250, int(av.width() * 0.95)), min(900, int(av.height() * 0.9)))
        else:
            self.resize(1250, 900)

    # ------------------------------------------------------------------ réglages
    def _preset_changed(self, *_a, restore=False):
        """Chaque préréglage (espèce) garde SES valeurs : celles du préréglage quitté sont rangées, celles
        du nouveau reprises (valeurs de départ s'il n'a jamais été réglé)."""
        p = J.PRESETS[self.preset.currentData()]
        st = self.app.settings
        key = self.preset.currentData()
        old = getattr(self, "_cur_preset", None)
        if old is not None and old != key:
            self._store_preset(old)
        self._cur_preset = key
        self.win.setValue(float(st.value(f"{key}/win", p["win"], type=float)))
        self.step.setValue(float(st.value(f"{key}/step", p["step"], type=float)))
        for k, sp in getattr(self, "adv", {}).items():
            sp.setValue(float(st.value(f"{key}/{k}", _adv_default(p, k), type=float)))
        if not restore:
            self.act_state.setText(p["active"])

    def _store_preset(self, key):
        st = self.app.settings
        st.setValue(f"{key}/win", self.win.value())
        st.setValue(f"{key}/step", self.step.value())
        for k, sp in self.adv.items():
            st.setValue(f"{key}/{k}", sp.value())

    def _role_to_selection(self, row):
        """Rôle choisi sur une ligne sélectionnée -> même rôle pour toutes les lignes sélectionnées."""
        rows = {i.row() for i in self.table.selectionModel().selectedRows()}
        if row not in rows:
            return
        idx = self.role_cb[row].currentIndex()
        for r in rows:
            self.role_cb[r].setCurrentIndex(idx)

    def _meta(self):
        """Réglages et noms des clusters, pour le fichier de résultat."""
        return dict(recording=os.path.basename(getattr(self.ctx.rec, "path", "") or ""),
                    roles={c.name: r for c, r in self._assign() if r},
                    preset=self.preset.currentData(), win=self.win.value(), step=self.step.value(),
                    method=self.method.currentData(), auto_k=self.auto_k.isChecked(), k=self.k.value(),
                    kmax=self.kmax.value(), strength=self.strength.value(), context=self.context.isChecked(),
                    weights={m: sp.value() for m, sp in self.weights.items()},
                    use_act=self.use_act.isChecked(), act_track=self.act_track.currentData() or "",
                    act_smooth=self.act_smooth.value(), act_min=self.act_min.value(),
                    act_state=self.act_state.text().strip(), track_name=self.name.text().strip(),
                    advanced={k: sp.value() for k, sp in self.adv.items()},
                    resample=self.resample_hz.value() if self.resample.isChecked() else None,
                    names=[cb.currentText().strip() for cb in getattr(self, "state_cb", [])])

    def _apply_meta(self, m):
        roles = m.get("roles", {})
        for c, cb in zip(self.chans, self.role_cb):
            cb.setCurrentIndex(max(0, cb.findData(roles.get(c.name, ""))))
        if "preset" in m:
            self.preset.setCurrentIndex(max(0, self.preset.findData(m["preset"])))
        if "resample" in m:
            self.resample.setChecked(bool(m["resample"]))
            if m["resample"]:
                self.resample_hz.setValue(float(m["resample"]))
        for k, v in m.get("advanced", {}).items():
            if k in self.adv:
                self.adv[k].setValue(float(v))
        for key, w in (("win", self.win), ("step", self.step), ("k", self.k), ("kmax", self.kmax),
                       ("strength", self.strength), ("act_smooth", self.act_smooth), ("act_min", self.act_min)):
            if key in m:
                w.setValue(type(w.value())(m[key]))
        i = self.method.findData(m.get("method"))
        if i >= 0 and self.method.model().item(i).isEnabled():
            self.method.setCurrentIndex(i)
        for key, w in (("auto_k", self.auto_k), ("context", self.context)):
            if key in m:
                w.setChecked(bool(m[key]))
        if self.use_act.isEnabled() and "use_act" in m:
            self.use_act.setChecked(bool(m["use_act"]))
            i = self.act_track.findData(m.get("act_track", ""))
            if i >= 0:
                self.act_track.setCurrentIndex(i)
        for mod, v in m.get("weights", {}).items():
            if mod in self.weights:
                self.weights[mod].setValue(float(v))
        if m.get("act_state"):
            self.act_state.setText(m["act_state"])
        if m.get("track_name"):
            self.name.setText(m["track_name"])

    def _assign(self):
        return [(c, cb.currentData()) for c, cb in zip(self.chans, self.role_cb)]

    def _save_settings(self):
        st = self.app.settings
        for c, cb in zip(self.chans, self.role_cb):
            st.setValue(f"role/{c.name}", cb.currentData())
        key = self.preset.currentData()
        st.setValue("preset", key)
        self._store_preset(key)
        st.setValue("resample", self.resample.isChecked())
        st.setValue("resample_hz", self.resample_hz.value())
        st.setValue("method", self.method.currentData())
        st.setValue("auto_k", self.auto_k.isChecked())
        st.setValue("k", self.k.value())
        st.setValue("kmax", self.kmax.value())
        st.setValue("strength", self.strength.value())
        st.setValue("context", self.context.isChecked())
        for mod, sp in self.weights.items():
            st.setValue(f"w/{mod}", sp.value())
        st.setValue("use_act", self.use_act.isChecked())
        st.setValue("act_track", self.act_track.currentData() or "")
        st.setValue("act_smooth", self.act_smooth.value())
        st.setValue("act_min", self.act_min.value())
        st.setValue("act_state", self.act_state.text().strip())

    # ------------------------------------------------------------------ calcul
    STAGES = ("meas", "red", "clu")

    def _activity(self):
        if not self.use_act.isChecked():
            return None
        t = next((t for t in self.ctx.scoring.tracks if t.kind == "Event"
                  and t.name == self.act_track.currentData()), None)
        if t is None:
            return None
        off = float(getattr(t, "origin", 0.0) or 0.0)
        return ([(e.start + off, e.end + off) for e in t.events], self.act_smooth.value(), self.act_min.value())

    def _sigs(self):
        """Réglages dont dépend chaque étape (une étape est à refaire si les siens ont changé)."""
        meas = (tuple((c.name, r) for c, r in self._assign()), self.preset.currentData(),
                round(self.win.value(), 3), round(self.step.value(), 3),
                tuple(round(self.adv[k].value(), 3) for k in ("pulse_min", "pulse_max", "ppg_win", "emg_hp")),
                self.resample_hz.value() if self.resample.isChecked() else None)
        act = None
        if self.use_act.isChecked():
            act = (self.act_track.currentData(), self.act_smooth.value(), self.act_min.value())
        red = meas + (act, tuple(round(sp.value(), 3) for sp in self.weights.values()),
                      self.context.isChecked(), self.method.currentData(),
                      tuple(round(self.adv[k].value(), 3) for k in ("ctx_short", "ctx_long", "persist", "neighbors",
                                                                  "min_dist")))
        clu = red + (self.auto_k.isChecked(), self.k.value() if not self.auto_k.isChecked() else self.kmax.value(),
                     round(self.strength.value(), 3))
        return {"meas": meas, "red": red, "clu": clu}

    def _done_ok(self, stage, sigs=None):
        """Étape faite avec les réglages actuels (et donc ses données présentes)."""
        sigs = sigs or self._sigs()
        have = {"meas": self.meas is not None, "red": self.red is not None,
                "clu": self.res is not None and not self.preview}[stage]
        return have and self.sig[stage] == sigs[stage]

    def _update_status(self, *_a):
        if not hasattr(self, "stage_lbl"):
            return
        sigs = self._sigs()
        parts = []
        for st, lbl in zip(self.STAGES, (tr("Mesures"), tr("Réduction"), tr("Clustering"))):
            have = {"meas": self.meas is not None, "red": self.red is not None,
                    "clu": self.res is not None and not self.preview}[st]
            parts.append(f"{lbl} : " + ("✓" if have and self.sig[st] == sigs[st] else
                                         tr("à refaire") if have else "—"))
        self.stage_lbl.setText("  ·  ".join(parts))

    def start(self, upto="clu", force=None):
        """Fait les étapes jusqu'à `upto`, en ne refaisant que celles dont les réglages ont changé
        (force : refaire cette étape même à jour ; les suivantes aussi)."""
        rec = self.ctx.rec
        if rec is None or (self.worker is not None and self.worker.isRunning()):
            return
        try:
            J.roles_from(self._assign())
        except ValueError as e:
            self.msg.setText(str(e))
            return
        if not any(r for _c, r in self._assign()):
            self.msg.setText(tr("Choisir le rôle d'au moins une voie."))
            return
        self._save_settings()
        sigs = self._sigs()
        last = self.STAGES.index(upto)
        first = 0                                       # après la dernière étape à jour (elle suffit)
        for i in range(last, -1, -1):
            if self._done_ok(self.STAGES[i], sigs):
                first = i + 1
                break
        if force is not None:
            first = min(first, self.STAGES.index(force))
        todo = list(self.STAGES[first:last + 1])
        if not todo:
            self.msg.setText(tr("Déjà à jour."))
            return
        if todo[0] == "clu" and self.red is None:       # ancien fichier, sans la réduction
            todo = ["red"] + todo
        if todo[0] == "red" and self.meas is None:      # résultat chargé : les mesures sont à refaire
            todo = ["meas"] + todo
        # tout est lu ici (fil de l'interface)
        assign, activity = self._assign(), self._activity()
        a = {k: sp.value() for k, sp in self.adv.items()}
        mkw = dict(preset=self.preset.currentData(), win=self.win.value(), step=self.step.value(),
                   pulse=(a["pulse_min"], max(a["pulse_max"], a["pulse_min"] + 1)), ppg_win=a["ppg_win"],
                   emg_hp=a["emg_hp"], resample=self.resample_hz.value() if self.resample.isChecked() else None)
        rkw = dict(activity=activity, weights={m: sp.value() for m, sp in self.weights.items()},
                   context=(a["ctx_short"], a["ctx_long"]) if self.context.isChecked() else None,
                   method=self.method.currentData(), persist_s=a["persist"], n_neighbors=int(a["neighbors"]),
                   min_dist=a["min_dist"])
        ckw = dict(k=None if self.auto_k.isChecked() else self.k.value(), k_range=(2, self.kmax.value()),
                   strength=self.strength.value())
        meas, red, base = self.meas, self.red, self.res
        share = {"meas": 0.6, "red": 0.35, "clu": 0.05}
        tot = sum(share[t] for t in todo)

        def chain(cancel, prog):
            out = {}
            done = 0.0
            m, r = meas, red
            for st in todo:
                a, b = done / tot, (done + share[st]) / tot
                sub = (lambda x, a=a, b=b: prog(a + (b - a) * x))
                if st == "meas":
                    m = out["meas"] = J.measure(rec, assign, progress=sub, cancel=cancel, **mkw)
                elif st == "red":
                    r = out["red"] = J.reduce(m, progress=sub, cancel=cancel, **rkw)
                else:
                    out["res"] = J.cluster(m if m is not None else base, r, **ckw)
                done += share[st]
                if cancel.is_set():
                    raise InterruptedError
            return out

        self.worker = _Worker(chain)
        self.worker.progress.connect(lambda x: self.prog.setValue(int(1000 * x)))
        self.worker.done.connect(lambda out: self._stages_done(out, sigs))
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._worker_finished)
        for b in (self.run_btn, self.b_meas, self.b_red, self.b_clu):
            b.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.make_btn.setEnabled(False)
        names = {"meas": tr("mesures"), "red": tr("réduction"), "clu": tr("clustering")}
        self.msg.setText(tr("Calcul en cours…") + " (" + " → ".join(names[t] for t in todo) + ")")
        self.worker.start()

    def _worker_finished(self):
        for b in (self.run_btn, self.b_meas, self.b_red, self.b_clu):
            b.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.make_btn.setEnabled(self.res is not None and not self.preview)

    def _stages_done(self, out, sigs):
        if "meas" in out:
            self.meas, self.ex = out["meas"], out["meas"]["ex"]
            self.sig["meas"] = sigs["meas"]
            self.red = None
            self.sig["red"] = self.sig["clu"] = None
        if "red" in out:
            self.red = out["red"]
            self.sig["red"] = sigs["red"]
            self.sig["clu"] = None
        if "res" in out:
            self.res, self.preview = out["res"], False
            self.sig["clu"] = sigs["clu"]
            names = [cb.currentText() for cb in getattr(self, "state_cb", [])]
            self._show_result(names if len(names) == self.res.k else None)
        elif self.red is not None:
            self._show_preview()
        else:
            self.prog.setValue(1000)
            self.msg.setText(tr("Mesures calculées") + f" : {self.meas['n']} " + tr("pas") + ". "
                             + tr("Étape suivante : 2 · Réduction."))
        self._update_status()

    def _show_preview(self):
        """Nuage de la réduction (avant clustering) : gris, ou coloré par un hypnogramme / une variable."""
        red, m = self.red, self.meas
        lab = np.where(red["mask"], 0, -2)
        lab[red["active"]] = -1
        n = len(lab)
        self.res = M.Result(m["step"], m["origin"], lab, np.zeros((n, 1)), red["Z2"], red["active"])
        self.res.interp = {k: np.asarray(v, float) for k, v in m["interp"].items()}
        self.preview = True
        self._fill_color_by()
        self._show_scatter()
        self.ctable.setRowCount(0)
        self.state_cb = []
        self._fill_dist_choices()                       # distributions : par hypnogramme existant
        self._show_dist()
        self.save_btn.setEnabled(False)
        self.prog.setValue(1000)
        self.msg.setText(tr("Réduction") + f" ({red['method'].upper()}) : " + f"{int(red['mask'].sum())} "
                         + tr("pas") + ". " + tr("Étape suivante : 3 · Clustering."))

    def _failed(self, text):
        self.msg.setText(text)
        self.prog.setValue(0)

    def _show_result(self, names=None):
        r = self.res
        self._fill_color_by()
        n_act = int(r.active.sum())
        txt = f"{r.k} clusters"
        if len(r.bic) > 1:
            txt += f" ({tr('choisis par le BIC parmi')} {min(r.bic)}–{max(r.bic)})"
        if n_act:
            txt += f" · {tr('activité soutenue')} : {100 * n_act / len(r.labels):.0f} %"
        self.msg.setText(txt)
        self.prog.setValue(1000)
        self._show_scatter()
        self.state_cb = []
        self._fill_dist_choices()
        self._fill_table(names)
        self._show_dist()
        self.make_btn.setEnabled(True)
        self.save_btn.setEnabled(True)

    # ------------------------------------------------------------------ affichage
    def _show_scatter(self):
        r = self.res
        self.scatter.clear()
        ok = np.where(r.labels >= 0)[0]
        if len(ok) > 15000:
            ok = np.sort(np.random.default_rng(0).choice(ok, 15000, replace=False))
        ref = self._reference()
        var = self.color_by.currentData() or ""
        if var.startswith("var:") and var[4:] in r.interp:
            v = r.interp[var[4:]][ok]
            fin = np.isfinite(v)
            lo, hi = (np.percentile(v[fin], [5, 95]) if fin.any() else (0.0, 1.0))
            x = np.clip((v - lo) / ((hi - lo) or 1.0), 0, 1)
            lut = pg.colormap.get("viridis").getLookupTable(0.0, 1.0, 256)
            brush = [pg.mkBrush(*lut[int(255 * xi)]) if f else pg.mkBrush(110, 110, 110, 90)
                     for xi, f in zip(x, fin)]
            self.legend.setText(f"<span style='color:{pg.mkColor(*lut[0]).name()}'>●</span> {_fmt(lo)}  →  "
                                f"<span style='color:{pg.mkColor(*lut[-1]).name()}'>●</span> {_fmt(hi)}"
                                f"  ({tr('5e – 95e centile')})")
        elif ref is None and self.preview:
            brush = pg.mkBrush(170, 170, 170, 120)
            self.legend.setText(tr("Avant clustering : choisir un hypnogramme ou une variable dans « Couleurs »"))
        elif ref is None:
            brushes = [pg.mkBrush(CLUSTER_COLORS[j % len(CLUSTER_COLORS)]) for j in range(r.k)]
            brush = [brushes[j] for j in r.labels[ok]]
            self.legend.setText("")
        else:
            y, states = ref
            brushes = [pg.mkBrush(s.color) for s in states] + [pg.mkBrush(110, 110, 110, 90)]
            brush = [brushes[j] for j in y[ok]]                # -1 -> gris (non scoré)
            n = np.bincount(y[ok][y[ok] >= 0], minlength=len(states))
            self.legend.setText("  ".join(f"<span style='color:{s.color}'>●</span> {s.label} ({n[i]})"
                                          for i, s in enumerate(states))
                                + f"  <span style='color:#6e6e6e'>●</span> {tr('non scoré')}")
            order = np.argsort(y[ok] >= 0, kind="stable")     # points non scorés dessous
            ok, brush = ok[order], [brush[i] for i in order]
        it = pg.ScatterPlotItem(r.Z2[ok, 0], r.Z2[ok, 1], size=3, pen=None, brush=brush, data=ok)
        it.sigClicked.connect(self._point_clicked)
        self.scatter.addItem(it)

    def _fill_color_by(self):
        cur = self.color_by.currentData()
        self.color_by.blockSignals(True)
        self.color_by.clear()
        self.color_by.addItem(tr("Clusters"), "")
        for t in getattr(self.ctx.rec, "tracks", []) or []:
            if t.kind == "Epoch" and not t.name.endswith("(hypnodensity)"):
                self.color_by.addItem(f"{tr('Hypnogramme')} : {t.name}", t.name)
        if self.res is not None and self.res.interp:       # projection des variables sur le nuage
            for k in self._readable_keys(self.res.interp):
                self.color_by.addItem(f"{tr('Variable')} : {self._key_label(k)}", "var:" + k)
        self.color_by.setCurrentIndex(max(0, self.color_by.findData(cur)))
        self.color_by.blockSignals(False)

    def _ref_track(self):
        name = self.color_by.currentData()
        if not name or name.startswith("var:") or self.ctx.rec is None:
            return None
        return next((t for t in self.ctx.rec.tracks if t.kind == "Epoch" and t.name == name), None)

    def _reference(self):
        """État de l'hypnogramme choisi au milieu de chaque pas : (indices (n,), états) ; -1 = non scoré."""
        t = self._ref_track()
        if t is None or self.res is None:
            return None
        return self._sample_track(t)

    def _sample_track(self, t):
        from snoopy.plugins.autoscore.job import track_states
        states = track_states(t)
        lut = {s.code: i for i, s in enumerate(states)}
        r = self.res
        v = np.asarray(t.values)
        tm = r.origin + (np.arange(len(r.labels)) + 0.5) * r.step
        j = np.floor(np.round((tm - t.origin) * t.rate, 6)).astype(np.int64)
        y = np.full(len(tm), -1, np.int64)
        okj = (j >= 0) & (j < len(v))
        y[okj] = [lut.get(int(c), -1) for c in v[j[okj]]]
        return y, states

    def _color_changed(self, *_a):
        if self.res is not None and self.preview:
            self._show_scatter()
        elif self.res is not None:
            names = [cb.currentText() for cb in self.state_cb]
            self._show_scatter()
            self._fill_table(names)

    def _point_clicked(self, _item, points, *_a):
        if not len(points):
            return
        i = int(points[0].data())
        t = self.res.origin + (i + 0.5) * self.res.step
        w = self.ctx.t1 - self.ctx.t0
        self.ctx.set_view(t - w / 2, t + w / 2)
        self.ctx.set_cursor(t)

    # ------------------------------------------------------------------ spectres / distributions
    def _fill_dist_choices(self):
        r = self.res
        for cb in (self.dist_var, self.dist_group):
            cb.blockSignals(True)
        var, grp = self.dist_var.currentData(), self.dist_group.currentData()
        self.dist_var.clear()
        if r.spectra is not None:
            self.dist_var.addItem(tr("Spectre EEG"), "spectrum")
        for k in self._readable_keys(r.interp):
            self.dist_var.addItem(self._key_label(k), k)
        self.dist_group.clear()
        self.dist_group.addItem(tr("Clusters"), "clusters")
        self.dist_group.addItem(tr("États (regroupés)"), "states")
        for t in getattr(self.ctx.rec, "tracks", []) or []:
            if t.kind == "Epoch" and not t.name.endswith("(hypnodensity)"):
                self.dist_group.addItem(f"{tr('Hypnogramme')} : {t.name}", "track:" + t.name)
        self.dist_var.setCurrentIndex(max(0, self.dist_var.findData(var)))
        self.dist_group.setCurrentIndex(max(0, self.dist_group.findData(grp)))
        for cb in (self.dist_var, self.dist_group):
            cb.blockSignals(False)

    def _groups(self):
        """Groupe de chaque pas : (indices (n,) -1 = hors groupe, noms, couleurs)."""
        r = self.res
        mode = self.dist_group.currentData() or "clusters"
        if mode == "states" and len(getattr(self, "state_cb", [])) == r.k:
            mapping = [cb.currentText().strip() or f"Cluster {j + 1}" for j, cb in enumerate(self.state_cb)]
            act = (self.act_state.text().strip() or "Active") if r.active.any() else None
            names, codes, _S = M.state_probabilities(r, mapping, act)
            sts, code_of = J.make_states(self.ctx.rec, names)
            col = {s.code: s.color for s in sts}
            return codes - 1, names, [col.get(code_of[n], "#808080") for n in names]
        if mode.startswith("track:"):
            t = next((t for t in self.ctx.rec.tracks if t.kind == "Epoch" and t.name == mode[6:]), None)
            if t is not None:
                y, states = self._sample_track(t)
                return y, [s.label for s in states], [s.color for s in states]
        return (r.labels.copy(), [f"{j + 1}" for j in range(r.k)],
                [CLUSTER_COLORS[j % len(CLUSTER_COLORS)] for j in range(r.k)])

    def _show_dist(self, *_a):
        r = self.res
        self.spec.clear()
        if r is None:
            return
        var = self.dist_var.currentData()
        g, names, cols = self._groups()
        ax = self.spec.getAxis("bottom")
        if var == "spectrum" or var is None:
            from .features import EEG_F
            ax.setTicks(None)
            self.spec.setLabel("bottom", "Hz")
            self.spec.setLabel("left", "log P")
            if r.spectra is None:
                return
            if (self.dist_group.currentData() or "clusters") == "clusters":
                for j in range(r.k):
                    self.spec.plot(EEG_F, r.spectra[j], pen=pg.mkPen(cols[j], width=2))
            else:                                   # moyenne des clusters pondérée par leur part dans le groupe
                for i, col in enumerate(cols):
                    w = np.array([((g == i) & (r.labels == j)).sum() for j in range(r.k)], float)
                    if w.sum() > 0:
                        self.spec.plot(EEG_F, w @ r.spectra / w.sum(), pen=pg.mkPen(col, width=2))
            self.spec.autoRange()
            return
        v = np.asarray(r.interp[var], float)
        log = var in ("EMG", "movement", "rotation")    # très asymétriques : échelle log
        if log:
            v = np.log10(np.where(v > 0, v, np.nan))
        self.spec.setLabel("left", ("log10 " if log else "") + self._key_label(var))
        self.spec.setLabel("bottom", "")
        ax.setTicks([[(i, n) for i, n in enumerate(names)]])
        rng = np.random.default_rng(0)
        for i, (n, col) in enumerate(zip(names, cols)):
            x = v[(g == i) & np.isfinite(v)]
            if len(x) < 2:
                continue
            _violin(self.spec, i, x, col, rng)
        self.spec.autoRange()

    def _fill_table(self, names=None):
        r = self.res
        ref = self._reference()
        heads = ["", tr("Cluster"), tr("% du temps"), tr("Épisode moyen")]
        if ref is not None:
            heads.append(tr("Hypnogramme (majoritaire)"))
        heads.append(tr("État"))
        self.ctable.setColumnCount(len(heads))
        self.ctable.setHorizontalHeaderLabels(heads)
        self.ctable.setRowCount(r.k)
        preset = self.preset.currentData()
        sugg = M.suggest_names(r, preset)
        if names and len(names) == r.k:
            sugg = [n or s for n, s in zip(names, sugg)]
        choices = list(dict.fromkeys(J.PRESETS[preset]["states"] + sugg))
        n_ok = max(1, int((r.labels >= 0).sum()))
        self.state_cb = []
        for j in range(r.k):
            sw = QTableWidgetItem("")
            sw.setBackground(QColor(CLUSTER_COLORS[j % len(CLUSTER_COLORS)]))
            self.ctable.setItem(j, 0, sw)
            self.ctable.setItem(j, 1, QTableWidgetItem(f"{j + 1}"))
            m = r.labels == j
            self.ctable.setItem(j, 2, QTableWidgetItem(f"{100 * m.sum() / n_ok:.1f}"))
            x = np.r_[0, m.astype(np.int8), 0]
            nep = max(1, int((np.diff(x) == 1).sum()))
            self.ctable.setItem(j, 3, QTableWidgetItem(f"{m.sum() * r.step / nep:.0f} s"))
            if ref is not None:
                y, states = ref
                yj = y[m & (y >= 0)]
                if len(yj):
                    cnt = np.bincount(yj, minlength=len(states))
                    top = np.argsort(cnt)[::-1][:2]
                    txt = ", ".join(f"{states[i].label} {100 * cnt[i] / len(yj):.0f} %" for i in top if cnt[i])
                else:
                    txt = tr("non scoré")
                self.ctable.setItem(j, len(heads) - 2, QTableWidgetItem(txt))
            cb = QComboBox()
            cb.setEditable(True)
            cb.addItems(choices)
            cb.setCurrentText(sugg[j])
            cb.currentTextChanged.connect(self._fill_states)
            self.ctable.setCellWidget(j, len(heads) - 1, cb)
            self.state_cb.append(cb)
        self.ctable.resizeColumnsToContents()
        self._fill_states()

    @staticmethod
    def _readable_keys(d):
        from .features import READABLE
        known = [k for k, _l in READABLE if k in d]
        return known + [k for k in d if k not in known and k != "fast"]

    @staticmethod
    def _key_label(k):
        from .features import READABLE
        return tr(dict(READABLE).get(k, k))

    def _fill_states(self, *_a):
        if (self.dist_group.currentData() or "") == "states":
            self._show_dist()

    # ------------------------------------------------------------------ sortie
    def make_track(self):
        if self.res is None or self.preview or self.ctx.rec is None:
            return
        mapping = [cb.currentText().strip() or f"Cluster {j + 1}" for j, cb in enumerate(self.state_cb)]
        act = self.act_state.text().strip() or "Active" if self.res.active.any() else None
        t = J.add_tracks(self.ctx.scoring, self.ctx.rec, self.res, mapping, act, self.name.text().strip() or J.TRACK_NAME)
        self.ctx.scoring.changed.emit()
        self.ctx.tracksChanged.emit()
        self.msg.setText(tr("Pistes ajoutées à l'enregistrement ouvert") + f" : « {t.name} »")

    def _default_path(self):
        from snoopy.io.exp import unique_path
        p = getattr(self.ctx.rec, "path", "") or ""
        folder = os.path.dirname(os.path.abspath(p)) if p else ""
        stem = os.path.splitext(os.path.basename(p))[0] or "recording"
        return unique_path(os.path.join(folder, f"{stem}_unsupervised.npz"))

    def save_result(self):
        if self.res is None or self.preview:
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("Enregistrer le résultat"), self._default_path(),
                                              tr("Résultat non supervisé") + " (*.npz)")
        if not path:
            return
        if not path.lower().endswith(".npz"):
            path += ".npz"
        try:
            M.save_result(path, self.res, self._meta(), self.red if self.sig["red"] is not None else None)
        except OSError as e:
            QMessageBox.warning(self, tr("Scorage non supervisé"), str(e))
            return
        self.msg.setText(tr("Résultat enregistré") + f" : {os.path.basename(path)}")

    def load_result(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, tr("Charger un résultat"),
                                                  os.path.dirname(self._default_path()),
                                                  tr("Résultat non supervisé") + " (*.npz)")
        if not path:
            return
        try:
            res, meta, red = M.load_result(path)
        except Exception as e:                                  # noqa: BLE001
            QMessageBox.warning(self, tr("Scorage non supervisé"), f"{type(e).__name__} : {e}")
            return
        rec_name = os.path.basename(getattr(self.ctx.rec, "path", "") or "")
        dur = getattr(self.ctx.rec, "duration", None)
        if (meta.get("recording") and meta["recording"] != rec_name) or \
                (dur and abs(res.origin + len(res.labels) * res.step - dur) > 2 * res.step + 1):
            ok = QMessageBox.question(self, tr("Scorage non supervisé"),
                                      tr("Ce résultat a été calculé sur un autre enregistrement") +
                                      f" ({meta.get('recording', '?')}). " + tr("Le charger quand même ?"))
            if ok != QMessageBox.Yes:
                return
        self._apply_meta(meta)
        self.res, self.ex, self.preview = res, None, False
        self.meas, self.red = None, red                 # mesures : en mémoire seulement
        sigs = self._sigs()
        self.sig = {"meas": None, "red": sigs["red"] if red is not None else None, "clu": sigs["clu"]}
        self._update_status()
        self._show_result(meta.get("names"))
        self.msg.setText(tr("Résultat chargé") + f" : {os.path.basename(path)} · {self.msg.text()}")

    def showEvent(self, ev):
        self._fill_color_by()                               # pistes ajoutées depuis
        if self.res is not None:
            self._fill_dist_choices()
        super().showEvent(ev)

    def closeEvent(self, ev):
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel.set()
            self.worker.wait(10000)
        super().closeEvent(ev)


def _violin(plot, i, x, color, rng, half=0.4, max_pts=1500):
    """Groupe i : violon (densité), tous les points (« sina » : écartés selon la densité, petits et
    transparents ; au plus max_pts tirés au hasard), boîte (quartiles), moustaches (5e–95e centile)
    et médiane."""
    from scipy.stats import gaussian_kde
    lo, hi = np.percentile(x, [0.5, 99.5])
    if hi <= lo:
        hi = lo + 1e-9
    xs = x if len(x) <= 5000 else rng.choice(x, 5000, replace=False)
    try:
        kde = gaussian_kde(xs)
    except (np.linalg.LinAlgError, ValueError):     # valeurs toutes égales
        kde = None
    yy = np.linspace(lo, hi, 120)
    d = kde(yy) if kde is not None else np.ones_like(yy)
    d = half * d / d.max()
    c = pg.mkColor(color)
    fill = pg.mkColor(color)
    fill.setAlpha(60)
    left = pg.PlotCurveItem(i - d, yy, pen=pg.mkPen(c, width=1))
    right = pg.PlotCurveItem(i + d, yy, pen=pg.mkPen(c, width=1))
    plot.addItem(left)
    plot.addItem(right)
    plot.addItem(pg.FillBetweenItem(left, right, brush=fill))
    pts = x if len(x) <= max_pts else rng.choice(x, max_pts, replace=False)
    dp = kde(pts) if kde is not None else np.ones_like(pts)
    dp = half * 0.9 * dp / (kde(yy).max() if kde is not None else 1.0)
    pc = pg.mkColor(color)
    pc.setAlpha(110)
    plot.addItem(pg.ScatterPlotItem(i + rng.uniform(-1, 1, len(pts)) * dp, pts, size=2, pen=None,
                                    brush=pg.mkBrush(pc)))
    q5, q25, q50, q75, q95 = np.percentile(x, [5, 25, 50, 75, 95])
    w = 0.08
    pen = pg.mkPen("#e6e6e6", width=1.5)
    plot.plot([i, i], [q5, q25], pen=pen)
    plot.plot([i, i], [q75, q95], pen=pen)
    plot.plot([i - w, i + w, i + w, i - w, i - w], [q25, q25, q75, q75, q25], pen=pen)
    plot.plot([i - 1.6 * w, i + 1.6 * w], [q50, q50], pen=pg.mkPen("#ffffff", width=3))


def _fmt(v):
    return "—" if v is None or not np.isfinite(v) else f"{v:.3g}"


def _hbox(*ws):
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    for x in ws:
        h.addWidget(x)
    return w
