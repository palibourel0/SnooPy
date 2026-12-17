"""Plugin Phynitty : création d'un enregistrement (.exp) à partir des fichiers .bin des
enregistreurs Phynitty (+ leur configuration .cfg / CFG_<date>.csv), et ajout de .bin à un
.exp existant.

Niveau : création d'enregistrement (Menu.FILE_IMPORT) et ajout à un .exp (Menu.FILE_ADD).
  importer.py      : configuration, inventaire des .bin, écriture du .exp (sans interface)
  appendbin.py     : plan et écriture d'un ajout de .bin (suite d'un groupe ou nouveau groupe)
  import_dialog.py : fenêtre d'import (dossier, configuration, vidéos)
  append_dialog.py : fenêtre d'ajout de .bin
Les .bin ne sont jamais modifiés ; un ajout garde une copie de l'ancien .exp (.bak).
"""
import os

from ...plugin import Menu, Plugin, tr


class PhynittyPlugin(Plugin):
    id = "phynitty"
    name = "Phynitty import"
    version = "1.0"
    author = "SnooPy"
    description = ("Crée un enregistrement .exp à partir des .bin Phynitty et de leur configuration ; "
                   "ajoute des .bin à un .exp existant (suite d'un groupe ou autre enregistreur).")

    def activate(self, app):
        app.add_action(Menu.FILE_IMPORT, "Importer (Phynitty : .bin + .cfg)…", self.import_bins, shortcut="Ctrl+I")
        app.add_action(Menu.FILE_ADD, "Ajouter des fichiers .bin à un .exp…", self.append)

    def import_bins(self, app):
        from .import_dialog import ImportDialog
        d = ImportDialog(app.window)
        ok = d.exec()
        if getattr(d, "want_append", False):             # « Ajouter à un .exp existant… »
            self.append(app, bin_dir=d.folder.text().strip())
            return
        if ok and d.result_path:
            app.message(f"{tr('Importé')} : {d.result_path}", 5000)
            if d.open_after.isChecked():
                app.open_recording(d.result_path)

    def append(self, app, bin_dir=""):
        """Ajout à un .exp (celui ouvert par défaut). L'enregistrement ouvert est d'abord
        enregistré (scorage, vue), puis rouvert avec les nouveaux fichiers."""
        from PySide6.QtWidgets import QMessageBox
        from .append_dialog import AppendBinDialog
        rec = app.rec
        cur = rec.path if rec is not None and rec.meta.get("format", "").startswith("exp") else ""
        d = AppendBinDialog(cur, bin_dir, app.window)
        is_open = lambda: bool(cur) and os.path.normcase(os.path.abspath(d.exp.text().strip())) \
            == os.path.normcase(os.path.abspath(cur))                                    # noqa: E731
        d.before_apply = lambda: (not is_open()) or app.save_current()
        if not d.exec() or d.result is None:
            return
        _rec, bak, n_h = d.result
        path = d.plan.exp_path
        msg = f"{len(d.plan.items)} {tr('fichier(s) .bin ajouté(s)')}"
        if n_h:
            msg += f" ; {n_h} {tr("plage(s) ajoutée(s) aux pistes d'états")}"
        if is_open():
            app.open_recording(path, ask_save=False)      # déjà enregistré : rien à redemander
        elif QMessageBox.question(app.window, tr("Ajouter au .exp"), f"{msg}\n\n{tr('Ouvrir cet enregistrement ?')}") \
                == QMessageBox.Yes:
            app.open_recording(path)
        app.message(f"{msg} — {tr('copie de l’ancien .exp')} : {os.path.basename(bak)}", 8000)
