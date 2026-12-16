"""Recalage de n'importe quelle source par repères multi-sources : décalage, dérive (avec ou
sans correction des intervalles entre fichiers), groupe ou fichier par fichier, groupes liés,
annuler, retour à l'origine. Enregistrements synthétiques dans un dossier temporaire."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from snoopy.core import timesync as T
from snoopy.io.exp import format_tstart, load_exp, save_exp, write_exp_v2

TZ = timezone(timedelta(hours=1))
T0 = datetime(2026, 3, 1, 8, 0, 0, tzinfo=TZ)
FS = 100
DUR = 3600
STARTS = [T0, T0 + timedelta(hours=2)]
TRUE_SHIFT, TRUE_SCALE = 5.0, 1.0002          # horloge de B : vrai = T0 + 5 + 1,0002 × (lu − T0)


def _make(tmp_path, groups=("A", "B"), link=None):
    out = []
    for name in groups:
        files = []
        for k, st in enumerate(STARTS):
            fn = f"{name}_{k}.bin"
            np.zeros((DUR * FS, 1), "<i2").tofile(tmp_path / fn)
            files.append({"FileName": fn, "TStart": format_tstart(st), "Duration": DUR * 1000})
        g = {"Name": name, "SamplingRate": FS, "AcquisitionType": "int16", "NbChan": 1, "Files": files,
             "Channels": [{"Name": f"{name}1", "AcquisitionRangeMax": 1}]}
        if link and name in link:
            g["SyncLink"] = "L1"
        out.append(g)
    p = str(tmp_path / "t.exp")
    write_exp_v2(p, out)
    return load_exp(p)


def _mark_true(rec, key, true_dt, drifted):
    """Marque d'un événement survenu à l'heure vraie `true_dt` dans la source `key`."""
    _k, g = T.source(rec, key)
    lu = T0 + timedelta(seconds=((true_dt - T0).total_seconds() - TRUE_SHIFT) / TRUE_SCALE) if drifted else true_dt
    seg = next(s for s in g.segments if s.tstart <= lu < s.tstart + timedelta(seconds=DUR))
    return {"file": seg.path.replace("\\", "/").split("/")[-1], "i": int(round((lu - seg.tstart).total_seconds() * FS))}


def _markers(rec, moved=("group:B",)):
    events = [T0 + timedelta(seconds=600), T0 + timedelta(seconds=3000),
              T0 + timedelta(hours=2, seconds=500), T0 + timedelta(hours=2, seconds=3300)]
    out = []
    for e in events:
        marks = {"group:A": _mark_true(rec, "group:A", e, False)}
        for k in moved:
            marks[k] = _mark_true(rec, k, e, True)
        out.append({"marks": marks})
    return out


def _gap(rec, markers, key):
    return max(abs(T.locate(rec, key, m["marks"][key]).t_now - T.locate(rec, "group:A", m["marks"]["group:A"]).t_now)
               for m in markers)


def test_fit_offset_and_drift_whole_group(tmp_path):
    rec = _make(tmp_path)
    mk = _markers(rec)
    assert _gap(rec, mk, "group:B") > 4
    acts, err = T.plan(rec, mk, "group:A", [T.Move("group:B", drift=True, gaps=True)])
    assert not err and abs(acts[0].fit.scale - TRUE_SCALE) < 1e-6
    T.apply(rec, acts)
    save_exp(rec)
    rec = load_exp(rec.path)                                   # fichiers replacés au chargement
    g = T.source(rec, "group:B")[1]
    assert g.scale == pytest.approx(TRUE_SCALE) and g.fs == pytest.approx(FS / TRUE_SCALE)
    assert g.fs_nominal == FS
    assert _gap(rec, mk, "group:B") < 0.02                      # au centième près partout


def test_offset_only_leaves_drift_residuals(tmp_path):
    rec = _make(tmp_path)
    mk = _markers(rec)
    (a,), err = T.plan(rec, mk, "group:A", [T.Move("group:B", drift=False)])
    assert not err and a.fit.scale == 1.0 and max(abs(r) for r in a.residuals.values()) > 0.5


def test_drift_without_gap_correction(tmp_path):
    """Sans correction des intervalles : chaque fichier s'étire depuis son propre début."""
    rec = _make(tmp_path)
    (a,), _e = T.plan(rec, _markers(rec), "group:A", [T.Move("group:B", drift=True, gaps=False)])
    assert a.fit.anchor is None and a.fit.scale_gaps is False
    T.apply(rec, [a])
    save_exp(rec)
    rec2 = load_exp(rec.path)
    g = T.source(rec2, "group:B")[1]
    assert g.scale_gaps is False and g.scale == pytest.approx(a.fit.scale)


