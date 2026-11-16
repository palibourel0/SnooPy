"""Test hors écran des traitements / TF / cartes / groupes / layouts / spectre.
Usage : python tools/gui_features.py <dossier exemple> <dossier sortie>"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pysleep.gui import lanes as LA  # noqa: E402
from pysleep.gui import process as P  # noqa: E402
from pysleep.gui import theme  # noqa: E402
from pysleep.gui.groups import DisplayGroup, add_to_group  # noqa: E402
from pysleep.gui.mainwindow import MainWindow  # noqa: E402
from pysleep.gui.session import session_path  # noqa: E402

base, out = sys.argv[1], sys.argv[2]
exp = os.path.join(base, "PA wake v2.exp")
edf = os.path.join(base, "PA wake.edf")
os.makedirs(out, exist_ok=True)
for p in (exp, edf):
    if os.path.isfile(session_path(p)):
        os.remove(session_path(p))
app = QApplication(sys.argv)
theme.apply(app)


def pump(n=5):
    for _ in range(n):
        app.processEvents()


def settle(w, limit=60):
    t = time.perf_counter()
    while time.perf_counter() - t < limit:
        pump(2)
        busy = any(not p.ready for p in w.ctx.pyramids.values()) or w.trace.tf_pending
        if not busy:
            break
        time.sleep(0.02)
    pump(20)
    return time.perf_counter() - t


w = MainWindow()
w.resize(1700, 1000)
w.show()
w.open_file(exp)
settle(w)
ctx = w.ctx
L = {l.name: l for l in ctx.lanes}

# n'afficher qu'un sous-ensemble lisible
for l in ctx.lanes:
    l.visible = l.name in ("D1", "D2", "D3", "D4", "AccX Onboard", "AccY Onboard", "AccZ Onboard")
ctx.channelsChanged.emit()

P.apply_process(ctx, [L["D1"]], "filter", type="hp", f1=0.3, order=4)
P.apply_process(ctx, [L["D1"]], "filter", type="lp", f1=35.0, order=4)
LA.rename(ctx, L["D1"], None) if False else None
L["D1"].name, L["D1"].user_named = "EEG Fp1", True
P.band_amplitude(ctx, [L["D2"]], ("alpha", 8.0, 12.0), as_map=True)
tf_mt = P.new_lane_from(ctx, L["D3"].traces[0].spec, L["D3"], "TF D3 (multitaper)", mode="tf", height=3.0)
tf_mt.tf = dict(P.TF_DEFAULT)
tf_wv = P.new_lane_from(ctx, L["D4"].traces[0].spec, L["D4"], "TF D4 (wavelet)", mode="tf", height=2.0)
tf_wv.tf = dict(P.TF_DEFAULT, method="wavelet", fmax=25.0)
P.angles(ctx, [L["AccX Onboard"], L["AccY Onboard"], L["AccZ Onboard"]])
g = DisplayGroup("EEG", "#9ece6a", use_range=True, lo=-150e-6, hi=150e-6)
ctx.groups.append(g)
add_to_group(ctx, [L["D1"], L["D2"], L["D3"], L["D4"]], g)
ctx.channelsChanged.emit()

w.trace.set_window(30)
ctx.set_view(3600, 3630)
sp = w.docks["SpectrumPanel"]
sp.show()
ctx.set_selected([L["D2"]])
print(f"index/TF prêts en {settle(w):.1f} s")
sp.widget().update_psd()
pump(10)

# menus du haut : ne doivent pas planter
for m in (w.m_chan, w.m_proc, w.m_score):
    m.aboutToShow.emit()
print("menus OK :", [a.text() for a in w.m_proc.actions()][:6])

vis = [l.name for l in ctx.visible_lanes()]
print("voies :", vis)
fp1 = L["D1"].traces[0].channel
y = fp1.read(256 * 3600, 256 * 3660)
print(f"EEG Fp1 [HP0.3+LP35] : moyenne {np.nanmean(y) * 1e6:.1f} µV, std {np.nanstd(y) * 1e6:.1f} µV ; "
      f"plage groupe {tuple(round(v * 1e6) for v in L['D2'].range)} µV")
pitch = next(l for l in ctx.lanes if l.traces[0].spec["op"] == "pitch")
print(f"pitch médian {np.nanmedian(pitch.traces[0].channel.read(64 * 3600, 64 * 3660)):.1f}°")
print(f"TF calculés : {sorted(w.trace.tf)} (attendus {tf_mt.uid}, {tf_wv.uid})")
w.grab().save(os.path.join(out, "features_30s.png"))

w.trace.set_window(2 * 3600)
settle(w)
w.grab().save(os.path.join(out, "features_2h.png"))

# fluidité avec TF + carte
times = []
w.trace.set_window(30)
ctx.set_view(3600, 3630)
settle(w)
t = time.perf_counter()
for _ in range(100):
    w.trace.scroll(0.05)
    pump(1)
print(f"défilement 30 s avec TF/carte : {(time.perf_counter() - t) * 10:.1f} ms/pas")

# layout -> EDF
lay = os.path.join(out, "test.pslayout")
import json  # noqa: E402
with open(lay, "w", encoding="utf-8") as f:
    json.dump(w.layout_json(), f)
w.open_file(edf)
settle(w)
w.load_layout(lay)
settle(w)
print("layout sur EDF :", [l.name for l in w.ctx.visible_lanes()])
print("groupes :", [(g.name, len([l for l in w.ctx.lanes if l.group == g.name])) for g in w.ctx.groups])
w.grab().save(os.path.join(out, "features_edf.png"))
w.close()
