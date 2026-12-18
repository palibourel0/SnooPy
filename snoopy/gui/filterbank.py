"""Banque de filtres (comme dans SlipAnalysis).

* La banque est une bibliothèque de filtres nommés et personnalisables
  (passe-haut, passe-bas, passe-bande, coupe-bande, notch, DC remove,
  moyenne / médiane glissante, RMS glissante, redressement, amplitude de Hilbert,
  retrait de la moyenne / médiane d'un groupe de voies).
  Elle est mémorisée dans les réglages de l'application.
* Chaque voie a sa chaîne de filtres : on y ajoute des filtres de la banque,
  on règle leur ordre d'application (↑ ↓) et on les retire au besoin.
* Retrait de la moyenne / médiane du groupe : le groupe (d'affichage ou d'acquisition) et
  ses voies sont choisis au moment de l'ajout à la chaîne (GroupRefDialog).
"""
from __future__ import annotations

import json

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QSpinBox, QVBoxLayout)

from ..core.derived import GROUP_REF, apply_chain, base_spec, channel_key, process_chain, process_label
from .i18n import tr
from .theme import css

KINDS = [  # (clé, libellé, op, type de filtre)
    ("hp", "Passe-haut", "filter", "hp"),
    ("lp", "Passe-bas", "filter", "lp"),
    ("bp", "Passe-bande", "filter", "bp"),
    ("bs", "Coupe-bande", "filter", "bs"),
    ("notch", "Notch", "filter", "notch"),
    ("dcremove", "DC remove", "dcremove", None),
    ("movavg", "Moyenne glissante", "movavg", None),
    ("movmedian", "Médiane glissante", "movmedian", None),
    ("rms", "RMS glissante", "rms", None),
    ("abs", "Redresser |x|", "abs", None),
    ("hilbert", "Amplitude de Hilbert", "hilbert", None),
    ("despike", "Retrait des pics brefs", "despike", None),
    ("grpmean", "Retirer la moyenne du groupe", "grpmean", None),
    ("grpmedian", "Retirer la médiane du groupe", "grpmedian", None),
]
GROUP_REF_NAMES = {"grpmean": "Remove group average", "grpmedian": "Remove group median"}
DESPIKE_DEFAULT = {"name": "Peak removal 100 µV 10 ms", "op": "despike",
                   "p": {"amp": 1e-4, "width": 10.0, "sign": 0}}
PREFIXES = (("µ", 1e-6), ("m", 1e-3), ("", 1.0))
SIGNS = ((0, "Positifs et négatifs"), (1, "Positifs"), (-1, "Négatifs"))

DEFAULT_BANK = [
    {"name": "HP 0.3 Hz", "op": "filter", "p": {"type": "hp", "f1": 0.3, "order": 4}},
    {"name": "HP 1 Hz", "op": "filter", "p": {"type": "hp", "f1": 1.0, "order": 4}},
    {"name": "HP 10 Hz (EMG)", "op": "filter", "p": {"type": "hp", "f1": 10.0, "order": 4}},
    {"name": "LP 35 Hz", "op": "filter", "p": {"type": "lp", "f1": 35.0, "order": 4}},
    {"name": "LP 100 Hz", "op": "filter", "p": {"type": "lp", "f1": 100.0, "order": 4}},
    {"name": "BP 0.5–35 Hz (EEG)", "op": "filter", "p": {"type": "bp", "f1": 0.5, "f2": 35.0, "order": 4}},
    {"name": "Notch 50 Hz", "op": "filter", "p": {"type": "notch", "f1": 50.0, "q": 30.0}},
    {"name": "DC remove 10 s", "op": "dcremove", "p": {"win": 10.0}},
    {"name": "Moving average 0.5 s", "op": "movavg", "p": {"win": 0.5}},
    {"name": "Moving median 0.5 s", "op": "movmedian", "p": {"win": 0.5}},
    {"name": "Moving RMS 1 s", "op": "rms", "p": {"win": 1.0}},
    DESPIKE_DEFAULT,
    {"name": GROUP_REF_NAMES["grpmean"], "op": "grpmean"},
    {"name": GROUP_REF_NAMES["grpmedian"], "op": "grpmedian"},
]
ADDED_LATER = [x for x in DEFAULT_BANK if x["op"] in ("movmedian", "grpmean", "grpmedian")]


