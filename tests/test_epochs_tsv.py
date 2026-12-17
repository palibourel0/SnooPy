"""State tracks on disk: .epochs.tsv (one line per bout) + .density.tsv; old .H read, never modified."""
import os
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from test_tracks import STATES, _make_rec

from snoopy.io.csvexport import export_epoch_tables, export_h_files, resampled
from snoopy.io.exp import (events_dir, export_track_files, import_track_file, load_exp, new_epoch_track, owner_id,
                           save_exp, save_tracks)
from snoopy.scoring import EpochTrack, State
from snoopy.scoring.follow import TimeMap, remap
from snoopy.scoring.tracks import load_epoch_manifest, read_tsv

TZ = timezone(timedelta(hours=1))
T0 = datetime(2026, 1, 1, 8, 0, 0, tzinfo=TZ)


def _track(tmp_path, starts=(T0,), **kw):
    rec = _make_rec(tmp_path, list(starts), dur_s=600)
    return rec, new_epoch_track(rec, "Hypno", STATES, **({"epoch": 5} | kw))


def _reload(rec):
    save_exp(rec)
    rec = load_exp(rec.path)
    return rec, rec.tracks[0]


def test_one_line_per_bout(tmp_path):
    rec, t = _track(tmp_path)
    t.set_range(100, 200, 1)
    t.set_range(200, 230, 2)
    save_exp(rec)
    meta, states, rows = read_tsv(t.path)
    assert [(r["start_s"], r["end_s"], r["code"], r["label"]) for r in rows] == [
        ("0", "100", "0", "ND"), ("100", "200", "1", "WK"), ("200", "230", "2", "SWS"), ("230", "600", "0", "ND")]
    assert rows[1]["start_time"] == "2026-01-01T08:01:40.000+01:00" and meta["tstart"].startswith("2026-01-01T08:00:00")
    assert open(t.path, encoding="utf-8").readline() == "# PySleep epochs 2\n"
    assert sorted(os.listdir(events_dir(rec))) == ["test_Hypno.epochs.tsv"]


def test_gap_between_recordings_is_not_covered(tmp_path):
    rec, t = _track(tmp_path, [T0, T0 + timedelta(seconds=1200)])
    t.set_range(0, rec.duration, 1)
    t.set_epoch(900, 2)                                    # no recording there
    rec, t2 = _reload(rec)
    assert len(read_tsv(t2.path)[2]) == 2 and [(s.start, s.n) for s in t2.spans] == [(0, 600), (1200, 600)]
    assert np.array_equal(t.values, t2.values) and t2.value_at(900) == 0 and t2.value_at(1300) == 1


@pytest.mark.parametrize("rate, epoch", [(1 / 30, 30), (10, 2), (4, 0.25), (1, 5)])
def test_roundtrip_rates(tmp_path, rate, epoch):
    rec, t = _track(tmp_path, [T0 + timedelta(milliseconds=250)], rate=rate, epoch=epoch)
    t.values[:] = np.random.default_rng(0).integers(0, 3, len(t.values))
    _rec, t2 = _reload(rec)
    assert np.array_equal(t.values, t2.values) and t2.rate == pytest.approx(rate) and t2.epoch == epoch
    assert t2.origin == pytest.approx(t.origin, abs=1e-3)


def _legacy(tmp_path, density=True, missing=False):
    """Track written by a version before the TSV: header, two .H, density .bin."""
    rec = _make_rec(tmp_path, [T0, T0 + timedelta(seconds=1200)], dur_s=600)
    rec = (save_exp(rec), load_exp(rec.path))[1]
    ev = tmp_path / "Events"
    ev.mkdir(exist_ok=True)
    v = np.zeros((2, 600), "<i2")
    v[0, 100:200], v[1, 50:60] = 1, 2
    for k in range(2):
        if not (missing and k):
            v[k].tofile(ev / f"H_{k}.H")
    head = ["# PySleep epochs 1", "# name\tHypno", f"# recording\t{owner_id(rec)}", f"# tstart\t{T0.isoformat()}",
            "# epoch\t5", "# rate\t1", "# dtype\tint16", "# default\t0"]
    if density:
        np.tile(np.float32([0.2, 0.8]), (1800, 1)).astype("<f4").tofile(ev / "H_density.bin")
        head += ["# density\tH_density.bin", "# density_codes\t1,2"]
    head += ["# state\t1\tWK\t1\t#0000ff\t\t", "# state\t2\tSWS\t2\t#ff0000\t\t", "file\ttstart\tn"]
    rows = [f"H_{k}.H\t{(T0 + timedelta(seconds=1200 * k)).isoformat()}\t600" for k in range(2)]
    (ev / "old.epochs.tsv").write_text("\n".join(head + rows) + "\n", encoding="utf-8")
    return rec, ev


