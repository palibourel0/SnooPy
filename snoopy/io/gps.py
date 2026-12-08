"""Traces GPS (CSV) : une position (longitude, latitude) datée par ligne.

Colonnes détectées automatiquement (modifiables) : date/heure (« Date_Time »,
« time », « timestamp »…), longitude (« lon »…), latitude (« lat »…). Les dates
sans fuseau sont interprétées selon `tz` : "local" (comme l'enregistrement : heure
du poste), "UTC", ou un décalage en heures ("+1", "-3"…).
Le fichier est lu sur place (aucune copie) ; le .exp mémorise son chemin.
"""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import numpy as np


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
    time_col: str
    lon_col: str
    lat_col: str
    tz: str = "local"
    t: np.ndarray = field(default_factory=lambda: np.zeros(0))       # s, relatifs au début de l'enregistrement
    lon: np.ndarray = field(default_factory=lambda: np.zeros(0))
    lat: np.ndarray = field(default_factory=lambda: np.zeros(0))
    color: str = "#7dcfff"
    # recalage (voir snoopy.core.timesync) : t = anchor + shift + scale × (t_origine − anchor)
    shift: float = 0.0
    scale: float = 1.0
    anchor: datetime | None = None
    locked: bool = True
    t_raw: np.ndarray = field(default_factory=lambda: np.zeros(0))   # heures d'origine (s depuis le début)
    rec_start: datetime | None = None

    def load(self, rec_start: datetime | None):
        header, dialect = read_header(self.path)
        idx = [header.index(c) for c in (self.time_col, self.lon_col, self.lat_col)]
        n = max(idx) + 1
        ts, lo, la = [], [], []
        with open(self.path, newline="", encoding="utf-8-sig") as f:
            r = csv.reader(f, dialect)
            next(r)
            for row in r:
                if len(row) < n or not row[idx[0]] or not row[idx[1]] or not row[idx[2]]:
                    continue
                ts.append(row[idx[0]].strip().replace("T", " ").rstrip("Z"))
                lo.append(row[idx[1]])
                la.append(row[idx[2]])
        try:
            d = np.array([s.replace(" ", "T") for s in ts], dtype="datetime64[ms]")
        except ValueError:                        # autre format : analyse ligne à ligne
            d = np.array([np.datetime64(datetime.fromisoformat(s)) for s in ts], dtype="datetime64[ms]")
        lon = np.array(lo, dtype=float)
        lat = np.array(la, dtype=float)
        # dates du CSV -> UTC -> secondes depuis le début de l'enregistrement
        ref = rec_start if rec_start is not None else datetime(2000, 1, 1).astimezone()
        ref = ref.astimezone() if ref.tzinfo is None else ref
        z = tz_of(self.tz)
        off = (ref.utcoffset() or timedelta(0)) if z is None else z.utcoffset(None)   # « local » : comme l'enregistrement
        ref_utc = np.datetime64(ref.astimezone(timezone.utc).replace(tzinfo=None), "ms")
        off_ms = np.timedelta64(int(off.total_seconds() * 1000), "ms")
        t = ((d - off_ms) - ref_utc).astype(np.int64) / 1000.0
        ok = np.isfinite(lon) & np.isfinite(lat) & np.isfinite(t)
        order = np.argsort(t[ok], kind="stable")
        self.t_raw, self.lon, self.lat = t[ok][order], lon[ok][order], lat[ok][order]
        self.rec_start = ref
        self.apply_timing()
        return self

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


def open_gps(path, rec_start, name=None, time_col=None, lon_col=None, lat_col=None, tz="local") -> GpsTrack:
    header, _d = read_header(path)
    gt, gl, ga = guess_columns(header)
    tr = GpsTrack(name or os.path.splitext(os.path.basename(path))[0], os.path.abspath(path),
                  time_col or gt, lon_col or gl, lat_col or ga, tz)
    if None in (tr.time_col, tr.lon_col, tr.lat_col):
        raise ValueError("Colonnes date / longitude / latitude introuvables : " + ", ".join(header))
    return tr.load(rec_start)
