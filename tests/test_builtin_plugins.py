"""Plugins fournis : chacun se charge, déclare ses entrées de menu (au bon endroit) et ses
modules (calcul, fenêtre) s'importent. Une entrée par plugin migré."""
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from snoopy.gui.pluginmanager import PluginManager  # noqa: E402
from snoopy.plugin import Menu  # noqa: E402
from snoopy.plugins import BUILTIN  # noqa: E402

# id -> ([(emplacement, libellé, needs)], modules à importer)
EXPECTED = {
    "quantif": ([(Menu.ANALYSIS, "Quantification des états…", None)], ["stats", "plots", "window"]),
    "statespectrum": ([(Menu.ANALYSIS, "Spectres par état…", "recording")], ["compute", "dialog"]),
    "scorecompare": ([(Menu.ANALYSIS, "Comparer des scorages…", "recording")], ["compare", "dialog"]),
    "autoscore": ([(Menu.TOOLS, "Scorage automatique…", None)], ["scorer", "job", "dialog"]),
    "microarousal": ([(Menu.TOOLS, "Détection des micro-éveils…", None)], ["detect", "dialog"]),
    "unsupervised": ([(Menu.TOOLS, "Scorage non supervisé…", "recording")], ["features", "model", "job", "dialog"]),
    "imucalib": ([(Menu.TOOLS, "Calibration IMU…", None)], ["calib", "dialog"]),
    "videogen": ([(Menu.TOOLS, "Générer une vidéo…", "recording")], ["render", "layout", "dialog"]),
    "artefacts": ([(Menu.TOOLS, "Détection d'artefacts…", "recording")], ["detect", "dialog"]),
    "activity": ([(Menu.TOOLS, "Détection de l'activité…", "recording")], ["detect", "dialog"]),
    "gps": ([], ["dialog", "panel"]),
    "phynitty": ([(Menu.FILE_IMPORT, "Importer (Phynitty : .bin + .cfg)…", None),
                  (Menu.FILE_IMPORT, "Ajouter des fichiers .bin à un .exp…", None)],
                 ["importer", "appendbin", "import_dialog", "append_dialog"]),
    "tdr": ([(Menu.FILE_IMPORT, "Ajouter des données TDR (profondeur, température) à un .exp…", None)],
            ["reader", "importer", "dialog"]),
    "boris": ([(Menu.TRACK_IMPORT, "Projet BORIS (.boris)…", "recording"),
               (Menu.TRACK_IMPORT, "Événements BORIS (.csv)…", "recording")],
              ["project", "project_dialog", "csvrows", "csv_dialog"]),
    "sleepworks": ([(Menu.TRACK_IMPORT, "SleepWorks / NeuroWorks (hypnogramme .csv, événements .txt)…", "recording")],
                   ["reader", "dialog"]),
    "yousleep": ([(Menu.TRACK_IMPORT, "Hypnogramme YouSleep (.json)…", "recording")], ["reader", "dialog"]),
}


class _Ctx:
    rec = None
    selected = []


@pytest.fixture(scope="module")
def manager():
    os.environ.pop("SNOOPY_PLUGIN_PATH", None)
    old = os.environ.get("APPDATA")
    os.environ["APPDATA"] = os.path.join(os.path.dirname(__file__), "__no_user_plugins__")
    try:
        m = PluginManager(_Ctx())
        m.load_all(disabled=set())
    finally:
        if old is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = old
    return m


def test_every_builtin_is_listed():
    assert sorted(BUILTIN) == sorted(EXPECTED), "ajouter le plugin à EXPECTED (et ses tests)"


# menus principaux (add_menu) et panneaux (add_panel) déclarés
OWN = {
    "gps": (["GPS"], ["GpsPanel"]),
}


@pytest.mark.parametrize("pid", sorted(OWN))
def test_builtin_menus_panels(manager, pid):
    menus, panels = OWN[pid]
    assert [m.title for m in manager.menus if m.plugin == pid] == menus
    mod = f"snoopy.plugins.{pid}"
    assert [c.__name__ for c in manager.panels if c.__module__.startswith(mod)] == panels


@pytest.mark.parametrize("pid", sorted(EXPECTED))
def test_builtin_plugin(manager, pid):
    info = next(i for i in manager.infos if i.id == pid)
    assert info.state == "active", info.error
    assert info.source == "builtin"
    acts, modules = EXPECTED[pid]
    assert [(a.menu, a.label, a.needs) for a in info.actions] == acts
    for mod in modules:
        importlib.import_module(f"snoopy.plugins.{pid}.{mod}")


