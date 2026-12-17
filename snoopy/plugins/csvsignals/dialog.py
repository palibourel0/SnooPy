"""Window: import a time-stamped CSV / text file as a NEW acquisition group of the open .exp,
or (new=True) as the first group of a NEW .exp, created next to the CSV by default.
Header lines, delimiter, decimal mark, time column, columns to import, names, units, rate,
time zone and group name are chosen here; the file is converted once (background thread) to
float32 .bin in Signals/ of the .exp, then the recording is reopened. The CSV is never modified."""
from __future__ import annotations

import os
import threading
import math
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QDate, QDateTime, Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QRadioButton, QDateEdit, QDateTimeEdit, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QProgressDialog, QPushButton, QSpinBox,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from ...plugin import add_signal_group, create_recording, css, exp_problems, free_group_name, signals_dir, tr
from . import reader as R

DELIM_LABELS = [(",", "Virgule ( , )"), (";", "Point-virgule ( ; )"), ("\t", "Tabulation"), (" ", "Espace")]
TIME_KINDS = [("datetime", "Date et heure (texte)"), ("clock", "Heure seule, sans date (texte)"), ("seconds", "Secondes depuis un début"),
              ("none", "Aucune (fréquence fixe)")]

TIME_FORMATS = ["yyyy-MM-dd HH:mm:ss.zzz", "dd/MM/yyyy HH:mm:ss.zzz", "MM/dd/yyyy HH:mm:ss.zzz", "HH:mm:ss.zzz"]


def _tz_choices(rec_tz, new=False):
    out = [(tr("Heure locale de ce poste") if new else tr("Comme l'enregistrement"), rec_tz), ("UTC", timezone.utc)]
    for h in range(-12, 15):
        if h:
            out.append((f"UTC{h:+d}", timezone(timedelta(hours=h))))
    return out


