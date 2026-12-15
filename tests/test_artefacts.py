import csv
import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from snoopy.plugins.artefacts.detect import ArtefactParams, SHORT, check_params, detect, define_windows, write_csv  # noqa: E402
from snoopy.io.exp import format_tstart, import_track_file, load_exp, write_exp  # noqa: E402
from snoopy.scoring.tracks import EpochTrack, State  # noqa: E402

FS, FA, DUR = 128, 32, 1200
RANGE_EEG, RANGE_ACC = 0.0128, 8.0
T0 = datetime(2025, 2, 14, 12, 51, 0, 314000, tzinfo=timezone(timedelta(hours=1)))


def _bandnoise(rng, n, fs, f1, f2):
    X = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / fs)
    X[(f < f1) | (f > f2)] = 0
    x = np.fft.irfft(X, n)
    return x / x.std()


def _make_rec(tmp_path):
    rng = np.random.default_rng(3)
    n, na = DUR * FS, DUR * FA
    com = _bandnoise(rng, n, FS, 0.5, 20)
    eeg = np.stack([0.7 * com + 0.71 * _bandnoise(rng, n, FS, 0.5, 20) for _ in range(4)], 1) * 30e-6   # V
    acc = np.tile([0.0, 0.0, 1.0], (na, 1)) + 0.002 * rng.standard_normal((na, 3))                        # g
    # 1) movement 300-306 s : acc burst + large common slow EEG deflection
    a, b = 300 * FA, 306 * FA
    acc[a:b] += 0.5 * rng.standard_normal((b - a, 3))
    a, b = 300 * FS, 306 * FS
    eeg[a:b] += (600e-6 * np.sin(2 * np.pi * 1.0 * np.arange(b - a) / FS))[:, None]
    # 2) channel 3 (index 2) flat 600-700 s
    eeg[600 * FS:700 * FS, 2] = 0.0
    # 3) channel 1 saturating pop at 900 s
    eeg[900 * FS:900 * FS + 64, 1] = 1.0
    raw_e = np.clip(np.round(eeg / (RANGE_EEG / 65536)), -32768, 32767).astype("<i2")
    raw_a = np.clip(np.round(acc / (RANGE_ACC / 65536)), -32768, 32767).astype("<i2")
    raw_e.tofile(tmp_path / "ephy.bin")
    raw_a.tofile(tmp_path / "imu.bin")
    p = str(tmp_path / "rec.exp")
    ts = format_tstart(T0)
    write_exp(p, [
        {"Name": "Ephy", "SamplingRate": FS, "AcquisitionType": "int16", "NbChan": 4,
         "Files": [{"FileName": "ephy.bin", "TStart": ts}],
         "Channels": [{"Name": f"eeg{i + 1}", "Unit": "V", "AcquisitionRangeMax": RANGE_EEG} for i in range(4)]},
        {"Name": "Imu", "SamplingRate": FA, "AcquisitionType": "int16", "NbChan": 3,
         "Files": [{"FileName": "imu.bin", "TStart": ts}],
         "Channels": [{"Name": f"Acc{x}", "Unit": "g", "AcquisitionRangeMax": RANGE_ACC} for x in "XYZ"]},
    ])
    return load_exp(p)


def _hypno():
    t = EpochTrack("Hyp", [State(1, "AW"), State(3, "SWS")], epoch=5, rate=1)
    v = np.full(DUR, 3, np.int16)
    v[400:800] = 1
    t.values, t.origin = v, 0.0
    return t


def _win_at(win, t):
    return int(np.flatnonzero((win.t0 <= t) & (win.t0 + win.epoch > t))[0])


def test_windows_bout_and_grid():
    t = _hypno()
    w = define_windows(t, ArtefactParams())
    assert len(w.t0) == DUR // 5 and set(np.unique(w.state)) == {1, 3}
    v = t.values.copy()
    v[402] = 3                                    # 1 s of SWS inside wake
    t.values = v
    wb = define_windows(t, ArtefactParams())
    assert not wb.mixed.any() and len(wb.t0) < DUR // 5      # bouts: pure windows only
    wg = define_windows(t, ArtefactParams(mode="grid"))
    assert len(wg.t0) == DUR // 5 and wg.mixed.sum() == 1
    wl = define_windows(t, ArtefactParams(t0=100, t1=200))
    assert wl.t0.min() >= 100 and wl.t0.max() + 5 <= 200


