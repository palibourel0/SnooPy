"""Test hors écran de l'interface : captures + mesure de fluidité + bandes dérivées
+ mémorisation. Usage : python tools/gui_smoke.py <fichier> <dossier_sortie>"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pysleep.gui import lanes as LA  # noqa: E402
from pysleep.gui import theme  # noqa: E402
from pysleep.gui.mainwindow import MainWindow  # noqa: E402
from pysleep.gui.session import session_path  # noqa: E402

path, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
sp = session_path(path)
_saved = open(sp, "rb").read() if os.path.isfile(sp) else None   # session de l'utilisateur : restaurée à la fin


def _restore_session():
    if _saved is not None:
        open(sp, "wb").write(_saved)
    elif os.path.isfile(sp):
        os.remove(sp)


import atexit  # noqa: E402
atexit.register(_restore_session)
if os.path.isfile(sp):
    os.remove(sp)                       # repartir d'un affichage par défaut
app = QApplication(sys.argv)
theme.apply(app)


def pump(n=5):
    for _ in range(n):
        app.processEvents()


def wait_pyr(w, limit=120):
    t = time.perf_counter()
    while any(not p.ready for p in w.ctx.pyramids.values()) and time.perf_counter() - t < limit:
        pump(1)
        time.sleep(0.01)
    pump(20)
    return time.perf_counter() - t


def bench(w, n, label):
    times = []
    w.trace.renderTime.connect(times.append)
    t = time.perf_counter()
    for _ in range(n):
        w.trace.scroll(0.05)
        pump(1)
    el = (time.perf_counter() - t) / n * 1000
    w.trace.renderTime.disconnect(times.append)
    print(f"  {label:22s}: {el:6.2f} ms/pas  (préparation données moy {np.mean(times):.2f} ms, max {max(times):.1f} ms)")


w = MainWindow()
w.resize(1600, 950)
w.show()
t = time.perf_counter()
w.open_file(path)
print(f"ouverture : {(time.perf_counter() - t) * 1000:.0f} ms ; pyramides : {wait_pyr(w):.1f} s")
ctx = w.ctx
lane = {l.name: l for l in ctx.lanes}

# --- bandes dérivées / superposition / déplacement
d12 = LA.combine(ctx, [lane["D1"], lane["D2"]], "diff")
acc = LA.combine(ctx, [lane["AccX Onboard"], lane["AccY Onboard"], lane["AccZ Onboard"]], "norm")
ov = LA.overlay(ctx, [lane["IR_L"], lane["RED_L"]])
ctx.move_lane(acc, lane["D1"])                       # ‖Acc‖ tout en haut
for n_ in ["M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8", "M9", "M10", "M11", "M12", "GyroX Onboard",
           "GyroY Onboard", "GyroZ Onboard", "MagnX Onboard", "MagnY Onboard", "MagnZ Onboard"]:
    lane[n_].visible = False
ctx.channelsChanged.emit()
print(f"bandes : {[l.name for l in ctx.visible_lanes()]}")
print(f"pyramides dérivées : {wait_pyr(w):.1f} s")

# vérif numérique D1−D2
ch = d12.traces[0].channel
s0 = 256 * 3600
ref = lane["D1"].traces[0].channel.read(s0, s0 + 1000) - lane["D2"].traces[0].channel.read(s0, s0 + 1000)
print(f"D1−D2 exact : {np.allclose(ch.read(s0, s0 + 1000), ref)} ; "
      f"‖Acc‖ ≈ 1 g : médiane {np.nanmedian(acc.traces[0].channel.read(64 * 3600, 64 * 3700)):.3f}")

# --- dupliquer, zoom d'amplitude, plage par groupe (dialogue)
from pysleep.gui.dialogs import RangeDialog  # noqa: E402
dup = LA.duplicate(ctx, [lane["D4"]])[0]
w.trace.zoom_amp(2.0, [lane["D3"]])
dlg = RangeDialog(ctx, [lane["embedded"]], fit=w.trace.fit_range)
dlg.target.setCurrentIndex([dlg.target.itemData(i) for i in range(dlg.target.count())].index("group"))
dlg.sym.setChecked(False)
dlg.smin.setValue(-1)
dlg.smax.setValue(2)
dlg._apply()
aux = [l for l in ctx.lanes if l.traces[0].channel.group.name == "Aux"]
print(f"dupliquée : {dup.name} ; D3 gain={lane['D3'].gain:g} plage={lane['D3'].range} ; "
      f"Aux -> {[tuple(round(v, 3) for v in l.range) for l in aux]}")
dlg2 = RangeDialog(ctx, [lane["D1"]], fit=w.trace.fit_range)
print(f"dialogue D1 : {dlg2.smin.value():.4g} … {dlg2.smax.value():.4g} {dlg2.smax.suffix()}")

w.trace.set_window(30)
ctx.set_view(3600, 3630)
ctx.set_selected([d12, lane["D3"]])
pump(10)
w.grab().save(os.path.join(out, "30s.png"))
ctx.set_selected([])

print("fluidité (défilement par pas de 5 % de fenêtre) :")
bench(w, 300, "30 s")
for win, name in [(600, "10 min"), (3 * 3600, "3 h")]:
    w.trace.set_window(win)
    pump(5)
    bench(w, 100, name)
    if win == 3 * 3600:
        w.grab().save(os.path.join(out, "3h.png"))
ctx.set_view(0, ctx.rec.duration)
pump(10)
w.grab().save(os.path.join(out, "tout.png"))

# --- mémorisation
w.trace.set_window(120)
ctx.set_view(5000, 5120)
w.save_view()
names = [l.name for l in ctx.lanes]
w.close()
w2 = MainWindow()
w2.resize(1600, 950)
w2.show()
w2.open_file(path)
pump(20)
n2 = [l.name for l in w2.ctx.lanes]
print(f"restauration : fenêtre {w2.ctx.t0:.0f}-{w2.ctx.t1:.0f} s ; ordre identique={names == n2} ; "
      f"dérivées={[l.name for l in w2.ctx.lanes if l.user]}")
w2.close()
