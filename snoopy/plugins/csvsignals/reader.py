"""Reading a time-stamped CSV / text file of signals and converting it ONCE to .bin (float32,
interleaved) for a new acquisition group. No GUI: testable alone.

Flexible format: number of header lines, delimiter, decimal mark, time column (date-time text, time of
day without date, seconds from a start, or none = fixed rate), format of the time texts, columns to
import, value replacing the empty cells. Two time modes:
  * resample: samples RESAMPLED (linear interpolation) on a regular grid at the chosen rate, so
    irregular or changing sampling steps land at their true time; the timestamps are dropped;
  * keep_times: values stored AS READ, plus a time file (float64, seconds elapsed since the
    file start, one per sample; `TimeFile` in the .exp): SnooPy reads them on a regular grid.
A gap longer than `gap_s` starts a new file. `stability()` tells how regular the timestamps are.

Timestamped PACKETS (`blocks=True`): some loggers write packets of samples stamped at the packet
start (e.g. a whole second) with a nominal step inside the packet that is wrong (packets look
shorter than the time between them). Only the packet starts are then trusted: they are smoothed
(moving linear fit over `block_window` packets, which absorbs the rounding of the stamps) and the
samples are spread evenly between them; a real gap = time per sample between two packet starts
above 1.5 × the usual one.
Read by blocks: files of several GB are fine. The CSV is never modified."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np

DELIMS = {",": ",", ";": ";", "\t": "tab", " ": "space"}
_TIME_FORMATS = ("%d/%m/%Y %H:%M:%S.%f", "%d/%m/%Y %H:%M:%S", "%m/%d/%Y %H:%M:%S.%f", "%m/%d/%Y %H:%M:%S",
                 "%d.%m.%Y %H:%M:%S.%f", "%d.%m.%Y %H:%M:%S", "%Y/%m/%d %H:%M:%S.%f", "%Y/%m/%d %H:%M:%S")


@dataclass
class CsvSpec:
    path: str
    header_lines: int = 1
    delimiter: str = ","
    decimal: str = "."
    time_kind: str = "datetime"          # datetime | clock (time of day, no date) | seconds | none
    time_col: int = 0
    start: datetime | None = None        # seconds / none: time of t = 0 (aware)
    tz: object = None                    # tzinfo of naive date-times (None: local time of the PC)
    fs: float = 0.0                      # output rate (Hz); 0 = estimated
    channels: list = field(default_factory=list)   # [(column, name, unit)]
    gap_s: float = 0.0                   # gap starting a new file; 0 = automatic (max(1 s, 5 steps))
    keep_times: bool = False             # True: raw values + time file; False: resampled
    blocks: bool = False                 # timestamped packets: only the packet starts are trusted
    block_window: int = 61               # packets in the moving fit of the packet starts
    block_round: str = "floor"           # packet stamps rounded to the second: floor | nearest (| exact)
    time_format: str = ""                # "HH:mm:ss.zzz", "dd/MM/yyyy HH:mm:ss"…; "" = recognised automatically
    date: object = None                  # clock: date of the first line (then +1 day at each midnight)
    fill: float | None = None            # value of the empty / unreadable cells; None = no data (NaN)

    @property
    def text_time(self) -> bool:
        """Times written as text (date-time, or time of day)."""
        return self.time_kind in ("datetime", "clock")


# ---------------------------------------------------------------------------- inspection
def _lines(path, n):
    out = []
    with open(path, "rb") as f:
        for i, line in enumerate(f):
            if i >= n:
                break
            out.append(line.rstrip(b"\r\n").decode("utf-8-sig", "replace"))
    return out


def _is_num(s: str, decimal=".") -> bool:
    s = s.strip().strip('"')
    if decimal == ",":
        s = s.replace(",", ".")
    try:
        float(s)
        return True
    except ValueError:
        return False


def parse_time_text(values) -> np.ndarray:
    """Date-time texts -> int64 µs (naive, as written); NaT -> min int64. Vectorised ISO
    (`2024-10-07 15:13:31.0299`, with T or space), else a few day-first / month-first formats."""
    a = np.char.strip(np.asarray(values, dtype="U40"))
    a = np.char.strip(a, '"')
    a = np.char.replace(np.char.rstrip(a, "Z"), " ", "T")
    if len(a) and a.dtype.itemsize:
        a = _day_first_to_iso(a)
    try:
        return a.astype("datetime64[us]").astype(np.int64)
    except ValueError:
        pass
    out = np.full(len(a), np.iinfo(np.int64).min, np.int64)
    ep = datetime(1970, 1, 1)
    fmt = None
    for i, s in enumerate(a):
        try:                                   # ISO (one bad line must not lose the whole block)
            out[i] = np.datetime64(str(s), "us").astype(np.int64)
            continue
        except ValueError:
            pass
        s = str(s).replace("T", " ")
        for f in ([fmt] if fmt else []) + list(_TIME_FORMATS):
            try:
                d = datetime.strptime(s, f)
            except ValueError:
                continue
            fmt = f
            out[i] = int((d - ep) / timedelta(microseconds=1))
            break
    return out


DAY = 86_400_000_000                      # µs
NAT = np.iinfo(np.int64).min
_MISSING = {"", "-", "--", "na", "n/a", "nan", "null", "none"}
_CLOCK = re.compile(r"\d{1,2}:\d{2}(:\d{2}([.,]\d+)?)?")
_TOKENS = {"yyyy": r"(?P<Y>\d{4})", "yy": r"(?P<y>\d{2})", "MM": r"(?P<M>\d{1,2})", "dd": r"(?P<d>\d{1,2})",
           "HH": r"(?P<H>\d{1,2})", "hh": r"(?P<H>\d{1,2})", "mm": r"(?P<m>\d{1,2})", "ss": r"(?P<s>\d{1,2})",
           "AP": r"(?P<p>[AaPp])\.?[Mm]\.?"}


def _is_missing(s: str) -> bool:
    return s.strip().strip('"').strip().lower() in _MISSING


def _clean(s) -> str:
    return str(s).strip().strip('"').strip()


def format_regex(fmt: str):
    """Time format (yyyy yy MM dd HH mm ss zzz, AP for AM / PM) -> compiled expression. The
    decimals of the seconds (".zzz") may be absent, of any length, after a point or a comma.
    ValueError: no hours, or a date given in part."""
    out = ""
    for x in re.findall(r"[.,]z+|z+|yyyy|yy|MM|dd|HH|hh|mm|ss|AP|.", fmt.strip()):
        if x[0] in ".,z" and x[-1] == "z":
            out += r"(?:[.,](?P<f>\d+))?" if x[0] != "z" else r"(?P<f>\d+)"
        else:
            out += _TOKENS.get(x) or re.escape(x)
    try:
        rx = re.compile(out)
    except re.error as e:                        # e.g. the same field twice
        raise ValueError(f"time format: {e}") from None
    g = set(rx.groupindex)
    date = {"Y" if k == "y" else k for k in g & {"Y", "y", "M", "d"}}
    if "H" not in g or len(date) not in (0, 3):
        raise ValueError(f"incomplete time format: {fmt}")
    return rx


def format_has_date(fmt: str) -> bool:
    return bool({"Y", "y"} & set(format_regex(fmt).groupindex))


def parse_format(values, fmt: str) -> np.ndarray:
    """Texts in the format `fmt` -> int64 µs (since 1970, or since midnight without date)."""
    rx = format_regex(fmt)
    out = np.full(len(values), NAT, np.int64)
    days = {}
    for i, s in enumerate(values):
        m = rx.fullmatch(_clean(s))
        if m is None:
            continue
        g = m.groupdict()
        h, mi, se = int(g["H"]), int(g.get("m") or 0), int(g.get("s") or 0)
        if g.get("p"):
            h = h % 12 + (12 if g["p"] in "Pp" else 0)
        if h > 23 or mi > 59 or se > 59:
            continue
        us = int(((g.get("f") or "") + "000000")[:6])
        day = 0
        if g.get("M"):
            key = (g.get("Y") or "20" + g["y"], g["M"], g["d"])
            if key not in days:
                try:
                    days[key] = (datetime(*map(int, key)) - datetime(1970, 1, 1)).days
                except ValueError:
                    days[key] = None
            day = days[key]
            if day is None:
                continue
        out[i] = day * DAY + (h * 3600 + mi * 60 + se) * 1_000_000 + us
    return out


def parse_clock(values) -> np.ndarray:
    """Times of day `10:08:57.040` (also 9:08:57, 10:08, decimal comma) -> int64 µs since midnight."""
    a = np.char.strip(np.char.strip(np.char.strip(np.asarray(values, dtype="U40")), '"'))
    a = np.char.replace(a, ",", ".")
    a = np.where(np.char.find(a, ":") == 1, np.char.add("0", a), a)
    try:
        t = np.char.add("1970-01-01T", a).astype("datetime64[us]").astype(np.int64)
        if ((t >= 0) & (t < DAY)).all():
            return t
    except ValueError:
        pass
    return parse_format(a, "HH:mm:ss.zzz")          # some unreadable lines: one by one


def _times(spec, texts, state=None) -> np.ndarray:
    """Time texts of consecutive lines -> int64 µs (naive). Time of day: date of `spec` added, plus
    one day each time the clock goes back by more than 12 h. `state` (dict): carried over from one
    block of lines to the next."""
    if spec.time_kind != "clock":
        return parse_format(texts, spec.time_format) if spec.time_format else parse_time_text(texts)
    t = parse_format(texts, spec.time_format) if spec.time_format else parse_clock(texts)
    state = {} if state is None else state
    ok = t != NAT
    x = t[ok]
    if len(x):
        d = np.diff(np.concatenate([[state.get("last", x[0])], x]))
        day = state.get("day", 0) + np.cumsum((d < -DAY // 2).astype(np.int64) - (d > DAY // 2))
        state["last"], state["day"] = int(x[-1]), int(day[-1])
        t = t.copy()
        t[ok] = x + day * DAY + _date_us(spec)
    return t


def _date_us(spec) -> int:
    d = spec.date
    return 0 if d is None else (datetime(d.year, d.month, d.day) - datetime(1970, 1, 1)).days * DAY


def date_in_name(path: str):
    """Date written in the file name (2022-08-17, 2022_08_17, 20220817), or None."""
    for m in re.finditer(r"(?<!\d)((?:19|20)\d{2})([-_.]?)(\d{2})\2(\d{2})(?!\d)", os.path.basename(path)):
        try:
            return datetime(int(m[1]), int(m[3]), int(m[4])).date()
        except ValueError:
            pass
    return None


def _day_first_to_iso(a):
    """`dd/mm/yyyy[ T]HH:MM:SS[.,]fff` (also with . or -) -> ISO, vectorised; month-first when a
    "day" above 12 shows it; other texts unchanged."""
    w = a.dtype.itemsize // 4
    if w < 19:
        return a
    c = a.view("U1").reshape(len(a), w)
    sep = np.isin(c[:, 2], ["/", ".", "-"]) & (c[:, 5] == c[:, 2]) & (c[:, 10] == "T")
    if not sep.any():
        return a
    b = c[sep]
    d, m = b[:, 0:2], b[:, 3:5]
    try:
        first = np.array(["".join(x) for x in d], int)
        second = np.array(["".join(x) for x in m], int)
    except ValueError:
        return a
    if (second > 12).any() and not (first > 12).any():          # month-first file
        d, m = m, d
    iso = np.concatenate([b[:, 6:10], np.full((len(b), 1), "-"), m, np.full((len(b), 1), "-"), d, b[:, 10:]], 1)
    if iso.shape[1] > 19:                                     # virgule décimale des secondes
        iso[:, 19] = np.where(iso[:, 19] == ",", ".", iso[:, 19])
    out = a.copy()
    out[sep] = iso.view(f"U{w}").ravel()
    return out


def sniff(path: str, header_lines: int | None = None, n: int = 200) -> dict:
    """First look at a file: delimiter, decimal mark, number of header lines, column names,
    time column, preview rows, estimated rate."""
    lines = [ln for ln in _lines(path, n + 50)]
    body = [ln for ln in lines if ln.strip()]
    prio = {";": 3, "\t": 2, ",": 1, " ": 0}       # égalité : « ; » / tabulation (la virgule sert aux décimales)
    delim = max(DELIMS, key=lambda d: (min((ln.count(d) for ln in body[-20:]), default=0) > 0
                                       and len({ln.count(d) for ln in body[-20:]}) == 1, prio[d]))
    if min((ln.count(delim) for ln in body[-20:]), default=0) == 0:
        delim = ","
    decimal = "," if delim != "," and any("," in ln for ln in body[-20:]) else "."
    rows = [ln.split(delim) for ln in lines]
    ncol = max((len(r) for r in rows[-20:]), default=1)

    def data_like(r):         # most fields numeric or date-like
        if len(r) < ncol:
            return False
        empty = sum(_is_missing(x) for x in r)
        ok = sum(not _is_missing(x) and (_is_num(x, decimal) or bool(_CLOCK.fullmatch(_clean(x)))
                                         or parse_time_text([x])[0] > 0) for x in r)
        return ok >= 1 and ok + empty >= len(r)
    if header_lines is None:
        header_lines = 0
        while header_lines < len(rows) and not data_like(rows[header_lines]):
            header_lines += 1
    head = rows[header_lines - 1] if header_lines else []
    names = [h.strip().strip('"') or f"col{i + 1}" for i, h in enumerate(head)] if len(head) == ncol else \
        [f"col{i + 1}" for i in range(ncol)]
    data = rows[header_lines:header_lines + 30]
    time_col, time_kind = None, "none"
    for c in range(ncol):
        vals = [r[c] for r in data if len(r) > c]
        if vals and not all(_is_num(v, decimal) for v in vals) and (parse_time_text(vals) > 0).mean() >= 0.8:
            time_col, time_kind = c, "datetime"
            break
    if time_col is None:                         # time of day without date
        for c in range(ncol):
            vals = [r[c] for r in data if len(r) > c]
            if vals and sum(bool(_CLOCK.fullmatch(_clean(v))) for v in vals) >= 0.8 * len(vals):
                time_col, time_kind = c, "clock"
                break
    if time_col is None:
        for c in range(ncol):
            if names[c].lower().strip() in ("t", "time", "temps", "seconds", "sec", "s", "time (s)", "timestamp"):
                time_col, time_kind = c, "seconds"
                break
    fs = 0.0
    if time_col is not None:
        spec = CsvSpec(path, header_lines, delim, decimal, time_kind, time_col)
        fs = estimate_rate(spec)
    return {"delimiter": delim, "decimal": decimal, "header_lines": header_lines, "names": names,
            "ncol": ncol, "time_col": time_col, "time_kind": time_kind, "rows": data, "lines": lines[:header_lines + 30],
            "fs": fs}


def estimate_rate(spec: CsvSpec, n: int = 20000) -> float:
    """Rate (Hz) = 1 / median step of the first `n` timestamps (0 if unknown)."""
    if spec.time_kind == "none":
        return float(spec.fs or 0.0)
    for _i, t, _v in _blocks(spec, n, columns=[]):
        d = np.diff(t[t > np.iinfo(np.int64).min])
        d = d[d > 0]
        return float(1e6 / np.median(d)) if len(d) else 0.0
    return 0.0


# ---------------------------------------------------------------------------- lecture par blocs
def _num(fields, decimal):
    a = np.asarray(fields, dtype="S40")
    if decimal == ",":
        a = np.char.replace(a, b",", b".")
    a = np.char.strip(np.char.strip(a), b'"')
    try:
        return a.astype(np.float64)
    except ValueError:
        out = np.full(len(a), np.nan)
        for i, x in enumerate(a):
            try:
                out[i] = float(x)
            except ValueError:
                pass
        return out


def _blocks(spec: CsvSpec, block: int = 400_000, columns=None, keep_rows_of=None):
    """Yields (index of the first row, times in µs int64 (naive or absolute), values (n, c)).
    keep_rows_of : columns whose presence decides which lines are kept (default: those read), so
    that two passes reading different columns see the same rows."""
    cols = [c for c, _n, _u in spec.channels] if columns is None else list(columns)
    rows_of = cols if keep_rows_of is None else list(keep_rows_of)
    d = spec.delimiter.encode()
    tcol = spec.time_col if spec.time_kind != "none" else None
    row0, clock = 0, {}
    with open(spec.path, "rb") as f:
        for _ in range(spec.header_lines):
            f.readline()
        while True:
            lines = f.readlines(block * 40)
            if not lines:
                break
            parts = [ln.rstrip(b"\r\n").split(d) for ln in lines if ln.strip()]
            need = max(rows_of + ([tcol] if tcol is not None else []), default=0)
            parts = [p for p in parts if len(p) > need]
            n = len(parts)
            if n == 0:
                continue
            if tcol is None:
                t = np.zeros(n, np.int64)
            elif spec.text_time:
                t = _times(spec, [p[tcol].decode("utf-8", "replace") for p in parts], clock)
            else:
                s = _num([p[tcol] for p in parts], spec.decimal)
                t = np.where(np.isfinite(s), np.round(s * 1e6), np.iinfo(np.int64).min).astype(np.int64)
            v = np.empty((n, len(cols)), np.float64)
            for j, c in enumerate(cols):
                v[:, j] = _num([p[c] for p in parts], spec.decimal)
            if spec.fill is not None:
                v[~np.isfinite(v)] = spec.fill
            yield row0, t, v
            row0 += n


def _naive_us(dt: datetime) -> int:
    return int((dt - datetime(1970, 1, 1)) / timedelta(microseconds=1))


def convert(spec: CsvSpec, out_dir: str, base: str, progress=None, cancel=None) -> dict:
    """Converts the file to float32 .bin in `out_dir` (`<base>_<start>.bin`, one per continuous
    piece). Returns {"files": [(path, start datetime (aware), n samples)], "fs", "rows",
    "dropped", "gaps"}. `progress(fraction)`, `cancel()` -> True to stop (files removed)."""
    if not spec.channels:
        raise ValueError("no column to import")
    fs = float(spec.fs or estimate_rate(spec))
    if fs <= 0:
        raise ValueError("unknown sampling rate")
    step = 1e6 / fs                                  # µs
    gap = (spec.gap_s or max(1.0, 5 / fs)) * 1e6
    tz = spec.tz or datetime.now().astimezone().tzinfo
    if spec.time_kind == "clock" and spec.date is None:
        raise ValueError("date needed (times without date)")
    if spec.text_time:
        off = 0
    else:
        if spec.start is None:
            raise ValueError("start time needed")
        st = spec.start if spec.start.tzinfo else spec.start.replace(tzinfo=tz)
        off = _naive_us(st.astimezone(tz).replace(tzinfo=None))     # wall clock in `tz`, like the date-times
    size = max(1, os.path.getsize(spec.path))
    bt, binfo, btpos = None, None, 0
    if spec.blocks and spec.text_time:
        bt, binfo = block_times(spec, progress=(lambda f: progress(0.3 * f)) if progress else None, cancel=cancel)
        gap = binfo["gap_us"]
        if binfo["rate"] > 0:                       # grille à la fréquence réelle (débuts de paquets)
            fs = binfo["rate"]
            step = 1e6 / fs
    os.makedirs(out_dir, exist_ok=True)
    files, cur = [], None                            # cur = [path, handle, t0 µs, samples written]
    last_t, last_v = None, None
    rows = dropped = 0
    nat = np.iinfo(np.int64).min

    def close():
        if cur is not None:
            cur[1].close()
            tp = cur[0][:-4] + ".time" if cur[4] is not None else ""
            if cur[4] is not None:
                cur[4].close()
            if cur[3] == 0:
                os.remove(cur[0])
                if tp:
                    os.remove(tp)
            else:
                files.append((cur[0], datetime(1970, 1, 1) + timedelta(microseconds=int(cur[2])), cur[3], tp))

    def open_new(t0):
        nonlocal cur
        close()
        d = datetime(1970, 1, 1) + timedelta(microseconds=int(t0))
        name = f"{base}_{d:%Y-%m-%d_%H-%M-%S}-{d.microsecond // 1000:03d}.bin"
        p = os.path.join(out_dir, name)
        k = 2
        while os.path.exists(p):
            p = os.path.join(out_dir, f"{name[:-4]}_{k}.bin")
            k += 1
        cur = [p, open(p, "wb"), int(t0), 0, open(p[:-4] + ".time", "wb") if spec.keep_times else None]

    try:
        for i0, t, v in _blocks(spec):
            if cancel is not None and cancel():
                raise InterruptedError
            n = len(t)
            rows += n
            if spec.time_kind == "none":
                t = np.round((np.arange(i0, i0 + n) * step)).astype(np.int64) + off
            elif spec.time_kind == "seconds":
                ok = t != nat
                t = np.where(ok, t + off, nat)
            if bt is not None:                       # paquets : instants recalculés (1re passe)
                ok = t != nat
                k = int(ok.sum())
                t = t.copy()
                t[ok] = bt[btpos:btpos + k]
                btpos += k
            # garder les instants valides et strictement croissants
            ok = t != nat
            prev = last_t if last_t is not None else nat
            cm = np.maximum.accumulate(np.concatenate([[prev], np.where(ok, t, nat)]))[:-1]
            ok &= t > cm
            dropped += int(n - ok.sum())
            t, v = t[ok], v[ok]
            if not len(t):
                continue
            if spec.keep_times:                    # valeurs telles quelles + leurs instants
                prev = np.concatenate([[last_t if last_t is not None else t[0]], t[:-1]])
                cuts = np.flatnonzero(t - prev > gap)            # échantillon qui suit un trou
                starts = set(cuts.tolist())
                for idx in np.split(np.arange(len(t)), cuts):
                    if not len(idx):
                        continue
                    if cur is None or int(idx[0]) in starts:
                        open_new(t[idx[0]])
                    cur[1].write(v[idx].astype(np.float32).tobytes())
                    cur[4].write(((t[idx] - cur[2]) / 1e6).astype("<f8").tobytes())
                    cur[3] += len(idx)
                last_t, last_v = t[-1], v[-1:]
                if progress is not None:
                    progress(min(1.0, _prog(bt, spec, rows, size)))
                continue
            if last_t is not None:
                t = np.concatenate([[last_t], t])
                v = np.vstack([last_v, v])
            cuts = np.flatnonzero(np.diff(t) > gap) + 1
            pieces = np.split(np.arange(len(t)), cuts)
            for j, idx in enumerate(pieces):
                tt, vv = t[idx], v[idx]
                if cur is None or j > 0:
                    open_new(tt[0])
                t0, k = cur[2], cur[3]
                k_end = int(np.floor((tt[-1] - t0) / step + 1e-9))
                if k_end >= k:
                    g = t0 + np.arange(k, k_end + 1) * step
                    out = np.empty((len(g), vv.shape[1]), np.float32)
                    for c in range(vv.shape[1]):
                        out[:, c] = np.interp(g, tt, vv[:, c])
                    cur[1].write(out.tobytes())
                    cur[3] = k_end + 1
            last_t, last_v = t[-1], v[-1:]
            if progress is not None:
                progress(min(1.0, _prog(bt, spec, rows, size)))
        close()
        cur = None
    except BaseException:
        if cur is not None:
            cur[1].close()
            os.remove(cur[0])
            if cur[4] is not None:
                cur[4].close()
                os.remove(cur[0][:-4] + ".time")
            cur = None
        for p, _t, _n, tp in files:
            os.remove(p)
            if tp:
                os.remove(tp)
        raise
    aware = [(p, d.replace(tzinfo=tz), n) + ((tp,) if tp else ()) for p, d, n, tp in files]
    out = {"files": aware, "fs": fs, "rows": rows, "dropped": dropped, "gaps": max(0, len(files) - 1)}
    if binfo is not None:
        out["blocks"] = binfo
    return out


def _prog(bt, spec, rows, size):
    f = _pos(spec, rows, size)
    return f if bt is None else 0.3 + 0.7 * f


_avg_line = {}


def _pos(spec, rows, size):
    """Fraction of the file read (from the mean line length of the first lines)."""
    L = _avg_line.get(spec.path)
    if L is None:
        ln = _lines(spec.path, 200)
        L = _avg_line[spec.path] = max(1.0, sum(len(x) + 1 for x in ln) / max(1, len(ln)))
    return rows * L / size


_midnight_count = {}


def _midnights(spec, first, last, size) -> int:
    """Number of midnights between the first and the last line (times of day)."""
    key = (spec.path, size, os.path.getmtime(spec.path), spec.header_lines, spec.delimiter, spec.time_col,
           spec.time_format)
    if key not in _midnight_count:
        if size <= 20e6:
            end = first
            for _i, t, _v in _blocks(spec, columns=[]):
                t = t[t != NAT]
                end = int(t[-1]) if len(t) else end
            n = int(round((end - last) / DAY))
        else:
            fs = estimate_rate(spec)
            dur = 1e6 / fs / _pos(spec, 1, size) if fs > 0 else 0.0
            n = max(int(last < first), int(round((dur - (last - first)) / DAY)))
        _midnight_count[key] = n
    return _midnight_count[key]


def time_span(spec: CsvSpec):
    """(first, last) date-time of the file (naive, as written), read from its first and last
    lines only; (None, None) if the time column is not a date-time. Times of day: the number of
    midnights passed is counted (above 20 MB: deduced from the size and the usual step)."""
    if not spec.text_time:
        return None, None
    first = None
    for _i, t, _v in _blocks(spec, 50, columns=[]):
        ok = t[t != np.iinfo(np.int64).min]
        first = int(ok[0]) if len(ok) else None
        break
    with open(spec.path, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - 65536))
        tail = f.read().splitlines()[1:] or [b""]
    last = None
    for ln in reversed(tail):
        p = ln.split(spec.delimiter.encode())
        if len(p) > spec.time_col:
            v = _times(spec, [p[spec.time_col].decode("utf-8", "replace")])[0]
            if v != np.iinfo(np.int64).min:
                last = int(v)
                break
    if spec.time_kind == "clock" and first is not None and last is not None:
        last += DAY * _midnights(spec, first, last, size)
    ep = datetime(1970, 1, 1)
    conv = (lambda us: None if us is None else ep + timedelta(microseconds=us))
    return conv(first), conv(last)


def stability(spec: CsvSpec, n_chunks: int = 7, rows: int = 20000) -> dict:
    """How regular the timestamps are, from `n_chunks` blocks spread over the file (fast even on
    several GB): median step, rate, rate at the start / end, step-to-step jitter (% of the step),
    gaps, verdict "stable" | "variable" (rate changes) | "irregular" (jittery) | "unknown"."""
    if spec.time_kind == "none":
        return {"verdict": "unknown"}
    size = os.path.getsize(spec.path)
    nat = np.iinfo(np.int64).min
    steps, rates, packets, n_read = [], [], [], 0
    with open(spec.path, "rb") as f:
        for _ in range(spec.header_lines):
            f.readline()
        start = end = f.tell()
        for k in range(n_chunks):
            pos = start + int((size - start) * k / max(1, n_chunks))
            if pos < end:                             # petit fichier : pas de recouvrement des blocs
                pos = end
            f.seek(pos)
            if pos != end:
                f.readline()                          # ligne coupée
            if f.tell() >= size:
                break
            lines = [ln for ln in (f.readline() for _ in range(rows)) if ln.strip()]
            end = f.tell()
            parts = [ln.rstrip(b"\r\n").split(spec.delimiter.encode()) for ln in lines]
            parts = [p for p in parts if len(p) > spec.time_col]
            if len(parts) < 3:
                continue
            col = [p[spec.time_col] for p in parts]
            if spec.text_time:
                t = _times(spec, [c.decode("utf-8", "replace") for c in col])
            else:
                s = _num(col, spec.decimal)
                t = np.where(np.isfinite(s), np.round(s * 1e6), nat).astype(np.int64)
            t = t[t != nat]
            n_read += 1
            pk = detect_packets(t)
            if pk is not None:
                packets.append(pk)
            d = np.diff(t).astype(float)
            d = d[d > 0]
            for i in range(0, len(d), 2000):            # sous-blocs : fréquence et irrégularité locales
                x = d[i:i + 2000]
                if len(x) >= 20 or (i == 0 and len(x)):
                    steps.append(x)
                    rates.append(1e6 / np.median(x))
    if not steps:
        return {"verdict": "unknown"}
    d = np.concatenate(steps)
    med = float(np.median(d))
    gaps = int((d > max(1e6, 5 * med)).sum())
    # irrégularité d'un pas à l'autre, dans chaque bloc (un changement de fréquence n'en est pas une)
    jit = []
    for x in steps:
        m = np.median(x)
        x = x[x <= 1.5 * m]
        if len(x) > 2:
            jit.append(np.std(x) / m * 100)
    jitter = float(np.median(jit)) if jit else 0.0
    change = float((max(rates) - min(rates)) / np.median(rates) * 100)
    verdict = "irregular" if jitter >= 2 else ("variable" if change >= 0.5 else "stable")
    pk = None
    if packets and len(packets) >= 0.6 * n_read:          # paquets horodatés dans la plupart des blocs
        sizes = [p["size"] for p in packets]
        size = max(set(sizes), key=sizes.count)
        same = [p for p in packets if p["size"] == size]
        pk = {"size": size, "period_s": float(np.median([p["period_s"] for p in same])),
              "rate": float(np.median([p["rate"] for p in same]))}
        verdict = "packets"
    return {"verdict": verdict, "packets": pk, "fs": 1e6 / med, "step_ms": med / 1000, "rate_first": rates[0],
            "rate_last": rates[-1], "rate_change_pct": change, "jitter_pct": jitter, "gaps": gaps,
            "p01_ms": float(np.percentile(d, 1)) / 1000, "p99_ms": float(np.percentile(d, 99)) / 1000}


# ---------------------------------------------------------------------------- paquets horodatés
def _packet_starts(t):
    """Indices where a packet starts (step far from the usual intra-packet step), 0 included."""
    d = np.diff(t)
    m = np.median(d) if len(d) else 0
    return np.concatenate([[0], np.flatnonzero((d > 1.5 * m) | (d < 0.5 * m)) + 1]) if m > 0 else np.array([0])


def detect_packets(t) -> dict | None:
    """Timestamped packets in a run of timestamps (µs): constant number of samples between big
    steps, packets shorter than the time between their starts. -> {"size", "period_s", "rate"}."""
    t = np.asarray(t, np.int64)
    if len(t) < 50:
        return None
    k = _packet_starts(t)
    if len(k) < 4:
        return None
    n = np.diff(k)[1:]                       # (le premier paquet peut être coupé)
    if not len(n):
        return None
    vals, cnt = np.unique(n, return_counts=True)
    size = int(vals[np.argmax(cnt)])
    if cnt.max() < 0.8 * len(n) or size < 3:
        return None
    per = (np.diff(t[k])[1:] / 1e6)[n == size]
    inner = (t[k[1] + size - 1] - t[k[1]]) / 1e6 if k[1] + size - 1 < len(t) else 0.0
    if not len(per) or np.median(per) < 1.2 * inner * size / max(1, size - 1):
        return None                          # paquets jointifs : horodatage ordinaire
    per = per[per < 1.5 * np.median(per)]                # sans les vrais trous
    return {"size": size, "period_s": float(np.mean(per)), "rate": float(size / np.mean(per))}


def block_times(spec: CsvSpec, progress=None, cancel=None):
    """First pass for packets: reads the time column only and returns (times in µs for every row
    with a valid time, info {"rate", "packets", "gaps", "gap_us", "rounding_s"})."""
    nat = np.iinfo(np.int64).min
    parts, size = [], max(1, os.path.getsize(spec.path))
    rows = 0
    for _i, t, _v in _blocks(spec, columns=[], keep_rows_of=[c for c, _n, _u in spec.channels]):
        if cancel is not None and cancel():
            raise InterruptedError
        rows += len(t)
        parts.append(t[t != nat])
        if progress is not None:
            progress(0.9 * min(1.0, _pos(spec, rows, size)))
    t = np.concatenate(parts) if parts else np.zeros(0, np.int64)
    if len(t) < 2:
        return t, {"rate": 0.0, "packets": 0, "gaps": 0, "gap_us": 1e6, "rounding_s": 0.0}
    kb = _packet_starts(t)
    tb = t[kb].astype(np.float64)
    # débuts arrondis à la seconde (tous à .000) : arrondi « inférieur » = début vrai 0,5 s plus tard
    # en moyenne ; « au plus proche » : pas de décalage
    quantum = 1e6 if len(tb) > 3 and not np.any(np.mod(t[kb], 1_000_000)) else 0.0
    bias = quantum / 2 if spec.block_round == "floor" else 0.0
    nb = np.diff(np.concatenate([kb, [len(t)]]))
    per_sample = np.diff(tb) / nb[:-1]                     # µs par échantillon entre deux débuts
    med = float(np.median(per_sample)) if len(per_sample) else 1e6
    brk = np.flatnonzero(per_sample > 1.5 * med) + 1       # vrai trou avant le paquet n° brk
    cont = per_sample[per_sample <= 1.5 * med]
    usual = float(np.mean(cont)) if len(cont) else med     # moyenne : débuts arrondis (ex. à la seconde)
    out = np.empty(len(t), np.float64)
    resid = []
    h = max(1, spec.block_window // 2)
    for r0, r1 in zip(np.concatenate([[0], brk]), np.concatenate([brk, [len(kb)]])):
        x = kb[r0:r1].astype(np.float64)
        y = tb[r0:r1]
        m = len(x)
        fit, slope = y.copy(), np.full(m, usual)
        for i in range(m):                                 # droite locale : arrondi des débuts absorbé
            a, b = max(0, i - h), min(m, i + h + 1)
            if b - a < 3:
                continue
            xx, yy = x[a:b] - x[i], y[a:b] - y[i]
            mx, my = xx.mean(), yy.mean()
            vx = ((xx - mx) ** 2).sum()
            if vx > 0:
                slope[i] = ((xx - mx) * (yy - my)).sum() / vx
                fit[i] = y[i] + my - slope[i] * mx
        resid.append(y - fit)
        s0 = int(kb[r0])
        s1 = int(kb[r1]) if r1 < len(kb) else len(t)
        k = np.arange(s0, s1, dtype=np.float64)
        seg = np.interp(k, x, fit) if m >= 2 else fit[0] + (k - x[0]) * usual
        tail = k > x[-1]                                   # après le dernier début : pente locale
        seg[tail] = fit[-1] + (k[tail] - x[-1]) * slope[-1]
        out[s0:s1] = seg + bias
    if progress is not None:
        progress(1.0)
    r = np.concatenate(resid)
    return np.round(out).astype(np.int64), {
        "rate": 1e6 / usual, "packets": int(len(kb)), "gaps": int(len(brk)),
        "gap_us": 1.5 * usual * float(np.median(nb)), "rounding_s": float(np.std(r) / 1e6),
        "quantum_s": quantum / 1e6, "bias_s": bias / 1e6}
