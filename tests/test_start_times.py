"""Start times typed for a source or one of its files: linked sources, drift, scoring, undo.
Synthetic recordings in a temporary folder."""
from datetime import datetime, timedelta

import numpy as np
import pytest
from test_scoring_follow import _by, _rec
from test_sync_links import MOVE, TOP, _make as _with_camera
from test_timesync import _make

from snoopy.core import timesync as T
from snoopy.io.exp import load_exp, save_exp
from snoopy.scoring import follow as F

A, B = "group:A", "group:B"


def _reload(rec):
    save_exp(rec)
    return load_exp(rec.path)


def _at(rec, key):
    """Absolute start and end of the files, in the order of the .exp."""
    return np.array([[(rec.start + timedelta(seconds=x)).timestamp() for x in (p.start, p.end)]
                     for p in T._positions(rec, key)])


def _id(rec, key, i):
    return id(T._positions(rec, key)[i].file)


def _do(rec, moves, linked=True):
    T.apply(rec, T.plan_starts(rec, moves, linked))
    return _reload(rec)


@pytest.mark.parametrize("linked", [True, False])
def test_group_and_linked_group(tmp_path, linked):
    rec = _make(tmp_path)
    T.set_link(rec, rec.groups[0], rec.groups[1], True)
    rec = _reload(rec)
    a, b, origin = _at(rec, A), _at(rec, B), [s.tstart for s in rec.groups[0].segments]
    rec = _do(rec, {A: (-90.25, {})}, linked)
    assert np.allclose(_at(rec, A), a - 90.25, atol=1e-3)
    assert np.allclose(_at(rec, B), b - 90.25 * linked, atol=1e-3)
    assert [s.tstart for s in rec.groups[0].segments] == origin                # original times kept


def test_one_file_and_its_group(tmp_path):
    rec = _make(tmp_path)
    T.set_link(rec, rec.groups[0], rec.groups[1], True)
    rec = _reload(rec)
    a, b, snap = _at(rec, A), _at(rec, B), T.snapshot(rec)
    rec = _do(rec, {A: (0.0, {_id(rec, A, 1): 30.0})})
    for k, x in ((A, a), (B, b)):
        assert np.allclose(_at(rec, k), x + [[0], [30]], atol=1e-3)
    rec = _do(rec, {A: (5.0, {_id(rec, A, 1): -30.0})})
    for k, x in ((A, a), (B, b)):
        assert np.allclose(_at(rec, k), x + [[5], [0]], atol=1e-3)
    T.restore(rec, snap)
    assert np.allclose(_at(_reload(rec), B), b, atol=1e-3)


@pytest.mark.parametrize("gaps", [True, False])
def test_with_a_drift(tmp_path, gaps):
    rec = _make(tmp_path)
    g = rec.groups[0]
    g.shift, g.scale, g.anchor, g.scale_gaps = 2.0, 1.01, g.segments[0].tstart if gaps else None, gaps
    rec = _reload(rec)
    a = _at(rec, A)
    rec = _do(rec, {A: (10.0, {_id(rec, A, 1): 40.0})})
    assert np.allclose(_at(rec, A), a + [[10], [40]], atol=1e-3)


def test_camera_file_and_the_channels_computed_from_it(tmp_path):
    rec = _with_camera(tmp_path)
    c, m = _at(rec, TOP), _at(rec, MOVE)
    rec = _do(rec, {TOP: (0.0, {_id(rec, TOP, 1): 12.5})})
    assert np.allclose(_at(rec, TOP), c + [[0], [12.5]], atol=1e-3)
    assert np.allclose(_at(rec, MOVE), m + [[0], [12.5]], atol=0.05)


def test_scoring_follows_and_undo(tmp_path):
    rec = _rec(tmp_path)
    t0 = rec.start
    cuts = lambda r: [(r.start - t0).total_seconds() + e.start for e in _by(r)["Ev"].events]  # noqa: E731
    old, snap = np.array(cuts(rec)), T.snapshot(rec)
    T.apply(rec, T.plan_starts(rec, {A: (0.0, {_id(rec, A, 1): 60.0})}))
    kept = F.saved(rec)
    rec = _reload(rec)
    assert np.allclose(cuts(rec), old + 60.0 * (old >= 7200), atol=1e-3)
    T.restore(rec, snap, kept)
    assert np.allclose(cuts(_reload(rec)), old, atol=1e-3)


def test_typed_times():
    from snoopy.gui.startdlg import fmt_time, read_time
    now = datetime(2026, 3, 1, 8, 0, 0, 250000).astimezone()
    assert read_time(fmt_time(now), now) == now
    assert read_time("9:05:10,5", now) == now.replace(hour=9, minute=5, second=10, microsecond=500000)
    assert read_time("2026-03-02T00:00", now) == now.replace(day=2, hour=0, microsecond=0)
    assert all(read_time(x, now) is None for x in ("", "abc", "25:00", "12", "2026-13-01 08:00"))


def test_dialog(tmp_path):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])          # noqa: F841
    from snoopy.gui.startdlg import NEW, SHIFT, StartDialog
    rec = _make(tmp_path)
    T.set_link(rec, rec.groups[0], rec.groups[1], True)
    rec = _reload(rec)
    d = StartDialog(rec)
    top = d.tree.topLevelItem(0)
    assert top.childCount() == 2 and not d.b_ok.isEnabled() and not d.lines()
    top.setText(SHIFT, "3600")                                # whole group: its files and the linked group
    assert d.b_ok.isEnabled() and d.moves() == {A: (3600.0, {})} and {a.key for a in d.actions()} == {A, B}
    assert top.child(1).text(SHIFT) == "+3600.000" and top.child(1).text(NEW) != top.child(1).text(NEW - 1)
    top.child(1).setText(NEW, top.child(1).text(NEW - 1))      # this file stays
    assert d.moves() == {A: (3600.0, {_id(rec, A, 1): 0.0})}
    d.mates.setChecked(False)
    assert {a.key for a in d.actions()} == {A} and any("⚠" in x and "B" in x for x in d.lines())
    top.setText(NEW, "nonsense")
    assert not d.b_ok.isEnabled()
    top.setText(SHIFT, "0")
    assert not d.moves() and not d.b_ok.isEnabled() and not d._bad
    top.setText(SHIFT, "4000")                                 # file kept at 0: it would be overlapped
    top.child(1).setText(SHIFT, "0")
    assert any("⚠" in x and "400.000" in x for x in d.lines())
