"""Fusion de pistes de même type et de même définition."""
import numpy as np

from pysleep.scoring.merge import can_merge, merge_into
from pysleep.scoring.tracks import EpochTrack, Event, EventTrack, Marker, MarkerTrack, State

ST = [State(0, "ND"), State(1, "AW", "1"), State(2, "SWS", "2")]


def _hyp(name, vals, origin=0.0):
    h = EpochTrack(name, [State(s.code, s.label, s.key) for s in ST], epoch=30.0, rate=1 / 30)
    h.values = np.array(vals, dtype="int16")
    h.origin = origin
    return h


def test_can_merge_rules():
    a, b = _hyp("A", [0]), _hyp("B", [0])
    assert can_merge(a, b) == ""
    c = _hyp("C", [0])
    c.states.append(State(3, "REM"))
    assert "définitions différentes" in can_merge(a, c) and "3 REM" in can_merge(a, c)
    d = EpochTrack("D", list(ST), epoch=4.0, rate=1.0)
    assert "époques différentes" in can_merge(a, d)
    assert can_merge(a, EventTrack("E", list(ST))) == "types différents"
    b.states[1].key, b.states[1].color = "x", "#123456"          # touche / couleur : sans importance
    assert can_merge(a, b) == ""


def test_merge_hypnograms_first_wins():
    a = _hyp("A", [1, 1, 0, 0, 2, 0])
    b = _hyp("B", [0, 2, 2, 2, 0, 0, 1], origin=0.0)               # plus long : déborde de dest
    dest = _hyp("A + B", [0] * 6)
    st = merge_into(dest, [a, b])
    assert dest.values.tolist() == [1, 1, 2, 2, 2, 0]
    assert st == {"items": 5, "conflicts": 1, "duplicates": 0}        # époque 2 : A=AW, B=SWS -> A gardé


def test_merge_with_offset_origin():
    a = _hyp("A", [1, 1], origin=60.0)                                # commence 2 époques plus tard
    dest = _hyp("D", [0] * 5)
    merge_into(dest, [a])
    assert dest.values.tolist() == [0, 0, 1, 1, 0]


def test_merge_events_and_markers_dedupe():
    a, b = EventTrack("A", list(ST)), EventTrack("B", list(ST))
    a.events = [Event(10, 20, 1, "x"), Event(50, 55, 2)]
    b.events = [Event(10, 20, 1, "autre commentaire"), Event(30, 31, 2, "", "eeg1")]
    d = EventTrack("A + B", list(ST))
    st = merge_into(d, [a, b])
    assert [(e.start, e.code) for e in d.events] == [(10, 1), (30, 2), (50, 2)]
    assert st["duplicates"] == 1 and d.events[1].channel == "eeg1" and d.events[0].comment == "x"
    ma, mb = MarkerTrack("A", list(ST)), MarkerTrack("B", list(ST))
    ma.markers, mb.markers = [Marker(5, 1)], [Marker(5, 1), Marker(7, 2)]
    md = MarkerTrack("M", list(ST))
    st = merge_into(md, [ma, mb])
    assert [m.time for m in md.markers] == [5, 7] and st["duplicates"] == 1
