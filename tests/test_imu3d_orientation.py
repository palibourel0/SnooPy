"""Orientation à partir de l'accéléromètre et du magnétomètre (plugin imu3d), données synthétiques."""
import numpy as np
import pytest

from snoopy.plugins.imu3d import orientation as O

FIELD = np.array([0.0, 0.2, -0.4])           # champ magnétique terrestre (Est, Nord, Haut) : vers le nord et le bas
UP = np.array([0.0, 0.0, 1.0])               # mesure de l'accéléromètre au repos (monde)


def _rot(axis, deg):
    a = np.radians(deg)
    c, s = np.cos(a), np.sin(a)
    return {"x": np.array([[1, 0, 0], [0, c, -s], [0, s, c]]),
            "y": np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]]),
            "z": np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])}[axis]


def _measure(R):
    """Mesures (repère du corps) pour l'orientation R (v_monde = R · v_corps)."""
    R = np.atleast_3d(R) if R.ndim == 3 else R[None]
    return np.einsum("nji,j->ni", R, UP), np.einsum("nji,j->ni", R, FIELD)


def _random_rotations(n, rng):
    q = rng.normal(size=(n, 4))
    q /= np.linalg.norm(q, axis=1, keepdims=True)
    w, x, y, z = q.T
    return np.stack([np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], -1),
                     np.stack([2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], -1),
                     np.stack([2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], -1)], 1)


def test_frame_recovers_any_orientation():
    R = _random_rotations(500, np.random.default_rng(0))
    a, m = _measure(R)
    assert np.allclose(O.frame(a * 0.98, m * 37.0), R, atol=1e-9)     # normes quelconques


def test_flat_heading():
    # X vers le nord : cap 0 ; X vers l'est : cap 90 (sens horaire depuis le nord)
    north = np.stack([[0, 1, 0], [-1, 0, 0], [0, 0, 1]], axis=1).astype(float)   # X=N, Y=Ouest, Z=Haut
    for R, want in ((north, 0.0), (_rot("z", -90) @ north, 90.0), (_rot("z", 90) @ north, 270.0)):
        a, m = _measure(R)
        ang = O.angles(O.frame(a, m))
        assert ang["heading"][0] == pytest.approx(want, abs=1e-9)
        assert ang["roll"][0] == pytest.approx(0, abs=1e-9) and ang["tilt"][0] == pytest.approx(0, abs=1e-6)


def test_roll_pitch_match_core_accelerometer_angles():
    R = _random_rotations(200, np.random.default_rng(1))
    a, m = _measure(R)
    ang = O.angles(O.frame(a, m))
    assert np.allclose(ang["roll"], np.degrees(np.arctan2(a[:, 1], a[:, 2])))
    assert np.allclose(ang["pitch"], np.degrees(np.arctan2(-a[:, 0], np.hypot(a[:, 1], a[:, 2]))))
    assert np.allclose(ang["tilt"], np.degrees(np.arccos(np.clip(a[:, 2], -1, 1))), atol=1e-6)


def test_accelerometer_only_has_no_heading():
    R = _random_rotations(50, np.random.default_rng(2))
    a, _m = _measure(R)
    ang = O.angles(O.frame(a))
    assert np.allclose(ang["heading"] % 360, 0, atol=1e-6) | np.allclose(ang["heading"] % 360, 360, atol=1e-6)
    assert np.allclose(ang["roll"], np.degrees(np.arctan2(a[:, 1], a[:, 2])))


def test_axis_signs_and_order():
    R = _random_rotations(20, np.random.default_rng(3))
    a, m = _measure(R)
    # voies câblées autrement : capteur = (−Y, X, Z) du corps
    a_s, m_s = np.stack([-a[:, 1], a[:, 0], a[:, 2]], 1), np.stack([-m[:, 1], m[:, 0], m[:, 2]], 1)
    fixed_a = np.stack([a_s[:, 1], a_s[:, 0], a_s[:, 2]], 1)          # ordre choisi : X <- voie 2, Y <- voie 1
    fixed_m = np.stack([m_s[:, 1], m_s[:, 0], m_s[:, 2]], 1)
    Rb = O.orientation(fixed_a, fixed_m, signs=[1, -1, 1, 1, -1, 1])
    assert np.allclose(Rb, R, atol=1e-9)


