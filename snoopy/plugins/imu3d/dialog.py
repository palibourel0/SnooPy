"""Fenêtre de réglages : voies et signes des axes, référence, voies d'angles."""
from __future__ import annotations

import copy

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QMessageBox, QPushButton, QRadioButton, QVBoxLayout)

from snoopy.plugin import fmt_clock, tr

from . import orientation as O
from . import state as S


class OrientationDialog(QDialog):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.st = S.ensure_defaults(app)
        self._before = copy.deepcopy(self.st)          # Annuler : réglages d'avant
        self.setWindowTitle(tr("Orientation 3D (IMU)"))
        self.cands = S.candidates(app)
        lay = QVBoxLayout(self)

        # --- 1. capteurs et axes
        g1 = QGroupBox(tr("1. Capteurs et axes"))
        grid = QGridLayout(g1)
        for c, ax in enumerate(S.AXES):
            grid.addWidget(QLabel(f"<b>{ax}</b>"), 0, 1 + 2 * c)
        self.combos, self.sign_boxes = {}, {}
        self.use_mag = QCheckBox(tr("Magnétomètre (cap)"))
        self.use_gyro = QCheckBox(tr("Gyroscope (fusion)"))
        checks = {"mag": self.use_mag, "gyro": self.use_gyro}
        for r, (k, label) in enumerate((("acc", tr("Accéléromètre")), ("mag", None), ("gyro", None)), start=1):
            grid.addWidget(QLabel(label) if label else checks[k], r, 0)
            cur = self.st.get(k) or [None] * 3
            self.combos[k], self.sign_boxes[k] = [], []
            for c in range(3):
                co = QComboBox()
                co.addItem("—", None)
                for i, (n, _s) in enumerate(self.cands):
                    co.addItem(n, i)
                if cur[c]:
                    i = next((j for j, (_n, s) in enumerate(self.cands) if s == cur[c]["spec"]), None)
                    co.setCurrentIndex(co.findData(i) if i is not None else 0)
                sg = QComboBox()
                sg.addItem("+", 1)
                sg.addItem("−", -1)
                sg.setCurrentIndex(0 if not cur[c] or cur[c]["sign"] > 0 else 1)
                sg.setToolTip(tr("Signe de l'axe (− : axe inversé)"))
                grid.addWidget(co, r, 1 + 2 * c)
                grid.addWidget(sg, r, 2 + 2 * c)
                self.combos[k].append(co)
                self.sign_boxes[k].append(sg)
        self.use_mag.setChecked(bool(self.st.get("mag")))
        self.use_gyro.setChecked(bool(self.st.get("gyro")))
        self.use_gyro.setToolTip(tr("Fusion accéléromètre + gyroscope (+ magnétomètre) : orientation juste pendant "
                                    "les mouvements ; calculée une fois sur tout l'enregistrement, en tâche de fond"))
        self.gain = QComboBox()
        for key, lab in (("fast", tr("Réactif (suit l'accéléromètre)")), ("balanced", tr("Équilibré")),
                         ("smooth", tr("Lisse (suit le gyroscope)"))):
            self.gain.addItem(lab, key)
        self.gain.setCurrentIndex(max(0, self.gain.findData(self.st.get("fusion", {}).get("gain", "balanced"))))
        self.gain.setToolTip(tr("Confiance gyroscope ↔ accéléromètre : « Lisse » ignore mieux les secousses, "
                                "« Réactif » corrige plus vite la dérive du gyroscope"))
        hg = QHBoxLayout()
        hg.addWidget(QLabel(tr("Filtre")))
        hg.addWidget(self.gain)
        hg.addStretch(1)
        grid.addLayout(hg, 4, 1, 1, 6)
        note = QLabel(tr("Voies calibrées (« … cal ») proposées d'abord. Changez l'ordre ou le signe si les axes "
                         "du capteur ont été recâblés. Sans magnétomètre, pas de nord : le gyroscope donne seulement un "
                         "lacet relatif."))
        note.setWordWrap(True)
        grid.addWidget(note, 5, 0, 1, 7)
        lay.addWidget(g1)

        # --- 2. référence
        g2 = QGroupBox(tr("2. Position de référence"))
        v2 = QVBoxLayout(g2)
        self.ref_lab = QLabel()
        v2.addWidget(self.ref_lab)
        h = QHBoxLayout()
        self.r_level = QRadioButton(tr("Mise à plat (le cap réel est gardé)"))
        self.r_full = QRadioButton(tr("Tout à zéro (le cap de la référence devient 0)"))
        full = bool(self.st.get("ref") and self.st["ref"]["mode"] == "full")
        (self.r_full if full else self.r_level).setChecked(True)
        h.addWidget(self.r_level)
        h.addWidget(self.r_full)
        v2.addLayout(h)
        h = QHBoxLayout()
        self.b_ref = QPushButton()
        self.b_ref.clicked.connect(self._set_ref)
        b_clear = QPushButton(tr("Retirer la référence"))
        b_clear.clicked.connect(self._clear_ref)
        h.addWidget(self.b_ref)
        h.addWidget(b_clear)
        h.addStretch(1)
        v2.addLayout(h)
        n2 = QLabel(tr("Placez le curseur sur un moment où le logger est dans la position voulue (animal immobile, "
                       "à plat…). Les orientations et les angles sont ensuite calculés par rapport à elle."))
        n2.setWordWrap(True)
        v2.addWidget(n2)
        lay.addWidget(g2)

        # --- 3. voies d'angles : une famille par convention ; libellés selon ce qui est calculable
        g3 = QGroupBox(tr("3. Voies d'angles (avec les autres voies)"))
        v3 = QVBoxLayout(g3)
        hc = QHBoxLayout()
        hc.addWidget(QLabel(tr("Signes")))
        self.conv = QComboBox()
        self.conv.addItem(tr("Biologging : pitch + = nez (X) vers le haut, roll + = côté droit vers le bas"),
                          "biologging")
        self.conv.addItem(tr("SnooPy : pitch + = X vers le bas (comme clic droit ▸ Angles / activité)"), "snoopy")
        self.conv.setCurrentIndex(max(0, self.conv.findData(self.st.get("conv", "biologging"))))
        self.conv.setToolTip(tr("Seul le signe du pitch change ; cap, inclinaison et élévations sont les mêmes. "
                                "Repère du logger : X vers l'avant, Z vers le haut (accélération + 1 g à plat)."))
        hc.addWidget(self.conv, 1)
        v3.addLayout(hc)
        have = set(self.st.get("outs") or []) | {l.traces[0].spec["p"].get("out") for l in S.angle_lanes(app)}
        families = ((tr("Angles d'Euler (Z-Y-X)"), O.EULER), (tr("Inclinaison"), O.TILT),
                    (tr("Élévation des axes"), O.ELEV), (tr("Quaternion / rotation"), O.QUAT))
        tips = {
            "roll": tr("Rotation autour de l'axe X (avant), de −180 à 180°"),
            "tilt": tr("Angle entre l'axe Z et la verticale (0 = à plat, 180 = à l'envers) : un seul angle, sans "
                       "le problème des angles d'Euler vers ±90°"),
            "tilt_dir": tr("Vers où le logger penche : direction, dans son plan XY, du côté le plus bas "
                           "(0° = +X vers le bas, 90° = +Y vers le bas)"),
            "elev_x": tr("Angle de l'axe avec l'horizontale (+ = vers le haut), de −90 à 90°"),
            "q_w": tr("Orientation complète du logger (corps -> monde Est, Nord, Haut), sans unité ; pour "
                      "l'export vers d'autres logiciels"),
            "rot_ref": tr("Angle de la rotation depuis la position de référence (0–180°)")}
        tips["elev_y"] = tips["elev_z"] = tips["elev_x"]
        for k in ("q_x", "q_y", "q_z"):
            tips[k] = tips["q_w"]
        self.outs, self._tips = {}, tips
        grid3 = QGridLayout()
        for r, (title, outs) in enumerate(families):
            grid3.addWidget(QLabel(f"<b>{title}</b>"), r, 0)
            for c, o in enumerate(outs, 1):
                cb = QCheckBox()
                cb.setChecked(o in have)
                self.outs[o] = cb
                grid3.addWidget(cb, r, c)
        grid3.setColumnStretch(len(O.QUAT) + 1, 1)
        v3.addLayout(grid3)
        self.caps = QLabel()
        self.caps.setWordWrap(True)
        v3.addWidget(self.caps)
        lay.addWidget(g3)
        for w in (self.use_mag, self.use_gyro):
            w.toggled.connect(self._update_outputs)
        for w in (self.r_level, self.r_full):
            w.toggled.connect(self._update_outputs)
        self.conv.currentIndexChanged.connect(self._update_outputs)
        self._update_outputs()

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._refresh()

    # ------------------------------------------------------------------
    def _picked(self, k):
        out = []
        for co, sg in zip(self.combos[k], self.sign_boxes[k]):
            i = co.currentData()
            if i is None:
                return None
            n, s = self.cands[i]
            out.append({"spec": s, "sign": int(sg.currentData()), "name": n})
        if len({repr(a["spec"]) for a in out}) < 3:
            return None
        return out

    def _store_axes(self) -> bool:
        acc = self._picked("acc")
        if acc is None:
            QMessageBox.warning(self, self.windowTitle(), tr("Choisissez trois voies différentes pour l'accéléromètre."))
            return False
        mag = self._picked("mag") if self.use_mag.isChecked() else None
        if self.use_mag.isChecked() and mag is None:
            QMessageBox.warning(self, self.windowTitle(), tr("Choisissez trois voies différentes pour le magnétomètre "
                                                             "(ou décochez-le)."))
            return False
        gyro = self._picked("gyro") if self.use_gyro.isChecked() else None
        if self.use_gyro.isChecked() and gyro is None:
            QMessageBox.warning(self, self.windowTitle(), tr("Choisissez trois voies différentes pour le gyroscope "
                                                             "(ou décochez-le)."))
            return False
        gain = self.gain.currentData()
        changed = acc != self.st.get("acc") or mag != self.st.get("mag")
        self.st["acc"], self.st["mag"], self.st["gyro"] = acc, mag, gyro
        self.st["fusion"] = {"gain": gain}
        self.st["conv"] = self.conv.currentData()
        if changed and self.st.get("ref"):               # axes changés : référence recalculée au même instant
            S.set_reference(self.app, self.st, self.st["ref"]["t"], self._mode())
        return True

    def _mode(self):
        return "full" if self.r_full.isChecked() else "level"

    def _preview(self):
        """Réglages tels que la fenêtre les montre (capteurs cochés, mode, signes), sans les garder."""
        st = dict(self.st)
        st["mag"] = (self._picked("mag") or [{}] * 3) if self.use_mag.isChecked() else None
        st["gyro"] = (self._picked("gyro") or [{}] * 3) if self.use_gyro.isChecked() else None
        st["conv"] = self.conv.currentData()
        if st.get("ref"):
            st["ref"] = dict(st["ref"], mode=self._mode())
        return st

    def _update_outputs(self, *_):
        """Libellés et disponibilité des sorties d'après les capteurs : sans magnétomètre ni
        gyroscope, pas de cap ; gyroscope sans magnétomètre : lacet relatif (dérive)."""
        st = self._preview()
        for o, cb in self.outs.items():
            ok, why = S.available(st, o)
            cb.setText(S.channel_name(st, o))
            cb.setEnabled(ok)
            cb.setToolTip(self._tips.get(o, "") if ok else why)
        kind = S.heading_kind(st)
        txt = {None: tr("Accéléromètre seul : roll, pitch, inclinaison et élévations ; pas de cap (il faut un "
                        "magnétomètre pour le nord, ou un gyroscope pour un lacet relatif)."),
               "magnetic": tr("Cap depuis le nord magnétique (magnétomètre)."),
               "magnetic_ref": tr("Cap magnétique compté depuis celui de la référence (−180…180°)."),
               "yaw": tr("Sans magnétomètre : lacet relatif du gyroscope (pas de nord ; dérive lentement), "
                         "disponible quand la fusion est calculée."),
               "yaw_ref": tr("Sans magnétomètre : lacet du gyroscope compté depuis la référence (dérive "
                             "lentement), disponible quand la fusion est calculée.")}[kind]
        self.caps.setText(txt)

    def _refresh(self):
        self.ref_lab.setText(f"{tr('Référence')} : {S.ref_text(self.app, self.st)}")
        rec = self.app.rec
        t = self.app.ctx.cursor
        self.b_ref.setText(f"{tr('Définir la position au curseur comme référence')}  "
                           f"({fmt_clock(rec.start, t) if rec is not None else ''})")

    def _set_ref(self):
        if not self._store_axes():
            return
        if not S.set_reference(self.app, self.st, self.app.ctx.cursor, self._mode()):
            QMessageBox.warning(self, self.windowTitle(), tr("Pas de données de l'accéléromètre à cet instant."))
        self._refresh()

    def _clear_ref(self):
        self.st["ref"] = None
        self._refresh()

    def reject(self):
        self.st.clear()
        self.st.update(self._before)
        super().reject()

    def accept(self):
        if not self._store_axes():
            return
        if self.st.get("ref") and self.st["ref"]["mode"] != self._mode():
            S.set_mode(self.st, self._mode())
        wanted = [o for o, cb in self.outs.items() if cb.isChecked() and cb.isEnabled()]
        S.update_angle_lanes(self.app, self.st, wanted)
        S.start_fusion(self.app, self.st)                 # gyroscope : calcul de fond (voies mises à jour à la fin)
        super().accept()