def test_file_by_file_offsets(tmp_path):
    rec = _make(tmp_path)
    mk = _markers(rec)
    (a,), err = T.plan(rec, mk, "group:A", [T.Move("group:B", mode="file")])
    assert not err and len(a.files) == 2
    T.apply(rec, [a])
    save_exp(rec)
    rec = load_exp(rec.path)
    g = T.source(rec, "group:B")[1]
    assert g.shift == 0 and all(s.shift != 0 for s in g.segments)
    assert _gap(rec, mk, "group:B") < 0.4                       # décalage seul par fichier (dérive résiduelle)


def test_linked_groups_move_together(tmp_path):
    rec = _make(tmp_path, ("A", "B", "C"), link={"B", "C"})
    mk = _markers(rec, moved=("group:B",))
    acts, err = T.plan(rec, mk, "group:A", [T.Move("group:B", drift=True)], linked=True)
    assert not err and {a.key for a in acts} == {"group:B", "group:C"}
    acts2, _ = T.plan(rec, mk, "group:A", [T.Move("group:B", drift=True)], linked=False)
    assert {a.key for a in acts2} == {"group:B"}
    T.apply(rec, acts)
    save_exp(rec)
    rec = load_exp(rec.path)
    b, c = T.source(rec, "group:B")[1], T.source(rec, "group:C")[1]
    assert b.link == c.link == "L1" and c.scale == pytest.approx(b.scale) and c.shift == pytest.approx(b.shift)


def test_set_link_and_unlink(tmp_path):
    rec = _make(tmp_path, ("A", "B", "C"))
    a, b, c = rec.groups
    T.set_link(rec, a, b, True)
    T.set_link(rec, b, c, True)
    assert a.link and a.link == b.link == c.link
    T.set_link(rec, a, c, False)
    assert c.link == "" and a.link == b.link
    T.set_link(rec, a, b, False)
    assert a.link == b.link == ""


def test_first_group_accepts_drift(tmp_path):
    rec = _make(tmp_path)
    mk = _markers(rec)
    for m in mk:                                     # B devient la référence, A bouge avec dérive (le scorage lié la suit)
        m["marks"]["group:A"], m["marks"]["group:B"] = m["marks"]["group:A"], m["marks"]["group:B"]
    acts, err = T.plan(rec, mk, "group:B", [T.Move("group:A", drift=True)])
    assert [a.key for a in acts] == ["group:A"] and acts[0].fit.drift and not err


def test_undo_and_reset(tmp_path):
    rec = _make(tmp_path)
    snap = T.snapshot(rec)
    acts, _e = T.plan(rec, _markers(rec), "group:A", [T.Move("group:B", drift=True)])
    T.apply(rec, acts)
    g = T.source(rec, "group:B")[1]
    assert g.scale != 1.0 and g.shift != 0.0
    T.restore(rec, snap)
    assert g.scale == 1.0 and g.shift == 0.0
    T.apply(rec, acts)
    T.reset(rec, "group:B")
    assert g.scale == 1.0 and g.shift == 0.0 and g.anchor is None


def test_reset_after_reload(tmp_path):
    """Retour à l'origine après une relance : les heures d'origine sont dans le .exp."""
    rec = _make(tmp_path)
    orig = [(s.tstart, s.start_sample) for s in T.source(rec, "group:B")[1].segments]
    mk = _markers(rec)
    acts, _e = T.plan(rec, mk, "group:A", [T.Move("group:B", drift=True)])
    T.apply(rec, acts)
    save_exp(rec)
    rec = load_exp(rec.path)                                   # « relance du logiciel »
    acts, _e = T.plan(rec, mk, "group:A", [T.Move("group:B", "file")])
    T.apply(rec, acts)                                         # + décalages fichier par fichier
    save_exp(rec)
    rec = load_exp(rec.path)
    g = T.source(rec, "group:B")[1]
    assert g.scale != 1.0 and g.shift != 0.0
    T.reset(rec, "group:B")
    save_exp(rec)
    rec = load_exp(rec.path)                                   # nouvelle relance
    g = T.source(rec, "group:B")[1]
    assert g.scale == 1.0 and g.shift == 0.0 and g.anchor is None and g.fs == FS
    assert all(s.shift == 0.0 for s in g.segments)
    assert [(s.tstart, s.start_sample) for s in g.segments] == orig
    assert _gap(rec, mk, "group:B") > 4                         # décalage d'origine retrouvé


def test_snapshot_json_roundtrip(tmp_path):
    """Historique des recalages gardé dans le .pysleep : l'état passe par du JSON."""
    import json
    rec = _make(tmp_path)
    acts, _e = T.plan(rec, _markers(rec), "group:A", [T.Move("group:B", drift=True)])
    T.apply(rec, acts)
    snap = T.snapshot(rec)
    back = T.snap_from_json(json.loads(json.dumps(T.snap_to_json(snap))))
    assert back == snap
    assert T.snap_from_json({"groups": {"B": "abîmé"}}) is None


