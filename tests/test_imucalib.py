"""Calibration accéléromètre / magnétomètre (ellipsoïde) et gyroscope (offset)."""
import numpy as np
import pytest

from snoopy.plugins.imucalib import calib as C
from snoopy.core.derived import DerivedFactory


def _sphere(n, rng):
    u = rng.normal(size=(n, 3))
    return u / np.linalg.norm(u, axis=1, keepdims=True)


def _distort(U, rng, norm=1.0):
    """Capteur imparfait : gains, défauts d'axes (matrice), offset, bruit."""
    D = np.array([[1.10, 0.04, -0.02], [0.03, 0.92, 0.05], [-0.01, 0.02, 1.05]])
    off = np.array([0.08, -0.12, 0.05]) * norm
    return (norm * U) @ D.T + off + rng.normal(scale=0.005 * norm, size=U.shape), D, off


def test_full_ellipsoid_recovers_sphere():
    rng = np.random.default_rng(1)
    raw, _D, off = _distort(_sphere(3000, rng), rng)
    cal = C.calibrate_ellipsoid(raw, "acc", ["X", "Y", "Z"], 1.0, "g")
    assert cal.method == C.MODELS["full"] and cal.coverage > 0.9
    dyn = C.calibrate_ellipsoid(raw, "acc", ["X", "Y", "Z"], 1.0, "g", method="dynamic")
    sta = C.calibrate_ellipsoid(raw, "acc", ["X", "Y", "Z"], 1.0, "g", method="static")
    assert dyn.method == C.MODELS["full"] and sta.method == C.MODELS["diag"]
    assert np.allclose(np.asarray(sta.matrix) - np.diag(np.diag(sta.matrix)), 0)     # pas de termes croisés
    assert dyn.error_after < sta.error_after                    # axes mal alignés : seul le dynamique les corrige
    np.testing.assert_allclose(cal.offset, off, atol=0.01)
    w = cal.apply(raw)
    assert abs(np.median(np.linalg.norm(w, axis=1)) - 1) < 0.01
    assert cal.error_after < 1.0 < cal.error_before


def test_magnetometer_scaled_to_field_strength():
    rng = np.random.default_rng(2)
    raw, _D, _off = _distort(_sphere(2000, rng), rng, norm=300.0)      # unités brutes quelconques
    cal = C.calibrate_ellipsoid(raw, "mag", ["Mx", "My", "Mz"], 48.0, "µT")
    assert abs(np.median(np.linalg.norm(cal.apply(raw), axis=1)) - 48.0) < 0.5


def test_few_orientations_use_simple_model():
    """Calotte de sphère : gains par axe rapprochés de leur moyenne (axes peu vus) ; la
    calibration reste juste sur les orientations non vues."""
    rng = np.random.default_rng(3)
    U = _sphere(4000, rng)
    U = U[U[:, 2] > 0.6]                      # seulement le haut de la sphère : peu d'orientations
    raw = U * [1.05, 0.97, 1.0] + [0.05, -0.05, 0.02] + rng.normal(scale=0.003, size=U.shape)
    cal = C.calibrate_ellipsoid(raw, "acc", ["X", "Y", "Z"], 1.0, "g")
    assert cal.coverage < C.COV_DIAG and cal.method == C.MODELS["diag"]
    vt = _sphere(2000, np.random.default_rng(9)) * [1.05, 0.97, 1.0] + [0.05, -0.05, 0.02]
    assert np.std(np.linalg.norm(cal.apply(vt), axis=1) - 1) < 0.05


def test_geometric_beats_algebraic_with_outliers_and_partial_coverage():
    """Bruit fort, 1/2 sphère, 3 % de points aberrants : la régression géométrique robuste
    retrouve mieux l'offset que l'ajustement algébrique seul."""
    rng = np.random.default_rng(7)
    U = _sphere(6000, rng)
    U = U[U[:, 2] > -0.1]
    raw, _D, off = _distort(U, rng)
    raw = raw + rng.normal(scale=0.03, size=raw.shape)
    bad = rng.random(len(raw)) < 0.03
    raw[bad] += rng.normal(scale=0.5, size=(bad.sum(), 3))
    alg = C.calibrate_ellipsoid(raw, "acc", "XYZ", 1.0, "g", geometric=False)
    geo = C.calibrate_ellipsoid(raw, "acc", "XYZ", 1.0, "g")
    assert geo.method in C.MODELS.values()
    e_alg = np.linalg.norm(np.asarray(alg.offset) - off)
    e_geo = np.linalg.norm(np.asarray(geo.offset) - off)
    assert e_geo < e_alg


