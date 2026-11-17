import numpy as np

from pysleep.core.spectral import tf_apply_scale, tf_reference, tf_scale


def test_scale_from_old_sessions():
    assert tf_scale({}) == "db"
    assert tf_scale({"db": False}) == "lin"
    assert tf_scale({"db": True, "scale": "white"}) == "white"
    assert tf_scale({"scale": "bogus", "db": True}) == "db"


def test_whitening_flattens_power_law():
    f = np.linspace(1, 40, 40)
    P = (1.0 / f ** 1.5)[:, None] * np.ones((1, 10))
    db = tf_apply_scale(P, f, "db")
    w = tf_apply_scale(P, f, "white", alpha=1.5)
    assert np.ptp(db[:, 0]) > 20                 # 1/f : >20 dB entre 1 et 40 Hz
    assert np.ptp(w[:, 0]) < 1e-6                # blanchi : plat


def test_zscore_uses_reference():
    f = np.array([1.0, 2.0, 4.0])
    ref = (f, np.array([0.0, -10.0, -20.0]), np.array([2.0, 2.0, 2.0]))
    P = 10 ** (np.array([[2.0], [-8.0], [-20.0]]) / 10)        # +2 dB, +2 dB, 0 dB
    z = tf_apply_scale(P, f, "zscore", ref=ref)
    assert np.allclose(z[:, 0], [1.0, 1.0, 0.0])


class _Chan:
    fs = 100.0

    def __init__(self, x):
        self.x, self.n_samples = x, len(x)

    def read(self, a, b):
        return self.x[a:b]


def test_reference_is_cached_and_whole_recording():
    rng = np.random.default_rng(0)
    ch = _Chan(rng.standard_normal(100 * 600))
    p = {"method": "stft", "fmin": 1.0, "fmax": 40.0, "win": 2.0}
    r1 = tf_reference(ch, p, n_cols=50)
    assert r1 is not None and len(r1[0]) == len(r1[1]) == len(r1[2])
    assert tf_reference(ch, dict(p, step=5.0), n_cols=50) is r1       # le pas d'affichage ne compte pas
