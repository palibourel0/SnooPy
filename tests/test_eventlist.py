"""Liste des événements (index trié / filtré), pistes actives (clavier), édition et
suppression annulables (Ctrl+Z)."""
from types import SimpleNamespace

import numpy as np
import pytest

from snoopy.scoring.eventlist import EventIndex, is_read_only, signature
from snoopy.scoring.tracks import EpochTrack, EventTrack, MarkerTrack, State


def _tracks():
    art = EventTrack("Artefacts", [State(1, "Ampli", "a"), State(2, "Plat", "z")])
    for k in range(10):
        art.add(10.0 * k, 10.0 * k + 2, 1 if k % 2 else 2)
    art.events[3].channel = "EEG1"
    art.events[5].comment = "bof"
    mk = MarkerTrack("Stims", [State(1, "Stim", "s")])
    mk.add(5.0, 1)
    mk.add(1.0, 1)
    hyp = EpochTrack("Hypno", [State(0, "ND", "0"), State(1, "Wake", "1"), State(2, "SWS", "2")])
    return hyp, art, mk


def test_index_select_and_sort():
    hyp, art, mk = _tracks()
    ix = EventIndex([hyp, art, mk])
    assert len(ix) == 12                                  # l'hypnogramme n'est pas listé
    assert ix.tracks == [art, mk]
    rows = ix.select(tracks=[mk])
    assert sorted(ix.start[rows]) == [1.0, 5.0]
    rows = ix.select(labels=["Plat"])
    assert len(rows) == 5 and all(ix.track(i) is art for i in rows)
    assert ix.label_set(tracks=[art]) == ["Ampli", "Plat"]
    # tri par début (défaut), décroissant, par durée, par état, par piste
    order = ix.order(ix.select(), "clock")
    assert list(ix.start[order]) == sorted(ix.start)
    order = ix.order(ix.select(), "start", descending=True)
    assert ix.start[order][0] == 90.0
    order = ix.order(ix.select(), "duration")
    assert ix.track(order[0]) is mk                       # marqueurs : durée nulle
    order = ix.order(ix.select(), "state")
    labs = list(ix.labels()[order])
    assert labs == sorted(labs, key=str.lower)
    order = ix.order(ix.select(), "channel", descending=True)
    assert ix.objs[order[0]].channel == "EEG1"
    order = ix.order(ix.select(), "track")
    assert ix.track(order[0]) is art and ix.track(order[-1]) is mk
    assert ix.find(art.events[5]) >= 0 and ix.find(object()) == -1


def test_index_large_is_fast():
    import time
    t = EventTrack("Artefacts", [State(c, f"S{c}") for c in range(1, 9)])
    rng = np.random.default_rng(0)
    st = np.sort(rng.uniform(0, 22 * 86400, 45000))
    from snoopy.scoring.tracks import Event
    t.events = [Event(float(a), float(a) + 4, int(c)) for a, c in zip(st, rng.integers(1, 9, len(st)))]
    t._reindex()
    t0 = time.perf_counter()
    ix = EventIndex([t])
    rows = ix.select(labels=["S3"])
    ix.order(rows, "state")
    ix.order(ix.select(), "duration", descending=True)
    assert time.perf_counter() - t0 < 2.0
    assert 0 < len(rows) < 45000


def test_signature_changes():
    _hyp, art, mk = _tracks()
    s0 = signature([art, mk])
    art.add(200, 201, 1)
    s1 = signature([art, mk])
    assert s1 != s0
    art.states[0].label = "Amplitude"
    assert signature([art, mk]) != s1


def test_is_read_only(tmp_path):
    t = EventTrack("x")
    t.path = str(tmp_path / "det.mat")
    assert is_read_only(t)
    t.path = str(tmp_path / "x.events.tsv")
    assert not is_read_only(t)