class CsvImportDialog(QDialog):
    def __init__(self, app, path, parent=None, new=False):
        super().__init__(parent)
        self.app, self.path = app, path
        self.new = new
        self.rec = rec = None if new else app.rec           # None : crée un nouveau .exp
        self.setWindowTitle(tr("Créer un enregistrement (.exp) à partir d'un CSV") if new else
                            tr("Importer un fichier CSV (nouveau groupe)"))
        self.exp = QLineEdit(_free_exp(path))
        self.info = R.sniff(path)
        self._busy = True

        self.raw = QPlainTextEdit()
        self.raw.setReadOnly(True)
        self.raw.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.raw.setFixedHeight(78)
        self.header = QSpinBox(minimum=0, maximum=1000)
        self.header.setToolTip(tr("Lignes à sauter au début du fichier ; la dernière donne les noms des colonnes"))
        self.delim = QComboBox()
        for d, lab in DELIM_LABELS:
            self.delim.addItem(tr(lab), d)
        self.decimal = QComboBox()
        self.decimal.addItem(tr("Point ( 1.5 )"), ".")
        self.decimal.addItem(tr("Virgule ( 1,5 )"), ",")
        self.tkind = QComboBox()
        for k, lab in TIME_KINDS:
            self.tkind.addItem(tr(lab), k)
        self.tcol = QComboBox()
        self.tfmt = QComboBox(editable=True)
        self.tfmt.setInsertPolicy(QComboBox.NoInsert)
        self.tfmt.addItems([tr("automatique"), *TIME_FORMATS])
        self.tfmt.setToolTip(tr("Comment l'heure est écrite : yyyy année, MM mois, dd jour, HH heure, mm minute, "
                                "ss seconde, zzz décimales de seconde, AP pour AM / PM. Ex. : dd.MM.yyyy HH:mm:ss"))
        self.date = QDateEdit(calendarPopup=True)
        self.date.setDisplayFormat("yyyy-MM-dd")
        self.date.setToolTip(tr("Date de la première ligne ; le passage de minuit est reconnu"))
        day = R.date_in_name(path)
        self.date_src = QLabel(tr("d'après le nom du fichier") if day else
                               tr("pas de date dans le nom du fichier : à vérifier"))
        self.date_src.setStyleSheet(css(f"color:{'#7f88b5' if day else '#e0af68'};"))
        day = day or (rec.start if rec is not None else datetime.now())
        self.date.setDate(QDate(day.year, day.month, day.day))
        self.fill = QLineEdit()
        self.fill.setPlaceholderText(tr("aucune donnée (NaN)"))
        self.fill.setToolTip(tr("Valeur écrite à la place des cases vides ou non numériques (« - », « NA »…) des "
                                "voies importées ; laisser vide : pas de donnée à ces instants"))
        self.start = QDateTimeEdit(calendarPopup=True)
        self.start.setDisplayFormat("yyyy-MM-dd HH:mm:ss.zzz")
        self.tz = QComboBox()
        for lab, z in _tz_choices(rec.start.tzinfo if rec is not None else None, new):
            self.tz.addItem(lab, z)
        self.fs = QDoubleSpinBox(decimals=4, minimum=0.0001, maximum=1e6, suffix=" Hz")
        b_est = QPushButton(tr("Estimer"))
        b_est.setToolTip(tr("Fréquence = 1 / pas médian des premiers horodatages"))
        b_est.clicked.connect(self._estimate)
        self.gap = QDoubleSpinBox(decimals=2, minimum=0.0, maximum=1e6, suffix=" s")
        self.gap.setSpecialValueText(tr("automatique"))
        self.gap.setToolTip(tr("Un trou plus long dans les horodatages commence un nouveau fichier "
                               "(automatique : 1 s ou 5 pas)"))
        self.chans = QTableWidget(0, 4)
        self.chans.setHorizontalHeaderLabels([tr("Importer"), tr("Colonne"), tr("Nom de la voie"), tr("Unité")])
        self.chans.verticalHeader().hide()
        self.chans.setSelectionMode(QAbstractItemView.NoSelection)
        hh = self.chans.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)     # largeurs réglables à la souris
        hh.setStretchLastSection(True)                       # l'unité prend le reste
        self.chans.setMinimumHeight(170)
        self.chans.setColumnWidth(0, 60)
        self.chans.setColumnWidth(1, 200)
        self.chans.setColumnWidth(2, 200)
        base = os.path.splitext(os.path.basename(path))[0]
        self.name = QLineEdit(free_group_name(base, [g.name for g in rec.groups]) if rec is not None else base)
        # base de temps : grille régulière (rééchantillonnée) ou instants d'origine (fichier de temps)
        self.m_resample = QRadioButton(tr("Rééchantillonner sur une grille régulière (les heures d'origine "
                                          "ne sont pas gardées)"))
        self.m_keep = QRadioButton(tr("Garder les instants d'origine : valeurs non modifiées + fichier de temps "
                                      "(s depuis le début), lus sur une grille régulière"))
        self.m_resample.setChecked(True)
        self._mode_group = QButtonGroup(self)
        self._mode_group.addButton(self.m_resample)
        self._mode_group.addButton(self.m_keep)
        self._mode_auto = True                       # choisi d'après la stabilité tant que l'utilisateur n'y touche pas
        self.m_keep.toggled.connect(lambda *_: setattr(self, "_mode_auto", False) if not self._busy else None)
        self.packets = QCheckBox(tr("Paquets horodatés : seuls les débuts de paquets sont fiables (échantillons "
                                    "répartis régulièrement entre eux ; les faux trous disparaissent)"))
        self.packets.setToolTip(tr("Enregistreur qui écrit des paquets d'échantillons datés au début du paquet "
                                   "(souvent à la seconde), avec un pas écrit faux à l'intérieur : les paquets "
                                   "semblent plus courts que l'intervalle entre eux"))
        self.pround = QComboBox()
        self.pround.addItem(tr("Débuts arrondis à la seconde inférieure"), "floor")
        self.pround.addItem(tr("Débuts arrondis à la seconde la plus proche"), "nearest")
        self.pround.setToolTip(tr("Débuts de paquets à la seconde ronde : un arrondi inférieur décale tout de 0,5 s "
                                  "en moyenne (corrigé). Incertain : vérifier avec la synchronisation"))
        self._pk_auto = True
        self.packets.toggled.connect(lambda *_: setattr(self, "_pk_auto", False) if not self._busy else None)
        self.packets.toggled.connect(lambda on: self.pround.setEnabled(on))
        self.packets.toggled.connect(lambda on: self._update() if not self._busy else None)
        self.packets.toggled.connect(lambda on: (self.fs.setEnabled(not on), self.fs.setToolTip(
            tr("Paquets horodatés : fréquence réelle calculée à l'import d'après tous les débuts de paquets")
            if on else "")))
        self.stab = QLabel()
        self.stab.setWordWrap(True)
        self.stab.setTextFormat(Qt.RichText)
        self.span = QLabel()
        self.span.setWordWrap(True)
        self.span.setStyleSheet(css("color:#e0af68;"))

        self.form = form = QFormLayout()
        if new:
            b_exp = QPushButton(tr("Parcourir…"))
            b_exp.clicked.connect(self._browse_exp)
            er = QHBoxLayout()
            er.addWidget(self.exp, 1)
            er.addWidget(b_exp)
            form.addRow(tr("Enregistrement à créer (.exp)"), er)
        form.addRow(tr("Lignes d'en-tête"), self.header)
        form.addRow(tr("Séparateur"), self.delim)
        form.addRow(tr("Décimales"), self.decimal)
        form.addRow(tr("Temps"), self.tkind)
        form.addRow(tr("Colonne de temps"), self.tcol)
        form.addRow(tr("Format de l'heure"), self.tfmt)
        self.date_row = dr = QHBoxLayout()
        dr.addWidget(self.date, 1)
        dr.addWidget(self.date_src, 2)
        form.addRow(tr("Date (première ligne)"), dr)
        form.addRow(tr("Début (t = 0)"), self.start)
        form.addRow(tr("Fuseau des heures du fichier"), self.tz)
        fr = QHBoxLayout()
        fr.addWidget(self.fs, 1)
        fr.addWidget(b_est)
        form.addRow(tr("Fréquence du groupe"), fr)
        form.addRow(tr("Nouveau fichier après un trou de"), self.gap)
        form.addRow(tr("Valeur des cases vides"), self.fill)
        form.addRow(tr("Nom du groupe"), self.name)
        note = QLabel(tr("Converti une fois en .bin (float32) dans Signals/, à côté du .exp ; le fichier CSV n'est pas "
                         "modifié ni lié à l'enregistrement."))
        note.setWordWrap(True)
        note.setStyleSheet(css("color:#565f89;"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("Créer") if new else tr("Importer"))
        bb.accepted.connect(self._run)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"<b>{os.path.basename(path)}</b>  ({os.path.getsize(path) / 1e6:.1f} Mo)"))
        lay.addWidget(self.raw)
        lay.addLayout(form)
        lay.addWidget(QLabel(f"<b>{tr('Base de temps')}</b>"))
        lay.addWidget(self.stab)
        lay.addWidget(self.m_resample)
        lay.addWidget(self.m_keep)
        pk_row = QHBoxLayout()
        pk_row.addWidget(self.packets, 1)
        pk_row.addWidget(self.pround)
        lay.addLayout(pk_row)
        lay.addWidget(QLabel(f"<b>{tr('Voies à importer')}</b>"))
        lay.addWidget(self.chans, 1)
        lay.addWidget(self.span)
        lay.addWidget(note)
        lay.addWidget(bb)
        self.resize(760, 900)

        self._fill(self.info)
        self.header.valueChanged.connect(lambda v: self._resniff())
        self.delim.currentIndexChanged.connect(lambda *_: self._resniff(keep_header=True))
        for w in (self.decimal, self.tkind, self.tcol, self.tz):
            w.currentIndexChanged.connect(lambda *_: self._update())
        self.start.dateTimeChanged.connect(lambda *_: self._update())
        self.date.dateChanged.connect(lambda *_: self._update())
        self.tfmt.currentIndexChanged.connect(lambda *_: self._format_changed())
        self.tfmt.lineEdit().editingFinished.connect(self._format_changed)
        self._last_fmt = ""
        self._busy = False
        self._update()

    def _browse_exp(self):
        p, _f = QFileDialog.getSaveFileName(self, tr("Enregistrement à créer (.exp)"), self.exp.text(), "SnooPy (*.exp)",
                                            options=QFileDialog.DontConfirmOverwrite)    # existant : refusé ensuite
        if p:
            self.exp.setText(os.path.normpath(p if p.lower().endswith(".exp") else p + ".exp"))

    # ------------------------------------------------------------------ remplissage
    def _fill(self, info):
        self._busy = True
        lines = R._lines(self.path, info["header_lines"] + 12)
        self.raw.setPlainText("\n".join(f"{i + 1:>4} │ {ln[:200]}" for i, ln in enumerate(lines)))
        self.header.setValue(info["header_lines"])
        self.delim.setCurrentIndex(max(0, [d for d, _l in DELIM_LABELS].index(info["delimiter"])
                                       if info["delimiter"] in [d for d, _l in DELIM_LABELS] else 0))
        self.decimal.setCurrentIndex(0 if info["decimal"] == "." else 1)
        self.tcol.clear()
        for i, n in enumerate(info["names"]):
            self.tcol.addItem(f"{i + 1} · {n}", i)
        if info["time_col"] is not None:
            self.tcol.setCurrentIndex(info["time_col"])
        self.tkind.setCurrentIndex([k for k, _l in TIME_KINDS].index(info["time_kind"]))
        if info["fs"]:
            self.fs.setValue(info["fs"])
        rows = info["rows"]
        self.chans.setRowCount(0)
        for i, n in enumerate(info["names"]):
            if i == info["time_col"]:
                continue
            vals = [r[i] for r in rows if len(r) > i]
            vals_ = [v for v in vals if not R._is_missing(v)]          # cases vides : ne comptent pas
            numeric = bool(vals_) and sum(R._is_num(v, info["decimal"]) for v in vals_) >= 0.8 * len(vals_)
            r = self.chans.rowCount()
            self.chans.insertRow(r)
            it = QTableWidgetItem()
            it.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            it.setCheckState(Qt.Checked if numeric else Qt.Unchecked)
            it.setData(Qt.UserRole, i)
            self.chans.setItem(r, 0, it)
            col = QTableWidgetItem(f"{i + 1} · {n}   ({', '.join(v.strip()[:10] for v in vals[:3])})")
            col.setFlags(Qt.ItemIsEnabled)
            self.chans.setItem(r, 1, col)
            self.chans.setItem(r, 2, QTableWidgetItem(n))
            self.chans.setItem(r, 3, QTableWidgetItem(""))
        self._busy = False

    def _resniff(self, keep_header=False):
        if self._busy:
            return
        h = self.header.value()
        info = R.sniff(self.path, header_lines=h)
        if keep_header:                    # séparateur forcé : relire les colonnes avec lui
            info = _resplit(self.path, h, self.delim.currentData(), info)
        self.info = info
        self._fill(info)
        self._update()

    def _format(self) -> str:
        """Format de l'heure choisi ; "" = automatique."""
        s = self.tfmt.currentText().strip()
        return "" if s == tr("automatique") else s

    def _format_changed(self):
        """Un format avec / sans date change la sorte de temps ; puis fréquence réestimée."""
        fmt = self._format()
        if self._busy or fmt == self._last_fmt:
            return
        self._last_fmt = fmt
        if fmt:
            try:
                kind = "datetime" if R.format_has_date(fmt) else "clock"
            except ValueError:
                self._update()                           # format refusé : signalé
                return
            self._busy = True
            self.tkind.setCurrentIndex([k for k, _l in TIME_KINDS].index(kind))
            self._busy = False
        self._estimate()
        self._update()

    def _fill_value(self):
        """Valeur des cases vides (None : NaN) ; ValueError si ce n'est pas un nombre."""
        s = self.fill.text().strip().replace(",", ".")
        v = float(s) if s else None
        return v if v is not None and math.isfinite(v) else None

    def _format_problem(self) -> str:
        """Format de l'heure inutilisable : message, sinon ""."""
        fmt, kind = self._format(), self.tkind.currentData()
        if not fmt or kind not in ("datetime", "clock"):
            return ""
        try:
            dated = R.format_has_date(fmt)
        except ValueError:
            return tr("format de l'heure incomplet : il faut au moins HH, et la date entière ou pas de date")
        if dated != (kind == "datetime"):
            return tr("le format de l'heure ne correspond pas à « Temps » (avec ou sans date)")
        return ""

    def spec(self) -> R.CsvSpec:
        kind = self.tkind.currentData()
        chans = []
        for r in range(self.chans.rowCount()):
            if self.chans.item(r, 0).checkState() == Qt.Checked:
                chans.append((int(self.chans.item(r, 0).data(Qt.UserRole)),
                              self.chans.item(r, 2).text().strip() or f"col{r + 1}", self.chans.item(r, 3).text().strip()))
        tz = self.tz.currentData()
        st = self.start.dateTime().toPython().replace(tzinfo=tz or datetime.now().astimezone().tzinfo)
        return R.CsvSpec(self.path, self.header.value(), self.delim.currentData(), self.decimal.currentData(), kind,
                         int(self.tcol.currentData() or 0), start=st if kind in ("seconds", "none") else None, tz=tz,
                         fs=self.fs.value(), channels=chans, gap_s=self.gap.value(),
                         keep_times=self.m_keep.isChecked() and kind != "none",
                         blocks=self.packets.isChecked() and kind in ("datetime", "clock"),
                         block_round=self.pround.currentData(), date=self.date.date().toPython(),
                         time_format="" if self._format_problem() else self._format())

    def _estimate(self):
        sp = self.spec()
        f = 0.0
        if sp.blocks:                      # paquets : fréquence réelle (débuts de paquets), pas le pas écrit
            pk = R.stability(sp).get("packets")
            f = pk["rate"] if pk else 0.0
        if f <= 0:
            f = R.estimate_rate(sp)
        if f > 0:
            self.fs.setValue(round(f, 4))

    def _update(self):
        if self._busy:
            return
        kind = self.tkind.currentData()
        self.tcol.setEnabled(kind != "none")
        # seulement les réglages utiles à cette sorte de temps (place laissée au tableau des voies)
        self.form.setRowVisible(self.start, kind in ("seconds", "none"))
        self.form.setRowVisible(self.tfmt, kind in ("datetime", "clock"))
        self.form.setRowVisible(self.date_row, kind == "clock")
        sp = self.spec()
        rec = self.rec
        txt = ""
        try:
            a, b = R.time_span(sp)
        except Exception:  # noqa: BLE001
            a = b = None
        if a is not None and b is not None:
            tz = sp.tz or datetime.now().astimezone().tzinfo
            a, b = a.replace(tzinfo=tz), b.replace(tzinfo=tz)
            txt = f"{tr('Données du fichier')} : {a:%Y-%m-%d %H:%M:%S} → {b:%Y-%m-%d %H:%M:%S}"
            if rec is not None:
                r0, r1 = rec.start, rec.start + timedelta(seconds=rec.duration)
                if b < r0 or a > r1:
                    why = tr('aucun recouvrement avec l’enregistrement (vérifiez la date et le fuseau)') \
                        if kind == "clock" else tr('aucun recouvrement avec l’enregistrement (vérifiez le fuseau)')
                    txt += f"  —  ⚠ {why}"
                else:
                    txt += f"  —  {tr('recouvre l’enregistrement')}"
        elif kind == "datetime":
            txt = f"⚠ {tr('la colonne de temps ne contient pas de date-heure lisible')}"
        elif kind == "clock":
            txt = f"⚠ {tr('la colonne de temps ne contient pas d’heure lisible')}"
        if self._format_problem():
            txt = f"⚠ {self._format_problem()}"
        self.span.setText(txt)
        self._show_stability(sp)

    def _show_stability(self, sp):
        """Régularité des horodatages (quelques blocs répartis dans le fichier) et mode conseillé."""
        self.m_keep.setEnabled(sp.time_kind != "none")
        if sp.time_kind == "none":
            self.stab.setText(tr("Pas de colonne de temps : fréquence fixe, grille régulière."))
            return
        try:
            st = R.stability(sp)
        except Exception:  # noqa: BLE001
            st = {"verdict": "unknown"}
        v = st["verdict"]
        if v == "unknown":
            self.stab.setText(tr("Régularité des horodatages inconnue (colonne de temps illisible)."))
            return
        self.packets.setEnabled(sp.text_time)
        if v == "packets":
            pk = st["packets"]
            txt = (f"{tr('Horodatage')} : <b style='color:#e0af68'>{tr('paquets horodatés')}</b> — "
                   f"{pk['size']} {tr('échantillons datés au début de chaque paquet')} ({tr('un paquet toutes les')} "
                   f"{pk['period_s']:.2f} s), {tr('pas écrit dans le paquet')} {st['step_ms']:.1f} ms : "
                   f"{tr('fréquence réelle')} ≈ <b>{pk['rate']:.3f} Hz</b>")
            if st["gaps"]:
                txt += f" ; {tr('les trous entre paquets sont des artefacts de datation')}"
            txt += "<br><span style='color:#7f88b5'>" + tr("Conseil : « Paquets horodatés » (coché), fréquence "
                                                           "réelle, rééchantillonner.") + "</span>"
            self.stab.setText(txt)
            if self._pk_auto:
                self._busy = True
                self.packets.setChecked(True)
                self.fs.setValue(round(pk["rate"], 4))
                if self._mode_auto:
                    self.m_resample.setChecked(True)
                self._busy = False
            return
        if self._pk_auto and self.packets.isChecked():
            self._busy = True
            self.packets.setChecked(False)
            self._busy = False
        lab = {"stable": ("#9ece6a", tr("stable")), "variable": ("#e0af68", tr("fréquence variable")),
               "irregular": ("#f7768e", tr("irrégulier"))}[v]
        txt = (f"{tr('Horodatage')} : <b style='color:{lab[0]}'>{lab[1]}</b> — {tr('pas médian')} "
               f"{st['step_ms']:.3f} ms ({st['fs']:.3f} Hz) ; {tr('début')} {st['rate_first']:.3f} Hz → "
               f"{tr('fin')} {st['rate_last']:.3f} Hz ({st['rate_change_pct']:.2f} %) ; "
               f"{tr('irrégularité d’un pas à l’autre')} {st['jitter_pct']:.2f} % ; "
               f"{tr('pas de')} {st['p01_ms']:.1f} {tr('à')} {st['p99_ms']:.1f} ms (1–99 %)")
        if st["gaps"]:
            txt += f" ; {st['gaps']} {tr('trou(s) vu(s) dans les blocs analysés')}"
        txt += "<br><span style='color:#7f88b5'>" + (
            tr("Conseil : rééchantillonner suffit (horloge régulière).") if v == "stable" else
            tr("Conseil : garder les instants d'origine (fichier de temps).")) + "</span>"
        self.stab.setText(txt)
        if self._mode_auto:
            self._busy = True
            (self.m_resample if v == "stable" else self.m_keep).setChecked(True)
            self._busy = False

    # ------------------------------------------------------------------ import
    def _run(self):
        sp = self.spec()
        rec = self.rec
        name = self.name.text().strip()
        if not sp.channels:
            QMessageBox.warning(self, self.windowTitle(), tr("Choisissez au moins une voie à importer."))
            return
        if not name or name.lower() in {g.name.lower() for g in (rec.groups if rec else [])}:
            QMessageBox.warning(self, self.windowTitle(), tr("Nom de groupe vide ou déjà pris."))
            return
        if self._format_problem():
            QMessageBox.warning(self, self.windowTitle(), self._format_problem())
            return
        if sp.text_time and (R.time_span(sp)[0] is None):
            QMessageBox.warning(self, self.windowTitle(), tr("La colonne de temps ne contient pas de date-heure lisible.")
                                if sp.time_kind == "datetime" else tr("la colonne de temps ne contient pas d’heure lisible"))
            return
        try:
            sp.fill = self._fill_value()
        except ValueError:
            QMessageBox.warning(self, self.windowTitle(), tr("La valeur des cases vides doit être un nombre."))
            return
        if self.new:
            exp = self.exp.text().strip()
            if exp and not exp.lower().endswith(".exp"):
                exp += ".exp"
            if not os.path.isabs(exp) or not os.path.isdir(os.path.dirname(exp)):
                QMessageBox.warning(self, self.windowTitle(), tr("Choisissez un fichier .exp dans un dossier existant."))
                return
            if os.path.exists(exp):
                QMessageBox.warning(self, self.windowTitle(), tr("Ce fichier .exp existe déjà : choisissez un autre "
                                                                 "nom (il n'est jamais remplacé)."))
                return
            if sp.tz is None:                  # heure locale À LA DATE des données (été / hiver), pas d'aujourd'hui
                t0 = R.time_span(sp)[0] if sp.text_time else sp.start.replace(tzinfo=None)
                sp.tz = t0.astimezone().tzinfo
                if sp.start is not None:
                    sp.start = t0.replace(tzinfo=sp.tz)
        else:
            exp = rec.path
            probs = exp_problems(exp)
            if probs:
                QMessageBox.warning(self, self.windowTitle(), "\n".join(probs))
                return
            if not self.app.save_current():
                return
        out_dir = signals_dir(exp)
        state = {"p": 0.0, "res": None, "err": None, "stop": False}

        def work():
            try:
                state["res"] = R.convert(sp, out_dir, name.replace(" ", "_"), progress=lambda f: state.update(p=f),
                                         cancel=lambda: state["stop"])
            except BaseException as e:  # noqa: BLE001
                state["err"] = e
        th = threading.Thread(target=work, daemon=True)
        dlg = QProgressDialog(tr("Conversion du fichier CSV…"), tr("Annuler"), 0, 1000, self)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.canceled.connect(lambda: state.update(stop=True))
        th.start()
        timer = QTimer(self, interval=100)

        def poll():
            dlg.setValue(int(1000 * state["p"]))
            if not th.is_alive():
                timer.stop()
                dlg.reset()
                self._finish(state, sp, name, exp)
        timer.timeout.connect(poll)
        timer.start()

    def _finish(self, state, sp, name, exp):
        if isinstance(state["err"], InterruptedError):
            return
        if state["err"] is not None:
            QMessageBox.critical(self, self.windowTitle(), f"{tr('Échec de la conversion')} :\n{state['err']}")
            return
        res = state["res"]
        if not res["files"]:
            QMessageBox.warning(self, self.windowTitle(), tr("Aucune donnée lue."))
            return
        try:
            (create_recording if self.new else add_signal_group)(
                exp, name, res["fs"], res["files"], [(n, u) for _c, n, u in sp.channels], "float32")
        except Exception as e:  # noqa: BLE001
            for f in res["files"]:
                for p in (f[0], f[3] if len(f) > 3 else ""):
                    try:
                        if p:
                            os.remove(p)
                    except OSError:
                        pass
            QMessageBox.critical(self, self.windowTitle(), str(e))
            return
        msg = (f"{name} : {len(sp.channels)} {tr('voie(s)')}, {res['fs']:g} Hz, {len(res['files'])} "
               f"{tr('fichier(s) .bin')}, {res['rows']} {tr('lignes lues')}")
        if res.get("blocks"):
            b = res["blocks"]
            msg += (f" ; {tr('paquets')} : {b['packets']}, {tr('fréquence réelle')} {b['rate']:.4f} Hz, "
                    f"{b['gaps']} {tr('vrai(s) trou(s)')}")
        if res["dropped"]:
            msg += f", {res['dropped']} {tr('lignes ignorées (heure illisible ou non croissante)')}"
        self.result_msg = msg
        self.accept()
        self.app.open_recording(exp, ask_save=self.new)    # ajout : déjà enregistré
        self.app.message(msg, 12000)


