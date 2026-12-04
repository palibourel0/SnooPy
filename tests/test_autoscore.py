"""Scorage automatique : étiquettes, période apprise, modèle
(apprentissage, enregistrement / rechargement), sur des données synthétiques."""
import numpy as np
import pytest

pytest.importorskip("sklearn")

from snoopy.plugins.autoscore import job as J  # noqa: E402
from snoopy.scoring.tracks import EpochTrack, State  # noqa: E402

STATES = [State(0, "ND"), State(1, "AW"), State(2, "QW"), State(3, "SWS"), State(4, "PS")]


def _track(values, epoch=5.0, rate=0.2, origin=0.0):
    t = EpochTrack("Hypnogram", STATES, epoch=epoch, rate=rate, default=0)
    t.values = np.asarray(values, np.int16)
    t.origin = origin
    return t


def test_track_labels_per_second():
    t = _track([1, 3, 0, 4])                     # 4 époques de 5 s
    y = J.track_labels(t, 22, ["AW", "SWS", "PS"])
    assert list(y[:5]) == [0] * 5
    assert list(y[5:10]) == [1] * 5
    assert list(y[10:15]) == [-1] * 5            # ND : non scoré
    assert list(y[15:20]) == [2] * 5
    assert list(y[20:]) == [-1, -1]              # au-delà de la piste
    assert list(J.track_labels(t, 10, ["AW"])[5:10]) == [-1] * 5    # état non appris


def test_train_mask_modes():
    n = 24 * 3600
    y = np.zeros(n, np.int32)
    y[: 12 * 3600] = 1                           # 12 premières heures : sommeil
    m = J.train_mask(y, "phases", 2.0, sleep_idx=[1])
    assert m.sum() == 4 * 3600
    assert m[5 * 3600:7 * 3600].all() and m[17 * 3600:19 * 3600].all()
    assert J.train_mask(y, "first", 1.0).sum() == 3600
    y[:100] = -1
    assert J.train_mask(y, "all").sum() == n - 100


def test_model_fit_save_load(tmp_path):
    rng = np.random.default_rng(0)
    names = [f"f{i}" for i in range(4)] + ["dev_move_1s", "dev_emg_1s"]
    y = np.repeat([0, 1, 2, 3], 300)
    X = rng.normal(size=(len(y), len(names))) * 0.3
    X[:, 0] += y                                  # descripteur informatif
    X[:, 4:] = 0
    rules = dict(J.DEFAULT_RULES, n_trees=30)
    m = J.Model(["AW", "QW", "SWS", "PS"], [(s.code, s.label, s.key, s.color) for s in STATES], 0, rules,
                names, has_acc=True).fit([X], [y])
    pred, conf = m.predict(X)
    assert (pred == y).mean() > 0.9
    p = tmp_path / ("m" + J.MODEL_EXT)
    m.save(str(p))
    m2 = J.Model.load(str(p))
    assert m2.classes == m.classes and np.array_equal(m2.predict(X)[0], pred)
    vals = J.result_arrays(m2, pred)
    assert set(np.unique(vals)) <= {1, 2, 3, 4}
    p2, c2, post = m2.predict(X, full=True)
    assert post.shape == (len(X), 4) and np.allclose(post.sum(1), 1, atol=1e-5)
    assert np.array_equal(p2, pred) and np.allclose(post[np.arange(len(X)), p2], c2)


def test_auto_path_same_folder(tmp_path):
    p = tmp_path / "a" / ".exp"
    p.parent.mkdir()
    assert J.auto_path(str(p)) == str(tmp_path / "a" / "a_autoscored.exp")
    q = tmp_path / "a" / "Rat1.exp"
    (tmp_path / "a" / "Rat1_autoscored.exp").write_text("x")
    assert J.auto_path(str(q)).endswith("Rat1_autoscored_2.exp")


