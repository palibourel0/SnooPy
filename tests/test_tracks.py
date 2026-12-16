"""Tests des pistes de scorage et de l'aller-retour EXP v2 (données synthétiques)."""
import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from snoopy.io.exp import (format_tstart, load_exp, new_epoch_track, new_event_track,  # noqa: E402
                            parse_tstart, save_exp, write_exp_v2)
from snoopy.scoring import EpochTrack, State  # noqa: E402
from snoopy.scoring.tracks import aligned_start  # noqa: E402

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
    by = {t.name: t for t in rec2.tracks}                 # retrouvées dans Events/ (ordre : celui de la vue)
    assert set(by) == {"Spindles", "Artefacts"}
    sp = by["Spindles"]
    assert sp.allow_overlap and not by["Artefacts"].allow_overlap
    assert [(e.start, e.end, e.code, e.comment) for e in sp.events] == \
           [(10.5, 11.0, 1, "fuseau"), (10.8, 11.0, 2, ""), (11.5, 12.0, 2, ""), (250.0, 300.0, 1, "")]
    assert sp.states[1].color == "#0000ff"
    with open(sp.path, encoding="utf-8") as f:
        lines = [ln for ln in f if not ln.startswith("#")]   # en-tête « # » auto-descriptif
    head, first = lines[0], lines[1]
    assert head.startswith("start_s\tend_s\tcode\tlabel")
    assert "WK" in first and "+01:00" in first


def test_marker_track(tmp_path):
    from snoopy.io.exp import new_marker_track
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
    assert ext.read_text(encoding="utf-8").startswith("time_s\tcode\n")   # original non modifié
    assert any("ttl_export.tsv" in ln for ln in open(rec.tracks[-1].path, encoding="utf-8"))   # noté comme source

    rec2 = load_exp(rec.path)
    by = {t.name: t for t in rec2.tracks}
    m1, m2 = by["Stimulations"], by["TTL externe"]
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


def test_tracks_belong_to_their_recording(tmp_path):
    """Plusieurs .exp dans un dossier : chacun ne retrouve que ses pistes ; un nouvel import
    (même avec le même nom) ne reprend pas les pistes déjà présentes dans Events/."""
    from snoopy.io.exp import groups_from_recording, write_exp
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 8, 0, 0, tzinfo=TZ)], dur_s=600)
    ev = new_event_track(rec, "Ancien", STATES)
    ev.add(1, 2, 1)
    save_exp(rec)
    assert [t.name for t in load_exp(rec.path).tracks] == ["Ancien"]
    groups = groups_from_recording(rec, str(tmp_path))
    other = tmp_path / "autre.exp"
    write_exp(str(other), groups, name="autre")                     # nouvel import dans le même dossier
    assert load_exp(str(other)).tracks == []
    write_exp(rec.path, groups, name="réimport")                    # réimport sous le même nom
    assert load_exp(rec.path).tracks == []
    assert os.path.isfile(ev.path)                                  # l'ancienne piste reste sur le disque


def test_time_shift_and_revert(tmp_path):
    """Recalage d'un groupe : TStart d'origine gardé, recalage à part dans le .exp, pistes
    du groupe de référence entraînées ; retour à l'origine exact."""
    from snoopy.io.exp import reset_time_shifts, set_time_shift
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 8, 0, 0, tzinfo=TZ), datetime(2026, 1, 1, 9, 0, 0, tzinfo=TZ)],
                    dur_s=600)
    ev = new_event_track(rec, "Ev", STATES)
    ev.add(100.0, 110.0, 1)
    ev.link = f"group:{rec.groups[0].name}"
    save_exp(rec)
    g = rec.groups[0]
    s1 = g.segments[1]
    set_time_shift(rec, g, 12.5)                         # groupe de référence : +12,5 s
    set_time_shift(rec, g, -2.0, s1)                     # et le 2e fichier seul : −2 s
    save_exp(rec)
    xml = open(rec.path, encoding="utf-8").read()
    assert "<TimeShift>12.5</TimeShift>" in xml and "<TimeShift>-2</TimeShift>" in xml
    assert "2026-01-01T09:00:00.000+01:00" in xml        # TStart d'origine inchangé
    r2 = load_exp(rec.path)
    a, b = r2.groups[0].segments
    assert abs((b.start_sample - a.start_sample) / r2.groups[0].fs - (3600 - 2.0)) < 1e-6
    e = r2.tracks[0].events[0]
    assert abs((r2.start + timedelta(seconds=e.start)) - (datetime(2026, 1, 1, 8, 0, 0, tzinfo=TZ)
                                                          + timedelta(seconds=112.5))) < timedelta(milliseconds=1)
    reset_time_shifts(r2, r2.groups[0])
    save_exp(r2)
    r3 = load_exp(rec.path)
    assert "TimeShift" not in open(rec.path, encoding="utf-8").read()
    assert abs(r3.tracks[0].events[0].start - 100.0) < 1e-6
    a, b = r3.groups[0].segments
    assert b.start_sample - a.start_sample == round(3600 * r3.groups[0].fs)


