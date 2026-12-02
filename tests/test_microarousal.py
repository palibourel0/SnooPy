"""Détection des micro-éveils : états par pas, domaine de recherche, segments, détection
complète sur des mesures synthétiques, écriture des événements."""
import numpy as np
import pytest

pytest.importorskip("sklearn")

from pysleep.plugins.microarousal import detect as M  # noqa: E402
from pysleep.scoring.tracks import EpochTrack, EventTrack, State  # noqa: E402

SL, WK = 3, 1                                   # codes SWS, AW


def test_frame_states_quarter_seconds():
    t = EpochTrack("H", [State(0, "ND"), State(1, "AW"), State(3, "SWS")], epoch=5.0, rate=0.2)
    t.values = np.array([1, 3], np.int16)
    c = M.frame_states(t, 44)                   # 11 s en pas de 0,25 s
    assert list(c[:20]) == [1] * 20 and list(c[20:40]) == [3] * 20 and list(c[40:]) == [0] * 4


def test_search_domain_includes_short_wake_bouts():
    step = M.STEP
    codes = np.array([SL] * 40 + [WK] * 20 + [SL] * 40 + [WK] * 200 + [SL] * 40)   # éveils de 5 s et 50 s
    dom = M.search_domain(codes, [SL], [WK], max_s=15.0, step=step)
    assert dom[40:60].all()                       # bref éveil entouré de sommeil : candidat
    assert not dom[100:300].any()                 # long éveil : exclu
    ctx = M.context_states(codes, dom, [SL])
    assert (ctx[40:60] == SL).all()


def test_segments_rules():
    n = 200
    dom = np.ones(n, bool)
    wake = ~dom
    p = np.zeros(n)
    p[20:22] = 1                                   # 0,5 s : trop court
    p[50:54] = 1
    p[55:59] = 1                                   # deux segments séparés de 0,25 s -> fusion (2,25 s)
    p[100:180] = 1                                 # 20 s : trop long
    seg = M.segments(p, dom, wake, M.STEP, min_s=1.0, max_s=15.0, merge_s=0.5)
    assert seg == [(50, 59)]
    wake2 = np.zeros(n, bool)
    wake2[60:70] = True                            # collé à un épisode d'éveil : rejeté
    dom2 = ~wake2
    assert M.segments(p, dom2, wake2, M.STEP, 1.0, 15.0, 0.5) == []


def test_detect_synthetic():
    rng = np.random.default_rng(1)
    step = M.STEP
    n = int(2 * 3600 / step)
    codes = np.full(n, SL)
    codes[: n // 2] = WK                           # 1 h d'éveil puis 1 h de SWS
    F = rng.normal(size=(n, 3)) * 0.2
    F[codes == WK, 0] += 2.0                       # « EEG rapide » élevé en éveil
    F[codes == WK, 2] += 2.0                       # mouvement élevé en éveil actif
    starts = np.arange(n // 2 + 400, n - 400, 400)
    for s in starts:                               # MA de 2 s dans le SWS : EEG d'éveil seul
        F[s:s + 8, 0] += 2.0
    ev, info = M.detect(F, ["eeg_gamma", "eeg_delta", "move"], codes, [SL], [WK], [WK], step=step,
                        n_trees=40, micro=True)
    ma = [e for e in ev if e[2] == M.MA]
    found = sum(any(a < (s + 8) * step + 0.5 and b > s * step - 0.5 for a, b, *_ in ma) for s in starts)
    assert found >= 0.9 * len(starts)
    assert len(ma) <= 1.2 * len(starts)
    assert all(not e[4] for e in ma)               # pas de mouvement : MA purement cortical


def test_add_events():
    t = EventTrack(M.TRACK_NAME, [State(*s) for s in M.TYPES])
    M.add_events(t, [(10.0, 12.0, M.MA, 0.9, True), (3.0, 4.0, M.MICRO, 0.8, True)])
    assert [e.start for e in t.events] == [3.0, 10.0] and "with movement" in t.events[1].comment
    assert t.dirty


def test_sleep_before():
    rng = np.random.default_rng(2)
    step = M.STEP
    n = int(2 * 3600 / step)
    codes = np.full(n, SL)
    codes[: n // 2] = WK
    F = rng.normal(size=(n, 2)) * 0.2
    F[codes == WK, 0] += 2.0
    pairs = np.arange(n // 2 + 800, n - 800, 800)
    for s in pairs:                                # deux micro-éveils de 2 s séparés de 4 s
        F[s:s + 8, 0] += 2.0
        F[s + 24:s + 32, 0] += 2.0
    kw = dict(step=step, n_trees=40, micro=False)
    ev0, _ = M.detect(F, ["eeg_gamma", "eeg_delta"], codes, [SL], [WK], [WK], **kw)
    ev10, _ = M.detect(F, ["eeg_gamma", "eeg_delta"], codes, [SL], [WK], [WK], sleep_before_s=10.0, **kw)
    def close_pairs(ev):
        return sum(1 for e1, e2 in zip(ev, ev[1:]) if e2[0] - e1[1] < 10.0)
    assert close_pairs(ev0) > 0                    # sans exigence : des micro-éveils à 4 s d'intervalle
    assert close_pairs(ev10) == 0                  # 10 s de sommeil stable exigées : le second est écarté
    assert len(ev10) >= 0.75 * len(pairs)          # le premier de chaque paire est gardé


def test_micro_movements_independent():
    """Un mouvement pendant un micro-éveil donne aussi un micromouvement (détection indépendante),
    avec sa propre durée minimale."""
    rng = np.random.default_rng(3)
    step = M.STEP
    n = int(2 * 3600 / step)
    codes = np.full(n, SL)
    codes[: n // 2] = WK
    F = rng.normal(size=(n, 2)) * 0.2
    F[codes == WK, :] += 2.0                       # éveil : EEG rapide et mouvement élevés
    starts = np.arange(n // 2 + 800, n - 800, 800)
    for s in starts:
        F[s:s + 16, 0] += 2.0                      # micro-éveil cortical de 4 s
        F[s + 4:s + 12, 1] += 2.0                  # mouvement de 2 s pendant ce micro-éveil
    names = ["eeg_gamma", "move"]
    ev, _ = M.detect(F, names, codes, [SL], [WK], [WK], step=step, n_trees=40, micro=True, micro_min_s=0.5)
    ma = [e for e in ev if e[2] == M.MA]
    mm = [e for e in ev if e[2] == M.MICRO]
    assert len(ma) >= 0.75 * len(starts) and len(mm) >= 0.75 * len(starts)
    overlap = sum(any(a < e[1] and b > e[0] for a, b, *_ in ma) for e in mm)
    assert overlap >= 0.75 * len(mm)               # micromouvements PENDANT les micro-éveils
    ev2, _ = M.detect(F, names, codes, [SL], [WK], [WK], step=step, n_trees=40, micro=True, micro_min_s=3.0)
    assert sum(e[2] == M.MICRO for e in ev2) < 0.25 * len(starts)    # mouvements de 2 s < 3 s : écartés
