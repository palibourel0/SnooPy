"""The scoring follows the source (acquisition group, camera, GPS trace) it is LINKED to; not linked: it stays.

When the files of this source move or stretch (offset, drift, sampling rate corrected), each linked
track gets the same change of time, so that every epoch, event or marker stays on the same data:

  * same offset everywhere: the track is shifted as a whole (exact, nothing resampled);
  * otherwise: events and markers get their corrected time (exact); a hypnogram keeps its grid, each
    value is read at the corresponding old time (a transition is right to within half a value).
    Between two files, the time is spread over the new interval.

Before tracks are resampled, a copy of them is written in Events/Before_resync/<date>/. Undoing puts
these copies back if the tracks have not been edited since; otherwise the inverse change is applied
to the edited tracks. No Qt.
"""
from __future__ import annotations

import copy
import hashlib
import os
from contextlib import contextmanager
from datetime import datetime, timedelta

import numpy as np

from .tracks import EpochTrack, EventTrack, load_track_file

FOLDER = "Before_resync"
SAME = 1e-5                                       # s: offsets considered equal


class TimeMap:
    """Old time -> new time (s in the recording), from the places of the files of a group.
    files: [(old start, old end, new start, new end)]."""

    def __init__(self, files):
        self.files = sorted(files)

    @property
    def offset(self) -> float | None:
        """Offset if it is the same everywhere, else None."""
        d = [x for a, b, p, q in self.files for x in (p - a, q - b)]
        return None if max(d) - min(d) > SAME else float(np.mean(d))

    def inverse(self) -> TimeMap:
        return TimeMap([(p, q, a, b) for a, b, p, q in self.files])

    def _pieces(self):
        """(start, end, new start, new end): files, and between two of them the interval."""
        out, prev = [], None
        for f in self.files:
            if prev is not None and f[0] > prev[1]:
                out.append((prev[1], f[0], prev[3], f[2]))
            out.append(f)
            prev = f
        return out

    def __call__(self, t):
        t = np.asarray(t, float)
        a, b, p, q = self.files[0]
        out = t + (p - a)                          # before the first file
        for a, b, p, q in self._pieces():
            k = (t >= a) & (t <= b)
            out = np.where(k, p + (t - a) * ((q - p) / (b - a) if b > a else 1.0), out)
        a, b, p, q = max(self.files, key=lambda f: f[1])
        return np.where(t > b, t + (q - b), out)


# ------------------------------------------------------------------ tracks
def remap(track, tmap: TimeMap) -> None:
    """Applies the change of time to a track, in memory."""
    d = tmap.offset
    if d is not None:
        if abs(d) > 1e-9:
            track.shift(d)
        return
    if isinstance(track, EpochTrack):
        _remap_epochs(track, tmap)
    elif isinstance(track, EventTrack):
        if track.events:
            a, b = tmap([e.start for e in track.events]), tmap([e.end for e in track.events])
            for e, x, y in zip(track.events, a, b):
                e.start, e.end = float(x), float(max(x, y))
        track._reindex()
    else:
        for m, x in zip(track.markers, tmap([m.time for m in track.markers])):
            m.time = float(x)
        track.markers.sort(key=lambda m: m.time)
    track.dirty = True


def _remap_epochs(t, tmap):
    if not t.spans:
        return
    old, dens, o0, rate = t.values, t.density, t.origin, t.rate
    step = int(round(t.epoch * rate))              # values per epoch
    cell = lambda x: (float(x) - o0) * rate / step  # noqa: E731 — in epochs, on the grid of the track
    a = [int(np.floor(round(cell(tmap(o0 + s.start / rate)), 6))) for s in t.spans]
    b = [int(np.ceil(round(cell(tmap(o0 + (s.start + s.n) / rate)), 6))) for s in t.spans]
    first, n = min(a), (max(b) - min(a)) * step
    cov = np.zeros(n, bool)
    for i, j in zip(a, b):
        cov[(i - first) * step:(j - first) * step] = True
    for (_a0, b0, _p0, q0), (a1, _b1, p1, _q1) in zip(tmap.files, tmap.files[1:]):
        if a1 - b0 < 1 / rate:                     # files that followed each other, now apart: nothing between
            i, j = int(np.ceil(round(cell(q0), 6))), int(np.floor(round(cell(p1), 6)))
            if j > i:
                cov[max(0, (i - first) * step):max(0, (j - first) * step)] = False
    centre = o0 + (first * step + np.arange(n) + 0.5) / rate
    k = np.floor((tmap.inverse()(centre) - o0) * rate).astype(np.int64)
    ok = (k >= 0) & (k < len(old)) & cov
    t.values = np.full(n, t.default, old.dtype)
    t.values[ok] = old[k[ok]]
    if dens is not None:
        ok &= k < len(dens)
        t.density = np.zeros((n, dens.shape[1]), np.float32)
        t.density[ok] = dens[k[ok]]
    t.set_covered(cov)
    t.origin = o0 + first * step / rate
    if t.origin_dt is not None:
        t.origin_dt += timedelta(seconds=first * step / rate)


# ------------------------------------------------------------------ copies
def _key(t) -> str:
    return os.path.basename(t.path) if t.path else ""


