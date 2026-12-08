"""Frontière de l'API des plugins : un plugin n'importe de SnooPy que `snoopy.plugin`
(+ ses propres modules et ceux des plugins qu'il déclare dans `requires`).

Les plugins « du cœur » (CORE_INTERNAL) réutilisent la chaîne de calcul ou les formats
internes et restent dans le dépôt SnooPy : ils sont exemptés. Tous les autres doivent
pouvoir vivre dans un dépôt séparé ; ce test empêche qu'ils dépendent de l'interne."""
import ast
import importlib
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import snoopy.plugin as API  # noqa: E402
from snoopy.plugins import BUILTIN  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..", "snoopy", "plugins")

# plugins qui restent dans SnooPy et peuvent importer l'interne (chaîne de vigilance commune,
# formats .exp / .bin, panneau carte, rendu des voies)
CORE_INTERNAL = {"autoscore", "microarousal", "unsupervised", "phynitty", "gps", "statespectrum",
                 "videogen"}


def _requires(pid):
    mod = importlib.import_module(f"snoopy.plugins.{pid}")
    req = set()
    for v in vars(mod).values():
        if isinstance(v, type) and issubclass(v, API.Plugin) and v is not API.Plugin:
            req |= set(v.requires)
    return req


def _imports(path, package):
    """Modules SnooPy importés par un fichier (imports relatifs résolus)."""
    tree = ast.parse(open(path, encoding="utf-8").read(), path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield node.lineno, a.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split(".")[: len(package.split(".")) - node.level + 1]
                base = ".".join(parts + ([node.module] if node.module else []))
            else:
                base = node.module or ""
            yield node.lineno, base


@pytest.mark.parametrize("pid", sorted(set(BUILTIN) - CORE_INTERNAL))
def test_plugin_imports_only_public_api(pid):
    allowed = {f"snoopy.plugins.{p}" for p in {pid} | _requires(pid)}
    bad = []
    folder = os.path.join(ROOT, pid)
    for dirpath, _dirs, files in os.walk(folder):
        for f in files:
            if not f.endswith(".py"):
                continue
            rel = os.path.relpath(os.path.join(dirpath, f), ROOT)[:-3].replace(os.sep, ".")
            package = "snoopy.plugins." + (rel[:-9] if rel.endswith(".__init__") else rel.rsplit(".", 1)[0])
            for line, mod in _imports(os.path.join(dirpath, f), package):
                if not (mod == "snoopy" or mod.startswith("snoopy.")):
                    continue
                if mod == "snoopy.plugin" or any(mod == a or mod.startswith(a + ".") for a in allowed):
                    continue
                bad.append(f"{rel}.py:{line}: {mod}")
    assert not bad, "imports internes (passer par snoopy.plugin) :\n" + "\n".join(bad)


def test_public_names_resolve():
    for name in API.__all__:
        assert getattr(API, name) is not None, name


# ---------------------------------------------------------------- installation depuis un .zip
def _zip(path, files):
    import zipfile
    with zipfile.ZipFile(path, "w") as z:
        for n, text in files.items():
            z.writestr(n, text)
    return path


def test_install_zip_repo_archive(tmp_path):
    """Archive d'un dépôt GitHub : un dossier englobant, plusieurs plugins, tests et docs ignorés ;
    une version déjà installée est mise de côté, pas supprimée."""
    from snoopy.gui.pluginmanager import install_zip, zip_plugins
    z = _zip(tmp_path / "repo.zip", {
        "snoopy.plugin-main/README.md": "x",
        "snoopy.plugin-main/spindles/__init__.py": "V = 2",
        "snoopy.plugin-main/spindles/compute.py": "",
        "snoopy.plugin-main/other/__init__.py": "",
        "snoopy.plugin-main/tests/__init__.py": "",
        "snoopy.plugin-main/tests/test_x.py": "",
    })
    assert sorted(zip_plugins(str(z))) == ["other", "spindles"]
    dest = tmp_path / "SnooPy" / "plugins"
    (dest / "spindles").mkdir(parents=True)
    (dest / "spindles" / "__init__.py").write_text("V = 1")
    done, replaced = install_zip(str(z), str(dest), only=["spindles"])
    assert done == ["spindles"] and replaced == ["spindles"]
    assert (dest / "spindles" / "__init__.py").read_text() == "V = 2"
    assert (dest / "spindles" / "compute.py").exists() and not (dest / "other").exists()
    kept = list((tmp_path / "SnooPy" / "plugins_backup").iterdir())
    assert len(kept) == 1 and (kept[0] / "__init__.py").read_text() == "V = 1"


def test_install_zip_single_file_and_unsafe(tmp_path):
    from snoopy.gui.pluginmanager import install_zip, zip_plugins
    z = _zip(tmp_path / "one.zip", {"mini.py": "X = 1"})
    dest = tmp_path / "plugins"
    assert install_zip(str(z), str(dest)) == (["mini"], [])
    assert (dest / "mini.py").read_text() == "X = 1"
    bad = _zip(tmp_path / "bad.zip", {"../evil/__init__.py": ""})
    with pytest.raises(ValueError):
        zip_plugins(str(bad))


def test_uninstall_plugin_moves_to_backup(tmp_path):
    """Désinstaller : le plugin est déplacé dans plugins_backup (rien n'est supprimé) ; refusé hors du
    dossier d'installation (plugin fourni, dossier de développement)."""
    from snoopy.gui.pluginmanager import uninstall_plugin
    dest = tmp_path / "SnooPy" / "plugins"
    (dest / "imu3d").mkdir(parents=True)
    (dest / "imu3d" / "__init__.py").write_text("V = 3")
    (dest / "mini.py").write_text("X = 1")
    kept = uninstall_plugin(str(dest / "imu3d"), allowed=[str(dest)])
    assert not (dest / "imu3d").exists() and open(os.path.join(kept, "__init__.py")).read() == "V = 3"
    assert os.path.dirname(kept) == str(tmp_path / "SnooPy" / "plugins_backup") and "_uninstalled" in kept
    kept = uninstall_plugin(str(dest / "mini.py"), allowed=[str(dest)])
    assert kept.endswith("_uninstalled.py") and not (dest / "mini.py").exists()
    dev = tmp_path / "dev" / "imu3d"
    dev.mkdir(parents=True)
    with pytest.raises(ValueError):
        uninstall_plugin(str(dev), allowed=[str(dest)])
    assert dev.exists()


# ---------------------------------------------------------------- voie à plusieurs entrées (add_combine)
def test_combine_channel_from_plugin(tmp_path):
    import numpy as np
    from datetime import datetime, timedelta, timezone

    from snoopy.core.derived import DerivedFactory, register_combine
    from snoopy.io.exp import format_tstart, load_exp, write_exp_v2
    from snoopy.plugin import CombineDef

    np.c_[np.arange(100.0), 2 * np.arange(100.0)].astype("<f4").tofile(tmp_path / "a.bin")
    t0 = datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=1)))
    write_exp_v2(str(tmp_path / "t.exp"), [{"Name": "G", "SamplingRate": 10, "AcquisitionType": "float32",
                                            "NbChan": 2, "Files": [{"FileName": "a.bin", "TStart": format_tstart(t0),
                                                                    "Duration": 10000}],
                                            "Channels": [{"Name": "x", "Unit": "g"}, {"Name": "y", "Unit": "g"}]}])
    rec = load_exp(str(tmp_path / "t.exp"))
    undo = register_combine(CombineDef("test.wsum", lambda ys, fs, k=1.0, **p: ys[0] + k * ys[1],
                                       label=lambda p, names: f"wsum({','.join(names)})", unit="°"))
    try:
        spec = {"op": "test.wsum", "args": [{"op": "ch", "key": "G/x"}, {"op": "ch", "key": "G/y"}], "p": {"k": 0.5}}
        ch = DerivedFactory(rec).channel(spec)
        assert ch.name == "wsum(x,y)" and ch.unit == "°"
        assert np.allclose(np.asarray(ch.read(10, 20)).ravel(), 2 * np.arange(10, 20))
    finally:
        undo()
    from snoopy.core.derived import COMBINE
    assert "test.wsum" not in COMBINE

    # index=True : la fonction reçoit aussi le premier échantillon lu (s0) et le pas de décimation
    seen = []

    def where(ys, fs, s0=None, step=None, **p):
        seen.append((s0, step))
        return s0 + step * np.arange(len(ys[0]), dtype=float)

    undo = register_combine(CombineDef("test.where", where, index=True))
    try:
        ch = DerivedFactory(rec).channel({"op": "test.where", "args": [{"op": "ch", "key": "G/x"}], "p": {}})
        assert np.allclose(np.asarray(ch.read(30, 40)).ravel(), np.arange(30, 40))
        assert seen[-1] == (30, 1)
    finally:
        undo()


def test_cache_dir(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from snoopy.plugin import PluginAPI as App
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    app = App.__new__(App)
    app._plugin = SimpleNamespace(id="demo")
    d = app.cache_dir()
    assert d == str(tmp_path / "PySleep" / "cache" / "plugins" / "demo") and (tmp_path / "PySleep").is_dir()
