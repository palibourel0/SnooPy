"""Scorage ▸ Exporter : un CSV au format BORIS, hypnogramme par épisodes, relisible
par l'import « Événements BORIS (.csv) »."""
import csv
from datetime import datetime, timedelta, timezone

import numpy as np

from pysleep.plugins.boris.csvrows import behaviors, import_rows, read_boris_csv
from pysleep.io.csvexport import episodes, write_events_csv
from pysleep.scoring.tracks import EpochTrack, EventTrack, Marker, MarkerTrack, State

TZ = timezone(timedelta(hours=1))


class _Rec:
    start = datetime(2026, 1, 30, 8, 0, 0, tzinfo=TZ)
    duration = 3600.0
    path = "C:/x/rec26.exp"


def _tracks():
    h = EpochTrack("Hypno", [State(0, "ND"), State(1, "AW", "1", "#0000ff", "awake", "Wake"),
                             State(3, "SWS", "3", "#ff0000")], epoch=30.0, rate=1 / 30)
    h.values = np.array([0, 1, 1, 1, 3, 3, 0, 0, 3, 1], dtype="int16")     # 10 époques de 30 s
    ev = EventTrack("Breathing", [State(1, "breath", "b", "#00ff00")])
    ev.add(100.0, 104.5, 1, "deep")
    mk = MarkerTrack("Mvt", [State(1, "move", "m")])
    mk.markers = [Marker(50.0, 1, "")]
    return h, ev, mk


def test_episodes_merge_epochs():
    h, _ev, _mk = _tracks()
    assert episodes(h) == [(30.0, 120.0, 1, 3), (120.0, 180.0, 3, 2), (240.0, 270.0, 3, 1), (270.0, 300.0, 1, 1)]
    assert len(episodes(h, include_unscored=True)) == 6
    h1 = EpochTrack("H1", [State(1, "AW"), State(2, "QW")], epoch=30.0, rate=1.0)     # à la seconde
    h1.values = np.array([1] * 45 + [2] * 15, dtype="int16")
    assert episodes(h1) == [(0.0, 45.0, 1, 1.5), (45.0, 60.0, 2, 0.5)]


def test_export_and_reimport(tmp_path):
    h, ev, mk = _tracks()
    p = str(tmp_path / "out.csv")
    st = write_events_csv(p, _Rec(), [h, ev, mk])
    assert st == {"episodes": 4, "events": 1, "markers": 1, "rows": 6}
    rows = list(csv.DictReader(open(p, encoding="utf-8-sig")))
    first = rows[0]                                       # trié par début : épisode AW à 30 s
    assert (first["Subject"], first["Behavior"], first["Behavior type"]) == ("Hypno", "AW", "STATE")
    assert first["Start abs"] == "2026-01-30 08:00:30.000000" and first["Stop abs"] == "2026-01-30 08:02:00.000000"
    assert first["Epochs"] == "3" and first["Behavioral category"] == "Wake" and first["Ethogram key"] == "1"
    assert first["Observation id"] == "rec26"
    pt = next(r for r in rows if r["Behavior type"] == "POINT")
    assert pt["Start (s)"] == pt["Stop (s)"] == "50.000" and pt["Track type"] == "markers"
    e = next(r for r in rows if r["Subject"] == "Breathing")
    assert e["Comment start"] == "deep" and e["Duration (s)"] == "4.500"

    d = read_boris_csv(p)                                 # relu par l'import BORIS (.csv)
    assert {(b[0], b[1]) for b in behaviors(d)} == {("AW", "STATE"), ("SWS", "STATE"), ("breath", "STATE"),
                                                    ("move", "POINT")}
    evt, mkt = EventTrack("E"), MarkerTrack("M")
    s = import_rows(_Rec(), d, evt, mkt)
    assert s["states"] == 5 and s["points"] == 1 and s["outside"] == 0
    aw = next(x for x in evt.events if evt.label(x.code) == "AW")
    assert abs(aw.start - 30.0) < 1e-6 and abs(aw.end - 120.0) < 1e-6
