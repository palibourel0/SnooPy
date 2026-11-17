from datetime import datetime, timedelta, timezone

from pysleep.io.exp import VideoGroup, VideoFile, load_exp, save_exp
from pysleep.io.videotimers import frame_at, read_timers, timer_bounds

TZ = timezone(timedelta(hours=1))


def _picamera(path, t0, dts):
    lines = ["PiCamera Recorder 1.0.0", "IndexImage\tTimestamp"]
    t = t0
    for i, d in enumerate(dts):
        t = t + timedelta(seconds=d)
        lines.append(f"{i + 1}\t{t:%Y-%m-%d_%H-%M-%S}.{t.microsecond // 1000:03d}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_picamera_and_slipanalysis_formats(tmp_path):
    p = tmp_path / "a_Timers.txt"
    _picamera(p, datetime(2026, 1, 25, 15, 1, 29, 505000), [0.0, 0.031, 0.023, 0.021])
    first, last = timer_bounds(str(p))
    assert first == datetime(2026, 1, 25, 15, 1, 29, 505000) and last == datetime(2026, 1, 25, 15, 1, 29, 580000)
    t = read_timers(str(p))
    assert len(t) == 4 and abs(t[-1] - 0.075) < 1e-9
    assert frame_at(t, 0.0) == 0 and frame_at(t, 0.04) == 1 and frame_at(t, 10) == 3

    q = tmp_path / "b_Timers.txt"                      # SlipAnalysis, avec une image sans date
    q.write_text("TimerCnt\tImageBuff\tImage TimeStamp\tTimer Timestamp\tError Cam\n"
                 "0\t 0\t 2026-01-01_08-00-00.000\t 2026-01-01_08-00-00.000\t 0\n"
                 "1\t 1\t No Date\t No Date\t 1\n"
                 "2\t 2\t 2026-01-01_08-00-00.200\t 2026-01-01_08-00-00.200\t 0\n", encoding="utf-8")
    t = read_timers(str(q))
    assert list(t) == [0.0, 0.1, 0.2]                  # interpolée


def test_video_starts_at_first_timer_date(tmp_path):
    from tests.test_tracks import _make_rec
    rec = _make_rec(tmp_path, [datetime(2026, 1, 25, 15, 0, 0, tzinfo=TZ)], dur_s=600)
    vid = tmp_path / "cam_2026-01-25_15-01-28-708.avi"
    vid.write_bytes(b"")
    _picamera(tmp_path / "cam_2026-01-25_15-01-28-708_Timers.txt", datetime(2026, 1, 25, 15, 1, 29, 505000),
              [0.0, 0.066, 0.067])
    g = VideoGroup("Cam1", 15)
    g.files.append(VideoFile(str(vid), 50.0, 100.0, datetime(2026, 1, 25, 14, 52, 3, 708000, TZ)))   # TStart ignoré
    rec.videos.append(g)
    save_exp(rec)
    f = load_exp(rec.path).videos[0].files[0]
    assert f.timestamps.endswith("_Timers.txt")
    assert f.start_dt == datetime(2026, 1, 25, 15, 1, 29, 505000, TZ)
    assert abs(f.start - 89.505) < 1e-6


def test_video_stretch_saved_and_reset(tmp_path):
    from pysleep.io.exp import calibrate_video_file, reset_time_shifts
    from tests.test_tracks import _make_rec
    rec = _make_rec(tmp_path, [datetime(2026, 1, 25, 15, 0, 0, tzinfo=TZ)], dur_s=600)
    vid = tmp_path / "cam.avi"
    vid.write_bytes(b"")
    g = VideoGroup("Cam1", 15)
    g.files.append(VideoFile(str(vid), 10.0, 100.0, datetime(2026, 1, 25, 15, 0, 10, tzinfo=TZ)))
    rec.videos.append(g)
    save_exp(rec)
    cam = load_exp(rec.path).videos[0]
    f = cam.files[0]
    calibrate_video_file(rec, cam, f, 2.0, 1.001)
    rec.videos = [cam]
    save_exp(rec)
    f2 = load_exp(rec.path).videos[0].files[0]
    assert abs(f2.start - 12.0) < 1e-9 and abs(f2.scale - 1.001) < 1e-12 and abs(f2.span - 100.1) < 1e-9
    reset_time_shifts(rec, cam)
    save_exp(rec)
    f3 = load_exp(rec.path).videos[0].files[0]
    assert f3.start == 10.0 and f3.scale == 1.0 and f3.shift == 0.0
