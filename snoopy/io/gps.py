"""Traces GPS : une position (longitude, latitude) datée par ligne.

Format SnooPy « .gps.tsv » (docs/FORMAT.md), écrit à l'import dans GPS/ à côté du .exp :
heures absolues en UTC, degrés décimaux WGS84, autres colonnes du fichier d'origine gardées
telles quelles. Le .exp mémorise son chemin et le recalage (shift, scale).

Import d'un CSV : colonnes détectées automatiquement (modifiables), date/heure (« Date_Time »,
« time », « timestamp »…), longitude (« lon »…), latitude (« lat »…). Les dates sont
interprétées selon `tz` : "local" (comme l'enregistrement : heure du poste), "UTC", ou un
décalage en heures ("+1", "-3"…). Le CSV n'est ni modifié ni relu ensuite.
"""
from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import numpy as np


GPS_EXT = ".gps.tsv"
DIR_GPS = "GPS"
_TAG = "# SnooPy gps"
_OFFSET = re.compile(r"\d[+-]\d{2}:?\d{2}$")
_DEC_COMMA = re.compile(r"^\s*[+-]?\d+,\d+\s*$")


def is_gps_tsv(path) -> bool:
    """Fichier au format SnooPy (première ligne), quel que soit son nom."""
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            return f.readline().startswith(_TAG)
    except OSError:
        return False


def _datetimes(ts):
    """Textes ISO -> datetime64[ms] ; « Z » ignoré, décalage écrit (+01:00) ramené en UTC."""
    ts = [s.strip().replace(" ", "T", 1).rstrip("Z") for s in ts]
    if not any(_OFFSET.search(s[10:]) for s in ts[:1] + ts[-1:]):
        try:
            return np.array(ts, dtype="datetime64[ms]")
        except ValueError:                        # autre format : analyse ligne à ligne
            pass

    def one(s):
        d = datetime.fromisoformat(s)
        return d if d.tzinfo is None else d.astimezone(timezone.utc).replace(tzinfo=None)
    return np.array([np.datetime64(one(s)) for s in ts], dtype="datetime64[ms]")


def _ms(td: timedelta):
    return np.timedelta64(int(round(td.total_seconds() * 1000)), "ms")


def _number(s):
    try:
        return float(s)
    except ValueError:
        try:
            return float(s.replace(",", "."))
        except ValueError:
            return float("nan")


def _valid(lon, lat):
    return np.isfinite(lon) & np.isfinite(lat) & (np.abs(lon) <= 360) & (np.abs(lat) <= 90)


def _clean(s):
    return " ".join(str(s).split())


def _guess(header, keys):
    low = [h.strip().lower() for h in header]
    for k in keys:
        for i, h in enumerate(low):
            if h == k:
                return header[i]
    for k in keys:
        for i, h in enumerate(low):
            if k in h:
                return header[i]
    return None


def guess_columns(header):
    """(temps, longitude, latitude) devinés d'après les noms de colonnes."""
    return (_guess(header, ["date_time", "datetime", "timestamp", "time", "date"]),
            _guess(header, ["decimal_longitude", "longitude", "lon", "lng", "long"]),
            _guess(header, ["decimal_latitude", "latitude", "lat"]))


