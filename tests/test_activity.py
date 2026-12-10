"""Détection de l'activité : mesure de l'accéléromètre, seuil appris sur le bruit de fond,
événements, plusieurs seuils, secondes inactives (référence de la normalisation)."""
import numpy as np
import pytest

pytest.importorskip("sklearn")

from snoopy.plugins.activity import detect as D  # noqa: E402


class _Ch:
    def __init__(self, name, x, fs):
        self.name, self.x, self.fs, self.n_samples = name, x, fs, len(x)

    def read(self, a, b):
        return self.x[a:b]


class _Grp:
    def __init__(self, chans):
        self.channels = chans


class _Rec:
    def __init__(self, chans, dur):
        self.groups = [_Grp(chans)]
        self.duration = dur


MOVES = [(100.0, 103.0), (400.0, 400.5), (900.0, 960.0), (1500.0, 1500.3)]


def _rec(seed=0):
    fs, dur = 100.0, 1800.0
    rng = np.random.default_rng(seed)
    n = int(fs * dur)
    t = np.arange(n) / fs
    chans = []
    for k, ax in enumerate("XYZ"):
        x = (1.0 if ax == "Z" else 0.0) + 0.002 * rng.normal(size=n)       # gravité + bruit du capteur
        for a, b in MOVES:
            m = (t >= a) & (t < b)
            x[m] += 0.08 * rng.normal(size=m.sum())                          # mouvement (large bande)
        chans.append(_Ch(f"Acc{ax}", x, fs))
    chans.append(_Ch("EMG", 0.01 * rng.normal(size=n), fs))
    return _Rec(chans, dur)


def test_detect_movements():
    rec = _rec()
    ev, info = D.detect(rec, D.ActivityParams(source="acc", sensitivity=3, merge_s=0.5, min_s=0.1))
    assert len(ev) == len(MOVES)
    for (a, b), (ta, tb) in zip(ev, MOVES):
        assert abs(a - ta) <= 1.0 and abs(b - tb) <= 1.0      # VeDBA : moyenne glissante de 2 s retirée
    assert info["acc"]["threshold"] > info["acc"]["noise_mean"]
    # mesure = VeDBA moyenne (g) : au repos, le bruit du capteur ; en mouvement, ~ la norme du mouvement
    v = 10 ** D.measure(rec, "acc")["acc"]
    assert 0.002 < np.median(v) < 0.006 and 0.1 < np.median(v[9100:9500]) < 0.16
    # voies choisies : un autre jeu d'axes (ici l'EMG à la place de X) change la mesure
    ch = [c for g in rec.groups for c in g.channels]
    alt = D.measure(rec, "acc", chans=([ch[3], ch[1], ch[2]], None))["acc"]
    assert not np.allclose(alt, D.measure(rec, "acc")["acc"])
    assert info["acc"]["threshold"] > info["acc"]["noise_mean"]
    # fenêtre de la VeDBA réglable : plus courte, moins de mouvement lent gardé
    short = D.measure(rec, "acc", vedba_win=0.5)["acc"]
    assert not np.allclose(short, D.measure(rec, "acc")["acc"])
    assert D.ActivityParams.from_dict({"vedba_win": 0.5}).vedba_win == 0.5


def test_several_thresholds_and_manual():
    rec = _rec()
    meas = D.measure(rec, "acc")
    res = D.detect_multi(rec, D.ActivityParams(source="acc"), [2, 5, 50], meas=meas)
    assert [s for s, _e, _i in res] == [2.0, 5.0, 50.0]
    assert len(res[0][1]) >= len(res[2][1])                     # plus sensible : au moins autant
    thr = res[0][2]["acc"]["threshold"]
    ev, _ = D.detect(rec, D.ActivityParams(source="acc"), meas=meas, thresholds={"acc": thr})
    assert ev == res[0][1]                                      # seuil à la main = même résultat
    assert D.track_name(3, False) == "Activity" and D.track_name(3, True) == "Activity (sensitivity 3)"
    assert D.track_name(2, True, "Rat 1 movements") == "Rat 1 movements (sensitivity 2)"


