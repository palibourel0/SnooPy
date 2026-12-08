"""Synchronisation d'une caméra par repères (timesync) : décalage, dérive fichier par fichier,
mise à niveau des anciennes paires vidéo ↔ signaux."""
import os
from datetime import datetime, timedelta, timezone

from snoopy.core import timesync as T
from snoopy.io.exp import VideoFile, VideoGroup
from tests.test_tracks import _make_rec

TZ = timezone(timedelta(hours=1))


def _setup(tmp_path):
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 8, 0, 0, tzinfo=TZ)], dur_s=7200, fs=10)
    cam = VideoGroup("Cam1", 25)
    cam.files.append(VideoFile(str(tmp_path / "v.avi"), 100.0, 5000.0, datetime(2026, 1, 1, 8, 1, 40, tzinfo=TZ)))
    rec.videos.append(cam)
    return rec, cam


def _markers(rec, cam, vs, shift, scale):
    """Repères : image v de la vidéo = instant f.start + shift + scale × v des signaux."""
    g, seg, f = rec.groups[0], rec.groups[0].segments[0], cam.files[0]
    out = []
    for v in vs:
        t_true = f.start + shift + v * scale
        out.append({"marks": {"camera:Cam1": {"file": os.path.basename(f.path), "v": float(v)},
                              f"group:{g.name}": {"file": os.path.basename(seg.path),
                                                  "i": int(round(t_true * g.fs))}}})
    return out


def _gap(rec, markers, g):
    return max(abs(T.locate(rec, "camera:Cam1", m["marks"]["camera:Cam1"]).t_now
                   - T.locate(rec, f"group:{g.name}", m["marks"][f"group:{g.name}"]).t_now) for m in markers)


def test_camera_file_drift(tmp_path):
    rec, cam = _setup(tmp_path)
    g = rec.groups[0]
    mk = _markers(rec, cam, (200.0, 2000.0, 4200.0), 3.0, 1.001)      # en retard de 3 s, perd 1 ms/s
    actions, errors = T.plan(rec, mk, f"group:{g.name}", [T.Move("camera:Cam1", "file", drift=True)])
    assert not errors and len(actions) == 1
    (_f, _shift, scale), = actions[0].files
    assert abs(scale - 1.001) < 1e-6
    T.apply(rec, actions)
    assert _gap(rec, mk, g) < 0.06                                   # à l'échantillon près (10 Hz)


def test_camera_offset_only(tmp_path):
    rec, cam = _setup(tmp_path)
    g = rec.groups[0]
    mk = _markers(rec, cam, (50.0, 3000.0), -1.5, 1.0)
    actions, errors = T.plan(rec, mk, f"group:{g.name}", [T.Move("camera:Cam1", "group", drift=False)])
    assert not errors
    T.apply(rec, actions)
    assert _gap(rec, mk, g) < 0.06


def test_upgrade_old_pairs():
    old = [{"video": {"cam": "Cam1", "file": "v.avi", "v": 12.5},
            "signal": {"group": "EPHY", "file": "a.bin", "i": 300}}]
    m, = T.upgrade_markers(old)
    assert m["marks"]["camera:Cam1"] == {"file": "v.avi", "v": 12.5}
    assert m["marks"]["group:EPHY"] == {"file": "a.bin", "i": 300}
