# -*- mode: python ; coding: utf-8 -*-
# Version autonome de PySleep (Windows) : lancer Build_PySleep.bat
#   -> dist\PySleep-<version>\PySleep.exe  (+ dist\PySleep-<version>-win64.zip)
import os
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

import pysleep

VERSION = pysleep.__version__
ROOT = os.path.abspath(".")

# Environnement conda non « activé » (Python lancé directement) : les DLL de Qt, FFmpeg,
# HDF5... sont dans <env>\Library\bin, qui doit être dans le PATH pour que PyInstaller les trouve
_libbin = os.path.join(sys.prefix, "Library", "bin")
if os.path.isdir(_libbin):
    os.environ["PATH"] = _libbin + os.pathsep + os.environ.get("PATH", "")


try:                                        # scorage automatique / micro-éveils : indispensable
    import sklearn.ensemble  # noqa: F401
except ImportError:
    raise SystemExit("scikit-learn manque dans l'environnement pysleep : "
                     "conda env update -n pysleep -f environment.yml")


def _keep(name):
    return not any(x in name for x in (".examples", ".tests", ".jupyter"))


hidden = (collect_submodules("pysleep")
          + collect_submodules("pyqtgraph", filter=_keep)
          + collect_submodules("scipy.signal")
          + collect_submodules("sklearn.ensemble") + collect_submodules("sklearn.tree")   # scorage automatique
          + ["sklearn.utils._typedefs", "sklearn.utils._heap", "sklearn.utils._sorting",
             "sklearn.utils._vector_sentinel", "sklearn.utils._cython_blas"]
          + ["h5py.defs", "h5py.utils", "h5py.h5ac", "h5py._proxy"])

datas = (collect_data_files("pyqtgraph", excludes=["**/examples/**", "**/tests/**"])   # palettes, icônes
         + [(os.path.join("pysleep", "gui", "resources"), os.path.join("pysleep", "gui", "resources")),
            ("LICENSE", "."), ("README.md", "."), (os.path.join("docs", "FORMAT.md"), "docs"),
            (os.path.join("docs", "MANUAL.pdf"), "docs"),
            (os.path.join("docs", "MANUAL_en.pdf"), "docs"),                   # Aide ▸ Manuel
            (os.path.join("docs", "PLUGINS.md"), "docs"),                      # guide des plugins
            (os.path.join("docs", "plugin_template", "__init__.py"),
             os.path.join("docs", "plugin_template"))])                        # plugin modèle

a = Analysis(
    ["run_pysleep.py"],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "PyQt5", "PyQt6", "PySide2", "IPython", "jupyter", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PySleep",
    console=False,                       # application fenêtrée
    icon=os.path.join("pysleep", "gui", "resources", "pysleep.ico"),
    version_info=None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=f"PySleep-{VERSION}")
