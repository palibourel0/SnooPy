"""Import SleepWorks / NeuroWorks : hypnogramme _hypno.csv et événements _events.txt (UTF-16)."""
import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pysleep.plugins.sleepworks import reader as S  # noqa: E402
from test_tracks import _make_rec  # noqa: E402

TZ = timezone(timedelta(hours=2))


def _files(tmp_path):
    h = ["position (epoch);absolute position (hh:mm:ss.ms);Default Staging Set (\"stage\")"]
    t0 = datetime(2024, 10, 7, 23, 58, 0)
    stages = ["?", "V", "V", "N1", "N2", "N2", "SP", "V"]
    for k, s in enumerate(stages):
        h.append(f"{k + 1};{(t0 + timedelta(seconds=30 * k)):%H:%M:%S}.000;{s}")
    hp = tmp_path / "B1_D01_hypno.csv"
    hp.write_bytes(("\r\n".join(h) + "\r\n").encode("ascii"))
    ev = ["Nom du patient :\tX, B1_D01", "Nom de l'étude :\t", "Chemin du fichier :\t\\\\x",
          "Date de création :\t23:58:00 07 oct., 2024", "",
          "     Temps\tÉpoque\tStade\tDurée\tTitre",
          "23:58:00\t1\tNE\t\tDébut de l'enregistrement",
          "23:59:40\t4\tN1\t0:06.6\tMicro-éveil",
          "00:00:05\t5\tN2\t0:12.0\tArtefact",
          "00:01:31\t8\tV\t\tFin de l'étude"]
    ep = tmp_path / "B1_D01_events.txt"
    ep.write_bytes(("\r\n".join(ev) + "\r\n").encode("utf-16"))
    return hp, ep


def test_read_and_import_across_midnight(tmp_path):
    hp, ep = _files(tmp_path)
    assert S.is_hypno_file(hp) and not S.is_hypno_file(ep)
    assert S.partner(str(hp)) == str(ep)
    h, e = S.read_hypno_csv(hp), S.read_events_txt(ep)
    assert h.epoch == 30 and len(h.tod) == 8
    assert e.created == datetime(2024, 10, 7, 23, 58) and len(e.rows) == 4
    assert e.rows[1] == (23 * 3600 + 59 * 60 + 40, 6.6, "N1", "Micro-éveil")
    rec = _make_rec(tmp_path, [datetime(2024, 10, 7, 23, 50, tzinfo=TZ)], dur_s=3600, fs=1, nch=1)
    t, n = S.import_hypnogram(rec, h, e.created.date())
    assert [s.label for s in t.states] == ["Not scored", "V", "N1", "N2", "SP"]
    assert n == 7 * 30                                            # « ? » non scoré
    at = lambda hh, mm, ss, d=7: S._rel(rec, datetime(2024, 10, d, hh, mm, ss))   # noqa: E731
    assert t.label(t.value_at(at(23, 58, 10))) == "Not scored"
    assert t.label(t.value_at(at(23, 59, 40))) == "N1"
    assert t.label(t.value_at(at(0, 1, 10, 8))) == "SP"              # après minuit : le lendemain
    ts, ne, nn = S.import_events(rec, e, e.created.date(), notes_name="Notes")
    assert ne == 2 and nn == 2
    evt = ts[0]
    assert [s.label for s in evt.states] == ["Micro-éveil", "Artefact"]
    assert abs(evt.events[1].start - at(0, 0, 5, 8)) < 1e-6 and abs(evt.events[1].end - evt.events[1].start - 12) < 1e-6
    assert evt.events[0].comment == "N1"
    assert os.path.isfile(t.path) and os.path.isfile(evt.path)


def test_dates_and_durations():
    assert S.parse_created("12:39:00 07 oct., 2024") == datetime(2024, 10, 7, 12, 39)
    assert S.parse_created("08:00:00 12 févr., 2025") == datetime(2025, 2, 12, 8, 0)
    assert S._duration("0:06.6") == 6.6 and S._duration("1:02:03") == 3723 and S._duration("") == 0
    rs = datetime(2024, 10, 7, 23, 50, tzinfo=TZ)
    assert S.guess_day(5 * 60, rs) == date(2024, 10, 8)              # 00:05 : le lendemain
    assert S.guess_day(23 * 3600, rs) == date(2024, 10, 7)


def test_several_days_in_the_same_tracks(tmp_path):
    """Plusieurs scorages (un par jour) : un seul hypnogramme, une seule piste d'événements."""
    d1, d2 = tmp_path / "d1", tmp_path / "d2"
    d1.mkdir()
    d2.mkdir()
    h1, e1 = _files(d1)
    h2, e2 = _files(d2)
    e2.write_bytes(e2.read_bytes().decode("utf-16").replace("07 oct.", "09 oct.").encode("utf-16"))
    rec = _make_rec(tmp_path, [datetime(2024, 10, 7, 23, 50, tzinfo=TZ)], dur_s=3 * 86400, fs=1, nch=1)
    items_h = [(S.read_hypno_csv(h), S.read_events_txt(e).created.date()) for h, e in ((h1, e1), (h2, e2))]
    items_e = [(S.read_events_txt(e), S.read_events_txt(e).created.date()) for e in (e1, e2)]
    t, n = S.import_hypnogram(rec, items_h)
    assert n == 2 * 7 * 30
    at = lambda d, hh, mm, ss: S._rel(rec, datetime(2024, 10, d, hh, mm, ss))   # noqa: E731
    assert t.label(t.value_at(at(7, 23, 59, 40))) == "N1" and t.label(t.value_at(at(9, 23, 59, 40))) == "N1"
    assert t.label(t.value_at(at(8, 23, 59, 40))) == "Not scored"
    ts, ne, _nn = S.import_events(rec, items_e)
    assert len(ts) == 1 and ne == 4
    assert sum(1 for x in rec.tracks if x.kind == "Epoch") == 1


def test_dialog_sessions_pairing(tmp_path):
    from pysleep.plugins.sleepworks.dialog import read_sessions
    d1, d2 = tmp_path / "a", tmp_path / "b"
    d1.mkdir()
    d2.mkdir()
    h1, e1 = _files(d1)
    h2, _e2 = _files(d2)
    os.rename(h2, d1 / "B1_D03_hypno.csv")             # hypnogramme seul, sans événements : date de l'enregistrement
    rs = datetime(2024, 10, 7, 23, 50, tzinfo=TZ)
    ss, bad = read_sessions([h1, d1 / "B1_D03_hypno.csv"], rs, add_partners=True)
    assert not bad and [s.key for s in ss] == ["B1_D01", "B1_D03"]
    assert ss[0].hypno and ss[0].events and ss[0].day_src == "header"
    assert ss[1].hypno and ss[1].events is None and ss[1].day_src == "recording"
