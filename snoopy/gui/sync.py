"""Synchronisation de n'importe quelle source par repères multi-sources (calcul :
snoopy/core/timesync.py).

Un REPÈRE = un même événement vu dans plusieurs sources (groupe d'acquisition, caméra,
trace GPS). On le marque dans chaque source où il est visible :
  * voie : clic droit ▸ « Synchro : marquer ici » (groupe d'acquisition de la voie) ;
  * vidéo : clic droit dans l'image ▸ « Synchro : marquer cette image » ;
  * GPS : menu GPS ▸ <trace> ▸ « Synchro : marquer ici » (point à l'instant du curseur) ;
  * toute source : fenêtre Synchronisation ▸ « Marquer au curseur ».
Une source déjà marquée dans le repère en cours commence le repère suivant.

La fenêtre (Outils ▸ Synchronisation…) choisit la RÉFÉRENCE (ne bouge pas) et, pour
chaque autre source : groupe entier ou fichier par fichier, décalage seul ou décalage +
dérive, intervalles entre fichiers corrigés ou non ; groupes liés recalés ensemble (option).
« Annuler le dernier recalage » et « Revenir à l'origine » réparent une erreur ; les heures
d'origine restent toujours dans le .exp. Les repères sont mémorisés dans le .pysleep.
"""
from __future__ import annotations

import os

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout,
                               QHeaderView, QLabel, QMenu, QPushButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout)

from ..core import timesync as TS
from .i18n import tr
from .theme import css

SYNC_COLOR = "#bb9af7"
UNDO_MAX = 30                    # recalages gardés dans l'historique


def short_name(key: str) -> str:
    kind, _s, name = key.partition(":")
    return {"group": "", "camera": "▶ ", "gps": "⌖ "}.get(kind, "") + name


