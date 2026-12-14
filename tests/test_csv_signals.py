"""Time-stamped CSV import (plugin csvsignals): format detection, block conversion, irregular
steps, gaps, invalid lines, seconds / fixed-rate time."""
from datetime import datetime, timedelta, timezone

import numpy as np

from snoopy.plugins.csvsignals import reader as R

T0 = datetime(2024, 10, 7, 15, 13, 31)


def _write(path, n=3000, header="timestamp,x,y\n", step_ms=lambda i: 30, gap_at=None, sep=",", fmt=None):
    t = T0
    with open(path, "w") as f:
        f.write(header)
        for i in range(n):
            ts = fmt(t) if fmt else f"{t:%Y-%m-%d %H:%M:%S.%f}"
            v = 1000 * np.sin(2 * np.pi * (t - T0).total_seconds() / 7.0)
            f.write(f"{ts}{sep}{v:.3f}{sep}{i}\n".replace(".", "," if sep == ";" else ".")
                    if sep == ";" else f"{ts}{sep}{v:.3f}{sep}{i}\n")
            t += timedelta(milliseconds=step_ms(i)) + (timedelta(seconds=60) if i == gap_at else timedelta(0))


def test_sniff_and_convert_irregular_with_gap(tmp_path):
    p = tmp_path / "a.csv"
    _write(p, step_ms=lambda i: 30 if i < 1500 else 33, gap_at=2000)
    info = R.sniff(str(p))
    assert info["header_lines"] == 1 and info["time_col"] == 0 and info["time_kind"] == "datetime"
    assert info["names"] == ["timestamp", "x", "y"] and abs(info["fs"] - 1000 / 30) < 1e-6
    spec = R.CsvSpec(str(p), 1, ",", ".", "datetime", 0, tz=timezone.utc, fs=info["fs"],
                     channels=[(1, "x", "")])
    r = R.convert(spec, str(tmp_path / "Bin"), "G")
    assert len(r["files"]) == 2 and r["dropped"] == 0 and r["rows"] == 3000
    for f, st, n in r["files"]:
        a = np.fromfile(f, np.float32)
        assert len(a) == n
        g = (st.replace(tzinfo=None) - T0).total_seconds() + np.arange(n) / r["fs"]
        assert np.abs(a - 1000 * np.sin(2 * np.pi * g / 7.0)).max() < 1.0       # true times kept
    a, b = R.time_span(spec)
    assert a == T0 and b > a


def test_header_lines_semicolon_decimal_comma_and_bad_lines(tmp_path):
    p = tmp_path / "b.txt"
    _write(p, n=500, header="Logger 6934\nunits: s, g\ntime;acc;n\n", sep=";",
           fmt=lambda t: f"{t:%d/%m/%Y %H:%M:%S}.{t.microsecond // 1000:03d}")
    with open(p, "a") as f:
        f.write("not a time;1;2\n")
    info = R.sniff(str(p))
    assert info["header_lines"] == 3 and info["delimiter"] == ";" and info["decimal"] == ","
    assert info["names"] == ["time", "acc", "n"] and info["time_kind"] == "datetime"
    spec = R.CsvSpec(str(p), 3, ";", ",", "datetime", 0, fs=info["fs"], channels=[(1, "acc", "g"), (2, "n", "")])
    r = R.convert(spec, str(tmp_path / "Bin"), "G")
    assert r["dropped"] == 1 and sum(n for _f, _s, n in r["files"]) == 500


def test_seconds_and_fixed_rate(tmp_path):
    p = tmp_path / "c.csv"
    with open(p, "w") as f:
        f.write("t,v\n")
        for i in range(1000):
            f.write(f"{i * 0.01:.2f},{i}\n")
    st = datetime(2024, 1, 1, 12, tzinfo=timezone.utc)
    spec = R.CsvSpec(str(p), 1, ",", ".", "seconds", 0, start=st, tz=timezone.utc, fs=100, channels=[(1, "v", "")])
    r = R.convert(spec, str(tmp_path / "B1"), "G")
    (f, s, n), = r["files"]
    assert s == st and n == 1000 and np.allclose(np.fromfile(f, np.float32), np.arange(1000))
    spec = R.CsvSpec(str(p), 1, ",", ".", "none", 0, start=st, tz=timezone.utc, fs=50, channels=[(1, "v", "")])
    r = R.convert(spec, str(tmp_path / "B2"), "G")
    (f, s, n), = r["files"]
    assert n == 1000 and np.allclose(np.fromfile(f, np.float32), np.arange(1000))


def test_cancel_removes_files(tmp_path):
    p = tmp_path / "d.csv"
    _write(p, n=2000)
    spec = R.CsvSpec(str(p), 1, ",", ".", "datetime", 0, fs=1000 / 30, channels=[(1, "x", "")])
    out = tmp_path / "Bin"
    try:
        R.convert(spec, str(out), "G", cancel=lambda: True)
    except InterruptedError:
        pass
    assert not list(out.glob("*.bin"))


