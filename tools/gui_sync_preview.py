"""Off-screen check of the Synchronisation window: correction preview (curve over the whole source,
marks used / excluded, remaining gaps), excluded marks, linked groups fitted together, and what
follows a moved group in the navigator (overview rows of its channels, linked groups, scoring).
Synthetic data in a work folder; QSettings saved and restored.
Usage: python tools/gui_sync_preview.py <work folder>"""
import os
import shutil
import sys
from datetime import datetime, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np  # noqa: E402
from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from snoopy.core import timesync as TS  # noqa: E402
from snoopy.gui import mainwindow as mw  # noqa: E402
from snoopy.gui import theme  # noqa: E402
from snoopy.io.exp import format_tstart, new_epoch_track, write_exp_v2  # noqa: E402
from snoopy.scoring import State  # noqa: E402

work = sys.argv[1]
shutil.rmtree(work, ignore_errors=True)
os.makedirs(os.path.join(work, "Bin"))
FS, DUR = 32, 7200
SHIFT, SCALE = 5.0, 1.0002                   # clock of the logger B + C: true = start + 5 + 1.0002 × elapsed
T_A = datetime(2026, 11, 1, 22, 0, 0).astimezone()
T_B = T_A - timedelta(minutes=10)           # B / C start first: they set the recording start
rng = np.random.default_rng(0)
groups = []
for name, st, link in (("A", T_A, ""), ("B", T_B, "L1"), ("C", T_B, "L1")):
    (1000 * rng.standard_normal((FS * DUR, 1))).astype("<i2").tofile(os.path.join(work, "Bin", f"{name}.bin"))
    g = {"Name": name, "SamplingRate": FS, "AcquisitionType": "int16", "NbChan": 1,
         "Files": [{"FileName": os.path.join("Bin", f"{name}.bin"), "TStart": format_tstart(st)}],
         "Channels": [{"Name": f"{name}1", "Unit": "V", "AcquisitionRangeMax": 0.0128}]}
    if link:
        g["SyncLink"] = link
    groups.append(g)
exp = os.path.join(work, "synth.exp")
write_exp_v2(exp, groups)

st = QSettings("SnooPy", "SnooPy")
saved = {k: st.value(k) for k in st.allKeys()}
app = QApplication([])
theme.apply(app)
mw.MainWindow._add_recent = lambda *a, **k: None
# the view IS saved here (synthetic recording in the work folder): the navigator rows are restored
# after the reopen that follows a group resync, as in real use
ok = lambda c, m: print(("OK   " if c else "FAIL ") + m)  # noqa: E731


def pump(n=10):
    for _ in range(n):
        app.processEvents()


