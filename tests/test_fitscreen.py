"""No window larger than the screen; the button row stays visible."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QPushButton, QVBoxLayout  # noqa: E402

from snoopy.gui.fitscreen import fit  # noqa: E402

AREA = QRect(0, 0, 1366, 728)


def _dialog(n, height):
    app = QApplication.instance() or QApplication([])
    d = QDialog()
    lay = QVBoxLayout(d)
    for i in range(n):
        lay.addWidget(QPushButton(str(i)))
    row, d.go = QHBoxLayout(), QPushButton("Compute")
    row.addWidget(d.go)
    lay.addLayout(row)
    d.resize(500, height)
    d.show()
    app.processEvents()
    fit(d, AREA)
    app.processEvents()
    return d


def test_contents_too_tall_scroll_and_buttons_stay():
    d = _dialog(60, 1600)
    assert AREA.contains(d.frameGeometry()) and d.property("fit_scrolled")
    assert d.go.window() is d and d.rect().contains(d.go.geometry())


def test_reducible_window_is_only_resized():
    d = _dialog(3, 1600)
    assert AREA.contains(d.frameGeometry()) and not d.property("fit_scrolled")


def test_small_window_untouched():
    d = _dialog(3, 300)
    assert d.height() == 300
