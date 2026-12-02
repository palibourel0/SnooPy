import csv
import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pysleep.plugins.artefacts.detect import ArtefactParams, SHORT, detect, define_windows, write_csv  # noqa: E402
from pysleep.io.exp import format_tstart, import_track_file, load_exp, write_exp  # noqa: E402
from pysleep.scoring.tracks import EpochTrack, State  # noqa: E402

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