def test_keep_times_and_timed_reading(tmp_path):
    """Time file mode: raw values kept, read back on a regular grid (interpolated on the fly)."""
    from snoopy.io.binfile import BinGroup
    p = tmp_path / "e.csv"
    _write(p, n=3000, step_ms=lambda i: 30 if i < 1500 else 33, gap_at=2000)
    spec = R.CsvSpec(str(p), 1, ",", ".", "datetime", 0, tz=timezone.utc, fs=1000 / 30,
                     channels=[(1, "x", ""), (2, "i", "")], keep_times=True)
    r = R.convert(spec, str(tmp_path / "Bin"), "G")
    assert len(r["files"]) == 2 and all(len(f) == 4 for f in r["files"])
    f, st, n, tp = r["files"][0]
    raw = np.fromfile(f, np.float32).reshape(-1, 2)
    tt = np.fromfile(tp, "<f8")
    assert n == len(raw) == len(tt) == 2001 and tt[0] == 0
    assert np.array_equal(raw[:, 1], np.arange(2001))                      # values not modified
    assert abs(tt[1500] - 1500 * 0.030) < 1e-9 and abs(tt[1501] - tt[1500] - 0.033) < 1e-9
    g = BinGroup("G", 1000 / 30, 2, "float32")
    seg = g.add_file(f, 0, tp)
    assert seg.n_raw == 2001 and seg.n_samples == int(tt[-1] * g.fs) + 1
    x = g.read_raw([0], 0, seg.n_samples)[:, 0]
    grid = np.arange(seg.n_samples) / g.fs
    assert np.abs(x - 1000 * np.sin(2 * np.pi * grid / 7.0)).max() < 1.0     # true times kept
    part = g.read_raw(1, 1000, 1100)                                        # a window only
    assert np.allclose(part, np.interp(np.arange(1000, 1100) / g.fs, tt, raw[:, 1]))
    dec = g.read_raw(1, 0, seg.n_samples, 50)                               # reduced view: nearest
    assert len(dec) == -(-seg.n_samples // 50) and np.isfinite(dec).all()


def test_stability(tmp_path):
    p = tmp_path / "f.csv"
    _write(p, n=6000)
    s = R.stability(R.CsvSpec(str(p), 1, ",", ".", "datetime", 0))
    assert s["verdict"] == "stable" and abs(s["fs"] - 1000 / 30) < 1e-6 and s["gaps"] == 0
    p = tmp_path / "g.csv"
    _write(p, n=6000, step_ms=lambda i: 30 if i < 3000 else 33, gap_at=4000)
    s = R.stability(R.CsvSpec(str(p), 1, ",", ".", "datetime", 0))
    assert s["verdict"] == "variable" and s["rate_change_pct"] > 5 and s["gaps"] == 1
    p = tmp_path / "h.csv"
    rng = np.random.default_rng(0)
    _write(p, n=6000, step_ms=lambda i: 30 + float(rng.uniform(-6, 6)))
    s = R.stability(R.CsvSpec(str(p), 1, ",", ".", "datetime", 0))
    assert s["verdict"] == "irregular" and s["jitter_pct"] > 5


def _packets_csv(path, n_packets=400, size=50, true_fs=24.0, inner_ms=33, gap_after=250, gap_s=120.0):
    """Logger writing packets of `size` samples stamped at the (rounded down) second of their
    start, with a wrong nominal step inside; true continuous rate `true_fs`; one real gap."""
    with open(path, "w") as f:
        f.write("timestamp,x\n")
        k = 0
        t_true0 = 0.3
        for p in range(n_packets):
            if p == gap_after:
                t_true0 += gap_s
            t_start = t_true0 + (k if p < gap_after else k) / true_fs
            stamp = T0 + timedelta(seconds=int(t_start))
            for i in range(size):
                tt = t_start + i / true_fs                                    # true instant
                f.write(f"{stamp + timedelta(milliseconds=inner_ms * i):%Y-%m-%d %H:%M:%S.%f},"
                        f"{1000 * np.sin(2 * np.pi * tt / 9.0):.3f}\n")
            k += size


def test_timestamped_packets(tmp_path):
    p = tmp_path / "pk.csv"
    _packets_csv(p)
    spec = R.CsvSpec(str(p), 1, ",", ".", "datetime", 0, tz=timezone.utc)
    st = R.stability(spec)
    assert st["verdict"] == "packets" and st["packets"]["size"] == 50 and abs(st["packets"]["rate"] - 24) < 1.5
    spec.blocks, spec.fs, spec.channels = True, 24.0, [(1, "x", "")]
    r = R.convert(spec, str(tmp_path / "Bin"), "G")
    assert len(r["files"]) == 2                                          # only the real gap splits
    assert abs(r["blocks"]["rate"] - 24.0) < 0.05 and r["blocks"]["gaps"] == 1
    for f, s, n in r["files"]:
        a = np.fromfile(f, np.float32)
        g = (s.replace(tzinfo=None) - T0).total_seconds() + np.arange(n) / 24.0
        ok = slice(30 * 24, n - 30 * 24)                                  # (edges: fewer stamps to fit)
        assert np.abs(a[ok] - 1000 * np.sin(2 * np.pi * g[ok] / 9.0)).max() < 60   # < 0.09 s error
    # the same with the time file
    spec.keep_times = True
    r = R.convert(spec, str(tmp_path / "Bin2"), "G")
    f, s, n, tp = r["files"][0]
    tt = np.fromfile(tp, "<f8")
    assert len(tt) == n == 250 * 50 and abs(np.median(np.diff(tt)) - 1 / 24) < 1e-3