def test_still_windows_and_gyro_offset():
    rng = np.random.default_rng(4)
    sd = np.concatenate([np.full((70, 3), 0.002), np.full((30, 3), 0.2)])
    still = C.still_windows(sd, 0.3)
    assert still[:70].all() and not still[70:].any()          # les fenêtres calmes, pas les agitées
    g = np.array([0.5, -1.2, 0.3]) + rng.normal(scale=0.05, size=(200, 3))
    cal = C.calibrate_gyro(g, ["Gx", "Gy", "Gz"], "deg/s")
    np.testing.assert_allclose(cal.offset, [0.5, -1.2, 0.3], atol=0.03)


def test_save_load_and_apply_as_derived_channels(tmp_path):
    rng = np.random.default_rng(5)
    raw, _D, _off = _distort(_sphere(2000, rng), rng)
    cal = C.calibrate_ellipsoid(raw, "acc", ["AccX", "AccY", "AccZ"], 1.0, "g")
    p = tmp_path / "x.pscalib"
    C.save(p, {"acc": cal, "info": {}}, "calib.exp")
    back = C.load(p)
    np.testing.assert_allclose(back["acc"].matrix, cal.matrix)

    # voies dérivées « imucal » sur un faux enregistrement
    from snoopy.io.base import Channel, Group, Segment

    class G(Group):
        def __init__(self, data):
            super().__init__("Imu", 10.0, 3, "float32")
            self.data = data.astype(np.float32)
            self.segments = [Segment("", 0, len(data), None)]

        def read_raw(self, ch, s0, s1, step=1):
            return self.data[s0:s1:step, ch]

    g = G(raw)
    chans = [Channel(n, g, i, "g", 1.0, 0.0) for i, n in enumerate(["AccX", "AccY", "AccZ"])]
    g.channels = chans

    class Rec:
        channels = chans
    fac = DerivedFactory(Rec())
    specs = [{"op": "ch", "key": f"Imu/{c.name}"} for c in chans]
    out = C.calibrated_specs(back["acc"], specs)
    assert [n for n, _s in out] == ["AccX cal", "AccY cal", "AccZ cal"]
    ys = [fac.channel(s).read(0, len(raw)) for _n, s in out]
    assert fac.channel(out[0][1]).unit == "g"
    np.testing.assert_allclose(np.stack(ys, 1), back["acc"].apply(raw), atol=1e-4)


def _fake_rec(names, data, fs, units):
    from snoopy.io.base import Channel, Group, Segment

    class G(Group):
        def __init__(self):
            super().__init__("Imu", fs, data.shape[1], "float32")
            self.data = data.astype(np.float32)
            self.segments = [Segment("", 0, len(data), None)]

        def read_raw(self, ch, s0, s1, step=1):
            return self.data[max(0, s0):s1:step, ch]
    g = G()
    g.channels = [Channel(n, g, i, u, 1.0, 0.0) for i, (n, u) in enumerate(zip(names, units))]
    return g.channels


def _calibration_session(seed=0, n_pos=24, hold=4.0, move=2.0, fs=100.0):
    """Séance de calibration simulée : positions tenues `hold` s, rotations de `move` s à
    vitesse constante. Accéléromètre déformé ; gyroscope (°/s) avec offset, gains, axes."""
    from scipy.spatial.transform import Rotation
    rng = np.random.default_rng(seed)
    q = Rotation.random(n_pos, random_state=seed)
    acc, gyr = [], []
    nh, nm = int(hold * fs), int(move * fs)
    for k in range(n_pos):
        acc.append(np.repeat(q[k].inv().apply([0, 0, 1.0])[None], nh, 0))
        gyr.append(np.zeros((nh, 3)))
        if k + 1 < n_pos:
            rv = (q[k].inv() * q[k + 1]).as_rotvec()
            w = rv / move                                    # rad/s, repère du corps, constant
            tt = (np.arange(nm) + 0.5) / fs
            qt = q[k] * Rotation.from_rotvec(np.outer(tt, w))
            acc.append(qt.inv().apply([0, 0, 1.0]))
            gyr.append(np.repeat(np.degrees(w)[None], nm, 0))
    acc, gyr = np.concatenate(acc), np.concatenate(gyr)
    Da = np.array([[1.08, 0.03, -0.02], [0.02, 0.95, 0.04], [-0.01, 0.02, 1.03]])
    acc_raw = acc @ Da.T + [0.06, -0.09, 0.04] + rng.normal(scale=0.002, size=acc.shape)
    Mg_true = np.array([[1.06, 0.03, -0.02], [-0.02, 0.94, 0.04], [0.03, -0.01, 1.04]])   # vrai = Mg (brut − b)
    bias = np.array([1.5, -2.0, 0.8])
    gyr_raw = gyr @ np.linalg.inv(Mg_true).T + bias + rng.normal(scale=0.05, size=gyr.shape)
    data = np.concatenate([acc_raw, gyr_raw], 1)
    ch = _fake_rec(["AccX", "AccY", "AccZ", "GyroX", "GyroY", "GyroZ"], data, fs, ["g"] * 3 + ["deg/s"] * 3)
    return ch[:3], ch[3:], Mg_true, bias