try:
    w = mw.MainWindow()
    w.resize(1600, 1000)
    w.show()
    w.open_file(exp)
    pump(40)
    ctx, nav = w.ctx, w.nav
    rec = ctx.rec
    hyp = new_epoch_track(rec, "Hypno", [State(0, "ND", "0", "#808080"), State(1, "Wake", "1", "#f7768e")])
    hyp.ensure_covers(rec.duration)
    ctx.tracksChanged.emit()
    w.save_scoring()
    pump()
    a_start = rec.groups[0].segments[0].start_sample / FS

    # marks: the same events seen in A (true clock) and in B or C (drifting logger clock)
    events = [T_A + timedelta(seconds=s) for s in (300, 2000, 4000, 6500)]
    mk = []
    for j, e in enumerate(events):
        key = "group:B" if j % 2 == 0 else "group:C"
        i = int(round(((e - T_B).total_seconds() - SHIFT) / SCALE * FS))
        name = key.partition(":")[2]
        mk.append({"marks": {"group:A": TS.mark_for(rec, "group:A", (e - rec.start).total_seconds()),
                             key: {"file": f"{name}.bin", "i": i}}})
    # an outlier (wrong mark), to be excluded
    mk.append({"marks": {"group:A": TS.mark_for(rec, "group:A", 5000.0 + a_start),
                         "group:B": {"file": "B.bin", "i": int((5000 + 600 + 30) * FS)}}})
    ctx.sync.load(mk)
    ctx.sync.dialogRequested.emit()
    pump(10)
    dlg = w._sync_dlg
    ref = dlg.ref.currentData()
    ok(ref == "group:A", f"reference = first group ({ref})")
    for k in ("group:B", "group:C"):
        dlg._opts[k]["drift"] = True
    dlg._refresh_moves()
    pump()
    keys = [a.key for a in dlg._actions]
    main = next(a for a in dlg._actions if not a.linked_from)
    ok(set(keys) == {"group:B", "group:C"} and len(main.points) == 5,
       f"linked B + C fitted together with the marks of both ({len(main.points)} marks)")
    worst = max(abs(v) for v in main.residuals.values())
    ok(worst > 5, f"the outlier shows as a large remaining gap ({worst:.1f} s)")
    curves = [i for i in dlg.p_corr.items if hasattr(i, "xData") and i.xData is not None and len(i.xData) > 50]
    ok(len(curves) == 1, "correction curve drawn over the whole source")
    # exclude the outlier by clicking its point
    dlg._point_clicked(None, [type("P", (), {"data": lambda self: 5})()])
    pump()
    main = next(a for a in dlg._actions if not a.linked_from)
    worst = max(abs(v) for v in main.residuals.values())
    ok(ctx.sync.markers[4].get("off") and len(main.points) == 4 and worst < 1 / FS,      # marks: 1 sample resolution
       f"outlier excluded: drift {main.fit.drift_s_per_h:+.3f} s/h (true {(SCALE - 1) * 3600:+.3f}), "
       f"max gap {worst * 1000:.1f} ms")
    ok(dlg.table.item(4, 0).checkState() == Qt.Unchecked, "excluded mark unchecked in the table")
    hollow = [i for i in dlg.p_corr.items if type(i).__name__ == "ScatterPlotItem"]
    ok(len(hollow) == 2, "used and excluded marks drawn apart")
    t, c = TS.correction_curve(rec, "group:B", main.model)
    ok(abs(np.nanmin(c) - SHIFT) < 0.1 and abs(np.nanmax(c) - (SHIFT + (SCALE - 1) * DUR)) < 0.1,
       f"correction from {np.nanmin(c):.3f} s to {np.nanmax(c):.3f} s")

    # navigator: what follows a drag of B (ghost)
    from snoopy.gui.navrows import NavRow
    lane_b = next(l for l in ctx.lanes if l.name == "B1")
    rr_b = nav.insert_row(NavRow(kind="curve", spec=lane_b.traces[0].spec, name="B1", height=2))
    pump(10)
    brow = next(r for r in nav._sync_rows if getattr(r[2], "name", "") == "B")
    rects = nav._dependent_rects(brow[2], None, [(a, b) for a, b, _f in brow[3]])
    crow = next(r for r in nav._sync_rows if getattr(r[2], "name", "") == "C")
    ok(any(abs(r[2] - crow[0]) < 1e-9 for r in rects), "dragging B moves the ghost of the linked group C too")
    bb = next((top, bot) for key, top, bot in nav._blocks if key is rr_b)
    ok(any(abs(r[2] - bb[1]) < 1e-9 for r in rects), "... and the overview row of its channel")
    arow = next(r for r in nav._sync_rows if getattr(r[2], "name", "") == "A")
    rects_a = nav._dependent_rects(arow[2], None, [(a, b) for a, b, _f in arow[3]])
    hb = next((top, bot) for key, top, bot in nav._blocks if key == "hyp:Hypno")
    ok(any(abs(r[2] - hb[1]) < 1e-9 for r in rects_a), "dragging the first group moves the hypnogram ghost")

    # apply: B and C move, recording reopened; hypnogram keeps its clock time
    hyp_wall0 = rec.start + timedelta(seconds=hyp.origin)
    wall0 = rec.start + timedelta(seconds=a_start)
    dlg._apply()
    pump(30)
    rec = w.ctx.rec
    b, c_ = TS.source(rec, "group:B")[1], TS.source(rec, "group:C")[1]
    ok(abs(b.scale - SCALE) < 1e-5 and b.scale == c_.scale and abs(b.shift - c_.shift) < 1e-9,
       f"B and C resynced together (×{b.scale:.6f}, shift {b.shift:+.3f} s)")
    a_new = rec.groups[0].segments[0].start_sample / rec.groups[0].fs
    ok(abs((rec.start + timedelta(seconds=a_new) - wall0).total_seconds()) < 1 / FS,
       "group A keeps its clock time after the recording start moved")
    tr_ = next(t for t in rec.tracks if t.name == "Hypno")
    d = (rec.start + timedelta(seconds=tr_.origin) - hyp_wall0).total_seconds()
    ok(abs(d) < 1e-3, f"hypnogram (follows group A, not moved) keeps its clock time ({d:+.4f} s)")
    nb = [k for k, *_ in w.nav._blocks if not isinstance(k, str)]
    ok(len(nb) == 1 and nb[0].row.name == "B1", "overview row of B kept after the reopen")
    if nb:
        rr = nb[0]
        w.nav._draw()
        for _ in range(200):                       # pyramid of the moved group rebuilt in the background
            pump(2)
            if rr.data is not None:
                break
            w.nav.redraw_rows()
        bs = b.segments[0].start_sample / b.fs
        x = rr.data[0] if rr.data is not None else np.array([np.nan])
        ok(rr.data is not None and abs(np.nanmin(x) - bs) < 60 and abs(np.nanmax(x) - (bs + b.n_samples / b.fs)) < 60,
           f"overview row of B drawn at B's new place ({np.nanmin(x):.0f}-{np.nanmax(x):.0f} s; "
           f"B: {bs:.0f}-{bs + b.n_samples / b.fs:.0f} s)")
    print("end")
finally:
    st.clear()
    for k, v in saved.items():
        st.setValue(k, v)
    st.sync()
    sys.stdout.flush()
    os._exit(0)
