"""Groupes d'affichage : ensembles de voies (EEG, EMG, Accéléro...) partageant
couleur, plage d'affichage et chaîne de traitements. Appliquer un groupe
recopie ces réglages sur toutes ses voies ; une voie ajoutée à un groupe les
reçoit aussitôt."""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QVBoxLayout, QWidget)

from ..core.derived import GROUP_REF, apply_chain, base_spec, process_chain
from .display import unit_prefix
from .i18n import tr
from .theme import css

GROUP_PALETTE = ["#7aa2f7", "#9ece6a", "#e0af68", "#f7768e", "#bb9af7", "#2ac3de", "#ff9e64", "#c0caf5"]


@dataclass
class DisplayGroup:
    name: str
    color: str = "#7aa2f7"
    use_range: bool = False
    lo: float = -1.0
    hi: float = 1.0
    use_chain: bool = False
    chain: list = field(default_factory=list)      # traitements (cf. core.derived.process_chain)
    visible: bool = True

    def to_json(self):
        return dict(self.__dict__)

    @classmethod
    def from_json(cls, d):
        g = cls(d.get("name", "?"))
        for k, v in d.items():
            if hasattr(g, k):
                setattr(g, k, v)
        return g


def members(ctx, g):
    return [l for l in ctx.lanes if l.group == g.name]


def apply_group(ctx, g, lanes=None, emit=True):
    from .process import _retarget
    for l in (lanes if lanes is not None else members(ctx, g)):
        # couleur des tracés : celle du groupe d'affichage (display.trace_color), sauf
        # couleur choisie pour la voie ; hors groupe, celle du groupe d'acquisition
        if g.use_chain:
            _retarget(ctx, l, lambda s: apply_chain(base_spec(s), g.chain))
        if g.use_range:
            l.set_range(g.lo, g.hi)
        l.visible = g.visible
    if emit:
        ctx.channelsChanged.emit()


def group_ref_params(ctx, lane) -> dict:
    """Paramètres d'un retrait de moyenne / médiane de groupe pour une voie : les voies
    d'acquisition (une seule trace, sans calcul entre voies) de son groupe d'affichage, et
    seulement celui-là (le groupe d'acquisition rendrait la référence ambiguë). Une voie sans
    groupe d'affichage tirée d'un canal qui en a un (spectrogramme, voie dupliquée) prend le
    groupe de ce canal. Aucun groupe d'affichage : {} (voie vide, ⚠ sur la voie)."""
    group = lane.group
    if not group:
        base = base_spec(lane.traces[0].spec)
        group = next((l.group for l in ctx.lanes if l is not lane and l.group and len(l.traces) == 1
                      and base_spec(l.traces[0].spec) == base), None)
    if not group:
        return {}
    keys = []
    for l in ctx.lanes:
        if l.group == group and len(l.traces) == 1:
            b = base_spec(l.traces[0].spec)
            if b["op"] == "ch" and b["key"] not in keys:
                keys.append(b["key"])
    return {"keys": keys, "group": group}


def sync_group_refs(ctx) -> bool:
    """Met à jour les voies de référence des retraits de groupe (groupe d'affichage ajouté,
    renommé, quitté, voie ajoutée / retirée...). True si une voie a changé."""
    from .process import _retarget
    changed = False
    for l in ctx.lanes:
        if len(l.traces) != 1:
            continue
        chain = process_chain(l.traces[0].spec)
        if not any(c["op"] in GROUP_REF for c in chain):
            continue
        p = group_ref_params(ctx, l)
        new = [({"op": c["op"], "p": p} if p else {"op": c["op"]}) if c["op"] in GROUP_REF else c for c in chain]
        if new != chain:
            name = l.name                            # « TF EEG1 »... : le nom ne change pas
            _retarget(ctx, l, lambda s, new=new: apply_chain(base_spec(s), new), keep_scale=True)
            l.name = name
            changed = True
    return changed


