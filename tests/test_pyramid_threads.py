"""Same overview computed by two threads (recording opened again during a computation)."""
import threading

import numpy as np
from test_timesync import _make

from snoopy.core import pyramid as P


def test_two_builds_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "cache_root", lambda: str(tmp_path / "cache"))
    rec = _make(tmp_path)
    pyr = [P.Pyramid(rec.groups[0]) for _ in range(4)]
    go, errors = threading.Barrier(4), []

    def run(p):
        go.wait()
        try:
            assert p.build()
        except Exception as e:      # noqa: BLE001
            errors.append(e)
    th = [threading.Thread(target=run, args=(p,)) for p in pyr]
    [t.start() for t in th]
    [t.join() for t in th]
    assert not errors and all(p.ready for p in pyr)
    assert np.array_equal(pyr[0].levels[0], pyr[3].levels[0], equal_nan=True)
