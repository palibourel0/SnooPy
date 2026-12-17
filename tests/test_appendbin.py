"""Ajout de .bin à un .exp existant (plugin Phynitty : snoopy.plugins.phynitty.appendbin), données synthétiques."""
import gc
import os
import sys
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from snoopy.plugins.phynitty.appendbin import append_bins, plan_append  # noqa: E402
from snoopy.io.exp import (format_tstart, load_exp, new_epoch_track, new_event_track,  # noqa: E402
                            save_exp, write_exp)
from snoopy.scoring import EpochTrack, State  # noqa: E402

TZ = timezone(timedelta(hours=1))
STATES = [State(0, "ND", "0", "#808080"), State(1, "WK", "1", "#0000ff"), State(2, "SWS", "2", "#ff0000")]
FS, NCH = 100, 2
T0 = datetime(2026, 10, 25, 22, 0, 7, 250000, TZ)


def _bin(folder, start, dur_s, group="Ephy", nch=NCH, fs=FS, prefix="RAT1", extra_bytes=0):
    name = f"{prefix}_{group}_{start:%Y-%m-%d_%H-%M-%S}-{start.microsecond // 1000:03d}.bin"
    p = folder / name
    data = (np.arange(int(dur_s * fs) * nch) % 1000).astype("<i2")
    with open(p, "wb") as f:
        f.write(data.tobytes() + b"\0" * extra_bytes)
    return str(p)


def _make(tmp_path, starts, dur_s=600, with_hypno=True, group="Ephy", fs=FS, nch=NCH):
    """.exp v3 (un groupe) dans tmp_path, .bin dans tmp_path/bin ; hypnogramme dans Events/."""
    bdir = tmp_path / "bin"
    bdir.mkdir(exist_ok=True)
    files = []
    for st in starts:
        p = _bin(bdir, st, dur_s, group=group, nch=nch, fs=fs)
        files.append({"FileName": os.path.relpath(p, tmp_path), "TStart": format_tstart(st),
                      "Duration": dur_s * 1000})
    chans = [{"Name": f"C{i}", "AcquisitionRangeMax": 1} for i in range(nch)]
    exp = str(tmp_path / "rat.exp")
    write_exp(exp, [{"Name": group, "SamplingRate": fs, "AcquisitionType": "int16", "NbChan": nch,
                     "Files": files, "Channels": chans}])
    rec = load_exp(exp)
    if with_hypno:
        t = new_epoch_track(rec, "Hypnogram", STATES, epoch=30, rate=1)
        t.set_range(0, rec.duration, 2)                  # tout scoré SWS
        new_event_track(rec, "Arousal", STATES)
        save_exp(rec)
    del rec
    gc.collect()                                         # libère les memmap (Windows)
    return exp, bdir


def _hyp(rec) -> EpochTrack:
    return next(t for t in rec.tracks if isinstance(t, EpochTrack))


def test_append_after_extends_hypnogram(tmp_path):
    exp, bdir = _make(tmp_path, [T0])
    new = _bin(bdir, T0 + timedelta(minutes=15), 600)
    raw = open(new, "rb").read()
    mtime = os.path.getmtime(new)
    plan = plan_append(exp, [new])
    assert plan.ok, plan.errors
    assert plan.items[0].group == "Ephy" and plan.items[0].duration == 600
    rec, bak, n_h = append_bins(plan)
    assert os.path.isfile(bak)
    assert open(new, "rb").read() == raw and os.path.getmtime(new) == mtime     # .bin intact
    g = rec.groups[0]
    assert len(g.segments) == 2
    assert abs(rec.duration - 25 * 60) < 1e-6
    # rechargé depuis le disque : l'hypnogramme couvre le nouveau fichier, ancien scorage gardé
    rec = load_exp(exp)
    t = _hyp(rec)
    assert n_h == 1 and len(t.spans) == 2
    assert t.value_at(300) == 2                            # ancien fichier : scoré
    assert t.value_at(20 * 60) == 0                        # nouveau fichier : vide
    assert t.end >= 25 * 60 - 30
    assert not [f for f in os.listdir(tmp_path / "Events") if f.endswith(".H")]


