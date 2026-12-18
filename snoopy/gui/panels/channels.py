"""Brique « Voies » : liste des bandes.

Case à cocher = visibilité · glisser-déposer = ordre · sélection partagée avec
la vue des signaux · clic droit (ou Ctrl+clic puis relâcher Ctrl) = menu de
combinaison · double-clic = régler l'échelle · champ de filtre par nom.
"""
from __future__ import annotations

from PySide6.QtCore import QItemSelectionModel, QSize, Qt
from PySide6.QtGui import QColor, QCursor, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QToolButton, QVBoxLayout)

from .. import lanes as lane_actions
from ..dialogs import settings
from ..display import fmt_amp
from ..i18n import tr
from . import Panel, register
from ..icons import eye_pixmap, keyboard_pixmap, lock_pixmap
from ..theme import css

COL_W, COL_SPACING = 18, 4          # colonnes à cases des pistes (alignées sur l'en-tête)


def _header(cols, title, indent=0):
    """Ligne d'en-tête : une icône par colonne (avec bulle d'aide), puis le titre."""
    from PySide6.QtWidgets import QWidget
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(5 + indent, 0, 4, 0)
    h.setSpacing(COL_SPACING)
    for pm, tip in cols:
        lab = QLabel()
        lab.setFixedWidth(COL_W)
        lab.setPixmap(pm)
        lab.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        lab.setToolTip(tip)
        h.addWidget(lab)
    t = QLabel(title)
    t.setStyleSheet(css("color:#7f88b5;"))
    h.addWidget(t, 1)
    return w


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
    """Liste des voies. Réordonner : la ligne saisie SUIT la souris (déplacement direct dans la
    liste, sans le glisser-déposer du système, qui saccadait sous Windows) ; la vue des signaux
    n'est mise à jour qu'au relâchement. Plusieurs voies choisies bougent ensemble."""

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self._ctrl = False
        self._press = None              # (élément saisi, position) : glissé possible
        self._moving = None             # éléments déplacés (glissé en cours)
        self._last_y = 0
        from PySide6.QtCore import QTimer
        self._autoscroll = QTimer(self, interval=40)
        self._autoscroll.timeout.connect(self._scroll_step)

    def startDrag(self, actions):       # jamais de glisser-déposer du système
        pass

    def mousePressEvent(self, ev):
        if ev.modifiers() & Qt.ControlModifier:
            self._ctrl = True
        pos = ev.position().toPoint()
        it = self.itemAt(pos)
        plain = not (ev.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier))
        self._press = (it, pos) if ev.button() == Qt.LeftButton and it is not None and plain else None
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._press is None:
            super().mouseMoveEvent(ev)
            return
        from PySide6.QtWidgets import QApplication
        pos = ev.position().toPoint()
        if self._moving is None:
            if (pos - self._press[1]).manhattanLength() < QApplication.startDragDistance():
                return
            it = self._press[0]
            sel = [self.item(i) for i in range(self.count()) if self.item(i).isSelected()]
            self._moving = sel if it in sel else [it]
            self.setCursor(Qt.ClosedHandCursor)
        self._last_y = pos.y()
        self._move_to(pos.y())
        margin = 18
        if pos.y() < margin or pos.y() > self.viewport().height() - margin:
            if not self._autoscroll.isActive():
                self._autoscroll.start()
        else:
            self._autoscroll.stop()

    def _scroll_step(self):
        sb = self.verticalScrollBar()
        sb.setValue(sb.value() + (-1 if self._last_y < 18 else 1))
        self._move_to(self._last_y)

    def _move_to(self, y):
        """Place les éléments déplacés à la hauteur y (seulement la liste : rapide)."""
        target = self.itemAt(5, max(0, min(y, self.viewport().height() - 1)))
        moving = self._moving
        if target is None or target in moving:
            return
        rows = [self.row(it) for it in moving]
        t = self.row(target)
        down = t > rows[0]
        self.blockSignals(True)                   # pas de sélection / case émise à chaque pas
        try:
            cur = self.currentItem()
            for r in sorted(rows, reverse=True):
                self.takeItem(r)
            t = self.row(target) + (1 if down else 0)
            for k, it in enumerate(moving):
                self.insertItem(t + k, it)
                it.setSelected(True)
            if cur is not None and cur in moving:
                self.setCurrentItem(cur, QItemSelectionModel.NoUpdate)
        finally:
            self.blockSignals(False)

    def mouseReleaseEvent(self, ev):
        moving, self._moving, self._press = self._moving, None, None
        self._autoscroll.stop()
        if moving is None:
            super().mouseReleaseEvent(ev)
            return
        self.unsetCursor()
        self.panel._reordered()                    # une seule mise à jour des signaux (liste reconstruite)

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
        self.list.setDragEnabled(True)             # (clic sur une voie déjà choisie : garde la sélection)
        self.list.setDragDropMode(QAbstractItemView.DragOnly)   # réordonner : voir _List (sans glisser-déposer)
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
        self.tracks_head = _header([(eye_pixmap(13), tr("Afficher sur les signaux")),
                                    (keyboard_pixmap(14), tr("Piste active : scorée au clavier. Pistes d'états : "
                                                             "une seule active (cadre orange)")),
                                    (lock_pixmap(13), tr("Verrouiller : la piste ne peut plus être modifiée "
                                                         "(clavier, souris, liste des événements, Ctrl+Z)"))],
                                   tr("Piste"))
        # scorage en haut, puis les canaux
        lay.addWidget(self.lbl_tracks)
        lay.addWidget(self.tracks_head)
        lay.addWidget(self.tracks)
        self.lbl_chans = QLabel(tr("Canaux"))
        self.lbl_chans.setStyleSheet(css("color:#7f88b5; margin-top:4px;"))
        lay.addWidget(self.lbl_chans)
        lay.addLayout(top)
        lay.addWidget(_header([(eye_pixmap(13), tr("Afficher la voie"))], tr("Voie"), indent=1))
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
        ctx.scoring.lockChanged.connect(self._build_tracks)      # cadenas rétablis depuis la vue
        ctx.channelsChanged.connect(self._build)
        ctx.problemsChanged.connect(self._build)      # ⚠ : traitement impossible sur une voie
        ctx.selectionChanged.connect(self._sel_from_ctx)
        ctx.settingsChanged.connect(self._build)

    # ------------------------------------------------------------------
    def _text(self, l):
        from ..display import lane_problem
        pre = ("⚠ " if lane_problem(l) else "") + {"derived": "ƒ ", "overlay": "≡ "}.get(l.kind, "")
        if not self._details:
            return f"{pre}{l.name}"
        lo, hi = l.range
        ref = max(abs(lo), abs(hi))
        return f"{pre}{l.name}   ·{l.fs:g} Hz  [{fmt_amp(lo, l.unit, ref, l.amp_unit)} … {fmt_amp(hi, l.unit, ref, l.amp_unit)}]"

    def _build(self):
        if getattr(self, "_own_reorder", False):    # ordre changé depuis la liste : elle est déjà à jour
            return
        self._details = settings().value("show_details", False, type=bool)
        self._busy = True
        sb = self.list.verticalScrollBar()
        scroll = sb.value()                          # la liste est reconstruite : garder la position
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
            from ..display import lane_problem
            why = lane_problem(l)
            warn = f"<span style='color:#f7768e'>⚠ {why}</span><br>" if why else ""
            it.setToolTip(f"<b>{l.name}</b><br>{warn}{grp}{tr_}<br><span style='color:#7f88b5'>"
                          f"{tr('Double-clic : plage · clic droit : menu')}</span>")
            self.list.addItem(it)
            it.setSelected(id(l) in sel)
        self._apply_filter(self.filter.text())
        self.list.doItemsLayout()                    # maximum à jour avant de rétablir la position
        sb.setValue(min(scroll, sb.maximum()))
        self._busy = False

    def _build_tracks(self):
        """Une ligne par piste de scorage : œil = l'afficher sur les signaux ; clavier = piste
        ACTIVE (ses touches scorent ; plusieurs possibles, sans touche en double) ; cadenas =
        source en lecture seule. Clic sur le nom = piste montrée dans le panneau Scoring."""
        if getattr(self, "_toggling", False):
            return
        from PySide6.QtWidgets import QCheckBox, QWidget
        from ...scoring.eventlist import is_read_only
        rec = self.ctx.rec
        tracks = rec.tracks if rec is not None else []
        self._busy = True
        self.tracks.clear()
        self._rows = []
        kinds = {"Epoch": tr("états"), "Event": tr("événements"), "Marker": tr("marqueurs")}
        for t in tracks:
            row = QWidget()
            row.setContextMenuPolicy(Qt.CustomContextMenu)
            row.customContextMenuRequested.connect(lambda _p, t=t: self._track_menu(t))
            h = QHBoxLayout(row)
            h.setContentsMargins(4, 0, 4, 0)
            h.setSpacing(COL_SPACING)
            vis = QCheckBox()
            vis.setFixedWidth(COL_W)
            vis.setChecked(t.name not in self.ctx.trace_hidden_tracks)
            vis.setToolTip(tr("Afficher cette piste sur les signaux"))
            vis.toggled.connect(lambda on, t=t: self._track_toggled(t, on))
            act = QCheckBox()
            act.setFixedWidth(COL_W)
            act.setToolTip(tr("Piste active : ses touches scorent au clavier. Pistes d'états : une seule active "
                              "(cadre orange). Événements, marqueurs : plusieurs possibles, sans touche en double."))
            act.toggled.connect(lambda on, t=t, cb=act: self._set_active(t, on, cb))
            lock = QToolButton()
            lock.setCheckable(True)
            lock.setAutoRaise(True)
            lock.setFixedWidth(COL_W)
            lock.setChecked(self.ctx.scoring.is_locked(t))
            self._lock_look(lock)
            lock.toggled.connect(lambda on, t=t, b=lock: self._lock_toggled(t, on, b))
            lab = QLabel(f"{t.name}  <span style='color:#7f88b5'>({kinds.get(t.kind, t.kind)})</span>")
            tip = (tr("Clic : montrer cette piste dans le panneau Scoring (et l'activer)") + "\n"
                   + tr("Clic droit : affichage sur les signaux, hauteur dans le bandeau"))
            if is_read_only(t):           # plus de colonne cadenas : l'info reste dans la bulle
                tip += "\n" + tr("Source en lecture seule : les modifications sont enregistrées dans un fichier TSV")
            lab.setToolTip(tip)
            lab.setCursor(Qt.PointingHandCursor)
            lab.mousePressEvent = lambda _ev, t=t: self._make_current(t)
            for w in (vis, act, lock):         # (couleurs : celles des états)
                h.addWidget(w)
            h.addWidget(lab, 1)
            it = QListWidgetItem()
            it.setData(Qt.UserRole, t.name)
            it.setSizeHint(QSize(10, max(row.sizeHint().height(), 22)))
            self.tracks.addItem(it)
            self.tracks.setItemWidget(it, row)
            self._rows.append((t, row, vis, act, lab))
        self.lbl_tracks.setVisible(bool(tracks))
        self.tracks_head.setVisible(bool(tracks))
        self.lbl_chans.setVisible(bool(tracks))
        self.tracks.setVisible(bool(tracks))
        row_h = self.tracks.sizeHintForRow(0) if tracks else 20
        self.tracks.setFixedHeight(min(6, max(1, len(tracks))) * max(row_h, 16) + 2 * self.tracks.frameWidth() + 4)
        self.tracks.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._busy = False
        self._show_active()

    def _track_menu(self, t):
        """Clic droit sur une piste : affichage (ombrage / bandeau / les deux), couleur, hauteur."""
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        self.ctx.scoring.fill_track_display_menu(m, t, self)
        m.exec(QCursor.pos())

    @staticmethod
    def _lock_look(b):
        """Cadenas : plein et orange = verrouillée ; estompé = modifiable."""
        from PySide6.QtGui import QIcon
        on = b.isChecked()
        b.setIcon(QIcon(lock_pixmap(13, "#e0af68" if on else "#3b4261")))
        b.setToolTip(tr("Piste verrouillée : aucune modification possible. Clic pour déverrouiller.") if on
                     else tr("Clic pour verrouiller cette piste (plus aucune modification)"))

    def _lock_toggled(self, t, on, b):
        if self._busy:
            return
        self.ctx.scoring.set_locked(t, on)
        self._lock_look(b)
        self.ctx.status.emit(f"{'🔒' if on else '🔓'} {t.name} : "
                             + (tr("piste verrouillée") if on else tr("piste déverrouillée")))

    def _show_active(self):
        """Pistes actives : case clavier cochée, nom en gras ; piste courante (panneau Scoring) surlignée."""
        sc = self.ctx.scoring
        self._busy = True
        for t, row, _vis, act, lab in getattr(self, "_rows", []):
            on = sc.is_active(t)
            act.setChecked(on)
            f = lab.font()
            f.setBold(on)
            lab.setFont(f)
            row.setStyleSheet(css("QWidget { background: rgba(122,162,247,48); border-radius: 3px; }"
                                  "QLabel { color: #c0caf5; }") if t is sc.active else "")
        self._busy = False

    def _set_active(self, t, on, cb):
        if self._busy:
            return
        from ..scoring import toggle_active
        if on:
            self._ensure_visible(t)
        toggle_active(self.ctx.scoring, t, on, self)
        self._show_active()

    def _ensure_visible(self, t):
        if t.name in self.ctx.trace_hidden_tracks:       # piste active : visible
            self.ctx.trace_hidden_tracks.discard(t.name)
            for tt, _row, vis, *_ in self._rows:
                if tt is t:
                    self._busy = True
                    vis.setChecked(True)
                    self._busy = False
            self._emit_tracks()

    def _make_current(self, t):
        if t is self.ctx.scoring.active:
            return
        self._ensure_visible(t)
        sc = self.ctx.scoring
        if sc.is_active(t):                              # déjà active : seulement la montrer
            sc._set_current(t)
            sc.activeChanged.emit()
        else:
            sc.set_active(t)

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
        self._own_reorder = True
        try:
            self.ctx.channelsChanged.emit()
        finally:
            self._own_reorder = False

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