# --- contrôleur de scorage ------------------------------------------------------
@pytest.fixture
def sc():
    from snoopy.gui.context import AppContext
    from snoopy.gui.scoring import Scoring
    ctx = AppContext()
    sc = Scoring(ctx)
    hyp, art, mk = _tracks()
    ctx.rec = SimpleNamespace(tracks=[hyp, art, mk], duration=1000.0, start=None)
    ctx.recordingOpened.emit(ctx.rec)
    sc.counts = {"changed": 0, "tracks": 0}
    sc.changed.connect(lambda: sc.counts.__setitem__("changed", sc.counts["changed"] + 1))
    ctx.tracksChanged.connect(lambda: sc.counts.__setitem__("tracks", sc.counts["tracks"] + 1))
    return sc


def test_actives_single_notion(sc):
    hyp, art, mk = sc.tracks
    assert sc.active is hyp and sc.actives == [hyp]
    assert sc.set_track_active(art, True) == []           # touches a / z : pas de conflit
    assert sc.is_active(art) and sc.active is hyp         # la piste courante ne change pas
    assert sc.keyboard_tracks() == [hyp, art]
    assert sc.state_for_key("z") == (art, art.states[1])
    # conflit de touche : refusé, avec la liste des conflits
    other = MarkerTrack("Autre", [State(1, "X", "a")])
    sc.tracks.append(other)
    res = sc.set_track_active(other, True)
    assert res and res[0][0] == "a" and not sc.is_active(other)
    # choisir la piste (set_active) : elle prime, la piste en conflit est désactivée
    sc.set_active(other)
    assert sc.active is other and sc.is_active(other) and not sc.is_active(art) and sc.is_active(hyp)
    # désactiver la piste courante : une autre piste active devient courante
    assert sc.set_track_active(other, False) == []
    assert sc.active is hyp and sc.actives == [hyp]
    # la dernière piste active reste active
    assert sc.set_track_active(hyp, False) == [None]
    assert sc.is_active(hyp)


def test_items_at_searches_all_actives(sc):
    hyp, art, mk = sc.tracks
    assert sc.items_at(11.0, 0.1) == []                   # piste d'événements pas active
    sc.set_track_active(art, True)
    sc.set_track_active(mk, True)
    hits = sc.items_at(11.0, 0.1)
    assert [(t, e.start) for t, e in hits] == [(art, 10.0)]
    assert [t for t, _m in sc.items_at(5.02, 0.1)] == [mk]


def test_edit_item_and_undo(sc):
    _hyp, art, _mk = sc.tracks
    e = art.events[2]
    old = (e.start, e.end, e.code, e.comment)
    new = sc.edit_item(art, e, code=1, comment="revu", end=25.0)
    assert new is not e and (new.code, new.comment, new.end) == (1, "revu", 25.0)
    assert e.code == 2 and e.comment == ""                # l'ancien objet est intact
    assert art.dirty and sc.counts["changed"] == 1 and sc.counts["tracks"] == 1
    assert sc.edit_item(art, new, code=1) is None          # rien à changer
    # début après la fin : remis dans l'ordre, et la liste reste triée
    n2 = sc.edit_item(art, new, start=95.0)
    assert (n2.start, n2.end) == (25.0, 95.0)
    assert [x.start for x in art.events] == sorted(x.start for x in art.events)
    sc.undo()
    sc.undo()
    e2 = next(x for x in art.events if x.start == 20.0)
    assert (e2.start, e2.end, e2.code, e2.comment) == old
    # notify_tracks=False (menus du tracé, rapide) : pas de tracksChanged
    n = sc.counts["tracks"]
    sc.edit_item(art, e2, notify_tracks=False, comment="x")
    assert sc.counts["tracks"] == n


def test_edit_marker(sc):
    _hyp, _art, mk = sc.tracks
    m = mk.markers[0]
    sc.edit_item(mk, m, time=9.0)
    assert [x.time for x in mk.markers] == [5.0, 9.0]
    assert sc.edit_item(mk, mk.markers[0], channel="EEG1") is None    # pas de voie pour un marqueur


def test_remove_items_one_undo_step(sc):
    _hyp, art, mk = sc.tracks
    n_art, n_mk = len(art.events), len(mk.markers)
    pairs = [(art, art.events[0]), (art, art.events[4]), (mk, mk.markers[1])]
    depth = len(sc.undo_stack)
    assert sc.remove_items(pairs) == 3
    assert len(art.events) == n_art - 2 and len(mk.markers) == n_mk - 1
    assert len(sc.undo_stack) == depth + 1                # une seule étape pour les deux pistes
    assert art.dirty and mk.dirty
    sc.undo()
    assert len(art.events) == n_art and len(mk.markers) == n_mk
    assert [x.start for x in art.events] == sorted(x.start for x in art.events)