def test_multiposition_calibrates_acc_and_full_gyro():
    acc, gyro, Mg_true, bias = _calibration_session()
    res = C.calibrate_recording(acc, None, gyro, source="file")
    assert res["info"].get("positions", 0) >= C.MIN_POSITIONS
    a, g = res["acc"], res["gyro"]
    assert "positions" in a.method and a.error_after < 0.3
    assert g.method.startswith("offset + gains + axes")
    np.testing.assert_allclose(g.offset, bias, atol=0.1)
    np.testing.assert_allclose(g.matrix, Mg_true, atol=0.03)
    assert g.error_after < 0.5 < g.error_before                 # degrés d'écart de la pesanteur prévue


def test_method_per_sensor():
    """Une méthode par capteur : accéléromètre imposé, gyroscope « offset seul » malgré les positions."""
    acc, gyro, _Mg, bias = _calibration_session()
    res = C.calibrate_recording(acc, None, gyro, source="file",
                                method={"acc": "algebraic", "gyro": "offset"})
    assert res["acc"].method.startswith("algébrique")
    g = res["gyro"]
    assert g.method.startswith("offset") and np.allclose(g.matrix, np.eye(3))
    np.testing.assert_allclose(g.offset, bias, atol=0.1)
    res = C.calibrate_recording(acc, None, gyro, source="file", method={"acc": "static"})
    assert res["acc"].method == C.MODELS["diag"] + " (positions immobiles)"
    assert not np.allclose(np.diag(res["acc"].matrix), res["acc"].matrix[0][0])     # un gain par axe
    assert res["gyro"].method.startswith("offset + gains + axes")       # gyroscope : automatique


def test_dynamic_accelerometer_uses_whole_signal():
    """Dynamique : l'accéléromètre utilise tout le signal (rotations comprises) ; statique : les
    positions immobiles. Le gyroscope reste calibré sur les phases immobiles."""
    acc, gyro, _Mg, bias = _calibration_session()
    sta = C.calibrate_recording(acc, None, gyro, source="file", method={"acc": "static", "gyro": "offset"})
    dyn = C.calibrate_recording(acc, None, gyro, source="file", method={"acc": "dynamic", "gyro": "offset"})
    assert not sta["info"].get("acc_all") and dyn["info"]["acc_all"]
    # fichier court (~2 min) : médiane glissante, bien plus d'un point par seconde
    assert dyn["info"]["dense"] == ["acc"] and dyn["acc"].n_points + dyn["acc"].n_outliers > 5 * 142
    assert dyn["acc"].n_points + dyn["acc"].n_outliers > 3 * sta["acc"].n_points      # fenêtres de rotation aussi
    assert dyn["acc"].method == C.MODELS["full"] and dyn["acc"].error_after < 1.0
    for r in (sta, dyn):
        np.testing.assert_allclose(r["gyro"].offset, bias, atol=0.1)
    full = C.calibrate_recording(acc, None, gyro, source="file", method={"acc": "dynamic"})
    assert full["gyro"].method.startswith("offset + gains + axes")      # positions toujours utilisées


def test_load_rejects_other_files(tmp_path):
    p = tmp_path / "y.json"
    p.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        C.load(p)


