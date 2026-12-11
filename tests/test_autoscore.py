"""Scorage automatique : étiquettes, période apprise, modèle
(apprentissage, enregistrement / rechargement), sur des données synthétiques."""
import numpy as np
import pytest
from types import SimpleNamespace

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
    with pytest.raises(ValueError):                  # plages obligatoires : plus de jour déduit du sommeil
        J.train_mask(y, "times", 2.0)
    with pytest.raises(ValueError):
        J.train_mask(y, "phases", 2.0)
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
    rules = dict(J.DEFAULT_RULES, n_trees=30, qw="learnt")       # sans piste d'activité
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
    # copie du dernier modèle appris (cache) : écrite sans fichier temporaire restant, relue
    last = tmp_path / "cache" / J.LAST_MODEL
    assert J.last_model_time(str(last)) is None
    J.save_last_model(m, str(last))
    assert J.last_model_time(str(last)) and not (tmp_path / "cache" / (J.LAST_MODEL + ".tmp")).exists()
    assert np.array_equal(J.Model.load(str(last)).predict(X)[0], pred)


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


def test_features_shared_pipeline(tmp_path):
    """Descripteurs du modèle : chaîne commune, nommés par rôle (EEG1, EMG1…) : deux enregistrements
    aux noms de voies et fréquences EMG différents donnent les mêmes colonnes ; ancien modèle refusé."""
    import pickle
    from snoopy.plugins.autoscore import scorer as A

    class Ch:
        def __init__(self, name, x, fs):
            self.name, self.x, self.fs, self.n_samples, self.unit = name, np.asarray(x, np.float32), float(fs), len(x), ""

        def read(self, a, b):
            return self.x[a:b]

    class Rec:
        duration = 300.0
    rng = np.random.default_rng(0)
    out = []
    for fe, fm, nm in ((128.0, 1000.0, "EEG L"), (256.0, 512.0, "frontal")):
        e = [Ch(nm, rng.normal(size=int(300 * fe)), fe), Ch("b", rng.normal(size=int(300 * fe)), fe)]
        emg = Ch("emg", rng.normal(size=int(300 * fm)), fm)
        out.append(A.features(Rec(), (e, emg, None, None), norm="all"))
    (X1, n1), (X2, n2) = out
    assert n1 == n2 and X1.shape == X2.shape == (300, len(n1)) and np.isfinite(X1).all()
    assert "EEG1 peak freq" in n1 and "EMG1 640-1000Hz" in n1 and not any("theta" in n for n in n1)
    assert any(n.startswith("ctx±30s EMG1 rms") for n in n1) and "EMG1 rms rel" in n1
    assert J.norm_of({}) == "inactive" and "emg_hp" not in J.DEFAULT_RULES and "win" not in J.DEFAULT_RULES
    assert "EEG coherence" not in n1 and not any(n.startswith("coh ") for n in n1)
    for v in (1, 2):                                   # 2 : EMG / mouvement sur tout l'enregistrement
        p = tmp_path / (f"old{v}" + J.MODEL_EXT)
        with open(p, "wb") as fh:
            pickle.dump({"version": v, "model": None}, fh)
        with pytest.raises(ValueError, match="anciennes mesures"):
            J.Model.load(str(p))


def test_quiet_wake_from_activity_track():
    """3 états appris (QW fusionné avec AW), puis l'éveil séparé par la piste d'activité :
    ici seconde par seconde (défaut : époque de 5 s, ≥ 1 s de mouvement) (mouvement -> AW, sinon QW)."""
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
    active_s[blip] = 1.0                                                # 1 s de mouvement dans du QW -> AW
    half = np.roll(blip, 3)
    active_s[half] = 0.5                                                # ½ s de mouvement -> reste QW
    ref = {"active_s": active_s, "offset": 0.0, "inactive": active_s == 0}
    st = [(s.code, s.label, s.key, s.color) for s in STATES]
    rules = dict(J.DEFAULT_RULES, n_trees=30, qw="activity")   # règle à la seconde
    m = J.Model(["AW", "QW", "SWS", "PS"], st, 0, rules, names, has_acc=False).fit([X], [y])
    assert 1 not in m.scorer.rf.classes_                                # QW non appris
    pred, conf, post = m.predict(X, full=True, ref=ref)
    assert (pred == y).mean() > 0.95
    assert np.all(pred[blip] == 0) and np.all(pred[np.roll(blip, 1)] == 1)   # à la seconde : AW sur ce mouvement seulement
    assert np.all(pred[half] == 1)                                      # seconde pas entièrement en mouvement : QW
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
    # sans éveil calme parmi les états : plus d'erreur, repli sans séparation (2026-12-10)
    mm = J.Model(["AW", "SWS", "PS"], st, 0, dict(rules), names, has_acc=False).fit([X], [np.minimum(y, 2)])
    assert J.qw_of(mm.rules) == "learnt"
    assert J.qw_of({}) == "learnt" and not J.needs_activity({"qw": "learnt"})
    assert J.qw_of(J.DEFAULT_RULES) == "split" and J.needs_activity(J.DEFAULT_RULES)
    assert J.needs_activity({"norm": "activity"}) and J.needs_activity({"qw": "activity"})


