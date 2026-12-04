import os
import re
import sys
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from snoopy.io.exp import (VideoFile, VideoGroup, format_tstart, load_exp, new_epoch_track,  # noqa: E402
                            new_marker_track, save_exp, write_exp_v2)
from snoopy.scoring import State  # noqa: E402

TZ = timezone(timedelta(hours=1))


def test_subfolders_and_custom_path(tmp_path):
    exp_dir = tmp_path / "Animal1"
    (exp_dir / "Bin").mkdir(parents=True)
    other = tmp_path / "Disque2" / "videos" / "nuit1"          # chemin « compliqué » hors du dossier
    other.mkdir(parents=True)
    t0 = datetime(2026, 1, 1, 8, 0, 0, 500000, TZ)
    files = []
    for k in range(2):
        f = exp_dir / "Bin" / f"r{k}.bin"
        np.arange(2000, dtype="<i2").tofile(f)
        files.append({"FileName": os.path.join("Bin", f.name),
                      "TStart": format_tstart(t0 + timedelta(seconds=20 * k))})
    p = str(exp_dir / "a.exp")
    write_exp_v2(p, [{"Name": "G", "SamplingRate": 100, "AcquisitionType": "int16", "NbChan": 1,
                      "Files": files, "Channels": [{"Name": "C"}]}])
    xml = open(p, encoding="utf-8").read()
    assert "<FileDir>Bin</FileDir>" in xml and "<FileName>r0.bin</FileName>" in xml

    rec = load_exp(p)
    assert len(rec.groups[0].segments) == 2
    assert rec.groups[0].read_raw(0, 0, 3).tolist() == [0, 1, 2]

    new_epoch_track(rec, "Hypno", [State(1, "WK")], epoch=5)
    new_marker_track(rec, "Stims", [State(1, "S")])
    g = VideoGroup("Top", 25)
    g.files.append(VideoFile(str(other / "top.avi"), 0, 10, t0))
    rec.videos.append(g)
    save_exp(rec)

    assert (exp_dir / "Events").is_dir()                                  # pistes créées : dossier Events
    hs = sorted(p.name for p in (exp_dir / "Events").glob("Hypno*.H"))   # un .H par .bin :
    assert len(hs) == 2 and all(re.fullmatch(r"Hypno\w*_\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d-\d{3}\.H", h) for h in hs), hs  # nom_heure
    xml = open(p, encoding="utf-8").read()
    assert "ScoringTracks" not in xml and "<UtcOffset>" in xml          # v3 : le .exp ne liste plus les pistes
    assert len(list((exp_dir / "Events").glob("*.epochs.tsv"))) == 1   # hypnogramme auto-descriptif
    assert f"<FileDir>{os.path.relpath(other, exp_dir)}</FileDir>" in xml  # chemin indiqué dans FileDir

    rec2 = load_exp(p)
    assert [t.name for t in rec2.tracks] == ["Hypno", "Stims"]
    assert rec2.videos[0].files[0].path == str(other / "top.avi")
    assert rec2.groups[0].segments[1].path == str(exp_dir / "Bin" / "r1.bin")
