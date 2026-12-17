"""Synchronisation ▸ Heures de début… : changer l'heure de début d'une source (groupe, caméra, trace GPS)
ou d'un seul de ses fichiers, en voyant l'effet avant de valider. Même principe que « Fréquence
d'acquisition… » (ratedlg.py) ; les heures d'origine restent dans le .exp."""
from __future__ import annotations

import os
from datetime import datetime, timedelta

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QHeaderView, QLabel,
                               QMessageBox, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from ..core import timesync as TS
from .i18n import tr
from .ratedlg import _dur
from .theme import css

NAME, ORIG, NOW, NEW, SHIFT = range(5)
MAX_LINES = 12                                        # effets listés (beaucoup de fichiers changés)


def fmt_time(dt) -> str:
    """2026-03-01 08:00:00.000 (arrondi à la milliseconde)."""
    return (dt + timedelta(microseconds=500)).replace(tzinfo=None).isoformat(" ", "milliseconds")


def read_time(txt: str, now):
    """Heure saisie : date et heure, ou heure seule (même jour que `now`) ; None si illisible."""
    txt = " ".join(txt.strip().replace(",", ".").replace("T", " ").split())
    if "-" not in txt:
        if ":" not in txt:
            return None
        txt = f"{now.date().isoformat()} {txt}"
    day, _s, hour = txt.partition(" ")
    if hour[1:2] == ":":                              # « 8:05 »
        hour = "0" + hour
    try:
        dt = datetime.fromisoformat(f"{day} {hour}".strip())
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=now.tzinfo)


class _Editable(QStyledItemDelegate):
    """Seules les deux dernières colonnes se modifient."""

    def createEditor(self, parent, option, index):
        return super().createEditor(parent, option, index) if index.column() >= NEW else None


