"""The scoring follows the source it is linked to (offset, drift, sampling rate), exact undo; a track that
is not linked does not move. Synthetic recordings in a temporary folder."""
import os

import numpy as np
import pytest
from test_sync_links import T0, TOP, _make as _with_camera
from test_timesync import DUR, _make

from snoopy.core import timesync as T
from snoopy.io.exp import load_exp, new_epoch_track, new_event_track, new_marker_track, save_exp, set_time_shift
from snoopy.scoring import follow as F
from snoopy.scoring.tracks import State

A = "group:A"
ST = [State(0, "?"), State(1, "AW"), State(2, "SWS"), State(3, "PS")]
CUTS = [600.0, 1500.0, 3300.0, 7500.0, 9000.0, 10500.0]           # second file: 7200 to 10800


def _rec(tmp_path, link=A):
    rec = _make(tmp_path)
    h = new_epoch_track(rec, "Hypno", ST, epoch=5, rate=1.0)
    for k, (a, b) in enumerate(zip(CUTS, CUTS[1:])):
        h.set_range(a, b, 1 + k % 3)
    h.set_density(np.eye(4, dtype="f4")[h.values], [0, 1, 2, 3], h.origin)
    ev, mk = new_event_track(rec, "Ev", ST), new_marker_track(rec, "Mk", ST)
    for t in CUTS:
        ev.add(t, t + 2.5, 1)
        mk.add(t, 2)
    for t in rec.tracks:
        t.link = link
    return _reload(rec)


def _reload(rec):
    save_exp(rec)
    return load_exp(rec.path)


def _by(rec):
    return {t.name: t for t in rec.tracks}


def _abs(rec, x):
    return (rec.start - T0.astimezone(rec.start.tzinfo)).total_seconds() + np.asarray(x)


def _cuts(rec):
    """Transitions of the hypnogram, s since T0."""
    seg = [(a, b) for a, b, c in _by(rec)["Hypno"].segments() if c]        # (unscored between the two files)
    x = [a for a, _b in seg] + [seg[-1][1]]
    assert len(x) == len(CUTS) + 1
    return _abs(rec, x[:3] + x[4:])


def _where(rec, t):
    """Present time (s since T0) of the sample that was at t before."""
    k = int(t >= 7200)
    p = next(p for p in T._positions(rec, A) if p.file.path.endswith(f"_{k}.bin"))
    return float(_abs(rec, p.start + p.rate * (t - 7200 * k) * 100 / rec.groups[0].fs_nominal))


def _follows(rec):
    want = [_where(rec, t) for t in CUTS]
    by = _by(rec)
    assert np.allclose(_abs(rec, [e.start for e in by["Ev"].events]), want, atol=2e-3)
    assert np.allclose(_abs(rec, [m.time for m in by["Mk"].markers]), want, atol=2e-3)
    assert np.allclose(_cuts(rec), want, atol=0.51)
    h = by["Hypno"]
    n = min(len(h.density), len(h.values))
    on = h.values[:n] > 0
    assert np.array_equal(h.density[:n].argmax(axis=1)[on], h.values[:n][on])


def _change(rec, scale, gaps=True):
    g = rec.groups[0]
    snap = T.snapshot(rec)
    with F.scoring_follows(rec):
        g.scale, g.anchor, g.scale_gaps = scale, (g.segments[0].tstart if gaps else None), gaps
    return snap, F.saved(rec)


def _state(rec):
    by = _by(rec)
    return (by["Hypno"].values.copy(), by["Hypno"].density.copy(), [e.start for e in by["Ev"].events],
            [m.time for m in by["Mk"].markers])


@pytest.mark.parametrize("gaps", [True, False])
@pytest.mark.parametrize("scale", [1.002, 0.998])
def test_drift_and_exact_undo(tmp_path, scale, gaps):
    rec = _rec(tmp_path)
    old = _state(rec)
    snap, kept = _change(rec, scale, gaps)
    rec = _reload(rec)
    _follows(rec)
    assert abs(_cuts(rec)[-1] - CUTS[-1]) > 5
    folder = tmp_path / "Events" / F.FOLDER / kept["folder"]
    assert len([f for f in os.listdir(folder) if f.endswith("s.tsv")]) == 3 and len(rec.tracks) == 3
    T.restore(rec, snap, kept)
    rec = _reload(rec)
    for a, b in zip(old, _state(rec)):
        assert np.allclose(a, b, atol=1e-6)
    assert len(os.listdir(folder.parent)) == 1                    # nothing new to keep