def test_split_wake_keeps_learnt_ps():
    """Défaut « split » : 4 états appris (PS appris à part du QW), puis seules les secondes prédites AW ou QW
    sont séparées par la piste d'activité ; PS et SWS ne bougent pas."""
    rng = np.random.default_rng(2)
    seq = [0, 1, 0, 2, 2, 3, 1, 0, 2, 3] * 6
    y = np.repeat(seq, 60)
    X = rng.normal(size=(len(y), 2)) * 0.3
    X[:, 0] += np.select([y == 0, y == 1, y == 2, y == 3], [0.0, 1.0, 3.0, 1.5])
    X[:, 1] += np.where(y == 3, -2.0, 0.0)
    active_s = np.where(y == 0, 1.0, 0.0)
    active_s[(y == 1) & (np.arange(len(y)) % 60 == 30)] = 1.0          # mouvement dans du QW manuel -> AW
    ref = {"active_s": active_s, "offset": 0.0, "inactive": active_s == 0}
    st = [(s.code, s.label, s.key, s.color) for s in STATES]
    rules = dict(J.DEFAULT_RULES, n_trees=30)
    assert rules["qw"] == "split"
    m = J.Model(["AW", "QW", "SWS", "PS"], st, 0, rules, ["eeg", "emg"], has_acc=False).fit([X], [y])
    assert 1 in m.scorer.rf.classes_                                    # QW appris (contrairement à « activity »)
    pred, conf, post = m.predict(X, full=True, ref=ref)
    raw = m.scorer.predict(X, smooth=True)[0]
    sleep = (raw == 2) | (raw == 3)
    assert np.array_equal(pred[sleep], raw[sleep])                     # SWS / PS : inchangés
    wake = ~sleep
    assert np.array_equal(pred[wake], np.where(active_s[wake] >= 1, 0, 1))  # éveil : selon le mouvement
    assert np.allclose(post.sum(1), 1, atol=1e-5)
    with pytest.raises(ValueError):
        m.predict(X)                                                    # piste d'activité nécessaire


def test_to_epochs_for_comparison():
    """Comparaison à un scorage par époques de 5 s : l'hypnogramme à la seconde est ramené aux époques ;
    éveil compté comme un seul état pour la majorité, puis AW si au moins 1 s d'AW dans l'époque."""
    cl = ["AW", "QW", "SWS", "PS"]
    y = np.array([1, 1, 0, 1, 1,      # éveil, 1 s d'AW -> AW
                  1, 1, 1, 2, 2,      # éveil majoritaire, aucun AW -> QW
                  2, 2, 2, 0, 1,      # SWS majoritaire
                  3, 3, -1, -1, 2])   # PS
    e = J.to_epochs(y, cl, 5.0)
    assert list(e[::5]) == [0, 1, 2, 3] and len(e) == len(y) and np.all(e[:5] == 0)
    assert np.array_equal(J.to_epochs(y, cl, 1.0), y)
    assert list(J.to_epochs(y, cl, 5.0, offset_s=2.0)[:2]) == [1, 1]            # bords décalés : [0, 2) seul
    from types import SimpleNamespace
    assert J.track_grid(SimpleNamespace(rate=0.2, origin=7.0)) == (5.0, 2.0)
    assert J.track_grid(SimpleNamespace(epoch=5.0, rate=1.0, origin=7.0)) == (5.0, 2.0)   # scoré par 5 s, stocké à 1 s


def test_activity_source_compute_or_track():
    """Mouvement : calculé (défaut, résolu dans le fil de calcul) ou lu dans la piste nommée."""
    rules = dict(J.DEFAULT_RULES)
    assert rules["activity_source"] == "compute"
    assert J.reference(None, rules, 100) == {"compute": 100}             # rien n'est lu ni calculé ici
    ev = [(10.0, 20.0)]
    r = J.reference_from_events(ev, rules, 100)
    assert r["active_s"][15] == 1.0 and r["active_s"][50] == 0.0
    assert J.resolve_reference(r, "x", rules) is r and J.resolve_reference(None, "x", rules) is None
    assert J.reference(None, dict(rules, qw="learnt"), 100) is None       # sans usage du mouvement
    with pytest.raises(ValueError):
        J.reference(SimpleNamespace(tracks=[]), dict(rules, activity_source="track"), 100)


