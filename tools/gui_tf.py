"""Test hors écran : TF nuit entière (4 méthodes), barre dB, bande, hypnogramme chiffré.
Usage : python tools/gui_tf.py <synth.exp> <exp réel> <dossier sortie>"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pysleep.gui import process as P  # noqa: E402
from pysleep.gui import theme  # noqa: E402
from pysleep.gui.mainwindow import MainWindow  # noqa: E402
from pysleep.scoring.tracks import EpochTrack  # noqa: E402

synth, real, out = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(out, exist_ok=True)
app = QApplication([])
theme.apply(app)
ok = lambda c, m: print(("OK   " if c else "ÉCHEC ") + m)  # noqa: E731


def pump(n=10):
    for _ in range(n):
        app.processEvents()


def wait_tf(panel, limit=300):
    t = time.perf_counter()
    while panel.job is not None and time.perf_counter() - t < limit:
        pump(2)
        time.sleep(0.02)
    pump(10)
    return time.perf_counter() - t


def clean(w):                       # ne rien enregistrer en quittant
    for t in w.ctx.rec.tracks:
        t.dirty = False
    w.ctx.rec._tracks_meta_changed = False


w = MainWindow()
w.resize(1600, 1000)
w.show()
w.open_file(synth)
pump(30)
ctx = w.ctx
ep = next(t for t in ctx.rec.tracks if isinstance(t, EpochTrack))
codes = [s.code for s in ep.states if s.label != "ND"]
rng = np.random.default_rng(1)
k = 0
while k < len(ep.values):                         # hypnogramme réaliste : épisodes de 1-10 min
    n = int(rng.integers(60, 600))
    ep.values[k:k + n] = rng.choice(codes)
    k += n
ctx.scoring.set_active(ep)
ctx.scoring.changed.emit()
pump(30)
w.grab().save(os.path.join(out, "hypno_navigator.png"))

from pysleep.gui.navrows import NavRow  # noqa: E402


def wait_rows(nav):
    t = time.perf_counter()
    while any(rr.job is not None for rr in nav.rows) and time.perf_counter() - t < 600:
        pump(2)
        time.sleep(0.05)
    pump(10)
    return time.perf_counter() - t


L = {l.name: l for l in ctx.lanes}
nav = w.nav
for m in ("multitaper", "stft", "welch", "wavelet"):
    row = NavRow(kind="tf", spec=L["EEG1"].traces[0].spec, name="EEG1")
    row.tf.update(method=m, step=4.0)
    nav.set_rows([row.to_json()])
    pump(3)
    dt = wait_rows(nav)
    r = nav.rows[0].tf
    ok(r is not None and r["params"]["method"] == m, f"{m:10s} {dt:5.1f} s  S {r['S'].shape}")
    f = r["f"]
    prof = np.nanmean(r["S"], axis=1)
    ok(abs(f[np.argmax(prof * (f > 2))] - 10) < 1.5, f"   pic à {f[np.argmax(prof * (f > 2))]:.1f} Hz (alpha 10 Hz attendu)")
row = nav.rows[0].row
row.scale, row.levels, row.band = "db", [-10.0, 5.0], ["alpha", 8.0, 12.0]
nav.redraw_rows()
img = next(it for it in nav.rows[0].items if isinstance(it, __import__("pyqtgraph").ImageItem))
ok(tuple(np.round(img.levels, 1)) == (-10.0, 5.0), f"plage dB manuelle -> {img.levels}")
t = time.perf_counter()
row2 = NavRow(kind="tf", spec=L["EEG1"].traces[0].spec, name="EEG1")
row2.tf.update(method="multitaper", step=4.0)
nav.set_rows([row2.to_json()])
ok(nav.rows[0].tf is not None and time.perf_counter() - t < 1.0, f"   rechargement du cache en {time.perf_counter() - t:.2f} s")
w.trace.set_window(600)
ctx.set_view(1800, 2400)
pump(20)
w.grab().save(os.path.join(out, "fulltf_synth.png"))

# plage dB d'une voie TF
lane = P.new_lane_from(ctx, L["EEG1"].traces[0].spec, L["EEG1"], "TF EEG1", mode="tf", height=3.0)
lane.tf = dict(P.TF_DEFAULT, clim=[-120, -80])
ctx.channelsChanged.emit()
t0 = time.perf_counter()
while w.trace.tf_pending and time.perf_counter() - t0 < 30:
    pump(2)
pump(10)
im = w.trace.images[lane.uid]
ok(tuple(np.round(im.levels, 0)) == (-120, -80), f"voie TF : niveaux de couleur imposés {im.levels}")
clean(w)
w.close()

# --- données réelles
w2 = MainWindow()
w2.resize(1600, 1000)
w2.show()
w2.open_file(real)
pump(30)
d1 = next(l for l in w2.ctx.lanes if l.name == "D1")
row = NavRow(kind="tf", spec=d1.traces[0].spec, name="D1")
row.tf.update(method="multitaper", step=4.0, fmax=30.0)
w2.nav.set_rows([row.to_json()])
print(f"PA D1 multitaper nuit entière : {wait_rows(w2.nav):.1f} s")
w2.nav.set_rows([])
w2.grab().save(os.path.join(out, "fulltf_real.png"))
clean(w2)
w2.close()