def test_per_second_and_inactive():
    ev = [(1.5, 2.2), (10.0, 10.05)]
    ps = D.per_second(ev, 12)
    assert np.isclose(ps[1], 0.5) and np.isclose(ps[2], 0.2) and np.isclose(ps[10], 0.05) and ps[0] == 0
    ina = D.inactive_seconds(ev, 30, smooth_s=2.0)
    assert not ina[0] and ina[5] is np.True_ or ina[5]
    assert not ina[3] and ina[6] and not ina[8] and not ina[12] and ina[13]
    assert D.events_from_mask(np.array([1, 1, 0, 1, 0, 0, 0, 0, 1], bool), 0.1, merge_s=0.15, min_s=0.1) == \
        [(0.0, 0.4), (0.8, 0.9)]


def test_dialog_channels_name_distribution(tmp_path, monkeypatch):
    """Fenêtre : voies X, Y, Z choisies à la main, distribution en VeDBA (axe log en g, % du temps),
    piste créée sous le nom donné, un seul type « Movement »."""
    import os
    import sys
    from datetime import datetime
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
    sys.path.insert(0, os.path.dirname(__file__))
    from PySide6.QtWidgets import QApplication, QMessageBox
    QApplication.instance() or QApplication([])
    from test_tracks import _make_rec
    from snoopy.core.derived import channel_key
    from snoopy.gui.context import AppContext
    from snoopy.gui.mainwindow import build_lanes
    from snoopy.plugins.activity.dialog import ActivityDialog
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    ctx = AppContext()
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 10)], dur_s=300)
    ctx.open(rec, build_lanes(rec))
    d = ActivityDialog(ctx)
    chans = [c for g in rec.groups for c in g.channels]
    chans = [chans[0], chans[1], chans[0]]                 # (enregistrement d'essai : 2 voies)
    for ax, c in zip("XYZ", chans):
        cb = d.ch_box[ax]
        cb.setCurrentIndex(cb.findData(channel_key(c)))
    d.source.setCurrentIndex(d.source.findData("acc"))
    assert d.channels()[0] == chans
    assert "2 s" in d.how.text() and "0.1 s" in d.how.text()
    d.vwin.setValue(1.0)
    assert "1 s" in d.how.text() and d.params().vedba_win == 1.0
    d.name.setText("My movements")
    d.sens.setText("3")
    d._measure()
    assert d.meas is not None and "acc" in d.meas
    assert "VeDBA" in d.plot.getPlotItem().getAxis("bottom").labelText
    assert d.plot.getPlotItem().ctrl.logXCheck.isChecked()
    d._create()
    t = next(t for t in rec.tracks if t.name == "My movements")
    assert [s.label for s in t.states] == ["Movement"]


def test_parse_values_decimal_comma():
    from snoopy.plugins.activity.dialog import parse_values
    assert parse_values("0,04") == [0.04]
    assert parse_values("0,04; 0,1") == [0.04, 0.1]
    assert parse_values("2, 3, 5") == [2.0, 3.0, 5.0]
    assert parse_values("0.02 0.05") == [0.02, 0.05]


def test_cancel_accepts_threading_event():
    """Le scorage automatique passe son drapeau d'arrêt (threading.Event) : accepté comme une
    fonction ; levé, le calcul s'arrête sans erreur de type."""
    import threading
    rec = _rec()
    ev = threading.Event()
    m = D.measure(rec, "acc", cancel=ev)
    assert len(m["acc"]) > 0
    ev.set()
    try:
        D.measure(rec, "acc", cancel=ev)
    except TypeError as e:                       # l'ancien bug : 'Event' object is not callable
        raise AssertionError(e)
    except Exception:                            # noqa: BLE001  (arrêt demandé : n'importe quelle sortie propre)
        pass