def test_ctrl_key_scores_whole_window(sc):
    """Ctrl+Maj + touche d'un état : toutes les époques de la fenêtre affichée, une étape d'annulation,
    la vue ne bouge pas ; Ctrl+Maj + touche d'une piste d'événements : rien."""
    hyp = sc.ctx.rec.tracks[0]
    if len(hyp.values) == 0:
        hyp.values = np.zeros(int(1000 / hyp.epoch * hyp.rate * hyp.epoch), dtype=np.int16)
    sc.set_active(hyp) if hasattr(sc, "set_active") else setattr(sc, "active", hyp)
    sc.auto_advance = True
    e = hyp.epoch
    sc.ctx.set_view(10 * e, 14 * e)
    assert sc.press("2", window=True)
    assert [hyp.value_at((k + 0.5) * e) for k in range(9, 15)] == [0, 2, 2, 2, 2, 0]
    assert (sc.ctx.t0, sc.ctx.t1) == (10 * e, 14 * e)               # la vue ne bouge pas
    sc.undo()
    assert all(hyp.value_at((k + 0.5) * e) == 0 for k in range(10, 14))
    assert not sc.press("a", window=True)                           # piste d'événements : ignoré


def test_delete_active_track_announces_valid_state(sc, monkeypatch):
    """Supprimer la piste active (gestionnaire des pistes) : quand le changement est annoncé, la
    piste active est déjà une piste restante (le panneau Scorage plantait en cherchant la piste
    retirée) ; annuler ne touche plus la piste retirée."""
    from PySide6.QtWidgets import QApplication, QMessageBox
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.Yes)
    hyp, art, mk = sc.tracks
    sc.ctx.rec.path = ""
    seen = []
    sc.ctx.tracksChanged.connect(lambda: seen.append(sc.active is None or sc.active in sc.tracks))
    sc.activeChanged.connect(lambda: seen.append(sc.active is None or sc.active in sc.tracks))
    sc._snapshot(hyp)
    sc._snapshot_many([hyp, art])
    assert sc.active is hyp
    sc.delete_track(hyp)
    assert hyp not in sc.tracks and sc.active in sc.tracks and seen and all(seen)
    assert sc.undo_stack == []                           # étapes qui touchaient la piste retirée : enlevées
    sc.undo()                                            # rien à annuler sur la piste retirée : pas d'erreur
    for t in list(sc.tracks):
        sc.delete_track(t)
    assert sc.tracks == [] and sc.active is None and all(seen)


def test_delete_hypnogram_with_hypnodensity(sc, monkeypatch):
    """Retirer un hypnogramme automatique qui a son hypnodensité : la case « Retirer aussi son
    hypnodensité » (plantage Windows 0xc0000374 : case temporaire détruite par Python) ; cochée,
    l'hypnodensité part avec ; décochée, elle reste."""
    import gc
    from PySide6.QtWidgets import QApplication, QMessageBox
    QApplication.instance() or QApplication([])
    hyp = sc.tracks[0]

    def pair():
        a = EpochTrack("Automatic hypnogram", hyp.states, epoch=5.0, rate=1.0)
        d = EpochTrack("Automatic hypnodensity", hyp.states, epoch=5.0, rate=1.0)
        d.density = np.zeros((10, 2), np.float32)
        sc.tracks.extend([a, d])
        return a, d
    for keep_checked in (True, False):
        a, d = pair()

        def fake_exec(box, keep=keep_checked):
            gc.collect()                                     # l'ancienne case temporaire disparaissait ici
            cb = box.checkBox()
            assert cb is not None and cb.isChecked() and "Automatic hypnodensity" in cb.text()
            cb.setChecked(keep)
            return QMessageBox.Yes
        monkeypatch.setattr(QMessageBox, "exec", fake_exec)
        sc.delete_track(a)
        assert a not in sc.tracks and ((d not in sc.tracks) if keep_checked else (d in sc.tracks))