def test_menu_order(manager):
    """Ordre des entrées = ordre de BUILTIN."""
    imp = list(dict.fromkeys(a.plugin for a in manager.actions_for(Menu.TRACK_IMPORT)))
    assert imp == [p for p in BUILTIN if p in imp]


# fenêtres construites hors écran (sans exec) sur un enregistrement synthétique :
# id -> [(module, fabrique(module, ctx))]
DIALOGS = {
    "phynitty": [("import_dialog", lambda m, ctx: m.ImportDialog(None)),
                 ("append_dialog", lambda m, ctx: m.AppendBinDialog("", "", None))],
    "tdr": [("dialog", lambda m, ctx: m.TdrImportDialog(ctx.rec.path, None))],
    "videogen": [("dialog", lambda m, ctx: m.VideoGenDialog(ctx, None))],
    "artefacts": [("dialog", lambda m, ctx: m.ArtefactDialog(ctx, None))],
    "activity": [("dialog", lambda m, ctx: m.ActivityDialog(ctx, None))],
    "autoscore": [("dialog", lambda m, ctx: m.AutoScoreDialog(ctx, None))],
    "quantif": [("window", lambda m, ctx: _no_rec(ctx, lambda: m.QuantWindow(ctx, None)))],
    "microarousal": [("dialog", lambda m, ctx: m.MicroArousalDialog(ctx, None))],
    "scorecompare": [("dialog", lambda m, ctx: m.ScoreCompareDialog(ctx, None))],
}


def _no_rec(ctx, make):
    """Construit une fenêtre sans enregistrement ouvert (celle-ci y ajouterait le sujet)."""
    rec, ctx.rec = ctx.rec, None
    try:
        return make()
    finally:
        ctx.rec = rec


@pytest.fixture(scope="module")
def ctx(tmp_path_factory):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from datetime import datetime
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    sys.path.insert(0, os.path.dirname(__file__))
    from test_tracks import _make_rec
    from snoopy.gui.context import AppContext
    from PySide6.QtCore import QSettings
    st = QSettings("SnooPy", "SnooPy")
    saved = {k: st.value(k) for k in st.allKeys()}          # réglages de l'utilisateur : restaurés
    from PySide6.QtWidgets import QMessageBox
    boxes = {k: getattr(QMessageBox, k) for k in ("warning", "information", "critical", "question")}

    def _modal(*a, **k):                                    # hors écran, un message modal bloquerait
        raise AssertionError(f"message modal pendant le test : {a[1:3]}")
    for k in boxes:
        setattr(QMessageBox, k, staticmethod(_modal))
    c = AppContext()
    c.rec = _make_rec(tmp_path_factory.mktemp("rec"), [datetime(2026, 1, 1, 10)], dur_s=600)
    c._app = app
    yield c
    for k, f in boxes.items():
        setattr(QMessageBox, k, f)
    for k in st.allKeys():
        if k not in saved:
            st.remove(k)
    for k, v in saved.items():
        if st.value(k) != v:
            st.setValue(k, v)


@pytest.mark.parametrize("pid", sorted(DIALOGS))
def test_builtin_dialogs(ctx, pid):
    for mod, make in DIALOGS[pid]:
        d = make(importlib.import_module(f"snoopy.plugins.{pid}.{mod}"), ctx)
        assert d.windowTitle()
        d.deleteLater()


KINDS = {"phynitty": ["import"], "tdr": ["import"], "gps": ["menu", "panel"], "videogen": ["tool"],
         "artefacts": ["tool"], "activity": ["tool"], "autoscore": ["tool"], "microarousal": ["tool"], "unsupervised": ["tool"], "imucalib": ["tool"],
         "quantif": ["analysis"], "statespectrum": ["analysis"], "scorecompare": ["analysis"], "boris": ["import"],
         "sleepworks": ["import"], "yousleep": ["import"]}


def test_builtin_kinds(manager):
    assert {i.id: sorted(i.kinds) for i in manager.infos} == {k: sorted(v) for k, v in KINDS.items()}


def test_plugin_dialog_filter(manager):
    from snoopy.gui.pluginmanager import PluginDialog
    d = PluginDialog(manager)
    visible = lambda: [i.id for r, i in enumerate(manager.infos) if not d.table.isRowHidden(r)]  # noqa: E731
    assert len(visible()) == len(KINDS)
    d.kind_box.setCurrentIndex(d.kind_box.findData("analysis"))
    assert sorted(visible()) == ["quantif", "scorecompare", "statespectrum"]
    d.kind_box.setCurrentIndex(0)
    d.search.setText("gps")
    assert visible() == ["gps"]
    d.reject()