def get_bank() -> list[dict]:
    raw = QSettings("SnooPy", "SnooPy").value("filter_bank", "")
    try:
        b = json.loads(raw) if raw else None
        if isinstance(b, list) and b:
            st = QSettings("SnooPy", "SnooPy")
            if not st.value("filter_bank_despike_added", False, type=bool):   # banque d'avant ce filtre
                st.setValue("filter_bank_despike_added", True)
                if not any(x.get("op") == "despike" for x in b):
                    b.append(dict(DESPIKE_DEFAULT))
                    set_bank(b)
            if not st.value("filter_bank_median_group_added", False, type=bool):   # banque d'avant 2026-12
                st.setValue("filter_bank_median_group_added", True)
                ops = {x.get("op") for x in b}
                new = [dict(x) for x in ADDED_LATER if x["op"] not in ops]
                if new:
                    b += new
                    set_bank(b)
            return b
    except (ValueError, TypeError):
        pass
    return [dict(x) for x in DEFAULT_BANK]


def set_bank(bank):
    QSettings("SnooPy", "SnooPy").setValue("filter_bank", json.dumps(bank))


def kind_of(item) -> str:
    if item["op"] == "filter":
        return item.get("p", {}).get("type", "hp")
    return item["op"]


def item_label(item) -> str:
    return item.get("name") or process_label(item["op"], item.get("p", {}))


