"""Système de plugins : découverte, isolement des erreurs, branchements (menus, traitements,
lecteurs, traductions) et plugin modèle de docs/plugin_template."""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from snoopy import plugin as P  # noqa: E402
from snoopy.core import derived as D  # noqa: E402
from snoopy.gui import i18n  # noqa: E402
from snoopy.gui.pluginmanager import PluginManager  # noqa: E402
from snoopy.io import READERS  # noqa: E402
from snoopy.plugins import BUILTIN  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")

GOOD = '''
from snoopy.plugin import Plugin, Menu
class Good(Plugin):
    id = "good"
    name = "Good"
    translations = {"en": {"Outil bon": "Good tool"}}
    def activate(self, app):
        app.add_action(Menu.TOOLS, "Outil bon", self.run, needs="recording")
        app.add_process("good.double", lambda x, fs, k=2.0: x * k, label=lambda p: f"x{p.get('k', 2):g}")
        app.add_reader(".goodrec", lambda path: None, "Good")
    def run(self, app):
        app.ran = True
'''

BROKEN = '''
from snoopy.plugin import Plugin, Menu
class Broken(Plugin):
    id = "broken"
    def activate(self, app):
        app.add_action(Menu.TOOLS, "Avant l'erreur", lambda app: None)
        app.add_process("broken.op", lambda x, fs: x)
        raise RuntimeError("boum")
'''

FUTURE = '''
from snoopy.plugin import Plugin
class Future(Plugin):
    id = "future"
    api = 99
'''


class _Ctx:
    rec = None
    selected = []


@pytest.fixture
def plugdir(tmp_path, monkeypatch):
    d = tmp_path / "plugins"
    d.mkdir()
    (d / "good.py").write_text(GOOD, encoding="utf-8")
    (d / "broken.py").write_text(BROKEN, encoding="utf-8")
    (d / "future.py").write_text(FUTURE, encoding="utf-8")
    (d / "syntax.py").write_text("def (:\n", encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))       # pas le vrai dossier de l'utilisateur
    monkeypatch.setenv("SNOOPY_PLUGIN_PATH", str(d))
    return d


def _load(disabled=()):
    m = PluginManager(_Ctx())
    m.load_all(disabled=set(disabled))
    return m


def _cleanup(m):
    for op in [k for k in D.PLUGIN_PROCESS if k.startswith(("good.", "broken.", "example."))]:
        D.PLUGIN_PROCESS.pop(op)
        D.PROCESS.discard(op)
    READERS.pop("goodrec", None)


def test_discovery_and_isolation(plugdir):
    m = _load()
    try:
        st = {i.id: i.state for i in m.infos}
        assert st["yousleep"] == "active"                       # plugin fourni
        assert st["good"] == "active"
        assert st["broken"] == "error" and "boum" in next(i for i in m.infos if i.id == "broken").error
        assert st["future"] == "incompatible"
        assert st["syntax"] == "error"
        # le plugin en erreur n'a rien laissé derrière lui
        assert not any(a.plugin == "broken" for a in m.actions)
        assert "broken.op" not in D.PLUGIN_PROCESS and "broken.op" not in D.PROCESS
        # menus
        assert "Hypnogramme YouSleep (.json)…" in [a.label for a in m.actions_for(P.Menu.TRACK_IMPORT)]
        good = [a for a in m.actions_for(P.Menu.TOOLS) if a.plugin == "good"]
        assert good[0] in m.tool_sections()[1]                      # plugin ajouté : partie « Plugins »
        assert [a.label for a in good] == ["Outil bon"]
        api = m.api_for("good")
        assert not m._enabled(good[0], api)                     # needs="recording", rien d'ouvert
        m.run(good[0])
        # traductions
        i18n.set_language("en")
        assert i18n.tr("Outil bon") == "Good tool"
        assert i18n.tr("Hypnogramme YouSleep (.json)…") == "YouSleep hypnogram (.json)…"
        i18n.set_language("fr")
        assert i18n.tr("Outil bon") == "Outil bon"
        # traitement de voie
        x = np.arange(5, dtype=np.float32)
        assert np.allclose(D._apply_process("good.double", {"k": 3.0}, x, 100.0), 3 * x)
        assert D.process_label("good.double", {"k": 3}) == "x3"
        assert D._pad_samples("good.double", {}, 100.0) == 0
        # lecteur
        assert "goodrec" in READERS
    finally:
        i18n.set_language("en")
        _cleanup(m)


