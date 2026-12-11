"""Retrait de fichiers .bin d'un .exp (navigateur, groupe déverrouillé ▸ clic droit ▸ Retirer) :
snoopy.io.expedit.remove_signal_files, données synthétiques."""
import gc
import os
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from test_appendbin import T0, _hyp, _make, _second_logger  # noqa: E402

from snoopy.io.exp import load_exp, save_exp  # noqa: E402
from snoopy.io.expedit import remove_signal_files  # noqa: E402
from snoopy.plugins.phynitty.appendbin import append_bins, plan_append  # noqa: E402


def _three(tmp_path):
    """3 fichiers de 10 min (T0, T0+15, T0+30) ; hypnogramme : 1 sur le 1er fichier, 2 ailleurs."""
    exp, bdir = _make(tmp_path, [T0, T0 + timedelta(minutes=15), T0 + timedelta(minutes=30)])
    rec = load_exp(exp)
    t = _hyp(rec)
    t.set_range(0, 600, 1)
    t.set_range(15 * 60, 40 * 60, 2)
    save_exp(rec)
    paths = [s.path for s in rec.groups[0].segments]
    del rec, t
    gc.collect()
    return exp, bdir, paths


def _state_at(rec, dt):
    return _hyp(rec).value_at((dt - rec.start).total_seconds())


def test_remove_middle_file_keeps_bin_and_scoring(tmp_path):
    exp, _bdir, paths = _three(tmp_path)
    raw, mtime = open(paths[1], "rb").read(), os.path.getmtime(paths[1])
    rec, bak, n = remove_signal_files(exp, "Ephy", [paths[1]])
    assert n == 1 and os.path.isfile(bak) and ".before_remove_" in bak
    assert [os.path.normcase(s.path) for s in rec.groups[0].segments] == \
        [os.path.normcase(p) for p in (paths[0], paths[2])]
    assert open(paths[1], "rb").read() == raw and os.path.getmtime(paths[1]) == mtime   # .bin intact
    del rec
    gc.collect()
    rec = load_exp(exp)
    assert _state_at(rec, T0 + timedelta(minutes=5)) == 1
    assert _state_at(rec, T0 + timedelta(minutes=35)) == 2
    del rec
    gc.collect()


def test_remove_first_file_moves_start_but_not_scoring(tmp_path):
    exp, _bdir, paths = _three(tmp_path)
    rec, _bak, _n = remove_signal_files(exp, "Ephy", [paths[0]])
    del rec
    gc.collect()
    rec = load_exp(exp)
    assert abs((rec.start - (T0 + timedelta(minutes=15))).total_seconds()) < 1e-3
    assert _state_at(rec, T0 + timedelta(minutes=16)) == 2         # même heure absolue, même état
    del rec
    gc.collect()


def test_remove_second_logger_group(tmp_path):
    exp, _d2, new = _second_logger(tmp_path)
    rec, _b, _h = append_bins(plan_append(exp, new))
    assert [g.name for g in rec.groups] == ["Imu", "Imu 2"]
    del rec
    gc.collect()
    rec, _bak, n = remove_signal_files(exp, "Imu 2", None)
    assert n == 2 and [g.name for g in rec.groups] == ["Imu"]
    assert all(os.path.isfile(p) for p in new)
    assert _hyp(rec).value_at(300) == 2                       # scorage intact
    del rec
    gc.collect()


def test_refusals(tmp_path):
    exp, bdir = _make(tmp_path, [T0])
    only = load_exp(exp).groups[0].segments[0].path
    gc.collect()
    before = open(exp, "rb").read()
    with pytest.raises(ValueError):                     # dernier fichier de l'enregistrement
        remove_signal_files(exp, "Ephy", [only])
    with pytest.raises(ValueError):                     # fichier d'un autre groupe / inconnu
        remove_signal_files(exp, "Ephy", [str(bdir / "nope.bin")])
    with pytest.raises(ValueError):
        remove_signal_files(exp, "Nope", None)
    assert open(exp, "rb").read() == before             # .exp inchangé
    assert not [f for f in os.listdir(tmp_path) if ".before_remove_" in f]
