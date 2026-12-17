import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from snoopy.io.exp import format_tstart, load_exp, save_exp, write_exp_v2  # noqa: E402
from snoopy.io.gps import GpsTrack, guess_columns, has_zone, import_csv, import_gps_tsv, read_gps_tsv  # noqa: E402

TZ = timezone(timedelta(hours=1))


def _csv(path):
    with open(path, "w", encoding="utf-8") as f:
        f.write("Date_Time,Decimal_Longitude,Decimal_Latitude,POINT_X\n")
        f.write("2026-01-01 08:00:00,-58.0,-62.0,1\n")
        f.write("2026-01-01 08:00:10,-58.001,-62.0,\n")
        f.write("\n")
        f.write("2026-01-01 08:00:20,-58.002,-62.0,\n")


def test_columns_and_timezones(tmp_path):
    p = str(tmp_path / "g.csv")
    _csv(p)
    assert guess_columns(["Date_Time", "Decimal_Longitude", "Decimal_Latitude", "POINT_X"]) == \
        ("Date_Time", "Decimal_Longitude", "Decimal_Latitude")
    rec = _rec(tmp_path)
    g = import_csv(rec, p)                                 # heure locale = celle de l'enregistrement
    assert list(g.t) == [0.0, 10.0, 20.0]
    assert np.allclose(import_csv(rec, p, tz="UTC").t, [3600, 3610, 3620])      # 08:00 UTC = 09:00 +01:00
    assert np.allclose(import_csv(rec, p, tz="-3").t, [4 * 3600, 4 * 3600 + 10, 4 * 3600 + 20])
    assert [x.name for x in rec.gps] == ["g", "g 2", "g 3"]
    lon, lat = g.position(5.0)
    assert abs(lon + 58.0005) < 1e-9 and lat == -62.0
    assert g.position(-1) is None and g.position(25) is None
    assert 4.5 < g.speed(10.0, half=5) < 5.5               # 0,001° de longitude à -62° ≈ 52 m en 10 s


def _rec(tmp_path, start=datetime(2026, 1, 1, 8, tzinfo=TZ)):
    np.zeros((100, 1), "<i2").tofile(tmp_path / "a.bin")
    p = str(tmp_path / "r.exp")
    write_exp_v2(p, [{"Name": "G", "SamplingRate": 1, "AcquisitionType": "int16", "NbChan": 1,
                      "Files": [{"FileName": "a.bin", "TStart": format_tstart(start)}], "Channels": [{"Name": "C"}]}])
    return load_exp(p)


def test_import_converts_and_keeps_the_original(tmp_path):
    rec = _rec(tmp_path)
    p = tmp_path / "collar.csv"
    p.write_text("time;lat;lon;alt (m);time_utc;empty\n2026-01-01 08:00:20;45,5;4,25;182,4;a  b;\n2026-01-01 08:00:10;45,1;4,2;;x;\n"
                 "2026-01-01 08:00:30;;;1;;\n2026-01-01 08:00:40;N/A;4;1;;\n2026-01-01 08:00:50;95;4;1;;\n", encoding="utf-8")
    raw = p.read_bytes()
    g = import_csv(rec, p, tz="-3")
    assert p.read_bytes() == raw and g.skipped == 3
    assert g.path == str(tmp_path / "GPS" / "r_collar.gps.tsv")
    meta, header, rows = read_gps_tsv(g.path)
    assert header == ["time", "lon", "lat", "alt (m)", "time_utc"] and meta["source"] == str(p) and meta["utc_offset"] == "-03:00"
    assert rows == [["2026-01-01T11:00:10.000Z", "4.2000000", "45.1000000", "", "x"],
                    ["2026-01-01T11:00:20.000Z", "4.2500000", "45.5000000", "182.4", "a b"]]
    save_exp(rec)
    p.unlink()                                             # the original is no longer needed
    g2 = load_exp(rec.path).gps[0]
    assert np.allclose(g2.t, [4 * 3600 + 10, 4 * 3600 + 20]) and list(g2.lat) == [45.1, 45.5] and g2.tz == "-3"
    assert import_gps_tsv(rec, g.path).name == "collar 2" and len(os.listdir(tmp_path / "GPS")) == 2      # .gps.tsv: copied


