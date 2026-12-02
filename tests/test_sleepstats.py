"""Quantification du sommeil sur un hypnogramme connu (valeurs calculées à la main)."""
import csv
import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pysleep.plugins.quantif.stats import analyse, cosinor, default_settings, export  # noqa: E402
from pysleep.scoring.tracks import EpochTrack, State  # noqa: E402

TZ = timezone(timedelta(hours=1))
STATES = [State(0, "ND"), State(1, "W"), State(2, "NREM"), State(3, "REM")]


def make_track(epochs, start=datetime(2026, 1, 1, 6, 0, 0, tzinfo=TZ), epoch=10):
    """epochs : [(code, nombre d'époques)] ; stockage 1 Hz."""
    t = EpochTrack("H", STATES, epoch=epoch, rate=1)
    t.origin, t.origin_dt = 0.0, start
    t.values = np.concatenate([np.full(n * epoch, c, np.int16) for c, n in epochs])
    return t


SEQ = [(1, 60), (2, 30), (1, 6), (2, 120), (3, 12), (0, 6), (2, 6)]


def summary(res, period, state, param):
    return next(r["value"] for r in res.summary
                if r["period"] == period and r["state"] == state and r["parameter"] == param)


def test_known_hypnogram(tmp_path):
    t = make_track(SEQ)
    s = default_settings([t])
    assert s.order == ["W", "NREM", "REM"] and s.categories["ND"] is None
    s.short_bout_s, s.latency_min_bout_s = 60, 60
    res = analyse([("rat1", "ctrl", t)], s)
    assert summary(res, "total", "W", "time_min") == pytest.approx(11)
    assert summary(res, "total", "NREM", "time_min") == pytest.approx(26)
    assert summary(res, "total", "REM", "time_min") == pytest.approx(2)
    assert summary(res, "total", "(all)", "scored_min") == pytest.approx(39)
    assert summary(res, "total", "W", "pct") == pytest.approx(100 * 11 / 39)
    assert summary(res, "total", "NREM", "n_bouts") == 3
    assert summary(res, "total", "NREM", "bout_mean_s") == pytest.approx(520)
    assert summary(res, "total", "NREM", "bout_median_s") == pytest.approx(300)
    assert summary(res, "total", "NREM", "bout_max_s") == pytest.approx(1200)
    assert summary(res, "total", "NREM", "n_short_bouts") == 1
    assert summary(res, "total", "W", "bout_mean_s") == pytest.approx(330)
    # W->N, N->W, W->N, N->REM (REM -> ND -> NREM ne compte pas) = 4 en 39 min
    assert summary(res, "total", "(all)", "transitions_per_h") == pytest.approx(4 / (39 / 60))
    assert summary(res, "total", "NREM", "latency_min") == pytest.approx(10)
    assert summary(res, "total", "REM", "latency_min") == pytest.approx(36)
    assert summary(res, "total", "W", "latency_min") == pytest.approx(0)
    # 06:00-06:42 : tout en phase sombre (lumière 07:00-19:00)
    assert summary(res, "dark", "NREM", "time_min") == pytest.approx(26)
    assert summary(res, "light", "NREM", "time_min") == 0
    # épisodes et transitions
    assert [b["duration_s"] for b in res.bouts if b["state"] == "NREM"] == [300, 1200, 60]
    tr = {(r["from"], r["to"]): r["count"] for r in res.transitions}
    assert tr[("NREM", "REM")] == 1 and tr[("REM", "NREM")] == 0 and tr[("W", "NREM")] == 2
    # exports
    files = export(res, str(tmp_path / "out"), "t")
    rows = list(csv.DictReader(open(files["summary"], encoding="utf-8")))
    assert {"subject", "group", "period", "state", "parameter", "value", "unit"} <= set(rows[0])
    wide = list(csv.DictReader(open(files["summary_wide"], encoding="utf-8")))
    assert wide[0]["subject"] == "rat1" and float(wide[0]["total_NREM_time_min"]) == pytest.approx(26)
    assert os.path.isfile(files["bins"]) and os.path.isfile(files["bouts"]) and os.path.isfile(files["settings"])


def test_grouping_min_bout_and_bins():
    t = make_track(SEQ)
    s = default_settings([t])
    s.categories["NREM"] = "Sleep"
    s.categories["REM"] = "Sleep"
    s.categories["W"] = "Wake"
    s.order, s.min_bout_s, s.bin_s = ["Wake", "Sleep"], 61, 1800
    res = analyse([("rat1", "ctrl", t)], s)
    # Sleep : 5 min + (20 min + 2 min) + 1 min ; l'ND coupe le dernier épisode
    assert summary(res, "total", "Sleep", "time_min") == pytest.approx(28)
    assert summary(res, "total", "Sleep", "n_bouts") == 2          # l'épisode de 60 s < 61 s non compté
    bins = sorted({r["bin_start"] for r in res.bins})
    assert bins == ["2026-01-01 06:00:00", "2026-01-01 06:30:00"]


def test_cosinor():
    th = np.arange(0, 72, 1.0)
    y = 50 + 20 * np.cos(2 * np.pi * (th - 14) / 24)
    c = cosinor(th % 24, y)
    assert c["mesor"] == pytest.approx(50) and c["amplitude"] == pytest.approx(20)
    assert c["acrophase_h"] == pytest.approx(14) and c["r2"] == pytest.approx(1)


def test_circadian_profile_multiday():
    # 3 jours : sommeil de 07:00 à 19:00 (phase claire, rongeur), éveil la nuit
    day = [(1, 6 * 360), (2, 12 * 360), (1, 6 * 360)]          # 0-6 h W, 6-18 h NREM, 18-24 h W (époques de 10 s)
    t = make_track(day * 3, start=datetime(2026, 1, 1, 1, 0, 0, tzinfo=TZ))
    s = default_settings([t])
    res = analyse([("m1", "wt", t)], s)
    prof = {r["clock_hour"]: r["pct"] for r in res.circadian if r["state"] == "NREM"}
    assert prof[12] == pytest.approx(100) and prof[3] == pytest.approx(0)
    cz = next(r for r in res.cosinor if r["state"] == "NREM")
    assert 12 < cz["acrophase_h"] < 14 and cz["amplitude"] > 40
    assert summary(res, "light", "NREM", "pct") > 95 and summary(res, "dark", "W", "pct") > 95
