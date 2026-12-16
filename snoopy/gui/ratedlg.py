"""Synchronisation ▸ Fréquence d'acquisition… : corriger la fréquence écrite dans le .exp, en voyant
l'effet sur la durée, les fichiers et le scorage avant de valider."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QHeaderView, QLabel, QMessageBox,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..core import timesync as TS
from .i18n import tr
from .theme import css


def _dur(s: float) -> str:
    """Écart signé lisible : +0.35 s, −2 min 05 s, +1 h 04 min."""
    sign, a = ("+" if s >= 0 else "−"), abs(s)
    if a < 60:
        return f"{sign}{a:.3f} s"
    if a < 3600:
        return f"{sign}{int(a // 60)} min {a % 60:04.1f} s"
    return f"{sign}{int(a // 3600)} h {int(a % 3600 // 60):02d} min"


class RateDialog(QDialog):
    def __init__(self, rec, parent=None):
        super().__init__(parent)
        self.rec = rec
        self.setWindowTitle(tr("Fréquence d'acquisition"))
        lay = QVBoxLayout(self)
        top = QLabel(tr("À utiliser seulement si la fréquence écrite dans le .exp est fausse et que vous connaissez "
                        "la vraie. Si vous avez des repères communs avec une autre source, utilisez plutôt "
                        "« Dérive » dans la fenêtre Synchronisation."))
        top.setWordWrap(True)
        lay.addWidget(top)
        self.table = QTableWidget(len(rec.groups), 4)
        self.table.setHorizontalHeaderLabels([tr("Groupe"), tr("Fichiers"), tr("Fréquence écrite (Hz)"),
                                              tr("Nouvelle fréquence (Hz)")])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        for r, g in enumerate(rec.groups):
            fs = f"{getattr(g, 'fs_nominal', g.fs):.10g}"
            for c, v in enumerate((g.name, len(g.segments), fs, fs)):
                it = QTableWidgetItem(str(v))
                if c < 3:
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, c, it)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.table, 1)
        self.gaps = QCheckBox(tr("Corriger aussi les intervalles entre fichiers"))
        self.gaps.setToolTip(tr("Décoché : la fréquence écrite était fausse, mais les heures de début des fichiers "
                                "sont justes. Coché : l'horloge de l'enregistreur dérivait, les débuts de fichiers "
                                "sont corrigés dans le même rapport, depuis le premier."))
        lay.addWidget(self.gaps)
        self.mates = QCheckBox(tr("Appliquer la même correction aux groupes liés"))
        self.mates.setToolTip(tr("Coché : les groupes liés viennent du même enregistreur, leur fréquence est corrigée "
                                 "dans le même rapport. Décoché : seule la fréquence de ce groupe était fausse."))
        lay.addWidget(self.mates)
        self.effect = QLabel()
        self.effect.setWordWrap(True)
        self.effect.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.effect.setStyleSheet(css("color:#e0af68;"))
        lay.addWidget(self.effect)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.b_ok = bb.button(QDialogButtonBox.Ok)
        self.b_ok.setText(tr("Changer la fréquence"))
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.table.itemChanged.connect(lambda *_: self._update())
        self.gaps.toggled.connect(lambda *_: self._update())
        self.mates.toggled.connect(lambda *_: self._update())
        self.resize(720, 460)
        self._update()

    def _read(self):
        """({groupe: nouvelle fréquence} modifiées, noms des groupes à la valeur illisible)."""
        out, bad = {}, []
        for r, g in enumerate(self.rec.groups):
            txt = self.table.item(r, 3).text().strip().replace(",", ".")
            try:
                v = float(txt)
            except ValueError:
                v = 0.0
            if not 0 < v < 1e9:
                bad.append(g.name)
            elif txt != self.table.item(r, 2).text():
                out[g.name] = v
        return out, bad

    def rates(self) -> dict:
        """Fréquences à changer, groupes liés compris si la case est cochée."""
        out = self._read()[0]
        return TS.linked_rates(self.rec, out) if self.mates.isChecked() else out

    def _effects(self):
        rates = self.rates()
        return [(g, TS.rate_effect(self.rec, g, rates[g.name], self.gaps.isChecked(), rates))
                for g in self.rec.groups if g.name in rates]

    def lines(self) -> list[str]:
        """Ce que le changement fait, groupe par groupe."""
        from .sync import scoring_notes, short_name
        eff = self._effects()
        out = []
        for g, e in eff:
            head = f"{g.name} : {e.old:.10g} → {e.new:.10g} Hz ({(e.new / e.old - 1) * 100:+.4g} %)"
            if e.timed:
                out.append(f"{head}. {tr('Fichier de temps : les heures ne changent pas, seulement la grille de lecture.')}")
                continue
            out.append(f"{head}. {tr('Fin du plus long fichier')} : {_dur(e.in_file)} ; "
                       f"{tr('fin du dernier fichier')} : {_dur(e.end)}")
            if e.overlap > 1e-3:
                out.append(f"⚠ {g.name} : {tr('des fichiers se chevaucheront')} ({e.overlap:.3f} s)")
            mates = [short_name(TS.source_key(self.rec, x)) for x in TS.linked_sources(self.rec, g)
                     if x.name not in self.rates()]
            if mates:
                out.append(f"⚠ {g.name} : {tr('lié à')} {', '.join(mates)}, {tr('dont la fréquence ne change pas')}")
        if any(not e.timed for _g, e in eff):
            out.append("⚠ " + tr("L'heure de chaque échantillon change, et toutes les fréquences du signal avec elle "
                                 "(filtres, spectres). Les résultats déjà calculés ne sont pas refaits."))
        return out + scoring_notes(self.rec, [TS.key_of("group", g.name) for g, e in eff if not e.timed])

    def _update(self):
        rates, bad = self._read()
        self.mates.setEnabled(len(TS.linked_rates(self.rec, rates)) > len(rates))
        self.gaps.setEnabled(any(len(g.segments) > 1 and not e.timed for g, e in self._effects()))
        self.effect.setText(f"⚠ {tr('Fréquence invalide')} : {', '.join(bad)}" if bad else "\n".join(self.lines()))
        self.b_ok.setEnabled(bool(rates) and not bad)

    def _ok(self):
        self.setFocus()                                   # valide la cellule en cours de saisie
        self._update()
        if not self.b_ok.isEnabled():
            return
        b = QMessageBox(QMessageBox.Warning, self.windowTitle(),
                        tr("Changer la fréquence d'acquisition ?"), QMessageBox.Yes | QMessageBox.Cancel, self)
        b.setInformativeText("\n\n".join(self.lines() + [
            tr("Les fichiers de données ne sont pas modifiés. Annulable dans la fenêtre Synchronisation.")]))
        b.setDefaultButton(QMessageBox.Cancel)
        if b.exec() == QMessageBox.Yes:
            self.accept()