def test_append_in_gap_sorted_and_earlier_moves_start(tmp_path):
    exp, bdir = _make(tmp_path, [T0, T0 + timedelta(hours=1)])
    mid = _bin(bdir, T0 + timedelta(minutes=30), 600)
    early = _bin(bdir, T0 - timedelta(minutes=20), 600)
    plan = plan_append(exp, [mid, early])
    assert plan.ok, plan.errors
    assert any("avant" in w for w in plan.warnings)
    append_bins(plan)
    rec = load_exp(exp)
    g = rec.groups[0]
    starts = [s.tstart for s in sorted(g.segments, key=lambda s: s.start_sample)]
    assert starts == sorted(starts) and len(starts) == 4
    assert rec.start == T0 - timedelta(minutes=20)
    t = _hyp(rec)
    assert len(t.spans) == 4
    # le scorage d'origine reste à la même heure
    assert t.value_at((T0 - rec.start).total_seconds() + 300) == 2
    assert t.value_at((T0 + timedelta(minutes=35) - rec.start).total_seconds()) == 0
    assert t.value_at(300) == 0                            # fichier ajouté avant : vide
    # les fichiers du .exp sont dans l'ordre chronologique
    import xml.etree.ElementTree as ET
    names = [f.findtext("TStart") for f in ET.parse(exp).getroot().iter("File")]
    assert names == sorted(names)


def test_refusals(tmp_path):
    exp, bdir = _make(tmp_path, [T0])
    old = sorted(bdir.iterdir())[0]
    before = open(exp, "rb").read()
    over = _bin(bdir, T0 + timedelta(minutes=5), 600)                     # chevauche
    bad = _bin(bdir, T0 + timedelta(hours=2), 60, extra_bytes=3)          # taille incompatible
    other = _bin(bdir, T0 + timedelta(hours=3), 60, group="Imu")          # groupe absent
    noname = tmp_path / "bin" / "notime.bin"
    noname.write_bytes(b"\0" * 400)
    plan = plan_append(exp, [str(old), over, bad, other, str(noname)], mode="append")
    txt = "\n".join(plan.errors)
    assert not plan.ok
    assert "déjà dans l'enregistrement" in txt
    assert "chevauche" in txt
    assert "taille non multiple" in txt
    assert "Imu" in txt
    assert "notime.bin" in txt
    # deux nouveaux fichiers qui se chevauchent entre eux
    a = _bin(bdir, T0 + timedelta(hours=4), 600)
    b = _bin(bdir, T0 + timedelta(hours=4, minutes=5), 600)
    assert any("fichiers ajoutés" in e for e in plan_append(exp, [a, b], mode="append").errors)
    assert open(exp, "rb").read() == before                               # rien d'écrit
    try:
        append_bins(plan)
        raise AssertionError("append_bins aurait dû refuser")
    except ValueError:
        pass
    assert open(exp, "rb").read() == before


def test_config_mismatch_and_prefix_warning(tmp_path):
    exp, bdir = _make(tmp_path, [T0], with_hypno=False)
    cfg = tmp_path / "RAT1_CFG_2026-10-25.csv"
    cfg.write_text("Ephy rate,200\nEphy channels,1,1\n", encoding="utf-8")
    new = _bin(bdir, T0 + timedelta(hours=1), 60)
    plan = plan_append(exp, [new], cfg_path=str(cfg), mode="append")
    assert any("configuration différente" in e for e in plan.errors)
    cfg.write_text("Ephy rate,100\nEphy channels,1,1\n", encoding="utf-8")
    assert plan_append(exp, [new], cfg_path=str(cfg)).ok
    other = _bin(bdir, T0 + timedelta(hours=2), 60, prefix="RAT2")
    plan = plan_append(exp, [other])
    assert plan.ok and any("RAT2" in w for w in plan.warnings)
    rec, _bak, n_h = append_bins(plan)                    # sans hypnogramme
    assert n_h == 0 and len(rec.groups[0].segments) == 2


def test_density_follows_extension(tmp_path):
    exp, bdir = _make(tmp_path, [T0])
    rec = load_exp(exp)
    t = _hyp(rec)
    n0 = len(t.values)
    t.set_density(np.full((n0, 3), 1 / 3, np.float32), [0, 1, 2], rec_offset=t.origin)
    t.save()
    new = _bin(bdir, T0 + timedelta(minutes=12), 600)
    append_bins(plan_append(exp, [new]))
    t = _hyp(load_exp(exp))
    assert t.density is not None and len(t.density) == len(t.values) > n0
    assert np.allclose(t.density[:n0], 1 / 3, atol=5e-4) and np.allclose(t.density[n0:], 0)