# ---------------------------------------------------------------------------
class PresetDialog(QDialog):
    """Création / modification d'un filtre de la banque."""

    def __init__(self, item=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Étape de prétraitement"))
        item = item or {"name": "", "op": "filter", "p": {"type": "hp", "f1": 0.3, "order": 4}}
        p = item.get("p", {})
        self.kind = QComboBox()
        for k, label, _op, _t in KINDS:
            self.kind.addItem(tr(label), k)
        self.kind.setCurrentIndex([k[0] for k in KINDS].index(kind_of(item)))
        self.name = QLineEdit(item.get("name", ""))
        self.name.setPlaceholderText(tr("automatique"))

        def dsp(v, lo, hi, dec, suffix):
            s = QDoubleSpinBox(decimals=dec, minimum=lo, maximum=hi, value=v)
            s.setSuffix(suffix)
            return s
        self.f1 = dsp(p.get("f1", 1.0), 0.001, 10000, 3, " Hz")
        self.f2 = dsp(p.get("f2", 35.0), 0.001, 10000, 3, " Hz")
        self.order = QSpinBox(minimum=1, maximum=10, value=int(p.get("order", 4)))
        self.q = dsp(p.get("q", 30.0), 1, 200, 1, "")
        self.win = dsp(p.get("win", 1.0), 0.001, 3600, 3, " s")
        # retrait des pics : amplitude (proéminence) avec préfixe, largeur max., polarité
        from PySide6.QtWidgets import QHBoxLayout, QWidget
        amp = abs(float(p.get("amp", 1e-4)))
        pre = next(((k, f) for k, f in PREFIXES if amp >= f * 0.9999), PREFIXES[0])
        self.amp = dsp(amp / pre[1], 0.0001, 1e6, 4, "")
        self.amp_pre = QComboBox()
        for k, f in PREFIXES:
            self.amp_pre.addItem({"µ": "µ (×10⁻⁶)", "m": "m (×10⁻³)", "": "×1"}[k], f)
        self.amp_pre.setCurrentIndex([k for k, _f in PREFIXES].index(pre[0]))
        self.amp_w = QWidget()
        h = QHBoxLayout(self.amp_w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.amp, 1)
        h.addWidget(self.amp_pre)
        self.amp_w.setToolTip(tr("Proéminence minimale du pic, dans l'unité du signal "
                                 "(SlipAnalysis : MinPeakProminence, 100e-6 par défaut)"))
        self.width_ms = dsp(float(p.get("width", 10.0)), 0.1, 10000, 1, " ms")
        self.width_ms.setToolTip(tr("Largeur maximale du pic à mi-proéminence ; les échantillons à ± la "
                                    "moitié de cette durée autour du pic sont remplacés"))
        self.sign = QComboBox()
        for v, lbl in SIGNS:
            self.sign.addItem(tr(lbl), v)
        self.sign.setCurrentIndex(max(0, self.sign.findData(int(p.get("sign", 0)))))
        self.form = QFormLayout()
        self.form.addRow(tr("Type"), self.kind)
        self.form.addRow(tr("Nom"), self.name)
        self.rows = {"f1": (tr("Fréquence 1"), self.f1), "f2": (tr("Fréquence 2"), self.f2),
                     "order": (tr("Ordre"), self.order), "q": ("Q", self.q), "win": (tr("Fenêtre (s)"), self.win),
                     "amp": (tr("Amplitude min. du pic"), self.amp_w),
                     "width": (tr("Durée max. du pic"), self.width_ms), "sign": (tr("Pics"), self.sign)}
        for key, (lbl, w) in self.rows.items():
            self.form.addRow(lbl, w)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(self.form)
        lay.addWidget(bb)
        self.kind.currentIndexChanged.connect(self._update)
        self._update()

    def _win_for_hilbert(self):
        hil = self.kind.currentData() == "hilbert"
        self.win.setMinimum(0.0 if hil else 0.001)
        self.win.setSpecialValueText(tr("aucune") if hil else "")
        self.win.setToolTip(tr("Hilbert : moyenne glissante de l'enveloppe (0 = enveloppe brute)") if hil else "")

    def _needed(self):
        k = self.kind.currentData()
        return {"hp": ["f1", "order"], "lp": ["f1", "order"], "bp": ["f1", "f2", "order"],
                "bs": ["f1", "f2", "order"], "notch": ["f1", "q"], "dcremove": ["win"],
                "movavg": ["win"], "movmedian": ["win"], "rms": ["win"], "hilbert": ["win"],
                "despike": ["amp", "width", "sign"]}.get(k, [])

    def _update(self):
        self._win_for_hilbert()
        need = self._needed()
        for key, (_lbl, w) in self.rows.items():
            self.form.setRowVisible(w, key in need)
        self.adjustSize()

    def item(self) -> dict:
        k = self.kind.currentData()
        _k, _label, op, ftype = next(x for x in KINDS if x[0] == k)
        vals = {"f1": self.f1.value(), "f2": self.f2.value(), "order": self.order.value(),
                "q": self.q.value(), "win": self.win.value(),
                "amp": self.amp.value() * self.amp_pre.currentData(), "width": self.width_ms.value(),
                "sign": int(self.sign.currentData())}
        p = {key: vals[key] for key in self._needed()}
        if op == "hilbert" and not p.get("win"):
            p = {}
        if ftype:
            p["type"] = ftype
        it = {"op": op, "p": p} if p else {"op": op}
        it["name"] = self.name.text().strip() or GROUP_REF_NAMES.get(op) or process_label(op, p)
        return it


# ---------------------------------------------------------------------------
def ref_groups(ctx) -> list[tuple[str, str, list[tuple[str, str]]]]:
    """Groupes proposés pour un retrait de moyenne / médiane : groupes d'affichage (créés par
    l'utilisateur ; leurs voies simples issues d'une voie d'acquisition) puis groupes
    d'acquisition. [(nom, libellé, [(clé, nom de voie)])]"""
    out = []
    seen = []
    for l in ctx.lanes:
        if l.group and l.group not in seen:
            seen.append(l.group)
    for g in seen:
        chs = []
        for l in ctx.lanes:
            if l.group == g and len(l.traces) == 1:
                b = base_spec(l.traces[0].spec)
                if b["op"] == "ch" and all(k != b["key"] for k, _n in chs):
                    chs.append((b["key"], l.name))
        if chs:
            out.append((g, f"{tr('Groupe d affichage')} « {g} »", chs))
    for g in ctx.rec.groups:
        chs = [(channel_key(c), c.name) for c in g.channels]
        if chs:
            out.append((g.name, f"{tr('Groupe d acquisition')} {g.name}", chs))
    return out


class GroupRefDialog(QDialog):
    """Choix du groupe (et de ses voies) dont la moyenne / médiane est retirée."""

    def __init__(self, ctx, op, lane=None, parent=None):
        super().__init__(parent)
        self.op = op
        self.setWindowTitle(tr(dict((k, lbl) for k, lbl, _o, _t in KINDS)[op]))
        self.groups = ref_groups(ctx)
        self.combo = QComboBox()
        for _n, lbl, chs in self.groups:
            self.combo.addItem(f"{lbl} ({len(chs)})")
        self.list = QListWidget()
        self.combo.currentIndexChanged.connect(self._fill)
        if lane is not None and self.groups:      # par défaut : le groupe de la voie
            from .dialogs import acq_group
            want = [lane.group] if lane.group else []
            try:
                want.append(acq_group(ctx, lane).name)
            except Exception:
                pass
            for w in want:
                i = next((i for i, g in enumerate(self.groups) if g[0] == w), -1)
                if i >= 0:
                    self.combo.setCurrentIndex(i)
                    break
        self._fill()
        hint = QLabel(tr("Décocher les voies à exclure de la référence (voies bruitées, autre signal…)"))
        hint.setWordWrap(True)
        hint.setStyleSheet(css("color:#565f89;"))
        form = QFormLayout()
        form.addRow(tr("Groupe"), self.combo)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.list, 1)
        lay.addWidget(hint)
        lay.addWidget(bb)
        self.resize(380, 420)

    def _fill(self, *_):
        self.list.clear()
        i = self.combo.currentIndex()
        if not (0 <= i < len(self.groups)):
            return
        for key, name in self.groups[i][2]:
            li = QListWidgetItem(name)
            li.setData(Qt.UserRole, key)
            li.setFlags(li.flags() | Qt.ItemIsUserCheckable)
            li.setCheckState(Qt.Checked)
            self.list.addItem(li)

    def keys(self) -> list[str]:
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.Checked]

    def _ok(self):
        if len(self.keys()) < 2:
            QMessageBox.warning(self, self.windowTitle(), tr("Cocher au moins deux voies."))
            return
        self.accept()

    def params(self) -> dict:
        return {"keys": self.keys(), "group": self.groups[self.combo.currentIndex()][0]}


