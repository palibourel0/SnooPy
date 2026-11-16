"""Test hors écran : gestionnaire de pistes, panneau Scoring compact, options du navigateur, date."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pysleep.gui import theme  # noqa: E402
from pysleep.gui.mainwindow import MainWindow  # noqa: E402
from pysleep.gui.navigator import NAV_OPTIONS  # noqa: E402
from pysleep.gui.scoring import TrackManager  # noqa: E402

exp, out = sys.argv[1], sys.argv[2]
app = QApplication([])
theme.apply(app)
ok = lambda c, m: print(("OK   " if c else "ÉCHEC ") + m)  # noqa: E731
st = QSettings("PySleep", "PySleep")
saved = {k: st.value(f"nav/{k}") for k, *_ in NAV_OPTIONS}


def pump(n=20):
    for _ in range(n):
        app.processEvents()


w = MainWindow()
w.resize(1600, 1000)
w.show()
w.open_file(exp)
pump()
sc = w.ctx.scoring

# --- gestionnaire de pistes
tm = TrackManager(sc, w)
names = [tm.table.item(r, 1).text() for r in range(tm.table.rowCount())]
ok(len(names) == len(sc.tracks) and tm.table.columnCount() == 7, f"tableau des pistes : {names}")
ep = sc.tracks[0]
ep.values[:300] = ep.states[1].code
tm.table.selectRow(0)
tm._duplicate()
dup = sc.tracks[-1]
ok(dup.name.endswith("(copy)") or dup.name.endswith("(copie)"), f"dupliquée : {dup.name}")
ts = ep.origin + np.arange(0, 290, 0.5)
ok(dup.kind == ep.kind and all(dup.value_at(t) == ep.value_at(t) for t in ts), f"contenu copié, aligné dans le temps (origines {ep.origin:.1f} / {dup.origin:.1f} s)")
r = sc.tracks.index(dup)
tm.table.item(r, 1).setText("Hypno bis")
ok(dup.name == "Hypno bis", "renommage par édition directe du nom")
tm.table.selectRow(r)
tm._activate()
ok(sc.active is dup and tm.table.item(r, 0).text() == "●", "rendre active")
ok(w.ctx.scoring.dirty(), "modifications signalées (proposition d'enregistrer)")

# --- panneau Scoring compressible
sp = w.docks["ScoringPanel"].widget()
ok(sp.minimumSizeHint().height() <= 260, f"panneau Scoring : hauteur minimale {sp.minimumSizeHint().height()} px")

# --- navigateur : options
nav = w.nav
for k, *_ in NAV_OPTIONS:
    nav.set_opt(k, True)
h_all = nav.height()
nav.set_opt("files", False)
nav.set_opt("hyp_steps", False)
h_less = nav.height()
ok(h_less < h_all, f"navigateur : {h_all} px avec tout, {h_less} px sans fichiers ni escalier")
for k, *_ in NAV_OPTIONS:
    nav.set_opt(k, False)
ok(nav.height() <= 50, f"navigateur minimal : {nav.height()} px")
for k, *_ in NAV_OPTIONS:
    nav.set_opt(k, True)

# --- date
w.trace.set_window(30)
w.ctx.set_view(3600, 3630)
w.ctx.set_cursor(3610)
pump()
lbl = w.trace.taxis.labelText
ok(any(d in lbl for d in ("Sunday", "dimanche", "Monday", "lundi", "Saturday", "samedi")) and "/2026" in lbl,
   f"date sous l'axe : « {lbl} »")
ok("/" in w.lbl_view.text() and "/" in w.lbl_cursor.text(), f"barre d'état : « {w.lbl_view.text()} » ; « {w.lbl_cursor.text()} »")
w.ctx.set_view(0, w.ctx.rec.duration)
pump()
print("vue entière :", w.trace.taxis.labelText)
w.grab().save(os.path.join(out, "manage.png"))

for k, v in saved.items():
    if v is None:
        st.remove(f"nav/{k}")
    else:
        st.setValue(f"nav/{k}", v)
for t in sc.tracks:
    t.dirty = False
w.ctx.rec._tracks_meta_changed = False
w.ctx.rec.tracks.remove(dup)