def test_scoring_metrics():
    y = np.array([0, 0, 0, 1, 1, 2, 2, 2, 2, -1])
    p = np.array([0, 0, 1, 1, 1, 2, 2, 0, 2, 2])
    m = J.scoring_metrics(y, p, ["AW", "QW", "SWS"])
    assert m["n"] == 9
    assert m["confusion"] == [[2, 1, 0], [0, 2, 0], [1, 0, 3]]
    assert abs(m["confusion_pct"][0][0] - 200 / 3) < 1e-9
    assert abs(m["accuracy"] - 7 / 9) < 1e-12
    pc = m["per_class"]["AW"]
    assert abs(pc["precision"] - 2 / 3) < 1e-12 and abs(pc["recall"] - 2 / 3) < 1e-12
    assert abs(pc["specificity"] - 5 / 6) < 1e-12
    assert pc["episodes_ref"] == 1 and pc["episodes_test"] == 2
    assert -1 <= m["kappa"] <= 1 and 0 < m["balanced_accuracy"] <= 1


def test_density_name():
    assert J.density_name(J.TRACK_NAME) == "Automatic hypnodensity"
    assert J.density_name("My scoring") == "My scoring (hypnodensity)"


def test_density_roundtrip(tmp_path):
    """Hypnodensité rattachée à une piste d'époques : écriture, relecture, cases moyennées."""
    from datetime import datetime
    from snoopy.scoring.tracks import load_epoch_manifest
    t0 = datetime(2026, 1, 1, 0, 0, 0).astimezone()
    t = EpochTrack("Automatic hypnogram", STATES, epoch=1.0, rate=1.0, default=0)
    ev = tmp_path / "Events"
    t.add_file_for_span(str(ev / "x.H"), t0, t0, t0.replace(minute=1))         # 60 s
    t.path = str(ev / "x.epochs.tsv")
    P = np.zeros((70, 4), np.float32)
    P[:, 2] = 1.0
    P[30:, 2], P[30:, 0] = 0.25, 0.75
    t.set_density(P, [1, 2, 3, 4])
    t.values[:] = 3
    t.save()
    assert (ev / "x_density.bin").is_file()
    r = load_epoch_manifest(str(ev / "x.epochs.tsv"), t0)
    assert r.density_codes == [1, 2, 3, 4] and r.density.shape == (60, 4)
    assert np.allclose(r.density[:30, 2], 1) and np.allclose(r.density[30:, 0], 0.75)
    bins = r.density_bins(0, 60, 2)
    assert len(bins) == 2 and np.allclose(bins[0][2], [0, 0, 1, 0]) and np.allclose(bins[1][2], [0.75, 0, 0.25, 0])


def test_inactivity_normalisation():
    """Normalisation sur les phases d'inactivité : repérées sur le mouvement (mélange de deux
    gaussiennes), indépendantes de la part d'éveil actif ; modèles anciens = tout l'enregistrement."""
    from snoopy.plugins.autoscore import scorer as A
    rng = np.random.default_rng(0)
    n = 6 * 3600
    active = np.zeros(n, bool)
    for s in range(0, n, 3600):
        active[s:s + 1200] = True                  # 1/3 du temps en mouvement, par blocs de 20 min
    names = ["eeg_1.5Hz", "move", "emg_rms", "theta_delta", "aper_slope", "emg_twitch",
             "eeg_2.5Hz", "eeg_7.5Hz", "eeg_12.5Hz"]
    F = rng.normal(size=(n, len(names)))
    F[:, 1] += np.where(active, 3.0, 0.0)          # mouvement
    F[:, 0] += np.where(active, 0.0, 2.0)          # delta élevé au repos
    m = A.inactive_mask(F, names)
    assert m is not None and abs(m.mean() - 2 / 3) < 0.05 and not m[active].mean() > 0.05
    Xi = A.finish_features(F, names, norm="inactive")[0]
    Xa = A.finish_features(F, names, norm="all")[0]
    assert abs(np.median(Xi[~active, 0])) < 0.1     # référence = le repos
    assert abs(np.median(Xa[~active, 0])) > 0.2     # tout l'enregistrement : décalé par l'éveil
    assert J.norm_of({}) == "all" and J.norm_of(J.DEFAULT_RULES) == "inactive"


