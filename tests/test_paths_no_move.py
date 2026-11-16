import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pysleep.io.exp import data_root, format_tstart, load_exp, save_exp, write_exp_v2  # noqa: E402


def test_data_root(tmp_path):
    a = tmp_path / "raw" / "x.bin"
    b = tmp_path / "video" / "v.avi"
    assert data_root([str(a), str(b), ""]) == str(tmp_path)
    assert data_root([]) is None


def test_config_file_roundtrip_and_files_untouched(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    np.zeros((100, 1), "<i2").tofile(raw / "a.bin")
    cfg = tmp_path / "acq.cfg"
    cfg.write_text("x")
    before = sorted(os.listdir(raw))
    p = str(tmp_path / "rec.exp")
    t0 = datetime(2026, 1, 1, 8, tzinfo=timezone(timedelta(hours=1)))
    write_exp_v2(p, [{"Name": "G", "SamplingRate": 10, "AcquisitionType": "int16", "NbChan": 1,
                      "Files": [{"FileName": os.path.join("raw", "a.bin"), "TStart": format_tstart(t0)}],
                      "Channels": [{"Name": "C"}]}], config_file=str(cfg))
    rec = load_exp(p)
    assert rec.meta["config_file"] == str(cfg)
    save_exp(rec, str(tmp_path / "rec2.exp"))
    assert load_exp(str(tmp_path / "rec2.exp")).meta["config_file"] == str(cfg)
    assert sorted(os.listdir(raw)) == before
    assert rec.groups[0].segments[0].path == str(raw / "a.bin")
