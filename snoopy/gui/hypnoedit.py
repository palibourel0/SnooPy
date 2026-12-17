"""Scorage ▸ Édition des hypnogrammes : réassigner / fusionner des états, boucher les trous,
fusionner les épisodes proches, retirer les épisodes trop courts (snoopy.scoring.hypnoedit).

Résultat : une NOUVELLE piste (copie, défaut) ou la piste elle-même (Ctrl+Z annule ; refusé si
elle est verrouillée). Sur tout l'enregistrement ou la vue affichée. Aperçu du nombre
d'époques modifiées avant d'appliquer."""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPushButton, QRadioButton, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

from ..scoring import hypnoedit as H
from ..scoring.tracks import EpochTrack, State
from .i18n import tr
from .theme import css

OPS = ("reassign", "gaps", "close", "short")
OP_LABEL = {"reassign": "Réassigner / fusionner des états…", "gaps": "Boucher les trous…",
            "close": "Fusionner les épisodes proches…", "short": "Retirer les épisodes trop courts…"}
MODE_LABEL = {"same": "seulement si le même état des deux côtés", "previous": "état d'avant",
              "next": "état d'après", "split": "moitié chacun"}


def fill_edit_menu(m, sc, parent=None):
    """Sous-menu Scorage ▸ Édition des hypnogrammes."""
    ok = any(isinstance(t, EpochTrack) for t in sc.tracks)
    m.setEnabled(ok)
    for op in OPS:
        m.addAction(tr(OP_LABEL[op]), lambda op=op: HypnoEditDialog(sc, parent, op).exec())
    return m


def _dur_spin(val, special=None):
    s = QDoubleSpinBox(decimals=1, minimum=0.0, maximum=86400.0, value=val, suffix=" s")
    s.setSingleStep(1.0)
    if special:
        s.setSpecialValueText(special)
    return s