def test_level_reference_flattens_a_tilted_logger():
    rng = np.random.default_rng(4)
    M = _rot("x", 25) @ _rot("y", -10)                 # logger penché dans son boîtier (capteur -> boîtier)
    box = _random_rotations(100, rng)                  # orientations du boîtier (animal)
    box[0] = _rot("z", 30)                             # référence : boîtier à plat, cap quelconque
    sensor = box @ M                                   # v_monde = boîtier · M · v_capteur
    a, m = _measure(sensor)
    raw = O.angles(O.orientation(a, m))
    assert raw["tilt"][0] == pytest.approx(np.degrees(np.arccos(M[2, 2])), abs=1e-6)   # penché sans référence
    C = O.mounting(a[0], m[0], "level")
    ang = O.angles(O.orientation(a, m, C=C))
    assert ang["tilt"][0] == pytest.approx(0, abs=1e-6)
    want = O.angles(box)                               # l'angle du boîtier est retrouvé
    assert np.allclose(ang["tilt"], want["tilt"], atol=1e-6)
    assert abs(((ang["heading"][0] - want["heading"][0]) + 180) % 360 - 180) < 15     # cap réel gardé (~)


def test_full_reference_zeroes_heading():
    rng = np.random.default_rng(5)
    R = _random_rotations(30, rng)
    a, m = _measure(R)
    C = O.mounting(a[0], m[0], "full")
    ang = O.angles(O.orientation(a, m, C=C), rel_heading=True)
    for k in ("roll", "pitch", "heading", "tilt"):
        assert ang[k][0] == pytest.approx(0, abs=1e-6)
    assert np.all(np.abs(ang["heading"]) <= 180)


def test_angle_channel():
    R = _random_rotations(10, np.random.default_rng(6))
    a, m = _measure(R)
    ys = [a[:, 0], a[:, 1], a[:, 2], m[:, 0], m[:, 1], m[:, 2]]
    y = O.angle_channel(ys, 32.0, out="heading")
    assert y.dtype == np.float32 and np.allclose(y, O.angles(R)["heading"], atol=1e-3)
    assert np.all(np.isnan(O.angle_channel([np.zeros(3)] * 3, 32.0, out="roll")))     # pas de mesure : vide


def _R_from(yaw, pitch_up, roll):
    """Orientation (lignes Est, Nord, Haut vues dans le corps) d'un logger X avant, Z haut :
    cap horaire depuis le nord, nez relevé de pitch_up, roulis roll (côté droit vers le bas +)."""
    from scipy.spatial.transform import Rotation
    # corps -> monde ENU : cap horaire (rotation −yaw autour de Haut, depuis X = Nord), puis
    # nez vers le haut (rotation −pitch autour de Y gauche… ici +Y = gauche), puis roulis
    base = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1.0]])           # corps X -> Nord, Y -> Ouest, Z -> Haut
    r = (Rotation.from_euler("z", -yaw, degrees=True) * Rotation.from_matrix(base)
         * Rotation.from_euler("y", -pitch_up, degrees=True) * Rotation.from_euler("x", roll, degrees=True))
    return r.as_matrix()[None]                                       # v_monde = R · v_corps


