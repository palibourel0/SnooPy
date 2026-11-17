"""Synchronisation par paires de repères : décalage, dérive (sans fichier timer), signaux."""
from datetime import datetime, timedelta, timezone

from pysleep.gui.sync import SyncPairs, compute
from pysleep.io.exp import VideoFile, VideoGroup, calibrate_video_file
from tests.test_tracks import _make_rec

TZ = timezone(timedelta(hours=1))


class _Ctx:
    def __init__(self, rec):
        self.rec = rec

        class _S:
            def emit(self, *_):
                pass
        self.status = _S()


def _setup(tmp_path):
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 8, 0, 0, tzinfo=TZ)], dur_s=7200, fs=10)
    cam = VideoGroup("Cam1", 25)
    cam.files.append(VideoFile(str(tmp_path / "v.avi"), 100.0, 5000.0, datetime(2026, 1, 1, 8, 1, 40, tzinfo=TZ)))
    rec.videos.append(cam)
    sync = SyncPairs.__new__(SyncPairs)            # sans Qt : on teste le calcul
    sync.ctx, sync.pairs = _Ctx(rec), []
    sync.changed = type("S", (), {"emit": lambda *_: None})()
    return rec, cam, sync


def test_drift_and_shift(tmp_path):
    rec, cam, sync = _setup(tmp_path)
    g, seg = rec.groups[0], rec.groups[0].segments[0]
    f = cam.files[0]
    # la caméra est en retard de 3 s et son horloge perd 1 ms/s
    for v in (200.0, 4200.0):
        t_true = f.start + 3.0 + v * 1.001
        sync.add_video(cam, f, v)
        sync.add_signal(g, seg, round(t_true * g.fs))
    actions, rows, txt, err = compute(sync, "file", True)
    (kind, c, ff, shift, scale), = actions
    assert kind == "file" and abs(scale - 1.001) < 1e-6
    calibrate_video_file(rec, c, ff, shift, scale)
    for p in sync.pairs:
        assert abs(sync.signal_time(p) - sync.video_time(p)) < 0.06      # à l'échantillon près (10 Hz)
    # sans dérive cochée : décalage moyen seul
    _a, rows, _t, _e = compute(sync, "camera", False)
    assert all(abs(r) < 0.06 for _n, _d, r in rows)


def test_logger_mode_moves_signals(tmp_path):
    rec, cam, sync = _setup(tmp_path)
    g, seg = rec.groups[0], rec.groups[0].segments[0]
    f = cam.files[0]
    sync.add_video(cam, f, 50.0)
    sync.add_signal(g, seg, round((f.start + 50.0 - 1.5) * g.fs))       # signaux en avance de 1,5 s
    (kind, _c, _f, d, _s), = compute(sync, "logger", False)[0]
    assert kind == "logger" and abs(d - 1.5) < 1e-6
