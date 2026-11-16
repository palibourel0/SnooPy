"""Test hors écran des préréglages : banque de filtres, jeux d'états, espaces de travail."""
import json
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox  # noqa: E402

from pysleep.gui import presets, theme  # noqa: E402
from pysleep.gui.filterbank import FilterChainDialog, get_bank, set_bank  # noqa: E402
from pysleep.gui.mainwindow import MainWindow  # noqa: E402

exp, work = sys.argv[1], sys.argv[2]
os.makedirs(work, exist_ok=True)
st = QSettings("PySleep", "PySleep")
backup = {k: st.value(k) for k in ("filter_bank", "presets/states", "presets/workspaces")}
app = QApplication([])
theme.apply(app)
ok = lambda c, m: print(("OK   " if c else "ÉCHEC ") + m)  # noqa: E731
pump = lambda: [app.processEvents() for _ in range(20)]  # noqa: E731

w = MainWindow()
w.resize(1600, 1000)
w.show()
w.open_file(exp)
pump()
sc = w.ctx.scoring

# --- banque de filtres : export, modification, import (remplacer)
f = os.path.join(work, "bank.psfilters")
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (f, ""))
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (f, ""))
d = FilterChainDialog(w.ctx, [], w)
n0 = len(d.bank)
d._export()
set_bank(get_bank()[:2])
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)        # No = remplacer
d2 = FilterChainDialog(w.ctx, [], w)
d2._import()
ok(os.path.isfile(f) and len(get_bank()) == n0, f"banque exportée puis réimportée : {n0} filtres")

# --- jeux d'états
t = sc.active
QInputDialog.getText = staticmethod(lambda *a, **k: ("Rongeur 5 états", True))
from PySide6.QtWidgets import QMenu  # noqa: E402
m = QMenu()
sc.fill_states_presets_menu(m, w)
next(a for a in m.actions() if a.text().startswith(("Save states", "Enregistrer les états"))).trigger()
ok("Rongeur 5 états" in presets.library("states"), "jeu d'états enregistré comme préréglage")
labels0 = [s.label for s in t.states]
t.states = t.states[:1]
m = QMenu()
sc.fill_states_presets_menu(m, w)
apply_menu = next(a.menu() for a in m.actions() if a.menu() and a.text().startswith(("Apply", "Appliquer")))
apply_menu.actions()[0].trigger()
ok([s.label for s in t.states] == labels0, f"préréglage appliqué à la piste active : {labels0}")
from pysleep.gui.scoring import NewTrackDialog  # noqa: E402
nd = NewTrackDialog(sc, w)
ok(any("Rongeur 5 états" in nd.states.itemText(i) for i in range(nd.states.count())),
   "préréglage proposé à la création d'une piste")
fs = os.path.join(work, "etats.psstates")
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (fs, ""))
presets.export_file(w, "states", presets.states_to_data(t.states), "x")
ok(json.load(open(fs, encoding="utf-8"))["pysleep"] == "states", "jeu d'états exporté en .psstates")

# --- espaces de travail
w.docks["SpectrumPanel"].show()
pump()
presets.save_preset("workspaces", "Analyse TF", w.workspace_data())
w.docks["SpectrumPanel"].hide()
w.docks["ScoringPanel"].hide()
pump()
w.apply_workspace(presets.library("workspaces")["Analyse TF"])
pump()
ok(w.docks["SpectrumPanel"].isVisible() and w.docks["ScoringPanel"].isVisible(), "espace de travail rappelé")
w._fill_workspaces()
ok(any(a.text() == "Analyse TF" for a in w.ws_menu.actions()), "View → Workspaces liste « Analyse TF »")

for t_ in sc.tracks:
    t_.dirty = False
w.ctx.rec._tracks_meta_changed = False
for k, v in backup.items():                      # remettre les vrais réglages de l'utilisateur
    if v is None:
        st.remove(k)
    else:
        st.setValue(k, v)
