import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pysleep.io.exp import VideoFile, VideoGroup, format_tstart, load_exp, save_exp, write_exp_v2  # noqa: E402

TZ = timezone(timedelta(hours=1))


def _rec(tmp_path):
    np.zeros((1000, 1), "<i2").tofile(tmp_path / "a.bin")
    p = str(tmp_path / "v.exp")
    t0 = datetime(2026, 1, 1, 8, 0, 0, tzinfo=TZ)
    write_exp_v2(p, [{"Name": "G", "SamplingRate": 100, "AcquisitionType": "int16", "NbChan": 1,
                      "Files": [{"FileName": "a.bin", "TStart": format_tstart(t0)}],
                      "Channels": [{"Name": "C"}]}])
    return load_exp(p), t0


def test_video_groups_roundtrip(tmp_path):
    rec, t0 = _rec(tmp_path)
    (tmp_path / "top_1_Timers.txt").write_text("x")
    for name in ("Top", "Bottom"):
        g = VideoGroup(name, 30)
        for k in range(2):     # 2 fichiers successifs par caméra, les 2 caméras en même temps
            dt = t0 + timedelta(seconds=600 * k + (0.04 if name == "Bottom" else 0))
            f = str(tmp_path / f"{name.lower()}_{k}.avi")
            g.files.append(VideoFile(f, (dt - t0).total_seconds(), 600, dt,
                                     str(tmp_path / "top_1_Timers.txt") if (name, k) == ("Top", 1) else ""))
        rec.videos.append(g)
    save_exp(rec)
    xml = open(rec.path, encoding="utf-8").read()
    assert "<VideoGroups>" in xml and "<Videos" not in xml and "<TimestampFile>top_1_Timers.txt" in xml
    rec2 = load_exp(rec.path)
    assert [v.name for v in rec2.videos] == ["Top", "Bottom"]
    assert rec2.videos[1].files[0].start == 0.04 and rec2.videos[0].files[1].start == 600
    assert rec2.videos[0].files[1].timestamps.endswith("top_1_Timers.txt")


def test_legacy_videos_block(tmp_path):
    rec, t0 = _rec(tmp_path)
    xml = open(rec.path, encoding="utf-8").read().replace(
        "<VideoGroups />",
        "<Videos><Video><Name>Cam</Name><SamplingRate>25</SamplingRate><Files><File>"
        "<FileName>cam.avi</FileName><TStart>2026-01-01T08:00:10.000+01:00</TStart>"
        "<Duration>5000</Duration></File></Files></Video></Videos>")
    open(rec.path, "w", encoding="utf-8").write(xml)
    rec2 = load_exp(rec.path)
    assert rec2.videos[0].name == "Cam" and rec2.videos[0].fps == 25
    assert rec2.videos[0].files[0].start == 10 and rec2.videos[0].files[0].duration == 5
