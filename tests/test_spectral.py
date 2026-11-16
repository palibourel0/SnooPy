"""Moteur spectral commun : calibration (DSP unilatérale), pic d'un sinus,
cohérence temps-fréquence / power spectrum, lecture par blocs."""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pysleep.core.spectral import FULL_TF_DEFAULT, full_tf, psd_channel, tf_channel, tf_core  # noqa: E402

FS = 200.0
CASES = [("multitaper", {}), ("stft", {}), ("welch", {}), ("wavelet", {"wavelet": "morlet"}),
         ("wavelet", {"wavelet": "paul"}), ("wavelet", {"wavelet": "dog", "order": 6}), ("superlet", {})]


class _Ch:
    """Voie minimale (lecture à la demande dans un tableau)."""

    def __init__(self, x, fs):
        self.x, self.fs, self.n_samples = x, fs, len(x)
        self.reads = 0

    def read(self, a, b, step=1):
        self.reads += 1
        return self.x[max(0, a):b:step]


def _p(method, **kw):
    return dict(FULL_TF_DEFAULT, method=method, fmin=2.0, fmax=40.0, **kw)


@pytest.mark.parametrize("method,extra", CASES)
def test_white_noise_density(method, extra):
    rng = np.random.default_rng(1)
    x = rng.standard_normal(int(300 * FS))
    cent = np.arange(int(20 * FS), len(x) - int(20 * FS), int(2 * FS))
    f, S = tf_core(x, FS, cent, _p(method, **extra))
    lvl = np.nanmean(S[(f > 5) & (f < 35)])
    tol = 0.2 if method == "superlet" else 0.06          # superlets : moyenne géométrique (biais connu)
    assert abs(lvl / (2 / FS) - 1) < tol, (method, extra, lvl)


@pytest.mark.parametrize("method,extra", [c for c in CASES if c[1].get("wavelet") not in ("paul", "dog")])
def test_sine_peak(method, extra):
    t = np.arange(int(120 * FS)) / FS
    x = np.sin(2 * np.pi * 12 * t)
    cent = np.arange(int(20 * FS), len(x) - int(20 * FS), int(2 * FS))
    f, S = tf_core(x, FS, cent, _p(method, **extra))
    assert abs(f[np.argmax(np.nanmean(S, axis=1))] - 12) < 0.6


def test_gaps_are_nan_and_blocks():
    rng = np.random.default_rng(2)
    x = rng.standard_normal(int(4000 * FS))
    x[int(1000 * FS):int(1100 * FS)] = np.nan
    ch = _Ch(x, FS)
    r = full_tf(ch, _p("multitaper", step=4.0))
    t, S = r["t"], r["S"]
    gap = (t > 1005) & (t < 1095)
    assert np.isnan(S[:, gap]).all() and np.isfinite(S[:, ~((t > 995) & (t < 1105))]).all()
    assert ch.reads >= 2                                  # lu par blocs, jamais en entier


def test_psd_matches_tf_average():
    rng = np.random.default_rng(3)
    x = rng.standard_normal(int(600 * FS)) + np.sin(2 * np.pi * 7 * np.arange(int(600 * FS)) / FS)
    ch = _Ch(x, FS)
    for method in ("multitaper", "welch", "wavelet"):
        p = _p(method, win=4.0)
        f, psd = psd_channel(ch, 0, len(x), p)
        assert abs(f[np.argmax(psd)] - 7) < 0.6
        sel = (f > 15) & (f < 35)
        assert abs(np.mean(psd[sel]) / (2 / FS) - 1) < 0.15, method


def test_sparse_columns_read_only_segments():
    x = np.random.default_rng(4).standard_normal(int(20000 * FS))
    ch = _Ch(x, FS)
    cent = np.arange(int(100 * FS), len(x) - int(100 * FS), int(200 * FS))     # 1 colonne / 200 s
    f, S = tf_channel(ch, cent, _p("multitaper", win=2.0))
    assert S.shape[1] == len(cent) and np.isfinite(S).all()