def test_detect_artefacts(tmp_path):
    rec = _make_rec(tmp_path)
    eeg = [f"eeg{i + 1}" for i in range(4)]
    win, F, R, ev = detect(rec, _hypno(), eeg, ["AccX", "AccY", "AccZ"], ArtefactParams(max_bad_chan=3))
    assert len(win.t0) == DUR // 5
    # movement: VeDBA (whole window)
    w = _win_at(win, 302)
    assert R.epoch_bad[w] and (R.epoch_bits[w] >> 2) & 1
    # flat channel: only that channel, FLAT
    for t in (610, 650, 690):
        w = _win_at(win, t)
        assert R.chan_bad[2, w] and (R.bits[2, w] >> 4) & 1
        assert not R.chan_bad[0, w]
    # saturation on channel 2 (index 1)
    w = _win_at(win, 900.2)
    assert R.chan_bad[1, w]
    # clean data mostly kept
    assert R.any_bad.mean() < 0.15
    # events: reasons as codes, channel names for channel-only rejections
    assert any(e[3] == "eeg3" and e[2] == 5 for e in ev)
    assert any(e[3] == "" and e[2] == 3 and e[0] <= 302 < e[1] for e in ev)


def test_detect_without_hypnogram(tmp_path):
    rec = _make_rec(tmp_path)
    eeg = [f"eeg{i + 1}" for i in range(4)]
    p = ArtefactParams(max_bad_chan=3, t0=60, t1=1000)
    win, F, R, ev = detect(rec, None, eeg, ["AccX", "AccY", "AccZ"], p)
    assert len(win.t0) == (1000 - 60) // 5 and win.t0[0] == 60 and np.allclose(np.diff(win.t0), 5)
    assert R.epoch_bad[_win_at(win, 302)] and R.chan_bad[2, _win_at(win, 650)]
    assert R.any_bad.mean() < 0.15
    assert [r["state"] for r in R.summary] == ["all"]
    assert all("|" not in e[4] for e in ev)                 # comments = reasons only (no state)
    out = tmp_path / "n.csv"
    write_csv(out, win, R, eeg, rec.start, None)
    rows = list(csv.DictReader(open(out, encoding="utf-8")))
    assert rows and all(r["State"] == "" for r in rows)


def test_csv_absolute_time(tmp_path):
    rec = _make_rec(tmp_path)
    eeg = [f"eeg{i + 1}" for i in range(4)]
    win, F, R, ev = detect(rec, _hypno(), eeg, ["AccX", "AccY", "AccZ"], ArtefactParams())
    p = tmp_path / "a.csv"
    write_csv(p, win, R, eeg, rec.start, {1: "AW", 3: "SWS"})
    rows = list(csv.DictReader(open(p, encoding="utf-8")))
    assert len(rows) == int(R.any_bad.sum())
    r = next(r for r in rows if float(r["Start_s"]) <= 302 < float(r["End_s"]))
    start = datetime.fromisoformat(r["StartDateTime"])
    assert abs((start - T0.replace(tzinfo=None)).total_seconds() - float(r["Start_s"])) < 1e-3
    assert "VeDBA" in r["Reasons"].split("+") and set(r["Reasons"].split("+")) <= set(SHORT)


@pytest.mark.parametrize("tstart", ["", "2025-02-14T12:51:00.314", "2025-02-14T12:51:00.314+01:00"])
def test_import_track_tsv(tmp_path, tstart):
    rec = _make_rec(tmp_path)
    src = tmp_path / "ext" / "art.events.tsv"
    src.parent.mkdir()
    head = "# PySleep events 1\n# name\tArtefacts\n" + (f"# tstart\t{tstart}\n" if tstart else "") + \
        "# display\tchannel\n# state\t3\tVeDBA\t\t#f28c1a\tmovement\t\n" \
        "start_s\tend_s\tcode\tlabel\tcomment\tstart_time\tchannel\n" \
        "300.0\t305.0\t3\tVeDBA\tAW | VeDBA\t\t\n610.0\t615.0\t3\tVeDBA\tx\t\teeg3\n"
    src.write_text(head, encoding="utf-8")
    t = import_track_file(rec, str(src))
    assert [(e.start, e.end, e.channel) for e in t.events] == [(300.0, 305.0, ""), (610.0, 615.0, "eeg3")]
    assert t.display == "channel" and t.states[0].label == "VeDBA"
    assert os.path.dirname(t.path).endswith("Events") and os.path.isfile(t.path)
    assert t in rec.tracks and src.read_text(encoding="utf-8") == head          # source untouched


def test_import_rejects_other_files(tmp_path):
    rec = _make_rec(tmp_path)
    p = tmp_path / "x.tsv"
    p.write_text("a\tb\n1\t2\n", encoding="utf-8")
    with pytest.raises(ValueError):
        import_track_file(rec, str(p))


