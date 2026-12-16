"""Diagram of the links: click two blocks to link / unlink them."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from test_sync_links import SIDE, TOP, _make  # noqa: E402

from snoopy.core import timesync as T  # noqa: E402
from snoopy.gui.linkmap import LinkMap  # noqa: E402
from snoopy.io.exp import new_event_track  # noqa: E402


def _map(tmp_path):
    app = QApplication.instance() or QApplication([])
    rec = _make(tmp_path)
    for n in ("Ev", "Other"):
        new_event_track(rec, n, [])
    m = LinkMap()
    m.linkAsked.connect(lambda a, b, on: (T.set_link(rec, a, b, on), m.set_recording(rec)))
    m.set_recording(rec)
    m.resize(900, m.sizeHint().height())
    m.show()
    app.processEvents()
    return rec, m


def _click(m, *items):
    for it in items:
        r = next(r for x, r in m.rects() if x is it)
        QTest.mouseClick(m, Qt.LeftButton, pos=QPoint(int(r.center().x()), int(r.center().y())))


def test_click_to_link_and_unlink(tmp_path):
    rec, m = _map(tmp_path)
    top, side, ev = T.source(rec, TOP)[1], T.source(rec, SIDE)[1], rec.tracks[0]
    assert len(m.edges()) == 1                                    # camera and the channels made from it
    _click(m, top, side)
    assert T.is_relative(side) and side.link == top.link and len(m.edges()) == 2
    _click(m, ev, side)                                           # either order
    assert ev.link == SIDE and m.linked(side, ev) and not m.linked(top, ev)
    col = m.colors()
    assert col[id(ev)] == col[id(top)] == col[id(side)] and id(rec.tracks[1]) not in col
    _click(m, side, ev)
    assert ev.link == ""
    _click(m, top, side)
    assert side.link == "" and m.picked is None


def test_two_tracks_are_not_linked_and_escape(tmp_path):
    rec, m = _map(tmp_path)
    a, b = rec.tracks
    _click(m, a, b)
    assert a.link == b.link == "" and m.picked is b
    QTest.keyClick(m, Qt.Key_Escape)
    assert m.picked is None
    assert not m.grab().isNull()
