"""Édition des hypnogrammes : réassigner / fusionner des états, boucher les trous, épisodes
proches réunis, épisodes courts retirés."""
import numpy as np

from snoopy.scoring import hypnoedit as H

ND, AW, QW, SWS, PS = 0, 1, 2, 3, 4


def test_reassign_merge_states():
    v = np.array([AW, QW, SWS, QW, PS])
    assert list(H.reassign(v, {QW: AW})) == [AW, AW, SWS, AW, PS]            # QW fusionné dans AW
    assert list(H.reassign(v, {AW: 5, QW: 5})) == [5, 5, SWS, 5, PS]         # éveil = nouvel état
    assert list(v) == [AW, QW, SWS, QW, PS]                                  # tableau d'origine intact


def test_fill_gaps_modes():
    v = np.array([SWS, SWS, ND, ND, SWS, AW, ND, ND, ND, PS])
    assert list(H.replace_short(v, ND, 2, "same")) == [SWS] * 5 + [AW, ND, ND, ND, PS]
    assert list(H.replace_short(v, ND, None, "same")) == [SWS] * 5 + [AW, ND, ND, ND, PS]   # côtés différents
    assert list(H.replace_short(v, ND, None, "previous"))[6:9] == [AW] * 3
    assert list(H.replace_short(v, ND, None, "next"))[6:9] == [PS] * 3
    assert list(H.replace_short(v, ND, None, "split"))[6:9] == [AW, AW, PS]
    assert list(H.replace_short(v, ND, 2, "previous"))[6:9] == [ND] * 3       # trop long : laissé
    edge = np.array([ND, ND, SWS, SWS])
    assert list(H.replace_short(edge, ND, None, "same")) == [ND, ND, SWS, SWS]
    assert list(H.replace_short(edge, ND, None, "previous")) == [SWS] * 4


def test_short_episodes_and_protect():
    v = np.array([SWS, SWS, AW, SWS, SWS, ND, PS, PS])
    assert list(H.replace_short(v, AW, 1, "same")) == [SWS] * 5 + [ND, PS, PS]
    w = np.array([ND, PS, SWS, SWS])
    assert list(H.replace_short(w, PS, 1, "previous", protect=(ND,))) == [ND, SWS, SWS, SWS]


def test_merge_close_episodes():
    v = np.array([PS, PS, AW, PS, PS, SWS, SWS, SWS, PS, ND, PS])
    assert list(H.merge_close(v, PS, 1)) == [PS] * 5 + [SWS] * 3 + [PS] * 3               # ND (1 valeur) comblé
    m = H.merge_close(v, PS, 1, never_cross=(ND,))
    assert list(m) == [PS] * 5 + [SWS, SWS, SWS, PS, ND, PS]                 # pas à travers le non scoré
    m = H.merge_close(v, PS, 3, never_cross=(ND,))
    assert list(m[:9]) == [PS] * 9
    m = H.merge_close(v, PS, 3, cross=(AW,), never_cross=(ND,))
    assert list(m[:9]) == [PS] * 5 + [SWS] * 3 + [PS]                        # seul AW peut être absorbé
    assert H.changed(v, m) == 1 and H.episode_stats(m, PS) == (3, 7 / 3)


def test_dialog_new_track_and_in_place(tmp_path, monkeypatch):
    """Fenêtre : fusion QW -> AW dans une NOUVELLE piste (l'originale intacte), puis trous
    bouchés sur la piste elle-même, annulable (Ctrl+Z)."""
    import os
    import sys
    from datetime import datetime
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, os.path.dirname(__file__))
    from PySide6.QtWidgets import QApplication, QMenu
    QApplication.instance() or QApplication([])
    from test_tracks import _make_rec
    from snoopy.gui.context import AppContext
    from snoopy.gui.hypnoedit import HypnoEditDialog, fill_edit_menu
    from snoopy.gui.mainwindow import build_lanes
    from snoopy.scoring.tracks import State
    ctx = AppContext()
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 10)], dur_s=100)
    ctx.open(rec, build_lanes(rec))
    sc = ctx.scoring
    st = [State(0, "ND"), State(1, "AW"), State(2, "QW"), State(3, "SWS")]
    t = sc.new_track("Epoch", "Manual", st, 5.0, 0.2)
    n = len(t.values)
    t.values[:] = np.resize(np.array([1, 2, 0, 3, 3], np.int16), n)
    orig = t.values.copy()
    m = QMenu()
    fill_edit_menu(m, sc)
    assert len(m.actions()) == 4
    d = HypnoEditDialog(sc, None, "reassign")
    d.track.setCurrentIndex(d.tracks.index(t))
    qw = next(cb for c, cb in d.map_boxes if c == 2)
    qw.setCurrentIndex(qw.findData(1))
    assert "époque" in d.preview.text() or "epoch" in d.preview.text()
    d.apply()
    new = next(x for x in sc.tracks if x.name == "Manual (edited)")
    assert np.array_equal(t.values, orig) and 2 not in set(new.values[:n].tolist())
    d.track.setCurrentIndex(d.tracks.index(t))
    d.tabs.setCurrentIndex(1)                              # trous : ND entre QW et SWS -> état d'avant
    d.gap_mode.setCurrentIndex(d.gap_mode.findData("previous"))
    d.r_same.setChecked(True)
    d.apply()
    assert 0 not in set(t.values[:n].tolist())
    sc.undo()
    assert np.array_equal(t.values, orig)
    d.close()
