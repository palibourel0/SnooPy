import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pysleep.io.exp import format_tstart, load_exp, save_exp, write_exp_v2  # noqa: E402
from pysleep.io.gps import guess_columns, open_gps  # noqa: E402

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
    start = datetime(2026, 1, 1, 8, 0, 0, tzinfo=TZ)
    g = open_gps(p, start)                                 # heure locale = celle de l'enregistrement
    assert list(g.t) == [0.0, 10.0, 20.0]
    assert np.allclose(open_gps(p, start, tz="UTC").t, [3600, 3610, 3620])      # 08:00 UTC = 09:00 +01:00
    assert np.allclose(open_gps(p, start, tz="-3").t, [4 * 3600, 4 * 3600 + 10, 4 * 3600 + 20])
    lon, lat = g.position(5.0)
    assert abs(lon + 58.0005) < 1e-9 and lat == -62.0
    assert g.position(-1) is None and g.position(25) is None
    assert 4.5 < g.speed(10.0, half=5) < 5.5               # 0,001° de longitude à -62° ≈ 52 m en 10 s


def test_exp_roundtrip_no_copy(tmp_path):
    np.zeros((100, 1), "<i2").tofile(tmp_path / "a.bin")
    p = str(tmp_path / "r.exp")
    write_exp_v2(p, [{"Name": "G", "SamplingRate": 1, "AcquisitionType": "int16", "NbChan": 1,
                      "Files": [{"FileName": "a.bin", "TStart": format_tstart(datetime(2026, 1, 1, 8, tzinfo=TZ))}],
                      "Channels": [{"Name": "C"}]}])
    rec = load_exp(p)
    gp = str(tmp_path / "g.csv")
    _csv(gp)
    rec.gps.append(open_gps(gp, rec.start, tz="UTC"))
    before = sorted(os.listdir(tmp_path))
    save_exp(rec)
    assert sorted(os.listdir(tmp_path)) == before          # rien de copié (le .exp est réécrit sur place)
    g2 = load_exp(p).gps[0]
    assert g2.path == gp and g2.tz == "UTC" and len(g2.t) == 3 and g2.t[0] == 3600