# ---------------------------------------------------------------------------
# Repères
# ---------------------------------------------------------------------------
class SyncMarkers(QObject):
    changed = Signal()
    dialogRequested = Signal()

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.markers: list[dict] = []        # [{"marks": {clé de source: marque}}]
        self.visible = False                 # repères dessinés : en cours de marquage / fenêtre ouverte
        self._new = False                    # prochaine marque : nouveau repère
        # historique des recalages : [{"path", "label", "when", "snap" (état AVANT)}] ; gardé dans le
        # .pysleep : « Annuler le dernier recalage » marche aussi après une relance du logiciel
        self.undo: list[dict] = []

    def set_visible(self, on):
        if bool(on) != self.visible:
            self.visible = bool(on)
            self.changed.emit()

    # --- repères
    def new_marker(self):
        self._new = True
        self.ctx.status.emit(tr("Synchro : la prochaine marque commence un nouveau repère"))

    def add(self, key, mark):
        if mark is None:
            return
        if self._new or not self.markers or key in self.markers[-1]["marks"]:
            self.markers.append({"marks": {}})
            self._new = False
        m = self.markers[-1]
        m["marks"][key] = mark
        self.visible = True
        n = len(self.markers)
        others = [short_name(k) for k in m["marks"] if k != key]
        self.ctx.status.emit(f"{tr('Repère')} {n} : {short_name(key)} {tr('marqué')}"
                             + (f" ({tr('avec')} {', '.join(others)})" if others else
                                f" — {tr('marquez le même événement dans une autre source')}"))
        self.changed.emit()

    def add_at(self, key, t):
        """Marque la source `key` à l'instant t (curseur)."""
        rec = self.ctx.rec
        mark = TS.mark_for(rec, key, t) if rec is not None else None
        if mark is None:
            self.ctx.status.emit(f"{short_name(key)} : {tr('pas de données à cet instant')}")
            return
        self.add(key, mark)

    def add_video(self, cam, f, v):
        self.add(TS.key_of("camera", cam.name), {"file": os.path.basename(f.path), "v": float(v)})

    def add_signal(self, group, seg, i):
        self.add(TS.key_of("group", group.name), {"file": os.path.basename(seg.path), "i": int(i)})

    def remove(self, k):
        if 0 <= k < len(self.markers):
            self.markers.pop(k)
            self.changed.emit()

    def remove_mark(self, k, key):
        if 0 <= k < len(self.markers):
            self.markers[k]["marks"].pop(key, None)
            if not self.markers[k]["marks"]:
                self.markers.pop(k)
            self.changed.emit()

    def clear(self):
        self.markers = []
        self.changed.emit()

    def load(self, data, undo=None):
        self.markers = TS.upgrade_markers(data)
        path = self.ctx.rec.path if self.ctx.rec is not None else None
        if undo is not None:                     # historique enregistré (relance du logiciel)
            out = []
            for u in undo if isinstance(undo, list) else []:
                snap = TS.snap_from_json(u.get("snap", {})) if isinstance(u, dict) else None
                if snap is not None:
                    out.append({"path": path, "label": str(u.get("label", "")), "when": str(u.get("when", "")),
                                "snap": snap})
            self.undo = out
        else:
            self.undo = [u for u in self.undo if u["path"] == path]
        self.changed.emit()

    def push_undo(self, rec, label, snap=None):
        """État d'avant un recalage ajouté à l'historique (par défaut : l'état actuel)."""
        from datetime import datetime
        self.undo.append({"path": rec.path, "label": label, "when": datetime.now().strftime("%Y-%m-%d %H:%M"),
                          "snap": snap if snap is not None else TS.snapshot(rec)})
        del self.undo[:-UNDO_MAX]

    def undo_json(self):
        return [{"label": u["label"], "when": u["when"], "snap": TS.snap_to_json(u["snap"])} for u in self.undo]

    def to_json(self):
        return [m for m in self.markers if m.get("marks")]

    # --- positions actuelles
    def sources(self) -> list[str]:
        """Sources marquées, dans l'ordre de l'enregistrement (groupes, caméras, GPS)."""
        rec = self.ctx.rec
        used = {k for m in self.markers for k in m["marks"]}
        order = TS.all_sources(rec) if rec is not None else []
        return [k for k in order if k in used] + sorted(used - set(order))

    def time(self, n, key):
        """Position actuelle (s) de la marque de `key` dans le repère n (0-based), ou None."""
        rec = self.ctx.rec
        h = self.markers[n]["marks"].get(key)
        loc = TS.locate(rec, key, h) if rec is not None and h else None
        return None if loc is None else loc.t_now


SyncPairs = SyncMarkers                     # ancien nom


def video_point(panel, gi):
    """(caméra, fichier, temps local) de l'image affichée par le panneau vidéo."""
    d = panel.decoders[gi]
    t = panel.video_time()
    f = d._file_at(t)
    if f is None:
        return None
    local = (t - f.start) / (f.scale or 1.0)
    if f.timestamps:                          # fichier timer : heure exacte de l'image affichée
        from ..io.videotimers import frame_at, read_timers
        times = read_timers(f.timestamps)
        if times is not None and len(times):
            local = float(times[frame_at(times, local)])
    return d.group, f, local


def signal_point(ctx, lane, t):
    """(groupe d'acquisition, fichier, n° d'échantillon) à l'instant t sur la voie."""
    from .dialogs import acq_group
    if lane is None:
        return None
    g = acq_group(ctx, lane)
    s = int(round(t * g.fs))
    for seg in g.segments:
        if seg.start_sample <= s < seg.start_sample + seg.n_samples:
            return g, seg, s - seg.start_sample
    return None


# ---------------------------------------------------------------------------
# Fenêtre
# ---------------------------------------------------------------------------
MODES = (("group", "Groupe entier"), ("file", "Fichier par fichier"))