def test_gps_offset_and_drift(tmp_path):
    from snoopy.io.gps import GpsTrack
    rec = _make(tmp_path, ("A",))
    gp = GpsTrack("GPS", "x.csv", "t", "lon", "lat")
    gp.rec_start = rec.start
    gp.t_raw = np.arange(0, 10800, 10.0)                      # heures lues (horloge du GPS)
    gp.lon = gp.lat = np.zeros(len(gp.t_raw))
    gp.apply_timing()
    rec.gps.append(gp)
    mk = []
    for e in (600.0, 8000.0):                                 # vrai = 5 + 1,0002 × lu
        lu = (e - TRUE_SHIFT) / TRUE_SCALE
        mk.append({"marks": {"group:A": _mark_true(rec, "group:A", T0 + timedelta(seconds=e), False),
                             "gps:GPS": {"t": (rec.start + timedelta(seconds=lu)).isoformat()}}})
    (a,), err = T.plan(rec, mk, "group:A", [T.Move("gps:GPS", drift=True)])
    T.apply(rec, [a])
    for m in mk:
        assert T.locate(rec, "gps:GPS", m["marks"]["gps:GPS"]).t_now == pytest.approx(
            T.locate(rec, "group:A", m["marks"]["group:A"]).t_now, abs=0.02)


def test_old_pairs_upgraded():
    old = [{"video": {"cam": "Cam1", "file": "v.avi", "v": 1.5}, "signal": {"group": "G", "file": "a.bin", "i": 7}}]
    assert T.upgrade_markers(old) == [{"marks": {"camera:Cam1": {"file": "v.avi", "v": 1.5},
                                                 "group:G": {"file": "a.bin", "i": 7}}}]


def test_preview_model_matches_reference(tmp_path):
    """The preview model gives, for each used mark, its position after the resync (= reference)."""
    rec = _make(tmp_path)
    mk = _markers(rec)
    acts, err = T.plan(rec, mk, "group:A", [T.Move("group:B", drift=True)])
    assert not err
    a = acts[0]
    assert len(a.points) == 4
    for _n, _k, loc, t_ref in a.points:
        assert a.model(loc) == pytest.approx(t_ref, abs=0.02)
    t, c = T.correction_curve(rec, "group:B", a.model)
    ok = ~np.isnan(t)
    assert ok.sum() > 100 and np.isnan(t).sum() == 2          # one gap per file
    # correction grows linearly with the drift: 5 s + 0.0002 × elapsed time
    assert c[ok][0] == pytest.approx(5.0, abs=0.05) and c[ok][-1] > c[ok][0] + 1.0
    # offset only: one constant correction
    acts, _ = T.plan(rec, mk, "group:A", [T.Move("group:B")])
    _t, c = T.correction_curve(rec, "group:B", acts[0].model)
    assert np.nanstd(c) < 1e-6


def test_excluded_marks(tmp_path):
    rec = _make(tmp_path)
    mk = _markers(rec)
    mk[3]["off"] = True
    acts, _ = T.plan(rec, mk, "group:A", [T.Move("group:B", drift=True)])
    assert [p[0] for p in acts[0].points] == [1, 2, 3] and 4 not in acts[0].residuals
    for m in mk[:2]:
        m["off"] = True
    acts, err = T.plan(rec, mk, "group:A", [T.Move("group:B", drift=True)])
    assert not acts[0].fit.drift                                # one mark left: offset only


def test_linked_groups_fitted_together(tmp_path):
    """Marks taken in any group of a linked set (same logger) feed ONE common fit."""
    rec = _make(tmp_path, ("A", "B", "C"), link={"B", "C"})
    full = _markers(rec, moved=("group:B", "group:C"))
    mk = [{"marks": {"group:A": m["marks"]["group:A"], ("group:B" if i < 2 else "group:C"):
                     m["marks"]["group:B" if i < 2 else "group:C"]}} for i, m in enumerate(full)]
    acts, err = T.plan(rec, mk, "group:A", [T.Move("group:B", drift=True), T.Move("group:C", drift=True)])
    assert not err and {a.key for a in acts} == {"group:B", "group:C"}
    main = next(a for a in acts if not a.linked_from)
    assert len(main.points) == 4 and {p[1] for p in main.points} == {"group:B", "group:C"}
    assert main.fit.scale == pytest.approx(TRUE_SCALE, abs=2e-6)
    lk = next(a for a in acts if a.linked_from)
    assert lk.fit is main.fit