def test_disabled(plugdir):
    m = _load(disabled={"good", "yousleep"})
    try:
        st = {i.id: i.state for i in m.infos}
        assert st["good"] == "disabled" and st["yousleep"] == "disabled"
        assert not any(a.plugin in ("good", "yousleep") for a in m.actions)
        assert "goodrec" not in READERS
    finally:
        _cleanup(m)


def test_duplicate_reader_refused(plugdir):
    from snoopy.io import register_reader
    with pytest.raises(ValueError):
        register_reader(".exp", lambda p: None)


def test_template_plugin(tmp_path, monkeypatch):
    """Le plugin modèle fourni aux utilisateurs se charge et ses branchements marchent."""
    import shutil
    d = tmp_path / "plugins"
    shutil.copytree(os.path.join(ROOT, "docs", "plugin_template"), d / "example_plugin")
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("SNOOPY_PLUGIN_PATH", str(d))
    m = _load(disabled=set(BUILTIN))
    try:
        info = next(i for i in m.infos if i.id == "example")
        assert info.state == "active", info.error
        assert [a.menu for a in info.actions] == [P.Menu.SIGNALS, P.Menu.TOOLS]
        assert [c.__name__ for c in m.panels] == ["ExampleViewPanel"]
        x = np.r_[np.zeros(50), -np.ones(100), np.zeros(50)].astype(np.float32)
        y = D._apply_process("example.smoothabs", {"win": 0.1}, x, 100.0)
        assert y.shape == x.shape and abs(y[100] - 1.0) < 1e-6
        assert D.process_label("example.smoothabs", {"win": 0.5}) == "|x| 0.5s"
    finally:
        _cleanup(m)


def test_new_event_track(tmp_path):
    """Un outil crée une nouvelle piste d'événements par l'API (nom unique, rien d'écrasé)."""
    from datetime import datetime
    from test_tracks import _make_rec
    rec = _make_rec(tmp_path, [datetime(2026, 1, 1, 10)], dur_s=60)

    class Ctx:
        selected = []
    Ctx.rec = rec
    m = PluginManager(Ctx())
    api = P.PluginAPI(m, P.Plugin())
    t1 = api.new_event_track("Detected spindle", [P.State(1, "Spindle")])
    t1.add(1.0, 2.0, 1, "p=0.90")
    t2 = api.new_event_track("Detected spindle", [P.State(1, "Spindle")])
    assert t1.name != t2.name and t1.path != t2.path
    assert [(e.start, e.end, e.code) for e in t1.events] == [(1.0, 2.0, 1)]
    assert t1 in rec.tracks and t2 in rec.tracks


def test_requires(tmp_path, monkeypatch):
    """Un plugin dont un plugin requis est absent ou désactivé n'est pas activé (en cascade)."""
    d = tmp_path / "plugins"
    d.mkdir()
    (d / "base_p.py").write_text("from snoopy.plugin import Plugin, Menu\nclass B(Plugin):\n    id = 'base_p'\n"
                                 "    def activate(self, app):\n        app.add_action(Menu.TOOLS, 'B', lambda a: 0)\n",
                                 encoding="utf-8")
    (d / "child_p.py").write_text("from snoopy.plugin import Plugin, Menu\nclass C(Plugin):\n    id = 'child_p'\n"
                                  "    requires = ('base_p',)\n    def activate(self, app):\n"
                                  "        app.add_action(Menu.TOOLS, 'C', lambda a: 0)\n", encoding="utf-8")
    (d / "grand_p.py").write_text("from snoopy.plugin import Plugin\nclass G(Plugin):\n    id = 'grand_p'\n"
                                  "    requires = ('child_p',)\n", encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("SNOOPY_PLUGIN_PATH", str(d))
    m = _load(disabled=set(BUILTIN))
    st = {i.id: i.state for i in m.infos}
    assert st["base_p"] == st["child_p"] == st["grand_p"] == "active"
    m = _load(disabled=set(BUILTIN) | {"base_p"})
    st = {i.id: i.state for i in m.infos}
    assert st["base_p"] == "disabled" and st["child_p"] == "error" and st["grand_p"] == "error"
    assert not [a for a in m.actions if a.plugin in ("base_p", "child_p")]
