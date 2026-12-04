"""Panneau Power spectrum : le zoom de l'utilisateur est gardé quand la vue se déplace ;
le bouton « A » revient à l'échelle automatique."""
import os
import sys
from datetime import datetime

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.dirname(__file__))


def test_spectrum_keeps_user_zoom(tmp_path, monkeypatch):
    import numpy as np
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from test_tracks import _make_rec
    from snoopy.gui.context import AppContext
    from snoopy.gui.panels import spectrum
    from snoopy.gui.panels.spectrum import SpectrumPanel
    f = np.linspace(0, 50, 201)
    monkeypatch.setattr(spectrum, "psd_channel", lambda ch, s0, s1, prm: (f, 1.0 / (1.0 + f)))
    ctx = AppContext()
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 10)], dur_s=600)
    from snoopy.gui.mainwindow import build_lanes
    ctx.open(rec, build_lanes(rec))
    p = SpectrumPanel(ctx)
    p.show()
    ctx.set_view(0, 30)
    p.update_psd()
    app.processEvents()
    vb = p.plot.getViewBox()
    vb.setRange(xRange=(2, 8), yRange=(-3, -1), padding=0)
    vb.sigRangeChangedManually.emit(vb.state["mouseEnabled"])      # comme une molette / un glissé
    ctx.set_view(100, 130)
    p.update_psd()
    (x0, x1), (y0, y1) = vb.viewRange()
    assert abs(x0 - 2) < 1e-6 and abs(x1 - 8) < 1e-6 and abs(y0 + 3) < 1e-6
    p.plot.getPlotItem().autoBtn.clicked.emit(None)                   # bouton « A »
    assert not p._manual and vb.viewRange()[0][1] > 8
    p.close()
