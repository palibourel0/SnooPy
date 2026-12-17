"""Diagram of the links: click two blocks to link / unlink them."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QPoint, Qt, Signal  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from test_sync_links import SIDE, TOP, _make  # noqa: E402

from snoopy.core import timesync as T  # noqa: E402
from snoopy.gui.linkmap import LinkDialog, LinkMap  # noqa: E402
from snoopy.gui.sync import SyncMarkers  # noqa: E402
from snoopy.io.exp import new_event_track  # noqa: E402


def _map(tmp_path):
    app = QApplication.instance() or QApplication([])
    rec = _make(tmp_path)
    for n in ("Ev", "Other"):
        new_event_track(rec, n, [])
    m = LinkMap()
    m.linkAsked.connect(lambda a, b, on: (T.set_link(rec, a, b, on), m.set_recording(rec)))
    m.tracksAsked.connect(lambda a, ts, on: ([T.set_link(rec, a, t, on) for t in ts], m.set_recording(rec)))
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


def test_several_tracks_at_once_and_escape(tmp_path):
    rec, m = _map(tmp_path)
    a, b = rec.tracks
    top = T.source(rec, TOP)[1]
    _click(m, a, b)
    assert a.link == b.link == "" and m.chosen == [a, b]
    QTest.keyClick(m, Qt.Key_Escape)
    assert m.chosen == [] and m.picked is None
    _click(m, a, top)
    _click(m, a, b, top)                                          # one is linked already: both linked
    assert a.link == b.link == TOP and m.chosen == []
    _click(m, a, b, top)                                          # all linked: unlinked
    assert a.link == b.link == ""
    _click(m, a, b, a)                                            # clicked again: no longer chosen
    assert m.chosen == [b]
    assert not m.grab().isNull()


def _dialog(tmp_path, n=6):
    """Window on a recording with n tracks, each call to tracks_fn recorded."""
    app = QApplication.instance() or QApplication([])
    rec = _make(tmp_path)
    for k in range(n):
        new_event_track(rec, f"Ev {k}", [])

    class Ctx(QObject):
        recordingOpened, recordingClosed, tracksChanged = Signal(object), Signal(), Signal()
    ctx = Ctx()
    ctx.rec, ctx.sync, calls = rec, SyncMarkers(ctx), []

    def tracks_fn(src, tracks, on):
        calls.append(len(tracks))
        for t in tracks:
            t.link = T.source_key(rec, src) if on else ""
        ctx.sync.changed.emit()
    d = LinkDialog(ctx, lambda a, b, on: T.set_link(rec, a, b, on), tracks_fn)
    d.show()
    app.processEvents()
    return rec, ctx, d, calls


def test_link_all_the_scoring(tmp_path):
    rec, _ctx, d, calls = _dialog(tmp_path)
    top, ephy = T.source(rec, TOP)[1], rec.groups[0]
    rec.tracks[0].link = SIDE
    d._ask_others = lambda src, others, free: None                # cancelled
    d.link_many(top)
    assert calls == []
    d._ask_others = lambda src, others, free: True                # the track that follows Side keeps it
    d.link_many(top)
    assert rec.tracks[0].link == SIDE and all(t.link == TOP for t in rec.tracks[1:])
    d.map.choose(rec.tracks[2:4])                                 # chosen tracks only, no question
    d._ask_others = None
    d.link_many(ephy)
    assert [t.link for t in rec.tracks] == [SIDE, TOP, "group:Ephy", "group:Ephy", TOP, TOP]
    d._fill_choose()
    assert any("Top" in a.text() and "(3)" in a.text() for a in d.b_choose.menu().actions())
    d.map.choose(rec.tracks)
    d.link_many(None)
    assert not any(t.link for t in rec.tracks)


def test_scoring_does_not_redraw_the_diagram(tmp_path):
    rec, ctx, d, _calls = _dialog(tmp_path)
    seen = []
    d.map.set_recording = lambda r: seen.append(r)
    ctx.tracksChanged.emit()
    assert seen == []                                             # epoch scored: same blocks, same links
    new_event_track(rec, "New", [])
    ctx.tracksChanged.emit()
    assert seen == [rec]
