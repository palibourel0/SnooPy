"""Links with a camera (relative): the linked sources keep their present relative position and receive
the same correction: channels computed from a video follow it, cameras follow each other.
Synthetic recordings in a temporary folder."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from snoopy.core import timesync as T
from snoopy.io.exp import (VideoFile, VideoGroup, format_tstart, load_exp, save_exp, set_time_shift,
                           write_exp_v2)
from snoopy.io.expedit import add_signal_group, remove_signal_files

TZ = timezone(timedelta(hours=1))
T0 = datetime(2026, 3, 1, 8, 0, 0, tzinfo=TZ)
DUR = 3600
EPHY, TOP, SIDE, MOVE = "group:Ephy", "camera:Top", "camera:Side", "group:Video Top"


def _make(tmp_path, shift=2.0, link_side=False):
    """Ephy (reference) + cameras Top (already shifted) and Side, 2 files each + channels computed
    from Top at its present position, one .bin per video."""
    np.zeros((3 * DUR * 10, 1), "<i2").tofile(tmp_path / "e.bin")
    cams = []
    for name in ("Top", "Side"):
        cam = VideoGroup(name, 25)
        for k in range(2):
            (tmp_path / f"{name}{k}.avi").touch()
            cam.files.append(VideoFile(str(tmp_path / f"{name}{k}.avi"), 0.0, DUR, T0 + timedelta(seconds=k * (DUR + 600))))
        cam.shift = shift if name == "Top" else 0.0
        cams.append(cam)
    p = str(tmp_path / "t.exp")
    write_exp_v2(p, [{"Name": "Ephy", "SamplingRate": 10, "AcquisitionType": "int16", "NbChan": 1,
                      "Files": [{"FileName": "e.bin", "TStart": format_tstart(T0)}],
                      "Channels": [{"Name": "E", "AcquisitionRangeMax": 1}]}], videos=cams)
    rec = load_exp(p)
    files = []
    for k, f in enumerate(T.source(rec, TOP)[1].files):
        np.zeros(DUR * 25, "<f4").tofile(tmp_path / f"m{k}.bin")
        files.append((str(tmp_path / f"m{k}.bin"), rec.start + timedelta(seconds=f.start), DUR * 25))
    rec = add_signal_group(p, "Video Top", 25, files, [("Movement", "%")], camera="Top")[0]
    if link_side:
        T.set_link(rec, T.source(rec, TOP)[1], T.source(rec, SIDE)[1], True)
        rec = _reload(rec)
    return rec


def _reload(rec):
    save_exp(rec)
    return load_exp(rec.path)


def _starts(rec, key):
    return [(p.start, p.start + p.rate * DUR) for p in T._positions(rec, key)]


def _together(rec, a=TOP, b=MOVE, tol=1e-3):
    assert np.allclose(_starts(rec, a), _starts(rec, b), atol=tol)


def _markers(rec, key, shift, scale=1.0, at=(300, 3000, 4500, 7500)):
    """Marks: the event seen at t (present position) in `key` happened at t + correction."""
    out = []
    for t in at:
        true = t + shift + (scale - 1) * t
        out.append({"marks": {key: T.mark_for(rec, key, t), EPHY: T.mark_for(rec, EPHY, true)}})
    return out


def test_new_group_linked_to_its_camera(tmp_path):
    rec = _make(tmp_path)
    cam, g = T.source(rec, TOP)[1], T.source(rec, MOVE)[1]
    assert T.is_relative(cam) and cam.link == g.link and T.linked_keys(rec, TOP) == [MOVE]
    assert not T.source(rec, SIDE)[1].link and not rec.groups[0].link
    _together(rec)


def test_channels_follow_the_offset_of_the_camera(tmp_path):
    rec = _make(tmp_path)
    mk = _markers(rec, TOP, 5.0)
    acts, err = T.plan(rec, mk, EPHY, [T.Move(TOP)])
    assert not err and [a.key for a in acts] == [TOP, MOVE] and acts[1].linked_from == "Top"
    assert acts[1].fit.shift == pytest.approx(5.0, abs=1e-3)     # not 7: its times already had the first 2 s
    T.apply(rec, acts)
    rec = _reload(rec)
    assert _starts(rec, TOP)[0][0] == pytest.approx(7.0, abs=1e-3)
    _together(rec)
    assert T.plan(rec, _markers(rec, TOP, 5.0), EPHY, [T.Move(TOP)], linked=False)[0][0].key == TOP


@pytest.mark.parametrize("gaps", [True, False])
@pytest.mark.parametrize("lead", [TOP, MOVE])
def test_drift(tmp_path, gaps, lead):
    """Drift of the camera (or of its channels): same correction everywhere for the other."""
    rec = _make(tmp_path)
    acts, err = T.plan(rec, _markers(rec, lead, 1.0, 1.0003), EPHY, [T.Move(lead, drift=True, gaps=gaps)])
    assert not err and {a.key for a in acts} == {TOP, MOVE}
    T.apply(rec, acts)
    rec = _reload(rec)
    _together(rec, tol=2e-3)
    if gaps:
        assert T.source(rec, MOVE)[1].scale == pytest.approx(1.0003, abs=2e-5)


def test_file_by_file(tmp_path):
    rec = _make(tmp_path)
    mk = _markers(rec, TOP, 1.0, at=(300,)) + _markers(rec, TOP, 4.0, at=(4500,))
    acts, err = T.plan(rec, mk, EPHY, [T.Move(TOP, mode="file")])
    assert not err and len(acts) == 2
    T.apply(rec, acts)
    rec = _reload(rec)
    _together(rec)
    assert _starts(rec, MOVE)[1][0] - _starts(rec, MOVE)[0][0] == pytest.approx(DUR + 600 + 3, abs=1e-3)


def test_cameras_linked_together(tmp_path):
    rec = _make(tmp_path, link_side=True)
    gap = np.subtract(_starts(rec, SIDE), _starts(rec, TOP))
    assert set(T.linked_keys(rec, SIDE)) == {TOP, MOVE}
    # marks of both cameras in one fit
    mk = _markers(rec, TOP, 5.0, at=(300, 3000)) + _markers(rec, SIDE, 5.0, at=(4500, 7500))
    acts, err = T.plan(rec, mk, EPHY, [T.Move(TOP), T.Move(SIDE)])
    assert not err and len(acts) == 3 and len(acts[0].points) == 4
    assert max(abs(r) for r in acts[0].residuals.values()) < 1e-3
    T.apply(rec, acts)
    rec = _reload(rec)
    _together(rec)
    assert np.allclose(np.subtract(_starts(rec, SIDE), _starts(rec, TOP)), gap, atol=1e-3)


def test_marks_only_in_the_linked_source(tmp_path):
    rec = _make(tmp_path, link_side=True)
    acts, err = T.plan(rec, _markers(rec, SIDE, 3.0), EPHY, [T.Move(TOP), T.Move(SIDE)])
    assert not err and {a.key for a in acts} == {TOP, SIDE, MOVE}


def test_by_hand_reset_and_undo(tmp_path):
    rec = _make(tmp_path)
    snap = T.snapshot(rec)
    cam = T.source(rec, TOP)[1]
    assert T.move_with_linked(rec, TOP, lambda: set_time_shift(rec, cam, 10.0)) == [MOVE]
    _together(rec)
    assert T.move_with_linked(rec, TOP, lambda: set_time_shift(rec, cam, 1.5, cam.files[1]), True) == [MOVE]
    _together(rec)
    T.move_with_linked(rec, TOP, lambda: T.reset(rec, TOP))       # original position of the camera: -2 s
    _together(rec)
    assert _starts(rec, MOVE)[0][0] == pytest.approx(0.0, abs=1e-3)
    T.restore(rec, T.snap_from_json(T.snap_to_json(snap)))
    rec = _reload(rec)
    assert _starts(rec, TOP)[0][0] == pytest.approx(2.0, abs=1e-3)
    _together(rec)


def test_reference_never_moves(tmp_path):
    rec = _make(tmp_path)
    T.set_link(rec, rec.groups[0], T.source(rec, TOP)[1], True)
    acts, err = T.plan(rec, _markers(rec, TOP, 5.0), EPHY, [T.Move(TOP)])
    assert EPHY not in {a.key for a in acts} and err             # the reference does not move


def test_unlink_and_remove(tmp_path):
    rec = _make(tmp_path)
    T.set_link(rec, T.source(rec, TOP)[1], T.source(rec, MOVE)[1], False)
    rec = _reload(rec)
    assert not any(x.link for x in T.linkable(rec))
    T.set_link(rec, T.source(rec, TOP)[1], T.source(rec, MOVE)[1], True)
    rec = remove_signal_files(_reload(rec).path, "Video Top")[0]
    assert T.source(rec, TOP)[1].link == ""


def test_groups_link_becomes_relative_and_stays(tmp_path):
    rec = _make(tmp_path)
    e, m, top = rec.groups[0], rec.groups[1], T.source(rec, TOP)[1]
    T.set_link(rec, e, top, True)
    assert e.link == m.link == top.link and T.is_relative(e)
    T.set_link(rec, e, top, False)                               # camera out: different clocks remain
    assert T.is_relative(e) and e.link == m.link and top.link == ""


def test_extend_a_shifted_group(tmp_path):
    """extend_signal_group: the start given is the PRESENT time, whatever the shift and drift."""
    from snoopy.plugin import extend_signal_group
    rec = _make(tmp_path)
    g = T.source(rec, MOVE)[1]
    g.shift, g.scale, g.anchor = 3.0, 1.0002, g.segments[0].tstart
    rec = _reload(rec)
    g = T.source(rec, MOVE)[1]
    np.zeros(250, "<f4").tofile(tmp_path / "new.bin")
    d = rec.start + timedelta(seconds=9000)
    drop = [g.segments[1].path]
    with pytest.raises(ValueError):
        extend_signal_group(rec.path, "Video Top", [], drop=["elsewhere.bin"])
    before = open(rec.path, "rb").read()
    with pytest.raises(ValueError):
        extend_signal_group(rec.path, "Video Top", [], drop=[s.path for s in g.segments])
    assert open(rec.path, "rb").read() == before
    rec = extend_signal_group(rec.path, "Video Top", [(str(tmp_path / "new.bin"), d, 250)], drop=drop)[0]
    g = T.source(rec, MOVE)[1]
    assert len(g.segments) == 2 and g.segments[1].path.endswith("new.bin")
    assert rec.start + timedelta(seconds=T._positions(rec, MOVE)[1].start) == pytest.approx(d, abs=timedelta(milliseconds=2))
    assert (tmp_path / "m1.bin").exists()


def test_drift_asked_with_one_mark_and_a_file_shifted_alone(tmp_path):
    """One usable mark: offset only; the linked channels follow the file that has its own shift too."""
    rec = _make(tmp_path)
    cam = T.source(rec, TOP)[1]
    T.move_with_linked(rec, TOP, lambda: set_time_shift(rec, cam, -1.5, cam.files[0]), True)
    _together(rec)
    before = _starts(rec, TOP)
    acts, err = T.plan(rec, _markers(rec, TOP, 5.0, at=(4500,)), EPHY, [T.Move(TOP, drift=True)])
    assert not err and not acts[0].fit.drift
    T.apply(rec, acts)
    rec = _reload(rec)
    assert np.allclose(_starts(rec, TOP), np.array(before) + 5.0, atol=2e-3)
    _together(rec, tol=2e-3)
