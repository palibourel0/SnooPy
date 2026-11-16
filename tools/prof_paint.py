"""Profilage du défilement (hors écran)."""
import cProfile
import os
import pstats
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PySide6.QtWidgets import QApplication  # noqa: E402

from pysleep.gui import theme  # noqa: E402
from pysleep.gui.mainwindow import MainWindow  # noqa: E402

app = QApplication([])
theme.apply(app)
w = MainWindow()
w.resize(1600, 950)
w.show()
w.open_file(sys.argv[1])
for _ in range(100):
    app.processEvents()
    time.sleep(0.005)
if "--derived" in sys.argv:
    from pysleep.gui import lanes as LA
    L = {l.name: l for l in w.ctx.lanes}
    LA.combine(w.ctx, [L["D1"], L["D2"]], "diff")
    LA.combine(w.ctx, [L["AccX Onboard"], L["AccY Onboard"], L["AccZ Onboard"]], "norm")
    LA.overlay(w.ctx, [L["IR_L"], L["RED_L"]])
    for _ in range(200):
        app.processEvents()
        time.sleep(0.005)
w.trace.set_window(float(sys.argv[2]) if len(sys.argv) > 2 else 600)
for _ in range(20):
    app.processEvents()
pr = cProfile.Profile()
pr.enable()
t = time.perf_counter()
for _ in range(60):
    w.trace.scroll(0.05)
    app.processEvents()
el = (time.perf_counter() - t) / 60 * 1000
pr.disable()
print(f"{el:.1f} ms/pas")
pstats.Stats(pr).sort_stats("tottime").print_stats(14)
