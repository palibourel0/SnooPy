"""Traitements dérivés sur un signal synthétique (sans GUI)."""
import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
from scipy import signal as ss

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from snoopy.core.derived import (DerivedFactory, apply_chain, base_spec, channel_problem,  # noqa: E402
                                  process_chain, spec_label, wrap)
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


def _rec_multi(tmp_path):
    """4 voies EEG : signal propre + bruit commun ; la voie 4 porte en plus un artefact."""
    rng = np.random.default_rng(0)
    n = FS * 120
    t = np.arange(n) / FS
    common = 2000 * np.sin(2 * np.pi * 50 * t)
    own = [300 * np.sin(2 * np.pi * f * t) for f in (6, 8, 10, 12)]
    own[3] = own[3] + np.where((t > 30) & (t < 31), 8000, 0)
    data = np.stack([common + o + rng.normal(0, 5, n) for o in own], 1).astype("<i2")
    data.tofile(tmp_path / "m.bin")
    p = str(tmp_path / "m.exp")
    write_exp_v2(p, [{"Name": "E", "SamplingRate": FS, "AcquisitionType": "int16", "NbChan": 4,
                      "Files": [{"FileName": "m.bin", "TStart": format_tstart(datetime(2026, 1, 1, tzinfo=timezone.utc))}],
                      "Channels": [{"Name": f"D{i}", "AcquisitionRangeMax": 65536} for i in range(1, 5)]}])
    return load_exp(p)


def test_moving_median(tmp_path):
    rec = _rec(tmp_path)
    f = DerivedFactory(rec)
    raw = {"op": "ch", "key": "G/EEG"}
    ch = f.channel(wrap(raw, "movmedian", win=0.5))
    assert spec_label(ch.spec) == "EEG [MM 0.5s]"
    y = ch.read(FS * 100, FS * 200)
    x = rec.channels[0].read(FS * 100, FS * 200)
    assert np.std(y - np.mean(y)) < np.std(x - np.mean(x))           # alpha 10 Hz lissé
    a = np.concatenate([ch.read(FS * 100, FS * 150), ch.read(FS * 150, FS * 200)])
    assert np.allclose(a, y, atol=1.0)                               # marges correctes


def test_group_mean_median(tmp_path):
    rec = _rec_multi(tmp_path)
    f = DerivedFactory(rec)
    keys = [f"E/D{i}" for i in range(1, 5)]
    raw = [rec.channels[i].read(0, FS * 120).astype(np.float64) for i in range(4)]
    for op, ref in (("grpmean", np.mean(raw, 0)), ("grpmedian", np.median(raw, 0))):
        ch = f.channel(wrap({"op": "ch", "key": "E/D1"}, op, keys=keys, group="E"))
        y = ch.read(0, FS * 120)
        assert np.allclose(y, raw[0] - ref, atol=1e-2)
        assert ch.read(FS * 10, FS * 11, 4).shape == (FS // 4,)      # aperçu décimé
    lab = spec_label(wrap({"op": "ch", "key": "E/D1"}, "grpmedian", keys=keys, group="E"))
    assert lab == "D1 [−median(E)]"
    # la médiane ignore l'artefact de D4, la moyenne le reporte sur D1
    seg = slice(FS * 30 + 20, FS * 31 - 20)
    mean_d1 = f.channel(wrap({"op": "ch", "key": "E/D1"}, "grpmean", keys=keys)).read(0, FS * 120)
    med_d1 = f.channel(wrap({"op": "ch", "key": "E/D1"}, "grpmedian", keys=keys)).read(0, FS * 120)
    assert abs(np.mean(mean_d1[seg])) > 1500 and abs(np.mean(med_d1[seg])) < 600
    # la référence reçoit les traitements qui précèdent : HP puis retrait == retrait du HP de chaque voie
    hp = {"type": "hp", "f1": 1.0, "order": 4}
    spec = wrap(wrap({"op": "ch", "key": "E/D1"}, "filter", **hp), "grpmean", keys=keys, group="E")
    y = f.channel(spec).read(FS * 40, FS * 80)
    hps = [f.channel(wrap({"op": "ch", "key": k}, "filter", **hp)).read(FS * 40, FS * 80) for k in keys]
    assert np.allclose(y, hps[0] - np.mean(hps, 0), atol=1e-2)
    assert process_chain(spec)[-1] == {"op": "grpmean", "p": {"keys": keys, "group": "E"}}
    # voie de référence absente (autre montage) : ignorée
    ch = f.channel(wrap({"op": "ch", "key": "E/D1"}, "grpmean", keys=keys[:2] + ["X/absent"]))
    assert np.allclose(ch.read(0, 1000), raw[0][:1000] - np.mean(raw[:2], 0)[:1000], atol=1e-2)


def test_group_ref_problems(tmp_path):
    rec = _rec_multi(tmp_path)
    f = DerivedFactory(rec)
    raw = rec.channels[0].read(0, 1000)
    # pas de groupe d'affichage (keys vides) : voie vide, problème signalé jusqu'aux voies dérivées
    ch = f.channel(wrap({"op": "ch", "key": "E/D1"}, "grpmean"))
    assert spec_label(ch.spec) == "D1 [−mean(?)]"
    assert channel_problem(ch) == "group" and np.isnan(ch.read(0, 1000)).all() and raw.size
    assert channel_problem(f.channel(wrap(ch.spec, "abs"))) == "group"
    # voie seule dans son groupe : idem
    assert channel_problem(f.channel(wrap({"op": "ch", "key": "E/D1"}, "grpmedian", keys=["E/D1"]))) == "group"
    ok = f.channel(wrap({"op": "ch", "key": "E/D1"}, "grpmedian", keys=["E/D1", "E/D2"]))
    ok.read(0, 1000)
    assert channel_problem(ok) is None
    # erreur de calcul (passe-bande f1 > f2) : voie vide, problème « error:… »
    bad = f.channel(wrap({"op": "ch", "key": "E/D1"}, "filter", type="bp", f1=50, f2=10, order=4))
    y = bad.read(0, 1000)
    assert np.isnan(y).all() and channel_problem(bad).startswith("error:")
