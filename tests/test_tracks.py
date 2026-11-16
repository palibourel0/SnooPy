"""Tests des pistes de scorage et de l'aller-retour EXP v2 (données synthétiques)."""
import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pysleep.io.exp import (format_tstart, load_exp, new_epoch_track, new_event_track,  # noqa: E402
                            parse_tstart, save_exp, write_exp_v2)
from pysleep.scoring import EpochTrack, State  # noqa: E402
from pysleep.scoring.tracks import aligned_start  # noqa: E402

TZ = timezone(timedelta(hours=1))
STATES = [State(0, "ND", "0", "#808080"), State(1, "WK", "1", "#0000ff"), State(2, "SWS", "2", "#ff0000")]


def test_tstart_roundtrip():
    dt = datetime(2026, 10, 25, 11, 9, 0, 880000, TZ)
    s = format_tstart(dt)
    assert s == "2026-10-25T11:09:00.880+01:00"
    assert parse_tstart(s) == dt
    assert parse_tstart("2026-10-25T10:09:00.880Z") == dt           # UTC
    assert parse_tstart("2026-10-25T11:09:00.880").tzinfo is not None  # ancien format -> heure locale


def test_aligned_start():
    d = datetime(2026, 10, 25, 11, 9, 0, 880000, TZ)
    assert aligned_start(d, 30) == datetime(2026, 10, 25, 11, 9, 30, tzinfo=TZ)
    assert aligned_start(d, 5) == datetime(2026, 10, 25, 11, 9, 5, tzinfo=TZ)
    assert aligned_start(d, 120) == datetime(2026, 10, 25, 11, 10, 0, tzinfo=TZ)
    exact = datetime(2026, 10, 25, 11, 9, 30, tzinfo=TZ)
    assert aligned_start(exact, 30) == exact


def _make_rec(tmp_path, starts, dur_s=3600, fs=100, nch=2):
    """Écrit des .bin int16 + un .exp v2 ; starts : liste de datetimes (un .bin chacun)."""
    files = []
    for k, st in enumerate(starts):
        name = f"rec_{k}.bin"
        np.zeros((int(dur_s * fs), nch), "<i2").tofile(tmp_path / name)
        files.append({"FileName": name, "TStart": format_tstart(st), "Duration": dur_s * 1000})
    chans = [{"Name": f"C{i}", "AcquisitionRangeMax": 1} for i in range(nch)]
    p = str(tmp_path / "test.exp")
    write_exp_v2(p, [{"Name": "G", "SamplingRate": fs, "AcquisitionType": "int16", "NbChan": nch,
                      "Files": files, "Channels": chans}])
    return load_exp(p)


def test_epoch_track_multi_file_multi_day_alignment(tmp_path):
    # 3 fichiers sur 2 jours, débuts non alignés
    t = datetime(2026, 10, 25, 23, 0, 7, 250000, TZ)
    starts = [t, t + timedelta(hours=1, seconds=13.4), t + timedelta(hours=2, seconds=41.9)]
    rec = _make_rec(tmp_path, starts)
    tr = new_epoch_track(rec, "H30", STATES, epoch=30, rate=1)
    assert len(tr.files) == 3
    for f in tr.files:
        # chaque fichier commence sur une frontière de 30 s depuis minuit
        sec = (f.tstart - f.tstart.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds()
        assert sec % 30 == 0
        assert f.n % 30 == 0                      # nombre entier d'époques
    # les grilles des 3 fichiers coïncident : (début_fichier - origine) multiple de l'époque
    for f in tr.files:
        assert (f.start / tr.rate) % 30 == 0

    tr.set_epoch(rec.duration / 2, 2)
    save_exp(rec)
    rec2 = load_exp(rec.path)
    tr2 = rec2.tracks[0]
    assert tr2.name == "H30" and tr2.epoch == 30 and tr2.rate == 1
    assert np.array_equal(tr2.values, tr.values)
    assert tr2.value_at(rec.duration / 2) == 2


def test_epoch_track_custom_rate(tmp_path):
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 8, 0, 0, 300000, TZ)], dur_s=600)
    tr = new_epoch_track(rec, "Fin", STATES, epoch=2, rate=10)     # 10 valeurs/s, époques de 2 s
    a, b = tr.epoch_bounds(100.05)
    assert b - a == pytest.approx(2)
    tr.set_epoch(100.05, 1)
    i0 = int(round((a - tr.origin) * 10))
    assert np.all(tr.values[i0:i0 + 20] == 1) and tr.values[i0 + 20] == 0
    assert os.path.getsize(tr.files[0].path) if os.path.exists(tr.files[0].path) else True
    save_exp(rec)
    assert os.path.getsize(tr.files[0].path) == len(tr.values) * 2
    with pytest.raises(ValueError):
        EpochTrack("x", epoch=0.25, rate=1)      # époque non multiple de 1/rate