# ---------------------------------------------------------------- outil en lot (tools/autoscore_batch.py)
def _demo_exp(folder, seed, dur=900, fs=128, ep=5):
    """Enregistrement synthétique : EEG, EMG, accéléromètre + piste « Hypnogram » (AW / QW / SWS / PS)."""
    import os
    from datetime import datetime, timedelta, timezone
    from snoopy.io.exp import format_tstart, load_exp, new_epoch_track, save_exp, write_exp_v2
    rng = np.random.default_rng(seed)
    lab = np.tile(np.repeat(np.arange(4), 9), dur // ep // 36 + 1)[:dur // ep]        # épisodes de 45 s
    st = np.repeat(np.repeat(lab, ep), fs)
    t = np.arange(dur * fs) / fs
    eeg = rng.normal(0, 20, len(t)) + np.where(st == 2, 80, 0) * np.sin(2 * np.pi * 2 * t) \
        + np.where(st == 3, 50, 0) * np.sin(2 * np.pi * 7 * t)
    emg = rng.normal(0, 1, len(t)) * np.choose(st, [30, 15, 8, 2])
    move = (st == 0) * rng.normal(0, 0.15, len(t))
    acc = [rng.normal(0, 0.005, len(t)) + move + z for z in (0, 0, 1)]
    os.makedirs(folder, exist_ok=True)
    np.c_[eeg, emg, *acc].astype("<f4").tofile(os.path.join(folder, "d.bin"))
    exp = os.path.join(folder, os.path.basename(folder) + ".exp")
    t0 = datetime(2026, 3, 1, 8, 0, tzinfo=timezone(timedelta(hours=1)))
    write_exp_v2(exp, [{"Name": "Ephy", "SamplingRate": fs, "AcquisitionType": "float32", "NbChan": 5,
                        "Files": [{"FileName": "d.bin", "TStart": format_tstart(t0), "Duration": dur * 1000}],
                        "Channels": [{"Name": n, "Unit": u} for n, u in
                                     (("EEG1", "uV"), ("EMG", "uV"), ("AccX", "g"), ("AccY", "g"), ("AccZ", "g"))]}])
    rec = load_exp(exp)
    tr = new_epoch_track(rec, "Hypnogram", STATES, epoch=ep, rate=1.0 / ep, default=0, per_file=False)
    tr.values[:len(lab)] = lab + 1
    tr.dirty = True
    save_exp(rec, exp, save_tracks=True)
    return exp


def test_batch_tool_train_and_score(tmp_path):
    """Apprentissage puis scorage en lot : modèle .psmodel, nouveau .exp dans un autre dossier (données
    intactes), .csv seconde par seconde, cache des descripteurs réutilisé."""
    import importlib.util
    import os
    spec = importlib.util.spec_from_file_location(
        "autoscore_batch", os.path.join(os.path.dirname(__file__), "..", "tools", "autoscore_batch.py"))
    B = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(B)
    from snoopy.io.exp import load_exp
    data = tmp_path / "data"
    exps = [_demo_exp(str(data / f"rat{k}"), k) for k in (1, 2, 3)]
    before = {p: os.path.getmtime(p) for p in exps}
    model = str(tmp_path / "m.psmodel")
    cache = str(tmp_path / "cache")
    (tmp_path / "list.txt").write_text(f"# animaux appris\n{exps[0]}\n{data / 'rat2'}\n", encoding="utf-8")
    B.main(["train", model, "@" + str(tmp_path / "list.txt"), "--period", "first", "--hours", "0.1",
            "--cache", cache])
    m = J.Model.load(model)
    assert m.classes == ["AW", "QW", "SWS", "PS"] and m.has_acc and m.info["n_files"] == 2
    n_cache = len(os.listdir(cache))
    with pytest.raises(SystemExit):                      # jamais d'écrasement sans --overwrite
        B.main(["train", model, str(data / "rat1")])
    # un seul éveil (--qw wake) : QW compté comme AW, pas de QW dans le modèle
    mw = str(tmp_path / "mw.psmodel")
    B.main(["train", mw, exps[0], exps[1], "--period", "all", "--qw", "wake", "--cache", cache])
    w = J.Model.load(mw)
    assert w.classes == ["AW", "SWS", "PS"] and J.qw_of(w.rules) == "wake"
    # éveil calme non appris, séparation par défaut : repli sans séparation (au lieu d'échouer)
    mf = str(tmp_path / "mf.psmodel")
    B.main(["train", mf, exps[0], exps[1], "--period", "all", "--states", "AW,SWS,PS", "--cache", cache])
    assert J.qw_of(J.Model.load(mf).rules) == "learnt"
    # plages horaires (défaut du lot) : à l'heure de l'enregistrement ; plage illisible refusée
    m2 = str(tmp_path / "m2.psmodel")
    with pytest.raises(SystemExit):
        B.main(["train", m2, str(data / "rat1"), "--times", "12:00", "--cache", cache])
    with pytest.raises(SystemExit):                      # plus de phase claire déduite du sommeil
        B.main(["train", m2, str(data / "rat1"), "--period", "phases", "--cache", cache])
    st = load_exp(exps[0]).start
    t0 = f"{st.hour:02d}:{st.minute:02d}"
    t1 = f"{(st.hour + 1) % 24:02d}:{st.minute:02d}"
    B.main(["train", m2, exps[0], exps[1], "--times", f"{t0}-{t1}", "--cache", cache])
    assert J.Model.load(m2).info["n_files"] == 2
    out = tmp_path / "results"
    B.main(["score", model, exps[2], "--out-dir", str(out), "--copy-track", "Hypnogram", "--csv", "--cache", cache])
    res = out / "rat3" / "rat3_autoscored.exp"
    rec = load_exp(str(res))
    names = [t.name for t in J.epoch_tracks(rec)]
    assert {"Automatic hypnogram", "Automatic hypnodensity", "Hypnogram (manual copy)"} <= set(names)
    auto = next(t for t in J.epoch_tracks(rec) if t.name == "Automatic hypnogram")
    man = next(t for t in J.epoch_tracks(rec) if t.name == "Hypnogram (manual copy)")
    classes = ["AW", "QW", "SWS", "PS"]
    ya, ym = J.track_labels(auto, 900, classes), J.track_labels(man, 900, classes)
    assert np.mean(ya == ym) > 0.9
    rows = (out / "rat3" / "rat3_autoscored_Automatic_hypnogram.csv").read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("second,clock,state,probability,p_AW") and len(rows) == 901
    assert {p: os.path.getmtime(p) for p in exps} == before          # données d'origine intactes
    B.main(["score", model, exps[2], "--out-dir", str(out), "--cache", cache])
    assert (out / "rat3" / "rat3_autoscored_2.exp").is_file()        # deuxième résultat : nouveau nom
    assert len(os.listdir(cache)) == n_cache + 2                     # rat3 : descripteurs + mouvement, une fois


def test_train_mask_time_slots():
    """Plages horaires choisies (toute espèce), à l'heure de l'enregistrement, chaque jour,
    quel que soit le sommeil ; une plage peut passer minuit."""
    n = 48 * 3600 + 1800
    y = np.zeros(n, np.int32)
    start = 10 * 3600                               # enregistrement commencé à 10:00
    tw = ([(J.parse_clock("12:00"), J.parse_clock("14:00")), (J.parse_clock("00:00"), J.parse_clock("02:00"))], start)
    m = J.train_mask(y, "times", times=tw)
    assert m.sum() == 2 * 4 * 3600                 # 2 jours x (2 h + 2 h)
    for d in (0, 24):
        assert m[(d + 2) * 3600:(d + 4) * 3600].all() and m[(d + 14) * 3600:(d + 16) * 3600].all()
    # plage à cheval sur minuit + plage déjà commencée au début de l'enregistrement (09:00-11:00)
    m2 = J.train_mask(y[:24 * 3600], "times", times=([(J.parse_clock("23:00"), J.parse_clock("1:00")),
                                                     (J.parse_clock("9:00"), J.parse_clock("11:00"))], start))
    assert m2[13 * 3600:15 * 3600].all() and m2[:3600].all() and m2[23 * 3600:].all()
    assert m2.sum() == 2 * 3600 + 3600 + 3600       # 23-01 ; 10-11 au début ; 09-10 le lendemain
    # seules les secondes scorées
    y2 = y.copy()
    y2[2 * 3600:3 * 3600] = -1
    assert J.train_mask(y2, "times", times=tw).sum() == 2 * 4 * 3600 - 3600
    assert J.parse_times(" 12:00-14:00; 0:00-2:00 ,") == [("12:00", "14:00"), ("0:00", "2:00")]
    for bad in ("", "12:00", "12:00-12:00", "25:00-26:00", "a-b"):
        with pytest.raises(ValueError):
            J.parse_times(bad)

    class R:
        start = None
    with pytest.raises(ValueError):
        J.times_for(R(), [("12:00", "14:00")])
    assert J.parse_clock("19") == 19 * 3600
    with pytest.raises(ValueError):
        J.parse_clock("25:00")


def test_single_wake_state_and_other_names():
    """Un seul éveil scoré, ou d'autres noms (Wake / NREM / REM) : l'apprentissage et la prédiction
    marchent avec la séparation AW / QW par défaut (repli : pas de séparation)."""
    rng = np.random.default_rng(0)
    X = rng.standard_normal((600, 5))
    y = rng.integers(0, 3, 600)
    for cls in (["Wake", "NREM", "REM"], ["W", "SWS", "PS"], ["Éveil", "SL", "SP"]):
        for q in ("split", "activity"):
            m = J.Model(cls, [], 0, {**J.DEFAULT_RULES, "qw": q}, [f"f{i}" for i in range(5)], has_acc=True).fit([X], [y])
            assert J.qw_of(m.rules) == "learnt"
            path, conf = m.predict(X, ref=None)
            assert len(path) == 600 and set(np.unique(path)) <= {0, 1, 2}
    # mode « wake » : QW retiré des états appris, ses secondes comptées comme AW
    classes, al = J.merge_wake(["AW", "QW", "SWS", "PS"])
    assert classes == ["AW", "SWS", "PS"] and al == {"QW": "AW"}
    assert J.merge_wake(["Wake", "NREM"]) == (["Wake", "NREM"], {})
    t = EpochTrack("H", [State(1, "AW"), State(2, "QW"), State(3, "SWS")], epoch=1.0, rate=1.0)
    t.values = np.array([1, 2, 3], np.int16)
    assert list(J.track_labels(t, 3, classes, al)) == [0, 0, 1]
    assert list(J.track_labels(t, 3, classes)) == [0, -1, 1]


def test_train_mask_days():
    """Jours appris (N-ième jour calendaire de l'enregistrement, jour 1 = date du début) ; une
    plage horaire compte pour le jour où elle commence."""
    assert J.parse_days("") is None and J.parse_days("tous") is None and J.parse_days("All") is None
    assert J.parse_days(" 2 ") == [2] and J.parse_days("1, 3-4; 3") == [1, 3, 4]
    assert J.format_days([1, 2, 3, 5]) == "1-3, 5" and J.format_days(None) == ""
    for bad in ("0", "a", "3-1", "1-2-3", "-2"):
        with pytest.raises(ValueError):
            J.parse_days(bad)
    start = 18 * 3600                               # enregistrement commencé à 18:00, 3 jours calendaires
    n = 54 * 3600                                   # jusqu'au jour 3 à 24:00
    y = np.zeros(n, np.int32)
    tw = ([(J.parse_clock("12:00"), J.parse_clock("14:00")), (J.parse_clock("22:00"), J.parse_clock("02:00"))], start)
    m = J.train_mask(y, "times", times=tw, days=[2])
    # jour 2 = de 6 h à 30 h après le début : 12:00-14:00 (18-20 h après le début) et 22:00-02:00 (28-32 h)
    assert m.sum() == 2 * 3600 + 4 * 3600
    assert m[(24 - 6) * 3600:(26 - 6) * 3600].all() and m[(28) * 3600:(32) * 3600].all()
    assert not m[:6 * 3600].any()                   # 22:00 du jour 1 : non appris
    m1 = J.train_mask(y, "times", times=tw, days=[1])
    assert m1.sum() == 4 * 3600                     # jour 1 : seulement 22:00-02:00 (12-14 h avant le début)
    assert (J.train_mask(y, "times", times=tw) == (m1 | m | J.train_mask(y, "times", times=tw, days=[3]))).all()
    # « tout » et « N premières heures » d'un jour : jour calendaire de chaque seconde
    ma = J.train_mask(y, "all", days=[2], start=start)
    assert ma.sum() == 24 * 3600 and ma[6 * 3600:30 * 3600].all()
    mf = J.train_mask(y, "first", 2.0, days=[3], start=start)
    assert mf.sum() == 2 * 3600 and mf[30 * 3600:32 * 3600].all()
    with pytest.raises(ValueError):                 # jours sans heure de début
        J.train_mask(y, "all", days=[2])