def test_missing_listed_file_refused(tmp_path):
    exp, bdir = _make(tmp_path, [T0, T0 + timedelta(hours=1)], with_hypno=False)
    sorted(bdir.iterdir())[1].rename(tmp_path / "moved.bin")              # copie de test, pas une donnée
    new = _bin(bdir, T0 + timedelta(hours=3), 60)
    plan = plan_append(exp, [new])
    assert not plan.ok and any("introuvables" in e for e in plan.errors)


IMU_CFG = "imu rate,32\nonboard imu enabled,1\naccel enabled,1\naccel range,3\ngyro enabled,1\ngyro range,1\n"


def _second_logger(tmp_path):
    """Enregistrement Imu 32 Hz 3 voies ; 2e enregistreur simultané : Imu 32 Hz 6 voies + sa configuration."""
    exp, bdir = _make(tmp_path, [T0, T0 + timedelta(minutes=10)], group="Imu", fs=32, nch=3)
    d2 = tmp_path / "logger2"
    d2.mkdir()
    (d2 / "LOG2_CFG_2026-10-25.csv").write_text(IMU_CFG, encoding="utf-8")
    new = [_bin(d2, T0 + timedelta(seconds=3), 600, group="Imu", nch=6, fs=32, prefix="LOG2"),
           _bin(d2, T0 + timedelta(minutes=10, seconds=3), 600, group="Imu", nch=6, fs=32, prefix="LOG2")]
    return exp, d2, new


def test_second_logger_new_group(tmp_path):
    exp, d2, new = _second_logger(tmp_path)
    plan = plan_append(exp, new)                              # auto : configuration différente, simultané
    assert plan.mode == "new" and plan.reason, plan
    assert plan.ok, plan.errors
    assert list(plan.new_groups) == ["Imu 2"]
    assert plan.cfg_path.endswith("LOG2_CFG_2026-10-25.csv")    # configuration du dossier des fichiers
    assert not any("préfixe" in w for w in plan.warnings)
    # le mode « suite du groupe » refuserait (configuration, chevauchements)
    forced = plan_append(exp, new, mode="append")
    assert not forced.ok and any("configuration différente" in e for e in forced.errors)
    raw = [open(p, "rb").read() for p in new]
    rec, bak, n_h = append_bins(plan)
    assert os.path.isfile(bak) and n_h == 0                  # l'hypnogramme couvrait déjà cette période
    assert [open(p, "rb").read() for p in new] == raw
    rec = load_exp(exp)
    assert [g.name for g in rec.groups] == ["Imu", "Imu 2"]
    g2 = rec.groups[1]
    assert g2.fs == 32 and g2.n_chan == 6 and g2.dtype == "int16" and len(g2.segments) == 2
    assert [c.name for c in g2.channels][:3] == ["AccX Onboard", "AccY Onboard", "AccZ Onboard"]
    assert abs(g2.segments[0].start_sample / 32 - 3) < 1e-6
    assert _hyp(rec).value_at(300) == 2                       # scorage intact
    # décalage d'horloge entre enregistreurs : recalage du nouveau groupe
    from snoopy.io.exp import set_time_shift
    set_time_shift(rec, g2, -3.0)
    save_exp(rec)
    del rec, g2
    gc.collect()
    rec = load_exp(exp)
    assert abs(rec.groups[1].segments[0].start_sample / 32) < 1e-6


def test_new_group_name_and_checks(tmp_path):
    exp, d2, new = _second_logger(tmp_path)
    plan = plan_append(exp, new, mode="new", group_name="Imu logger 2")
    assert plan.ok and list(plan.new_groups) == ["Imu logger 2"]
    assert not plan_append(exp, new, mode="new", group_name="imu").ok          # nom déjà pris
    # sans configuration : impossible de créer le groupe
    os.remove(d2 / "LOG2_CFG_2026-10-25.csv")
    noconf = plan_append(exp, new, mode="new")
    assert not noconf.ok and any("configuration" in e for e in noconf.errors)
    (d2 / "LOG2_CFG_2026-10-25.csv").write_text(IMU_CFG, encoding="utf-8")
    # fichiers ajoutés qui se chevauchent entre eux : refus, même en nouveau groupe
    over = _bin(d2, T0 + timedelta(minutes=5), 600, group="Imu", nch=6, fs=32, prefix="LOG2")
    p = plan_append(exp, new + [over], mode="new")
    assert not p.ok and any("fichiers ajoutés" in e for e in p.errors)
    # fichier déjà dans l'enregistrement
    old = sorted((tmp_path / "bin").iterdir())[0]
    assert any("déjà" in e for e in plan_append(exp, [str(old)], mode="new").errors)