def test_overlap_detection(tmp_path):
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 8, 0, 0, tzinfo=TZ), datetime(2026, 1, 1, 8, 59, 0, tzinfo=TZ)],
                    dur_s=3600)
    (a, b), = rec.groups[0].overlaps()
    assert abs(a - 3540) < 1e-6 and abs(b - 3600) < 1e-6


def test_export_import_pysleep_tracks_with_hypnogram(tmp_path):
    """Scorage ▸ Exporter (pistes SnooPy) puis Importer sur un autre enregistrement qui
    commence plus tard : hypnogramme (et hypnodensité), événements, marqueurs, à la même heure."""
    from snoopy.io.exp import events_dir, export_track_files, import_track_file, new_marker_track
    t0 = datetime(2026, 1, 1, 8, 0, 0, tzinfo=TZ)
    a = tmp_path / "a"
    a.mkdir()
    rec = _make_rec(a, [t0], dur_s=3600)
    h = new_epoch_track(rec, "Hypno", STATES, epoch=30)
    h.set_range(600, 900, 2)
    h.set_range(1800, 1830, 1)
    h.set_density(np.tile([0.1, 0.2, 0.7], (len(h.values), 1)), [0, 1, 2], rec_offset=h.origin)
    ev = new_event_track(rec, "Ev", STATES)
    from snoopy.scoring.tracks import Event, Marker
    ev.events.append(Event(1000.0, 1005.0, 1, "c", ""))
    ev._reindex()
    mk = new_marker_track(rec, "Mk", STATES)
    mk.markers.append(Marker(1200.0, 2, ""))
    out = tmp_path / "export"
    files = export_track_files(rec, [h, ev, mk], str(out))
    assert len(files) == 3 and all(os.path.isfile(f) for f in files)
    assert os.path.dirname(h.path) == events_dir(rec) and h.files[0].path.startswith(events_dir(rec))  # intactes
    assert [f for f in os.listdir(out) if f.endswith(".H")] == ["Hypno_2026-01-01_08-00-00-000.H"]  # date du début
    b = tmp_path / "b"
    b.mkdir()
    rec2 = _make_rec(b, [t0 + timedelta(minutes=10)], dur_s=3600)          # commence 10 min plus tard
    got = {t.kind: t for t in (import_track_file(rec2, f) for f in files)}
    h2 = got["Epoch"]
    assert h2.epoch == 30 and [s.label for s in h2.states] == ["ND", "WK", "SWS"]
    assert h2.value_at(0) == 2 and h2.value_at(299) == 2 and h2.value_at(301) == 0     # 600-900 s -> 0-300 s
    assert h2.value_at(1800 - 600 + 10) == 1
    assert h2.imported == 330
    assert h2.density is not None and np.allclose(h2.density[0], [0.1, 0.2, 0.7])
    assert os.path.dirname(h2.path) == events_dir(rec2)
    assert got["Event"].events[0].start == pytest.approx(400.0)
    assert got["Marker"].markers[0].time == pytest.approx(600.0)
    rec3 = load_exp(save_exp(rec2) or rec2.path)                         # relu avec l'enregistrement
    assert any(t.kind == "Epoch" and t.value_at(100) == 2 for t in rec3.tracks)


def test_lane_rows_one_entry_per_lane():
    """Une voie calculée à partir de plusieurs voies (roulis, norme : X, Y, Z) reçoit l'ombrage d'un
    événement UNE fois (avant : une fois par voie d'origine, ombrage superposé et plus clair)."""
    from types import SimpleNamespace as N
    from snoopy.gui.scoring import lane_rows
    ch = lambda n: N(name=n, group=None)                                    # noqa: E731
    roll = N(name="Bank (roll)", group=N(operands=[ch("AccX"), ch("AccY"), ch("AccZ")]))
    geo = [(N(name="eeg", traces=[N(channel=ch("eeg"))]), 2.0, 1.0, None, None),
           (N(name="Bank (roll)", traces=[N(channel=roll)]), 1.0, 0.0, None, None)]
    rows = lane_rows(geo)
    assert len(rows) == 2
    assert rows[(0.0, 1.0)] == {"Bank (roll)", "AccX", "AccY", "AccZ"} and rows[(1.0, 2.0)] == {"eeg"}
