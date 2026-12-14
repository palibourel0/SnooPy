"""Outils ▸ Calibration IMU… : accéléromètre, magnétomètre (ellipsoïde) et gyroscope (offset),
depuis un fichier de calibration (boîtier tourné dans toutes les directions) ou depuis les
données collectées de l'enregistrement ouvert. La calibration s'enregistre (.pscalib) et
s'applique à l'enregistrement ouvert : voies calibrées « … cal » (voies dérivées, les
fichiers de données ne sont pas modifiés). Moteur : calib.py."""
from __future__ import annotations

import os
import re

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QProgressDialog, QPushButton, QRadioButton, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from . import calib as C
from snoopy.plugin import tr
from snoopy.plugin import axis_colors, css, ink

SENSORS = (("acc", "Accéléromètre", r"acc"), ("mag", "Magnétomètre", r"mag"), ("gyro", "Gyroscope", r"gyr"))
LOW_COVERAGE = 0.4                  # en dessous : offsets par axe peu fiables (avertissement)
AXES = "XYZ"


def guess_axes(names, key):
    """Voies X, Y, Z d'un capteur d'après leurs noms (ex. « AccX Onboard », « MagnY », « Gyro_Z »).
    Accéléromètre : des voies nommées simplement « X », « Y », « Z » conviennent aussi."""
    out = []
    for ax in AXES:
        pat = re.compile(rf"{key}\w*?[ _-]?{ax}(?![a-z])", re.I)
        hit = next((n for n in names if pat.search(n) and "cal" not in n.lower()), None)
        out.append(hit)
    if not all(out) and key == "acc":
        bare = [next((n for n in names if n.strip().upper() == ax), None) for ax in AXES]
        if all(bare):
            out = bare
    return out if all(out) else [None, None, None]


def _dur(n_s):
    """Durée lue (nombre de secondes) : « 3 j 4 h », « 5 h 12 min », « 40 min »."""
    d, r = divmod(int(n_s), 86400)
    h, r = divmod(r, 3600)
    m = r // 60
    if d:
        return f"{d} {tr('j')} {h} h"
    return f"{h} h {m} min" if h else f"{m} min"


class ImuCalibrationDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle(tr("Calibration IMU (accéléromètre, magnétomètre, gyroscope)"))
        self.src_rec = ctx.rec                  # enregistrement d'où viennent les données
        self.cals = {}                          # résultats : {"acc": SensorCal, ...}
        self.failed = {}                        # capteurs dont l'ajustement a échoué : {"mag": message}
        self.points = {}                        # {"acc": (brut (n, 3))} pour les graphes
        self.source_path = ""

        # --- 1. source
        g1 = QGroupBox(tr("1. Données"))
        self.r_data = QRadioButton(tr("Enregistrement ouvert (données collectées : sans phase de calibration)"))
        self.r_file = QRadioButton(tr("Fichier de calibration (.exp : boîtier tourné dans toutes les directions)"))
        bg = QButtonGroup(self)
        bg.addButton(self.r_data)
        bg.addButton(self.r_file)
        self.r_data.setChecked(ctx.rec is not None)
        self.r_file.setChecked(ctx.rec is None)
        self.path = QLineEdit()
        self.path.setPlaceholderText(tr("fichier .exp de calibration"))
        self.path.setReadOnly(True)
        b_pick = QPushButton("…")
        b_pick.clicked.connect(self._pick_file)
        fl = QHBoxLayout()
        fl.addWidget(self.path, 1)
        fl.addWidget(b_pick)
        self.t0 = QDoubleSpinBox(decimals=1, minimum=0, maximum=1e6, suffix=" min")
        self.t1 = QDoubleSpinBox(decimals=1, minimum=0, maximum=1e6, suffix=" min")
        self.t1.setSpecialValueText(tr("fin"))
        per = QHBoxLayout()
        per.addWidget(QLabel(tr("de")))
        per.addWidget(self.t0)
        per.addWidget(QLabel(tr("à")))
        per.addWidget(self.t1)
        per.addStretch()
        l1 = QVBoxLayout(g1)
        l1.addWidget(self.r_data)
        l1.addWidget(self.r_file)
        l1.addLayout(fl)
        l1.addLayout(per)
        self.r_data.toggled.connect(self._source_changed)

        # --- 2. voies
        g2 = QGroupBox(tr("2. Voies"))
        grid = QGridLayout(g2)
        for c, ax in enumerate(AXES, 1):
            grid.addWidget(QLabel(f"<b>{ax}</b>"), 0, c, Qt.AlignCenter)
        grid.addWidget(QLabel(f"<b>{tr('Méthode')}</b>"), 0, 4, Qt.AlignCenter)
        tip_ellip = tr(
            "• Statique : un offset et un gain par axe, comme avec le min et le max de chaque axe. "
            "Accéléromètre : moments calmes seulement (positions immobiles d'un fichier de calibration) ; "
            "magnétomètre : tout le signal.\n"
            "• Dynamique : ellipsoïde (Merayo) affiné ; corrige en plus l'alignement des axes. Tout le signal, "
            "accéléromètre compris (lissé : médianes sur 1 s contre les à-coups des rotations). Il faut avoir "
            "tourné le boîtier dans presque toutes les directions.\n"
            "Dans les deux cas : signal lissé (médianes sur 1 s), points aberrants retirés ; gyroscope : "
            "phases immobiles seulement.")
        tip_gyro = tr("Automatique : offset + gains + axes d'après les rotations entre positions immobiles "
                      "(fichier de calibration, ≥ 12 positions), sinon offset seul (médiane aux moments immobiles).")
        self.use, self.combos, self.methods = {}, {}, {}
        for r, (k, lbl, _pat) in enumerate(SENSORS, 1):
            cb = QCheckBox(tr(lbl))
            self.use[k] = cb
            grid.addWidget(cb, r, 0)
            self.combos[k] = []
            for c in range(3):
                co = QComboBox()
                co.setMinimumWidth(130)
                co.currentIndexChanged.connect(lambda _i, k=k: self._combo_changed(k))
                grid.addWidget(co, r, c + 1)
                self.combos[k].append(co)
            m = QComboBox()                              # méthode propre à chaque capteur
            for key, mlbl in (C.GYRO_METHODS if k == "gyro" else C.METHODS):
                m.addItem(tr(mlbl), key)
            if k in C.DEFAULT_METHOD:
                m.setCurrentIndex(max(0, m.findData(C.DEFAULT_METHOD[k])))
            m.setToolTip(tip_gyro if k == "gyro" else tip_ellip)
            m.setMinimumWidth(170)
            grid.addWidget(m, r, 4)
            self.methods[k] = m
        self.field = QDoubleSpinBox(decimals=1, minimum=0, maximum=1000, value=0.0, suffix=" µT")
        self.field.setSpecialValueText(tr("relatif (norme 1)"))
        self.field.setToolTip(tr("Intensité du champ magnétique local : les mesures calibrées sont ramenées à "
                                 "cette norme (µT). 0 = unités relatives (norme 1)."))
        grid.addWidget(QLabel(tr("Champ magnétique local")), len(SENSORS) + 1, 0)
        grid.addWidget(self.field, len(SENSORS) + 1, 1)

        # --- 3. résultats
        g3 = QGroupBox(tr("3. Calibration"))
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels([tr("Capteur"), tr("Méthode"), "Offset (X, Y, Z)", tr("Gains (X, Y, Z)"),
                                              tr("Couverture"), tr("Écart à la sphère"), tr("Points")])
        self.table.horizontalHeaderItem(2).setToolTip(tr(
            "La calibration ne touche pas aux plages d'acquisition (.exp) : seuls l'offset et les gains (et les "
            "termes croisés) corrigent les voies calibrées « … cal »."))
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setMaximumHeight(130)
        self.table.setMinimumHeight(110)            # jamais écrasé par un long message en dessous
        self.show_sensor = QComboBox()
        self.show_sensor.currentIndexChanged.connect(self._plot)
        self.plots = []
        pw = QWidget()
        ph = QHBoxLayout(pw)
        ph.setContentsMargins(0, 0, 0, 0)
        # 1) norme de chaque point (brute / calibrée) : la vraie mesure de la calibration
        self.hist = pg.PlotWidget()
        self.hist.showGrid(x=True, y=True, alpha=0.15)
        self.hist.setLabel("bottom", tr("norme / norme visée"))
        self.hist.setLabel("left", tr("points"))
        self.hist.setMinimumHeight(220)
        ph.addWidget(self.hist)
        # 2-3) projections XY, XZ
        for a, b in ((0, 1), (0, 2)):
            p = pg.PlotWidget()
            p.setAspectLocked(True)
            p.showGrid(x=True, y=True, alpha=0.15)
            p.setLabel("bottom", AXES[a])
            p.setLabel("left", AXES[b])
            p.setMinimumHeight(220)
            ph.addWidget(p)
            self.plots.append((p, a, b))
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        l3 = QVBoxLayout(g3)
        l3.addWidget(self.table)
        sh = QHBoxLayout()
        sh.addWidget(QLabel(tr("Afficher")))
        sh.addWidget(self.show_sensor)
        legend = QLabel(tr("gris : brut · couleur : calibré · gros points : positions immobiles. Projections : un "
                           "point de la sphère tombe DANS le cercle (sauf à l'équateur) ; la norme (à gauche) "
                           "dit si la calibration est bonne : pic étroit à 1."))
        legend.setWordWrap(True)
        legend.setStyleSheet(css("color:#7f88b5;"))
        sh.addWidget(legend, 1)
        l3.addLayout(sh)
        # 2D (norme + projections) / 3D (à tourner à la souris ; créée au premier affichage)
        self.tabs = QTabWidget()
        self.tabs.addTab(pw, tr("2D"))
        self.w3d = QWidget()
        v3 = QVBoxLayout(self.w3d)
        v3.setContentsMargins(0, 0, 0, 0)
        row3 = QHBoxLayout()
        self.show_raw3 = QCheckBox(tr("Brut"))
        self.show_cal3 = QCheckBox(tr("Calibré"))
        self.show_sph3 = QCheckBox(tr("Sphère visée"))
        for cb in (self.show_raw3, self.show_cal3, self.show_sph3):
            cb.setChecked(True)
            cb.toggled.connect(self._plot3d)
            row3.addWidget(cb)
        self.show_ref3 = QCheckBox(tr("Dans le repère de référence"))
        self.show_ref3.setToolTip(tr(
            "Position de référence définie : points calibrés tournés par sa correction (comme les voies « … cal »). "
            "Axes en trait épais : repère affiché ; en trait fin : l'autre repère (capteur ou référence) ; "
            "flèche blanche, à l'instant de référence : la verticale (accéléromètre) ou le nord magnétique "
            "(magnétomètre)"))
        self.show_ref3.setEnabled(False)
        self.show_ref3.toggled.connect(self._plot3d)
        row3.addWidget(self.show_ref3)
        b_reset = QPushButton(tr("Vue initiale"))
        b_reset.clicked.connect(lambda: self._plot3d(reset=True))
        row3.addWidget(b_reset)
        h3 = QLabel(tr("Clic gauche : tourner · molette : zoom · clic milieu (ou Ctrl + clic) : déplacer"))
        h3.setStyleSheet(css("color:#7f88b5;"))
        row3.addWidget(h3, 1)
        v3.addLayout(row3)
        self.gl = None
        self.tabs.addTab(self.w3d, tr("3D"))
        self.tabs.currentChanged.connect(lambda i: self._plot3d() if i == 1 else None)
        l3.addWidget(self.tabs, 1)
        l3.addWidget(self.msg)

        # --- 4. position de référence (correction d'orientation, enregistrée avec la calibration)
        self.orient = None                      # C.Orientation ou None
        g4 = QGroupBox(tr("4. Position de référence (orientation du logger)"))
        g4.setToolTip(tr(
            "Repère choisi pour les voies calibrées : placez le curseur (ou entrez l'instant) où le logger est "
            "dans la position de référence, puis « Définir ». La correction est enregistrée dans le fichier de "
            "calibration et s'applique à tous les enregistrements faits avec ce logger."))
        self.ref_t = QDoubleSpinBox(decimals=2, minimum=0, maximum=1e8, suffix=" s")
        self.ref_t.setValue(float(getattr(ctx, "cursor", 0.0) or 0.0))
        self.ref_t.setToolTip(tr("Instant de la référence dans les données choisies en 1 (médiane sur ± 0,5 s)"))
        b_cur = QPushButton(tr("Curseur"))
        b_cur.setToolTip(tr("Instant du curseur de l'enregistrement ouvert"))
        b_cur.clicked.connect(lambda: self.ref_t.setValue(float(getattr(self.ctx, "cursor", 0.0) or 0.0)))
        self.ref_follow = QCheckBox(tr("Suivre le curseur"))
        self.ref_follow.setToolTip(tr("L'instant suit le curseur de la fenêtre principale (la fenêtre de "
                                      "calibration reste ouverte : placez le curseur, puis « Définir »)"))
        self.ref_follow.setChecked(True)
        ctx.cursorMoved.connect(self._cursor_moved)
        ctx.recordingClosed.connect(self.close)
        self.ref_mode = QComboBox()
        for key, lbl in C.REF_MODES:
            self.ref_mode.addItem(tr(lbl), key)
        self.ref_mode.setToolTip(tr("À plat : la pesanteur de la référence devient l'axe Z, le cap réel est gardé. "
                                    "Tout à zéro : en plus, le cap de X à la référence devient 0 (magnétomètre "
                                    "calibré nécessaire)."))
        self.b_ref = QPushButton(tr("Définir la position de référence"))
        self.b_ref.clicked.connect(self.set_reference)
        self.b_ref_clear = QPushButton(tr("Retirer"))
        self.b_ref_clear.clicked.connect(self.clear_reference)
        self.ref_lbl = QLabel()
        self.ref_lbl.setWordWrap(True)
        l4 = QHBoxLayout(g4)
        l4.addWidget(QLabel(tr("Instant")))
        l4.addWidget(self.ref_t)
        l4.addWidget(b_cur)
        l4.addWidget(self.ref_follow)
        l4.addWidget(self.ref_mode)
        l4.addWidget(self.b_ref)
        l4.addWidget(self.b_ref_clear)
        l4.addWidget(self.ref_lbl, 1)

        # --- boutons
        b_run = QPushButton(tr("Calculer"))
        b_run.setDefault(True)
        b_run.clicked.connect(self.run)
        self.b_check = QPushButton(tr("Tracer ces données avec la calibration"))
        self.b_check.setToolTip(tr("Trace TOUTES les données choisies en 1 (source, période) et 2 (voies), sans et "
                                   "avec la calibration actuelle (calculée ou chargée), sans la recalculer"))
        self.b_check.clicked.connect(self.check_data)
        self.b_save = QPushButton(tr("Enregistrer la calibration…"))
        self.b_save.clicked.connect(self.save)
        b_load = QPushButton(tr("Charger une calibration…"))
        b_load.clicked.connect(self.load)
        self.b_apply = QPushButton(tr("Appliquer à l'enregistrement ouvert"))
        self.b_apply.setToolTip(tr("Crée les voies calibrées « … cal » (voies dérivées : les fichiers ne sont pas "
                                   "modifiés ; mémorisées avec la vue et les layouts)"))
        self.b_apply.clicked.connect(self.apply_to_open)
        b_close = QPushButton(tr("Fermer"))
        b_close.clicked.connect(self.accept)
        bl = QHBoxLayout()
        for b in (b_run, self.b_check, self.b_save, b_load, self.b_apply):
            bl.addWidget(b)
        bl.addStretch()
        bl.addWidget(b_close)
        note = QLabel(tr("Accéléromètre et magnétomètre : calibration statique (offset + gain par axe) ou "
                         "dynamique (ellipsoïde, avec l'alignement des axes). Fichier de calibration : positions "
                         "immobiles détectées (méthode multi-positions) et gyroscope complet (offset, gains, axes) "
                         "d'après les rotations entre positions. Accéléromètre : moments calmes (statique) ou tout "
                         "le signal (dynamique) ; magnétomètre : tout le signal ; orientations équilibrées ; "
                         "gyroscope : offset (médiane aux moments immobiles)."))
        note.setWordWrap(True)
        note.setStyleSheet(css("color:#7f88b5;"))

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(g1, 1)
        top.addWidget(g2, 1)
        lay.addLayout(top)
        lay.addWidget(g3, 1)
        lay.addWidget(g4)
        lay.addWidget(note)
        lay.addLayout(bl)
        self.resize(1150, 760)
        self._fill_channels()
        self._load_applied()
        self._update_buttons()

    def _cursor_moved(self, t):
        if self.ref_follow.isChecked() and self.src_rec is self.ctx.rec:
            self.ref_t.setValue(float(t))

    def _load_applied(self):
        """Calibration déjà appliquée à l'enregistrement ouvert (voies « … cal ») : rechargée."""
        if self.ctx.rec is None:
            return
        items = [(l.name, l.traces[0].spec) for l in self.ctx.lanes if l.traces]
        cals = C.cals_from_specs(items)
        if not cals:
            return
        self.cals = cals
        self.failed = {}
        self.orient = C.orientation_from_specs(items)
        # voies d'entrée EXACTES (groupe/voie) des voies « … cal » : un même nom peut exister
        # dans plusieurs groupes
        self._applied_keys = {}
        for _n, sp in items:
            if isinstance(sp, dict) and sp.get("op") == "imucal" and len(sp.get("args", [])) == 3:
                keys = [a.get("key", "") for a in sp["args"]]
                names = [k.split("/", 1)[-1] for k in keys]
                for kind, cal in cals.items():
                    if list(cal.channels) == names:
                        self._applied_keys.setdefault(kind, keys)
        self.source_path = ""
        n = self._sample_open()
        self.msg.setText(tr("Calibration appliquée à l'enregistrement rechargée") + " : "
                         + ", ".join(tr(dict((a, b) for a, b, _p in SENSORS).get(k, k)) for k in cals)
                         + ". " + self._sample_text(n)
                         + tr("« Calculer » pour la refaire, « Appliquer » pour la remplacer."))
        self._show()

    def _open_channels(self, cal):
        """Voies X, Y, Z de la calibration dans l'enregistrement ouvert (mêmes noms), ou None."""
        if self.ctx.rec is None:
            return None
        from snoopy.plugin import channel_key
        keys = getattr(self, "_applied_keys", {}).get(cal.kind)
        if keys:
            byk = {channel_key(c): c for c in self.ctx.rec.channels}
            if all(k in byk for k in keys):
                return [byk[k] for k in keys]
        by = {c.name: c for c in self.ctx.rec.channels}
        return [by[n] for n in cal.channels] if all(n in by for n in cal.channels) else None

    def _sample_open(self, channels_of=None):
        """Graphes d'une calibration rechargée : données (enregistrement ouvert par défaut ; blocs
        répartis, période choisie), corrigées par cette calibration, SANS la recalculer.
        Renvoie le nombre de capteurs vus."""
        self.points = {}
        if channels_of is None:
            if self.ctx.rec is None:
                return 0
            channels_of = self._open_channels
        if not self.cals:
            return 0
        pd = QProgressDialog(tr("Lecture des données…"), tr("Annuler"), 0, 1000, self)
        pd.setWindowModality(Qt.WindowModal)
        pd.setMinimumDuration(400)
        pd.setAutoReset(False)
        pd.setAutoClose(False)
        cancelled = [False]
        pd.canceled.connect(lambda: cancelled.__setitem__(0, True))

        def prog(f):
            pd.setValue(min(999, int(1000 * f)))
            QApplication.processEvents()
        self._read_info = {}
        try:
            self.points = C.sample_points(self.cals, channels_of, self.t0.value() * 60,
                                          self.t1.value() * 60 or None, cancel=lambda: cancelled[0],
                                          progress=prog, info=self._read_info)
        except Exception:  # noqa: BLE001 — graphes seulement : la calibration reste chargée
            self.points = {}
        self._close_progress(pd)
        return len(self.points)

    def _sample_text(self, n):
        if n:
            names0 = {k: tr(lbl) for k, lbl, _p in SENSORS}
            read = ", ".join(f"{names0.get(k, k)} {_dur(n_s)}" + (f" ({n_p} {tr('points tracés')})" if n_p < n_s else "")
                             for k, (n_s, n_p) in getattr(self, "_read_info", {}).items())
            txt = (tr("Toutes les données de la période passées dans la calibration (sans la recalculer), "
                      "une médiane par seconde : brutes en gris, calibrées en couleur") + (f" — {read}" if read else "")
                   + ". ")
            # la calibration convient-elle À CES DONNÉES ? écart à la sphère et centre du nuage corrigé
            names = {k: tr(lbl) for k, lbl, _p in SENSORS}
            fit = []
            for k, cal in self.cals.items():
                pts = self.points.get(k)
                if k == "gyro" or pts is None or len(pts) < 10:
                    continue
                w = cal.apply(pts)
                nrm = float(cal.norm or 1.0)
                r = np.linalg.norm(w, axis=1) / nrm
                r = r[np.isfinite(r)]
                # écart ROBUSTE (quelques pics ne le gonflent pas) : écart-type équivalent de l'IQR
                q1, q3 = np.percentile(r, [25, 75])
                dev = 100 * float(q3 - q1) / 1.349
                far = 100 * float(np.mean(np.abs(r - 1) > 0.5))           # points loin de la sphère
                ctr = 100 * float(np.linalg.norm(np.median(w, axis=0) if k == "mag" else np.zeros(3))) / nrm
                fit.append(f"{names.get(k, k)} : {tr('écart à la sphère')} {dev:.1f} %"
                           + (f", {tr('centre décalé de')} {ctr:.0f} %" if k == "mag" else "")
                           + (f", {far:.0f} % {tr('des points à plus de 50 % de la sphère')}" if far >= 1 else ""))
            if fit:                                  # simple information : les graphes sont toujours tracés
                txt += tr("Sur ces données") + " : " + " ; ".join(fit) + ". "
            return txt
        return tr("Voies de la calibration absentes des données choisies : pas de graphe.") + " " \
            if self.cals else ""

    def _data_channels(self, cal):
        """Voies X, Y, Z d'une calibration dans les données choisies en 1 : mêmes noms que
        celles de la calibration, sinon celles choisies en 2."""
        chans = self._channels()
        if self.src_rec is self.ctx.rec:
            ch = self._open_channels(cal)
            if ch:
                return ch
        by = {c.name: c for c in chans}
        if all(n in by for n in cal.channels):
            return [by[n] for n in cal.channels]
        return self._picked(cal.kind)

    def check_data(self):
        """Données choisies (1 : source et période ; 2 : voies) passées dans la calibration
        actuelle, sans la recalculer."""
        if not self.cals or self.src_rec is None:
            return
        self.failed = {}
        n = self._sample_open(self._data_channels)
        a, b = self.t0.value(), self.t1.value()
        per = f"{a:g} – {b:g} min" if b else f"{a:g} min – {tr('fin')}"
        src = tr("enregistrement ouvert") if self.src_rec is self.ctx.rec else os.path.basename(
            getattr(self.src_rec, "path", "") or "")
        self.msg.setText(f"{tr('Données tracées')} : {src}, {per}. " + self._sample_text(n))
        self._show()

    # ------------------------------------------------------------------ source / voies
    def _source_changed(self, *_):
        if self.r_data.isChecked():
            self.src_rec = self.ctx.rec
        elif self.path.text():
            self._load_source(self.path.text())
        else:
            self.src_rec = None
        self._fill_channels()

    def _pick_file(self):
        from snoopy.plugin import recording_dir as current_rec_dir
        p, _ = QFileDialog.getOpenFileName(self, tr("Fichier de calibration"), current_rec_dir(),
                                           "EXP / EDF (*.exp *.edf)")
        if p:
            self.path.setText(p)
            self.r_file.setChecked(True)
            self._load_source(p)
            self._fill_channels()

    def _load_source(self, path):
        from snoopy.plugin import open_recording
        try:
            self.src_rec = open_recording(path)
        except Exception as e:      # noqa: BLE001
            self.src_rec = None
            QMessageBox.warning(self, self.windowTitle(), f"{path}\n\n{e}")

    def _channels(self):
        rec = self.src_rec
        return list(rec.channels) if rec is not None else []

    def _fill_channels(self):
        from snoopy.plugin import channel_key
        chans = self._channels()
        names = [c.name for c in chans]
        for k, _lbl, pat in SENSORS:
            guess = guess_axes(names, pat)
            for co, g in zip(self.combos[k], guess):
                co.blockSignals(True)
                co.clear()
                co.addItem("—", None)
                for c in chans:
                    co.addItem(f"{c.name} ({c.group.name}, {c.fs:g} Hz)", channel_key(c))
                gk = next((channel_key(c) for c in chans if c.name == g), None) if g else None
                co.setCurrentIndex(max(0, co.findData(gk)) if gk else 0)
                co.blockSignals(False)
            self.use[k].setChecked(all(guess))
        self._update_buttons()

    def _combo_changed(self, k):
        """Les 3 voies d'un capteur choisies à la main : le capteur est coché (et décoché si
        on remet « — »)."""
        names = [co.currentData() for co in self.combos[k]]
        self.use[k].setChecked(None not in names)

    def _picked(self, k):
        """3 voies choisies pour le capteur k (ou None)."""
        if not self.use[k].isChecked():
            return None
        names = [co.currentData() for co in self.combos[k]]
        if None in names or len(set(names)) < 3:
            return None
        from snoopy.plugin import channel_key
        by = {channel_key(c): c for c in self._channels()}
        if any(n not in by for n in names):
            return None
        chans = [by[n] for n in names]
        if len({c.fs for c in chans}) > 1:
            return None
        return chans

    def _update_buttons(self):
        self.b_save.setEnabled(bool(self.cals))
        self.b_check.setEnabled(bool(self.cals) and self.src_rec is not None)
        self.b_apply.setEnabled(bool(self.cals) and self.ctx.rec is not None)
        self.b_ref.setEnabled("acc" in self.cals and self.src_rec is not None)
        self.b_ref_clear.setEnabled(self.orient is not None)
        self.show_ref3.setEnabled(self.orient is not None)
        o = self.orient
        if o is None:
            self.ref_lbl.setText(tr("Aucune : axes du capteur"))
            return
        r, p, y = o.angles()
        mode = dict(C.REF_MODES).get(o.mode, o.mode)
        src = os.path.basename(o.source) if o.source else ""
        self.ref_lbl.setText(f"{tr(mode)} — {tr('correction')} : roll {r:.1f}°, pitch {p:.1f}°, yaw {y:.1f}°"
                             f" ({tr('référence')} {o.time:.1f} s{', ' + src if src else ''})")

    # ------------------------------------------------------------------ position de référence
    def _ref_channels(self, cal):
        """Voies X, Y, Z d'une calibration dans les données choisies en 1 (mêmes noms, sinon
        les voies choisies)."""
        rec = self.src_rec
        if rec is None or cal is None:
            return None
        by = {c.name: c for c in rec.channels}
        if all(n in by for n in cal.channels):
            return [by[n] for n in cal.channels]
        return self._picked(cal.kind)

    def set_reference(self):
        if "acc" not in self.cals or self.src_rec is None:
            return
        mode = self.ref_mode.currentData()
        try:
            o = C.reference_orientation(self.cals, self._ref_channels, self.ref_t.value(), mode,
                                        getattr(self.src_rec, "path", "") or "")
        except ValueError as e:
            QMessageBox.warning(self, self.windowTitle(), tr(str(e)))
            return
        self.orient = o
        text = tr("Position de référence définie") + ". "
        if mode == "full" and o.mag is None:
            text += tr("Pas de magnétomètre calibré : le cap n'est pas mis à zéro (= à plat).") + " "
        self.msg.setText(text + tr("« Enregistrer » la garde dans le fichier de calibration ; « Appliquer » "
                                   "l'utilise pour les voies « … cal »."))
        self._update_buttons()

    def clear_reference(self):
        self.orient = None
        self._update_buttons()

    # ------------------------------------------------------------------ calcul
    def run(self):
        if self.src_rec is None:
            QMessageBox.information(self, self.windowTitle(), tr("Choisissez le fichier de calibration."))
            return
        sel = {k: self._picked(k) for k, *_ in SENSORS}
        if not any(sel.values()):
            why = []
            for k, lbl, _p in SENSORS:
                names = [co.currentData() for co in self.combos[k]]
                if None not in names:
                    if len(set(names)) < 3:
                        why.append(f"{tr(lbl)} : {tr('trois voies différentes sont nécessaires')}")
                    else:
                        why.append(f"{tr(lbl)} : {tr('les trois voies doivent avoir la même fréquence')}")
            QMessageBox.information(self, self.windowTitle(),
                                    tr("Choisissez les trois voies (X, Y, Z, même fréquence) d'au moins un capteur.")
                                    + ("\n\n" + "\n".join(why) if why else ""))
            return
        t0 = self.t0.value() * 60
        t1 = self.t1.value() * 60 or None
        pd = QProgressDialog(tr("Lecture des données…"), tr("Annuler"), 0, 1000, self)
        pd.setWindowModality(Qt.WindowModal)
        pd.setMinimumDuration(300)
        pd.setAutoReset(False)
        pd.setAutoClose(False)
        cancelled = [False]                            # seulement un vrai clic sur Annuler
        pd.canceled.connect(lambda: cancelled.__setitem__(0, True))

        def prog(f):
            pd.setValue(min(999, int(1000 * f)))
            QApplication.processEvents()
        mag_norm = self.field.value() or 1.0
        try:
            res = C.calibrate_recording(sel["acc"], sel["mag"], sel["gyro"], t0, t1,
                                        "file" if self.r_file.isChecked() else "data", mag_norm,
                                        "µT" if self.field.value() else "", cancel=lambda: cancelled[0],
                                        progress=prog,
                                        method={k: m.currentData() for k, m in self.methods.items()})
        except ValueError as e:
            self._close_progress(pd)
            QMessageBox.warning(self, self.windowTitle(), tr(str(e)))
            return
        self._close_progress(pd)
        if cancelled[0]:
            return
        QApplication.processEvents()                 # fenêtre de progression fermée tout de suite
        failed = res.get("info", {}).get("failed", {})
        if failed:                                   # capteur(s) non calibré(s) : dit lequel et pourquoi
            lbl = {k: tr(name) for k, name, _p in SENSORS}
            QMessageBox.warning(self, self.windowTitle(),
                                "\n\n".join(f"{lbl.get(k, k)} : {tr(m)}" for k, m in failed.items())
                                + ("\n\n" + tr("Les autres capteurs sont calibrés.")
                                   if any(isinstance(v, C.SensorCal) for v in res.values()) else ""))
        self.cals = {k: v for k, v in res.items() if isinstance(v, C.SensorCal)}
        self.failed = dict(failed)
        had_ref = self.orient is not None
        self.orient = None                           # prise avec l'ancienne calibration : à redéfinir
        self.source_path = getattr(self.src_rec, "path", "")
        info = res.get("info", {})
        # graphes : les points réellement utilisés par le calcul (pas de 2e lecture du fichier)
        self.points = dict(info.get("points", {}))
        extra = f" · {tr('moments immobiles')} : {100 * info['still_fraction']:.0f} %" if "still_fraction" in info else ""
        if info.get("acc_all"):
            extra = f" · {tr('accéléromètre : tout le signal (médianes sur 1 s)')}"
            if "positions" in info:
                extra += f" · {info['positions']} {tr('positions immobiles (gyroscope)')}"
        elif "positions" in info:
            extra = f" · {info['positions']} {tr('positions immobiles (méthode multi-positions)')}"
        elif self.r_file.isChecked():
            extra += f" · {tr('pas assez de positions immobiles nettes : méthode par fenêtres')}"
        text = (f"{tr('Calibration calculée')} ({tr('fichier de calibration') if self.r_file.isChecked() else tr('données collectées')})"
                f"{extra}")
        low = [tr(lbl) for k, lbl, _p in SENSORS
               if k in self.cals and k != "gyro" and np.isfinite(self.cals[k].coverage) and self.cals[k].coverage < LOW_COVERAGE]
        if low:
            text += ("<br><span style='color:#e0af68'>⚠ " + ", ".join(low) + " : "
                     + tr("peu d'orientations vues : la norme est corrigée, mais l'offset de chaque axe ne se "
                          "distingue pas d'une différence de gain entre axes (offsets par axe peu fiables). Pour "
                          "une calibration complète : fichier de calibration (boîtier tourné sur ses 6 faces).")
                     + "</span>")
        bad = [tr(lbl) for k, lbl, _p in SENSORS if k in self.failed and k in self.points]
        if bad:
            text += ("<br><span style='color:#f7768e'>✗ " + ", ".join(bad) + " : "
                     + tr("non calibré ; ses points bruts sont affichés (centrés sur le milieu de leur étendue) "
                          "pour voir les orientations couvertes et les points aberrants.")
                     + "</span>")
        if had_ref:
            text += "<br>" + tr("Position de référence retirée (calibration recalculée) : redéfinissez-la.")
        self.msg.setText(text)
        self._show()

    @staticmethod
    def _close_progress(pd):
        """Ferme vraiment la fenêtre de progression : reset() arrête son minuteur d'affichage
        différé (sans quoi elle réapparaît, figée à 99 %), puis elle est détruite."""
        try:
            pd.canceled.disconnect()
        except (RuntimeError, TypeError):
            pass
        pd.reset()
        pd.hide()
        pd.deleteLater()
        QApplication.processEvents()

    # ------------------------------------------------------------------ affichage
    def _show(self):
        names = {k: tr(lbl) for k, lbl, _p in SENSORS}
        fail = {k: m for k, m in self.failed.items() if k not in self.cals}
        self.table.setRowCount(len(self.cals) + len(fail))
        for r, (k, m) in enumerate(fail.items(), len(self.cals)):
            for c, v in enumerate([names.get(k, k), tr("Échec")] + ["—"] * 4
                                  + [str(len(self.points.get(k, ())))]):
                it = QTableWidgetItem(v)
                it.setToolTip(tr(m))
                if c == 1:
                    it.setForeground(pg.mkColor(ink("#f7768e")))
                self.table.setItem(r, c, it)
        for r, (k, cal) in enumerate(self.cals.items()):
            M = np.asarray(cal.matrix)
            gains = np.linalg.norm(M, axis=1)
            full_gyro = k == "gyro" and not np.allclose(M, np.eye(3))
            if k != "gyro":
                err = f"{cal.error_before:.1f} % → {cal.error_after:.2f} %"
            elif full_gyro:
                err = f"{cal.error_before:.2f}° → {cal.error_after:.2f}° ({tr('pesanteur prévue')})"
            else:
                err = f"{tr('biais retiré')} : {cal.error_before:.3g} {cal.unit}"
            vals = [names[k], tr(cal.method), ", ".join(f"{v:.4g}" for v in cal.offset),
                    ", ".join(f"{v:.4g}" for v in gains) if (k != "gyro" or full_gyro) else "—",
                    f"{100 * cal.coverage:.0f} %" if np.isfinite(cal.coverage) else "—",
                    err, str(cal.n_points) + (f"  ({cal.n_outliers} {tr('aberrants retirés')})"
                                              if getattr(cal, "n_outliers", 0) else "")]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                it.setToolTip(v)
                low = np.isfinite(cal.coverage)
                if (c == 1 and k != "gyro" and low and cal.method == C.MODELS["diag"]
                        and cal.coverage < C.COV_DIAG):
                    it.setForeground(Qt.darkYellow)
                    it.setToolTip(tr("Peu d'orientations vues : les gains des axes peu vus ne sont pas mesurables ; "
                                     "ils sont rapprochés du gain moyen"))
                elif (c == 1 and k != "gyro" and low and cal.method == C.MODELS["full"]
                        and cal.coverage < C.COV_FULL):
                    it.setForeground(Qt.darkYellow)
                    it.setToolTip(tr("Dynamique avec peu d'orientations vues : l'alignement des axes est mal "
                                     "déterminé ; préférez la méthode statique"))
                if c == 5 and full_gyro:
                    it.setToolTip(tr("Écart moyen entre la pesanteur prévue par le gyroscope (rotation intégrée "
                                     "entre deux positions) et celle mesurée par l'accéléromètre"))
                self.table.setItem(r, c, it)
        cur = self.show_sensor.currentData()
        self.show_sensor.blockSignals(True)
        self.show_sensor.clear()
        for k in ("acc", "mag", "gyro"):
            if k in self.cals and (k != "gyro" or len(self.points.get(k, ()))):
                self.show_sensor.addItem(names[k], k)
            elif k in self.failed and len(self.points.get(k, ())):
                self.show_sensor.addItem(f"{names[k]} ({tr('brut, non calibré')})", k)
        self.show_sensor.setCurrentIndex(max(0, self.show_sensor.findData(cur)))
        self.show_sensor.blockSignals(False)
        self._plot()
        self._update_buttons()

    def _view(self, k):
        """(calibration ou None, points, points bruts centrés, rayon) du capteur `k`, ou None.
        Capteur non calibré (ajustement impossible) : ses points bruts, centrés sur le milieu de
        leur étendue (pas de centre de sphère connu), rayon = norme médiane."""
        pts = self.points.get(k)
        cal = self.cals.get(k)
        if k == "gyro":                                            # pas de sphère : valeurs telles quelles
            if pts is None or not len(pts):
                return None
            return cal, pts, pts, float(np.percentile(np.abs(pts), 99)) * 1.2 or 1.0
        if cal is None:
            if k not in self.failed or pts is None or not len(pts):
                return None
            raw = pts - (np.min(pts, axis=0) + np.max(pts, axis=0)) / 2
            return None, pts, raw, float(np.median(np.linalg.norm(raw, axis=1))) or 1.0
        nrm = float(cal.norm or 1.0)
        raw = None
        if pts is not None and len(pts):
            raw = pts - np.asarray(cal.offset)                     # brut centré (même échelle si 1 g)
            if k == "mag" and cal.norm:
                raw = raw * nrm / (np.median(np.linalg.norm(raw, axis=1)) or 1)
        return cal, pts, raw, nrm

    def _plot(self, *_):
        k = self.show_sensor.currentData()
        self.hist.clear()
        for p, _a, _b in self.plots:
            p.clear()
        v = self._view(k)
        if v is None:
            return
        cal, pts, raw, nrm = v
        if k == "gyro":
            self._plot_gyro(cal, pts)
            return
        self.hist.setLabel("bottom", tr("norme / norme visée"))
        self.hist.setTitle(None)
        posn = self.points.get(f"{k}_positions") if cal is not None else None
        col = ink("#ff9e64") if k == "acc" else ink("#7aa2f7")
        grey = (150, 150, 160, 160)
        th = np.linspace(0, 2 * np.pi, 200)
        if pts is not None and len(pts):
            raw_n = np.linalg.norm(pts if cal is not None else raw, axis=1)
            raw_n = raw_n / (np.median(raw_n) or 1)                # brut : norme relative (unités quelconques)
            edges = np.linspace(min(0.5, np.percentile(raw_n, 1)), max(1.5, np.percentile(raw_n, 99)), 80)
            series = [(raw_n, grey if cal is not None else col)]
            if cal is not None:
                series.append((np.linalg.norm(cal.apply(pts), axis=1) / nrm, col))
            for v_, c_ in series:
                h, e = np.histogram(v_, edges)
                self.hist.plot(e, h, stepMode="center", pen=pg.mkPen(c_, width=1.5))
            self.hist.addItem(pg.InfiniteLine(1.0, angle=90, pen=pg.mkPen(ink("#9ece6a"), width=1.5)))
        for p, a, b in self.plots:
            if pts is not None and len(pts):
                # beaucoup de points : petits et transparents (la densité reste lisible)
                sz = 3 if len(pts) <= 5000 else 2
                al = 90 if len(pts) <= 5000 else 40
                cc = pg.mkColor(col)
                cc.setAlpha(255 if len(pts) <= 5000 else 110)
                p.plot(raw[:, a], raw[:, b], pen=None, symbol="o", symbolSize=sz,
                       symbolBrush=pg.mkBrush(150, 150, 160, al) if cal is not None else pg.mkBrush(cc),
                       symbolPen=None)
                if cal is not None:
                    w = cal.apply(pts)
                    p.plot(w[:, a], w[:, b], pen=None, symbol="o", symbolSize=sz,
                           symbolBrush=pg.mkBrush(cc), symbolPen=None)
            if posn is not None and len(posn):
                wp = cal.apply(posn)
                p.plot(wp[:, a], wp[:, b], pen=None, symbol="o", symbolSize=9,
                       symbolBrush=pg.mkBrush(col), symbolPen=pg.mkPen("w", width=1))
            p.plot(nrm * np.cos(th), nrm * np.sin(th),
                   pen=pg.mkPen(ink("#9ece6a"), width=1.5, style=Qt.SolidLine if cal is not None else Qt.DashLine))
        if self.tabs.currentIndex() == 1:
            self._plot3d()

    def _plot_gyro(self, cal, pts):
        """Gyroscope : distribution de chaque axe aux moments immobiles, brute (tirets) et
        corrigée (trait plein, centrée sur 0 si l'offset est bon) ; projections des mêmes points."""
        unit = (cal.unit if cal is not None else "") or ""
        self.hist.setLabel("bottom", f"{tr('vitesse angulaire aux moments immobiles')} ({unit})" if unit
                           else tr("vitesse angulaire aux moments immobiles"))
        w = cal.apply(pts) if cal is not None else None
        allv = pts if w is None else np.vstack([pts, w])
        lo, hi = np.percentile(allv, 0.5), np.percentile(allv, 99.5)
        pad = 0.05 * (hi - lo or 1.0)
        edges = np.linspace(min(lo, 0) - pad, max(hi, 0) + pad, 90)
        axc = tuple(ink(axis_colors()[a]) for a in "xyz")      # X rouge, Y vert, Z bleu (partout)
        self.hist.setTitle(tr("X rouge · Y vert · Z bleu · tirets : brut · plein : corrigé"),
                           size="9pt")
        for i in range(3):
            h, e = np.histogram(pts[:, i], edges)
            self.hist.plot(e, h, stepMode="center", pen=pg.mkPen(axc[i], width=1.2, style=Qt.DashLine))
            if w is not None:
                h, e = np.histogram(w[:, i], edges)
                self.hist.plot(e, h, stepMode="center", pen=pg.mkPen(axc[i], width=2))
        self.hist.addItem(pg.InfiniteLine(0.0, angle=90, pen=pg.mkPen(ink("#e0af68"), width=1.5)))
        cc = pg.mkColor(ink("#bb9af7"))
        for p, a, b in self.plots:
            p.plot(pts[:, a], pts[:, b], pen=None, symbol="o", symbolSize=3,
                   symbolBrush=pg.mkBrush(150, 150, 160, 120), symbolPen=None)
            if w is not None:
                p.plot(w[:, a], w[:, b], pen=None, symbol="o", symbolSize=3, symbolBrush=pg.mkBrush(cc), symbolPen=None)
            for ang in (0, 90):
                p.addItem(pg.InfiniteLine(0.0, angle=ang, pen=pg.mkPen(ink("#e0af68"), width=1)))
        if self.tabs.currentIndex() == 1:
            self._plot3d()

    # ------------------------------------------------------------------ 3D
    def _make_gl(self):
        """Vue 3D (OpenGL) créée au premier affichage ; message à la place si OpenGL manque."""
        try:
            import pyqtgraph.opengl as gl
            w = gl.GLViewWidget()
            w.setBackgroundColor(self.palette().color(self.backgroundRole()))
            w.setMinimumHeight(260)
        except Exception as e:      # noqa: BLE001
            w, gl = QLabel(f"{tr('Vue 3D indisponible (OpenGL)')} : {e}"), None
        self.w3d.layout().addWidget(w, 1)
        self.gl, self._gl_mod, self._gl_items, self._gl_norm = w, gl, [], None

    def _plot3d(self, *_, reset=False):
        if self.tabs.currentIndex() != 1:
            return
        if self.gl is None:
            self._make_gl()
        gl = self._gl_mod
        if gl is None:
            return
        for it in self._gl_items:
            self.gl.removeItem(it)
        self._gl_items = []
        k = self.show_sensor.currentData()
        v = self._view(k)
        if v is None:
            return
        cal, pts, raw, nrm = v
        posn = self.points.get(f"{k}_positions") if cal is not None else None
        col = pg.mkColor(ink({"acc": "#ff9e64", "gyro": "#bb9af7"}.get(k, "#7aa2f7")))
        rgba = np.array(col.getRgbF(), np.float32)

        def add(it):
            self.gl.addItem(it)
            self._gl_items.append(it)
        # position de référence : points calibrés exprimés dans le repère choisi (R · w)
        R = np.asarray(self.orient.matrix, np.float64) if self.orient is not None and k != "gyro" else None
        in_ref = R is not None and self.show_ref3.isChecked()

        def turn(w):
            return w @ R.T if in_ref else w
        many = pts is not None and len(pts) > 5000
        sz = 2.5 if many else 4.0
        if pts is not None and len(pts):
            if self.show_raw3.isChecked():                             # brut centré, même échelle que la 2D
                if cal is None:                                        # non calibré : en couleur
                    c = rgba.copy()
                    c[3] = 0.55 if many else 1.0
                else:
                    c = (0.6, 0.6, 0.65, 0.25 if many else 0.5)
                add(gl.GLScatterPlotItem(pos=raw.astype(np.float32), size=sz, pxMode=True, color=tuple(c)))
            if cal is not None and self.show_cal3.isChecked():
                c = rgba.copy()
                c[3] = 0.55 if many else 1.0
                add(gl.GLScatterPlotItem(pos=turn(cal.apply(pts)).astype(np.float32), size=sz, pxMode=True,
                                         color=tuple(c)))
        if posn is not None and len(posn) and self.show_cal3.isChecked():
            add(gl.GLScatterPlotItem(pos=turn(cal.apply(posn)).astype(np.float32), size=11, pxMode=True,
                                     color=(1, 1, 1, 1)))
        if self.show_sph3.isChecked() and k != "gyro":              # sphère visée : méridiens et parallèles
            g = pg.mkColor(ink("#9ece6a")).getRgbF()
            t = np.linspace(0, 2 * np.pi, 120)
            for lat in np.radians([-60, -30, 0, 30, 60]):
                pos = np.c_[np.cos(lat) * np.cos(t), np.cos(lat) * np.sin(t), np.full_like(t, np.sin(lat))] * nrm
                add(gl.GLLinePlotItem(pos=pos.astype(np.float32), color=(*g[:3], 0.45 if lat else 0.8), width=1,
                                      antialias=True))
            for lon in np.radians(np.arange(0, 180, 30)):
                pos = np.c_[np.cos(t) * np.cos(lon), np.cos(t) * np.sin(lon), np.sin(t)] * nrm
                add(gl.GLLinePlotItem(pos=pos.astype(np.float32), color=(*g[:3], 0.45), width=1, antialias=True))
        # axes X (rouge), Y (vert), Z (bleu), un peu plus longs que la sphère, avec leur nom
        for i, c in enumerate((*pg.mkColor(axis_colors()[a]).getRgbF()[:3], 1.0) for a in "xyz"):
            e = np.zeros((2, 3), np.float32)
            e[1, i] = 1.3 * nrm
            add(gl.GLLinePlotItem(pos=e, color=c, width=2, antialias=True))
            try:
                add(gl.GLTextItem(pos=e[1] * 1.05, text=AXES[i], color=tuple(int(255 * x) for x in c)))
            except Exception:       # noqa: BLE001  (anciennes versions de pyqtgraph : pas de texte)
                pass
        if R is not None:
            # l'AUTRE repère en trait fin : axes du capteur vus dans la référence (colonnes de R),
            # ou axes de la référence vus dans le capteur (lignes de R)
            other = R if in_ref else R.T
            tag = tr("capteur") if in_ref else tr("réf.")
            for i, a in enumerate("xyz"):
                c = (*pg.mkColor(axis_colors()[a]).getRgbF()[:3], 0.9)
                e = np.zeros((2, 3), np.float32)
                e[1] = other[:, i] * 1.15 * nrm
                add(gl.GLLinePlotItem(pos=e, color=c, width=1, antialias=True))
                try:
                    add(gl.GLTextItem(pos=e[1] * 1.08, text=f"{AXES[i]} {tag}",
                                      color=tuple(int(255 * x) for x in c)))
                except Exception:   # noqa: BLE001
                    pass
            # flèche blanche, mesurée à l'instant de référence : accéléromètre -> la verticale
            # (pesanteur ; au repos l'accéléromètre mesure le Haut) ; magnétomètre -> le NORD
            # magnétique (composante horizontale du champ, perpendiculaire à la verticale)
            g0, label = None, ""
            up = None if self.orient.acc is None else np.asarray(self.orient.acc, np.float64)
            if up is not None and np.linalg.norm(up) > 0:
                up = up / np.linalg.norm(up)
            if k == "acc" and up is not None:
                g0, label = up, tr("Verticale (pesanteur, réf.)")
            elif k == "mag" and self.orient.mag is not None and up is not None:
                m = np.asarray(self.orient.mag, np.float64)
                h = m - np.dot(m, up) * up
                if np.linalg.norm(h) > 1e-9:
                    g0, label = h / np.linalg.norm(h), tr("Nord magnétique (réf.)")
            if g0 is not None:
                g0 = turn(g0) * nrm
                add(gl.GLLinePlotItem(pos=np.array([[0, 0, 0], g0], np.float32), color=(1, 1, 1, 1), width=3,
                                      antialias=True))
                add(gl.GLScatterPlotItem(pos=g0[None].astype(np.float32), size=12, pxMode=True,
                                         color=(1, 1, 1, 1)))
                try:
                    add(gl.GLTextItem(pos=g0 * 1.12, text=label, color=(255, 255, 255, 255)))
                except Exception:   # noqa: BLE001
                    pass
        if reset or self._gl_norm != nrm:                           # caméra : la sphère entière en vue
            self._gl_norm = nrm
            self._fit_camera()
            QTimer.singleShot(60, self._fit_camera)                 # une fois la vue à sa taille réelle
        self.gl.update()

    def _fit_camera(self):
        """Recul de la caméra pour voir toute la sphère (champ de vision horizontal : une vue
        large et basse demande de reculer d'autant)."""
        if self._gl_mod is None or self._gl_norm is None:
            return
        fov = np.radians(float(self.gl.opts.get("fov", 60)))
        aspect = max(1.0, self.gl.width() / max(1, self.gl.height()))
        self.gl.setCameraPosition(distance=1.45 * self._gl_norm / np.tan(fov / 2) * aspect, elevation=20, azimuth=45)
        self.gl.opts["center"] = pg.Vector(0, 0, 0)
        self.gl.update()

    # ------------------------------------------------------------------ fichiers
    def save(self):
        if not self.cals:
            return
        from snoopy.plugin import recording_dir as current_rec_dir
        stem = os.path.splitext(os.path.basename(self.source_path or "imu"))[0]
        p, _ = QFileDialog.getSaveFileName(self, tr("Enregistrer la calibration…"),
                                           os.path.join(current_rec_dir(), f"{stem}_IMU calibration.pscalib"),
                                           "SnooPy IMU calibration (*.pscalib)")
        if not p:
            return
        if not p.lower().endswith(".pscalib"):
            p += ".pscalib"
        C.save(p, self.cals, self.source_path, orientation=self.orient)
        self.msg.setText(f"{tr('Calibration enregistrée')} : {p}"
                         + (f" ({tr('avec la position de référence')})" if self.orient is not None else ""))

    def load(self):
        from snoopy.plugin import recording_dir as current_rec_dir
        p, _ = QFileDialog.getOpenFileName(self, tr("Charger une calibration…"), current_rec_dir(),
                                           "SnooPy IMU calibration (*.pscalib)")
        if not p:
            return
        try:
            self.cals, self.orient = C.read(p)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, self.windowTitle(), f"{p}\n\n{tr(str(e))}")
            return
        self.failed = {}
        self.source_path = p
        n = self._sample_open(self._data_channels if self.src_rec is not None else None)
        self.msg.setText(f"{tr('Calibration chargée')} : {p}"
                         + (f" ({tr('avec la position de référence')})" if self.orient is not None else "")
                         + ". " + self._sample_text(n))
        self._show()

    # ------------------------------------------------------------------ application
    def target_channels(self, cal):
        """Voies X, Y, Z de l'enregistrement OUVERT pour une calibration : mêmes noms ; sinon
        (données collectées) les voies choisies."""
        ctx = self.ctx
        by = {c.name: c for c in ctx.rec.channels}
        if all(n in by for n in cal.channels):
            return [by[n] for n in cal.channels]
        if self.r_data.isChecked() and self.src_rec is ctx.rec:
            chans = self._picked(cal.kind)
            if chans:
                return chans
        return None

    def apply_to_open(self):
        from snoopy.plugin import channel_key
        from snoopy.plugin import new_lane as new_lane_from
        ctx = self.ctx
        if ctx.rec is None or not self.cals:
            return
        made, missing = [], []
        for k, cal in self.cals.items():
            chans = self.target_channels(cal)
            if chans is None:
                missing.append(f"{tr(dict((a, b) for a, b, _p in SENSORS)[k])} : {', '.join(cal.channels)}")
                continue
            specs = [{"op": "ch", "key": channel_key(c)} for c in chans]
            after = next((l for l in reversed(ctx.lanes) if l.traces and l.traces[0].spec in specs), None)
            for name, spec in C.calibrated_specs(cal, specs, self.orient):
                old = next((l for l in ctx.lanes if l.name == name and l.traces[0].spec.get("op") == "imucal"), None)
                if old is not None:                         # déjà appliquée : remplacée
                    ctx.remove_lanes([old])
                lane = new_lane_from(ctx, spec, after, name)
                if lane is not None:
                    from snoopy.plugin import acquisition_range
                    r = acquisition_range(lane.traces[0].channel)
                    if r is not None:
                        lane.set_range(*r)
                    made.append(lane)
                    after = lane
        ctx.channelsChanged.emit()
        text = f"{len(made)} {tr('voie(s) calibrée(s) créée(s)')}"
        if missing:
            text += "\n\n" + tr("Voies introuvables dans l'enregistrement ouvert") + " :\n" + "\n".join(missing)
        QMessageBox.information(self, self.windowTitle(), text)


def calibration_dialog(ctx, parent=None):
    """Fenêtre NON MODALE (une seule) : on peut revenir dans la fenêtre principale pendant la
    calibration (déplacer le curseur pour la position de référence, regarder les voies)."""
    d = getattr(parent, "_imucalib_dialog", None)
    try:
        if d is not None and d.isVisible():
            d.raise_()
            d.activateWindow()
            return d
    except RuntimeError:                     # fenêtre détruite
        pass
    d = ImuCalibrationDialog(ctx, parent)
    d.setModal(False)
    d.setAttribute(Qt.WA_DeleteOnClose)
    if parent is not None:
        parent._imucalib_dialog = d
    d.show()
    return d