def ask_group_ref(ctx, op, lane=None, parent=None) -> dict | None:
    """Paramètres d'un retrait de moyenne / médiane de groupe, None = annulé."""
    d = GroupRefDialog(ctx, op, lane, parent)
    return d.params() if d.exec() else None


# ---------------------------------------------------------------------------
class FilterChainDialog(QDialog):
    """Banque de filtres (gauche) et chaîne appliquée aux voies sélectionnées (droite).
    `browse=True` (Signaux ▸ Liste des traitements) : liste de TOUTES les voies à gauche ;
    choisir une voie montre / modifie sa chaîne."""

    def __init__(self, ctx, lanes, parent=None, browse=False):
        super().__init__(parent)
        self.ctx, self.lanes, self.browse = ctx, lanes, browse
        if browse and not lanes:
            cands = self.browse_lanes()
            self.lanes = lanes = cands[:1]
        names = ", ".join(l.name for l in lanes[:4]) + ("…" if len(lanes) > 4 else "")
        self.setWindowTitle(f"{tr('Chaîne de prétraitement')} — {names}")
        self.bank = get_bank()

        self.bank_list = QListWidget()
        self.bank_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.bank_list.itemDoubleClicked.connect(lambda _i: self._add())
        self.chain_list = QListWidget()
        self.chain_list.setDragDropMode(QAbstractItemView.InternalMove)
        self.chain = self._chain_of(lanes[0]) if lanes else []
        self._orig = self._ops(self.chain)

        b_new, b_edit, b_del = QPushButton(tr("Nouveau…")), QPushButton(tr("Modifier…")), QPushButton(tr("Supprimer"))
        b_exp, b_imp = QPushButton(tr("Exporter…")), QPushButton(tr("Importer…"))
        b_exp.clicked.connect(self._export)
        b_imp.clicked.connect(self._import)
        b_new.clicked.connect(self._new)
        b_edit.clicked.connect(self._edit)
        b_del.clicked.connect(self._delete)
        b_add = QPushButton(tr("Ajouter →"))
        b_add.clicked.connect(self._add)
        b_up, b_down, b_rem = QPushButton("↑"), QPushButton("↓"), QPushButton(tr("Retirer"))
        b_up.clicked.connect(lambda: self._move(-1))
        b_down.clicked.connect(lambda: self._move(1))
        b_rem.clicked.connect(self._remove)

        g1 = QGroupBox(tr("Banque de prétraitements"))
        l1 = QGridLayout(g1)
        l1.addWidget(self.bank_list, 0, 0, 1, 3)
        l1.addWidget(b_new, 1, 0)
        l1.addWidget(b_edit, 1, 1)
        l1.addWidget(b_del, 1, 2)
        l1.addWidget(b_exp, 2, 0)
        l1.addWidget(b_imp, 2, 1)
        g2 = QGroupBox(tr("Chaîne appliquée (dans l'ordre, de haut en bas)"))
        l2 = QGridLayout(g2)
        l2.addWidget(self.chain_list, 0, 0, 1, 3)
        l2.addWidget(b_up, 1, 0)
        l2.addWidget(b_down, 1, 1)
        l2.addWidget(b_rem, 1, 2)
        mid = QVBoxLayout()
        mid.addStretch()
        mid.addWidget(b_add)
        mid.addStretch()
        grid = QGridLayout()
        c0 = 0
        if browse:                                   # toutes les voies, avec leur chaîne
            g0 = QGroupBox(tr("Voies"))
            l0 = QVBoxLayout(g0)
            self.lane_list = QListWidget()
            l0.addWidget(self.lane_list)
            self._fill_lanes()
            self.lane_list.currentRowChanged.connect(self._pick_lane)
            grid.addWidget(g0, 0, 0)
            c0 = 1
        grid.addWidget(g1, 0, c0)
        grid.addLayout(mid, 0, c0 + 1)
        grid.addWidget(g2, 0, c0 + 2)
        # à qui appliquer la chaîne : sélection, ou tout un groupe (comme la plage d'affichage)
        self.target = QComboBox()
        self._fill_target()
        trow = QHBoxLayout()
        trow.addWidget(QLabel(tr("Appliquer à")))
        trow.addWidget(self.target, 1)
        hint = QLabel(tr("Double-clic dans la banque = ajouter · glisser dans la chaîne = réordonner"))
        hint.setStyleSheet(css("color:#565f89;"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        bb.accepted.connect(lambda: (self.apply(), self.accept()))
        bb.button(QDialogButtonBox.Apply).clicked.connect(self.apply)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(grid)
        lay.addLayout(trow)
        lay.addWidget(hint)
        lay.addWidget(bb)
        self.resize(1000 if browse else 720, 420)
        self._fill_bank()
        self._fill_chain()
        if browse:
            self.setWindowTitle(tr("Liste des traitements"))
            bb.accepted.disconnect()
            bb.accepted.connect(lambda: (self._pending() is not False) and self.accept())
            bb.rejected.disconnect()
            bb.rejected.connect(lambda: (self._pending() is not False) and self.reject())
            if self.lanes:
                self.lane_list.setCurrentRow(self._browse.index(self.lanes[0]))
        if not self.lanes:                 # édition de la banque seule
            for w in (g2, b_add, self.target):
                w.setEnabled(False)
            if not browse:
                self.setWindowTitle(tr("Banque de prétraitements"))

    # --- voies (mode browse)
    def browse_lanes(self):
        """Voies auxquelles une chaîne s'applique : une seule trace, pas de temps-fréquence."""
        return [l for l in self.ctx.lanes if len(l.traces) == 1 and l.mode != "tf"]

    @staticmethod
    def _chain_of(lane):
        return [{"op": c["op"], **({"p": c["p"]} if "p" in c else {}),
                 "name": process_label(c["op"], c.get("p", {}))}
                for c in process_chain(lane.traces[0].spec)]

    @staticmethod
    def _ops(chain):
        return [(c["op"], json.dumps(c.get("p", {}), sort_keys=True)) for c in chain]

    def _fill_lanes(self):
        self._browse = self.browse_lanes()
        cur = self.lane_list.currentRow()
        self.lane_list.blockSignals(True)
        self.lane_list.clear()
        for l in self._browse:
            ch = self._chain_of(l)
            txt = l.name + ("   —   " + " › ".join(item_label(c) for c in ch) if ch else "")
            li = QListWidgetItem(txt)
            if not l.visible:
                li.setForeground(Qt.gray)
            self.lane_list.addItem(li)
        self.lane_list.setCurrentRow(cur)
        self.lane_list.blockSignals(False)

    def _fill_target(self):
        from .dialogs import add_group_targets
        self.target.clear()
        if self.lanes:
            self.target.addItem(tr("cette voie") if len(self.lanes) == 1
                                else f"{tr('les voies sélectionnées')} ({len(self.lanes)})", "sel")
            add_group_targets(self.target, self.ctx, self.lanes[0])

    def _pending(self):
        """Chaîne modifiée sans être appliquée : proposer de l'appliquer. False = annulé."""
        from PySide6.QtWidgets import QMessageBox
        self._sync_from_widget()
        if not self.lanes or self._ops(self.chain) == self._orig:
            return True
        ans = QMessageBox.question(self, tr("Liste des traitements"),
                                   f"{tr('Appliquer les changements à')} {self.lanes[0].name} ?",
                                   QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
        if ans == QMessageBox.Cancel:
            return False
        if ans == QMessageBox.Yes:
            self.apply()
        return True

    def _pick_lane(self, row):
        if not (0 <= row < len(self._browse)) or (self.lanes and self._browse[row] is self.lanes[0]):
            return
        if self._pending() is False:
            self.lane_list.blockSignals(True)
            self.lane_list.setCurrentRow(self._browse.index(self.lanes[0]))
            self.lane_list.blockSignals(False)
            return
        lane = self._browse[row]
        self.lanes = [lane]
        self.chain = self._chain_of(lane)
        self._orig = self._ops(self.chain)
        self._fill_chain()
        self._fill_target()

    # --- banque
    def _fill_bank(self):
        self.bank_list.clear()
        for it in self.bank:
            self.bank_list.addItem(item_label(it))

    def _new(self):
        d = PresetDialog(None, self)
        if d.exec():
            self.bank.append(d.item())
            set_bank(self.bank)
            self._fill_bank()

    def _edit(self):
        r = self.bank_list.currentRow()
        if r < 0:
            return
        d = PresetDialog(self.bank[r], self)
        if d.exec():
            self.bank[r] = d.item()
            set_bank(self.bank)
            self._fill_bank()
            self.bank_list.setCurrentRow(r)

    def _delete(self):
        rows = sorted({i.row() for i in self.bank_list.selectedIndexes()}, reverse=True)
        for r in rows:
            self.bank.pop(r)
        set_bank(self.bank)
        self._fill_bank()

    def _export(self):
        from .presets import export_file
        export_file(self, "filters", self.bank, "filter_bank")

    def _import(self):
        from PySide6.QtWidgets import QMessageBox
        from .presets import import_file
        r = import_file(self, "filters")
        if r is None:
            return
        _name, data = r
        ans = QMessageBox.question(self, tr("Importer"), tr("Fusionner avec la banque actuelle ? (Non = remplacer)"),
                                   QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
        if ans == QMessageBox.Cancel:
            return
        if ans == QMessageBox.Yes:
            names = {item_label(x) for x in self.bank}
            self.bank += [x for x in data if item_label(x) not in names]
        else:
            self.bank = list(data)
        set_bank(self.bank)
        self._fill_bank()

    # --- chaîne
    def _fill_chain(self):
        self.chain_list.clear()
        for it in self.chain:
            li = QListWidgetItem(item_label(it))
            li.setData(Qt.UserRole, it)
            self.chain_list.addItem(li)

    def _sync_from_widget(self):
        self.chain = [self.chain_list.item(i).data(Qt.UserRole) for i in range(self.chain_list.count())]

    def _add(self):
        self._sync_from_widget()
        for i in sorted({x.row() for x in self.bank_list.selectedIndexes()}):
            it = dict(self.bank[i])
            if it["op"] in GROUP_REF:                # groupe de référence choisi à l'ajout
                p = ask_group_ref(self.ctx, it["op"], self.lanes[0] if self.lanes else None, self)
                if p is None:
                    continue
                it = {"op": it["op"], "p": p, "name": process_label(it["op"], p)}
            self.chain.append(it)
        self._fill_chain()

    def _move(self, d):
        self._sync_from_widget()
        r = self.chain_list.currentRow()
        if 0 <= r < len(self.chain) and 0 <= r + d < len(self.chain):
            self.chain[r], self.chain[r + d] = self.chain[r + d], self.chain[r]
            self._fill_chain()
            self.chain_list.setCurrentRow(r + d)

    def _remove(self):
        self._sync_from_widget()
        r = self.chain_list.currentRow()
        if 0 <= r < len(self.chain):
            self.chain.pop(r)
            self._fill_chain()

    def target_lanes(self):
        """Voies auxquelles appliquer la chaîne. Pour un groupe : seulement les voies
        simples issues d'une voie d'acquisition (pas les superpositions ni les calculs)."""
        from .dialogs import group_targets
        if not self.lanes:
            return []
        wide = group_targets(self.ctx, self.lanes[0], self.target.currentData())
        if wide is None:
            return list(self.lanes)
        return [l for l in wide if len(l.traces) == 1 and base_spec(l.traces[0].spec)["op"] == "ch"]

    def apply(self):
        from .process import _retarget
        self._sync_from_widget()
        chain = [{"op": c["op"], **({"p": c["p"]} if c.get("p") else {})} for c in self.chain]
        for l in self.target_lanes():
            _retarget(self.ctx, l, lambda s: apply_chain(base_spec(s), chain), keep_scale=True)   # plage gardée
        self.ctx.channelsChanged.emit()
        self._orig = self._ops(self.chain)
        if self.browse:
            self._fill_lanes()