def read_header(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        sample = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        return next(csv.reader(f, dialect)), dialect


def has_zone(path, time_col) -> bool:
    """La première heure du CSV porte son fuseau (« Z » ou « +01:00 »)."""
    header, dialect = read_header(path)
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        r = csv.reader(f, dialect)
        next(r)
        row = next((x for x in r if len(x) > header.index(time_col) and x[header.index(time_col)].strip()), None)
    s = row[header.index(time_col)].strip() if row else ""
    return s.endswith("Z") or bool(_OFFSET.search(s[10:]))


def tz_of(tz: str):
    """Fuseau des dates du CSV : None = heure locale du poste (comme l'enregistrement)."""
    tz = (tz or "local").strip()
    if tz.lower() == "local":
        return None
    if tz.upper() == "UTC":
        return timezone.utc
    return timezone(timedelta(hours=float(tz.replace(",", "."))))


@dataclass
class GpsTrack:
    name: str
    path: str
    tz: str = "UTC"                           # comment les heures du fichier importé ont été lues
    t: np.ndarray = field(default_factory=lambda: np.zeros(0))       # s, relatifs au début de l'enregistrement
    lon: np.ndarray = field(default_factory=lambda: np.zeros(0))
    lat: np.ndarray = field(default_factory=lambda: np.zeros(0))
    color: str = "#7dcfff"
    # recalage (voir snoopy.core.timesync) : t = anchor + shift + scale × (t_origine − anchor)
    shift: float = 0.0
    scale: float = 1.0
    anchor: datetime | None = None
    locked: bool = True
    link: str = ""                            # sources de même lien : recalées ensemble (timesync)
    t_raw: np.ndarray = field(default_factory=lambda: np.zeros(0))   # heures d'origine (s depuis le début)
    rec_start: datetime | None = None
    utc_offset: timedelta = timedelta(0)      # décalage UTC qui a servi à lire les heures d'origine
    skipped: int = 0                          # lignes sans position valide
    source: str = ""                          # fichier importé (pour information)

    def _offset(self, rec_start) -> timedelta:
        """Décalage UTC des heures du fichier d'origine ; « local » : comme l'enregistrement."""
        return offset_of(self.tz, rec_start)

    def _read(self):
        """-> (heures UTC, lon, lat) ; l'ordre des colonnes est libre."""
        if not is_gps_tsv(self.path):
            raise ValueError("pas au format SnooPy (.gps.tsv) : réimporter ce fichier (menu GPS)")
        meta, header, rows = read_gps_tsv(self.path, only=("time", "lon", "lat"))
        low = [h.strip().lower() for h in header]
        try:
            i, j, k = (low.index(c) for c in ("time", "lon", "lat"))
        except ValueError:
            raise ValueError(f"{os.path.basename(self.path)} : colonnes time, lon, lat attendues") from None
        n, self.skipped = max(i, j, k) + 1, 0
        good = [r for r in rows if len(r) >= n and r[i].strip()]
        lon, lat = (np.array([_number(r[c]) for r in good], dtype=float) for c in (j, k))
        ok = _valid(lon, lat)
        self.skipped = len(rows) - int(ok.sum())
        self.source = meta.get("source", "")
        self.tz = meta.get("time_zone") or "UTC"
        self.utc_offset = _parse_offset(meta.get("utc_offset"))
        sel = np.flatnonzero(ok)
        return _datetimes([good[x][i] for x in sel]), lon[sel], lat[sel]

    def load(self, rec_start: datetime | None):
        ref = _ref(rec_start)
        utc, lon, lat = self._read()
        if self.tz.lower() == "local":              # fuseau de l'enregistrement corrigé depuis l'import
            utc = utc + _ms(self.utc_offset - self._offset(ref))
        ref_utc = np.datetime64(ref.astimezone(timezone.utc).replace(tzinfo=None), "ms")
        t = (utc - ref_utc).astype(np.int64) / 1000.0
        order = np.argsort(t, kind="stable")
        self.t_raw, self.lon, self.lat = t[order], lon[order], lat[order]
        self.rec_start = ref
        self.apply_timing()
        return self

    def set_timezone(self, tz, rec_start):
        """Autre fuseau pour les heures d'origine : les heures UTC du fichier sont réécrites."""
        old = self.tz
        try:
            self.tz = tz
            self._rewrite_offset(self._offset(rec_start))
            return self.load(rec_start)
        except Exception:
            self.tz = old
            raise

    def follow_recording(self, rec_start):
        """Trace importée « comme l'enregistrement » : fuseau de l'enregistrement corrigé -> heures UTC
        du fichier corrigées aussi (à l'enregistrement du .exp)."""
        if self.tz.lower() == "local" and len(self.t_raw) and os.path.isfile(self.path) \
                and self._offset(rec_start) != self.utc_offset:
            self._rewrite_offset(self._offset(rec_start))

    def _rewrite_offset(self, off: timedelta):
        if not is_gps_tsv(self.path):                   # jamais le fichier d'origine de l'utilisateur
            raise ValueError("pas au format SnooPy (.gps.tsv) : réimporter ce fichier (menu GPS)")
        meta, header, rows = read_gps_tsv(self.path)
        i = [h.strip().lower() for h in header].index("time")
        rows = [r for r in rows if len(r) > i and r[i].strip()]
        when = np.datetime_as_string(_datetimes([r[i] for r in rows]) + _ms(_parse_offset(meta.get("utc_offset")) - off),
                                     unit="ms")
        for r, w in zip(rows, when):
            r[i] = f"{w}Z"
        write_gps_tsv(self.path, {**meta, "time_zone": self.tz, "utc_offset": _fmt_offset(off)}, header, rows)
        self.utc_offset = off

    def map_raw(self, raw):
        """Heure d'origine (s depuis le début de l'enregistrement) -> position recalée (s)."""
        if self.scale != 1.0:
            a = (self.anchor - self.rec_start).total_seconds() if self.anchor is not None and self.rec_start else 0.0
            raw = a + self.scale * (raw - a)
        return raw + self.shift

    def apply_timing(self):
        """t (s depuis le début de l'enregistrement) d'après les heures d'origine et le recalage."""
        self.t = self.map_raw(self.t_raw)

    def original_datetime(self, i: int):
        """Heure d'origine du point i (datetime), pour un repère de synchronisation."""
        return self.rec_start + timedelta(seconds=float(self.t_raw[i]))

    # --- accès
    @property
    def span(self):
        return (float(self.t[0]), float(self.t[-1])) if len(self.t) else (0.0, 0.0)

    def index_at(self, t):
        return int(np.clip(np.searchsorted(self.t, t), 0, max(0, len(self.t) - 1)))

    def position(self, t, max_gap=120.0):
        """(lon, lat) interpolés à t ; None hors de la trace ou dans un trou > max_gap s."""
        if not len(self.t) or t < self.t[0] or t > self.t[-1]:
            return None
        i = int(np.searchsorted(self.t, t))
        if i == 0:
            return float(self.lon[0]), float(self.lat[0])
        t0, t1 = self.t[i - 1], self.t[min(i, len(self.t) - 1)]
        if t1 - t0 > max_gap:
            return None
        f = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
        j = min(i, len(self.t) - 1)
        return (float(self.lon[i - 1] + f * (self.lon[j] - self.lon[i - 1])),
                float(self.lat[i - 1] + f * (self.lat[j] - self.lat[i - 1])))

    def speed(self, t, half=15.0):
        """Vitesse moyenne (m/s) sur [t - half, t + half]."""
        a, b = self.position(t - half), self.position(t + half)
        if a is None or b is None:
            return None
        return haversine(a[0], a[1], b[0], b[1]) / (2 * half)

    def slice(self, t0, t1):
        i0, i1 = np.searchsorted(self.t, [t0, t1])
        return slice(int(i0), int(i1))


def _ref(rec_start):
    ref = rec_start if rec_start is not None else datetime(2000, 1, 1)
    return ref.astimezone() if ref.tzinfo is None else ref


def offset_of(tz, rec_start) -> timedelta:
    z = tz_of(tz)
    return (_ref(rec_start).utcoffset() or timedelta(0)) if z is None else z.utcoffset(None)


def _fmt_offset(off: timedelta) -> str:
    m = int(round(off.total_seconds() / 60))
    return f"{'-' if m < 0 else '+'}{abs(m) // 60:02d}:{abs(m) % 60:02d}"


def _parse_offset(s) -> timedelta:
    m = re.match(r"([+-]?)(\d+):?(\d{2})?$", (s or "").strip())
    if not m:
        return timedelta(0)
    d = timedelta(hours=int(m.group(2)), minutes=int(m.group(3) or 0))
    return -d if m.group(1) == "-" else d


def read_gps_tsv(path, only=()):
    """-> (en-tête {clé: valeur}, noms des colonnes, lignes [textes]). only : colonnes utiles (les
    colonnes suivantes d'une ligne ne sont pas découpées : lecture plus rapide)."""
    meta, header, rows, cut = {}, None, [], -1
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.rstrip("\r\n")
            if header is None and line.startswith("#"):
                k, _s, v = line[1:].strip().partition("\t")
                if v:
                    meta[k.strip()] = v.strip()
            elif line.strip():
                if header is None:
                    header = line.split("\t")
                    low = [h.strip().lower() for h in header]
                    if only and all(c in low for c in only):
                        cut = 1 + max(low.index(c) for c in only)
                else:
                    rows.append(line.split("\t", cut))
    return meta, header or [], rows


def write_gps_tsv(path, meta, header, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(f"{_TAG} 1\n" + "".join(f"# {k}\t{v}\n" for k, v in meta.items() if v))
        f.write("\t".join(header) + "\n")
        f.writelines("\t".join(r) + "\n" for r in rows)
    os.replace(tmp, path)


def read_csv(path, time_col, lon_col, lat_col):
    """-> (heures telles qu'écrites, lon, lat, noms des autres colonnes, leurs textes, nb de lignes ignorées)."""
    header, dialect = read_header(path)
    idx = [header.index(c) for c in (time_col, lon_col, lat_col)]
    others = [i for i in range(len(header)) if i not in idx]
    dec = dialect.delimiter != ","
    n = max(idx) + 1
    ts, lo, la, ex, skipped = [], [], [], [], 0
    with open(path, newline="", encoding="utf-8-sig") as f:
        r = csv.reader(f, dialect)
        next(r)
        for row in r:
            if len(row) < n or not row[idx[0]] or not row[idx[1]] or not row[idx[2]]:
                skipped += bool(row)
                continue
            ts.append(row[idx[0]])
            lo.append(row[idx[1]])
            la.append(row[idx[2]])
            v = [_clean(row[i]) if i < len(row) else "" for i in others]
            ex.append([x.replace(",", ".") if dec and _DEC_COMMA.match(x) else x for x in v])
    lon, lat = (np.array([_number(x) for x in v], dtype=float) for v in (lo, la))
    ok = _valid(lon, lat)
    k = np.flatnonzero(ok)
    return (_datetimes([ts[i] for i in k]), lon[k], lat[k], [header[i] for i in others], [ex[i] for i in k],
            skipped + int((~ok).sum()))


def _new_track(rec, name) -> GpsTrack:
    """Trace de nom libre, avec un fichier neuf (à écrire) dans GPS/ à côté du .exp."""
    from .exp import track_basename, unique_path
    names = {x.name for x in rec.gps}
    base = name = _clean(name) or "GPS"
    k = 2
    while name in names:
        name, k = f"{base} {k}", k + 1
    return GpsTrack(name, os.path.abspath(unique_path(
        os.path.join(os.path.dirname(rec.path), DIR_GPS, track_basename(rec, name) + GPS_EXT))))


def import_csv(rec, path, name=None, time_col=None, lon_col=None, lat_col=None, tz="local") -> GpsTrack:
    """CSV -> nouvelle trace de `rec` (.gps.tsv dans GPS/). Colonnes non données : devinées. Le CSV
    n'est pas modifié."""
    header, _d = read_header(path)
    cols = [a or b for a, b in zip((time_col, lon_col, lat_col), guess_columns(header))]
    if None in cols:
        raise ValueError("Colonnes date / longitude / latitude introuvables : " + ", ".join(header))
    d, lon, lat, names, extra, skipped = read_csv(path, *cols)
    if not len(d):
        raise ValueError("Aucune position valide dans ce fichier.")
    off = offset_of(tz, rec.start)
    keep = [i for i in range(len(names)) if any(x[i] for x in extra)]        # colonnes vides : inutiles
    out, used = [], {"time", "lon", "lat"}
    for i in keep:
        base = c = _clean(names[i]) or f"column_{i + 1}"
        k = 2
        while c.lower() in used:
            c, k = f"{base}_{k}", k + 1
        used.add(c.lower())
        out.append(c)
    utc = d - _ms(off)
    when = np.datetime_as_string(utc, unit="ms")
    rows = [[f"{when[i]}Z", f"{lon[i]:.7f}", f"{lat[i]:.7f}", *(extra[i][c] for c in keep)]
            for i in np.argsort(utc, kind="stable")]
    g = _new_track(rec, name or os.path.splitext(os.path.basename(path))[0])
    write_gps_tsv(g.path, {"name": g.name, "source": os.path.abspath(path), "time_zone": tz,
                           "utc_offset": _fmt_offset(off)}, ["time", "lon", "lat", *out], rows)
    g.load(rec.start)
    g.skipped = skipped
    rec.gps.append(g)
    return g


def import_gps_tsv(rec, path) -> GpsTrack:
    """Fichier déjà au format SnooPy (autre enregistrement, script) -> copié dans GPS/ de `rec`."""
    stem = re.sub(r"(\.gps)?\.[^.]*$", "", os.path.basename(path), flags=re.I)
    meta, header, rows = read_gps_tsv(path)
    GpsTrack(stem, os.path.abspath(path)).load(rec.start)          # illisible : rien n'est créé
    g = _new_track(rec, meta.get("name") or stem)
    write_gps_tsv(g.path, {**meta, "name": g.name}, header, rows)
    g.load(rec.start)
    rec.gps.append(g)
    return g


def haversine(lon1, lat1, lon2, lat2):
    r = 6371008.8
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lon2 - lon1)
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return float(2 * r * np.arcsin(np.sqrt(a)))


def mercator(lon, lat):
    """Web Mercator (EPSG:3857, m) : même projection que les fonds de carte en ligne."""
    r = 6378137.0
    lat = np.clip(lat, -85.05, 85.05)
    return r * np.radians(lon), r * np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))
