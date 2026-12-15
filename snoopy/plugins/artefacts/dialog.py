"""Outils > Détection d'artefacts : fenêtres jointives de 5 s, rejet sur le VeDBA
(accéléromètre), l'amplitude EEG et la corrélation croisée entre voies EEG, avec les
mêmes seuils pour tout l'enregistrement (méthode du pipeline MATLAB StateSpectrum,
cf. detect.py). Pas besoin d'hypnogramme. Chaque critère se coche ou se décoche ; le filtre
de départ de l'EEG est facultatif (passe-haut, passe-bas ou passe-bande).

Résultat : une piste d'événements (un état par raison de rejet, affichée sur la voie
concernée), et en option un CSV avec l'heure absolue de chaque fenêtre rejetée."""
from __future__ import annotations

import os

from PySide6.QtCore import QSettings, Qt, QThread, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QProgressDialog, QSpinBox, QVBoxLayout)

from .detect import REASONS, ArtefactParams, check_params, detect, write_csv
from snoopy.plugin import Event, EventTrack, State
from snoopy.plugin import tr


class _Worker(QThread):
    progress = Signal(float)
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, rec, eeg, acc, p):
        super().__init__()
        self.args = (rec, None, eeg, acc, p)
        self.stop = False

    def run(self):
        try:
            out = detect(*self.args, progress=self.progress.emit, cancel=lambda: self.stop)
            self.finished_ok.emit(out)
        except InterruptedError:
            self.finished_ok.emit(None)
        except Exception as e:                    # noqa: BLE001
            import traceback
            traceback.print_exc()
            self.failed.emit(str(e))


def _spin(val, lo, hi, dec=2, step=None, suffix=""):
    w = QDoubleSpinBox()
    w.setRange(lo, hi)
    w.setDecimals(dec)
    w.setValue(val)
    if step:
        w.setSingleStep(step)
    if suffix:
        w.setSuffix(suffix)
    return w


def _chan_list(names, checked):
    w = QListWidget()
    for n in names:
        it = QListWidgetItem(n)
        it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
        it.setCheckState(Qt.Checked if n in checked else Qt.Unchecked)
        w.addItem(it)
    w.setMinimumHeight(110)
    return w


def _checked(w):
    return [w.item(i).text() for i in range(w.count()) if w.item(i).checkState() == Qt.Checked]


FILTERS = [("hp", "Passe-haut"), ("lp", "Passe-bas"), ("bp", "Passe-bande")]
# case à cocher (attribut de la fenêtre) -> réglage de ArtefactParams
CRITERIA = {"c_vedba": "use_vedba", "c_peak": "use_peak", "c_rms": "use_rms", "c_flat": "use_flat",
            "c_sat": "use_sat", "c_xc_high": "use_xc_high", "c_xc_low": "use_xc_low", "c_max_bad": "use_max_bad"}


def _row(*widgets):
    h = QHBoxLayout()
    for w in widgets:
        h.addWidget(w)
    return h


class ArtefactDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx, self.rec = ctx, ctx.rec
        self.s = QSettings("SnooPy", "SnooPy")
        self.setWindowTitle(tr("Détection d'artefacts"))
        d = ArtefactParams()
        rec = self.rec
        names = [c.name for c in rec.channels]
        lay = QVBoxLayout(self)

        # ---------------- données
        gb = QGroupBox(tr("Données"))
        g = QGridLayout(gb)
        prev_eeg = self.s.value("artefacts/eeg", []) or []
        prev_acc = self.s.value("artefacts/acc", []) or []
        eeg_def = [n for n in names if n in prev_eeg] or [n for n in names if n.lower().startswith("eeg")]
        acc_def = [n for n in names if n in prev_acc] or [n for n in names if n.lower().startswith("acc")][:3]
        self.eeg = _chan_list(names, eeg_def)
        self.acc = _chan_list(names, acc_def)
        g.addWidget(QLabel(tr("Voies EEG")), 1, 0, 1, 2)
        g.addWidget(QLabel(tr("Accéléromètre (X Y Z)")), 1, 2, 1, 2)
        g.addWidget(self.eeg, 2, 0, 1, 2)
        g.addWidget(self.acc, 2, 2, 1, 2)
        dur_min = rec.duration / 60
        self.t0 = _spin(0.0, 0.0, dur_min, 1, 60, " min")
        self.t1 = _spin(dur_min, 0.0, dur_min, 1, 60, " min")
        g.addWidget(QLabel(tr("Début")), 3, 0)
        g.addWidget(self.t0, 3, 1)
        g.addWidget(QLabel(tr("Fin")), 3, 2)
        g.addWidget(self.t1, 3, 3)
        lay.addWidget(gb)

        # ---------------- fenêtres / filtre
        gb = QGroupBox(tr("Fenêtres et filtre"))
        f = QFormLayout(gb)
        self.epoch = _spin(self._f("epoch", d.epoch), 1, 60, 1, suffix=" s")
        self.filt = QCheckBox(tr("Filtrer l'EEG (aller-retour)"))
        self.filt.setChecked(self.s.value("artefacts/use_filter", d.use_filter, type=bool))
        self.filt.setToolTip(tr("Filtre appliqué à l'EEG avant l'amplitude, la voie plate et les corrélations. "
                                "Décoché : signal brut, centré dans chaque fenêtre."))
        self.ftype = QComboBox()
        for k, lab in FILTERS:
            self.ftype.addItem(tr(lab), k)
        self.ftype.setCurrentIndex(max(0, self.ftype.findData(self.s.value("artefacts/filter_type", d.filter_type))))
        self.hp = _spin(self._f("hp_fc", d.hp_fc), 0.01, 50000, 2, suffix=" Hz")
        self.lp = _spin(self._f("lp_fc", d.lp_fc), 0.01, 50000, 2, suffix=" Hz")
        self.hp.setToolTip(tr("Coupure basse : les fréquences plus basses sont retirées"))
        self.lp.setToolTip(tr("Coupure haute : les fréquences plus hautes sont retirées"))
        self.dash = QLabel("–")
        self.order = QSpinBox()
        self.order.setRange(1, 20)
        self.order.setValue(int(self._f("hp_order", d.hp_order)))
        f.addRow(tr("Durée des fenêtres"), self.epoch)
        self.order_lab = QLabel(tr("ordre"))
        f.addRow(self.filt, _row(self.ftype, self.hp, self.dash, self.lp, self.order_lab, self.order))
        lay.addWidget(gb)

        # ---------------- seuils
        gb = QGroupBox(tr("Critères de rejet (cochés = pris en compte)"))
        f = QFormLayout(gb)

        def crit(attr, text, tip=""):
            c = QCheckBox(text)
            c.setChecked(self.s.value(f"artefacts/{CRITERIA[attr]}", True, type=bool))
            c.setToolTip(tip)
            c.toggled.connect(self._sync)
            setattr(self, attr, c)
            return c
        self.v_auto = QCheckBox(tr("auto (médiane + K·MAD)"))
        self.v_auto.setChecked(self.s.value("artefacts/vedba_auto", True, type=bool))
        self.v_k = _spin(self._f("vedba_k", d.vedba_k), 1, 50, 1)
        self.v_thr = _spin(self._f("vedba_thr", 0.05), 0.0001, 10, 4, suffix=" g")
        self.v_row = [self.v_auto, QLabel("K"), self.v_k, QLabel(tr("ou fixe")), self.v_thr]
        f.addRow(crit("c_vedba", tr("VeDBA moyen"), tr("Mouvement : décoché, l'accéléromètre n'est pas lu")),
                 _row(*self.v_row))
        self.amp = _spin(self._f("amp_abs", d.amp_abs), 1, 1e6, 0, suffix=" µV")
        self.rms_k = _spin(self._f("rms_k", d.rms_k), 1, 50, 1)
        f.addRow(crit("c_peak", tr("Amplitude EEG |max|")), self.amp)
        f.addRow(crit("c_rms", tr("RMS EEG : K (médiane + K·MAD)")), self.rms_k)
        self.flat = _spin(self._f("flat_rms", d.flat_rms), 0, 1000, 2, suffix=" µV")
        f.addRow(crit("c_flat", tr("Voie plate si RMS <")), self.flat)
        f.addRow(crit("c_sat", tr("Voie saturée (butées de l'acquisition)"),
                      tr("Plus de 0,1 % des échantillons de la fenêtre aux limites du convertisseur "
                         "(signal brut, avant filtre)")))
        self.xc_auto = QCheckBox(tr("auto"))
        self.xc_auto.setChecked(self.s.value("artefacts/xc_auto", True, type=bool))
        self.xc_thr = _spin(self._f("xc_high_thr", 0.97), 0.5, 1, 3)
        self.xc_row = [self.xc_auto, QLabel(tr("ou fixe")), self.xc_thr]
        f.addRow(crit("c_xc_high", tr("Corrélation croisée élevée (médiane des paires)")), _row(*self.xc_row))
        self.xc_ratio = _spin(self._f("xc_low_ratio", d.xc_low_ratio), 0, 1, 2)
        f.addRow(crit("c_xc_low", tr("Voie mal corrélée si < × médiane des autres"),
                      tr("Rejetée aussi si sa corrélation est très en dessous de sa propre valeur habituelle "
                         "(médiane − 5·MAD)")), self.xc_ratio)
        self.max_bad = QSpinBox()
        self.max_bad.setRange(1, 64)
        self.max_bad.setValue(int(self._f("max_bad_chan", d.max_bad_chan)))
        f.addRow(crit("c_max_bad", tr("Fenêtre rejetée si voies mauvaises ≥"),
                      tr("Compte les voies rejetées par les critères d'amplitude, de voie plate ou saturée et de "
                         "mauvaise corrélation : sans effet si aucun d'eux n'est coché")), self.max_bad)
        lay.addWidget(gb)
        self.filt.toggled.connect(self._sync)
        self.ftype.currentIndexChanged.connect(self._sync)
        self._sync()

        # ---------------- sortie
        gb = QGroupBox(tr("Résultat"))
        f = QFormLayout(gb)
        self.name = QLineEdit(self.s.value("artefacts/name", "Artefacts"))
        f.addRow(tr("Nom de la piste d'événements"), self.name)
        self.csv = QCheckBox(tr("écrire aussi un CSV (heure absolue de chaque fenêtre rejetée)"))
        self.csv.setChecked(self.s.value("artefacts/csv", True, type=bool))
        f.addRow(self.csv)
        lay.addWidget(gb)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("Détecter"))
        bb.accepted.connect(self._go)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _f(self, key, default):
        try:
            return float(self.s.value(f"artefacts/{key}", default))
        except (TypeError, ValueError):
            return default

    def _sync(self, *_):
        """Grise les réglages sans effet ; n'affiche que les coupures du type de filtre choisi."""
        kind = self.ftype.currentData()
        self.hp.setVisible(kind != "lp")
        self.lp.setVisible(kind != "hp")
        self.dash.setVisible(kind == "bp")
        for w in (self.ftype, self.hp, self.dash, self.lp, self.order_lab, self.order):
            w.setEnabled(self.filt.isChecked())
        self.acc.setEnabled(self.c_vedba.isChecked())
        for c, ws in ((self.c_vedba, self.v_row), (self.c_peak, [self.amp]), (self.c_rms, [self.rms_k]),
                      (self.c_flat, [self.flat]), (self.c_xc_high, self.xc_row), (self.c_xc_low, [self.xc_ratio])):
            for w in ws:
                w.setEnabled(c.isChecked())
        chan = any(c.isChecked() for c in (self.c_peak, self.c_rms, self.c_flat, self.c_sat, self.c_xc_low))
        self.c_max_bad.setEnabled(chan)
        self.max_bad.setEnabled(chan and self.c_max_bad.isChecked())

    # ------------------------------------------------------------------
    def _params(self) -> ArtefactParams:
        p = ArtefactParams()
        for attr, key in CRITERIA.items():
            setattr(p, key, getattr(self, attr).isChecked())
        p.use_filter, p.filter_type = self.filt.isChecked(), self.ftype.currentData()
        p.lp_fc = self.lp.value()
        p.epoch = self.epoch.value()
        p.t0 = self.t0.value() * 60
        p.t1 = self.t1.value() * 60
        p.hp_fc, p.hp_order = self.hp.value(), self.order.value()
        p.vedba_k = self.v_k.value()
        p.vedba_thr = None if self.v_auto.isChecked() else self.v_thr.value()
        p.amp_abs, p.rms_k, p.flat_rms = self.amp.value(), self.rms_k.value(), self.flat.value()
        p.xc_high_thr = None if self.xc_auto.isChecked() else self.xc_thr.value()
        p.xc_low_ratio = self.xc_ratio.value()
        p.max_bad_chan = self.max_bad.value()
        return p

    def _save(self, p):
        s = self.s
        s.setValue("artefacts/eeg", _checked(self.eeg))
        s.setValue("artefacts/acc", _checked(self.acc))
        for k in (*CRITERIA.values(), "use_filter", "filter_type", "lp_fc", "epoch", "hp_fc", "hp_order", "vedba_k", "amp_abs", "rms_k", "flat_rms", "xc_low_ratio",
                  "max_bad_chan"):
            s.setValue(f"artefacts/{k}", getattr(p, k))
        s.setValue("artefacts/vedba_thr", self.v_thr.value())
        s.setValue("artefacts/xc_high_thr", self.xc_thr.value())
        s.setValue("artefacts/vedba_auto", self.v_auto.isChecked())
        s.setValue("artefacts/xc_auto", self.xc_auto.isChecked())
        s.setValue("artefacts/name", self.name.text())
        s.setValue("artefacts/csv", self.csv.isChecked())

    def _go(self):
        p = self._params()
        eeg = _checked(self.eeg)
        acc = _checked(self.acc) if p.use_vedba else []
        err = check_params(p, min((self.rec.channel(n).fs for n in eeg), default=0.0), len(eeg), len(acc))
        if err:
            QMessageBox.warning(self, self.windowTitle(), err)
            return
        if acc and len(acc) != 3:
            QMessageBox.warning(self, self.windowTitle(), tr("Choisissez les 3 axes de l'accéléromètre (ou aucun)."))
            return
        if p.t1 <= p.t0:
            QMessageBox.warning(self, self.windowTitle(), tr("La fin doit être après le début."))
            return
        # une piste du même nom existe : la remplacer ou en créer une autre (demandé AVANT le calcul)
        base = self.name.text().strip() or "Artefacts"
        self._replace = None
        old = next((t for t in self.rec.tracks if t.name == base), None)
        if old is not None:
            box = QMessageBox(QMessageBox.Question, self.windowTitle(),
                              f"{tr('Une piste nommée')} « {base} » {tr('existe déjà.')}\n\n"
                              + tr("Remplacer ses événements par la nouvelle détection, ou créer une nouvelle piste ?"),
                              parent=self)
            b_rep = box.addButton(tr("Remplacer"), QMessageBox.AcceptRole)
            b_new = box.addButton(tr("Nouvelle piste"), QMessageBox.ActionRole)
            box.addButton(QMessageBox.Cancel)
            box.exec()
            if box.clickedButton() is b_rep:
                if not isinstance(old, EventTrack):
                    QMessageBox.warning(self, self.windowTitle(),
                                        tr("Cette piste n'est pas une piste d'événements : choisissez un autre nom."))
                    return
                self._replace = old
            elif box.clickedButton() is not b_new:
                return
        self._save(p)
        dlg = QProgressDialog(tr("Détection des artefacts…"), tr("Annuler"), 0, 1000, self)
        dlg.setWindowTitle(self.windowTitle())
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        wk = _Worker(self.rec, eeg, acc, p)
        self._wk = wk
        wk.progress.connect(lambda f: dlg.setValue(int(f * 1000)))
        dlg.canceled.connect(lambda: setattr(wk, "stop", True))
        wk.finished_ok.connect(lambda out: (dlg.close(), self._done(out, eeg, p, bool(acc))))
        wk.failed.connect(lambda err: (dlg.close(), QMessageBox.critical(self, self.windowTitle(), err)))
        wk.start()

    @staticmethod
    def _describe(p) -> str:
        """Filtre et critères utilisés (gardés avec la piste, en anglais comme les raisons de rejet)."""
        f = p.filter_spec()
        if f is None:
            txt = "no filter"
        else:
            fc = f"{f['f1']:g}" + (f"-{f['f2']:g}" if f["type"] == "bp" else "")
            txt = f"{dict(hp='high-pass', lp='low-pass', bp='band-pass')[f['type']]} {fc} Hz order {f['order']}"
        names = {"use_vedba": "VeDBA", "use_peak": "EEG peak", "use_rms": "EEG RMS", "use_flat": "Flat",
                 "use_sat": "Saturated", "use_xc_high": "High xcorr", "use_xc_low": "Low xcorr",
                 "use_max_bad": "Too many bad ch"}
        return f"{txt} ; criteria: {', '.join(n for k, n in names.items() if getattr(p, k))}"

    def _done(self, out, eeg, p, has_acc=True):
        if out is None:
            return                                     # annulé
        win, F, R, ev = out
        from snoopy.plugin import new_event_track
        rec = self.rec
        base = self.name.text().strip() or "Artefacts"
        states = [State(c, lab, "", col, desc) for c, lab, _sh, col, desc, _sc in REASONS]
        t = getattr(self, "_replace", None)
        if t is not None and t in rec.tracks:            # remplacer : même piste, même fichier
            name = t.name
            ctx_sc = self.ctx.scoring
            ctx_sc._snapshot(t)                          # Ctrl+Z rend l'ancienne détection
            t.states = states
            t.allow_overlap = True
        else:
            names = {x.name for x in rec.tracks}
            name, k = base, 2
            while name in names:
                name, k = f"{base} {k}", k + 1
            t = new_event_track(rec, name, states, allow_overlap=True)
        t.display = "shade"                          # ombrage sur la voie concernée
        what = tr("Détection d'artefacts")
        t.source = f"{what} : {p.epoch:g} s, {', '.join(eeg)} ; {self._describe(p)}"
        t.events = [Event(a, b, c, cm, ch) for a, b, c, ch, cm in ev]
        t._reindex()
        t.dirty = True
        rec._tracks_meta_changed = True
        self.ctx.tracksChanged.emit()
        self.ctx.scoring.set_active(t)
        msg = [f"{len(win.t0)} {tr('fenêtres de')} {p.epoch:g} s, {int(R.any_bad.sum())} {tr('rejetées')} "
               f"({len(ev)} {tr('événements dans la piste')} « {name} »).", ""]
        r = R.summary[0] if R.summary else None
        if r is not None:
            thr = []
            if p.use_vedba and has_acc:
                thr.append(f"VeDBA {r['vedba_thr_g']:.4f} g")
            if p.use_xc_high:
                thr.append(f"{tr('corrélation élevée')} {r['xc_high_thr']:.3f}")
            if p.use_peak:
                thr.append(f"|EEG| {p.amp_abs:g} µV")
            if thr:
                msg += [f"{tr('Seuils')} : {', '.join(thr)}", ""]
            used = {"VeDBA": p.use_vedba and has_acc, "AMP": p.use_peak or p.use_rms, "FLAT": p.use_flat or p.use_sat,
                    "XC-HI": p.use_xc_high, "XC-LO": p.use_xc_low, "N-CH": p.use_max_bad and p.chan_criteria}
            for k, (_c, lab, sh, *_x) in enumerate(REASONS):
                if sh == "MIX":                        # pas d'hypnogramme : jamais de changement d'état
                    continue
                if not used.get(sh, True):
                    msg.append(f"  {lab:<18}{'–':>6}   {tr('non testé')}")
                    continue
                msg.append(f"  {lab:<18}{r['pct_' + sh]:>6.1f} % {tr('des fenêtres')}")
        if self.csv.isChecked():
            path = os.path.splitext(rec.path)[0] + f"_{name.replace(' ', '_')}.csv"
            try:
                write_csv(path, win, R, eeg, rec.start, None)
                msg += ["", f"CSV : {path}"]
            except OSError as e:
                msg += ["", f"CSV : {e}"]
        msg += ["", tr("Ctrl+S pour enregistrer la piste.")]
        box = QMessageBox(QMessageBox.Information, self.windowTitle(), "\n".join(msg), QMessageBox.Ok, self)
        box.setStyleSheet("QLabel { font-family: Consolas, monospace; }")
        box.exec()
        self.accept()