def test_catalogue_conventions_and_families():
    R = _R_from(30, 20, 10)
    bio = O.compute(R, O.OUTPUTS, "biologging")
    sp = O.compute(R, O.OUTPUTS, "snoopy")
    assert bio["pitch"][0] == pytest.approx(20, abs=1e-6) and sp["pitch"][0] == pytest.approx(-20, abs=1e-6)
    assert bio["roll"][0] == pytest.approx(10, abs=1e-6) == sp["roll"][0]
    assert bio["heading"][0] == pytest.approx(30, abs=1e-6)
    assert bio["elev_x"][0] == pytest.approx(20, abs=1e-6)                   # élévation de X = pitch biologging
    c = np.cos(np.radians(20)) * np.cos(np.radians(10))
    assert bio["tilt"][0] == pytest.approx(np.degrees(np.arccos(c)), abs=1e-6)
    q = np.array([bio[k][0] for k in ("q_w", "q_x", "q_y", "q_z")])
    assert q[0] >= 0 and np.linalg.norm(q) == pytest.approx(1)
    from scipy.spatial.transform import Rotation
    back = Rotation.from_quat([q[1], q[2], q[3], q[0]]).as_matrix()          # corps -> monde
    np.testing.assert_allclose(back, R[0], atol=1e-9)
    # nez baissé seul : penche vers +X ; côté gauche (+Y) vers le bas : 90°
    assert O.compute(_R_from(0, -15, 0), ("tilt_dir",))["tilt_dir"][0] == pytest.approx(0, abs=1e-6)
    assert O.compute(_R_from(0, 0, -15), ("tilt_dir",))["tilt_dir"][0] == pytest.approx(90, abs=1e-6)
    assert O.compute(np.eye(3)[None], ("rot_ref",))["rot_ref"][0] == pytest.approx(0, abs=1e-6)
    assert O.compute(_R_from(0, 30, 0), ("rot_ref",))["rot_ref"][0] > 30          # loin de l'identité
    assert O.unit({"out": "q_x"}) == "" and O.unit({"out": "pitch"}) == "°"


def test_labels_follow_available_sensors():
    from snoopy.plugins.imu3d import state as S
    acc = [{"spec": {"op": "ch", "key": f"Imu/A{a}"}, "sign": 1} for a in "XYZ"]
    gyr = [{"spec": {"op": "ch", "key": f"Imu/G{a}"}, "sign": 1} for a in "XYZ"]
    st = {"acc": acc, "mag": None, "gyro": None, "ref": None, "conv": "biologging"}
    assert S.heading_kind(st) is None
    for o in O.NEEDS_HEADING:
        assert not S.available(st, o)[0]                       # accéléromètre seul : pas de cap
    assert all(S.available(st, o)[0] for o in O.EULER[:2] + O.TILT + O.ELEV)
    assert S.channel_name(st, "pitch") == "Pitch (nose up +)"
    st["gyro"] = gyr
    assert S.heading_kind(st) == "yaw" and "Relative yaw" in S.channel_name(st, "heading")
    assert not S.available(st, "rot_ref")[0]                  # référence de la vue 3D retirée
    st["ref"] = {"mode": "full"}                              # ancienne référence : sans effet
    assert S.heading_kind(st) == "yaw"
    st["mag"] = acc
    assert S.channel_name(st, "heading") == "Magnetic heading"
    st["conv"] = "snoopy"
    assert S.channel_name(st, "pitch") == "Pitch (nose down +)"


def test_old_3d_reference_dropped_and_old_angle_channels_still_computed():
    """Référence de la vue 3D retirée (2026-12-14) : une ancienne « ref » du .pysleep est
    retirée ; une ancienne voie d'angles (rot_ref, matrice C dans sa spec) se calcule toujours."""
    from snoopy.plugins.imu3d import state as S

    class Ctx:
        lanes = []
    class App:
        ctx = Ctx()
        rec = None
        def recording_state(self, *_a, **_k):
            return self.st
    app = App()
    app.st = {"acc": [{"spec": {"op": "ch", "key": "Imu/AX"}, "sign": 1}] * 3, "mag": None, "gyro": None,
              "conv": "biologging", "ref": {"t": 1.0, "mode": "full", "C": np.eye(3).tolist()}}
    st = S.ensure_defaults(app)
    assert "ref" not in st
    R = _random_rotations(5, np.random.default_rng(9))
    a, m = _measure(R)
    C = O.mounting(a[0], m[0], "full")
    ys = [a[:, 0], a[:, 1], a[:, 2], m[:, 0], m[:, 1], m[:, 2]]
    y = O.angle_channel(ys, 32.0, out="rot_ref", C=C)
    assert np.isfinite(y).all() and y.dtype == np.float32