def test_undo_keeps_the_scoring_done_since(tmp_path):
    rec = _rec(tmp_path)
    snap, kept = _change(rec, 1.002)
    rec = _reload(rec)
    _by(rec)["Ev"].add(_by(rec)["Ev"].events[0].start + 50, _by(rec)["Ev"].events[0].start + 51, 3)
    rec = _reload(rec)
    T.restore(rec, T.snap_from_json(T.snap_to_json(snap)), kept)
    rec = _reload(rec)
    ev = _by(rec)["Ev"].events
    assert len(ev) == len(CUTS) + 1 and ev[1].code == 3 and ev[0].start == pytest.approx(600, abs=2e-3)
    assert ev[1].start == pytest.approx(600 + 50 / 1.002, abs=2e-3)


def test_not_linked_does_not_move(tmp_path):
    rec = _rec(tmp_path, link="")
    old = _cuts(rec)
    set_time_shift(rec, rec.groups[0], 12.0)
    _snap, kept = _change(rec, 1.002)
    assert kept is None
    rec = _reload(rec)
    assert np.allclose(_cuts(rec), old) and not (tmp_path / "Events" / F.FOLDER).exists()


def test_offset_moves_the_whole_track(tmp_path):
    rec = _rec(tmp_path)
    n = _by(rec)["Hypno"].values.copy()
    set_time_shift(rec, rec.groups[0], 12.25)
    assert F.saved(rec) is None
    rec = _reload(rec)
    assert np.allclose(_cuts(rec), np.array(CUTS) + 12.25) and np.array_equal(_by(rec)["Hypno"].values, n)
    assert all(t.link == A for t in rec.tracks)


def test_one_file_moved(tmp_path):
    rec = _rec(tmp_path)
    set_time_shift(rec, rec.groups[0], 40.0, rec.groups[0].segments[1])
    rec = _reload(rec)
    _follows(rec)
    assert _cuts(rec)[0] == pytest.approx(600) and _cuts(rec)[-1] == pytest.approx(10540)


@pytest.mark.parametrize("gaps", [True, False])
def test_sampling_rate(tmp_path, gaps):
    rec = _rec(tmp_path)
    old, snap = _state(rec), T.snapshot(rec)
    e = T.rate_effect(rec, rec.groups[0], 99.9, gaps)
    r = 100 / 99.9
    assert e.in_file == pytest.approx(DUR * (r - 1)) and e.overlap == 0
    assert e.end == pytest.approx((10800 if gaps else 3600) * (r - 1), abs=1e-6)
    T.set_rates(rec, {"A": 99.9}, gaps)
    kept = F.saved(rec)
    rec = _reload(rec)
    g = rec.groups[0]
    assert g.fs_nominal == 99.9 and g.scale == 1.0
    assert g.segments[1].tstart == load_exp(rec.path).groups[0].segments[0].tstart + (T.timedelta(hours=2))
    assert g.segments[1].start_sample / g.fs == pytest.approx(7200 * (r if gaps else 1), abs=0.01)
    _follows(rec)
    T.restore(rec, T.snap_from_json(T.snap_to_json(snap)), kept)
    rec = _reload(rec)
    assert rec.groups[0].fs_nominal == 100 and rec.groups[0].segments[1].shift == pytest.approx(0, abs=1e-9)
    for a, b in zip(old, _state(rec)):
        assert np.allclose(a, b, atol=1e-6)


def test_lower_rate_can_overlap(tmp_path):
    rec = _make(tmp_path)
    assert T.rate_effect(rec, rec.groups[0], 40, False).overlap == pytest.approx(9000 - 7200)
    assert T.rate_effect(rec, rec.groups[0], 40, True).overlap == 0


def test_linked_to_a_camera(tmp_path):
    rec = _with_camera(tmp_path)
    ev = new_event_track(rec, "Behaviour", ST)
    ev.add(700, 710, 1)
    cam = T.source(rec, TOP)[1]
    T.set_link(rec, cam, ev, True)
    assert ev.link == TOP and T.touches_groups([TOP], rec) and not T.touches_groups(["camera:Side"], rec)
    set_time_shift(rec, rec.groups[0], 3.0)
    assert ev.events[0].start == 700
    set_time_shift(rec, cam, cam.shift + 4.0)
    assert ev.events[0].start == pytest.approx(704)
    T.set_link(rec, cam, ev, False)
    assert ev.link == ""