class SyncDialog(QDialog):
    def __init__(self, ctx, apply_fn, parent=None, reset_fn=None, undo_fn=None):
        super().__init__(parent)
        self.ctx, self.sync, self.apply_fn = ctx, ctx.sync, apply_fn
        self.reset_fn, self.undo_fn = reset_fn, undo_fn
        self.setWindowTitle(tr("Synchronisation"))
        self._opts: dict[str, dict] = {}         # options par source (gardées tant que la fenêtre vit)
        self._actions = []

        # repères
        self.table = QTableWidget(0, 1)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self._goto)
        b_new = QPushButton(tr("Nouveau repère"))
        b_new.setToolTip(tr("La prochaine marque commence un nouveau repère (sinon : automatique quand une "
                            "source déjà marquée l'est à nouveau)"))
        b_new.clicked.connect(self.sync.new_marker)
        self.b_mark = QPushButton(tr("Marquer au curseur ▾"))
        self.b_mark.setToolTip(tr("Marque une source à l'instant du curseur (utile pour le GPS)"))
        self.b_mark.clicked.connect(self._mark_menu)
        b_del, b_clear = QPushButton(tr("Retirer la marque")), QPushButton(tr("Tout effacer"))
        b_del.setToolTip(tr("Retire les marques sélectionnées (ligne : tout le repère)"))
        b_del.clicked.connect(self._delete)
        b_clear.clicked.connect(self.sync.clear)
        tools = QHBoxLayout()
        for b in (b_new, self.b_mark, b_del, b_clear):
            tools.addWidget(b)
        tools.addStretch()

        # référence et sources à recaler
        ref_row = QHBoxLayout()
        ref_row.addWidget(QLabel(f"<b>{tr('Référence (ne bouge pas)')}</b> :"))
        self.ref = QComboBox()
        self.ref.currentIndexChanged.connect(lambda *_: self._refresh_moves())
        ref_row.addWidget(self.ref, 1)
        self.moves = QTableWidget(0, 6)
        self.moves.setHorizontalHeaderLabels([tr("Recaler"), tr("Source"), tr("Mode"), tr("Dérive"),
                                              tr("Intervalles entre fichiers"), tr("Résultat")])
        self.moves.verticalHeader().hide()
        self.moves.setEditTriggers(QAbstractItemView.NoEditTriggers)
        hh = self.moves.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(5, QHeaderView.Stretch)
        self.moves.horizontalHeaderItem(3).setToolTip(tr("Décalage + dérive (horloge trop rapide / trop lente) : "
                                                         "2 repères ou plus, éloignés"))
        self.moves.horizontalHeaderItem(4).setToolTip(
            tr("Dérive sur tout le groupe : les intervalles entre fichiers sont aussi corrigés (horloge qui "
               "dérive en continu). Décoché : chaque fichier s'étire depuis son propre début."))
        self.linked = QCheckBox(tr("Recaler aussi les groupes liés (même enregistreur)"))
        self.linked.setChecked(True)
        self.linked.setToolTip(tr("Lier des groupes : clic droit sur la ligne d'un groupe dans le navigateur ▸ "
                                  "Lier à"))
        self.linked.toggled.connect(lambda *_: self._compute())
        self.preview = QLabel()
        self.preview.setWordWrap(True)
        self.preview.setStyleSheet(css("color:#e0af68;"))
        hint = QLabel(tr("Marquer le même événement dans chaque source : clic droit sur une voie ▸ « Synchro : "
                         "marquer ici », clic droit dans l'image vidéo ▸ « Synchro : marquer cette image », "
                         "menu GPS ▸ trace ▸ « Synchro : marquer au curseur », ou « Marquer au curseur ». "
                         "Double-clic sur une marque : y aller."))
        hint.setWordWrap(True)
        hint.setStyleSheet(css("color:#565f89;"))

        bb = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Close)
        self.b_apply = bb.button(QDialogButtonBox.Apply)
        self.b_apply.setText(tr("Recaler"))
        self.b_apply.clicked.connect(self._apply)
        self.b_undo = QPushButton(tr("Annuler le dernier recalage"))
        self.b_undo.clicked.connect(self._undo)
        bb.addButton(self.b_undo, QDialogButtonBox.ResetRole)
        self.b_reset = QPushButton(tr("Revenir à l'origine ▾"))
        self.b_reset.setToolTip(tr("Remet une source à sa position d'origine (heures des fichiers) : décalage "
                                   "et dérive annulés"))
        self.b_reset.clicked.connect(self._reset_menu)
        bb.addButton(self.b_reset, QDialogButtonBox.ResetRole)
        bb.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"<b>{tr('Repères')}</b>"))
        lay.addWidget(self.table, 2)
        lay.addLayout(tools)
        lay.addLayout(ref_row)
        lay.addWidget(self.moves, 1)
        lay.addWidget(self.linked)
        lay.addWidget(self.preview)
        lay.addWidget(hint)
        lay.addWidget(bb)
        self.resize(940, 600)
        self.sync.changed.connect(self._refresh)
        self._refresh()

    def showEvent(self, ev):
        super().showEvent(ev)
        self.sync.set_visible(True)
        self._refresh()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self.sync.set_visible(False)         # fenêtre fermée : repères masqués (gardés dans le .pysleep)

    # --- affichage
    def _refresh(self):
        rec = self.ctx.rec
        srcs = self.sync.sources()
        self._cols = srcs
        self.table.setColumnCount(1 + len(srcs))
        self.table.setHorizontalHeaderLabels([tr("Repère")] + [short_name(k) for k in srcs])
        self.table.setRowCount(len(self.sync.markers))
        from .timeaxis import fmt_clock
        for r, m in enumerate(self.sync.markers):
            self.table.setItem(r, 0, QTableWidgetItem(str(r + 1)))
            for c, k in enumerate(srcs, 1):
                t = self.sync.time(r, k) if k in m["marks"] else None
                txt = "" if k not in m["marks"] else ("?" if t is None else fmt_clock(rec.start, t))
                self.table.setItem(r, c, QTableWidgetItem(txt))
        self.table.resizeColumnsToContents()
        # référence : garder le choix
        cur = self.ref.currentData()
        self.ref.blockSignals(True)
        self.ref.clear()
        for k in srcs:
            self.ref.addItem(short_name(k), k)
        if cur in srcs:
            self.ref.setCurrentIndex(srcs.index(cur))
        elif rec is not None and rec.groups and TS.key_of("group", rec.groups[0].name) in srcs:
            self.ref.setCurrentIndex(srcs.index(TS.key_of("group", rec.groups[0].name)))
        self.ref.blockSignals(False)
        self.b_undo.setEnabled(bool(self.sync.undo))
        last = self.sync.undo[-1] if self.sync.undo else None
        self.b_undo.setToolTip(f"{tr('Annule')} : {last['label']} ({last['when']})" if last else
                               tr("Aucun recalage à annuler"))
        self._refresh_moves()

    def _refresh_moves(self):
        ref = self.ref.currentData()
        keys = [k for k in self._cols if k != ref]
        self.moves.setRowCount(len(keys))
        self._move_keys = keys
        for r, k in enumerate(keys):
            o = self._opts.setdefault(k, {"on": True, "mode": "group", "drift": False, "gaps": True})
            kind = k.partition(":")[0]
            cb = QCheckBox()
            cb.setChecked(o["on"])
            cb.toggled.connect(lambda v, k=k: self._set(k, "on", v))
            self.moves.setCellWidget(r, 0, _center(cb))
            src = TS.source(self.ctx.rec, k)[1] if self.ctx.rec is not None else None
            link = getattr(src, "link", "") if kind == "group" else ""
            name = short_name(k) + (f"  🔗 {', '.join(g.name for g in TS.linked_groups(self.ctx.rec, src))}"
                                    if link else "")
            self.moves.setItem(r, 1, QTableWidgetItem(name))
            mode = QComboBox()
            for v, lab in MODES:
                mode.addItem(tr(lab), v)
            mode.setCurrentIndex(0 if o["mode"] == "group" else 1)
            mode.setEnabled(kind != "gps")
            mode.currentIndexChanged.connect(lambda _i, k=k, w=mode: self._set(k, "mode", w.currentData()))
            self.moves.setCellWidget(r, 2, mode)
            dr = QCheckBox()
            dr.setChecked(o["drift"])
            dr.setEnabled(not (kind == "group" and o["mode"] == "file"))
            if kind == "group" and o["mode"] == "file":
                dr.setToolTip(tr("Fichier par fichier : décalage seul pour les signaux (la dérive se corrige "
                                 "sur le groupe entier)"))
            dr.toggled.connect(lambda v, k=k: self._set(k, "drift", v))
            self.moves.setCellWidget(r, 3, _center(dr))
            gp = QCheckBox()
            gp.setChecked(o["gaps"])
            gp.setEnabled(o["drift"] and o["mode"] == "group" and kind != "gps")
            gp.toggled.connect(lambda v, k=k: self._set(k, "gaps", v))
            self.moves.setCellWidget(r, 4, _center(gp))
        self._compute()

    def _set(self, k, opt, v):
        self._opts[k][opt] = v
        if opt in ("mode", "drift"):
            self._refresh_moves()
        else:
            self._compute()

    def _compute(self):
        rec, ref = self.ctx.rec, self.ref.currentData()
        self._actions = []
        if rec is None or ref is None:
            self.preview.setText(tr("Marquez un même événement dans au moins deux sources."))
            self.b_apply.setEnabled(False)
            return
        moves = [TS.Move(k, o["mode"], o["drift"], o["gaps"]) for k, o in
                 ((k, self._opts[k]) for k in self._move_keys) if o["on"]]
        acts, errs = TS.plan(rec, self.sync.markers, ref, moves, self.linked.isChecked())
        self._actions = acts
        by = {a.key: a for a in acts}
        for r, k in enumerate(self._move_keys):
            a = by.get(k)
            if a is None:
                txt = ""
            else:
                worst = max((abs(v) for v in a.residuals.values()), default=0.0)
                txt = a.text.partition(" : ")[2] or a.text
                if a.residuals:
                    txt += f"  — {tr('écart restant max')} {worst:.3f} s"
            self.moves.setItem(r, 5, QTableWidgetItem(txt))
        lines = [a.text for a in acts if a.linked_from] + [f"⚠ {e}" for e in errs]
        self.preview.setText("\n".join(lines))
        self.b_apply.setEnabled(bool(acts))

    # --- actions
    def _mark_menu(self):
        rec = self.ctx.rec
        if rec is None:
            return
        m = QMenu(self)
        for k in TS.all_sources(rec):
            m.addAction(short_name(k), lambda k=k: self.sync.add_at(k, self.ctx.cursor))
        m.exec(self.b_mark.mapToGlobal(self.b_mark.rect().bottomLeft()))

    def _reset_menu(self):
        rec = self.ctx.rec
        if rec is None or self.reset_fn is None:
            return
        m = QMenu(self)
        for k in TS.all_sources(rec):
            m.addAction(short_name(k), lambda k=k: self.reset_fn([k], self.linked.isChecked()))
        m.addSeparator()
        m.addAction(tr("Toutes les sources"), lambda: self.reset_fn(TS.all_sources(rec), False))
        m.exec(self.b_reset.mapToGlobal(self.b_reset.rect().bottomLeft()))

    def _delete(self):
        sel = self.table.selectedIndexes()
        for r in sorted({i.row() for i in sel if i.column() == 0}, reverse=True):
            self.sync.remove(r)
        for i in sorted((i for i in sel if i.column() > 0), key=lambda i: -i.row()):
            if i.column() - 1 < len(self._cols):
                self.sync.remove_mark(i.row(), self._cols[i.column() - 1])

    def _goto(self, r, c):
        if not 0 <= r < len(self.sync.markers):
            return
        keys = [self._cols[c - 1]] if c > 0 else list(self.sync.markers[r]["marks"])
        t = next((x for x in (self.sync.time(r, k) for k in keys) if x is not None), None)
        if t is not None:
            w = self.ctx.t1 - self.ctx.t0
            self.ctx.set_view(t - w / 2, t + w / 2)
            self.ctx.set_cursor(t)

    def _apply(self):
        if self._actions:
            self.apply_fn(self._actions)

    def _undo(self):
        if self.undo_fn is not None:
            self.undo_fn()


def _center(w):
    from PySide6.QtWidgets import QWidget
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setAlignment(Qt.AlignCenter)
    lay.addWidget(w)
    return box
