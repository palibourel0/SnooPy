"""Test hors écran des plugins : charge la fenêtre principale (sans enregistrement), affiche
l'état des plugins et le contenu des menus où ils se branchent, ouvre Outils ▸ Gérer les plugins.
Usage : python tools/gui_plugins.py [dossier de sortie pour la capture]
N'écrit aucun réglage (la fenêtre n'est pas fermée par closeEvent)."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:       # noqa: BLE001
    pass

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
from snoopy.gui.i18n import set_language  # noqa: E402

set_language("fr")
from snoopy.gui.mainwindow import MainWindow  # noqa: E402
from snoopy.gui.pluginmanager import PluginDialog  # noqa: E402

w = MainWindow()


def labels(m):
    return [a.text().split("\t")[0] + ("" if a.isEnabled() else " [grisé]") for a in m.actions() if a.text()]


print("Plugins :")
for i in w.plugins.infos:
    print(f"  {i.id:14s} {i.state:12s} {i.source:8s} {i.name}" + (f"\n{i.error}" if i.error else ""))
fails = [i for i in w.plugins.infos if i.state == "error"]
w._fill_tools_menu()
print("Outils :", labels(w.m_tools))
w._fill_analysis_menu()
print("Analyse :", labels(w.m_analysis))
w._fill_sig_menu()
print("Signaux :", labels(w.m_sig))
w._fill_score_menu()
for a in w.m_score.actions():
    if a.menu() is not None and a.text() in ("Importer", "Exporter"):
        print(a.text(), ":", labels(a.menu()))
fm = w.menuBar().actions()[0].menu()
fm.aboutToShow.emit()
print("Fichier :", labels(fm))
print("Panneaux :", list(w.docks))
d = PluginDialog(w.plugins, w)
d.show()
app.processEvents()
if len(sys.argv) > 1:
    os.makedirs(sys.argv[1], exist_ok=True)
    d.grab().save(os.path.join(sys.argv[1], "plugins_dialog.png"))
d.reject()
w.hide()
sys.exit(1 if fails else 0)
