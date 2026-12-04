"""Traitements dérivés sur un signal synthétique (sans GUI)."""
import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
from scipy import signal as ss

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from snoopy.core.derived import (DerivedFactory, apply_chain, base_spec, process_chain,  # noqa: E402
                                  spec_label, wrap)
from snoopy.core.spectral import band_power, morlet_cwt, psd_segments, spectrogram_mt  # noqa: E402
from snoopy.io.exp import format_tstart, load_exp, write_exp_v2  # noqa: E402

FS = 200


def _rec(tmp_path):
    t = np.arange(FS * 600) / FS
    x = 1000 * np.sin(2 * np.pi * 10 * t) + 3000 * np.sin(2 * np.pi * 0.05 * t)   # alpha + dérive lente
    ax, ay, az = np.zeros_like(t), np.full_like(t, 0.5), np.full_like(t, np.sqrt(3) / 2)  # incliné de 30°
    data = np.stack([x, ax * 8000, ay * 8000, az * 8000], 1).astype("<i2")
    data.tofile(tmp_path / "s.bin")
    p = str(tmp_path / "s.exp")
    write_exp_v2(p, [{"Name": "G", "SamplingRate": FS, "AcquisitionType": "int16", "NbChan": 4,
                      "Files": [{"FileName": "s.bin", "TStart": format_tstart(datetime(2026, 1, 1, tzinfo=timezone.utc))}],
                      "Channels": [{"Name": "EEG", "AcquisitionRangeMax": 65536},
                                   {"Name": "AccX", "AcquisitionRangeMax": 65536 / 8000},
                                   {"Name": "AccY", "AcquisitionRangeMax": 65536 / 8000},
                                   {"Name": "AccZ", "AcquisitionRangeMax": 65536 / 8000}]}])
    return load_exp(p)


def test_filters_and_chain(tmp_path):
    rec = _rec(tmp_path)
    f = DerivedFactory(rec)
    raw = {"op": "ch", "key": "G/EEG"}
    hp = wrap(raw, "filter", type="hp", f1=1.0, order=4)
    ch = f.channel(hp)
    y = ch.read(FS * 100, FS * 200)
    assert abs(np.mean(y)) < 20 and 650 < np.std(y) < 760          # dérive retirée, alpha gardé (1000/√2)
    # lecture par morceaux == lecture d'un bloc (marges correctes)
    a = np.concatenate([ch.read(FS * 100, FS * 150), ch.read(FS * 150, FS * 200)])
    assert np.allclose(a, y, atol=1.0)
    env = f.channel(wrap(wrap(raw, "filter", type="bp", f1=8, f2=12, order=4), "hilbert"))
    e = env.read(FS * 100, FS * 200)
    assert 900 < np.median(e) < 1100
    assert spec_label(env.spec) == "EEG [BP 8-12] [Hilbert]"
    assert process_chain(env.spec) == [{"op": "filter", "p": {"type": "bp", "f1": 8, "f2": 12, "order": 4}},
                                       {"op": "hilbert"}]
    assert base_spec(env.spec) == raw
    assert apply_chain(raw, process_chain(env.spec)) == env.spec
    ma = f.channel(wrap(raw, "movavg", win=1.0)).read(FS * 100, FS * 200)
    assert np.std(ma - np.mean(ma)) < 3000 and np.max(np.abs(np.diff(ma))) < 20


def test_angles_and_layout_fallback(tmp_path):
    rec = _rec(tmp_path)
    f = DerivedFactory(rec)
    xyz = [{"op": "ch", "key": f"G/Acc{a}"} for a in "XYZ"]
    roll = f.channel({"op": "roll", "args": xyz})
    pitch = f.channel({"op": "pitch", "args": xyz})
    assert roll.unit == "°" and abs(np.median(roll.read(0, 1000)) - 30) < 0.5
    assert abs(np.median(pitch.read(0, 1000))) < 0.5
    # VeDBA : posture constante -> accélération dynamique nulle (gravité retirée)
    from snoopy.gui.process import vedba_spec
    v = f.channel(vedba_spec(xyz)).read(FS * 10, FS * 20)
    assert np.all(np.isfinite(v)) and np.max(v) < 0.01
    # autre jeu de données : groupe nommé autrement -> retrouvé par le nom
    assert f.channel({"op": "ch", "key": "256 Hz/eeg"}).name == "EEG"


def test_spectral(tmp_path):
    rec = _rec(tmp_path)
    ch = rec.channel("EEG")
    f, p = psd_segments(ch.read, FS, 0, FS * 600, seg_s=4)
    assert abs(f[np.argmax(p * (f > 1))] - 10) < 0.3
    bp = {b[0]: b[4] for b in band_power(f, p, [("alpha", 8, 12), ("delta", 0.5, 4)])}
    assert bp["alpha"] > 0.6 and bp["alpha"] > 10 * bp["delta"]    # le reste = dérive < 0,5 Hz
    x = ch.read(0, FS * 60)
    t, fr, s = spectrogram_mt(x, FS, 0, win_s=2, fmin=1, fmax=30)
    assert s.shape[0] == len(fr) and abs(fr[np.argmax(s.mean(1))] - 10) < 0.6
    t, fr, s = morlet_cwt(x, FS, 0, np.arange(2, 30, 1.0), n_time=200)
    assert abs(fr[np.nanargmax(s.mean(1))] - 10) <= 1
