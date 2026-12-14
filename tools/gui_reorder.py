"""Off-screen check: reorder lines by dragging, in the Channels panel (the row follows the mouse,
the signals are updated once on release) and in the navigator (drag a line's name up or down:
hypnograms, event tracks, file groups...). Synthetic data; QSettings saved and restored.
Usage: python tools/gui_reorder.py <work folder> [number of channels]"""
import os
import shutil
import sys
import time
from datetime import datetime

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from snoopy.gui import mainwindow as mw  # noqa: E402
from snoopy.gui import theme  # noqa: E402
from snoopy.io.exp import format_tstart, new_epoch_track, new_event_track, write_exp_v2  # noqa: E402
from snoopy.scoring import State  # noqa: E402

work = sys.argv[1]
NCH = int(sys.argv[2]) if len(sys.argv) > 2 else 64
shutil.rmtree(work, ignore_errors=True)
os.makedirs(os.path.join(work, "Bin"))
FS, DUR = 128, 3600
rng = np.random.default_rng(0)
start = datetime(2026, 11, 1, 22, 0, 0).astimezone()
groups = []
for g in range(2):
    n = NCH // 2
    (1000 * rng.standard_normal((FS * DUR, n))).astype("<i2").tofile(os.path.join(work, "Bin", f"g{g}.bin"))
    groups.append({"Name": f"G{g}", "SamplingRate": FS, "AcquisitionType": "int16", "NbChan": n,
                   "Files": [{"FileName": os.path.join("Bin", f"g{g}.bin"), "TStart": format_tstart(start)}],
                   "Channels": [{"Name": f"C{g}_{i:02d}", "Unit": "V", "AcquisitionRangeMax": 0.0128}
                                for i in range(n)]})
exp = os.path.join(work, "synth.exp")
write_exp_v2(exp, groups)

st = QSettings("SnooPy", "SnooPy")
saved = {k: st.value(k) for k in st.allKeys()}
app = QApplication([])
theme.apply(app)
mw.MainWindow._add_recent = lambda *a, **k: None
mw.save_session = lambda *a, **k: None
ok = lambda c, m: print(("OK   " if c else "FAIL ") + m)  # noqa: E731


def pump(n=10):
    for _ in range(n):
        app.processEvents()


def mouse(widget, kind, pos, buttons=Qt.LeftButton):
    btn = Qt.LeftButton if kind != QEvent.MouseMove else Qt.NoButton
    ev = QMouseEvent(kind, QPointF(pos), QPointF(widget.mapToGlobal(pos)), btn, buttons, Qt.NoModifier)
    QApplication.sendEvent(widget, ev)