def test_applied_calibration_found_from_lanes():
    """Réouverture de la fenêtre : la calibration appliquée est retrouvée d'après les voies « … cal »."""
    rng = np.random.default_rng(3)
    raw, _D, _off = _distort(_sphere(3000, rng), rng)
    acc = C.calibrate_ellipsoid(raw, "acc", ["AccX Onboard", "AccY Onboard", "AccZ Onboard"], 1.0, "g")
    magr, _D, _o = _distort(_sphere(3000, rng), rng, 50.0)
    mag = C.calibrate_ellipsoid(magr, "mag", ["MagnX Onboard", "MagnY Onboard", "MagnZ Onboard"], 50.0, "uT")
    items = []
    for cal in (mag, acc):
        specs = [{"op": "ch", "key": f"Imu/{n}"} for n in cal.channels]
        items += list(reversed(C.calibrated_specs(cal, specs)))          # ordre quelconque des voies
    items.append(("eeg", {"op": "ch", "key": "Ephy/eeg"}))
    got = C.cals_from_specs(items)
    assert list(got) == ["acc", "mag"]
    for k, cal in (("acc", acc), ("mag", mag)):
        g = got[k]
        assert g.channels == cal.channels and g.unit == cal.unit and g.method == cal.method
        assert np.allclose(g.matrix, cal.matrix) and np.allclose(g.offset, cal.offset)
        assert np.allclose(g.apply(raw[:10]), cal.apply(raw[:10]))
        assert g.error_after == pytest.approx(cal.error_after)
    # voies appliquées avant le 2026-12-08 (sans "kind" ni mesures) : capteur deviné par le nom
    old = [(n, {**s, "p": {k: v for k, v in s["p"].items() if k in ("row", "offset", "unit", "name", "norm")}})
           for n, s in items[:3]]
    g = C.cals_from_specs(old)
    assert list(g) == ["mag"] and np.allclose(g["mag"].matrix, mag.matrix)


def _rot(axis, deg):
    from scipy.spatial.transform import Rotation
    return Rotation.from_rotvec(np.radians(deg) * np.asarray(axis, float)).as_matrix()


def test_reference_orientation_level_and_full():
    """Logger penché dans son boîtier : « à plat » ramène la pesanteur sur +Z sans toucher au cap ;
    « tout à zéro » met en plus le cap de X à 0 (X vers le nord magnétique)."""
    tilt = _rot([1, 0, 0], 25) @ _rot([0, 1, 0], -15) @ _rot([0, 0, 1], 40)   # capteur <- monde
    up = tilt @ [0, 0, 1.0]
    mag = tilt @ np.array([0.0, 0.6, -0.8])                    # champ : vers le nord et vers le bas
    C_level = C.mounting(up, mag, "level")
    np.testing.assert_allclose(C_level @ up, [0, 0, 1], atol=1e-9)
    assert np.allclose(C_level @ C_level.T, np.eye(3)) and np.linalg.det(C_level) > 0
    C_full = C.mounting(up, mag, "full")
    np.testing.assert_allclose(C_full @ up, [0, 0, 1], atol=1e-9)
    m = C_full @ mag                                            # champ : horizontal sur +X (cap de X = 0)
    assert m[0] > 0.5 and abs(m[1]) < 1e-9
    np.testing.assert_allclose(C.mounting(up, None, "full"), C_level)      # sans magnétomètre : = à plat


def test_reference_saved_in_pscalib_and_applied(tmp_path):
    rng = np.random.default_rng(11)
    tilt = _rot([1, 0, 0], 30) @ _rot([0, 1, 0], 10)
    n = 400                                                     # 40 s à 10 Hz, logger immobile et penché
    true = np.repeat((tilt @ [0, 0, 1.0])[None], n, 0)
    D = np.diag([1.05, 0.95, 1.02])
    off = np.array([0.03, -0.02, 0.05])
    raw = true @ D.T + off + rng.normal(scale=0.001, size=true.shape)
    chans = _fake_rec(["AccX", "AccY", "AccZ"], raw, 10.0, ["g"] * 3)
    cal = C.SensorCal("acc", ["AccX", "AccY", "AccZ"], off.tolist(), np.linalg.inv(D).tolist(), "g", "test")
    o = C.reference_orientation({"acc": cal}, lambda c: chans, 20.0, "level", "logger.exp")
    np.testing.assert_allclose(np.asarray(o.matrix) @ cal.apply(raw[:1])[0], [0, 0, 1], atol=0.01)
    assert o.mag is None and o.time == 20.0 and o.source == "logger.exp"

    p = tmp_path / "logger.pscalib"
    C.save(p, {"acc": cal}, "calib.exp", orientation=o)
    cals, o2 = C.read(p)
    np.testing.assert_allclose(o2.matrix, o.matrix)
    assert o2.mode == "level" and C.load(p)["acc"].channels == cal.channels
    C.save(tmp_path / "plain.pscalib", {"acc": cal})
    assert C.read(tmp_path / "plain.pscalib")[1] is None              # ancien fichier : pas d'orientation

    # voies « … cal » dans le repère de référence : Z = 1 g, X = Y = 0 ; calibration retrouvée
    from snoopy.core.derived import DerivedFactory as DF

    class Rec:
        channels = chans
    fac = DF(Rec())
    specs = [{"op": "ch", "key": f"Imu/{c.name}"} for c in chans]
    out = C.calibrated_specs(cals["acc"], specs, o2)
    ys = np.stack([fac.channel(s).read(0, n) for _n, s in out], 1)
    np.testing.assert_allclose(ys.mean(0), [0, 0, 1], atol=0.01)
    got = C.cals_from_specs(out)
    np.testing.assert_allclose(got["acc"].matrix, cal.matrix, atol=1e-9)
    np.testing.assert_allclose(C.orientation_from_specs(out).matrix, o.matrix)
    assert C.orientation_from_specs(C.calibrated_specs(cal, specs)) is None


