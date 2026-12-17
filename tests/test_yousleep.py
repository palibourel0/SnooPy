"""Import d'un hypnogramme YouSleep (.json, stadification U-Sleep)."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from snoopy.plugins.yousleep import reader as Y  # noqa: E402
from test_tracks import _make_rec  # noqa: E402

TZ = timezone(timedelta(hours=1))


def _json(tmp_path, stages):
    ev = [{"start_time_ms": 30000 * k, "end_time_ms": 30000 * (k + 1), "label": f"Sleep stage {s}",
           "probability": 0.9, "value": None, "channels": []} for k, s in enumerate(stages)]
    p = tmp_path / "deepmo-headband-x-u-sleep-eeg-research-v2-events-2026-11-27.json"
    p.write_text(json.dumps({"events": ev, "analysis": {
        "analysis_config_name": "U-Sleep EEG Research v2",
        "recording_file_name": "PA_2026-11-26_01-55-00-232.edf"}, "notice": "research"}), encoding="utf-8")
    return p


def test_read_and_import(tmp_path):
    p = _json(tmp_path, ["W", "W", "N1", "N2", "N3", "R", "?"])
    assert Y.is_yousleep(p)
    h = Y.read_json(p)
    assert h.epoch == 30 and h.stages[:6] == ["W", "W", "N1", "N2", "N3", "R"]
    assert h.model == "U-Sleep EEG Research v2" and h.start_src == "file"
    assert h.start == datetime(2026, 11, 26, 1, 55, 0, 232000)
    rec = _make_rec(tmp_path, [datetime(2026, 11, 26, 1, 50, tzinfo=TZ)], dur_s=3600, fs=1, nch=1)
    t, n = Y.import_hypnogram(rec, h, h.start)
    assert [s.label for s in t.states] == ["Not scored", "W", "N1", "N2", "N3", "R"]
    assert n == 6 * 30                                     # « ? » non scoré
    at = lambda m, s: Y._rel(rec, datetime(2026, 11, 26, 1, m, s))   # noqa: E731
    assert t.label(t.value_at(at(55, 10))) == "W"
    assert t.label(t.value_at(at(56, 10))) == "N1"
    assert t.label(t.value_at(at(57, 40))) == "R"
    assert t.label(t.value_at(at(54, 0))) == "Not scored"
    assert t.meta["import"] == "YouSleep" and os.path.isfile(t.path)


def test_json_without_end_times(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"events": [{"start_time_ms": 30000 * k, "label": s} for k, s in enumerate(["Wake", "N2", "N3"])]}),
                 encoding="utf-8")
    assert Y.read_json(p).epoch == 30


def test_stage_labels_and_stamps():
    assert Y.stage_label("Sleep stage N2") == "N2" and Y.stage_label("sleep stage r") == "R"
    assert Y.stamp_of("PA_2026-11-26_01-55-00-232.edf") == datetime(2026, 11, 26, 1, 55, 0, 232000)
    assert Y.stamp_of("x-2026-11-26-01-55-00-232-y.json") == datetime(2026, 11, 26, 1, 55, 0, 232000)
    assert Y.stamp_of("no_date.edf") is None
