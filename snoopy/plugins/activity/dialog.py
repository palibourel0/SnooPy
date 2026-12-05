"""Outils ▸ Détection de l'activité : voies (X, Y, Z de l'accéléromètre, EMG), réglages,
distribution de la mesure (VeDBA en g, valeur efficace de l'EMG) en % du temps, avec le bruit
de fond et les seuils, aperçu, création des pistes d'événements (nom au choix, « Activity » par
défaut ; une par seuil). Les données ne sont pas modifiées : de NOUVELLES pistes."""
from __future__ import annotations

import json

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QProgressDialog, QPushButton, QRadioButton, QVBoxLayout)

from snoopy.gui.i18n import tr
from snoopy.gui.theme import ink

from . import detect as D

SRC_LABEL = {"acc": "Accéléromètre", "emg": "EMG", "both": "Accéléromètre et EMG"}
MEAS_LABEL = {"acc": "VeDBA moyenne sur 0,1 s", "emg": "EMG, valeur efficace sur 0,1 s"}
LINE_COLORS = ["#f7768e", "#e0af68", "#9ece6a", "#7dcfff", "#bb9af7", "#ff9e64"]


def parse_values(text):
    """« 2, 3, 5 » -> [2.0, 3.0, 5.0] ; « 0,04 » -> [0.04]. Une virgule ENTRE deux chiffres est
    une virgule décimale ; séparateurs : point-virgule, espace, virgule suivie d'une espace."""
    import re
    text = re.sub(r"(?<=\d),(?=\d)", ".", text)
    out = []
    for tok in text.replace(";", " ").replace(",", " ").split():
        try:
            out.append(float(tok))
        except ValueError:
            pass
    return list(dict.fromkeys(out))


class ActivityDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx, self.rec = ctx, ctx.rec
        self.st = QSettings("SnooPy", "SnooPy")
        self.setWindowTitle(tr("Détection de l'activité"))
        self.resize(900, 640)
        try:
            saved = json.loads(self.st.value("activity/params", "{}") or "{}")
        except ValueError:
            saved = {}
        if saved.get("defaults") != D.DEFAULTS_VERSION:      # nouveaux défauts : seuil fixe 0,05 g, 1 s
            saved.update(manual=True, thresholds_unit=f"{D.DEFAULT_ACC_THRESHOLD_G:g}", min_s=D.DEFAULT_MIN_S,
                         source="acc")
        p = D.ActivityParams.from_dict(saved)
        self.meas = None                                    # {"acc": log10, "emg": log10}
        acc, emg = D.find_channels(self.rec)
        try:
            saved_ch = json.loads(self.st.value("activity/channels", "{}") or "{}")
        except ValueError:
            saved_ch = {}

        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.name = QLineEdit(saved.get("name") or D.TRACK_NAME)
        self.name.setToolTip(tr("Nom de la nouvelle piste d'événements (plusieurs seuils : le seuil est ajouté "
                                "au nom)."))
        f.addRow(tr("Nom de la piste"), self.name)
        self.source = QComboBox()
        for k in D.SOURCES:
            self.source.addItem(tr(SRC_LABEL[k]), k)
        self.source.setCurrentIndex(max(0, self.source.findData(p.source)))
        f.addRow(tr("Mesure du mouvement"), self.source)
        # voies : X, Y, Z de l'accéléromètre et EMG (par défaut : d'après les noms, ou le dernier choix)
        from snoopy.core.derived import channel_key
        self.chans = [c for g in self.rec.groups for c in g.channels]
        keys = [channel_key(c) for c in self.chans]
        self.ch_box = {}
        row_acc = QHBoxLayout()
        for i, ax in enumerate("XYZ"):
            cb = QComboBox()
            cb.addItem(tr("(aucune)"), None)
            for k in keys:
                cb.addItem(k, k)
            dflt = saved_ch.get(ax) if saved_ch.get(ax) in keys else (channel_key(acc[i]) if acc else None)
            cb.setCurrentIndex(max(0, cb.findData(dflt)))
            cb.setToolTip(tr("Axe {0} de l'accéléromètre").format(ax))
            self.ch_box[ax] = cb
            row_acc.addWidget(QLabel(ax))
            row_acc.addWidget(cb, 1)
        f.addRow(tr("Accéléromètre"), row_acc)
        cb = QComboBox()
        cb.addItem(tr("(aucune)"), None)
        for k in keys:
            cb.addItem(k, k)
        dflt = saved_ch.get("EMG") if saved_ch.get("EMG") in keys else (channel_key(emg) if emg else None)
        cb.setCurrentIndex(max(0, cb.findData(dflt)))
        self.ch_box["EMG"] = cb
        f.addRow("EMG", cb)
        self.vwin = QDoubleSpinBox(decimals=1, minimum=D.STEP, maximum=D.VEDBA_WIN_MAX, singleStep=0.5, suffix=" s")
        self.vwin.setValue(p.vedba_win)
        self.vwin.setToolTip(tr("Fenêtre centrée de la moyenne glissante retirée de chaque axe (gravité, "
                                "posture). Plus courte : seuls les mouvements rapides restent."))
        f.addRow(tr("VeDBA : moyenne glissante"), self.vwin)
        self.how = QLabel()
        self.how.setWordWrap(True)
        self.how.setTextFormat(Qt.RichText)
        f.addRow(self.how)                                  # toute la largeur
        self.r_auto = QRadioButton(tr("Seuil appris (bruit de fond + sensibilité)"))
        self.r_man = QRadioButton(tr("Seuil fixé (défaut : VeDBA 0,05 g)"))
        g = QButtonGroup(self)
        g.addButton(self.r_auto)
        g.addButton(self.r_man)
        manual = bool(saved.get("manual", False))
        (self.r_man if manual else self.r_auto).setChecked(True)
        self.sens = QLineEdit(saved.get("sensitivities", f"{p.sensitivity:g}"))
        self.sens.setToolTip(tr("Une piste par valeur : écarts-types au-dessus du bruit de fond du capteur "
                                "(plus petit = plus sensible). Ex. « 2, 3, 5 »."))
        self.man = QLineEdit(saved.get("thresholds_unit", ""))      # (anciens réglages en log10 : ignorés)
        self.man.setToolTip(tr("Une piste par valeur : seuils dans l'unité de la mesure (VeDBA en g, EMG dans "
                               "l'unité de la voie), comme sur l'axe de la distribution. Les traits se "
                               "déplacent aussi à la souris. Ex. « 0,02 ; 0,05 ». Défaut : 0,05 g avec une durée "
                               "minimale de 1 s (choisi sur des rats : accord éveil actif / calme avec le "
                               "scorage manuel bien meilleur qu'avec le seuil appris)."))
        f.addRow(self.r_auto, self.sens)
        f.addRow(self.r_man, self.man)
        self.merge = QDoubleSpinBox(decimals=2, minimum=0.0, maximum=10.0, singleStep=0.1, suffix=" s")
        self.merge.setValue(p.merge_s)
        self.merge.setToolTip(tr("Deux mouvements séparés de moins que cette durée n'en font qu'un."))
        self.min_s = QDoubleSpinBox(decimals=2, minimum=D.STEP, maximum=10.0, singleStep=0.1, suffix=" s")
        self.min_s.setValue(max(D.STEP, p.min_s))
        f.addRow(tr("Réunir les mouvements séparés de moins de"), self.merge)
        f.addRow(tr("Durée minimale d'un mouvement"), self.min_s)
        lay.addLayout(f)

        row = QHBoxLayout()
        self.b_meas = QPushButton(tr("Mesurer et afficher la distribution"))
        self.b_meas.clicked.connect(self._measure)
        row.addWidget(self.b_meas)
        self.show_src = QComboBox()
        self.show_src.currentIndexChanged.connect(self._plot)
        row.addWidget(QLabel(tr("Distribution")))
        row.addWidget(self.show_src)
        row.addStretch(1)
        lay.addLayout(row)
        self.plot = pg.PlotWidget()
        self.plot.setLabel("bottom", tr(MEAS_LABEL["acc"]) + " (g)")
        self.plot.setLabel("left", tr("% du temps"))
        self.plot.setLogMode(x=True, y=True)
        self.plot.showGrid(x=True, y=True, alpha=0.15)
        lay.addWidget(self.plot, 1)
        self.info = QLabel(tr("Mesurer pour voir la distribution et l'aperçu."))
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.info)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("Créer les pistes"))
        bb.accepted.connect(self._create)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.lines = []
        for w in (self.sens, self.man):
            w.editingFinished.connect(self._plot)
        for w in (self.r_auto, self.r_man):
            w.toggled.connect(self._plot)
        self.source.currentIndexChanged.connect(self._source_changed)
        for cb in self.ch_box.values():
            cb.currentIndexChanged.connect(self._source_changed)
        self.vwin.valueChanged.connect(self._source_changed)
        for w in (self.merge, self.min_s):
            w.valueChanged.connect(self._explain)
        self._explain()

    # ------------------------------------------------------------------ réglages
    def params(self):
        return D.ActivityParams(source=self.source.currentData(), merge_s=self.merge.value(),
                                min_s=self.min_s.value(), vedba_win=self.vwin.value())

    def _explain(self, *_):
        """Comment la mesure est calculée, avec les valeurs choisies."""
        src = self.source.currentData()
        rows = []
        if src in ("acc", "both"):
            rows.append(tr("<b>VeDBA</b> : pour chaque axe X, Y, Z, d = axe − moyenne glissante centrée sur "
                           "{0:g} s ; VeDBA = √(dX² + dY² + dZ²) à chaque échantillon (comme la voie "
                           "VeDBA du clic droit), puis moyennée sur chaque pas de {1:g} s.")
                        .format(self.vwin.value(), D.STEP))
        if src in ("emg", "both"):
            rows.append(tr("<b>EMG</b> : passe-haut {0:g} Hz, puis valeur efficace sur chaque pas de {1:g} s.")
                        .format(D.HP_EMG, D.STEP))
        rows.append(tr("Mouvement : pas au-dessus du seuil ; mouvements séparés de moins de {0:g} s réunis, "
                       "puis ceux de moins de {1:g} s retirés.").format(self.merge.value(), self.min_s.value()))
        self.how.setText(f"<span style='color:{ink('#a9b1d6')}'>" + "<br>".join(rows) + "</span>")
        self.vwin.setEnabled(src in ("acc", "both"))

    def channels(self):
        """([X, Y, Z] ou None, EMG ou None) : voies choisies."""
        by = {}
        from snoopy.core.derived import channel_key
        for c in self.chans:
            by.setdefault(channel_key(c), c)
        acc = [by.get(self.ch_box[a].currentData()) for a in "XYZ"]
        return (acc if all(acc) else None), by.get(self.ch_box["EMG"].currentData())

    def unit(self, key):
        """Unité affichée de la mesure : g (VeDBA) ou celle de la voie EMG."""
        acc, emg = self.channels()
        c = (acc or [None])[0] if key == "acc" else emg
        return (getattr(c, "unit", "") or "") if c is not None else ""

    def track_base(self):
        return self.name.text().strip() or D.TRACK_NAME

    def _save(self):
        d = self.params().to_dict()
        d.update(manual=self.r_man.isChecked(), sensitivities=self.sens.text(), thresholds_unit=self.man.text(),
                 name=self.track_base(), defaults=D.DEFAULTS_VERSION)
        self.st.setValue("activity/params", json.dumps(d))
        self.st.setValue("activity/channels", json.dumps({k: cb.currentData() for k, cb in self.ch_box.items()}))

    def _source_changed(self):
        self._explain()
        self.meas = None
        self.show_src.clear()
        self.plot.clear()
        self.lines = []
        self.info.setText(tr("Mesurer pour voir la distribution et l'aperçu."))

    def runs(self):
        """[(nom de piste, paramètres, seuils manuels ou None, libellé)] : une piste par valeur."""
        p = self.params()
        if self.r_man.isChecked():
            key = self.show_src.currentData() or ("emg" if p.source == "emg" else "acc")
            vals = [v for v in parse_values(self.man.text()) if v > 0]
            several = len(vals) > 1
            u = self.unit(key)
            return [(f"{self.track_base()} (threshold {v:g} {u})".replace(" )", ")") if several else self.track_base(),
                     p, {key: float(np.log10(v))}, f"{tr('seuil')} {v:g} {u}".strip()) for v in vals]
        vals = parse_values(self.sens.text()) or [3.0]
        several = len(vals) > 1
        return [(D.track_name(v, several, self.track_base()), D.ActivityParams(**dict(p.to_dict(), sensitivity=v)),
                 None, f"{tr('sensibilité')} {v:g}") for v in vals]

    # ------------------------------------------------------------------ mesure, distribution
    def _measure(self):
        dlg = QProgressDialog(tr("Mesure du mouvement…"), tr("Annuler"), 0, 1000, self)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)

        def prog(x):
            dlg.setValue(int(1000 * x))
            QApplication.processEvents()
        try:
            self.meas = D.measure(self.rec, self.source.currentData(), chans=self.channels(), progress=prog,
                                  cancel=lambda: dlg.wasCanceled(), vedba_win=self.vwin.value())
        except InterruptedError:
            self.meas = None
            return
        except Exception as e:      # noqa: BLE001
            QMessageBox.warning(self, tr("Détection de l'activité"), str(e))
            return
        finally:
            dlg.close()
        self.show_src.blockSignals(True)
        self.show_src.clear()
        for k in self.meas:
            self.show_src.addItem(tr(SRC_LABEL[k]), k)
        self.show_src.blockSignals(False)
        self._plot()

    def _plot(self, *_):
        """Distribution de la mesure (axe en g pour la VeDBA, dans l'unité de la voie pour l'EMG ;
        échelle log) en % du temps ; bruit de fond (gaussienne, en tirets) et seuils."""
        self.plot.clear()
        self.lines = []
        if not self.meas:
            return
        key = self.show_src.currentData() or next(iter(self.meas))
        u = self.unit(key)
        self.plot.setLabel("bottom", tr(MEAS_LABEL[key]) + (f" ({u})" if u else ""))
        v = self.meas[key]
        v = v[np.isfinite(v)]
        if not len(v):
            return
        lo, hi = np.percentile(v, [0.05, 99.95])
        cnt, edges = np.histogram(v, bins=200, range=(lo, hi))
        x = (edges[:-1] + edges[1:]) / 2                              # log10 de la mesure
        pct = 100.0 * cnt / len(v)
        floor = 50.0 / len(v)                                         # (échelle log : pas de zéro)
        self.plot.plot(10 ** x, np.maximum(pct, floor), pen=pg.mkPen(ink("#7aa2f7"), width=1.5),
                       fillLevel=np.log10(floor), brush=(122, 162, 247, 50))
        thr0, mu, sd = D.noise_threshold(self.meas[key], 0.0)
        bw = edges[1] - edges[0]
        noise = 100.0 * bw * np.exp(-0.5 * ((x - mu) / sd) ** 2) / (sd * np.sqrt(2 * np.pi))
        share = np.mean(np.abs(v - mu) < 2 * sd)                     # échelle approximative du bruit
        self.plot.plot(10 ** x, np.maximum(noise * share, floor),
                       pen=pg.mkPen(ink("#9ece6a"), width=1, style=Qt.DashLine), name=tr("bruit de fond"))
        lines = []
        for i, (_name, p, thr, lab) in enumerate(self.runs()):
            t = thr[key] if thr and key in thr else (mu + p.sensitivity * sd)
            if thr is None and key not in self.meas:
                continue
            col = LINE_COLORS[i % len(LINE_COLORS)]
            # échelle log : la position d'un trait est en log10 de la mesure
            txt = lab if thr is not None else f"{lab}  ({10 ** t:.3g} {u}".rstrip() + ")"
            ln = pg.InfiniteLine(pos=t, angle=90, movable=self.r_man.isChecked(), pen=pg.mkPen(col, width=2),
                                 label=txt, labelOpts={"color": col, "position": 0.92 - 0.1 * (i % 6), "anchors": [(0, 0), (0, 0)]})
            if self.r_man.isChecked():
                ln.sigPositionChangeFinished.connect(self._line_moved)
            self.plot.addItem(ln)
            lines.append(ln)
        self.lines = lines
        self._preview(key, mu, sd)

    def _line_moved(self, *_):
        self.man.setText(", ".join(f"{10 ** ln.value():.4g}" for ln in self.lines))
        self._plot()

    def _preview(self, key, mu, sd):
        if not self.meas:
            return
        u = self.unit(key)
        rows = [f"{tr('Bruit de fond')} ({tr(MEAS_LABEL[key])}) : {10 ** mu:.3g} {u} "
                f"(×/÷ {10 ** sd:.2f})"]
        for name, p, thr, lab in self.runs():
            ev, info = D.detect(self.rec, p, meas=self._meas_for(p, thr), thresholds=thr)
            t = info.get(key, {}).get("threshold")
            ts = f", {tr('seuil')} {10 ** t:.3g} {u}" if t is not None and thr is None else ""
            rows.append(f"« {name} » ({lab}{ts}) : {len(ev)} {tr('mouvements')}, "
                        f"{100 * info['active_fraction']:.1f} % {tr('du temps')}")
        self.info.setText("\n".join(rows))

    def _meas_for(self, p, thr):
        """Mesures utilisées : seuil manuel -> la seule mesure affichée ; sinon toutes."""
        if thr:
            return {k: self.meas[k] for k in thr if k in self.meas}
        return self.meas

    # ------------------------------------------------------------------ création des pistes
    def _create(self):
        if self.meas is None:
            self._measure()
            if self.meas is None:
                return
        runs = self.runs()
        if not runs:
            QMessageBox.information(self, tr("Détection de l'activité"), tr("Aucun seuil."))
            return
        self._save()
        from snoopy.io.exp import unique_track_name
        from snoopy.scoring.tracks import State
        sc = self.ctx.scoring
        made = []
        for name, p, thr, _lab in runs:
            ev, _info = D.detect(self.rec, p, meas=self._meas_for(p, thr), thresholds=thr)
            t = sc.new_track("Event", unique_track_name(self.rec, name), [State(*s) for s in D.STATES])
            for a, b, code, com in D.as_events(ev):
                t.add(a, b, code, com)
            t.dirty = True
            made.append(t.name)
        sc.changed.emit()
        self.ctx.tracksChanged.emit()
        QMessageBox.information(self, tr("Détection de l'activité"),
                                tr("Pistes créées") + " : " + ", ".join(f"« {n} »" for n in made))
        self.accept()