def test_failed_sensor_does_not_stop_the_others():
    """Magnétomètre inexploitable (mesures qui ne dessinent pas une sphère) : l'accéléromètre et
    le gyroscope sont calibrés quand même, l'échec est signalé par capteur."""
    rng = np.random.default_rng(2)
    n = 600 * 10
    U = _sphere(n, rng)
    acc = U + rng.normal(scale=0.002, size=U.shape)
    mag = np.array([5.0, 0.5, 0.8]) + rng.normal(scale=0.6, size=U.shape)     # offset fort, champ noyé
    gyr = np.array([0.5, -1.0, 0.2]) + rng.normal(scale=0.05, size=U.shape)
    ch = _fake_rec(["AccX", "AccY", "AccZ", "MagX", "MagY", "MagZ", "GyroX", "GyroY", "GyroZ"],
                   np.concatenate([acc, mag, gyr], 1), 10.0, ["g"] * 3 + ["uT"] * 3 + ["deg/s"] * 3)
    res = C.calibrate_recording(ch[:3], ch[3:6], ch[6:], method={"acc": "dynamic", "mag": "dynamic"})
    assert "acc" in res and "gyro" in res and "mag" not in res
    assert res["info"]["failed"]["mag"] == C.FIT_FAILED


def test_points_kept_for_graphs_gyro_and_failed_sensor():
    """Graphes : les points des moments immobiles du gyroscope sont gardés (offset retiré :
    centrés sur 0) ; un capteur dont l'ajustement échoue garde ses points bruts."""
    acc, gyro, _Mg, bias = _calibration_session()
    for meth in ("auto", "offset"):
        res = C.calibrate_recording(acc, None, gyro, source="file", method={"gyro": meth})
        g = res["info"]["points"]["gyro"]
        assert len(g) >= 10
        np.testing.assert_allclose(np.median(res["gyro"].apply(g), 0), 0, atol=0.2)
    flat = _fake_rec(["MX", "MY", "MZ"], np.tile([[1.0, 2.0, 3.0]], (6000, 1))
                     + np.random.default_rng(1).normal(scale=1e-3, size=(6000, 3)), 100.0, ["uT"] * 3)
    res = C.calibrate_recording(None, flat, None, source="file")
    assert "mag" in res["info"]["failed"] and "mag" not in res
    assert len(res["info"]["points"]["mag"]) > 0


def test_sample_points_for_a_reloaded_calibration():
    """Calibration rechargée (sans recalcul) : points des graphes relus dans l'enregistrement,
    par blocs répartis ; accéléromètre corrigé sur la sphère unité."""
    acc, gyro, _M, _b = _calibration_session()
    res = C.calibrate_recording(acc, None, gyro, source="file")
    cals = {k: res[k] for k in ("acc", "gyro")}
    by = {c.name: c for c in acc + gyro}

    def of(cal):
        return [by[n] for n in cal.channels]
    pts = C.sample_points(cals, of, n_blocks=5, block_s=20.0, still_only=True)
    assert set(pts) == {"acc", "gyro"} and len(pts["acc"]) > 10
    n = np.linalg.norm(cals["acc"].apply(pts["acc"]), axis=1)
    assert abs(np.median(n) - 1) < 0.01
    info = {}
    allp = C.sample_points(cals, of, info=info)                    # défaut : TOUTES les secondes
    n_s = int(min(c.n_samples for c in acc) / acc[0].fs)
    assert info["acc"] == (n_s, n_s) and len(allp["acc"]) == n_s
    few = C.sample_points(cals, of, max_points=10, info=info)      # au plus max_points tracés
    assert len(few["acc"]) <= 10 and info["acc"][0] == n_s
    assert C.sample_points(cals, lambda cal: None) == {}