def test_quiet_wake_from_activity_track():
    """3 états appris (QW fusionné avec AW), puis l'éveil séparé par la piste d'activité :
    ici seconde par seconde (défaut : époque de 5 s, ≥ 1 s de mouvement) (mouvement -> AW, sinon QW) ; normalisation sur les
    secondes inactives de la piste."""
    from snoopy.plugins.autoscore import scorer as A
    rng = np.random.default_rng(1)
    seq = [0, 1, 0, 2, 2, 3, 1, 0, 2, 3] * 6                            # blocs de 60 s
    y = np.repeat(seq, 60)
    names = ["eeg", "emg_rms"]
    X = rng.normal(size=(len(y), 2)) * 0.3
    X[:, 0] += np.select([y <= 1, y == 2, y == 3], [0.0, 3.0, 1.5])     # EEG : éveil / SWS / PS
    X[:, 1] += np.where(y == 3, -2.0, 0.0)
    active_s = np.where(y == 0, 1.0, 0.0)                               # mouvement : AW seulement
    blip = (y == 1) & (np.arange(len(y)) % 60 == 30)
    active_s[blip] = 0.5                                                # mouvement bref dans du QW
    ref = {"active_s": active_s, "offset": 0.0, "inactive": active_s == 0}
    st = [(s.code, s.label, s.key, s.color) for s in STATES]
    rules = dict(J.DEFAULT_RULES, n_trees=30, qw="activity", qw_epoch_s=1.0, qw_active_s=0.1)   # règle à la seconde
    m = J.Model(["AW", "QW", "SWS", "PS"], st, 0, rules, names, has_acc=False).fit([X], [y])
    assert 1 not in m.scorer.rf.classes_                                # QW non appris
    pred, conf, post = m.predict(X, full=True, ref=ref)
    assert (pred == y).mean() > 0.95
    assert np.all(pred[blip] == 0) and np.all(pred[np.roll(blip, 1)] == 1)   # à la seconde : AW sur ce mouvement seulement
    assert np.allclose(post.sum(1), 1, atol=1e-5) and np.allclose(post[np.arange(len(y)), pred], conf)
    with pytest.raises(ValueError):
        m.predict(X)                                                    # piste d'activité nécessaire
    # règle par époque : 1 s de mouvement dans l'époque -> toute l'époque d'éveil en AW
    path = np.zeros(15, int)
    act = np.zeros(15)
    act[7] = 1.0                                                        # époque [5, 10) active
    p2, _ = A.split_wake_activity(path, np.tile([1.0, 0, 0, 0], (15, 1)), act, 0, 1, 5.0, 1.0, 0.0)
    assert list(p2) == [1] * 5 + [0] * 5 + [1] * 5
    p3, _ = A.split_wake_activity(path, np.tile([1.0, 0, 0, 0], (15, 1)), act, 0, 1, 5.0, 1.0, 2.0)
    assert list(p3[2:7]) == [1] * 5 and list(p3[7:12]) == [0] * 5          # grille décalée (minuit) : [7, 12) active
    # normalisation sur les secondes inactives de la piste
    F = rng.normal(size=(3600, 9))
    nm = ["eeg_1.5Hz", "move", "emg_rms", "theta_delta", "aper_slope", "emg_twitch", "eeg_2.5Hz", "eeg_7.5Hz",
          "eeg_12.5Hz"]
    ina = np.ones(3600, bool)
    ina[:1200] = False
    F[:1200, 0] += 5.0
    Z = A.finish_features(F, nm, norm="activity", ref=ina)[0]
    assert abs(np.median(Z[1200:, 0])) < 0.1
    with pytest.raises(ValueError):
        J.Model(["AW", "SWS", "PS"], st, 0, rules, names, has_acc=False).fit([X], [np.minimum(y, 2)])
    assert J.qw_of({}) == "learnt" and not J.needs_activity(J.DEFAULT_RULES)
    assert J.needs_activity({"norm": "activity"}) and J.needs_activity({"qw": "activity"})