def test_old_h_files_converted_on_first_save(tmp_path):
    rec, ev = _legacy(tmp_path)
    before = {p.name: p.read_bytes() for p in ev.iterdir()}
    rec = load_exp(rec.path)
    (t,) = rec.tracks
    assert t.value_at(150) == 1 and t.value_at(1255) == 2 and len(t.spans) == 2 and np.allclose(t.density[0], [0.2, 0.8])
    assert save_tracks(rec) == 0 and {p.name: p.read_bytes() for p in ev.iterdir()} == before    # only opened
    t.set_epoch(300, 2)
    save_tracks(rec)
    for n in ("H_0.H", "H_1.H", "H_density.bin"):
        assert (ev / n).read_bytes() == before[n]
    assert (ev / "old.epochs.tsv.v1.bak").read_bytes() == before["old.epochs.tsv"]
    t2 = load_exp(rec.path).tracks[0]
    assert np.array_equal(t.values, t2.values) and np.allclose(t2.density, t.density, atol=5e-4)
    assert t2.density_codes == [1, 2] and not t2.legacy and (ev / "old.density.tsv").is_file()


def test_missing_h_file_is_reported_and_not_erased(tmp_path):
    rec, ev = _legacy(tmp_path, density=False, missing=True)
    rec = load_exp(rec.path)
    (t,) = rec.tracks
    assert len(rec.track_problems) == 1 and "H_1.H" in rec.track_problems[0]
    t.ensure_covers(rec.duration)
    t.cover([(0, rec.duration)])
    assert not t.dirty and save_tracks(rec) == 0 and (ev / "old.epochs.tsv").read_text("utf-8").startswith("# PySleep epochs 1")


def test_file_written_by_hand(tmp_path):
    """Only the scored bouts, any order, label without code, decimal comma, minimal header."""
    rec, _t = _track(tmp_path)
    rec.tracks.clear()
    save_exp(rec)
    os.makedirs(events_dir(rec), exist_ok=True)
    p = os.path.join(events_dir(rec), "mine.epochs.tsv")
    with open(p, "w", encoding="utf-8") as f:
        f.write(f"# PySleep epochs 2\n# recording\t{owner_id(rec)}\n# epoch\t5\n# state\t1\tWK\n# state\t2\tSWS\n"
                "start_s\tend_s\tcode\tlabel\n100,0\t150,0\t\tSWS\n20\t40\t1\t\n")
    rec = load_exp(rec.path)
    (t,) = rec.tracks
    assert t.value_at(120) == 2 and t.value_at(30) == 1 and t.value_at(60) == 0 and not rec.track_problems
    t.cover([(0, 600)])                                    # done when the track becomes the scored one
    t.set_epoch(400, 1)
    t.set_epoch(2, 1)
    _rec, t = _reload(rec)
    assert t.value_at(402) == 1 and t.value_at(2) == 1 and len(t.spans) == 1


@pytest.mark.parametrize("row", ["abc\t10\t1\t", "0\t10\t\tUnknown", "1767250800\t1767250810\t1\t"])
def test_unreadable_file_is_reported(tmp_path, row):
    rec, _t = _track(tmp_path)
    rec.tracks.clear()
    save_exp(rec)
    os.makedirs(events_dir(rec), exist_ok=True)
    p = os.path.join(events_dir(rec), "bad.epochs.tsv")
    text = f"# PySleep epochs 2\n# recording\t{owner_id(rec)}\nstart_s\tend_s\tcode\tlabel\n0\t5\t1\t\n{row}\n"
    open(p, "w", encoding="utf-8").write(text)
    rec = load_exp(rec.path)
    assert not rec.tracks and len(rec.track_problems) == 1 and "bad.epochs.tsv" in rec.track_problems[0]
    save_tracks(rec)
    assert open(p, encoding="utf-8").read() == text


def test_density_file(tmp_path):
    rec, t = _track(tmp_path)
    t.set_density(np.tile(np.float32([0.1234, 0.8766]), (300, 1)), [1, 2], rec_offset=t.origin)
    save_exp(rec)
    lines = open(t.density_path, encoding="utf-8").read().splitlines()
    assert lines[4:7] == ["# codes\t1\t2", "start_s\tWK\tSWS", "0\t0.123\t0.877"] and len(lines) == 6 + 300
    stamp = os.stat(t.density_path).st_mtime_ns
    t.set_epoch(50, 2)
    save_exp(rec)
    assert os.stat(t.density_path).st_mtime_ns == stamp    # scoring does not rewrite it
    t.shift(10.0)
    _rec, t2 = _reload(rec)
    assert os.stat(t.density_path).st_mtime_ns != stamp and t2.origin == 10
    assert np.allclose(t2.density[299], [0.123, 0.877]) and not t2.density[300:].any()
    os.remove(t2.density_path)                             # lost: the scoring stays, and it is said
    rec3 = load_exp(rec.path)
    assert rec3.tracks[0].density is None and rec3.tracks[0].value_at(62) == 2 and len(rec3.track_problems) == 1