class StartDialog(QDialog):
    def __init__(self, rec, parent=None):
        super().__init__(parent)
        self.rec = rec
        self._moves: dict[str, float] = {}            # {clé: déplacement de la source (s)}
        self._files: dict[str, dict] = {}             # {clé: {id(fichier): déplacement de ce fichier (s)}}
        self._bad: dict[tuple, str] = {}              # valeurs illisibles : {(clé, fichier): nom}
        self._rows = []                               # (ligne, clé, place du fichier ou None)
        self.setWindowTitle(tr("Heures de début"))
        lay = QVBoxLayout(self)
        top = QLabel(tr("À utiliser si vous connaissez la bonne heure ou le bon décalage. Si vous avez des repères "
                        "communs avec une autre source, utilisez plutôt la fenêtre Synchronisation. Saisissez "
                        "l'heure (avec ou sans la date) ou le décalage en secondes, sur la ligne d'un groupe (tous "
                        "ses fichiers) ou d'un seul fichier."))
        top.setWordWrap(True)
        lay.addWidget(top)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Groupe / fichier"), tr("Début d'origine"), tr("Début actuel"),
                                   tr("Nouveau début"), tr("Décalage (s)")])
        self.tree.setItemDelegate(_Editable(self.tree))
        self.tree.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.SelectedClicked
                                  | QAbstractItemView.EditKeyPressed | QAbstractItemView.AnyKeyPressed)
        self.tree.setAlternatingRowColors(True)
        self._fill()
        self.tree.header().setSectionResizeMode(QHeaderView.Interactive)
        for c in range(5):
            self.tree.resizeColumnToContents(c)
            self.tree.setColumnWidth(c, min(self.tree.columnWidth(c) + (30 if c == NEW else 14), 320))   # gras
        lay.addWidget(self.tree, 1)
        self.mates = QCheckBox(tr("Déplacer aussi les sources liées"))
        self.mates.setChecked(True)
        self.mates.setToolTip(tr("Coché : les sources liées reçoivent le même déplacement. Décoché : elles restent "
                                 "en place. Une source dont vous avez saisi l'heure garde votre valeur."))
        lay.addWidget(self.mates)
        self.effect = QLabel()
        self.effect.setWordWrap(True)
        self.effect.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.effect.setStyleSheet(css("color:#e0af68;"))
        lay.addWidget(self.effect)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.b_ok = bb.button(QDialogButtonBox.Ok)
        self.b_ok.setText(tr("Changer les heures"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.tree.itemChanged.connect(self._edited)
        self.mates.toggled.connect(lambda *_: self._update())
        self.resize(900, 560)
        self._update()

    # ------------------------------------------------------------------ tableau
    def _at(self, t):
        return self.rec.start + timedelta(seconds=float(t))

    def _origin(self, key, p):
        kind, src = TS.source(self.rec, key)
        o = src.original_datetime(0) if kind == "gps" else p.file.start_dt if kind == "camera" else p.file.tstart
        return o.astimezone(self.rec.start.tzinfo)

    def _fill(self):
        from .sync import short_name
        for key in TS.all_sources(self.rec):
            pos = sorted(TS._positions(self.rec, key), key=lambda p: p.start)
            if not pos:
                continue
            it = self._row(self.tree, short_name(key), key, pos[0], None)
            f = it.font(NAME)
            f.setBold(True)
            it.setFont(NAME, f)
            if len(pos) == 1:
                it.setToolTip(NAME, str(getattr(pos[0].file, "path", "")))
                continue
            it.setText(NAME, f"{short_name(key)} ({len(pos)} {tr('fichiers')})")
            for p in pos:
                self._row(it, os.path.basename(p.file.path), key, p, p).setToolTip(NAME, p.file.path)
            it.setExpanded(len(pos) <= 8)

    def _row(self, parent, name, key, first, p):
        it = QTreeWidgetItem(parent, [name, fmt_time(self._origin(key, first)), fmt_time(self._at(first.start)), "", ""])
        it.setFlags(it.flags() | Qt.ItemIsEditable)
        it.setTextAlignment(SHIFT, Qt.AlignRight | Qt.AlignVCenter)
        self._rows.append((it, key, p, first.start))
        self._show(it, first.start, 0.0)
        return it

    def _show(self, it, start, d):
        it.setText(NEW, fmt_time(self._at(start + d)))
        it.setText(SHIFT, f"{d:+.3f}" if abs(d) > 1e-9 else "0")
        for c in (NEW, SHIFT):
            f = it.font(c)
            f.setBold(abs(d) > 1e-9)
            it.setFont(c, f)

    def _edited(self, it, col):
        row = next((r for r in self._rows if r[0] is it), None)
        if row is None or col < NEW:
            return
        _it, key, p, start = row
        txt = it.text(col).strip()
        bad = (key, None if p is None else id(p.file))
        if col == NEW:
            now = self._at(start)
            t = read_time(txt, now)
            # texte non modifié : place exacte gardée (l'affichage est arrondi à la milliseconde)
            d = None if t is None else 0.0 if txt == fmt_time(now) else (t - now).total_seconds()
        else:
            try:
                d = float(txt.replace(",", ".").replace("−", "-").replace(" ", "") or 0)
                self._at(start + d)                   # date hors calendrier, nan, infini
            except (ValueError, OverflowError):
                d = None
        if d is None:
            self._bad[bad] = it.text(NAME)
            self._update()
            return
        self._bad.pop(bad, None)
        if p is None:
            self._moves[key] = d
        else:
            self._files.setdefault(key, {})[id(p.file)] = d
        self._refresh()

    def _refresh(self):
        """Nouvelles heures de toutes les lignes : un fichier saisi garde sa valeur, les autres suivent
        leur groupe."""
        self.tree.blockSignals(True)
        for it, key, p, start in self._rows:
            if (key, None if p is None else id(p.file)) in self._bad:
                continue
            d = self._moves.get(key, 0.0)
            self._show(it, start, d if p is None else self._files.get(key, {}).get(id(p.file), d))
        self.tree.blockSignals(False)
        self._update()

    # ------------------------------------------------------------------ résultat
    def moves(self) -> dict:
        """Sources à déplacer, pour timesync.plan_starts."""
        out = {}
        for key in dict.fromkeys(r[1] for r in self._rows):
            d = self._moves.get(key, 0.0)
            files = {f: x for f, x in self._files.get(key, {}).items() if abs(x - d) > 1e-9}
            if abs(d) > 1e-9 or files:
                out[key] = (d, files)
        return out

    def actions(self) -> list:
        return TS.plan_starts(self.rec, self.moves(), self.mates.isChecked())

    def lines(self) -> list[str]:
        """Ce que le changement fait, source par source."""
        from .sync import scoring_notes, short_name
        rec, moves = self.rec, self.moves()
        acts = self.actions()
        keys = list(dict.fromkeys(a.key for a in acts))
        out, warn, ends = [], [], []
        for key in TS.all_sources(rec):
            before = TS._positions(rec, key)
            d, files = moves.get(key, (0.0, {}))
            after = TS.moved_positions(before, d, files)
            if key not in moves:
                for a in (a for a in acts if a.key == key):
                    out.append(a.text)
                    after = TS._moved(rec, key, a.model, before)
            else:
                name = short_name(key)
                if abs(d) > 1e-9:
                    out.append(f"{name} : {_dur(d)}")
                out += [f"{name}, {os.path.basename(p.file.path)} : {_dur(files[id(p.file)])}"
                        for p in before if id(p.file) in files]
                still = [short_name(k) for k in TS.linked_keys(rec, key) if k not in keys]
                if still:
                    warn.append(f"⚠ {name} : {tr('lié à')} {', '.join(still)}, {tr('qui ne bouge pas')}")
            more = TS._overlap(after) - TS._overlap(before)
            if more > 1e-3:
                warn.append(f"⚠ {short_name(key)} : {tr('des fichiers se chevaucheront')} ({more:.3f} s)")
            ends += [(p.start, p.end, q.start, q.end) for p, q in zip(before, after)]
        if len(out) > MAX_LINES:
            out = out[:MAX_LINES] + [f"… (+{len(out) - MAX_LINES})"]
        if keys and ends:
            a, b, c, e = zip(*ends)
            old, new = max(b) - min(a), max(e) - min(c)
            if abs(new - old) > 1.0:
                hms = lambda s: f"{int(s // 3600)} h {int(s % 3600 // 60):02d} min {int(s % 60):02d} s"  # noqa: E731
                out.append(f"{tr('Durée totale de l’enregistrement')} : {hms(old)} → {hms(new)}")
        return out + warn + (scoring_notes(rec, keys) if keys else [])

    def _update(self):
        moves = self.moves()
        self.mates.setEnabled(any(k not in moves for m in moves for k in TS.linked_keys(self.rec, m)))
        self.effect.setText(f"⚠ {tr('Heure ou décalage illisible')} : {', '.join(self._bad.values())}" if self._bad
                            else "\n".join(self.lines()))
        self.b_ok.setEnabled(bool(moves) and not self._bad)

    def _ok(self):
        self.setFocus()                                   # valide la cellule en cours de saisie
        self._update()
        if not self.b_ok.isEnabled():
            return
        b = QMessageBox(QMessageBox.Warning, self.windowTitle(),
                        tr("Changer les heures de début ?"), QMessageBox.Yes | QMessageBox.Cancel, self)
        b.setInformativeText("\n\n".join(self.lines() + [
            tr("Les fichiers de données ne sont pas modifiés. Annulable dans la fenêtre Synchronisation.")]))
        b.setDefaultButton(QMessageBox.Cancel)
        if b.exec() == QMessageBox.Yes:
            self.accept()
