"""Réglages d'image du panneau vidéo : recadrage (zoom), luminosité, contraste."""
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

av = pytest.importorskip("av")


def test_crop_rect_clamped():
    from pysleep.gui.panels.video import crop_rect
    assert crop_rect({"zoom": 1.0}) == (0.0, 0.0, 1.0, 1.0)
    x0, y0, s, _ = crop_rect({"zoom": 4.0, "cx": 0.0, "cy": 1.0})       # centre ramené dans l'image
    assert s == 0.25 and x0 == 0.0 and y0 == 0.75
    assert crop_rect({"zoom": 100})[2] == pytest.approx(1 / 8)            # zoom borné


def test_lut():
    from pysleep.gui.panels.video import _lut
    assert _lut({"brightness": 0, "contrast": 100}) is None
    lut = _lut({"brightness": 50, "contrast": 100})
    assert lut[100] == 164
    lut = _lut({"brightness": 0, "contrast": 200})
    assert lut[128] == 128 and lut[64] == 0 and lut[192] == 255


def test_render_zoom_and_brightness():
    from PySide6.QtGui import QGuiApplication
    from pysleep.gui.panels.video import render_frame
    QGuiApplication.instance() or QGuiApplication([])
    a = np.zeros((100, 200, 3), np.uint8)
    a[:, 100:] = 200                                      # moitié droite claire
    fr = av.VideoFrame.from_ndarray(a, format="rgb24")
    img = render_frame(fr, 200, 100, {"zoom": 1.0, "brightness": 0, "contrast": 100})
    assert (img.width(), img.height()) == (200, 100)
    img = render_frame(fr, 200, 100, {"zoom": 2.0, "cx": 0.75, "cy": 0.5, "brightness": 0, "contrast": 100})
    assert img.width() == 200 and img.pixelColor(5, 50).red() == 200       # que la moitié claire
    img = render_frame(fr, 200, 100, {"zoom": 1.0, "brightness": 100, "contrast": 100})
    assert img.pixelColor(5, 50).red() == 128                               # noir éclairci
