"""Analyse ▸ Comparer des scorages : référence, scorages comparés, comptage (à la seconde ou par
époque de la référence), autres enregistrements réunis (pistes de même nom) ; résultats
(matrices de concordance, sensibilité, spécificité...) ; rapport Markdown + CSV à la demande.
Aucune piste n'est modifiée ; les autres .exp sont seulement lus."""
from __future__ import annotations

import os

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSplitter,
                               QTextBrowser, QVBoxLayout, QWidget)

from snoopy.plugin import tr

from . import compare as K



def exp_files(folder):
    """.exp du dossier et de ses sous-dossiers, triés (dossiers Events / Deleted ignorés)."""
    out = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(x for x in dirs if x.lower() not in ("events", "deleted"))
        out += [os.path.join(root, f) for f in sorted(files) if f.lower().endswith(".exp")]
    return out

class ScoreCompareDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx, self.rec = ctx, ctx.rec
        self.st = QSettings("SnooPy", "SnooPy")
        self.cmp = None
        self.others = []                 # chemins d'autres .exp
        self.setWindowTitle(tr("Comparer des scorages"))
        self.resize(1100, 760)
        self.tracks = K.epoch_tracks(self.rec)

        left = QWidget()
        lv = QVBoxLayout(left)
        f = QFormLayout()
        self.ref = QComboBox()
        for t in self.tracks:
            self.ref.addItem(t.name, t.name)
        d = K.default_reference(self.tracks)
        self.ref.setCurrentIndex(max(0, self.ref.findData(d.name if d else None)))
        self.ref.setToolTip(tr("Scorage de référence (en général le scorage manuel)."))
        f.addRow(tr("Référence"), self.ref)
        self.unit = QComboBox()
        self.unit.addItem(tr("À la seconde"), "second")
        self.unit.addItem(tr("Par époque de la référence (vote majoritaire)"), "epoch")
        self.unit.setToolTip(tr("À la seconde : chaque seconde scorée des deux côtés. Par époque : l'état comparé "
                                "de chaque époque de la référence est celui de la majorité de ses secondes."))
        f.addRow(tr("Comptage"), self.unit)
        lv.addLayout(f)
        lv.addWidget(QLabel(tr("Scorages à comparer")))
        self.tests = QListWidget()
        lv.addWidget(self.tests, 1)
        lv.addWidget(QLabel(tr("Autres enregistrements réunis (pistes de même nom)")))
        self.files = QListWidget()
        self.files.setToolTip(tr("Les .exp ajoutés sont seulement lus. Leurs pistes portant les mêmes noms que la "
                                 "référence et les scorages cochés sont réunies à celles de cet enregistrement."))
        lv.addWidget(self.files, 1)
        row = QHBoxLayout()
        b_add = QPushButton(tr("Ajouter des .exp…"))
        b_add.clicked.connect(self._add_files)
        b_dir = QPushButton(tr("Ajouter un dossier…"))
        b_dir.setToolTip(tr("Tous les .exp du dossier et de ses sous-dossiers (sauf Events)."))
        b_dir.clicked.connect(self._add_folder)
        b_rem = QPushButton(tr("Retirer"))
        b_rem.clicked.connect(self._remove_files)
        row.addWidget(b_add)
        row.addWidget(b_dir)
        row.addWidget(b_rem)
        lv.addLayout(row)
        b_run = QPushButton(tr("Calculer"))
        b_run.setDefault(True)
        b_run.clicked.connect(self.compute)
        lv.addWidget(b_run)

        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.setPlaceholderText(tr("Choisir la référence et les scorages, puis Calculer."))
        self.split = split = QSplitter(Qt.Horizontal)
        split.addWidget(left)
        split.addWidget(self.view)
        split.setStretchFactor(1, 3)
        split.setSizes([340, 760])
        # noms de pistes longs : les listes ne doivent pas élargir le panneau de gauche
        for cb in (self.ref, self.unit):
            cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(18)
        for w in (self.tests, self.files):
            w.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            w.setTextElideMode(Qt.ElideMiddle)
        left.setMinimumWidth(260)
        left.setMaximumWidth(460)                    # le reste pour les résultats

        bottom = QHBoxLayout()
        self.b_save = QPushButton(tr("Enregistrer le rapport…"))
        self.b_save.setEnabled(False)
        self.b_save.setToolTip(tr("Rapport à la seconde et par époque : PDF, Markdown (.md), tableau CSV, ou les trois "
                                  "(choix du type dans la boîte d'enregistrement)."))
        self.b_save.clicked.connect(self.save)
        b_close = QPushButton(tr("Fermer"))
        b_close.clicked.connect(self.accept)
        bottom.addStretch(1)
        bottom.addWidget(self.b_save)
        bottom.addWidget(b_close)
        lay = QVBoxLayout(self)
        lay.addWidget(split, 1)
        lay.addLayout(bottom)

        self.ref.currentIndexChanged.connect(self._fill_tests)
        self.unit.currentIndexChanged.connect(self._show)
        self._fill_tests()

    def showEvent(self, ev):
        super().showEvent(ev)
        if not getattr(self, "_sized", False):       # répartition à la première ouverture
            self._sized = True
            w = max(600, self.split.width())
            self.split.setSizes([min(400, w // 3), w - min(400, w // 3)])

    # ------------------------------------------------------------------ choix
    def _fill_tests(self):
        self.tests.clear()
        ref = self.ref.currentData()
        for t in self.tracks:
            if t.name == ref:
                continue
            it = QListWidgetItem(t.name)
            it.setToolTip(t.name)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.tests.addItem(it)

    def checked(self):
        return [self.tests.item(i).text() for i in range(self.tests.count())
                if self.tests.item(i).checkState() == Qt.Checked]

    def _add_files(self):
        d = self.st.value("scorecompare/last_dir", os.path.dirname(getattr(self.rec, "path", "") or ""))
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Ajouter des .exp"), d or "", "SnooPy (*.exp)")
        self._add_paths(paths)
        if paths:
            self.st.setValue("scorecompare/last_dir", os.path.dirname(paths[0]))

    def _add_folder(self):
        d = self.st.value("scorecompare/last_dir", os.path.dirname(getattr(self.rec, "path", "") or ""))
        d = QFileDialog.getExistingDirectory(self, tr("Dossier (sous-dossiers compris)"), d or "")
        if not d:
            return
        self.st.setValue("scorecompare/last_dir", d)
        n = self._add_paths(exp_files(d))
        if not n:
            QMessageBox.information(self, tr("Comparer des scorages"), tr("Aucun nouveau .exp dans ce dossier."))

    def _add_paths(self, paths):
        """Ajoute les .exp pas encore listés (ni l'enregistrement ouvert) ; renvoie leur nombre."""
        own = os.path.normcase(os.path.abspath(getattr(self.rec, "path", "") or ""))
        n = 0
        for p in paths:
            p = os.path.abspath(p)
            if p not in self.others and os.path.normcase(p) != own:
                self.others.append(p)
                self.files.addItem(p)
                n += 1
        return n

    def _remove_files(self):
        for it in self.files.selectedItems():
            self.others.remove(it.text())
            self.files.takeItem(self.files.row(it))

    # ------------------------------------------------------------------ calcul
    def compute(self):
        ref_name, names = self.ref.currentData(), self.checked()
        if not names:
            QMessageBox.information(self, tr("Comparer des scorages"), tr("Cocher au moins un scorage à comparer."))
            return
        ref = next(t for t in self.tracks if t.name == ref_name)
        cmp = K.Comparison(K.ref_classes(ref))
        notes = []
        rn = K.recording_name(self.rec)
        for t in self.tracks:
            if t.name in names:
                cmp.add(rn, self.rec, ref, t)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            from snoopy.plugin import open_recording as load_exp
            for p in self.others:
                try:
                    rec = load_exp(p)
                except Exception as e:      # noqa: BLE001
                    notes.append(f"{os.path.basename(p)} : {e}")
                    continue
                tr_ = {t.name: t for t in K.epoch_tracks(rec)}
                r = tr_.get(ref_name)
                if r is None:
                    notes.append(f"{os.path.basename(p)} : {tr('pas de piste')} « {ref_name} »")
                    continue
                miss = [n for n in names if n not in tr_]
                if miss:
                    notes.append(f"{os.path.basename(p)} : {tr('pistes absentes')} " + ", ".join(f"« {n} »" for n in miss))
                for n in names:
                    if n in tr_:
                        cmp.add(K.recording_name(rec), rec, r, tr_[n])
        finally:
            QApplication.restoreOverrideCursor()
        self.cmp, self.notes, self.ref_name = cmp, notes, ref_name
        self.b_save.setEnabled(True)
        self._show()

    def _note(self):
        return ("\n".join(f"- ⚠ {n}" for n in self.notes) + "\n") if self.notes else ""

    def _show(self, *_):
        if self.cmp is None:
            return
        txt = K.markdown(self.cmp, units=(self.unit.currentData(),), title=tr("Concordance des scorages"),
                         note=self._note(), ref_name=self.ref_name)
        self.view.setMarkdown(txt)

    # formats du rapport : le filtre choisi dans la boîte d'enregistrement décide de ce qui est écrit
    FORMATS = (("pdf", "PDF (*.pdf)"), ("md", "Markdown (*.md)"), ("csv", "Tableau CSV (*.csv)"),
               ("all", "PDF + Markdown + CSV (*.pdf)"))

    def save(self):
        if self.cmp is None:
            return
        from snoopy.plugin import unique_path
        base = getattr(self.rec, "path", "") or ""
        d = os.path.dirname(base) if base else ""
        st = QSettings("SnooPy", "SnooPy")
        last = st.value("scorecompare/format", "pdf")
        filters = [tr(f) for _k, f in self.FORMATS]
        keys = [k for k, _f in self.FORMATS]
        k0 = last if last in keys else "pdf"
        ext0 = "csv" if k0 == "csv" else ("md" if k0 == "md" else "pdf")
        sug = unique_path(os.path.join(d, f"{K.recording_name(self.rec)}_scoring_comparison.{ext0}"))
        path, flt = QFileDialog.getSaveFileName(self, tr("Enregistrer le rapport"), sug, ";;".join(filters),
                                                filters[keys.index(k0)])
        if not path:
            return
        kind = keys[filters.index(flt)] if flt in filters else k0
        st.setValue("scorecompare/format", kind)
        done = self.write_report(path, kind)
        QMessageBox.information(self, tr("Comparer des scorages"),
                                tr("Rapport enregistré") + " :\n" + "\n".join(done))

    def write_report(self, path, kind):
        """Écrit le rapport au format `kind` (pdf, md, csv, all : les trois, même nom) ; -> chemins écrits
        (ou message d'erreur du PDF)."""
        from snoopy.plugin import markdown_pdf, unique_path
        ext = {"pdf": ".pdf", "md": ".md", "csv": ".csv", "all": ".pdf"}[kind]
        root, e = os.path.splitext(path)
        if e.lower() != ext:
            root = path                                  # extension absente ou autre : on ajoute la bonne
        path = root + ext
        title = tr("Concordance des scorages")
        done = []
        if kind in ("md", "all", "pdf"):
            md = K.markdown(self.cmp, title=title, note=self._note(), ref_name=self.ref_name)
        if kind in ("pdf", "all"):
            try:
                markdown_pdf(md, path, title=title)
                done.append(path)
            except Exception as err:            # noqa: BLE001  (les autres formats restent écrits)
                done.append(f"PDF : {err}")
        if kind in ("md", "all"):
            p = path if kind == "md" else unique_path(root + ".md")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(md)
            done.append(p)
        if kind in ("csv", "all"):
            p = path if kind == "csv" else unique_path(root + ".csv")
            with open(p, "w", encoding="utf-8", newline="") as fh:
                fh.write(K.csv_text(self.cmp))
            done.append(p)
        return done