def test_files_moved_apart_leave_an_uncovered_gap(tmp_path):
    rec, t = _track(tmp_path, [T0, T0 + timedelta(seconds=600)])
    t.set_range(0, 1200, 1)
    assert len(t.spans) == 1
    remap(t, TimeMap([(0, 600, 0, 600), (600, 1200, 900, 1500)]))
    assert [(s.start, s.n) for s in t.spans] == [(0, 600), (900, 600)]
    assert t.value_at(750) == 0 and t.value_at(599) == 1 and t.value_at(900) == 1 and t.value_at(1499) == 1


def test_exports(tmp_path):
    rec, t = _track(tmp_path, [T0 + timedelta(seconds=2), T0 + timedelta(seconds=1202)])
    t.values[:7] = [1, 1, 2, 2, 2, 1, 1]                   # majority at 5 s: SWS, then unscored
    assert resampled(t, 5)[0][:2].tolist() == [2, 0] and resampled(t, 0.5)[0][:6].tolist() == [1, 1, 1, 1, 2, 2]
    out = str(tmp_path / "out")
    (p,) = export_epoch_tables(rec, [t], out)
    rows = open(p, encoding="utf-8-sig").read().splitlines()
    assert rows[1] == "3.000,5,2026-01-01 08:00:05.000000,2,SWS"
    assert len(rows) == 1 + sum(s.n for s in t.spans) / 5
    h = export_h_files(rec, [t], out)
    assert [os.path.basename(x) for x in h] == ["Hypno_2026-01-01_08-00-05-000.H", "Hypno_2026-01-01_08-20-05-000.H"]
    v = np.fromfile(h[0], "<u2")
    assert len(v) == 595 and v[:8].tolist() == [1, 1, 2, 2, 2, 1, 1, 0]
    (q,) = export_track_files(rec, [t], out)
    assert np.array_equal(import_track_file(rec, q).values, t.values)


def test_month_at_one_second_is_fast(tmp_path):
    n = 30 * 86400
    t = EpochTrack("Long", [State(k, f"S{k}") for k in range(4)], epoch=1)
    t.add_span(T0, T0, T0 + timedelta(seconds=n))
    t.values[:] = np.repeat(np.random.default_rng(1).integers(0, 4, n // 60), 60)
    t.path = str(tmp_path / "x.epochs.tsv")
    a = time.perf_counter()
    t.save()
    b = time.perf_counter()
    r = load_epoch_manifest(t.path, T0)
    c = time.perf_counter()
    assert np.array_equal(r.values, t.values)
    print(f"save {b - a:.2f} s, load {c - b:.2f} s, {os.path.getsize(t.path) / 1e6:.1f} MB")
    assert b - a < 5 and c - b < 5


def test_undo_after_the_track_was_extended(tmp_path):
    """The undo step keeps the place of the values: a track extended before its start in between stays aligned."""
    from snoopy.gui.scoring import Scoring
    rec, t = _track(tmp_path)
    t.set_range(300, 320, 1)
    track, data = Scoring._state_of(t)
    t.set_range(400, 420, 2)
    t.cover([(-60, 600)])
    assert t.origin == -60 and t.value_at(310) == 1
    Scoring._restore(track, data)
    assert t.origin == 0 and t.value_at(310) == 1 and t.value_at(410) == 0 and len(t.values) == 600


def test_rounded_rate_of_an_older_version(tmp_path):
    """One value per 30 s: older versions wrote "0.0333333"; the times must stay whole numbers of epochs."""
    p = tmp_path / "x.epochs.tsv"
    p.write_text("# PySleep epochs 2\n# epoch\t30\n# rate\t0.0333333\n# default\t0\n# state\t1\tW\n"
                 "start_s\tend_s\tcode\n0\t30.00003\t1\n2592002.592\t2592032.592\t1\n", encoding="utf-8")
    t = load_epoch_manifest(str(p), None)
    assert t.rate == 1 / 30 and [b[:2] for b in t.bouts()] == [(0, 1), (86400, 86401)]
    t.save()
    rows = [x.split("\t")[:2] for x in p.read_text(encoding="utf-8").splitlines() if x[0].isdigit()]
    assert rows == [["0", "30"], ["2592000", "2592030"]]
