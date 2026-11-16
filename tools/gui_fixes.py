"""Test hors écran des correctifs (éditeur d'état, couleurs TF, redessin immédiat,
bandes empilées, hypnogramme du navigateur). Rien n'est enregistré.
Usage : python tools/gui_fixes.py <exp> <dossier sortie>"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402
from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pysleep.gui import process as P  # noqa: E402
from pysleep.gui import theme  # noqa: E402
from pysleep.gui.mainwindow import MainWindow  # noqa: E402
from pysleep.gui.scoring import NewTrackDialog, StateDialog  # noqa: E402

exp, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
st = QSettings("PySleep", "PySleep")
backup = {k: st.value(k) for k in ("nav/hyp_colors", "nav/hyp_steps", "nav/events", "nav/files", "nav/videos",
                                   "amp_unit", "score/style", "score/band_px", "score/shade_pct", "language",
                                   "show_details", "right_scale", "opengl", "lane_label_px")}
app = QApplication([])
theme.apply(app)
ok = lambda c, m: print(("OK   " if c else "ÉCHEC ") + m)  # noqa: E731


def pump(n=20):
    for _ in range(n):
        app.processEvents()


w = MainWindow()
w.resize(1700, 1050)
w.show()
w.open_file(exp)
pump(40)
ctx, sc = w.ctx, w.ctx.scoring

# ---- éditeur d'état
t = NewTrackDialog(sc, w).create()
pump()
aw = next(s for s in t.states if s.label == "Wake")
t.values[:600] = aw.code
d = StateDialog(t, aw, w)
d.code.setValue(10)
d.label.setText("Active wake")
d.key.setText("a")
d._col = "#ff00aa"
d._ok()
ok(aw.code == 10 and aw.key == "a" and aw.label == "Active wake" and aw.color == "#ff00aa",
   f"état modifié : code {aw.code}, touche « {aw.key} », nom « {aw.label} », couleur {aw.color}")
ok(int(t.values[0]) == 10 and not np.any(t.values == 1), "époques déjà scorées converties vers le nouveau code 10")
n2 = next(s for s in t.states if s.label == "N2")
d2 = StateDialog(t, n2, w)
d2.key.setText("a")
d2._ok()
ok(n2.key != "a" and "a" in d2.msg.text(), f"touche en double refusée : « {d2.msg.text()} »")
d3 = StateDialog(t, n2, w)
d3.code.setValue(10)
d3._ok()
ok(n2.code != 10 and d3.msg.text(), f"code en double refusé : « {d3.msg.text()} »")
w.trace.set_window(30)
ctx.set_view(t.origin + 7200, t.origin + 7230)
ctx.set_cursor(t.origin + 7201)
w.trace.setFocus()
pump()
c0 = ctx.cursor
QTest.keyClick(w.trace, Qt.Key_A)
pump()
ok(t.value_at(c0) == 10, "touche a -> code 10 (Active wake) scoré")
w.docks["ScoringPanel"].setFloating(True)
d0 = w.docks["ScoringPanel"]
d0.activateWindow(); pump()
ok(w._scoring_target(d0.widget()), "panneau Scoring détaché : touches de scorage acceptées")
w.docks["ScoringPanel"].setFloating(False)

# ---- couleurs TF par voie
L = {l.name: l for l in ctx.lanes}
ctx.set_selected([L["eegfl"]])
for l in ctx.lanes:
    l.visible = l.name in ("eegfl", "emg", "eegfr")
tf_lane = P.new_lane_from(ctx, L["eegfl"].traces[0].spec, L["eegfl"], "TF eegfl", mode="tf", height=3.0)
tf_lane.tf = dict(P.TF_DEFAULT)
ctx.channelsChanged.emit()
t1 = time.perf_counter()
while (w.trace.tf_pending or tf_lane.uid not in w.trace.tf) and time.perf_counter() - t1 < 60:
    pump(2)
    time.sleep(0.02)
pump()
n_lanes = len(ctx.lanes)
from pysleep.gui import livedlg  # noqa: E402
livedlg.run_dialog = lambda d: d.reject()            # simule « Annuler » dans le dialogue de réglages
P.add_tf(ctx, [tf_lane], w)
ok(len(ctx.lanes) == n_lanes, "Time-frequency (channel) sur une voie TF : réglage, pas de nouvelle voie")
cd = livedlg.TFLaneDialog(ctx, [tf_lane], w.trace, w)
cd.cmap.setCurrentText("viridis")
cd.auto.setChecked(False)
cd.vmin.setValue(-130)
cd.vmax.setValue(-90)
pump()
im = w.trace.images[tf_lane.uid]
ok(tf_lane.tf["cmap"] == "viridis" and list(np.round(im.levels)) == [-130, -90],
   f"couleurs appliquées en direct : {tf_lane.tf['cmap']}, niveaux {im.levels}")
ok(tf_lane.uid not in w.trace.tf_pending, "changer la palette ne relance pas le calcul TF")

# ---- redessin immédiat lors d'un saut (pas d'image intermédiaire vide)
ctx.set_view(t.origin + 50000, t.origin + 50030)          # PAS de processEvents
covered = []
for l in ctx.visible_lanes():
    if l.mode != "line":
        continue
    b = w.trace.bufs.get(l.traces[0].uid)
    covered.append(b is not None and b.lo <= ctx.t0 and b.hi >= ctx.t1)
ok(all(covered), f"après un saut de vue, toutes les voies sont déjà redessinées ({len(covered)} voies)")
pump()
w.grab().save(os.path.join(out, "fix_lanes.png"))

# ---- hypnogramme du navigateur via les réglages
from pysleep.gui.dialogs import SettingsDialog  # noqa: E402
sd = SettingsDialog(w)
sd.hyp.setCurrentIndex(sd.hyp.findData("steps"))
sd.save()
ctx.settingsChanged.emit()
pump()
ok(not w.nav.opt("hyp_colors") and w.nav.opt("hyp_steps"), "réglage avancé : hypnogramme chiffré seul dans le navigateur")

for k, v in backup.items():
    if v is None:
        st.remove(k)
    else:
        st.setValue(k, v)
for x in sc.tracks:
    x.dirty = False
ctx.rec._tracks_meta_changed = False
ctx.rec.tracks.clear()
