"""Couleurs des axes X, Y, Z : même code partout (RGB = XYZ : X rouge, Y vert, Z bleu)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from snoopy.gui.display import AXIS_COLORS, OVERLAY_COLORS, axis_of, overlay_colors  # noqa: E402

R, G, B = AXIS_COLORS["x"], AXIS_COLORS["y"], AXIS_COLORS["z"]


def test_axis_of_names():
    for n, a in [("AccX", "x"), ("AccY Onboard", "y"), ("Acc Z", "z"), ("acc_x", "x"), ("MagY cal", "y"),
                 ("GyrZ", "z"), ("Gyro X", "x"), ("X", "x"), ("AccX Onboard [HP 0.5]", "x"),
                 ("Accelerometer Z", "z"), ("Imu X", "x")]:
        assert axis_of(n) == a, n
    for n in ("eegfl", "emg", "Box", "Max", "Bank (roll)", "Hx", "TF eegfl",
              "|AccX Onboard [HP 0.5],AccY Onboard,AccZ Onboard|"):          # aucun axe, ou plusieurs
        assert axis_of(n) is None, n


def test_overlay_colors_follow_axes():
    assert overlay_colors(["AccX", "AccY", "AccZ"]) == [R, G, B]
    assert overlay_colors(["AccZ", "AccX", "AccY"]) == [B, R, G]           # l'axe, pas l'ordre
    mixed = overlay_colors(["AccZ", "eegfl", "AccX"])
    assert mixed[0] == B and mixed[2] == R and mixed[1] not in AXIS_COLORS.values()
    same = overlay_colors(["AccX", "MagX"])                                # même axe deux fois : palette
    assert not set(same) & set(AXIS_COLORS.values()) and same[0] != same[1]
    assert overlay_colors(["eeg1", "eeg2"]) == OVERLAY_COLORS[:2]          # sans axe : palette habituelle


def test_plugin_api_and_3d_views_share_colors():
    from snoopy.plugin import axis_colors
    assert axis_colors() == AXIS_COLORS
    src = open(os.path.join(os.path.dirname(__file__), "..", "snoopy", "plugins", "imu3d", "panel.py"),
               encoding="utf-8").read()
    assert "axis_colors" in src and "(1, .35, .35, 1)" not in src
