"""Import Phynitty / Oneiros : noms de .bin avec ou sans préfixe, configuration CSV du boîtier."""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pysleep.plugins.phynitty.importer import FILE_RE, find_cfg, plan_import, scan_folder  # noqa: E402

CSV = ("ephy rate, 256\nephy channels, 0, 0, 0, 0, 1, 0, 0, 1, 1, 1, 0, 1, 1, 0, 0, 0\naux rate, 16\n"
       "aux channels, 1, 0, 0\nimu rate, 64\nonboard imu enabled, 1\nexternal imu enabled, 0\naccel enabled, 1\n"
       "accel range, 3\ngyro enabled, 1\ngyro range, 4\nmagn enabled, 1\n")


def test_filename_with_or_without_prefix():
    m = FILE_RE.match("JulesEYE25_Imu_2026-02-09_15-54-00-720.bin")
    assert m.group("prefix") == "JulesEYE25" and m.group("group") == "Imu"
    m = FILE_RE.match("EPHY_2024-10-07_12-39-00-000.bin")
    assert m and m.group("prefix") is None and m.group("group") == "EPHY"
    assert FILE_RE.match("notes_2024-10-07_12-39-00-000.bin") is None


def test_import_plan_without_prefix(tmp_path):
    raw = tmp_path / "Baboon1" / "Raw"
    raw.mkdir(parents=True)
    (raw / "CFG_2024-10-07_12-39-00-000.csv").write_text(CSV, encoding="utf-8")
    for day in ("07", "09"):
        ts = f"2024-10-{day}_12-39-00-000"
        np.zeros((256 * 10, 6), "<i2").tofile(raw / f"EPHY_{ts}.bin")
        np.zeros((16 * 10, 1), "<i2").tofile(raw / f"AUX_{ts}.bin")
        np.zeros((64 * 10, 9), "<i2").tofile(raw / f"IMU_{ts}.bin")
    assert {k: len(v) for k, v in scan_folder(raw).items()} == {"Ephy": 2, "Aux": 2, "Imu": 2}
    cfg = find_cfg(str(raw))
    assert os.path.basename(cfg) == "CFG_2024-10-07_12-39-00-000.csv"
    plan = plan_import(str(raw), cfg)
    assert not plan.warnings
    assert [(g.name, len(g.channels), len(fl)) for g, fl in plan.groups] == [("Ephy", 6, 2), ("Aux", 1, 2), ("Imu", 9, 2)]
    assert plan.prefix == "Baboon1"                    # dossier « Raw » sauté
    assert plan.start.strftime("%Y-%m-%d %H:%M") == "2024-10-07 12:39"