def _free_exp(csv_path) -> str:
    """<nom du CSV>.exp à côté du CSV, ou « nom 2.exp »… s'il existe déjà."""
    base = os.path.splitext(os.path.abspath(csv_path))[0]
    p, k = base + ".exp", 2
    while os.path.exists(p):
        p, k = f"{base} {k}.exp", k + 1
    return p


def _resplit(path, header_lines, delim, info):
    """Colonnes relues avec un séparateur imposé."""
    lines = R._lines(path, header_lines + 30)
    rows = [ln.split(delim) for ln in lines]
    ncol = max((len(r) for r in rows[header_lines:]), default=1)
    head = rows[header_lines - 1] if header_lines else []
    names = [h.strip().strip('"') or f"col{i + 1}" for i, h in enumerate(head)] if len(head) == ncol else \
        [f"col{i + 1}" for i in range(ncol)]
    out = dict(info, delimiter=delim, names=names, ncol=ncol, rows=rows[header_lines:])
    if out.get("time_col") is not None and out["time_col"] >= ncol:
        out["time_col"] = None
        out["time_kind"] = "none"
    return out


def import_csv(app, new=False):
    from ...plugin import recording_dir
    path, _f = QFileDialog.getOpenFileName(app.window, tr("Créer un enregistrement (.exp) à partir d'un CSV") if new else
                                           tr("Importer un fichier CSV (nouveau groupe)"),
                                           recording_dir(), tr("Texte / CSV (*.csv *.txt *.tsv *.dat);;Tous (*.*)"))
    if not path:
        return
    CsvImportDialog(app, path, app.window, new=new).exec()
