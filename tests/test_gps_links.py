"""GPS traces linked to another source: same correction, scoring that follows them."""
from datetime import timedelta

import numpy as np
import pytest
from test_sync_links import EPHY, SIDE, TOP, _make, _markers, _reload

from snoopy.core import timesync as T
from snoopy.io.exp import new_event_track, set_time_shift
from snoopy.io.gps import import_csv
from snoopy.scoring.tracks import State

GPS = "gps:Collar"


def _rec(tmp_path, link=TOP):
    rec = _make(tmp_path)
    p = tmp_path / "collar.csv"
    at = [rec.start + timedelta(seconds=s) for s in range(0, 8000, 10)]
    p.write_text("time,lon,lat\n" + "\n".join(f"{d:%Y-%m-%d %H:%M:%S},{4 + i * 1e-4},45" for i, d in enumerate(at)))
    g = import_csv(rec, str(p), "Collar", "time", "lon", "lat", "local")
    if not any(g is x for x in rec.gps):
        rec.gps.append(g)
    if link:
        T.set_link(rec, T.source(rec, link)[1], g, True)
    return _reload(rec)


def _event(rec):
    tr = new_event_track(rec, "Ev", [State(1, "Dive")])
    tr.add(1000.0, 1010.0, 1)
    return tr


def test_link_saved_and_relative(tmp_path):
    rec = _rec(tmp_path, EPHY)
    g = rec.gps[0]
    assert T.is_relative(g) and g.link == rec.groups[0].link and T.source_key(rec, g) == GPS
    assert T.linked_keys(rec, EPHY) == [GPS]
    rec.gps.remove(g)
    T.drop_single_links(rec)
    assert rec.groups[0].link == ""


def test_gps_follows_an_offset(tmp_path):
    rec = _rec(tmp_path)
    t0 = rec.gps[0].t.copy()
    cam = T.source(rec, TOP)[1]
    T.move_with_linked(rec, TOP, lambda: set_time_shift(rec, cam, cam.shift + 5.0))
    assert np.allclose(rec.gps[0].t, t0 + 5.0, atol=1e-5)
    assert np.allclose(_reload(rec).gps[0].t, t0 + 5.0, atol=1e-5)


@pytest.mark.parametrize("lead", [EPHY, GPS])
def test_drift_in_both_directions(tmp_path, lead):
    """Side is the reference (continuous marks); the drift of one source goes to the other."""
    rec = _rec(tmp_path, EPHY)
    t0 = rec.gps[0].t.copy()
    e0 = rec.groups[0].segments[0].start_sample / rec.groups[0].fs
    tr = _event(rec)
    T.set_link(rec, rec.gps[0], tr, True)
    assert tr.link == GPS
    marks = []
    for t in (300, 3000, 4500, 7500):
        marks.append({"marks": {lead: T.mark_for(rec, lead, t), SIDE: T.mark_for(rec, SIDE, t + 3 + 1e-3 * t)}})
    snap = T.snapshot(rec)
    acts, errs = T.plan(rec, marks, SIDE, [T.Move(lead, drift=True)])
    assert not errs and {a.key for a in acts} == {EPHY, GPS}
    T.apply(rec, acts)
    assert np.allclose(rec.gps[0].t, t0 * 1.001 + 3, atol=0.03)
    assert tr.events[0].start == pytest.approx(1004.0, abs=0.03)     # the scoring follows the trace
    pos = T._positions(rec, EPHY)[0]
    assert pos.start == pytest.approx(e0 + 3, abs=0.03) and pos.rate == pytest.approx(1.001, abs=1e-5)
    T.restore(rec, snap)
    assert np.allclose(rec.gps[0].t, t0) and tr.events[0].start == pytest.approx(1000.0, abs=1e-6)


def test_marks_of_the_trace_place_its_partner(tmp_path):
    """Only the GPS trace is marked: the linked camera gets the correction too."""
    rec = _rec(tmp_path)
    before = T._positions(rec, TOP)[0].start
    acts, errs = T.plan(rec, _markers(rec, GPS, 4.0), EPHY, [T.Move(TOP)])
    assert not errs
    T.apply(rec, acts)
    assert T._positions(rec, TOP)[0].start == pytest.approx(before + 4.0, abs=0.06)


def test_back_to_original_moves_the_scoring(tmp_path):
    rec = _rec(tmp_path)
    g = rec.gps[0]
    tr = _event(rec)
    T.set_link(rec, g, tr, True)
    T.apply(rec, [T.Action(GPS, "gps", "group", fit=T.Fit(7.0))])
    assert tr.events[0].start == pytest.approx(1007.0)
    T.reset(rec, GPS)
    assert tr.events[0].start == pytest.approx(1000.0)
