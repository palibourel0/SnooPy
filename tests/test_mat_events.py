import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pysleep.io.exp import format_tstart, import_mat_events, load_exp, save_exp, write_exp_v2  # noqa: E402
from pysleep.io.matevents import read_mat_events  # noqa: E402
from pysleep.scoring.tracks import EventTrack  # noqa: E402

scipy_io = pytest.importorskip("scipy.io")


def _mat(path):
    """.mat v5 au format SlipAnalysis : 2 types, voie 2 pour le type 0, voie 1 pour le type 1."""
    ev = {"Deb": np.array([1.0, 2.0, 10.0]), "End": np.array([1.5, 3.0, 12.0]), "Type": np.array([0, 1, 0], np.uint8)}
    settings = np.empty((2,), dtype=object)
    settings[0] = {"Chan": np.array([2, 2], np.uint8)}
    settings[1] = {"Chan": np.array([1, 1], np.uint8)}
    scipy_io.savemat(path, {"Data": {"Event": ev, "Settings": settings}, "BandLimNum": np.array([2, 12])})


def _rec(tmp_path):
    np.zeros((1000, 2), "<i2").tofile(tmp_path / "a.bin")
    p = str(tmp_path / "r.exp")
    t0 = datetime(2026, 1, 1, 8, tzinfo=timezone(timedelta(hours=1)))
    write_exp_v2(p, [{"Name": "G", "SamplingRate": 100, "AcquisitionType": "int16", "NbChan": 2,
                      "Files": [{"FileName": "a.bin", "TStart": format_tstart(t0)}],
                      "Channels": [{"Name": "C1"}, {"Name": "C2"}]}])
    return load_exp(p)


def test_read_mat_events(tmp_path):
    p = str(tmp_path / "ev.mat")
    _mat(p)
    m = read_mat_events(p, ["C1", "C2"])
    assert m.types == {0: "C2", 1: "C1"}
    assert [e[3] for e in m.events] == ["C2", "C1", "C2"]
    assert m.band == "2-12"


def test_import_display_roundtrip_no_copy(tmp_path):
    rec = _rec(tmp_path)
    p = str(tmp_path / "ev.mat")
    _mat(p)
    before = sorted(os.listdir(tmp_path))
    tr = import_mat_events(rec, p, "SWS", "channel")
    assert len(tr.events) == 3 and tr.display == "channel"
    assert [e.channel for e in tr.in_window(0, 5)] == ["C2", "C1"]
    assert tr.overview(0, 20, 20, channels=["C1"]) == [(2.0, 3.0, 1)]
    save_exp(rec)
    # converti en TSV PySleep dans Events/ ; le .mat d'origine n'est pas modifié
    assert sorted(os.listdir(tmp_path)) == sorted(before + ["Events"])
    assert os.path.dirname(tr.path) == str(tmp_path / "Events") and tr.source == os.path.abspath(p)
    t2 = next(t for t in load_exp(rec.path).tracks if isinstance(t, EventTrack))
    assert t2.path == tr.path and t2.display == "channel" and len(t2.events) == 3
    assert [e.channel for e in t2.in_window(0, 5)] == ["C2", "C1"] and t2.source == tr.source
