"""Taux (fréquence cardiaque, respiratoire) : franchissement de seuil et intervalle entre pics."""
import numpy as np

from snoopy.core.derived import (_apply_process, _pad_samples, crossings, peak_interval, process_label,
                                 robust_threshold)

FS = 500.0


def _ecg(bpm=360.0, dur=30.0, noise=0.02, seed=0):
    """Train de pics étroits (battements) + bruit."""
    t = np.arange(0, dur, 1 / FS)
    x = np.random.default_rng(seed).normal(size=len(t)) * noise
    for b in np.arange(0.05, dur, 60.0 / bpm):
        x += np.exp(-0.5 * ((t - b) / 0.004) ** 2)
    return x


def test_crossing_rate_bpm_and_refractory():
    x = _ecg()
    r = _apply_process("xrate", {"thr": 0.5, "dir": 1, "dead": 50, "win": 10, "unit": "min"}, x, FS)
    assert abs(np.median(r[int(6 * FS):int(24 * FS)]) - 360) < 10
    hz = _apply_process("xrate", {"thr": 0.5, "dead": 50, "win": 10, "unit": "hz"}, x, FS)
    assert abs(np.median(hz[int(6 * FS):int(24 * FS)]) - 6.0) < 0.2
    # bruit autour du seuil : sans période réfractaire, plusieurs passages par battement
    y = np.sin(2 * np.pi * 1.0 * np.arange(0, 10, 1 / FS))
    y += np.where(np.arange(len(y)) % 2, 0.05, -0.05)
    assert len(crossings(y, 0.0, 1, 0.0, FS)) > 20
    assert len(crossings(y, 0.0, 1, 0.6, FS)) == 11     # la période réfractaire seule s'accroche au bruit du flanc descendant
    assert len(crossings(y, 0.0, 1, 0.0, FS, hyst=0.2)) == 10    # hystérésis : un passage par cycle
    assert np.array_equal(crossings(-y, 0.0, -1, 0.0, FS, 0.2), crossings(y, 0.0, 1, 0.0, FS, 0.2))   # vers le bas


def test_peak_interval_beat_by_beat():
    x = _ecg(bpm=300.0)
    y = peak_interval(x, FS, 0.5, 1, 100, 2.0, "min")
    ok = np.isfinite(y)
    assert ok.mean() > 0.95 and np.allclose(y[ok], 300, atol=3)
    s = peak_interval(x, FS, 0.5, 1, 100, 2.0, "s")
    assert np.allclose(s[np.isfinite(s)], 0.2, atol=0.003)
    x[int(10 * FS):int(15 * FS)] = 0.0                            # signal perdu : pas de valeur
    z = peak_interval(x, FS, 0.5, 1, 100, 2.0, "min")
    assert np.isnan(z[int(12 * FS)])
    neg = peak_interval(-_ecg(bpm=300.0), FS, -0.5, -1, 100, 2.0, "hz")
    assert np.allclose(neg[np.isfinite(neg)], 5.0, atol=0.05)


def test_labels_pad_threshold():
    assert process_label("xrate", {"thr": 2e-4, "dir": 1, "win": 10}) == "Rate ↑200µ 10s"
    assert process_label("ipi", {"thr": -1e-3, "sign": -1}) == "IPI −-1m"
    assert process_label("xrate", {"thr": 0.0, "win": 10}) == "Rate ↑0 10s"
    assert _pad_samples("ipi", {"max": 5}, 100) >= 500
    x = np.random.default_rng(1).normal(size=10000)
    assert abs(robust_threshold(x, 3, with_sd=True)[1] - 1) < 0.05
    assert abs(robust_threshold(x, 3) - 3) < 0.15 and abs(robust_threshold(x, 3, -1) + 3) < 0.15


def test_derived_channel_chunks():
    """Lecture par morceaux = calcul sur tout le signal (marge suffisante)."""
    from snoopy.core.derived import DerivedGroup
    from snoopy.io.base import Channel, Group, Segment
    x = _ecg(dur=60.0).astype(np.float32)

    class G(Group):
        def read_raw(self, ch, s0, s1, step=1):
            return x[s0:s1:step][:, None] if not np.isscalar(ch) else x[s0:s1:step]
    g = G("src", FS, 1, "float32")
    g.segments = [Segment("", 0, len(x), None)]
    c = Channel("ECG", g, 0, "V", 1.0, 0.0)
    g.channels.append(c)
    for op, p in (("ipi", {"thr": 0.5, "sign": 1, "dist": 100, "max": 2, "unit": "min"}),
                  ("xrate", {"thr": 0.5, "dir": 1, "dead": 50, "win": 5, "unit": "min"})):
        spec = {"op": op, "args": [{"op": "ch", "key": "src/ECG"}], "p": p}
        d = DerivedGroup(spec, [c])
        full = d.read_raw(0, 0, len(x))
        part = d.read_raw(0, int(20 * FS), int(30 * FS))
        assert np.allclose(full[int(20 * FS):int(30 * FS)], part, equal_nan=True)


def test_rate_menu_and_dialog(tmp_path, monkeypatch):
    """Clic droit ▸ Taux : les deux entrées créent une voie, réglée en direct ; Annuler la retire."""
    import os
    import sys
    from datetime import datetime
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
    sys.path.insert(0, os.path.dirname(__file__))
    from PySide6.QtWidgets import QApplication, QMenu
    QApplication.instance() or QApplication([])
    from test_tracks import _make_rec
    from snoopy.gui import livedlg, process
    from snoopy.gui.context import AppContext
    from snoopy.gui.mainwindow import build_lanes
    ctx = AppContext()
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 10)], dur_s=120)
    ctx.open(rec, build_lanes(rec))
    ctx.set_view(0, 30)
    src = ctx.lanes[0]
    seen = []

    def fake_run(d):
        seen.append(d)
        if d.op == "xrate":
            d.thr.setText("0.001")
            d.hyst.setText("0.0005")
            d.win.setValue(5.0)
            d.unit.setCurrentIndex(d.unit.findData("hz"))
            d._auto()
            d.accept()
        else:
            d.reject()
    monkeypatch.setattr(livedlg, "run_dialog", fake_run)
    m = QMenu()
    process.fill_rate_menu(m, ctx, [src])
    acts = [a for a in m.actions() if a.text()]
    assert len(acts) == 2
    n0 = len(ctx.lanes)
    acts[0].trigger()                                       # franchissement de seuil : gardée
    assert len(ctx.lanes) == n0 + 1
    lane = ctx.lanes[ctx.lanes.index(src) + 1]
    sp = lane.traces[0].spec
    assert sp["op"] == "xrate" and sp["p"]["unit"] == "hz" and sp["p"]["win"] == 5.0 and sp["p"]["hyst"] >= 0
    assert lane.traces[0].channel.unit == "Hz"
    y = lane.traces[0].channel.read(0, 1000)
    assert np.isfinite(y).all() and (y >= 0).all()
    acts[1].trigger()                                       # intervalle entre pics : Annuler -> retirée
    assert len(ctx.lanes) == n0 + 1 and len(seen) == 2
    process.rate_lanes(ctx, [lane], "xrate")                # sur une voie de taux : ses réglages
    assert len(ctx.lanes) == n0 + 1 and len(seen) == 3
