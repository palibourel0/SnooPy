"""Réimporter (Phynitty) par-dessus un .exp existant : il garde son identifiant, donc le
scorage déjà fait (Events/) reste rattaché."""
from datetime import datetime

import numpy as np

from pysleep.io.exp import attach_tracks, load_exp, new_event_track, owner_id, read_exp_id, save_exp
from pysleep.plugins.phynitty.importer import BinFile, GroupCfg, ImportPlan, _ch, write_import
from pysleep.scoring.tracks import State


def _plan(tmp_path):
    p = tmp_path / "x_EPHY_2026-01-30_08-00-00-000.bin"
    if not p.exists():                                        # (Windows : déjà ouvert en mémoire)
        np.zeros(100 * 60, dtype="<i2").tofile(p)             # 1 voie, 100 Hz, 60 s
    t0 = datetime(2026, 1, 30, 8, 0, 0)
    gc = GroupCfg("Ephy", 100.0, "int16", [_ch("Ch1", "V", 0.0128)])
    return ImportPlan([(gc, [BinFile(str(p), "Ephy", t0, "x")])], [], t0, "x")


def test_reimport_keeps_id_and_scoring(tmp_path):
    exp = str(tmp_path / "x.exp")
    write_import(_plan(tmp_path), exp)
    rec = load_exp(exp)
    rid = owner_id(rec)
    assert rid and read_exp_id(exp) == rid
    t = new_event_track(rec, "Mouvements", [State(1, "move", "m", "#ff0000")])
    t.add(1.0, 2.0, 1, "")
    save_exp(rec)                                             # Ctrl+S : pistes marquées à l'enregistrement

    write_import(_plan(tmp_path), exp)                        # « Remplacer » à l'import
    assert read_exp_id(exp) == rid
    rec2 = load_exp(exp)
    names = [x.name for x in rec2.tracks] + [x.name for x in attach_tracks(rec2)]
    assert "Mouvements" in names

    write_import(_plan(tmp_path), exp, keep_id=False)         # nouvel enregistrement voulu
    assert read_exp_id(exp) != rid


def test_new_import_gets_fresh_id(tmp_path):
    a, b = str(tmp_path / "a.exp"), str(tmp_path / "b.exp")
    write_import(_plan(tmp_path), a)
    write_import(_plan(tmp_path), b)
    assert read_exp_id(a) and read_exp_id(a) != read_exp_id(b)
    assert read_exp_id(str(tmp_path / "absent.exp")) == ""
