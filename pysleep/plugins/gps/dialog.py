"""GPS > Importer une trace GPS (CSV)… : choix des colonnes et du fuseau horaire."""
from __future__ import annotations

import os

from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QVBoxLayout)

from pysleep.io.gps import GpsTrack, guess_columns, read_header
from pysleep.gui.i18n import tr
from pysleep.gui.timeaxis import fmt_clock, fmt_duration
from pysleep.gui.theme import css


class GpsImportDialog(QDialog):
    def __init__(self, path, rec, parent=None):
        super().__init__(parent)
        self.path, self.rec = path, rec
        self.setWindowTitle(f"{tr('Importer une trace GPS')} — {os.path.basename(path)}")
        header, _d = read_header(path)
        gt, gl, ga = guess_columns(header)
        self.name = QLineEdit(os.path.splitext(os.path.basename(path))[0])
        self.cols = []
        form = QFormLayout()
        form.addRow(tr("Nom"), self.name)
        for lab, guess in ((tr("Colonne date / heure"), gt), (tr("Colonne longitude"), gl),
                           (tr("Colonne latitude"), ga)):
            c = QComboBox()
            c.addItems(header)
            if guess:
                c.setCurrentText(guess)
            self.cols.append(c)
            form.addRow(lab, c)
        self.tz = _TzWidget("local")
        form.addRow(tr("Heures du fichier"), self.tz)
        # aperçu des premières lignes
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            head = "".join(next(f, "") for _ in range(4))
        prev = QLabel(head.strip())
        prev.setStyleSheet(css("color:#7f88b5; font-family:Consolas, monospace;"))
        note = QLabel(tr("Le fichier est lu sur place (aucune copie) ; le .exp mémorise son chemin, ses colonnes "
                         "et le fuseau horaire."))
        note.setWordWrap(True)
        note.setStyleSheet(css("color:#7f88b5;"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(prev)
        lay.addWidget(note)
        lay.addWidget(bb)
        self.track = None

    def tz_value(self):
        return self.tz.value()

    def _ok(self):
        t, lo, la = (c.currentText() for c in self.cols)
        g = GpsTrack(self.name.text().strip() or "GPS", os.path.abspath(self.path), t, lo, la, self.tz_value())
        try:
            g.load(self.rec.start)
        except Exception as e:                        # noqa: BLE001
            QMessageBox.critical(self, self.windowTitle(), f"{tr('Lecture impossible')} :\n{e}")
            return
        if not len(g.t):
            QMessageBox.warning(self, self.windowTitle(), tr("Aucune position valide dans ce fichier."))
            return
        self.track = g
        self.accept()


class _TzWidget(QHBoxLayout):
    """Choix de l'heure de référence des dates du CSV : locale, UTC ou décalage."""

    def __init__(self, tz="local"):
        super().__init__()
        self.combo = QComboBox()
        self.combo.addItem(tr("Comme l'enregistrement (heure locale)"), "local")
        self.combo.addItem(tr("UTC + décalage"), "offset")
        self.off = QDoubleSpinBox(decimals=2, minimum=-14, maximum=14, singleStep=0.5, suffix=" h")
        self.combo.currentIndexChanged.connect(lambda *_: self.off.setEnabled(self.combo.currentData() == "offset"))
        self.addWidget(self.combo, 1)
        self.addWidget(self.off)
        self.set(tz)

    def set(self, tz):
        tz = (tz or "local").strip()
        if tz.lower() == "local":
            self.combo.setCurrentIndex(0)
        else:                                          # « UTC » (anciens fichiers) = UTC + 0 h
            self.combo.setCurrentIndex(1)
            self.off.setValue(0.0 if tz.upper() == "UTC" else float(tz.replace(",", ".")))
        self.off.setEnabled(self.combo.currentData() == "offset")

    def value(self):
        k = self.combo.currentData()
        return f"{self.off.value():+g}" if k == "offset" else k


def _coverage(rec, g):
    a, b = g.span
    ov = max(0.0, min(b, rec.duration) - max(a, 0.0))
    return (f"{g.name} : {len(g.t)} {tr('positions')}, {fmt_clock(rec.start, a)} → {fmt_clock(rec.start, b)}\n"
            f"{tr('Recouvre')} {fmt_duration(round(ov))} {tr('de l’enregistrement')} "
            f"({100 * ov / max(rec.duration, 1e-9):.0f} %)."), ov


def edit_gps_time(ctx, g, parent=None):
    """GPS > <trace> > Heure du fichier… : changer l'heure de référence (locale / UTC /
    décalage) d'une trace déjà importée ; elle est relue et recalée aussitôt."""
    rec = ctx.rec
    if rec is None:
        return False
    d = QDialog(parent)
    d.setWindowTitle(f"{tr('Heure du fichier')} — {g.name}")
    tzw = _TzWidget(g.tz)
    cur = QLabel(_coverage(rec, g)[0])
    cur.setWordWrap(True)
    cur.setStyleSheet(css("color:#7f88b5;"))
    form = QFormLayout()
    form.addRow(tr("Heures du fichier"), tzw)
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.accepted.connect(d.accept)
    bb.rejected.connect(d.reject)
    lay = QVBoxLayout(d)
    lay.addWidget(QLabel(f"{tr('Actuellement')} : {g.tz}"))
    lay.addLayout(form)
    lay.addWidget(cur)
    lay.addWidget(bb)
    if d.exec() != QDialog.Accepted:
        return False
    new = tzw.value()
    if new == g.tz:
        return False
    old = g.tz
    g.tz = new
    try:
        g.load(rec.start)
    except Exception as e:                            # noqa: BLE001
        g.tz = old
        g.load(rec.start)
        QMessageBox.critical(parent, d.windowTitle(), f"{tr('Lecture impossible')} :\n{e}")
        return False
    rec._tracks_meta_changed = True
    msg, ov = _coverage(rec, g)
    if ov <= 0:
        QMessageBox.warning(parent, d.windowTitle(),
                            msg + "\n\n" + tr("Aucun recouvrement : vérifiez le fuseau horaire des heures du fichier."))
    else:
        ctx.status.emit(msg.replace("\n", " "))
    return True


def import_gps(ctx, parent=None):
    """Choisir un CSV, régler colonnes / fuseau, ajouter la trace à l'enregistrement."""
    rec = ctx.rec
    if rec is None:
        return None
    path, _ = QFileDialog.getOpenFileName(parent, tr("Importer une trace GPS (CSV)"),
                                          os.path.dirname(rec.path) if rec.path else "",
                                          tr("CSV (*.csv *.txt);;Tous (*.*)"))
    if not path:
        return None
    try:
        d = GpsImportDialog(path, rec, parent)
    except Exception as e:                            # noqa: BLE001
        QMessageBox.critical(parent, tr("Importer une trace GPS"), f"{os.path.basename(path)} :\n{e}")
        return None
    if d.exec() != QDialog.Accepted or d.track is None:
        return None
    g = d.track
    rec.gps.append(g)
    rec._tracks_meta_changed = True
    msg, ov = _coverage(rec, g)
    if ov <= 0:
        msg += "\n\n" + tr("Aucun recouvrement : vérifiez le fuseau horaire des heures du fichier.")
        QMessageBox.warning(parent, tr("Importer une trace GPS"), msg)
    else:
        ctx.status.emit(msg.replace("\n", " "))
    return g