def _digest(t) -> str:
    """Content of a track as written on disk (data only: not its colours or labels)."""
    h = hashlib.md5()
    if isinstance(t, EpochTrack):
        k = np.flatnonzero(t.values != t.default)  # trailing empty epochs: added on opening, not an edit
        h.update((t.origin_dt.isoformat(timespec="milliseconds") if t.origin_dt else "").encode())
        h.update(t.values[:k[-1] + 1 if len(k) else 0].astype("<i4").tobytes())
        if t.density is not None:                  # as written: 3 decimals
            d = np.rint(t.density * 1000).astype("<i2")
            k = np.flatnonzero(d.any(axis=1))
            h.update(d[:k[-1] + 1 if len(k) else 0].tobytes())
    else:
        o = t.origin_dt.isoformat(timespec="milliseconds") if t.origin_dt else ""
        rows = [(e.start, e.end, e.code, e.comment, e.channel) for e in t.events] if isinstance(t, EventTrack) \
            else [(m.time, m.time, m.code, m.comment, "") for m in t.markers]
        n = 4 if isinstance(t, EventTrack) else 6        # decimals written in the file
        h.update((o + "\n".join(f"{a - t.origin:.{n}f}|{b - t.origin:.{n}f}|{r}" for a, b, *r in rows)).encode())
    return h.hexdigest()


def backup(tracks, events: str) -> str:
    """Copy of `tracks` in Events/Before_resync/<date>/; name of the folder ("" if no track)."""
    tracks = [t for t in tracks if not isinstance(t, EpochTrack) or t.spans]
    if not tracks:
        return ""
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    name, k = stamp, 2
    while os.path.exists(os.path.join(events, FOLDER, name)):
        name, k = f"{stamp}_{k}", k + 1
    dest = os.path.join(events, FOLDER, name)
    os.makedirs(dest)
    for t in tracks:
        c = copy.copy(t)                           # values and events are only read by save()
        c.path = os.path.join(dest, _key(t))
        c.save()
    return name


def _restore(t, path, rec_start) -> None:
    """Puts back in `t` the data of its copy; its name, states and files stay the present ones."""
    c = load_track_file(path, rec_start)
    if isinstance(t, EpochTrack):
        t.values, t.origin, t.origin_dt, t.spans = c.values, c.origin, c.origin_dt, c.spans
        if t.density is not None and c.density is not None:
            t.density, t.density_codes = c.density, c.density_codes
    elif isinstance(t, EventTrack):
        t.events, t.origin, t.origin_dt = c.events, c.origin, c.origin_dt
        t._reindex()
    else:
        t.markers, t.origin, t.origin_dt = c.markers, c.origin, c.origin_dt
    t.dirty = True


# ------------------------------------------------------------------ following a source
def followed(rec, keys=None) -> list:
    """Tracks linked to an existing source (group, camera, GPS trace), among `keys` if given."""
    from ..core.timesync import source
    return [t for t in rec.tracks if getattr(t, "link", "") and (keys is None or t.link in keys)
            and source(rec, t.link)[1] is not None]


@contextmanager
def scoring_follows(rec, undo: dict | None = None, events: str = ""):
    """Around any change of the timing of the sources of `rec` (parameters, in memory): each track then
    follows the source it is linked to (ScoringTrack.link); a track that is not linked does not move.
    Nested: only the outermost one acts. undo: entry kept by saved() at the time of the change that is
    being undone. events: folder Events/ where the recording is saved (default: its own)."""
    from ..core.timesync import _positions
    from ..io.exp import events_dir, make_self_describing
    if getattr(rec, "_following", False):
        yield
        return
    tracks = followed(rec)
    before = {k: {id(p.file): p for p in _positions(rec, k)} for k in {t.link for t in tracks}}
    rec._following = True
    try:
        yield
    finally:
        rec._following = False
    maps = {}
    for k, old in before.items():
        files = [(old[id(q.file)].start, old[id(q.file)].end, q.start, q.end)
                 for q in _positions(rec, k) if id(q.file) in old]
        if files:
            maps[k] = TimeMap(files)
    todo = []                                      # to be resampled (more than one offset)
    for t in tracks:
        m = maps.get(t.link)
        if m is None:
            continue
        if m.offset is None:
            todo.append(t)
        else:
            remap(t, m)
    if not todo:
        return
    events = events or events_dir(rec)
    for t in todo:
        make_self_describing(rec, t, events)       # old tracks: their file in Events/
    kept = os.path.join(events, FOLDER, undo["folder"]) if undo and undo.get("folder") else ""
    same = [t for t in todo if kept and undo.get("after", {}).get(_key(t)) == _digest(t)
            and os.path.isfile(os.path.join(kept, _key(t)))]
    rest = [t for t in todo if t not in same]
    folder = backup(rest, events)
    for t in same:
        try:
            _restore(t, os.path.join(kept, _key(t)), rec.start)
        except (OSError, ValueError):              # copy damaged: inverse change
            remap(t, maps[t.link])
    for t in rest:
        remap(t, maps[t.link])
    rec._resampled = (folder, rest)


def saved(rec) -> dict | None:
    """To call after a change made in scoring_follows() and BEFORE the recording is opened again: what
    is needed to undo it exactly, or None if no track was resampled."""
    folder, tracks = getattr(rec, "_resampled", ("", []))
    rec._resampled = ("", [])
    return {"folder": folder, "after": {_key(t): _digest(t) for t in tracks}} if folder else None
