"""Scorage > Liste des événements : tous les événements et marqueurs des pistes,
dans un tableau triable et filtrable (piste, état). Clic sur une ligne = y aller dans
le tracé ; double-clic sur une cellule = modifier (état, début, fin, durée, voie,
commentaire) ; Suppr = supprimer les lignes choisies. Tout passe par le contrôleur
de scorage (Ctrl+Z annule).

QAbstractTableModel sur un index numpy (pysleep.scoring.eventlist) : rapide avec
des dizaines de milliers d'événements (piste « Artefacts »). Rien n'est recalculé
tant que la fenêtre est cachée."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
                               QPushButton, QStyledItemDelegate, QTableView, QVBoxLayout)

from ..scoring.eventlist import EventIndex, is_read_only, signature
from ..scoring.tracks import EventTrack, MarkerTrack
from .i18n import tr
from .theme import css
from .timeaxis import fmt_clock, parse_time

HEADERS = ("Piste", "Début", "Fin", "Début (s)", "Durée (s)", "État", "Voie", "Commentaire")
COL_KEYS = ("track", "clock", "end", "start", "duration", "state", "channel", "comment")
C_TRACK, C_CLOCK, C_END, C_START, C_DUR, C_STATE, C_CHAN, C_COMMENT = range(8)


class EventTableModel(QAbstractTableModel):
    def __init__(self, scoring, parent=None):
        super().__init__(parent)
        self.sc = scoring
        self.ix = EventIndex([])
        self.rows = np.empty(0, np.int64)
        self.track_filter = None          # piste ou None
        self.label_filter = None          # libellé d'état ou None
        self.sort_col, self.sort_desc = C_CLOCK, False
        self._swatch = {}
        self._lock = None
        self.on_edit = None               # rappel(nouvel objet) après une modification

    # --- données
    def rebuild(self):
        self.beginResetModel()
        self.ix = EventIndex(self.sc.tracks)
        self._swatch = {}
        self._apply()
        self.endResetModel()

    def _apply(self):
        tracks = [self.track_filter] if self.track_filter is not None else None
        labels = [self.label_filter] if self.label_filter is not None else None
        rows = self.ix.select(tracks=tracks, labels=labels)
        self.rows = self.ix.order(rows, COL_KEYS[self.sort_col], self.sort_desc)

    def set_filters(self, track, label):
        self.beginResetModel()
        self.track_filter, self.label_filter = track, label
        self._apply()
        self.endResetModel()

    def sort(self, column, order=Qt.AscendingOrder):
        self.layoutAboutToBeChanged.emit()
        self.sort_col, self.sort_desc = column, order == Qt.DescendingOrder
        self._apply()
        self.layoutChanged.emit()

    def item(self, row):
        """(piste, objet) de la ligne affichée `row`."""
        i = int(self.rows[row])
        return self.ix.track(i), self.ix.objs[i]

    def row_of(self, obj) -> int:
        i = self.ix.find(obj)
        if i < 0:
            return -1
        hit = np.flatnonzero(self.rows == i)
        return int(hit[0]) if len(hit) else -1

    # --- Qt
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return tr(HEADERS[section])
        if orientation == Qt.Horizontal and role == Qt.ToolTipRole and section == C_CLOCK:
            return tr("Heure absolue (format de l'axe des temps)")
        return None

    def _state_icon(self, track, code):
        key = (id(track), code)
        ic = self._swatch.get(key)
        if ic is None:
            st = track.state(code)
            pm = QPixmap(10, 10)
            pm.fill(QColor(st.color if st else "#808080"))
            ic = self._swatch[key] = QIcon(pm)
        return ic

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        t, o = self.item(index.row())
        c = index.column()
        is_ev = isinstance(t, EventTrack)
        start = o.start if is_ev else o.time
        end = o.end if is_ev else o.time
        rec = self.sc.ctx.rec
        if role in (Qt.DisplayRole, Qt.EditRole):
            if c == C_TRACK:
                return t.name
            if c == C_CLOCK:
                return fmt_clock(rec.start if rec else None, start)
            if c == C_END:
                return fmt_clock(rec.start if rec else None, end) if is_ev else ""
            if c == C_START:
                return f"{start:.3f}"
            if c == C_DUR:
                return f"{end - start:.3f}" if is_ev else ""
            if c == C_STATE:
                return t.label(o.code) if role == Qt.DisplayRole else o.code
            if c == C_CHAN:
                return getattr(o, "channel", "")
            if c == C_COMMENT:
                return o.comment
        elif role == Qt.DecorationRole:
            if c == C_STATE:
                return self._state_icon(t, o.code)
            if c == C_TRACK and is_read_only(t):
                if self._lock is None:
                    from .icons import lock_icon
                    self._lock = lock_icon(12)
                return self._lock
        elif role == Qt.ToolTipRole:
            if c in (C_CLOCK, C_END) and rec is not None and rec.start is not None:
                from datetime import timedelta
                d = rec.start + timedelta(seconds=start if c == C_CLOCK else end)
                return d.strftime("%d/%m/%Y %H:%M:%S.") + f"{d.microsecond // 1000:03d}"
            if c == C_TRACK and is_read_only(t):
                return tr("Source en lecture seule : les modifications sont enregistrées dans un fichier TSV")
            if c == C_COMMENT and o.comment:
                return o.comment
        elif role == Qt.TextAlignmentRole and c in (C_START, C_DUR):
            return int(Qt.AlignRight | Qt.AlignVCenter)
        return None

    def flags(self, index):
        f = super().flags(index)
        if not index.isValid():
            return f
        t, _o = self.item(index.row())
        c = index.column()
        editable = {C_CLOCK, C_START, C_STATE, C_COMMENT}
        if isinstance(t, EventTrack):
            editable |= {C_END, C_DUR, C_CHAN}
        return f | Qt.ItemIsEditable if c in editable else f

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole or not index.isValid():
            return False
        t, o = self.item(index.row())
        c = index.column()
        is_ev = isinstance(t, EventTrack)
        rec = self.sc.ctx.rec
        start = o.start if is_ev else o.time
        ch = {}
        try:
            if c == C_STATE:
                ch["code"] = int(value)
            elif c == C_COMMENT:
                ch["comment"] = str(value)
            elif c == C_CHAN:
                ch["channel"] = ",".join(x.strip() for x in str(value).split(",") if x.strip())
            elif c in (C_CLOCK, C_END):
                v = parse_time(str(value), rec.start if rec else None, near=start)
                if v is None:
                    self.sc.ctx.status.emit(tr("Heure non reconnue") + f" : {value}")
                    return False
                ch["end" if c == C_END else ("start" if is_ev else "time")] = float(v)
            elif c == C_START:
                ch["start" if is_ev else "time"] = float(str(value).replace(",", "."))
            elif c == C_DUR:
                d = float(str(value).replace(",", "."))
                if d <= 0:
                    return False
                ch["end"] = o.start + d
        except ValueError:
            return False
        new = self.sc.edit_item(t, o, **ch)
        if new is not None and self.on_edit is not None:
            QTimer.singleShot(0, lambda: self.on_edit(new))      # après la fermeture de l'éditeur
        return new is not None


class _Delegate(QStyledItemDelegate):
    """État : liste des états de la piste ; voie : liste des voies (modifiable)."""

    def __init__(self, model, parent=None):
        super().__init__(parent)
        self.model = model

    def createEditor(self, parent, option, index):
        c = index.column()
        if c in (C_STATE, C_CHAN):
            t, o = self.model.item(index.row())
            cb = QComboBox(parent)
            if c == C_STATE:
                for s in t.states:
                    cb.addItem(self.model._state_icon(t, s.code), f"{s.label}  ({s.code})", s.code)
            else:
                cb.setEditable(True)
                cb.addItem(tr("(toutes les voies)"), "")
                rec = self.model.sc.ctx.rec
                for name in ([c_.name for g in rec.groups for c_ in g.channels] if rec is not None else []):
                    cb.addItem(name, name)
            return cb
        return super().createEditor(parent, option, index)

    def setEditorData(self, editor, index):
        if isinstance(editor, QComboBox):
            v = index.data(Qt.EditRole)
            if index.column() == C_STATE:
                editor.setCurrentIndex(max(0, editor.findData(v)))
            else:
                editor.setCurrentText(v or tr("(toutes les voies)"))
            return
        super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        if isinstance(editor, QComboBox):
            if index.column() == C_STATE:
                model.setData(index, editor.currentData())
            else:
                txt = editor.currentText().strip()
                model.setData(index, "" if txt == tr("(toutes les voies)") else txt)
            return
        super().setModelData(editor, model, index)


class EventListDialog(QDialog):
    def __init__(self, scoring, parent=None, docked=False):
        super().__init__(parent)
        self.sc, self.ctx = scoring, scoring.ctx
        self.docked = docked
        self.setWindowTitle(tr("Liste des événements"))
        if docked:
            self.setWindowFlags(Qt.Widget)          # contenu d'un panneau ancrable (pas une fenêtre)
        else:
            self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.model = EventTableModel(scoring, self)
        self.view = QTableView()
        self.view.setModel(self.model)
        self.view.setItemDelegate(_Delegate(self.model, self.view))
        self.view.setSortingEnabled(True)
        self.view.horizontalHeader().setSortIndicator(C_CLOCK, Qt.AscendingOrder)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.view.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.view.verticalHeader().hide()
        self.view.verticalHeader().setDefaultSectionSize(20)
        self.view.setWordWrap(False)
        hh = self.view.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setStretchLastSection(True)
        for c, w in ((C_TRACK, 130), (C_CLOCK, 100), (C_END, 100), (C_START, 90), (C_DUR, 70), (C_STATE, 140),
                     (C_CHAN, 90)):
            self.view.setColumnWidth(c, w)
        self.view.selectionModel().currentRowChanged.connect(self._goto)
        self.view.clicked.connect(lambda ix: self._goto(ix, None))

        self.f_track = QComboBox()
        self.f_state = QComboBox()
        self.f_track.currentIndexChanged.connect(self._track_filter)
        self.f_state.currentIndexChanged.connect(self._state_filter)
        self.count = QLabel()
        self.count.setStyleSheet(css("color:#7f88b5;"))
        b_del = QPushButton(tr("Supprimer"))
        b_del.setToolTip(tr("Supprimer les lignes choisies (Suppr) · Ctrl+Z annule"))
        b_del.clicked.connect(self.delete_selected)
        b_undo = QPushButton(tr("↶ Défaire"))           # Ctrl+Z (et non « Cancel »)
        b_undo.setToolTip("Ctrl+Z")
        b_undo.clicked.connect(self.sc.undo)
        top = QHBoxLayout()
        top.addWidget(QLabel(tr("Piste")))
        top.addWidget(self.f_track, 1)
        top.addWidget(QLabel(tr("État")))
        top.addWidget(self.f_state, 1)
        top.addWidget(self.count)
        bottom = QHBoxLayout()
        hint = QLabel(tr("Clic : aller à l'événement · double-clic : modifier · Suppr : supprimer · Ctrl+Z : annuler"))
        hint.setStyleSheet(css("color:#565f89;"))
        bottom.addWidget(hint, 1)
        bottom.addWidget(b_undo)
        bottom.addWidget(b_del)
        lay = QVBoxLayout(self)
        if docked:
            lay.setContentsMargins(2, 2, 2, 2)
        lay.addLayout(top)
        lay.addWidget(self.view, 1)
        lay.addLayout(bottom)
        if not docked:
            self.resize(900, 480)

        # Suppr : seulement quand la liste a le focus (ancrée, elle est dans la fenêtre principale)
        QShortcut(QKeySequence.Delete, self.view, self.delete_selected, context=Qt.WidgetWithChildrenShortcut)
        if not docked:                              # ancrée : Ctrl+Z est déjà celui de la fenêtre principale
            QShortcut(QKeySequence("Ctrl+Z"), self, self.sc.undo)

        self._sig = None
        self._busy = False
        self.model.on_edit = lambda new: self.refresh(keep=new)
        self._timer = QTimer(self, singleShot=True, interval=250)      # modifications ailleurs (scorage au clavier)
        self._timer.timeout.connect(self.refresh)
        self.sc.changed.connect(self._changed)
        self.ctx.tracksChanged.connect(self._changed)
        self.ctx.recordingOpened.connect(lambda _r: self._changed())

    # ------------------------------------------------------------------
    def showEvent(self, ev):
        super().showEvent(ev)
        self.refresh()

    def _changed(self):
        if self.isVisible():
            self._timer.start()

    def refresh(self, keep=None):
        """Reconstruit l'index si les pistes ont changé (signature : coût = nombre de pistes)."""
        self._timer.stop()
        sig = signature(self.sc.tracks)
        if sig == self._sig:
            return
        self._sig = sig
        row = self.view.currentIndex().row()
        if keep is None:
            keep = self.model.item(row)[1] if 0 <= row < self.model.rowCount() else None
        self._fill_filters()
        self.model.rebuild()
        self._update_count()
        self._select(keep, row)

    def _select(self, obj, fallback=-1):
        r = self.model.row_of(obj) if obj is not None else -1
        if r < 0 and fallback >= 0 and self.model.rowCount():
            r = min(fallback, self.model.rowCount() - 1)
        if r >= 0:
            self._busy = True                    # pas de déplacement de la vue
            ix = self.model.index(r, max(0, self.view.currentIndex().column()))
            self.view.setCurrentIndex(ix)
            self.view.scrollTo(ix)
            self._busy = False

    def _fill_filters(self):
        self._busy = True
        cur_t = self.f_track.currentData()
        tracks = [t for t in self.sc.tracks if isinstance(t, (EventTrack, MarkerTrack))]
        self.f_track.clear()
        self.f_track.addItem(tr("Toutes les pistes"), None)
        for t in tracks:
            n = len(t.events) if isinstance(t, EventTrack) else len(t.markers)
            self.f_track.addItem(f"{t.name}  ({n})", t)
        i = next((k for k in range(1, self.f_track.count()) if self.f_track.itemData(k) is cur_t), 0)
        self.f_track.setCurrentIndex(i)
        self.model.track_filter = self.f_track.currentData()
        self._busy = False
        self._fill_states()

    def _fill_states(self):
        self._busy = True
        cur = self.f_state.currentData()
        t = self.f_track.currentData()
        tracks = [t] if t is not None else [x for x in self.sc.tracks if isinstance(x, (EventTrack, MarkerTrack))]
        labels = sorted({s.label for x in tracks for s in x.states}, key=str.lower)
        self.f_state.clear()
        self.f_state.addItem(tr("Tous les états"), None)
        for lab in labels:
            self.f_state.addItem(lab, lab)
        self.f_state.setCurrentIndex(max(0, self.f_state.findData(cur)) if cur is not None else 0)
        self.model.label_filter = self.f_state.currentData()
        self._busy = False

    def _track_filter(self, _i):
        if self._busy:
            return
        self._fill_states()
        self.model.set_filters(self.f_track.currentData(), self.f_state.currentData())
        self._update_count()

    def _state_filter(self, _i):
        if self._busy:
            return
        self.model.set_filters(self.f_track.currentData(), self.f_state.currentData())
        self._update_count()

    def _update_count(self):
        self.count.setText(f"{self.model.rowCount()} / {len(self.model.ix)}")

    def _goto(self, cur, _prev=None):
        """Aller à l'événement : même largeur de vue (élargie s'il est plus long), début au 1/4."""
        if self._busy or not cur.isValid():
            return
        t, o = self.model.item(cur.row())
        a = o.start if isinstance(t, EventTrack) else o.time
        b = o.end if isinstance(t, EventTrack) else o.time
        c = self.ctx
        w = c.t1 - c.t0
        if b - a > 0.8 * w:
            w = (b - a) / 0.6
        if not (c.t0 <= a and b <= c.t1) or w != c.t1 - c.t0:
            t0 = (a + b) / 2 - w / 2 if b - a > 0.5 * w else a - w / 4
            c.set_view(t0, t0 + w)
        c.set_cursor(a)

    def selected_items(self):
        rows = sorted({ix.row() for ix in self.view.selectionModel().selectedRows()})
        return [self.model.item(r) for r in rows]

    def delete_selected(self):
        items = self.selected_items()
        if not items:
            return
        r = min(ix.row() for ix in self.view.selectionModel().selectedRows())
        n = self.sc.remove_items(items)
        self.refresh()
        if self.model.rowCount():
            self._busy = True
            self.view.selectRow(min(r, self.model.rowCount() - 1))
            self._busy = False
        self.ctx.status.emit(f"{n} {tr('élément(s) supprimé(s)')} — Ctrl+Z {tr('pour annuler')}")


# ---------------------------------------------------------------------------
from .panels import Panel, register  # noqa: E402


@register
class EventListPanel(Panel):
    """La liste des événements en panneau : ancrable (bas, côtés, onglets) ou détachable."""
    title = "Liste des événements"
    area = "bottom"
    visible_by_default = False

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.body = EventListDialog(ctx.scoring, self, docked=True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.body)