try:
    w = mw.MainWindow()
    w.save_view = lambda: None
    w.resize(1600, 1000)
    w.show()
    w.open_file(exp)
    pump(60)
    ctx, nav = w.ctx, w.nav
    rec = ctx.rec
    hyp = new_epoch_track(rec, "Hypno", [State(0, "ND", "0", "#808080"), State(1, "Wake", "1", "#f7768e")])
    hyp.ensure_covers(rec.duration)
    ev = new_event_track(rec, "Events", [State(1, "Arousal", "a", "#f7768e")])
    ev.add(100, 110, 1)
    ctx.tracksChanged.emit()
    pump(20)

    # --- Channels panel: press on a row, move the mouse down 5 rows, release
    cp = w.docks["ChannelsPanel"].widget()
    lst = cp.list
    vp = lst.viewport()
    names0 = [l.name for l in ctx.lanes]
    emitted = []
    ctx.channelsChanged.connect(lambda: emitted.append(1))
    r0 = lst.visualItemRect(lst.item(2))
    h = r0.height()
    p0 = QPoint(60, r0.center().y())
    mouse(vp, QEvent.MouseButtonPress, p0)
    t0 = time.perf_counter()
    for k in range(1, 5 * h + 1, 2):
        mouse(vp, QEvent.MouseMove, p0 + QPoint(0, k))
    dt_move = time.perf_counter() - t0
    ok(not emitted, f"live move in the list: no signal update while dragging ({1000 * dt_move:.0f} ms "
                    f"for {5 * h // 2} mouse moves)")
    ok(lst.item(7).text().endswith(names0[2]), f"the row follows the mouse: row 7 = {lst.item(7).text()}")
    mouse(vp, QEvent.MouseButtonRelease, p0 + QPoint(0, 5 * h))
    pump(10)
    names1 = [l.name for l in ctx.lanes]
    ok(len(emitted) == 1 and names1[7] == names0[2] and names1[2] == names0[3],
       f"on release: lanes reordered once ({names1[:9]})")
    # small move = click (no reorder), checkbox still works
    emitted.clear()
    p = QPoint(60, lst.visualItemRect(lst.item(4)).center().y())
    mouse(vp, QEvent.MouseButtonPress, p)
    mouse(vp, QEvent.MouseMove, p + QPoint(0, 1))
    mouse(vp, QEvent.MouseButtonRelease, p + QPoint(0, 1))
    pump()
    ok([l.name for l in ctx.lanes] == names1 and ctx.selected == [ctx.lanes[4]], "click = select, no move")
    # scroll position kept after a move at the bottom of a long list
    w.resize(1600, 600)
    pump(10)
    sb = lst.verticalScrollBar()
    sb.setValue(sb.maximum())
    pump()
    v0 = sb.value()
    last = lst.count() - 1
    p = QPoint(60, lst.visualItemRect(lst.item(last - 3)).center().y())
    mouse(vp, QEvent.MouseButtonPress, p)
    for k in range(1, 2 * h + 1, 2):
        mouse(vp, QEvent.MouseMove, p + QPoint(0, k))
    v1 = sb.value()                     # (Qt keeps the dragged row visible: may scroll a little)
    mouse(vp, QEvent.MouseButtonRelease, p + QPoint(0, 2 * h))
    pump(10)
    ok(v0 > 0 and abs(v1 - v0) <= h and sb.value() == v1,
       f"no jump of the list on release (scroll {v0} -> {v1} while dragging -> {sb.value()})")

    # --- navigator: line order
    nav.set_opt("files", True)
    pump()
    keys = [k for k, *_ in nav._blocks]
    ok(keys[:3] == ["hyp:Hypno", "steps:Hypno", "track:Events"] and keys[-2:] == ["files:G0", "files:G1"],
       f"navigator lines: {keys}")
    nav.move_block(keys.index("track:Events"), 0)                    # events on top
    keys2 = [k for k, *_ in nav._blocks]
    ok(keys2[0] == "track:Events", f"events moved to the top: {keys2}")
    nav.move_block(keys2.index("files:G1"), keys2.index("files:G0"))  # G1 above G0
    keys3 = [k for k, *_ in nav._blocks]
    ok(keys3.index("files:G1") < keys3.index("files:G0"), "file groups reordered")
    ok(any(r[2].name == "G1" for r in nav._sync_rows) and nav._sync_rows[0][2].name == "G1",
       "resync rows follow the new order")
    # drag on the label column (left axis), with pyqtgraph drag events
    from pyqtgraph.GraphicsScene.mouseEvents import MouseDragEvent

    class _Ev:                     # minimal drag event (scene positions)
        def __init__(self, y0, y, start, finish):
            self._p0, self._p, self._s, self._f = y0, y, start, finish
            self.accepted = False

        def scenePos(self):
            return self._p

        def buttonDownScenePos(self):
            return self._p0

        def isStart(self):
            return self._s

        def isFinish(self):
            return self._f

        def accept(self):
            self.accepted = True

        def button(self):
            return Qt.LeftButton
    vb = nav.vb

    def scene_y(y):
        return vb.mapViewToScene(QPointF(0, y))
    k0, top, bot = nav._blocks[-1]                                # last line -> top
    y0 = (top + bot) / 2
    ytop = nav._blocks[0][1] + 0.01
    path = np.linspace(y0, ytop, 12)
    for i, y in enumerate(path):
        e = _Ev(scene_y(y0), scene_y(y), i == 0, i == len(path) - 1)
        nav._label_drag(e)
    ok([k for k, *_ in nav._blocks][0] == k0, f"label drag: {k0} moved to the top")
    order = list(nav.order)
    # saved with the view / layout and restored
    lay = w.layout_json()
    ok(lay.get("nav_order") == order, "nav_order in the layout")
    nav.reset_order()
    ok(nav.order == [] and [k for k, *_ in nav._blocks][0] == "hyp:Hypno", "default order")
    w._apply_layout_tracks(lay)
    pump()
    ok([k for k, *_ in nav._blocks][0] == k0, "order restored from the layout")
    # timing of a navigator redraw with the new block code
    t0 = time.perf_counter()
    for _ in range(10):
        nav._draw()
    ok(True, f"navigator redraw: {100 * (time.perf_counter() - t0):.1f} ms")
    print("end")
finally:
    st.clear()
    for k, v in saved.items():
        st.setValue(k, v)
    st.sync()
    sys.stdout.flush()
    os._exit(0)
