"""Off-screen check of File ▸ Import signals ▸ Time-stamped CSV file (new group): synthetic .exp,
CSV copied / written in the work folder, conversion, new group, reopen. QSettings saved and
restored. Usage: python tools/gui_csv_import.py <work folder> [csv to copy]"""
import os
import shutil
import sys
import time
from datetime import datetime, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np  # noqa: E402
from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from snoopy.gui import mainwindow as mw  # noqa: E402
from snoopy.gui import theme  # noqa: E402
from snoopy.io.exp import format_tstart, write_exp_v2  # noqa: E402

work = sys.argv[1]
shutil.rmtree(work, ignore_errors=True)
os.makedirs(os.path.join(work, "Bin"))
start = datetime(2024, 10, 7, 15, 0, 0).astimezone()
FS, DUR = 100, 3600
np.zeros((FS * DUR, 1), "<i2").tofile(os.path.join(work, "Bin", "A.bin"))
exp = os.path.join(work, "synth.exp")
write_exp_v2(exp, [{"Name": "EPHY", "SamplingRate": FS, "AcquisitionType": "int16", "NbChan": 1,
                    "Files": [{"FileName": os.path.join("Bin", "A.bin"), "TStart": format_tstart(start)}],
                    "Channels": [{"Name": "EEG", "Unit": "V", "AcquisitionRangeMax": 0.0128}]}])
csv = os.path.join(work, "collar.csv")
if len(sys.argv) > 2:
    shutil.copy(sys.argv[2], csv)
else:                                       # 2 header lines (comment + names), steps 30 then 33 ms
    with open(csv, "w") as f:
        f.write("# logger 6934\ntimestamp,x,y,z\n")
        t = datetime(2024, 10, 7, 15, 13, 31)
        for i in range(20000):
            f.write(f"{t:%Y-%m-%d %H:%M:%S.%f},{1682 + i % 5},{1853},{1775 - i % 3}\n")
            t += timedelta(milliseconds=30 if i < 10000 else 33)

