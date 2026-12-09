"""Seek in a video / audio stream, robust to files whose index flags no keyframe.

Some recorders write AVI files (OpenDML, several GB) whose index marks NO entry as a
keyframe, although the stream has real keyframes (e.g. one per second). FFmpeg's normal seek
then fails at once (av_seek_frame returns -1, which PyAV reports as
"PermissionError: [Errno 1] Operation not permitted"). The file itself is fine: seeking to any
packet works, decoding just has to start at the next real keyframe.
"""
from __future__ import annotations

import itertools


def seek_decode(c, s, local: float, margin: float = 2.0):
    """Frame iterator of stream `s` (container `c`) positioned at or before `local` seconds
    (the caller skips frames up to `local`). Normal seek first; if the index has no keyframe,
    seek to any packet `margin` s before `local` and start at the first real keyframe; the
    margin grows (×4) until a keyframe at or before `local` is found."""
    ts = max(0, int(local / s.time_base))
    try:
        c.seek(ts, stream=s, backward=True, any_frame=False)
        return c.decode(s)
    except Exception:                         # noqa: BLE001 — index without keyframes
        pass
    if s.type != "video":                     # audio: every frame decodes on its own
        c.seek(ts, stream=s, backward=True, any_frame=True)
        return c.decode(s)
    m = margin
    while True:
        start = max(0.0, local - m)
        c.seek(int(start / s.time_base), stream=s, backward=True, any_frame=True)
        it = c.decode(s)
        key = None
        for fr in it:
            if fr.key_frame:
                key = fr
                break
            if fr.time is not None and fr.time > local + 60:      # no keyframe at all nearby
                break
        if key is not None and (key.time is None or key.time <= local or start <= 0):
            return itertools.chain([key], it)
        if start <= 0:
            return iter(()) if key is None else itertools.chain([key], it)
        m *= 4