class HypnoEditDialog(QDialog):
    def __init__(self, sc, parent=None, op="reassign"):
        super().__init__(parent)
        self.sc, self.ctx = sc, sc.ctx
        self.setWindowTitle(tr("Édition des pistes d'états"))
        self.resize(620, 560)
        self.new_states = []                     # (code, libellé) ajoutés (réassigner)
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.track = QComboBox()
        self.tracks = [t for t in sc.tracks if isinstance(t, EpochTrack)]
        for t in self.tracks:
            self.track.addItem(t.name)
        act = sc.active_epoch() if hasattr(sc, "active_epoch") else None
        if act in self.tracks:
            self.track.setCurrentIndex(self.tracks.index(act))
        f.addRow(tr("Piste d'états"), self.track)
        lay.addLayout(f)

        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, 1)
        self._tab_reassign()
        self._tab_gaps()
        self._tab_close()
        self._tab_short()
        self.tabs.setCurrentIndex(OPS.index(op) if op in OPS else 0)

        g = QFormLayout()
        self.r_all = QRadioButton(tr("Tout l'enregistrement"))
        self.r_view = QRadioButton(tr("Vue affichée"))
        self.r_all.setChecked(True)
        g.addRow(tr("Plage"), _hbox(self.r_all, self.r_view))
        self.r_new = QRadioButton(tr("Nouvelle piste"))
        self.r_same = QRadioButton(tr("Cette piste (Ctrl+Z annule)"))
        self.r_new.setChecked(True)
        self.new_name = QLineEdit()
        g.addRow(tr("Résultat"), _hbox(self.r_new, self.r_same))
        g.addRow(tr("Nom de la nouvelle piste"), self.new_name)
        lay.addLayout(g)
        self.preview = QLabel()
        self.preview.setStyleSheet(css("color:#7f88b5;"))
        self.preview.setWordWrap(True)
        lay.addWidget(self.preview)
        row = QHBoxLayout()
        row.addStretch(1)
        self.b_apply = QPushButton(tr("Appliquer"))
        self.b_apply.setDefault(True)
        self.b_apply.clicked.connect(self.apply)
        b_close = QPushButton(tr("Fermer"))
        b_close.clicked.connect(self.accept)
        row.addWidget(self.b_apply)
        row.addWidget(b_close)
        lay.addLayout(row)

        self.track.currentIndexChanged.connect(self._track_changed)
        self.tabs.currentChanged.connect(self._update)
        for w in (self.r_all, self.r_view, self.r_new, self.r_same, self.close_nd, self.short_nd):
            w.toggled.connect(self._update)
        for w in (self.gap_max, self.close_gap, self.short_min):
            w.valueChanged.connect(self._update)
        for w in (self.gap_code, self.close_code, self.short_code, self.gap_mode, self.short_mode):
            w.currentIndexChanged.connect(self._update)
        self._track_changed()

    # ------------------------------------------------------------------ onglets
    def _tab_reassign(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel(tr("Chaque état prend l'état choisi. Plusieurs états vers un même état : ils sont "
                              "fusionnés.")))
        self.map_table = QTableWidget(0, 2)
        self.map_table.setHorizontalHeaderLabels([tr("État concerné"), tr("Devient")])
        self.map_table.horizontalHeader().setStretchLastSection(True)
        self.map_table.verticalHeader().setVisible(False)
        v.addWidget(self.map_table, 1)
        self.new_state = QLineEdit()
        self.new_state.setPlaceholderText(tr("ex. Wake"))
        b = QPushButton(tr("Ajouter cet état"))
        b.clicked.connect(self._add_state)
        v.addWidget(_hbox(QLabel(tr("Nouvel état")), self.new_state, b))
        self.tabs.addTab(w, tr("Réassigner / fusionner"))

    def _tab_gaps(self):
        w = QWidget()
        f = QFormLayout(w)
        self.gap_code = QComboBox()
        self.gap_max = _dur_spin(30.0, tr("sans limite"))
        self.gap_mode = _mode_box("same")
        f.addRow(tr("État à boucher"), self.gap_code)
        f.addRow(tr("Durée maximale du trou"), self.gap_max)
        f.addRow(tr("Remplacé par"), self.gap_mode)
        f.addRow(_note(tr("Les plages de cet état (en général non scoré) jusqu'à la durée maximale prennent "
                          "l'état de leurs voisines.")))
        self.tabs.addTab(w, tr("Boucher les trous"))

    def _tab_close(self):
        w = QWidget()
        f = QFormLayout(w)
        self.close_code = QComboBox()
        self.close_gap = _dur_spin(10.0)
        self.close_nd = QCheckBox(tr("Ne pas combler à travers le non scoré"))
        self.close_nd.setChecked(True)
        f.addRow(tr("État concerné"), self.close_code)
        f.addRow(tr("Écart maximal"), self.close_gap)
        f.addRow("", self.close_nd)
        f.addRow(_note(tr("Deux épisodes de cet état séparés d'au plus l'écart maximal sont réunis : l'écart "
                          "prend cet état.")))
        self.tabs.addTab(w, tr("Épisodes proches"))

    def _tab_short(self):
        w = QWidget()
        f = QFormLayout(w)
        self.short_code = QComboBox()
        self.short_min = _dur_spin(5.0)
        self.short_mode = _mode_box("same")
        self.short_nd = QCheckBox(tr("Ne pas propager le non scoré"))
        self.short_nd.setChecked(True)
        f.addRow(tr("État concerné"), self.short_code)
        f.addRow(tr("Durée maximale de l'épisode retiré"), self.short_min)
        f.addRow(tr("Remplacé par"), self.short_mode)
        f.addRow("", self.short_nd)
        f.addRow(_note(tr("Les épisodes de cet état d'au plus cette durée prennent l'état de leurs voisins.")))
        self.tabs.addTab(w, tr("Épisodes courts"))

    # ------------------------------------------------------------------ piste
    def cur(self):
        i = self.track.currentIndex()
        return self.tracks[i] if 0 <= i < len(self.tracks) else None

    def states(self):
        t = self.cur()
        return [(s.code, s.label) for s in t.states] + list(self.new_states)

    def _track_changed(self, *_):
        t = self.cur()
        if t is None:
            return
        self.new_states = []
        self.new_name.setText(f"{t.name} (edited)")
        for cb in (self.gap_code, self.close_code, self.short_code):
            cb.blockSignals(True)
            cb.clear()
            for code, lab in self.states():
                cb.addItem(lab, code)
            cb.blockSignals(False)
        self.gap_code.setCurrentIndex(max(0, self.gap_code.findData(t.default)))
        real = [c for c, _l in self.states() if c != t.default]
        if real:
            self.close_code.setCurrentIndex(self.close_code.findData(real[-1]))
            self.short_code.setCurrentIndex(self.short_code.findData(real[0]))
        self._fill_map()

    def _fill_map(self):
        st = self.states()
        t = self.cur()
        self.map_table.setRowCount(len(t.states))
        self.map_boxes = []
        for r, s in enumerate(t.states):
            it = QTableWidgetItem(s.label)
            it.setFlags(it.flags() & ~Qt.ItemIsEditable)
            self.map_table.setItem(r, 0, it)
            cb = QComboBox()
            for code, lab in st:
                cb.addItem(lab, code)
            cb.setCurrentIndex(cb.findData(s.code))
            cb.currentIndexChanged.connect(self._update)
            self.map_table.setCellWidget(r, 1, cb)
            self.map_boxes.append((s.code, cb))
        self._update()

    def _add_state(self):
        name = self.new_state.text().strip()
        if not name or any(lab.lower() == name.lower() for _c, lab in self.states()):
            return
        code = max(c for c, _l in self.states()) + 1
        self.new_states.append((code, name))
        self.new_state.clear()
        keep = {c: cb.currentData() for c, cb in self.map_boxes}
        self._fill_map()
        for c, cb in self.map_boxes:
            cb.setCurrentIndex(cb.findData(keep.get(c, c)))

    # ------------------------------------------------------------------ calcul
    def span(self, t):
        """(i0, i1) : valeurs concernées (tout, ou la vue affichée)."""
        if self.r_view.isChecked():
            i0 = max(0, int(math.floor(round((self.ctx.t0 - t.origin) * t.rate, 6))))
            i1 = min(len(t.values), int(math.ceil(round((self.ctx.t1 - t.origin) * t.rate, 6))))
            return i0, max(i0, i1)
        return 0, len(t.values)

    def result(self):
        """(nouvelles valeurs de toute la piste, états utilisés)."""
        t = self.cur()
        i0, i1 = self.span(t)
        v = np.asarray(t.values)
        seg = v[i0:i1]
        op = OPS[self.tabs.currentIndex()]
        n = lambda s: None if s <= 0 else int(round(s * t.rate))      # noqa: E731  durée -> valeurs
        nd = (t.default,)
        if op == "reassign":
            new = H.reassign(seg, {c: cb.currentData() for c, cb in self.map_boxes})
        elif op == "gaps":
            new = H.replace_short(seg, self.gap_code.currentData(), n(self.gap_max.value()),
                                  self.gap_mode.currentData())
        elif op == "close":
            new = H.merge_close(seg, self.close_code.currentData(), n(self.close_gap.value()) or 0,
                                never_cross=nd if self.close_nd.isChecked() else ())
        else:
            new = H.replace_short(seg, self.short_code.currentData(), n(self.short_min.value()) or 0,
                                  self.short_mode.currentData(), protect=nd if self.short_nd.isChecked() else ())
        out = v.copy()
        out[i0:i1] = new
        return out

    def _update(self, *_):
        t = self.cur()
        if t is None or not hasattr(self, "map_boxes"):
            return
        self.new_name.setEnabled(self.r_new.isChecked())
        try:
            out = self.result()
        except Exception as e:      # noqa: BLE001
            self.preview.setText(str(e))
            return
        k = H.changed(t.values, out)
        per = max(1, int(round(t.epoch * t.rate)))
        self.preview.setText(f"{tr('Aperçu')} : {k // per if per > 1 else k} {tr('époque(s) modifiée(s)')} "
                             f"({k / t.rate / 60:.1f} min)")
        self.b_apply.setEnabled(k > 0)

    def apply(self):
        t = self.cur()
        out = self.result()
        if H.changed(t.values, out) == 0:
            return
        used = {int(c) for c in np.unique(out)}
        added = [(c, lab) for c, lab in self.new_states if c in used]
        if self.r_same.isChecked():
            if self.sc._refuse_locked(t):
                QMessageBox.information(self, tr("Édition des pistes d'états"), tr("Piste verrouillée."))
                return
            self.sc._snapshot(t)
            for c, lab in added:
                t.states.append(State(c, lab, "", "#9aa5ce"))
            t.values = out.astype(t.values.dtype)
            t.dirty = True
            target = t
        else:
            target = self._copy(t, out, added)
        self.sc.changed.emit()
        self.ctx.tracksChanged.emit()
        self.ctx.status.emit(f"{tr("Édition des pistes d'états")} : « {target.name} »")
        # opérations suivantes : sur le résultat
        self.tracks = [x for x in self.sc.tracks if isinstance(x, EpochTrack)]
        self.track.blockSignals(True)
        self.track.clear()
        for x in self.tracks:
            self.track.addItem(x.name)
        self.track.setCurrentIndex(self.tracks.index(target))
        self.track.blockSignals(False)
        self._track_changed()

    def _copy(self, t, values, added):
        from ..io.exp import unique_track_name
        states = [State(s.code, s.label, s.key, s.color) for s in t.states]
        states += [State(c, lab, "", "#9aa5ce") for c, lab in added]
        name = unique_track_name(self.ctx.rec, self.new_name.text().strip() or f"{t.name} (edited)")
        c = self.sc.new_track("Epoch", name, states, t.epoch, t.rate)
        c.default = t.default
        off = int(round((t.origin - c.origin) * t.rate))
        src = np.asarray(values)
        if off < 0:
            src, off = src[-off:], 0
        k = min(len(c.values) - off, len(src))
        if k > 0:
            c.values[off:off + k] = src[:k]
        c.dirty = True
        return c


def _hbox(*ws):
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    for x in ws:
        h.addWidget(x)
    h.addStretch(1)
    return w


def _mode_box(cur):
    cb = QComboBox()
    for k in H.MODES:
        cb.addItem(tr(MODE_LABEL[k]), k)
    cb.setCurrentIndex(cb.findData(cur))
    return cb


def _note(text):
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setStyleSheet(css("color:#7f88b5;"))
    return lab