st = QSettings("SnooPy", "SnooPy")
saved = {k: st.value(k) for k in st.allKeys()}
app = QApplication([])
theme.apply(app)
mw.MainWindow._add_recent = lambda *a, **k: None
ok = lambda c, m: print(("OK   " if c else "FAIL ") + m)  # noqa: E731
try:
    w = mw.MainWindow()
    w.resize(1400, 900)
    w.show()
    # no recording open: the "new recording" entry is enabled and creates the .exp
    from snoopy.plugin import PluginAPI
    from snoopy.plugins.csvsignals import CsvSignalsPlugin
    from snoopy.plugins.csvsignals.dialog import CsvImportDialog
    ok(w.ctx.rec is None, "no recording open")
    d0 = CsvImportDialog(PluginAPI(w.plugins, CsvSignalsPlugin()), csv, w, new=True)
    d0.show()
    if os.environ.get("SHOT"):
        app.processEvents()
        d0.grab().save(os.environ["SHOT"])
    d0._run()
    t0 = time.time()
    while d0.isVisible() and time.time() - t0 < 60:
        app.processEvents()
        time.sleep(0.02)
    for _ in range(20):
        app.processEvents()
    r0 = w.ctx.rec
    ok(r0 is not None and os.path.basename(r0.path) == "collar.exp" and len(r0.groups) == 1,
       f"new recording created and opened: {r0 and r0.path}, start {r0 and r0.start}, "
       f"{r0 and [c.name for c in r0.groups[0].channels]}")
    w.open_file(exp)
    for _ in range(20):
        app.processEvents()
    api = PluginAPI(w.plugins, CsvSignalsPlugin())
    api.save_current = lambda: True                           # (synthetic recording, nothing to ask)
    d = CsvImportDialog(api, csv, w)
    names = [d.chans.item(r, 2).text() for r in range(d.chans.rowCount())]
    ok(d.header.value() == (2 if len(sys.argv) <= 2 else 1) and d.tcol.currentData() == 0
       and d.tkind.currentData() == "datetime" and names == ["x", "y", "z"],
       f"detected: {d.header.value()} header line(s), time column 1, channels {names}, {d.fs.value():.3f} Hz")
    ok("recouvre" in d.span.text() or "overlaps" in d.span.text(), d.span.text())
    d.chans.item(1, 0).setCheckState(Qt.Unchecked)            # import x and z only
    d.chans.item(2, 3).setText("raw")
    d.name.setText("Collar")
    d.m_resample.setChecked(True)                             # first import: resampled (no time file)
    d.show()
    d._run()
    t0 = time.time()
    while d.isVisible() and time.time() - t0 < 60:
        app.processEvents()
        time.sleep(0.02)
    for _ in range(20):
        app.processEvents()
    rec = w.ctx.rec
    g = next((g for g in rec.groups if g.name == "Collar"), None)
    ok(g is not None and [c.name for c in g.channels] == ["x", "z"], f"new group: {g and [c.name for c in g.channels]}")
    if g is not None:
        seg = g.segments[0]
        ok(abs(g.fs - d.fs.value()) < 1e-6 and seg.tstart is not None,
           f"{g.fs:.3f} Hz, start {seg.tstart}, {sum(s.n_samples for s in g.segments)} samples, "
           f"{len(g.segments)} file(s)")
        ok(os.path.normcase(os.path.abspath(os.path.dirname(seg.path))) == os.path.normcase(os.path.abspath(os.path.join(work, "Bin"))), "written in the existing Bin/ of the .exp")

    # second import of the same file, keeping the original instants (time file)
    d2 = CsvImportDialog(api, csv, w)
    st_txt = d2.stab.text()
    ok(("variable" in st_txt) and d2.m_keep.isChecked(), f"stability shown, keep-times advised: {st_txt[:140]}")
    d2.name.setText("Collar raw")
    d2.show()
    d2._run()
    t0 = time.time()
    while d2.isVisible() and time.time() - t0 < 60:
        app.processEvents()
        time.sleep(0.02)
    for _ in range(20):
        app.processEvents()
    rec = w.ctx.rec
    g2 = next((g for g in rec.groups if g.name == "Collar raw"), None)
    seg2 = g2.segments[0] if g2 is not None and g2.segments else None
    ok(seg2 is not None and seg2.time_path.endswith(".time") and seg2.n_raw == 20000,
       f"time file kept: {seg2 and os.path.basename(seg2.time_path)}, {seg2 and seg2.n_raw} stored samples, "
       f"{seg2 and seg2.n_samples} on the {g2 and g2.fs:.3f} Hz grid")
    if seg2 is not None:
        g1 = next(g for g in rec.groups if g.name == "Collar")
        a1 = g1.read_raw([0], 0, g1.n_samples)[:, 0]
        a2 = g2.read_raw([0], 0, g2.n_samples)[:, 0]
        n = min(len(a1), len(a2))
        ok(np.nanmax(np.abs(a1[:n] - a2[:n])) < 1e-3, "same signal as the resampled import (read through the time file)")
        from snoopy.gui.recinfo import RecordingInfoDialog
        ri = RecordingInfoDialog(w.ctx, w) if True else None
        r2 = [r for r in range(ri.groups.rowCount()) if ri.groups.item(r, 0).text() == "Collar raw"][0]
        r1 = [r for r in range(ri.groups.rowCount()) if ri.groups.item(r, 0).text() == "Collar"][0]
        ok(ri.groups.item(r2, 7).text() in ("Fichier de temps", "Time file")
           and ri.groups.item(r1, 7).text() in ("Fréquence fixe", "Fixed rate"),
           f"recording information: {ri.groups.item(r1, 7).text()} / {ri.groups.item(r2, 7).text()}")
        # pyramid (overview index) built through the time file
        from snoopy.core.pyramid import Pyramid
        pyr = Pyramid(g2)
        ok(pyr.ready or pyr.build() or g2.n_samples < 2 * 1024, "overview index builds through the time file")
    print("end")
finally:
    st.clear()
    for k, v in saved.items():
        st.setValue(k, v)
    st.sync()
    sys.stdout.flush()
    os._exit(0)