# ---------------------------------------------------------------------------
# critères à cocher, filtre de départ
EEG = [f"eeg{i + 1}" for i in range(4)]
ACC = ["AccX", "AccY", "AccZ"]
USE = ["use_vedba", "use_peak", "use_rms", "use_flat", "use_sat", "use_xc_high", "use_xc_low", "use_max_bad"]
# événements obtenus avant l'ajout des cases et du choix du filtre (réglages par défaut)
REF_EVENTS = [
    (0.0, 5.0, 1, '', 'MISS'),
    (295.0, 300.0, 3, '', 'VeDBA+N-CH'),
    (300.0, 310.0, 3, '', 'VeDBA+XC-HI+N-CH'),
    (600.0, 700.0, 5, 'eeg3', 'FLAT+XC-LO'),
    (895.0, 900.0, 4, 'eeg2', 'AMP+XC-LO'),
    (900.0, 905.0, 4, 'eeg2', 'AMP+FLAT+XC-LO'),
    (905.0, 910.0, 4, 'eeg2', 'AMP'),
    (1195.0, 1200.0, 1, '', 'MISS'),
]
# critère -> (bit de rejet, instant d'un artefact synthétique qu'il détecte seul)
CRIT = {"use_vedba": (2, 302), "use_peak": (3, 900.2), "use_rms": (3, 302), "use_flat": (4, 650),
        "use_sat": (4, 900.2), "use_xc_high": (5, 302), "use_xc_low": (6, 650)}


def _only(*names, **kw):
    return ArtefactParams(**{u: u in names for u in USE}, **kw)


@pytest.fixture(scope="module")
def rec(tmp_path_factory):
    return _make_rec(tmp_path_factory.mktemp("crit"))


def _bit(R, k):
    return ((R.bits >> k) & 1).astype(bool)


def test_defaults_unchanged(rec):
    """Réglages par défaut : mêmes caractéristiques et mêmes événements qu'avant les cases à cocher."""
    import scipy.signal as ss
    p = ArtefactParams()
    assert all(getattr(p, u) for u in USE)
    assert p.filter_spec() == {"type": "hp", "f1": 0.5, "order": 10}
    win, F, R, ev = detect(rec, None, EEG, ACC, p)
    assert ev == REF_EVENTS
    # un seul morceau (1200 s < chunk) : passe-haut d'origine sur toute la voie centrée (bord droit : avec marge)
    x = rec.channel("eeg1").read(0, DUR * FS).astype(float) * 1e6
    y = ss.sosfiltfilt(ss.butter(10, 0.5, btype="highpass", fs=FS, output="sos"), x - np.median(x))
    rms = y.reshape(-1, 5 * FS).std(axis=1)
    np.testing.assert_allclose(F.rms[0, 10:-20], rms[10:-20], rtol=1e-6)


@pytest.mark.parametrize("name", sorted(CRIT))
def test_criterion_alone(rec, name):
    """Un seul critère coché : il détecte son artefact, aucune autre raison n'apparaît."""
    k, t = CRIT[name]
    win, F, R, ev = detect(rec, None, EEG, ACC, _only(name))
    assert _bit(R, k)[:, _win_at(win, t)].any()
    assert {j for j in range(8) if _bit(R, j).any()} <= {0, k}


@pytest.mark.parametrize("name", sorted(CRIT))
def test_criterion_unchecked(rec, name):
    """Un critère décoché n'est ni calculé ni pris en compte ; les autres donnent le même résultat."""
    k, t = CRIT[name]
    full = detect(rec, None, EEG, ACC, ArtefactParams(use_max_bad=False))
    win, F, R, ev = detect(rec, None, EEG, ACC, ArtefactParams(use_max_bad=False, **{name: False}))
    twin = {"use_peak": "use_rms", "use_rms": "use_peak", "use_flat": "use_sat", "use_sat": "use_flat"}.get(name)
    if twin:                                                # deux critères pour la même raison de rejet
        alone = detect(rec, None, EEG, ACC, _only(twin))[2]
        assert np.array_equal(_bit(R, k), _bit(alone, k))
        assert _bit(R, k).sum() <= _bit(full[2], k).sum()
    else:
        assert not _bit(R, k).any()
    for j in set(range(8)) - {k}:
        assert np.array_equal(_bit(R, j), _bit(full[2], j))
    not_computed = {"use_vedba": F.vedba, "use_peak": F.maxabs, "use_sat": F.satfrac}.get(name)
    if not_computed is not None:
        assert np.isnan(not_computed).all()


