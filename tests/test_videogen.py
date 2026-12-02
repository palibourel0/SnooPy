import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pysleep.scoring.tracks import EpochTrack, EventTrack, State  # noqa: E402
from pysleep.plugins.videogen.render import Bout, bouts_from_epochs, bouts_from_events  # noqa: E402


def _ep():
    t = EpochTrack("H", [State(0, "ND"), State(1, "AW"), State(2, "SWS"), State(3, "PS")], epoch=1, rate=1)
    t.values = np.array([0, 2, 2, 2, 1, 3, 3, 2, 2, 2, 2, 2, 2, 0], np.int16)
    return t


def test_bouts_from_epochs():
    b = bouts_from_epochs(_ep(), [2], 0, 14)
    assert [(x.start, x.end, x.label) for x in b] == [(1, 4, "SWS"), (7, 13, "SWS")]
    assert [(x.start, x.end) for x in bouts_from_epochs(_ep(), [2], 0, 14, min_dur=4)] == [(7, 13)]
    merged = bouts_from_epochs(_ep(), [2, 3], 0, 14)            # états choisis contigus : un seul morceau
    assert [(x.start, x.end, x.label) for x in merged] == [(1, 4, "SWS"), (5, 13, "PS-SWS")]
    assert [(x.start, x.end) for x in bouts_from_epochs(_ep(), [2], 2, 10)] == [(2, 4), (7, 10)]


def test_curve_points_stable_while_scrolling():
    """Défilement : les paquets min/max sont calés sur une grille fixe -> mêmes valeurs
    d'une image à l'autre (pas de scintillement), et le tracé couvre toute la fenêtre."""
    from pysleep.plugins.videogen.render import curve_points
    rng = np.random.default_rng(0)
    fs, y = 128.0, rng.standard_normal(128 * 120).astype(np.float32)
    seen = {}
    for i in range(30):                                   # 30 images à 30 i/s
        t = 40 + i / 30
        xs, v = curve_points(0.0, fs, y, t - 19.2, t + 19.2, 1000)
        assert xs[0] <= 0.01 and xs[-1] >= 0.99           # toute la largeur
        centers = np.round(xs[0::2] * 38.4 + (t - 19.2), 6)
        for c, a, b in zip(centers[1:-1], v[0::2][1:-1], v[1::2][1:-1]):
            assert seen.setdefault(c, (a, b)) == (a, b)


def test_bouts_from_events_and_padding():
    t = EventTrack("E", [State(1, "Spindle")])
    t.add(1.0, 2.0, 1)
    t.add(5.0, 5.2, 1)
    assert [(x.start, x.end) for x in bouts_from_events(t, [1], 0, 10, min_dur=0.5)] == [(1.0, 2.0)]
    assert Bout(1.0, 2.0).padded(2, 1, 2.5) == (0.0, 2.5)
