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
    "imucalib": ([(Menu.TOOLS, "Calibration IMU…", None)], ["calib", "dialog"]),
    "imu3d": ([(Menu.TOOLS, "Orientation 3D (IMU)…", "recording")], ["orientation", "state", "model", "fusion", "panel", "dialog"]),
    "videogen": ([(Menu.TOOLS, "Générer une vidéo…", "recording")], ["render", "layout", "dialog"]),
    "artefacts": ([(Menu.TOOLS, "Détection d'artefacts…", "recording")], ["detect", "dialog"]),
    "activity": ([(Menu.TOOLS, "Détection de l'activité…", "recording")], ["detect", "dialog"]),
    "gps": ([], ["dialog", "panel"]),
    "phynitty": ([(Menu.FILE_IMPORT, "Importer (Phynitty : .bin + .cfg)…", None),
                  (Menu.FILE_ADD, "Ajouter des fichiers .bin à un .exp…", None)],
                 ["importer", "appendbin", "import_dialog", "append_dialog"]),
    "sleepworks": ([(Menu.TRACK_IMPORT, "SleepWorks / NeuroWorks (hypnogramme .csv, événements .txt)…", "recording")],
                   ["reader", "dialog"]),
    "yousleep": ([(Menu.TRACK_IMPORT, "Hypnogramme YouSleep (.json)…", "recording")], ["reader", "dialog"]),
    "csvsignals": ([(Menu.FILE_ADD, "Fichier CSV horodaté (nouveau groupe)…", "recording"),
                    (Menu.FILE_IMPORT, "Fichier CSV → nouvel enregistrement (.exp)…", None)], ["reader", "dialog"]),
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


def test_tools_by_type(manager):
    """Menu Outils : une partie par type, aucun outil fourni dans « Autres » ni dans « Plugins »."""
    parts, added = manager.tool_sections()
    assert {c: [a.plugin for a in acts] for c, acts in parts.items()} == {
        "scoring": ["autoscore"], "detection": ["artefacts", "activity", "microarousal"],
        "sensors": ["imucalib", "imu3d"], "video": ["videogen"]}
    assert added == []


# fenêtres construites hors écran (sans exec) sur un enregistrement synthétique :
# id -> [(module, fabrique(module, ctx))]
DIALOGS = {
    "phynitty": [("import_dialog", lambda m, ctx: m.ImportDialog(None)),
                 ("append_dialog", lambda m, ctx: m.AppendBinDialog("", "", None))],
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


KINDS = {"phynitty": ["import"], "gps": ["menu", "panel"], "videogen": ["tool"],
         "artefacts": ["tool"], "activity": ["tool"], "autoscore": ["tool"], "microarousal": ["tool"], "imucalib": ["tool"],
         "imu3d": ["panel", "process", "tool"],
         "quantif": ["analysis"], "statespectrum": ["analysis"], "scorecompare": ["analysis"],
         "sleepworks": ["import"], "yousleep": ["import"],
         "csvsignals": ["import"]}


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


def test_autoscore_last_trained_model(ctx, tmp_path):
    """Le dernier modèle appris est gardé dans le cache : bouton « Dernier modèle appris »."""
    import numpy as np
    from snoopy.plugins.autoscore import dialog as Dg, job as J
    from test_autoscore import STATES
    d = Dg.AutoScoreDialog(ctx, None, cache_dir=str(tmp_path))
    assert not d.b_last.isEnabled() and d.model is None
    names = ["f0", "f1", "dev_move_1s", "dev_emg_1s"]
    y = np.repeat([0, 1, 2, 3], 100)
    X = np.random.default_rng(0).normal(size=(len(y), 4)) * 0.3
    X[:, 0] += y
    m = J.Model(["AW", "QW", "SWS", "PS"], [(s.code, s.label, s.key, s.color) for s in STATES], 0,
                dict(J.DEFAULT_RULES, n_trees=10, qw="learnt"), names, has_acc=True).fit([X], [y])
    J.save_last_model(m, d.last_path)
    d._update_last()
    assert d.b_last.isEnabled()
    d.b_last.click()
    assert d.model is not None and d.model.classes == m.classes and d.r_load.isChecked()
    assert d.model.info.get("last") and not d.model.info.get("path")
    d.deleteLater()