def test_features_skipped(rec):
    F = detect(rec, None, EEG, ACC, _only("use_vedba"))[1]
    assert np.isfinite(F.vedba).all()
    assert all(np.isnan(x).all() for x in (F.maxabs, F.rms, F.satfrac, F.xc))
    assert np.isnan(detect(rec, None, EEG, ACC, ArtefactParams(use_xc_high=False, use_xc_low=False))[1].xc).all()


def test_max_bad_unchecked(rec):
    win, F, R, ev = detect(rec, None, EEG, ACC, ArtefactParams(max_bad_chan=1))
    assert _bit(R, 7).any()
    win, F, R, ev = detect(rec, None, EEG, ACC, ArtefactParams(max_bad_chan=1, use_max_bad=False))
    assert not _bit(R, 7).any()
    w = _win_at(win, 650)
    assert R.chan_bad[2, w] and not R.epoch_bad[w]


def test_one_channel_without_xcorr(rec):
    win, F, R, ev = detect(rec, None, ["eeg3"], [], _only("use_flat"))
    assert R.chan_bad[0, _win_at(win, 650)] and not R.chan_bad[0, _win_at(win, 500)]


@pytest.fixture(scope="module")
def sines(tmp_path_factory):
    """4 voies : 1 Hz, 10 Hz, 40 Hz, somme des trois (100 µV crête), avec un décalage constant."""
    d = tmp_path_factory.mktemp("sines")
    t = np.arange(300 * FS) / FS
    s = [100e-6 * np.sin(2 * np.pi * f * t) for f in (1, 10, 40)]
    x = np.stack([*s, sum(s)], 1) + 500e-6
    np.round(x / (RANGE_EEG / 65536)).astype("<i2").tofile(d / "ephy.bin")
    write_exp(str(d / "rec.exp"), [
        {"Name": "Ephy", "SamplingRate": FS, "AcquisitionType": "int16", "NbChan": 4,
         "Files": [{"FileName": "ephy.bin", "TStart": format_tstart(T0)}],
         "Channels": [{"Name": f"eeg{i + 1}", "Unit": "V", "AcquisitionRangeMax": RANGE_EEG} for i in range(4)]}])
    return load_exp(str(d / "rec.exp"))


@pytest.mark.parametrize("kw, kept", [
    (dict(filter_type="hp", hp_fc=4.0), (0, 1, 1)),
    (dict(filter_type="lp", lp_fc=20.0), (1, 1, 0)),
    (dict(filter_type="bp", hp_fc=4.0, lp_fc=20.0), (0, 1, 0)),
    (dict(use_filter=False), (1, 1, 1)),
])
def test_filter_types(sines, kw, kept):
    F = detect(sines, None, EEG, [], ArtefactParams(hp_order=4, **kw))[1]
    a = 100 / np.sqrt(2)
    want = np.array([*kept, np.sqrt(sum(kept))]) * a
    np.testing.assert_allclose(F.rms[:, 8:-8].mean(axis=1), want, atol=1.5)


def test_filter_is_snoopy_filter(sines):
    """Mêmes coefficients que l'opération « filter » des voies."""
    from snoopy.core.derived import _sos
    from snoopy.plugin import filter_sos
    p = ArtefactParams(filter_type="bp", hp_fc=0.5, lp_fc=35.0, hp_order=4)
    assert p.filter_spec() == {"type": "bp", "f1": 0.5, "f2": 35.0, "order": 4}
    assert np.array_equal(filter_sos(p.filter_spec(), 250.0), _sos(p.filter_spec(), 250.0))


def test_check_params(rec):
    ok = lambda p, n=4, a=3: check_params(p, FS, n, a)                       # noqa: E731
    assert ok(ArtefactParams()) is None and ok(ArtefactParams(), a=0) is None
    bad = [ok(_only()), ok(_only("use_max_bad")), ok(_only("use_vedba"), a=0), ok(ArtefactParams(), n=1),
           ok(ArtefactParams(), n=0),
           ok(ArtefactParams(filter_type="bp", hp_fc=30, lp_fc=10)), ok(ArtefactParams(filter_type="bp", hp_fc=10, lp_fc=10)),
           ok(ArtefactParams(filter_type="lp", lp_fc=64)), ok(ArtefactParams(hp_fc=80)), ok(ArtefactParams(hp_fc=0))]
    assert all(bad) and len(set(bad)) >= 8
    # fréquences hors limites sans effet : filtre décoché, ou coupure que ce type n'utilise pas
    assert ok(ArtefactParams(use_filter=False, hp_fc=500)) is None
    assert ok(ArtefactParams(lp_fc=500)) is None
    with pytest.raises(ValueError):
        detect(rec, None, EEG, ACC, _only())


