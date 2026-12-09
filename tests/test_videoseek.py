"""Seek in a video whose index flags no keyframe (OpenDML AVI of some recorders: FFmpeg's
normal seek fails with "[Errno 1] Operation not permitted"; small AVI files with an idx1 index
are not affected, so the failure is simulated)."""
import numpy as np
import pytest

av = pytest.importorskip("av")

from snoopy.io.videoseek import seek_decode  # noqa: E402

FPS, N, GOP = 10, 120, 10


def _write_avi(path):
    with av.open(str(path), "w", format="avi") as c:
        s = c.add_stream("mpeg4", rate=FPS)
        s.width, s.height, s.pix_fmt = 64, 48, "yuv420p"
        s.codec_context.gop_size = GOP
        for i in range(N):
            img = np.full((48, 64, 3), i * 2 % 256, np.uint8)
            fr = av.VideoFrame.from_ndarray(img, format="rgb24")
            for pkt in s.encode(fr):
                c.mux(pkt)
        for pkt in s.encode():
            c.mux(pkt)


class _NoKeyIndex:
    """Container whose seek to a keyframe fails, as with an index that flags none."""

    def __init__(self, c):
        self.c = c

    def seek(self, ts, stream=None, backward=True, any_frame=False):
        if not any_frame:
            raise PermissionError(1, "Operation not permitted")
        return self.c.seek(ts, stream=stream, backward=backward, any_frame=True)

    def decode(self, s):
        return self.c.decode(s)


def _frame_at(c, s, local):
    fr = None
    for fr in seek_decode(c, s, local):
        if fr.time is None or fr.time >= local - 0.5 / FPS:
            break
    return fr


def test_seek_without_index_keyframes(tmp_path):
    p = tmp_path / "v.avi"
    _write_avi(p)
    with av.open(str(p)) as c0:
        c, s = _NoKeyIndex(c0), c0.streams.video[0]
        for local in (0.0, 3.0, 5.55, 11.0, 2.0):
            fr = _frame_at(c, s, local)
            assert fr is not None and abs(fr.time - local) <= 0.5 / FPS + 1e-6, (local, fr and fr.time)


def test_seek_normal_file(tmp_path):
    p = tmp_path / "normal.avi"
    _write_avi(p)
    with av.open(str(p)) as c:
        s = c.streams.video[0]
        for local in (0.0, 4.2, 9.0):
            fr = _frame_at(c, s, local)
            assert fr is not None and abs(fr.time - local) <= 0.5 / FPS + 1e-6
