"""Scoring ▸ Définitions des événements : les états de TOUTES les pistes (hypnogrammes,
événements, marqueurs) dans une seule fenêtre.

À gauche les pistes, à droite le tableau des états de la piste choisie : code, nom,
touche, couleur, description, catégorie, modifiables directement. Les définitions se
chargent / s'enregistrent (bibliothèque de PySleep) et s'importent / s'exportent (fichier).
Rien n'est appliqué avant OK / Appliquer ; un code modifié est aussi changé dans les
données déjà scorées de la piste.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QAbstractItemView, QColorDialog, QDialog, QDialogButtonBox, QHBoxLayout,
                               QHeaderView, QLabel, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout)

from ..scoring.tracks import EpochTrack, EventTrack, MarkerTrack, State
from .i18n import tr
from .theme import css

COLS = ("Code", "Nom", "Touche", "Couleur", "Description", "Catégorie")
KINDS = {"Epoch": "hypnogramme", "Event": "événements", "Marker": "marqueurs"}


class PendingTrack:
    """Piste à créer (définition chargée) : ligne à gauche, créée à OK / Appliquer."""

    def __init__(self, kind, name, epoch=30.0, rate=1.0):
        self.kind, self.name, self.epoch, self.rate = kind, name, float(epoch), float(rate)
        self.states = []


def used_codes(track) -> dict:
    """{code: nombre d'époques / d'événements / de marqueurs} dans les données de la piste."""
    if isinstance(track, PendingTrack):
        return {}
    if isinstance(track, EpochTrack):
        v, n = np.unique(track.values, return_counts=True)
        return {int(a): int(b) for a, b in zip(v, n) if int(a) != int(track.default)}
    items = track.events if isinstance(track, EventTrack) else track.markers if isinstance(track, MarkerTrack) else []
    out = {}
    for it in items:
        out[it.code] = out.get(it.code, 0) + 1
    return out


def remap_codes(track, mapping: dict) -> int:
    """Remplace les codes des données (ancien -> nouveau). Renvoie le nombre de valeurs changées."""
    mapping = {int(a): int(b) for a, b in mapping.items() if int(a) != int(b)}
    if not mapping:
        return 0
    n = 0
    if isinstance(track, EpochTrack):
        old = track.values.copy()
        for a, b in mapping.items():
            m = old == a
            track.values[m] = b
            n += int(m.sum())
    else:
        items = track.events if isinstance(track, EventTrack) else track.markers
        for it in items:
            if it.code in mapping:
                it.code = mapping[it.code]
                n += 1
        if isinstance(track, EventTrack):
            track._changed()
    if n:
        track.dirty = True
    return n


class EventDefinitionsDialog(QDialog):
    def __init__(self, scoring, parent=None):
        super().__init__(parent)
        self.sc = scoring
        self.setWindowTitle(tr("Définitions des événements"))
        self.tracks = list(scoring.tracks)
        # copie de travail : {piste: [[orig_code ou None, State], ...]}
        self.work = {id(t): [[s.code, replace(s)] for s in t.states] for t in self.tracks}
        self.cur = None
        self._busy = False

        self.list = QListWidget()
        for t in self.tracks:
            self._add_list_item(t)
        self.list.setMinimumWidth(200)
        self.list.currentRowChanged.connect(self._show_track)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels([tr(c) for c in COLS])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        hh = self.table.horizontalHeader()
        for i in range(4):
            hh.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.itemChanged.connect(self._edited)
        self.table.cellDoubleClicked.connect(self._double)

        b_add, b_del = QPushButton(tr("+ état")), QPushButton(tr("− état"))
        b_add.clicked.connect(self._add)
        b_del.clicked.connect(self._delete)
        self.b_load = QToolButton(text=tr("Charger une définition") + " ▾")
        self.b_load.setPopupMode(QToolButton.InstantPopup)
        self.b_load.setMenu(QMenu(self.b_load))
        self.b_load.menu().aboutToShow.connect(self._fill_load_menu)
        b_save = QPushButton(tr("Enregistrer la définition…"))
        b_save.clicked.connect(self._save)
        b_exp = QPushButton(tr("Exporter…"))
        b_exp.clicked.connect(self._export)
        tools = QHBoxLayout()
        for w in (b_add, b_del):
            tools.addWidget(w)
        tools.addStretch()
        for w in (self.b_load, b_save, b_exp):
            tools.addWidget(w)

        self.msg = QLabel()
        self.msg.setWordWrap(True)
        self.hint = QLabel(tr("Double-clic sur une cellule pour la modifier (couleur : double-clic). La touche "
                              "score l'état sur la piste active ; un code modifié est aussi changé dans les "
                              "données déjà scorées."))
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet(css("color:#565f89;"))
        right = QVBoxLayout()
        right.addWidget(self.table, 1)
        right.addLayout(tools)
        right.addWidget(self.msg)
        right.addWidget(self.hint)
        top = QHBoxLayout()
        top.addWidget(self.list)
        top.addLayout(right, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        bb.accepted.connect(lambda: self.apply() and self.accept())
        bb.button(QDialogButtonBox.Apply).clicked.connect(self.apply)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(top, 1)
        lay.addWidget(bb)
        self.resize(900, 460)
        act = scoring.active
        self.list.setCurrentRow(self.tracks.index(act) if act in self.tracks else 0)

    def _list_text(self, t):
        n = len(self.work.get(id(t), [])) if id(t) in self.work else len(t.states)
        new = f" · {tr('nouvelle')}" if isinstance(t, PendingTrack) else ""
        return f"{t.name}\n   {tr(KINDS.get(t.kind, t.kind))} · {n} {tr('états')}{new}"

    def _add_list_item(self, t):
        it = QListWidgetItem(self._list_text(t))
        it.setData(Qt.UserRole, t)
        if isinstance(t, PendingTrack):
            f = it.font()
            f.setItalic(True)
            it.setFont(f)
            it.setForeground(QBrush(QColor("#9ece6a")))
            it.setToolTip(tr("Nouvelle piste : elle sera créée à OK / Appliquer."))
        self.list.addItem(it)
        return it

    def _refresh_list(self):
        for i, t in enumerate(self.tracks):
            self.list.item(i).setText(self._list_text(t))

    # ------------------------------------------------------------------ tableau
    def _rows(self):
        return self.work.get(id(self.cur), [])

    def _show_track(self, i):
        self.cur = self.tracks[i] if 0 <= i < len(self.tracks) else None
        self._fill()

    def _fill(self):
        self._busy = True
        rows = sorted(self._rows(), key=lambda r: r[1].code)
        self.work[id(self.cur)] = rows
        self.table.setRowCount(len(rows))
        for r, (_orig, s) in enumerate(rows):
            vals = (str(s.code), s.label, s.key, s.color, s.description, s.category)
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 3:
                    it.setBackground(QBrush(QColor(s.color)))
                    it.setForeground(QBrush(QColor("#1a1b26")))
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, c, it)
        self._busy = False
        self._check()
        if self.list.count() == len(self.tracks):
            self._refresh_list()

    def _edited(self, it):
        if self._busy or self.cur is None:
            return
        rows = self._rows()
        r, c = it.row(), it.column()
        if not 0 <= r < len(rows):
            return
        s = rows[r][1]
        v = it.text().strip()
        if c == 0:
            try:
                s.code = int(v)
            except ValueError:
                pass
        elif c == 1:
            s.label = v
        elif c == 2:
            s.key = v[:1]
        elif c == 4:
            s.description = v
        elif c == 5:
            s.category = v
        if c in (0, 2):
            self._fill()                     # tri par code / touche tronquée
        else:
            self._check()

    def _double(self, r, c):
        if c != 3 or self.cur is None:
            return
        s = self._rows()[r][1]
        col = QColorDialog.getColor(QColor(s.color), self, s.label)
        if col.isValid():
            s.color = col.name()
            self._fill()

    def _add(self):
        if self.cur is None:
            return
        rows = self._rows()
        code = max([s.code for _o, s in rows], default=0) + 1
        rows.append([None, State(code, f"{tr('État')} {code}", "", "#808080")])
        self._fill()
        self.table.selectRow(len(rows) - 1)
        self.table.editItem(self.table.item(next(i for i, (_o, s) in enumerate(self._rows()) if s.code == code), 1))

    def _delete(self):
        rows = self._rows()
        sel = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        if not sel:
            return
        used = used_codes(self.cur)
        busy = [(rows[r][0], used[rows[r][0]]) for r in sel if rows[r][0] in used]
        if busy and QMessageBox.question(
                self, self.windowTitle(),
                tr("Des données utilisent ces états") + " : " + ", ".join(f"{tr('code')} {c} ({n})" for c, n in busy)
                + "\n" + tr("Les données restent (affichées « Code n »). Retirer quand même ?")) != QMessageBox.Yes:
            return
        for r in sel:
            rows.pop(r)
        self._fill()

    def _check(self) -> bool:
        """Codes en double = erreur ; touches en double = avertissement."""
        rows = self._rows()
        codes = [s.code for _o, s in rows]
        keys = [s.key.lower() for _o, s in rows if s.key]
        dc = sorted({c for c in codes if codes.count(c) > 1})
        dk = sorted({k for k in keys if keys.count(k) > 1})
        msg, ok = [], True
        if dc:
            msg.append(f"{tr('Codes en double')} : {', '.join(map(str, dc))}")
            ok = False
        if dk:
            msg.append(f"{tr('Touches en double')} : {', '.join(dk)}")
        if any(not s.label for _o, s in rows):
            msg.append(tr("Un état n'a pas de nom."))
            ok = False
        self.msg.setText(" · ".join(msg))
        self.msg.setStyleSheet(css("color:#f7768e;" if not ok else "color:#e0af68;"))
        return ok

    # ------------------------------------------------------------------ définitions (préréglages)
    def _fill_load_menu(self):
        """Charger une définition = nouvelle ligne à gauche (nouvelle piste) ; remplacer les
        états de la piste choisie est un sous-menu à part."""
        from .presets import library
        m = self.b_load.menu()
        m.clear()
        lib = library("states")
        m.addSection(tr("Nouvelle piste avec cette définition"))
        for name in sorted(lib):
            m.addAction(f"{name}  ({len(lib[name])})", lambda n=name: self._load_new(lib[n], n))
        m.addAction(tr("Depuis un fichier…"), self._import)
        m.addSeparator()
        if self.cur is not None:
            rm = m.addMenu(f"{tr('Remplacer les états de')} « {self.cur.name} »")
            for name in sorted(lib):
                rm.addAction(f"{name}  ({len(lib[name])})", lambda n=name: self._load(lib[n]))
            others = [t for t in self.tracks if t is not self.cur]
            if others:
                rm.addSection(tr("Copier d'une autre piste"))
                for t in others:
                    rm.addAction(t.name, lambda t=t: self._load([s for _o, s in self.work[id(t)]], states=True))
            rm.addSeparator()
            rm.addAction(tr("Depuis un fichier…"), lambda: self._import(replace_current=True))
        if lib:
            dm = m.addMenu(tr("Supprimer une définition"))
            for name in sorted(lib):
                dm.addAction(name, lambda n=name: self._delete_preset(n))

    def _load_new(self, data, name, states=False):
        """Nouvelle ligne à gauche : piste (type, nom, époque) avec cette définition."""
        from .presets import data_to_states
        new = [replace(s) for s in data] if states else data_to_states(data)
        d = _NewTrackFromDef(name, self.cur.kind if self.cur is not None else "Epoch", self)
        if not d.exec():
            return None
        p = PendingTrack(d.kind.currentData(), d.name.text().strip() or name, d.epoch.value(), d.rate.value())
        self.tracks.append(p)
        self.work[id(p)] = [[None, s] for s in new]
        self._add_list_item(p)
        self.list.setCurrentRow(len(self.tracks) - 1)
        self.msg.setText(tr("Nouvelle piste : elle sera créée à OK / Appliquer."))
        return p

    def _load(self, data, states=False):
        from .presets import data_to_states
        if self.cur is None:
            return
        new = [replace(s) for s in data] if states else data_to_states(data)
        old = {s.code: o for o, s in self._rows()}
        # même code qu'avant : on garde le lien avec les données ; sinon nouvel état
        self.work[id(self.cur)] = [[old.get(s.code, None) if s.code in old else None, s] for s in new]
        self._fill()
        orphan = sorted(set(used_codes(self.cur)) - {s.code for s in new})
        if orphan:
            self.msg.setText(f"{tr('Codes présents dans les données mais absents de la définition')} : "
                             + ", ".join(map(str, orphan)))

    def _save(self):
        from .presets import ask_name, save_preset, states_to_data
        if self.cur is None:
            return
        name = ask_name(self, tr("Enregistrer la définition…"), self.cur.name)
        if name:
            save_preset("states", name, states_to_data([s for _o, s in self._rows()]))
            self.msg.setText(f"{tr('Définition enregistrée')} : {name}")

    def _delete_preset(self, name):
        from .presets import delete_preset
        delete_preset("states", name)

    def _import(self, replace_current=False):
        from .presets import import_file
        r = import_file(self, "states")
        if r:
            if replace_current:
                self._load(r[1])
            else:
                self._load_new(r[1], r[0] if isinstance(r[0], str) and r[0] else tr("Définition"))

    def _export(self):
        from .presets import export_file, states_to_data
        if self.cur is not None:
            export_file(self, "states", states_to_data([s for _o, s in self._rows()]), self.cur.name)

    # ------------------------------------------------------------------ appliquer
    def _create_pending(self) -> int:
        """Crée les pistes des définitions chargées (lignes « nouvelle ») ; la piste active
        (hypnogramme scoré au clavier) ne change pas."""
        from ..io.exp import new_epoch_track, new_event_track, new_marker_track
        rec = self.sc.ctx.rec
        n = 0
        for i, p in enumerate(self.tracks):
            if not isinstance(p, PendingTrack) or rec is None:
                continue
            states = sorted((replace(s) for _o, s in self.work[id(p)]), key=lambda s: s.code)
            if p.kind == "Epoch":
                t = new_epoch_track(rec, p.name, states, epoch=p.epoch, rate=p.rate)
                t.ensure_covers(rec.duration)
            elif p.kind == "Event":
                t = new_event_track(rec, p.name, states)
            else:
                t = new_marker_track(rec, p.name, states)
            t.dirty = True
            self.work[id(t)] = [[s.code, s] for _o, s in self.work.pop(id(p))]
            self.tracks[i] = t
            it = self.list.item(i)
            it.setData(Qt.UserRole, t)
            f = it.font()
            f.setItalic(False)
            it.setFont(f)
            it.setForeground(QBrush())
            if self.cur is p:
                self.cur = t
            n += 1
        if n:
            self._refresh_list()
        return n

    def apply(self) -> bool:
        bad = []
        for t in self.tracks:
            self.cur, prev = t, self.cur
            ok = self._check()
            self.cur = prev
            if not ok:
                bad.append(t.name)
        self._check()
        if bad:
            QMessageBox.warning(self, self.windowTitle(), tr("À corriger avant d'appliquer") + " : " + ", ".join(bad))
            return False
        # pistes actives (clavier) : aucune touche en double entre elles (avec les nouvelles définitions)
        actives = [t for t in self.sc.keyboard_tracks() if id(t) in self.work]
        clashes = []
        for i, a in enumerate(actives):
            sa = [s for _o, s in self.work[id(a)] if s.key]
            for b in actives[i + 1:]:
                for s in sa:
                    for _o, so in self.work[id(b)]:
                        if so.key and so.key.lower() == s.key.lower():
                            clashes.append(f"« {s.key} » : {s.label} ({a.name}) / {so.label} ({b.name})")
        if clashes:
            QMessageBox.warning(self, self.windowTitle(),
                                tr("Touche déjà utilisée par une piste active") + " :\n" + "\n".join(clashes[:12]))
            return False
        changed = self._create_pending()
        for t in self.tracks:
            rows = self.work[id(t)]
            new = sorted((replace(s) for _o, s in rows), key=lambda s: s.code)
            mapping = {o: s.code for o, s in rows if o is not None and o != s.code}
            if [vars(a) for a in new] == [vars(b) for b in t.states] and not mapping:
                continue
            remap_codes(t, mapping)
            t.states = new
            t.dirty = True
            changed += 1
            for row in rows:                  # le lien avec les données suit le nouveau code
                row[0] = row[1].code
        if changed:
            rec = self.sc.ctx.rec
            if rec is not None:
                rec._tracks_meta_changed = True
            self.sc.changed.emit()
            self.sc.activeChanged.emit()
            self.sc.ctx.tracksChanged.emit()
        return True


class _NewTrackFromDef(QDialog):
    """Type, nom (et époque) de la piste créée avec une définition chargée."""

    def __init__(self, name, kind, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QFormLayout, QLineEdit
        self.setWindowTitle(tr("Nouvelle piste avec cette définition"))
        self.kind = QComboBox()
        self.kind.addItem(tr("Époques (hypnogramme)"), "Epoch")
        self.kind.addItem(tr("Événements (de … à …)"), "Event")
        self.kind.addItem(tr("Marqueurs (instants)"), "Marker")
        self.kind.setCurrentIndex(max(0, self.kind.findData(kind)))
        self.name = QLineEdit(name)
        self.epoch = QDoubleSpinBox(decimals=2, minimum=0.1, maximum=3600, value=30, suffix=" s")
        self.rate = QDoubleSpinBox(decimals=3, minimum=0.001, maximum=1000, value=1, suffix=" Hz")
        form = QFormLayout()
        form.addRow(tr("Type"), self.kind)
        form.addRow(tr("Nom"), self.name)
        form.addRow(tr("Durée d'époque"), self.epoch)
        form.addRow(tr("Fréquence de stockage"), self.rate)

        def upd(*_):
            for w in (self.epoch, self.rate):
                form.setRowVisible(w, self.kind.currentData() == "Epoch")
        self.kind.currentIndexChanged.connect(upd)
        upd()
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(bb)
