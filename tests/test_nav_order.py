"""Vertical order of the navigator lines (drag a line's name up or down)."""
from snoopy.gui.navigator import arrange_blocks, moved_order


class Row:                                   # stands for an overview row (RowRenderer)
    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return self.name


def _keys(blocks):
    return [k for k, _x in blocks]


def test_default_order_without_saved_order():
    a, b = Row("A"), Row("B")
    blocks = [("hyp:H", 0), (a, 1), (b, 2), ("track:Ev", 3), ("files:G0", 4)]
    assert arrange_blocks(blocks, []) == blocks


def test_saved_order_and_overview_slots():
    a, b = Row("A"), Row("B")
    blocks = [("hyp:H", 0), (a, 1), (b, 2), ("track:Ev", 3), ("files:G0", 4)]
    order = ["files:G0", "nav", "track:Ev", "hyp:H", "nav"]
    assert _keys(arrange_blocks(blocks, order)) == ["files:G0", a, "track:Ev", "hyp:H", b]


def test_new_line_goes_after_its_default_predecessor():
    a = Row("A")
    blocks = [("hyp:H", 0), (a, 1), ("track:Ev", 2), ("track:New", 3), ("files:G0", 4)]
    order = ["track:Ev", "hyp:H", "nav", "files:G0"]          # "track:New" not saved yet
    assert _keys(arrange_blocks(blocks, order)) == ["track:Ev", "track:New", "hyp:H", a, "files:G0"]
    # a first line without predecessor goes on top; unknown saved keys are ignored
    blocks = [("hyp:New", 0), ("track:Ev", 1)]
    assert _keys(arrange_blocks(blocks, ["gone:X", "track:Ev"])) == ["hyp:New", "track:Ev"]


def test_more_overview_rows_than_slots():
    a, b = Row("A"), Row("B")
    blocks = [("hyp:H", 0), (a, 1), (b, 2), ("track:Ev", 3)]
    assert _keys(arrange_blocks(blocks, ["track:Ev", "hyp:H", "nav"])) == ["track:Ev", "hyp:H", a, b]


def test_moved_order_down_and_up():
    a, b = Row("A"), Row("B")
    keys = ["hyp:H", a, b, "track:Ev"]
    order, rows = moved_order(keys, 0, 4)                     # hypnogram to the bottom
    assert order == ["nav", "nav", "track:Ev", "hyp:H"] and rows == [a, b]
    order, rows = moved_order(keys, 2, 0)                     # B to the top: B now first overview row
    assert order == ["nav", "hyp:H", "nav", "track:Ev"] and rows == [b, a]
    order, rows = moved_order(keys, 3, 1)                     # events between hypnogram and A
    assert order == ["hyp:H", "track:Ev", "nav", "nav"]
    # applying the new order gives the moved arrangement
    order, rows = moved_order(keys, 2, 0)                     # navigator rebuilds its blocks from nav.rows
    blocks = [("hyp:H", 0)] + [(r, 1) for r in rows] + [("track:Ev", 3)]
    assert _keys(arrange_blocks(blocks, order)) == [b, "hyp:H", a, "track:Ev"]


def test_hidden_lines_keep_their_place():
    keys = ["hyp:H", "track:Ev", "files:G0"]                  # "track:Hidden" not shown now
    old = ["hyp:H", "track:Hidden", "track:Ev", "files:G0"]
    order, _rows = moved_order(keys, 2, 0, old)
    assert order == ["files:G0", "hyp:H", "track:Hidden", "track:Ev"]


def test_all_names_drawn_and_distinct():
    """A name wider than the column was not drawn at all; names cut at 10 characters looked the same."""
    from PySide6.QtGui import QFont, QImage, QPainter
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from snoopy.gui.context import AppContext
    from snoopy.gui.navigator import LABEL_W_MAX, LABEL_W_MIN, Navigator
    nav = Navigator(AppContext())
    f = QFont()
    f.setPixelSize(6)                        # off-screen without fonts: every character is a wide box
    nav.laxis.setStyle(tickFont=f)
    nav.resize(900, 300)
    nav.show()

    def drawn(names):
        nav.vb.setYRange(-len(names), 0)
        nav.laxis.setTicks([nav._fit_labels([(-i - 0.5, s) for i, s in enumerate(names)]), []])
        for _ in range(5):
            app.processEvents()
        p = QPainter(im := QImage(10, 10, QImage.Format_ARGB32))
        p.setFont(f)
        out = [t[2] for t in nav.laxis.generateDrawSpecs(p)[2]]
        p.end()
        del im
        return out
    names = ["🔒 MotionSensor Δ", "🔒 MotionSensor 2 Hz Δ 🔗", "🔒 MotionSensor 1 Hz Δ 🔗", "🔒 " + "long name " * 9 + "end"]
    got = drawn(names)
    assert len(set(got)) == 4 and nav.laxis.width() == LABEL_W_MAX
    assert got[3].endswith("end") and "…" in got[3]           # both ends kept
    assert drawn(["EEG"]) == ["EEG"] and nav.laxis.width() == LABEL_W_MIN
    nav.deleteLater()