def get_group(ctx, name):
    return next((g for g in ctx.groups if g.name == name), None)


def add_to_group(ctx, lanes, g):
    for l in lanes:
        l.group = g.name
    apply_group(ctx, g, lanes)


def new_group(ctx, lanes, parent=None):
    name, ok = QInputDialog.getText(parent, tr("Nouveau groupe"), tr("Nom du groupe :"),
                                    text=f"{tr('Groupe')} {len(ctx.groups) + 1}")
    if not ok or not name.strip():
        return None
    g = DisplayGroup(name.strip(), GROUP_PALETTE[len(ctx.groups) % len(GROUP_PALETTE)])
    if lanes:
        lo, hi = lanes[0].range
        g.lo, g.hi = lo, hi
        ch = process_chain(lanes[0].traces[0].spec)
        if ch:
            g.chain, g.use_chain = ch, True
    ctx.groups.append(g)
    if lanes:
        add_to_group(ctx, lanes, g)
    return g


def fill_group_menu(m: QMenu, ctx, lanes, parent=None):
    if lanes:
        m.addAction(tr("Nouveau groupe avec la sélection…"), lambda: new_group(ctx, lanes, parent))
        if ctx.groups:
            sub = m.addMenu(tr("Ajouter au groupe"))
            for g in ctx.groups:
                sub.addAction(g.name, lambda g=g: add_to_group(ctx, lanes, g))
        if any(l.group for l in lanes):
            def rem():
                for l in lanes:
                    l.group = None
                ctx.channelsChanged.emit()
            m.addAction(tr("Retirer du groupe"), rem)
        m.addSeparator()
    m.addAction(tr("Gestionnaire des groupes d'affichage…"), lambda: GroupManager(ctx, parent).exec())
    return m


