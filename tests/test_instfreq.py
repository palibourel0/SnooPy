"""Fréquence instantanée : dérivée de la phase de Hilbert d'un signal filtré."""
import numpy as np

from pysleep.core.derived import instantaneous_frequency, process_label


def test_pure_sine_and_chirp():
    fs = 200.0
    t = np.arange(0, 20, 1 / fs)
    f = instantaneous_frequency(np.sin(2 * np.pi * 7.0 * t), fs, win=0.5)
    mid = f[int(2 * fs):int(18 * fs)]                    # loin des bords (effet de Hilbert)
    assert abs(np.median(mid) - 7.0) < 0.05 and mid.std() < 0.1
    # fréquence qui monte de 4 à 10 Hz : la fréquence instantanée suit
    f0, f1 = 4.0, 10.0
    ph = 2 * np.pi * (f0 * t + (f1 - f0) / (2 * t[-1]) * t ** 2)
    fi = instantaneous_frequency(np.sin(ph), fs, win=0.25)
    for tt in (5.0, 10.0, 15.0):
        expect = f0 + (f1 - f0) * tt / t[-1]
        assert abs(fi[int(tt * fs)] - expect) < 0.2
    assert process_label("instfreq", {"win": 0.5}) == "f inst 0.5s"


def test_bounds():
    fs = 100.0
    x = np.random.default_rng(0).normal(size=2000)
    f = instantaneous_frequency(x, fs)
    assert f.min() >= 0 and f.max() <= fs / 2
