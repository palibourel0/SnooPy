"""Changement de nom PySleep -> SnooPy : réglages recopiés, anciens modèles de scorage
automatique relisibles, identifiants de format inchangés (fichiers lisibles par les deux)."""
import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def test_settings_migration(tmp_path):
    from PySide6.QtCore import QSettings
    from snoopy.gui.app import migrate_settings
    old = QSettings(str(tmp_path / "old.ini"), QSettings.IniFormat)
    old.setValue("recent", ["D:/a.exp", "D:/b.exp"])
    old.setValue("autoscore/hours", 2.5)
    old.sync()
    new = QSettings(str(tmp_path / "new.ini"), QSettings.IniFormat)
    assert migrate_settings(new, old) == 2
    assert new.value("recent") == ["D:/a.exp", "D:/b.exp"]
    assert float(new.value("autoscore/hours")) == 2.5
    assert old.value("recent") == ["D:/a.exp", "D:/b.exp"]          # anciens réglages gardés
    new.setValue("recent", ["D:/c.exp"])
    assert migrate_settings(new, old) == 0                           # une seule fois
    assert new.value("recent") == ["D:/c.exp"]


def test_old_model_module_names():
    from snoopy.plugins.autoscore import job, scorer
    u = job._ModelUnpickler(io.BytesIO(b""))
    assert u.find_class("pysleep.analysis.autoscore_job", "Model") is job.Model
    assert u.find_class("pysleep.analysis.autoscore", "AutoScorer") is scorer.AutoScorer
    assert u.find_class("pysleep.plugins.autoscore.job", "Model") is job.Model


def test_format_identifiers_unchanged():
    """Les fichiers écrits gardent les identifiants de format de PySleep."""
    from snoopy.gui.session import SUFFIX
    from snoopy.scoring.tracks import FORMAT_TAG
    assert SUFFIX == ".pysleep" and FORMAT_TAG == "PySleep"