class GroupManager(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle(tr("Groupes d'affichage"))
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._load)
        b_new, b_del = QPushButton(tr("Nouveau")), QPushButton(tr("Supprimer"))
        b_new.clicked.connect(self._new)
        b_del.clicked.connect(self._delete)
        left = QVBoxLayout()
        left.addWidget(self.list)
        h = QHBoxLayout()
        h.addWidget(b_new)
        h.addWidget(b_del)
        left.addLayout(h)

        self.name = QLineEdit()
        self.color = QPushButton()
        self.color.clicked.connect(self._pick_color)
        self.visible = QCheckBox(tr("Visible"))
        self.use_range = QCheckBox(tr("Imposer la plage"))
        self.lo, self.hi = QDoubleSpinBox(), QDoubleSpinBox()
        for sp in (self.lo, self.hi):
            sp.setRange(-1e12, 1e12)
            sp.setDecimals(4)
        self.use_chain = QCheckBox(tr("Imposer les traitements"))
        self.chain_lbl = QLabel()
        self.chain_lbl.setWordWrap(True)
        b_copy = QPushButton(tr("Copier les traitements de la voie sélectionnée"))
        b_copy.clicked.connect(self._copy_chain)
        b_clear = QPushButton(tr("Aucun traitement"))
        b_clear.clicked.connect(self._clear_chain)
        self.members_lbl = QLabel()
        self.members_lbl.setWordWrap(True)
        form = QFormLayout()
        form.addRow(tr("Nom"), self.name)
        form.addRow(tr("Couleur"), self.color)
        form.addRow("", self.visible)
        form.addRow("", self.use_range)
        form.addRow(tr("Maximum"), self.hi)
        form.addRow(tr("Minimum"), self.lo)
        form.addRow("", self.use_chain)
        form.addRow(tr("Traitements"), self.chain_lbl)
        hb = QHBoxLayout()
        hb.addWidget(b_copy)
        hb.addWidget(b_clear)
        form.addRow("", hb)
        form.addRow(tr("Voies"), self.members_lbl)
        right = QWidget()
        right.setLayout(form)

        b_apply = QPushButton(tr("Appliquer aux voies du groupe"))
        b_apply.clicked.connect(self._apply)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        top = QHBoxLayout()
        top.addLayout(left, 1)
        top.addWidget(right, 2)
        bottom = QHBoxLayout()
        bottom.addWidget(b_apply)
        bottom.addStretch()
        bottom.addWidget(bb)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addLayout(bottom)
        self.resize(620, 420)
        self.factor, self.unit = 1.0, ""
        self._fill()

    def _fill(self):
        self.list.clear()
        for g in self.ctx.groups:
            it = QListWidgetItem(g.name)
            it.setForeground(QColor(g.color))
            self.list.addItem(it)
        if self.ctx.groups:
            self.list.setCurrentRow(0)
        else:
            self._load(-1)

    def cur(self):
        i = self.list.currentRow()
        return self.ctx.groups[i] if 0 <= i < len(self.ctx.groups) else None

    def _load(self, i):
        g = self.cur()
        for w in (self.name, self.color, self.visible, self.use_range, self.lo, self.hi, self.use_chain):
            w.setEnabled(g is not None)
        if g is None:
            self.members_lbl.setText("")
            return
        mem = members(self.ctx, g)
        self.unit = mem[0].unit if mem else ""
        self.factor, shown = unit_prefix(max(abs(g.lo), abs(g.hi)), self.unit)
        self.name.setText(g.name)
        self.color.setStyleSheet(css(f"background:{g.color}; min-height:18px;"))
        self.visible.setChecked(g.visible)
        self.use_range.setChecked(g.use_range)
        for sp, v in ((self.lo, g.lo), (self.hi, g.hi)):
            sp.setSuffix(f" {shown}" if shown else "")
            sp.setValue(v / self.factor)
        self.use_chain.setChecked(g.use_chain)
        self._show_chain(g)
        self.members_lbl.setText(", ".join(l.name for l in mem) or "—")

    def _show_chain(self, g):
        from ..core.derived import process_label
        self.chain_lbl.setText(" → ".join(process_label(c["op"], c.get("p", {})) for c in g.chain) or "—")

    def _store(self):
        g = self.cur()
        if g is None:
            return None
        old = g.name
        g.name = self.name.text().strip() or old
        if g.name != old:
            for l in self.ctx.lanes:
                if l.group == old:
                    l.group = g.name
        g.visible = self.visible.isChecked()
        g.use_range = self.use_range.isChecked()
        g.lo, g.hi = self.lo.value() * self.factor, self.hi.value() * self.factor
        g.use_chain = self.use_chain.isChecked()
        return g

    def _pick_color(self):
        g = self.cur()
        if g is None:
            return
        c = QColorDialog.getColor(QColor(g.color), self)
        if c.isValid():
            g.color = c.name()
            self.color.setStyleSheet(css(f"background:{g.color}; min-height:18px;"))
            self.list.currentItem().setForeground(c)

    def _copy_chain(self):
        g = self.cur()
        if g is None or not self.ctx.selected:
            return
        g.chain = process_chain(self.ctx.selected[0].traces[0].spec)
        g.use_chain = True
        self.use_chain.setChecked(True)
        self._show_chain(g)

    def _clear_chain(self):
        g = self.cur()
        if g is not None:
            g.chain = []
            self._show_chain(g)

    def _new(self):
        g = new_group(self.ctx, list(self.ctx.selected), self)
        if g is not None:
            self._fill()
            self.list.setCurrentRow(len(self.ctx.groups) - 1)

    def _delete(self):
        g = self.cur()
        if g is None:
            return
        for l in members(self.ctx, g):
            l.group = None
        self.ctx.groups.remove(g)
        self._fill()
        self.ctx.channelsChanged.emit()

    def _apply(self):
        g = self._store()
        if g is not None:
            apply_group(self.ctx, g)
            self._fill()

    def reject(self):
        self._store()
        super().reject()
