"""Comparer des scorages : matrices de concordance, sensibilité / spécificité, vote par époque,
états jamais scorés retirés, plusieurs enregistrements réunis, rapports."""
import os

import numpy as np

from snoopy.plugins.scorecompare import compare as K
from snoopy.scoring.tracks import EpochTrack, State

STATES = [State(0, "ND"), State(1, "AW"), State(2, "QW"), State(3, "SWS"), State(4, "PS"), State(5, "Artf")]


class _Rec:
    def __init__(self, tracks, dur, path="x/Rat1.exp"):
        self.tracks, self.duration, self.path = tracks, dur, path


def _track(name, values, epoch, origin=0.0):
    t = EpochTrack(name, STATES, epoch=epoch, rate=1.0 / epoch, default=0)
    t.values = np.asarray(values, np.int16)
    t.origin = origin
    return t


def test_metrics_per_second_and_epoch():
    man = _track("Hypnogram (manual)", [1, 1, 3, 3, 4, 0], 5.0)                  # 30 s, dernière époque ND
    sec = [1] * 10 + [3, 3, 3, 1, 1] + [3] * 5 + [4] * 5 + [1] * 5               # automatique à 1 s
    auto = _track("Automatic hypnogram", sec, 1.0)
    dens = _track("Automatic hypnogram (hypnodensity)", sec, 1.0)
    rec = _Rec([man, auto, dens], 30.0)
    assert [t.name for t in K.epoch_tracks(rec)] == [man.name, auto.name]
    assert K.default_reference(K.epoch_tracks(rec)) is man
    c = K.Comparison(K.ref_classes(man))
    c.add("Rat1", rec, man, auto)
    assert c.classes() == ["AW", "SWS", "PS"]                                    # QW, Artf jamais scorés : retirés
    m = c.metrics(auto.name, "second")
    assert m["n"] == 25 and m["confusion"] == [[10, 0, 0], [2, 8, 0], [0, 0, 5]]
    sws = m["per_class"]["SWS"]
    assert sws["recall"] == 0.8 and sws["specificity"] == 1.0
    aw = m["per_class"]["AW"]
    assert aw["recall"] == 1.0 and abs(aw["specificity"] - 13 / 15) < 1e-12
    e = c.metrics(auto.name, "epoch")                                            # vote : 3 SWS sur 5 -> SWS
    assert e["n"] == 5 and e["confusion"] == [[2, 0, 0], [0, 2, 0], [0, 0, 1]] and e["kappa"] == 1.0


def test_pool_and_reports():
    man = _track("Manual", [1, 3, 4, 2], 5.0)
    a1 = _track("Auto", [1] * 5 + [3] * 5 + [4] * 5 + [2] * 5, 1.0)
    a2 = _track("Auto", [1] * 5 + [3] * 5 + [3] * 5 + [1] * 5, 1.0)
    c = K.Comparison(K.ref_classes(man))
    c.add("Rat1", _Rec([man, a1], 20.0), man, a1)
    c.add("Rat2", _Rec([man, a2], 20.0), man, a2)
    assert c.recordings() == ["Rat1", "Rat2"] and c.scorings() == ["Auto"]
    assert c.metrics("Auto", "second")["n"] == 40
    assert c.metrics("Auto", "second", "Rat1")["kappa"] == 1.0
    assert c.metrics("Auto", "second", "Rat2")["per_class"]["PS"]["recall"] == 0.0
    md = K.markdown(c, ref_name="Manual")
    assert "| **AW** |" in md and "sensitivity" in md and "Rat2" in md and "per 5 s epoch" in md
    rows = K.csv_text(c).strip().splitlines()
    assert rows[0].startswith("scoring,count,recording,state,kappa")
    assert len(rows) == 1 + 2 * 3 * 4                                            # 2 comptages x (réunis + 2) x 4 états


def test_pdf_report(tmp_path):
    """Le rapport est aussi écrit en PDF (Qt seul) ; tableau large : page en paysage."""
    from PySide6.QtWidgets import QApplication
    from snoopy.plugin import markdown_pdf
    from snoopy.gui import mdpdf
    QApplication.instance() or QApplication([])
    man = _track("Manual", [1, 3, 4, 2], 5.0)
    a1 = _track("Auto", [1] * 5 + [3] * 5 + [4] * 5 + [2] * 5, 1.0)
    c = K.Comparison(K.ref_classes(man))
    c.add("Rat1", _Rec([man, a1], 20.0), man, a1)
    md = K.markdown(c, ref_name="Manual")
    p = tmp_path / "report.pdf"
    assert markdown_pdf(md, str(p), title="Scoring agreement") >= 1
    assert p.read_bytes()[:5] == b"%PDF-" and p.stat().st_size > 5000
    assert mdpdf._max_columns(md) > mdpdf.WIDE_COLUMNS                          # 4 états : 13 colonnes


def test_exp_files_of_folder(tmp_path):
    """Ajouter un dossier : tous les .exp, sous-dossiers compris, sauf Events / Deleted."""
    from snoopy.plugins.scorecompare.dialog import exp_files
    for rel in ("a/Rat1.exp", "a/Events/x.exp", "b/Rat2.exp", "b/Rat2.pysleep", "Rat0.exp", "c/Deleted/y.exp"):
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("")
    got = [os.path.relpath(p, tmp_path).replace("\\", "/") for p in exp_files(str(tmp_path))]
    assert got == ["Rat0.exp", "a/Rat1.exp", "b/Rat2.exp"]


def test_report_format_choice(tmp_path):
    """Enregistrer le rapport : seulement le format choisi (PDF, Markdown, CSV), ou les trois ;
    extension ajoutée si absente ; jamais d'écrasement des fichiers d'à côté."""
    from types import SimpleNamespace
    from snoopy.plugins.scorecompare.dialog import ScoreCompareDialog as D
    man = _track("Hypnogram", [1, 1, 3, 3, 4, 4], 5.0)
    auto = _track("Automatic hypnogram", [1] * 10 + [3] * 10 + [4] * 10, 1.0)
    c = K.Comparison(K.ref_classes(man))
    c.add("Rat1", _Rec([man, auto], 30.0), man, auto)
    fake = SimpleNamespace(cmp=c, _note=lambda: "", ref_name="Hypnogram")
    for kind, ext in (("pdf", ".pdf"), ("md", ".md"), ("csv", ".csv")):
        d = tmp_path / kind
        d.mkdir()
        done = D.write_report(fake, str(d / "rep"), kind)
        assert done == [str(d / ("rep" + ext))] and sorted(os.listdir(d)) == ["rep" + ext]
    d = tmp_path / "all"
    d.mkdir()
    (d / "rep.md").write_text("old", encoding="utf-8")                  # déjà là : gardé, nouveau nom
    done = D.write_report(fake, str(d / "rep.pdf"), "all")
    assert len(done) == 3 and (d / "rep.pdf").read_bytes()[:4] == b"%PDF"
    assert (d / "rep.md").read_text(encoding="utf-8") == "old" and (d / "rep.csv").is_file()
    assert any(p.endswith(".md") and p != str(d / "rep.md") for p in done)
