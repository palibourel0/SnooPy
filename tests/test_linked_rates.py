"""Sampling rate corrected together with the linked groups; marks deleted after a correction."""
import numpy as np
import pytest
from test_timesync import _make

from snoopy.core import timesync as T
from snoopy.io.exp import load_exp, save_exp


def _reload(rec):
    save_exp(rec)
    return load_exp(rec.path)


def _linked(tmp_path):
    rec = _make(tmp_path)
    T.set_link(rec, rec.groups[0], rec.groups[1], True)
    return _reload(rec)


def _ends(rec):
    return {g.name: [(p.start, p.end) for p in T._positions(rec, "group:" + g.name)] for g in rec.groups}


def test_rates_of_the_linked_groups(tmp_path):
    rec = _make(tmp_path)
    a, b = rec.groups[:2]
    assert T.linked_rates(rec, {a.name: a.fs * 0.999}) == {a.name: a.fs * 0.999}       # not linked
    T.set_link(rec, a, b, True)
    got = T.linked_rates(rec, {a.name: a.fs * 0.999})
    assert set(got) == {a.name, b.name} and got[b.name] == pytest.approx(b.fs * 0.999, rel=1e-12)
    typed = {a.name: a.fs * 0.999, b.name: b.fs * 1.01}
    assert T.linked_rates(rec, typed) == typed                                         # typed values kept


@pytest.mark.parametrize("gaps", [True, False])
def test_linked_groups_stay_together(tmp_path, gaps):
    rec = _linked(tmp_path)
    old, snap = _ends(rec), T.snapshot(rec)
    a, b = rec.groups[:2]
    rates = T.linked_rates(rec, {a.name: a.fs * 0.999})
    effect = {g.name: T.rate_effect(rec, g, rates[g.name], gaps, rates).end for g in (a, b)}
    T.set_rates(rec, rates, gaps)
    rec = _reload(rec)
    new, r = _ends(rec), 1 / 0.999
    t0 = min(old[n][0][0] for n in rates)
    for n in rates:
        want = [(t0 + (s - t0) * r, t0 + (e - t0) * r) if gaps else (s, s + (e - s) * r) for s, e in old[n]]
        assert np.allclose(new[n], want, atol=0.02)
        assert new[n][-1][1] - old[n][-1][1] == pytest.approx(effect[n], abs=0.02)
    T.restore(rec, T.snap_from_json(T.snap_to_json(snap)))
    back = _ends(_reload(rec))
    assert all(np.allclose(back[n], old[n], atol=1e-3) for n in rates)


def test_dialog(tmp_path):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])          # noqa: F841
    from snoopy.gui.ratedlg import RateDialog
    rec = _linked(tmp_path)
    a, b = rec.groups[:2]
    d = RateDialog(rec)
    assert not d.mates.isChecked() and not d.mates.isEnabled()
    d.table.item(0, 3).setText(f"{a.fs * 0.999:.10g}")
    assert d.mates.isEnabled() and set(d.rates()) == {a.name} and any("⚠" in x and b.name in x for x in d.lines())
    d.mates.setChecked(True)
    assert set(d.rates()) == {a.name, b.name} and any(x.startswith(b.name) for x in d.lines())


def test_marks_deleted_after_a_correction(tmp_path):
    """The correction is kept without the marks; applied again, it is computed from the remaining marks only."""
    rec = _make(tmp_path)
    ref, mov = ("group:" + g.name for g in rec.groups[:2])
    def mk(t, d):
        return {"marks": {ref: T.mark_for(rec, ref, t + d), mov: T.mark_for(rec, mov, t)}}
    p = T._positions(rec, mov)[0]
    marks = [mk(p.start + 100, 2.0), mk(p.start + 2000, 3.0)]
    acts, err = T.plan(rec, marks, ref, [T.Move(mov, drift=True)])
    assert not err and acts[0].fit.drift
    T.apply(rec, acts)
    rec = _reload(rec)
    done = _ends(rec)
    assert _ends(_reload(rec)) == done
    acts, err = T.plan(rec, [], ref, [T.Move(mov, drift=True)])                        # all deleted
    assert not acts and err
    acts, err = T.plan(rec, marks, ref, [T.Move(mov, drift=True)])                     # all kept: same result
    T.apply(rec, acts)
    assert np.allclose(_ends(_reload(rec))[mov[6:]], done[mov[6:]], atol=0.05)
    acts, err = T.plan(rec, marks[:1], ref, [T.Move(mov, drift=True)])                 # one left: drift lost
    assert not acts[0].fit.drift
    T.apply(rec, acts)
    rec = _reload(rec)
    assert T.source(rec, mov)[1].scale == 1.0
