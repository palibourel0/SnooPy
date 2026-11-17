"""Brique « Voies » : liste des bandes.

Case à cocher = visibilité · glisser-déposer = ordre · sélection partagée avec
la vue des signaux · clic droit (ou Ctrl+clic puis relâcher Ctrl) = menu de
combinaison · double-clic = régler l'échelle · champ de filtre par nom.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QCursor, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QToolButton, QVBoxLayout)

from .. import lanes as lane_actions
from ..dialogs import settings
from ..display import fmt_amp
from ..i18n import tr
from . import Panel, register
from ..theme import css


def _icon(lane, group_color=None, groups=None):
    """[couleur du groupe d'affichage] [couleur(s) de la source : groupe de .bin / traitement]."""
    from PySide6.QtGui import QPainter, QPen
    pm = QPixmap(28, 12)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    if group_color:                                   # case du groupe d'affichage
        p.fillRect(0, 1, 10, 10, QColor(group_color))
    else:                                             # pas de groupe : case vide
        p.setPen(QPen(QColor(90, 96, 130), 1))
        p.drawRect(1, 2, 8, 8)
    from ..display import trace_color
    cols = [trace_color(groups, lane, t) for t in lane.traces][:3]
    w = 12 // len(cols)
    for i, c in enumerate(cols):
        p.fillRect(14 + i * w, 2, w if i < len(cols) - 1 else 12 - i * w, 8, QColor(c))
    p.end()
    return QIcon(pm)


class _List(QListWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self._ctrl = False

    def mousePressEvent(self, ev):
        if ev.modifiers() & Qt.ControlModifier:
            self._ctrl = True
        super().mousePressEvent(ev)

    def keyReleaseEvent(self, ev):
        if ev.key() == Qt.Key_Control and self._ctrl:
            self._ctrl = False
            if len(self.panel.ctx.selected) >= 2:
                self.panel.show_menu()
        super().keyReleaseEvent(ev)


@register
class ChannelsPanel(Panel):
    title = "Voies"            # traduit par la fenêtre principale
    area = "left"

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.filter = QLineEdit(placeholderText=tr("Filtrer… (ex. M, Acc)"))
        self.filter.setClearButtonEnabled(True)
        self.list = _List(self)
        self.list.setIconSize(QSize(28, 12))
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        b_all, b_none = QToolButton(text=tr("Tout")), QToolButton(text=tr("Aucune"))
        b_all.clicked.connect(lambda: self._check_all(True))
        b_none.clicked.connect(lambda: self._check_all(False))
        top = QHBoxLayout()
        top.addWidget(self.filter, 1)
        top.addWidget(b_all)
        top.addWidget(b_none)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        # pistes de scorage affichées sur les signaux (hypnogramme, événements, marqueurs)
        self.lbl_tracks = QLabel(tr("Scorage"))
        self.lbl_tracks.setStyleSheet(css("color:#7f88b5;"))
        self.tracks = QListWidget()
        self.tracks.setIconSize(QSize(28, 12))
        self.tracks.setSelectionMode(QAbstractItemView.NoSelection)
        self.tracks.setToolTip(tr("Case : afficher la piste sur les signaux. Bouton rond : piste ACTIVE, "
                                  "celle que les touches du clavier scorent (une seule)."))
        from PySide6.QtWidgets import QButtonGroup
        self._active_group = QButtonGroup(self)
        self._active_group.setExclusive(True)
        # scorage en haut, puis les canaux
        lay.addWidget(self.lbl_tracks)
        lay.addWidget(self.tracks)
        self.lbl_chans = QLabel(tr("Canaux"))
        self.lbl_chans.setStyleSheet(css("color:#7f88b5; margin-top:4px;"))
        lay.addWidget(self.lbl_chans)
        lay.addLayout(top)
        lay.addWidget(self.list, 1)

        self._busy = False
        self.filter.textChanged.connect(self._apply_filter)
        self.list.itemChanged.connect(self._item_changed)
        self.list.model().rowsMoved.connect(self._reordered)
        self.list.itemDoubleClicked.connect(lambda it: self.ctx.rangeDialogRequested.emit([self._lane(it)]))
        self.list.itemSelectionChanged.connect(self._sel_from_list)
        self.list.customContextMenuRequested.connect(lambda _p: self.show_menu())
        ctx.recordingOpened.connect(lambda _r: self._build())
        ctx.recordingOpened.connect(lambda _r: self._build_tracks())
        ctx.tracksChanged.connect(self._build_tracks)
        ctx.scoring.activeChanged.connect(self._show_active)
        ctx.channelsChanged.connect(self._build)
        ctx.selectionChanged.connect(self._sel_from_ctx)
        ctx.settingsChanged.connect(self._build)

    # ------------------------------------------------------------------
    def _text(self, l):
        pre = {"derived": "ƒ ", "overlay": "≡ "}.get(l.kind, "")
        if not self._details:
            return f"{pre}{l.name}"
        lo, hi = l.range
        ref = max(abs(lo), abs(hi))
        return f"{pre}{l.name}   ·{l.fs:g} Hz  [{fmt_amp(lo, l.unit, ref, l.amp_unit)} … {fmt_amp(hi, l.unit, ref, l.amp_unit)}]"

    def _build(self):
        self._details = settings().value("show_details", False, type=bool)
        self._busy = True
        self.list.clear()
        sel = set(map(id, self.ctx.selected))
        for l in self.ctx.lanes:
            g = next((g for g in self.ctx.groups if g.name == l.group), None) if l.group else None
            it = QListWidgetItem(_icon(l, g.color if g else None, self.ctx.groups), self._text(l))
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsDragEnabled)
            it.setCheckState(Qt.Checked if l.visible else Qt.Unchecked)
            it.setData(Qt.UserRole, l)
            from ..display import spec_color, spec_groups
            rec, fac = self.ctx.rec, self.ctx.factory

            def origin(t):
                gs = spec_groups(t.spec, fac)
                if len(gs) == 1:
                    return f"{tr('acquisition')} {gs[0].name}" + ("" if t.spec["op"] == "ch" else f" ({tr('transformée')})")
                return tr("voie calculée (plusieurs groupes)")
            tr_ = "<br>".join(f"&nbsp;&nbsp;<span style='color:{spec_color(t.spec, fac, rec)}'>■</span> "
                              f"{t.channel.name} — {origin(t)}, {t.channel.fs:g} Hz" for t in l.traces)
            grp = (f"<span style='color:{g.color}'>■</span> {tr('Groupe d affichage')} : {g.name}<br>") if g else ""
            it.setToolTip(f"<b>{l.name}</b><br>{grp}{tr_}<br><span style='color:#7f88b5'>"
                          f"{tr('Double-clic : plage · clic droit : menu')}</span>")
            self.list.addItem(it)
            it.setSelected(id(l) in sel)
        self._apply_filter(self.filter.text())
        self._busy = False

    def _build_tracks(self):
        """Une ligne par piste de scorage : case = l'afficher sur les signaux ; bouton
        rond = piste active (celle que les touches scorent, une seule à la fois)."""
        if getattr(self, "_toggling", False):
            return
        from PySide6.QtWidgets import QCheckBox, QRadioButton, QWidget
        rec = self.ctx.rec
        tracks = rec.tracks if rec is not None else []
        self._busy = True
        self.tracks.clear()
        for b in self._active_group.buttons():
            self._active_group.removeButton(b)
        self._rows = []
        kinds = {"Epoch": tr("hypnogramme"), "Event": tr("événements"), "Marker": tr("marqueurs")}
        for t in tracks:
            col = next((s.color for s in t.states if s.label.upper() not in ("ND", "")), "#808080")
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(4, 0, 4, 0)
            h.setSpacing(6)
            vis = QCheckBox()
            vis.setChecked(t.name not in self.ctx.trace_hidden_tracks)
            vis.setToolTip(tr("Afficher cette piste sur les signaux"))
            vis.toggled.connect(lambda on, t=t: self._track_toggled(t, on))
            act = QRadioButton()
            act.setToolTip(tr("Piste active : les touches du clavier scorent dans cette piste"))
            self._active_group.addButton(act)
            act.toggled.connect(lambda on, t=t: on and self._make_active(t))
            sw = QLabel()
            pm = QPixmap(22, 10)
            pm.fill(QColor(col))
            sw.setPixmap(pm)
            lab = QLabel(f"{t.name}  <span style='color:#7f88b5'>({kinds.get(t.kind, t.kind)})</span>")
            tag = QLabel("⌨ " + tr("actif"))
            tag.setToolTip(tr("Les touches du clavier scorent dans cette piste"))
            arm = QCheckBox("⌨")
            arm.setToolTip(tr("Touches actives : les touches de cette piste scorent aussi, en plus de la piste "
                              "active (refusé si une touche est déjà prise par une piste armée)"))
            arm.toggled.connect(lambda on, t=t, cb=arm: self._arm(t, on, cb))
            for w in (vis, act, sw):
                h.addWidget(w)
            h.addWidget(lab, 1)
            h.addWidget(arm)
            h.addWidget(tag)
            it = QListWidgetItem()
            it.setData(Qt.UserRole, t.name)
            it.setSizeHint(QSize(10, max(row.sizeHint().height(), 22)))
            self.tracks.addItem(it)
            self.tracks.setItemWidget(it, row)
            self._rows.append((t, row, vis, act, lab, tag, arm))
        self.lbl_tracks.setVisible(bool(tracks))
        self.lbl_chans.setVisible(bool(tracks))
        self.tracks.setVisible(bool(tracks))
        row_h = self.tracks.sizeHintForRow(0) if tracks else 20
        self.tracks.setFixedHeight(min(6, max(1, len(tracks))) * max(row_h, 16) + 2 * self.tracks.frameWidth() + 4)
        self.tracks.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._busy = False
        self._show_active()

    def _show_active(self):
        """Ligne de la piste active : bouton coché, nom en gras, fond surligné, « ⌨ actif »."""
        sc = self.ctx.scoring
        active = sc.active
        self._busy = True
        for t, row, _vis, act, lab, tag, arm in getattr(self, "_rows", []):
            on = t is active
            act.setChecked(on)
            arm.setChecked(sc.is_armed(t))
            arm.setEnabled(not on)                  # la piste active est toujours armée
            f = lab.font()
            f.setBold(sc.is_armed(t))
            lab.setFont(f)
            tag.setVisible(on)
            row.setStyleSheet(css("QWidget { background: rgba(122,162,247,48); border-radius: 3px; }"
                                  "QLabel { color: #c0caf5; }") if on else "")
            tag.setStyleSheet(css("color:#7aa2f7; font-weight:bold; background: transparent;"))
        self._busy = False

    def _arm(self, t, on, cb):
        if self._busy:
            return
        conflicts = self.ctx.scoring.set_armed(t, on)
        if conflicts:
            from PySide6.QtWidgets import QMessageBox
            self._busy = True
            cb.setChecked(False)
            self._busy = False
            QMessageBox.warning(self, tr("Touches actives"),
                                f"{t.name} : {tr('touches déjà utilisées par une piste armée')}\n\n"
                                + "\n".join(f"« {k} » {lab} — {tr('déjà')} « {ol} » ({on_})"
                                            for k, lab, on_, ol in conflicts[:12])
                                + f"\n\n{tr('Changez les touches dans Scoring > Définitions des événements.')}")
        self._show_active()

    def _make_active(self, t):
        if self._busy or t is self.ctx.scoring.active:
            return
        if t.name in self.ctx.trace_hidden_tracks:       # piste active : forcément visible
            self.ctx.trace_hidden_tracks.discard(t.name)
            for tt, _row, vis, *_ in self._rows:
                if tt is t:
                    self._busy = True
                    vis.setChecked(True)
                    self._busy = False
            self._emit_tracks()
        self.ctx.scoring.set_active(t)

    def _track_toggled(self, t, on):
        if self._busy:
            return
        hidden = self.ctx.trace_hidden_tracks
        (hidden.discard if on else hidden.add)(t.name)
        self._emit_tracks()

    def _emit_tracks(self):
        self._toggling = True                  # la liste est déjà à jour : ne pas la reconstruire
        try:
            self.ctx.tracksChanged.emit()
        finally:
            self._toggling = False

    def _lane(self, it):
        return it.data(Qt.UserRole)

    def _apply_filter(self, txt):
        txt = txt.lower().strip()
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(bool(txt) and txt not in self._lane(it).name.lower())

    def _check_all(self, on):
        for i in range(self.list.count()):
            it = self.list.item(i)
            if not it.isHidden():
                self._lane(it).visible = on
        self.ctx.channelsChanged.emit()

    def _item_changed(self, it):
        if self._busy:
            return
        l = self._lane(it)
        on = it.checkState() == Qt.Checked
        if l.visible != on:
            targets = self.list.selectedItems() if it.isSelected() else [it]
            for t in targets:
                self._lane(t).visible = on
            self.ctx.channelsChanged.emit()

    def _reordered(self, *_):
        self.ctx.lanes[:] = [self._lane(self.list.item(i)) for i in range(self.list.count())]
        self.ctx.channelsChanged.emit()

    def _sel_from_list(self):
        if self._busy:
            return
        cur = [self._lane(it) for it in self.list.selectedItems()]
        # garder l'ordre de clic (A puis B) pour les différences
        order = [l for l in self.ctx.selected if l in cur] + [l for l in cur if l not in self.ctx.selected]
        self._busy = True
        self.ctx.set_selected(order)
        self._busy = False

    def _sel_from_ctx(self):
        if self._busy:
            return
        self._busy = True
        sel = set(map(id, self.ctx.selected))
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setSelected(id(self._lane(it)) in sel)
        self._busy = False

    def show_menu(self):
        if not self.ctx.selected:
            return
        lane_actions.build_menu(self.ctx, list(self.ctx.selected), self).exec(QCursor.pos())
