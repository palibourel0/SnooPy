import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pysleep.io.exp import (edit_recording, format_tstart, load_exp, rename_keys_in_session,  # noqa: E402
                            save_exp, write_exp_v2)

TZ = timezone(timedelta(hours=1))


def _rec(tmp_path):
    np.zeros((1000, 2), "<i2").tofile(tmp_path / "a.bin")
    p = str(tmp_path / "r.exp")
    write_exp_v2(p, [{"Name": "Ephy", "SamplingRate": 100, "AcquisitionType": "int16", "NbChan": 2,
                      "Files": [{"FileName": "a.bin", "TStart": format_tstart(datetime(2026, 1, 1, 12, tzinfo=TZ))}],
                      "Channels": [{"Name": "C1"}, {"Name": "C2"}]}], name="A")
    return p


def test_timezone_shift_and_renames(tmp_path):
    p = _rec(tmp_path)
    before = os.path.getmtime(tmp_path / "a.bin")
    rec = load_exp(p)
    km = edit_recording(rec, offset_h=-3, shift_s=10, name="B", group_names=["EEG"], group_fs=[200],
                        channel_names=[["L1", "C2"]], channel_units=[["V", ""]])
    assert km == {"Ephy/C1": "EEG/L1", "Ephy/C2": "EEG/C2"}
    save_exp(rec)
    r2 = load_exp(p)
    # même heure affichée, nouveau fuseau, + 10 s
    assert r2.start == datetime(2026, 1, 1, 12, 0, 10, tzinfo=timezone(timedelta(hours=-3)))
    g = r2.groups[0]
    assert (g.name, g.fs, [c.name for c in g.channels], g.channels[0].unit) == ("EEG", 200.0, ["L1", "C2"], "V")
    assert r2.meta["name"] == "B"
    assert abs(r2.duration - 1000 / 200) < 1e-9                   # 1000 échantillons à 200 Hz
    assert os.path.getmtime(tmp_path / "a.bin") == before          # données jamais modifiées


def test_session_keys_renamed():
    sess = {"lanes": [{"traces": [{"spec": {"op": "filter", "args": [{"op": "ch", "key": "Ephy/C1"}]}}]}],
            "nav_rows": [{"spec": {"op": "ch", "key": "Ephy/C2"}}]}
    out = rename_keys_in_session(sess, {"Ephy/C1": "EEG/L1"})
    assert out["lanes"][0]["traces"][0]["spec"]["args"][0]["key"] == "EEG/L1"
    assert out["nav_rows"][0]["spec"]["key"] == "Ephy/C2"
