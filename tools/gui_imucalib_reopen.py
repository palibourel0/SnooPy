"""Off-screen check: reopening Tools > IMU calibration shows the open recording's data with the
applied calibration, and the reference rotation in the 3D view.
Usage: python tools/gui_imucalib_reopen.py <empty work folder>  (synthetic data only)."""
import os
import shutil
import sys
from datetime import datetime

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton  # noqa: E402

from snoopy.io.exp import format_tstart, write_exp_v2  # noqa: E402

work = sys.argv[1]
shutil.rmtree(work, ignore_errors=True)
os.makedirs(os.path.join(work, "Bin"))
fs, n = 50.0, 50 * 1200
rng = np.random.default_rng(0)
u = rng.normal(size=(n // 250, 3))
u /= np.linalg.norm(u, axis=1, keepdims=True)
g = np.repeat(u, 250, 0)                                 # 5 s still in each of 240 orientations
raw = g @ np.array([[1.07, 0.02, 0], [0, 0.95, 0.03], [0.01, 0, 1.02]]).T + [0.05, -0.08, 0.03]
raw += rng.normal(scale=0.003, size=raw.shape)
raw.astype("<f4").tofile(os.path.join(work, "Bin", "IMU.bin"))
exp = os.path.join(work, "s.exp")
write_exp_v2(exp, [{"Name": "IMU", "SamplingRate": fs, "AcquisitionType": "float32", "NbChan": 3,
                    "Files": [{"FileName": os.path.join("Bin", "IMU.bin"),
                               "TStart": format_tstart(datetime(2026, 1, 1, 12).astimezone())}],
                    "Channels": [{"Name": f"Acc{a}", "Unit": "g", "AcquisitionRangeMax": 4} for a in "XYZ"]}])
st = QSettings("SnooPy", "SnooPy")
saved = {k: st.value(k) for k in st.allKeys()}
app = QApplication([])
ok = True


def check(c, what):
    global ok
    ok &= bool(c)
    print(("OK   " if c else "FAIL ") + what, flush=True)


try:
    from snoopy.gui import mainwindow as mw
    from snoopy.gui import theme
    theme.apply(app)
    mw.MainWindow._add_recent = lambda *a, **k: None
    mw.MainWindow.save_session = lambda *a, **k: None
    QMessageBox.information = staticmethod(lambda *a, **k: None)
    w = mw.MainWindow()
    w.open_file(exp)
    app.processEvents()
    ctx = w.ctx
    from snoopy.plugins.imucalib import calib as C
    from snoopy.plugins.imucalib.dialog import ImuCalibrationDialog
    acc = [c for c in ctx.rec.channels if c.name.startswith("Acc")]
    res = C.calibrate_recording(acc, None, None, source="file")
    d = ImuCalibrationDialog(ctx, w)
    d.cals = {"acc": res["acc"]}
    d.orient = C.reference_orientation(d.cals, lambda cal: acc, 2.5, "level", exp)
    d.apply_to_open()
    check(any(l.name == "AccX cal" for l in ctx.lanes), "calibration applied (AccX cal)")
    d.close()
    d2 = ImuCalibrationDialog(ctx, w)               # REOPEN
    d2.show()
    app.processEvents()
    pts = d2.points.get("acc")
    check("acc" in d2.cals and pts is not None and len(pts) > 100,
          f"reopened: calibration + {0 if pts is None else len(pts)} data points of the open recording")
    nrm = np.linalg.norm(d2.cals["acc"].apply(pts), axis=1)
    check(abs(np.median(nrm) - 1) < 0.01, f"points corrected onto the unit sphere (median norm {np.median(nrm):.4f})")
    check(d2.orient is not None and d2.show_ref3.isEnabled(), "reference rotation reloaded, 3D option enabled")
    d2.tabs.setCurrentIndex(1)
    app.processEvents()
    try:
        d2.show_ref3.setChecked(True)
        d2._plot3d()
        d2.show_ref3.setChecked(False)
        d2._plot3d()
        check(d2._gl_mod is None or len(d2._gl_items) > 0, "3D view drawn in sensor and reference frames")
    except Exception as e:  # noqa: BLE001
        check(False, f"3D view: {e!r}")
    check("médiane par seconde" in d2.msg.text() or "median per second" in d2.msg.text(), "message says all the data are plotted")
    # check chosen data with the current calibration (period 0-5 min), no recomputation
    before = [list(r) for r in d2.cals["acc"].matrix]
    d2.t1.setValue(5.0)
    d2.check_data()
    pts2 = d2.points.get("acc")
    check(pts2 is not None and 0 < len(pts2) < len(pts), f"check on 0-5 min: {0 if pts2 is None else len(pts2)} points")
    check(d2.cals["acc"].matrix == before, "calibration not recomputed by the check")
    check("acc" in d2.msg.text().lower() or "écart" in d2.msg.text() or "deviation" in d2.msg.text(),
          "check message gives the deviation: " + d2.msg.text()[:90])
    # non-modal window: the main window stays usable, the reference time follows the cursor
    from snoopy.plugins.imucalib.dialog import calibration_dialog
    d2.close()
    d3 = calibration_dialog(ctx, w)
    app.processEvents()
    check(d3.isVisible() and not d3.isModal(), "calibration window is non-modal")
    check(calibration_dialog(ctx, w) is d3, "menu again: same window brought to front")
    ctx.cursorMoved.emit(123.5)
    check(abs(d3.ref_t.value() - 123.5) < 1e-6, "reference time follows the main window's cursor")
    d2 = d3
    # 3D orientation: no reference position any more (only in the calibration); old ref dropped
    from snoopy.plugins.imu3d import panel as P3
    from snoopy.plugins.imu3d import state as S3
    from snoopy.plugins.imu3d.dialog import OrientationDialog
    api = w.plugins.api_for("imu3d")
    st3 = S3.state(api)
    st3["ref"] = {"t": 1.0, "mode": "full", "C": np.eye(3).tolist()}
    st3 = S3.ensure_defaults(api)
    check("ref" not in st3, "old 3D reference dropped from the recording's settings")
    od = OrientationDialog(api, w)
    od.show()
    app.processEvents()
    from PySide6.QtWidgets import QGroupBox, QPushButton as QPB
    titles = [g.title() for g in od.findChildren(QGroupBox)]
    buttons = [b_.text() for b_ in od.findChildren(QPB)]
    check(not any("référence" in t.lower() or "reference" in t.lower() for t in titles + buttons),
          f"3D settings without reference: {titles}")
    od.accept()
    check(all(l.traces[0].spec["p"].get("C") is None for l in S3.angle_lanes(api)), "new angle channels without C")
    keys = [co.currentData() for co in d2.combos["acc"]]
    check(keys == ["IMU/AccX", "IMU/AccY", "IMU/AccZ"], f"channel choices keyed by group/channel: {keys}")
finally:
    st.clear()
    for k, v in saved.items():
        st.setValue(k, v)
    st.sync()
    print("end" if ok else "end (FAILURES)", flush=True)
    os._exit(0)
