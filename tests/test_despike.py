import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pysleep.core.derived import despike, process_label  # noqa: E402


def _sig():
    fs = 256.0
    t = np.arange(int(fs * 20)) / fs
    x = 50e-6 * np.sin(2 * np.pi * 2 * t)                 # onde lente de 50 µV : à garder
    return fs, x


def test_despike_removes_short_peaks_only():
    fs, x = _sig()
    y = x.copy()
    y[1000:1002] += 400e-6                                 # pic positif bref (8 ms)
    y[3000] -= 300e-6                                      # pic négatif d'un échantillon
    y[4000:4040] += 400e-6                                 # créneau de 156 ms : trop long, gardé
    out = despike(y, fs, 100e-6, 10, 0)
    assert np.abs(out[990:1012] - x[990:1012]).max() < 20e-6
    assert abs(out[3000] - x[3000]) < 20e-6
    assert np.allclose(out[4000:4040], y[4000:4040])       # durée > 10 ms : intact
    assert np.allclose(out[:900], x[:900])                 # signal sain inchangé


def test_despike_polarity_and_label():
    fs, x = _sig()
    y = x.copy()
    y[1000] += 400e-6
    y[3000] -= 400e-6
    pos = despike(y, fs, 100e-6, 10, 1)
    assert abs(pos[1000] - x[1000]) < 20e-6 and pos[3000] == y[3000]
    neg = despike(y, fs, 100e-6, 10, -1)
    assert neg[1000] == y[1000] and abs(neg[3000] - x[3000]) < 20e-6
    assert process_label("despike", {"amp": 1e-4, "width": 10, "sign": 0}) == "Peaks ±100µ ≤10ms"
