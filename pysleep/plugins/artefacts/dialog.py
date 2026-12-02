"""Outils > Détection d'artefacts : fenêtres jointives de 5 s, rejet sur le VeDBA
(accéléromètre), l'amplitude EEG et la corrélation croisée entre voies EEG, avec les
mêmes seuils pour tout l'enregistrement (méthode du pipeline MATLAB StateSpectrum,
cf. analysis/artefacts.py). Pas besoin d'hypnogramme.

Résultat : une piste d'événements (un état par raison de rejet, affichée sur la voie
concernée), et en option un CSV avec l'heure absolue de chaque fenêtre rejetée."""
from __future__ import annotations

import os

from PySide6.QtCore import QSettings, Qt, QThread, Signal
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QProgressDialog, QSpinBox, QVBoxLayout)

from .detect import REASONS, ArtefactParams, detect, write_csv
from pysleep.scoring.tracks import Event, EventTrack, State
from pysleep.gui.i18n import tr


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


class ArtefactDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx, self.rec = ctx, ctx.rec
        self.s = QSettings("PySleep", "PySleep")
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
        self.hp = _spin(self._f("hp_fc", d.hp_fc), 0.01, 10, 2, suffix=" Hz")
        self.order = QSpinBox()
        self.order.setRange(1, 20)
        self.order.setValue(int(self._f("hp_order", d.hp_order)))
        f.addRow(tr("Durée des fenêtres"), self.epoch)
        h = QHBoxLayout()
        h.addWidget(self.hp)
        h.addWidget(QLabel(tr("ordre")))
        h.addWidget(self.order)
        f.addRow(tr("Passe-haut EEG (aller-retour)"), h)
        lay.addWidget(gb)

        # ---------------- seuils
        gb = QGroupBox(tr("Seuils de rejet"))
        f = QFormLayout(gb)
        self.v_auto = QCheckBox(tr("auto (médiane + K·MAD)"))
        self.v_auto.setChecked(self.s.value("artefacts/vedba_auto", True, type=bool))
        self.v_k = _spin(self._f("vedba_k", d.vedba_k), 1, 50, 1)
        self.v_thr = _spin(self._f("vedba_thr", 0.05), 0.0001, 10, 4, suffix=" g")
        h = QHBoxLayout()
        for w in (self.v_auto, QLabel("K"), self.v_k, QLabel(tr("ou fixe")), self.v_thr):
            h.addWidget(w)
        f.addRow(tr("VeDBA moyen"), h)
        self.amp = _spin(self._f("amp_abs", d.amp_abs), 1, 1e6, 0, suffix=" µV")
        self.rms_k = _spin(self._f("rms_k", d.rms_k), 1, 50, 1)
        h = QHBoxLayout()
        for w in (self.amp, QLabel(tr("RMS : K")), self.rms_k):
            h.addWidget(w)
        f.addRow(tr("Amplitude EEG |max|"), h)
        self.flat = _spin(self._f("flat_rms", d.flat_rms), 0, 1000, 2, suffix=" µV")
        f.addRow(tr("Voie plate si RMS <"), self.flat)
        self.xc_auto = QCheckBox(tr("auto"))
        self.xc_auto.setChecked(self.s.value("artefacts/xc_auto", True, type=bool))
        self.xc_thr = _spin(self._f("xc_high_thr", 0.97), 0.5, 1, 3)
        h = QHBoxLayout()
        for w in (self.xc_auto, QLabel(tr("ou fixe")), self.xc_thr):
            h.addWidget(w)
        f.addRow(tr("Corrélation croisée élevée (médiane des paires)"), h)
        self.xc_ratio = _spin(self._f("xc_low_ratio", d.xc_low_ratio), 0, 1, 2)
        f.addRow(tr("Voie mal corrélée si < × médiane des autres"), self.xc_ratio)
        self.max_bad = QSpinBox()
        self.max_bad.setRange(1, 64)
        self.max_bad.setValue(int(self._f("max_bad_chan", d.max_bad_chan)))
        f.addRow(tr("Fenêtre rejetée si voies mauvaises ≥"), self.max_bad)
        lay.addWidget(gb)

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

    # ------------------------------------------------------------------
    def _params(self) -> ArtefactParams:
        p = ArtefactParams()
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
        for k in ("epoch", "hp_fc", "hp_order", "vedba_k", "amp_abs", "rms_k", "flat_rms", "xc_low_ratio",
                  "max_bad_chan"):
            s.setValue(f"artefacts/{k}", getattr(p, k))
        s.setValue("artefacts/vedba_thr", self.v_thr.value())
        s.setValue("artefacts/xc_high_thr", self.xc_thr.value())
        s.setValue("artefacts/vedba_auto", self.v_auto.isChecked())
        s.setValue("artefacts/xc_auto", self.xc_auto.isChecked())
        s.setValue("artefacts/name", self.name.text())
        s.setValue("artefacts/csv", self.csv.isChecked())

    def _go(self):
        eeg, acc = _checked(self.eeg), _checked(self.acc)
        if len(eeg) < 2:
            QMessageBox.warning(self, self.windowTitle(), tr("Choisissez au moins 2 voies EEG."))
            return
        if acc and len(acc) != 3:
            QMessageBox.warning(self, self.windowTitle(), tr("Choisissez les 3 axes de l'accéléromètre (ou aucun)."))
            return
        p = self._params()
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
        wk.finished_ok.connect(lambda out: (dlg.close(), self._done(out, eeg, p)))
        wk.failed.connect(lambda err: (dlg.close(), QMessageBox.critical(self, self.windowTitle(), err)))
        wk.start()

    def _done(self, out, eeg, p):
        if out is None:
            return                                     # annulé
        win, F, R, ev = out
        from pysleep.io.exp import new_event_track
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
        t.source = f"{what} : {p.epoch:g} s, {', '.join(eeg)}"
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
            msg.append(f"{tr('Seuils')} : VeDBA {r['vedba_thr_g']:.4f} g, {tr('corrélation élevée')} "
                       f"{r['xc_high_thr']:.3f}, |EEG| {p.amp_abs:g} µV")
            msg.append("")
            for k, (_c, lab, sh, *_x) in enumerate(REASONS):
                if sh == "MIX":                        # pas d'hypnogramme : jamais de changement d'état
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
