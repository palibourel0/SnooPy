"""Groupes vidéo à l'importation : un groupe par caméra, deviné du nom ou choisi."""
from datetime import datetime, timedelta, timezone

from pysleep.gui.videoimport import add_videos, guess_group
from pysleep.io.exp import load_exp, save_exp
from tests.test_tracks import _make_rec

TZ = timezone(timedelta(hours=1))


def test_guess_group():
    assert guess_group("26ses07_2026-01-30_08-13-34-642_cam1.avi") == "Cam1"
    assert guess_group("x_Camera_02.mp4") == "Cam2"
    assert guess_group("top_view.avi", "Top") == "Top"


def test_add_videos_to_several_groups(tmp_path):
    rec = _make_rec(tmp_path, [datetime(2026, 1, 30, 8, 0, 0, tzinfo=TZ)], dur_s=600)
    t = datetime(2026, 1, 30, 8, 1, 0, tzinfo=TZ)
    files = []
    for name, grp in (("a_cam1.avi", "Cam1"), ("b_cam2.avi", "Cam2"), ("c_cam1.avi", "Cam1")):
        (tmp_path / name).write_bytes(b"")
        files.append((str(tmp_path / name), t, 60.0, "", 1.0, 15.0, grp))
    touched = add_videos(rec, "Camera", files)
    assert [c.name for c in touched] == ["Cam1", "Cam2"]
    save_exp(rec)
    vids = {v.name: len(v.files) for v in load_exp(rec.path).videos}
    assert vids == {"Cam1": 2, "Cam2": 1}