# ---------------------------------------------------------------------------
# fenêtre
@pytest.fixture
def dlg_env(tmp_path, monkeypatch):
    """(fabrique de fenêtre, réglages, messages) ; réglages du poste restaurés par conftest."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from types import SimpleNamespace
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication([])
    st = QSettings("SnooPy", "SnooPy")
    saved = {k: st.value(k) for k in st.allKeys() if k.startswith("artefacts/")}
    st.remove("artefacts")
    msgs = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: msgs.append(a[2])))
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(lambda *a, **k: msgs.append(a[2])))
    monkeypatch.setattr(QMessageBox, "exec", lambda self: msgs.append(self.text()))
    r = _make_rec(tmp_path)
    ctx = SimpleNamespace(rec=r, tracksChanged=SimpleNamespace(emit=lambda: None),
                          scoring=SimpleNamespace(set_active=lambda t: None))
    from snoopy.plugins.artefacts.dialog import ArtefactDialog
    yield SimpleNamespace(new=lambda: ArtefactDialog(ctx, None), st=st, msgs=msgs, rec=r, app=app)
    st.remove("artefacts")
    for k, v in saved.items():
        st.setValue(k, v)


def _run(env, d):
    import time
    n = len(env.msgs)
    d._go()
    end = time.time() + 60
    while len(env.msgs) == n and time.time() < end:
        env.app.processEvents()
        time.sleep(0.01)
    if getattr(d, "_wk", None) is not None:
        d._wk.wait()
    return env.msgs[-1]


def test_dialog_defaults_and_old_settings(dlg_env):
    d = dlg_env.new()
    p, ref = d._params(), ArtefactParams()
    assert (p.t0, p.t1) == (0, DUR)
    p.t0 = p.t1 = None
    assert p == ref
    # réglages enregistrés par l'ancienne fenêtre : relus, passe-haut et tous les critères
    for k, v in (("hp_fc", 1.5), ("hp_order", 4), ("amp_abs", 800.0), ("vedba_auto", False), ("vedba_thr", 0.08)):
        dlg_env.st.setValue(f"artefacts/{k}", v)
    p = dlg_env.new()._params()
    assert p.filter_spec() == {"type": "hp", "f1": 1.5, "order": 4}
    assert p.amp_abs == 800 and p.vedba_thr == 0.08 and all(getattr(p, u) for u in USE)


def test_dialog_greys_and_saves(dlg_env):
    d = dlg_env.new()
    for c, w in ((d.c_vedba, d.v_k), (d.c_vedba, d.acc), (d.c_peak, d.amp), (d.c_rms, d.rms_k), (d.c_flat, d.flat),
                 (d.c_xc_high, d.xc_thr), (d.c_xc_low, d.xc_ratio), (d.c_max_bad, d.max_bad), (d.filt, d.hp),
                 (d.filt, d.ftype)):
        assert w.isEnabled()
        c.setChecked(False)
        assert not w.isEnabled()
        c.setChecked(True)
        assert w.isEnabled()
    for kind, low, high in (("hp", True, False), ("lp", False, True), ("bp", True, True)):
        d.ftype.setCurrentIndex(d.ftype.findData(kind))
        assert (not d.hp.isHidden(), not d.lp.isHidden()) == (low, high)
    d.lp.setValue(30)
    d.c_xc_low.setChecked(False)
    d.filt.setChecked(False)
    p = d._params()
    d._save(p)
    assert dlg_env.new()._params() == p


def test_dialog_refuses_and_runs(dlg_env):
    d = dlg_env.new()
    for c in ("c_vedba", "c_peak", "c_rms", "c_flat", "c_sat", "c_xc_high", "c_xc_low"):
        getattr(d, c).setChecked(False)
    assert not d.c_max_bad.isEnabled()
    d._go()
    assert len(dlg_env.msgs) == 1 and getattr(d, "_wk", None) is None
    d.c_flat.setChecked(True)
    d.ftype.setCurrentIndex(d.ftype.findData("bp"))
    d.hp.setValue(40)
    d._go()
    assert len(dlg_env.msgs) == 2 and "40" in dlg_env.msgs[-1] and getattr(d, "_wk", None) is None
    # réglages valides : la piste ne contient que le critère coché, et garde filtre et critères
    d.hp.setValue(1)
    txt = _run(dlg_env, d)
    t = dlg_env.rec.tracks[-1]
    assert {e.code for e in t.events} == {1, 5} and "nan" not in txt
    assert t.source.endswith("band-pass 1-35 Hz order 10 ; criteria: Flat, Too many bad ch")
