"""Import du CSV d'événements BORIS (heures absolues corrigées)."""
from datetime import datetime, timedelta, timezone

from pysleep.io.boriscsv import behaviors, import_rows, read_boris_csv
from pysleep.scoring.tracks import EventTrack, MarkerTrack, State

TZ = timezone(timedelta(hours=1))
HEAD = ("Observation id,Behavior,Behavioral category,Behavior type,Start (s),Stop (s),Comment start,Comment stop,"
        "Ethogram event type,Ethogram key,Ethogram description,Start abs (corrected),Stop abs (corrected)\n")


class _Rec:
    start = datetime(2026, 1, 30, 8, 0, 0, tzinfo=TZ)
    duration = 3600.0


def _csv(tmp_path):
    p = tmp_path / "obs_events_ethogram_timeabs.csv"
    p.write_text(HEAD +
                 "o1,eyesopened,Not defined,STATE,1.3,1729.6,,,State event,e,When at least one eye is opened,"
                 "2026-01-30 08:13:38.733000,2026-01-30 08:42:26.242000\n"
                 "o1,movement,Not defined,POINT,7.8,7.8,,,Point event,m,brief movement,"
                 "2026-01-30 08:13:45.264000,2026-01-30 08:13:45.264000\n"
                 "o1,breathing,Not defined,STATE,19.4,21.1,,,State event,b,one nostril opened,"
                 "2026-01-30 08:13:56.804000,2026-01-30 08:13:58.523000\n"
                 "o1,breathing,Not defined,STATE,1.0,2.0,,,State event,b,one nostril opened,"
                 "2026-01-30 10:00:00.000000,2026-01-30 10:00:01.000000\n", encoding="utf-8")
    return p


def test_read_and_import_new_tracks(tmp_path):
    d = read_boris_csv(str(_csv(tmp_path)))
    assert d.time_column == "Start abs (corrected)" and len(d.rows) == 4
    bs = {b[0]: b for b in behaviors(d)}
    assert bs["breathing"][1:4] == ("STATE", 2, "b") and bs["movement"][1] == "POINT"
    ev, mk = EventTrack("BORIS"), MarkerTrack("BORIS markers")
    st = import_rows(_Rec(), d, ev, mk)
    assert st == {"states": 2, "points": 1, "outside": 1}            # la 2e respiration est après l'enregistrement
    eyes = next(s for s in ev.states if s.label == "eyesopened")
    assert eyes.key == "e" and eyes.description.startswith("When at least")
    e = next(x for x in ev.events if x.code == eyes.code)
    assert abs(e.start - (13 * 60 + 38.733)) < 1e-6 and abs(e.end - (42 * 60 + 26.242)) < 1e-6
    assert abs(mk.markers[0].time - (13 * 60 + 45.264)) < 1e-6


def test_import_into_existing_track_reuses_states(tmp_path):
    d = read_boris_csv(str(_csv(tmp_path)))
    ev = EventTrack("Existing", [State(5, "breathing", "x", "#ff0000"), State(6, "other", "e", "#00ff00")])
    import_rows(_Rec(), d, ev, None, keep={"breathing", "eyesopened"})
    assert [e.code for e in ev.events if e.code == 5]                 # même nom -> même état
    eyes = next(s for s in ev.states if s.label == "eyesopened")
    assert eyes.code == 7 and eyes.key == ""                          # touche « e » déjà prise