def test_absolute_times_and_recording_starting_earlier(tmp_path):
    p = tmp_path / "z.csv"
    p.write_text("timestamp,lon,lat\n2026-01-01T08:00:00+01:00,4,45\n2026-01-01T07:00:10Z,4,45\n", encoding="utf-8")
    assert has_zone(str(p), "timestamp")
    rec = _rec(tmp_path)
    g = import_csv(rec, p, tz="UTC")
    assert list(g.t) == [0, 10]
    assert list(g.load(rec.start - timedelta(minutes=20)).t) == [1200, 1210]                      # same clock time


def test_shift_and_drift_kept_in_the_exp(tmp_path):
    rec = _rec(tmp_path)
    _csv(tmp_path / "g.csv")
    g = import_csv(rec, str(tmp_path / "g.csv"))
    raw = open(g.path, "rb").read()
    g.shift, g.scale, g.anchor = 2.5, 1.01, rec.start
    save_exp(rec)
    g = load_exp(rec.path).gps[0]
    assert np.allclose(g.t, [2.5, 12.6, 22.7]) and open(g.path, "rb").read() == raw


def test_exp_listing_a_csv_is_reported_and_the_csv_never_written(tmp_path):
    """.exp of an older version: the CSV must be imported again."""
    rec = _rec(tmp_path)
    p = tmp_path / "g.csv"
    p.write_text("time\tlon\tlat\n2026-01-01 08:00:00\t4\t45\n", encoding="utf-8")
    raw = p.read_bytes()
    rec.gps.append(GpsTrack("Old", str(p)))
    save_exp(rec)
    rec = load_exp(rec.path)
    assert len(rec.gps_problems) == 1 and "Old" in rec.gps_problems[0] and not len(rec.gps[0].t)
    with pytest.raises(ValueError):
        rec.gps[0].set_timezone("+2", rec.start)
    save_exp(rec)
    assert p.read_bytes() == raw
    p.unlink()
    assert "introuvable" in load_exp(rec.path).gps_problems[0]


def test_time_zone_corrected_afterwards(tmp_path):
    from snoopy.io.exp import edit_recording
    rec = _rec(tmp_path)
    p = tmp_path / "g.csv"
    _csv(p)
    g = import_csv(rec, p)                                    # "local": as the recording
    first = lambda: read_gps_tsv(g.path)[2][0][0]          # noqa: E731
    assert first() == "2026-01-01T07:00:00.000Z" and g.t[0] == 0
    save_exp(rec)
    edit_recording(rec, offset_h=-3)                       # the recording was in UTC-3: the trace follows it
    save_exp(rec)
    assert first() == "2026-01-01T11:00:00.000Z"
    rec = load_exp(rec.path)
    g = rec.gps[0]
    assert g.t[0] == 0 and g.tz == "local"
    g.set_timezone("UTC", rec.start)
    assert first() == "2026-01-01T08:00:00.000Z" and g.t[0] == -3 * 3600
    assert load_exp(rec.path).gps[0].t[0] == -3 * 3600


def test_hand_written_file(tmp_path):
    rec = _rec(tmp_path)
    p = tmp_path / "hand.gps.tsv"
    p.write_text("# SnooPy gps 1\nlat\tlon\ttime\n45,5\t4,2\t2026-01-01 07:00:05\n\tbad\t2026-01-01 07:00:06\n", encoding="utf-8")
    g = import_gps_tsv(rec, str(p))
    assert list(g.t) == [5] and (g.lon[0], g.lat[0]) == (4.2, 45.5) and g.skipped == 1