def test_event_track(tmp_path):
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 8, 0, 0, tzinfo=TZ)], dur_s=600)
    ev = new_event_track(rec, "Spindles", STATES, allow_overlap=True)
    ev.add(10.5, 11.25, 1, "fuseau")
    ev.add(10.8, 12.0, 2)
    ev.add(300.0, 250.0, 1)                       # inversé -> remis dans l'ordre
    assert [e.start for e in ev.in_window(10, 11)] == [10.5, 10.8]
    assert len(ev.at(11.0)) == 2
    assert ev.in_window(260, 270)[0].end == 300.0
    ev.clear_range(11.0, 11.5)                    # coupe les deux premiers
    assert [(e.start, e.end) for e in ev.in_window(0, 20)] == [(10.5, 11.0), (10.8, 11.0), (11.5, 12.0)]

    excl = new_event_track(rec, "Artefacts", STATES, allow_overlap=False)
    excl.add(0, 10, 1)
    excl.add(5, 15, 2)                            # écrase la fin du premier
    assert [(e.start, e.end, e.code) for e in excl.events] == [(0, 5, 1), (5, 15, 2)]

    save_exp(rec)
    rec2 = load_exp(rec.path)
    names = [t.name for t in rec2.tracks]
    assert names == ["Spindles", "Artefacts"]
    sp = rec2.tracks[0]
    assert sp.allow_overlap and not rec2.tracks[1].allow_overlap
    assert [(e.start, e.end, e.code, e.comment) for e in sp.events] == \
           [(10.5, 11.0, 1, "fuseau"), (10.8, 11.0, 2, ""), (11.5, 12.0, 2, ""), (250.0, 300.0, 1, "")]
    assert sp.states[1].color == "#0000ff"
    with open(sp.path, encoding="utf-8") as f:
        lines = [ln for ln in f if not ln.startswith("#")]   # en-tête « # » auto-descriptif
    head, first = lines[0], lines[1]
    assert head.startswith("start_s\tend_s\tcode\tlabel")
    assert "WK" in first and "+01:00" in first


def test_marker_track(tmp_path):
    from pysleep.io.exp import new_marker_track
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 8, 0, 0, tzinfo=TZ)], dur_s=600)
    stims = [State(1, "Stim", "s", "#00ff00"), State(2, "TTL", "t", "#ffff00")]
    mk = new_marker_track(rec, "Stimulations", stims)
    for t in (12.5, 3.25, 100.0, 50.125):
        mk.add(t, 1)
    mk.add(60.0, 2, "porte")
    assert [m.time for m in mk.in_window(0, 60)] == [3.25, 12.5, 50.125]
    assert np.array_equal(mk.times(1), [3.25, 12.5, 50.125, 100.0])
    assert mk.nearest(55).time == 50.125 and mk.nearest(58).code == 2
    save_exp(rec)

    # pointeur vers un TSV externe existant (ex. export du système d'acquisition)
    ext = tmp_path / "ttl_export.tsv"
    ext.write_text("time_s\tcode\n1.5\t2\n2.5\t2\n", encoding="utf-8")
    new_marker_track(rec, "TTL externe", stims, path=str(ext))
    save_exp(rec)
    xml = open(rec.path, encoding="utf-8").read()
    assert "<Type>Marker</Type>" in xml and "<FileName>ttl_export.tsv</FileName>" in xml
    assert ext.read_text(encoding="utf-8").startswith("time_s\tcode\n")   # non réécrit (pas modifié)

    rec2 = load_exp(rec.path)
    m1, m2 = rec2.tracks
    assert m1.kind == "Marker" and len(m1.markers) == 5 and m1.markers[-1].time == 100.0
    assert m1.markers[3].comment == "porte" and m1.label(2) == "TTL"
    assert [m.time for m in m2.markers] == [1.5, 2.5]


def test_many_tracks(tmp_path):
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 8, 0, 0, tzinfo=TZ)], dur_s=600)
    for k, (ep, r) in enumerate([(30, 1), (5, 1), (4, 0.25)]):
        new_epoch_track(rec, f"Hypno{k}", STATES, epoch=ep, rate=r)
    new_event_track(rec, "Ev1", STATES)
    new_event_track(rec, "Ev2", STATES)
    save_exp(rec)
    rec2 = load_exp(rec.path)
    assert [(t.kind, t.name) for t in rec2.tracks] == [("Epoch", "Hypno0"), ("Epoch", "Hypno1"),
                                                       ("Epoch", "Hypno2"), ("Event", "Ev1"), ("Event", "Ev2")]
    assert rec2.tracks[2].rate == 0.25 and rec2.tracks[2].epoch == 4
