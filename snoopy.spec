# -*- mode: python ; coding: utf-8 -*-
# Version autonome de SnooPy (Windows) : lancer Build_SnooPy.bat
#   -> dist\SnooPy-<version>\SnooPy.exe  (+ dist\SnooPy-<version>-win64.zip)
import os
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

import snoopy

VERSION = snoopy.__version__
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


hidden = (collect_submodules("snoopy")
          + collect_submodules("pyqtgraph", filter=_keep)
          + collect_submodules("scipy.signal")
          + collect_submodules("sklearn.ensemble") + collect_submodules("sklearn.tree")   # scorage automatique
          + ["sklearn.utils._typedefs", "sklearn.utils._heap", "sklearn.utils._sorting",
             "sklearn.utils._vector_sentinel", "sklearn.utils._cython_blas"]
          + ["h5py.defs", "h5py.utils", "h5py.h5ac", "h5py._proxy"]
          + collect_submodules("sklearn.mixture") + collect_submodules("sklearn.decomposition")  # plugins
          + ["scipy.stats", "scipy.ndimage"])                  # externes (scorage non supervisé) : gardés
try:                                        # plugin externe de scorage non supervisé : UMAP (sinon : ACP)
    import umap  # noqa: F401
    hidden += collect_submodules("umap", filter=_keep) + collect_submodules("pynndescent", filter=_keep)
except ImportError:
    print("umap-learn absent : la version autonome proposera l'ACP seule (scorage non supervisé)")

datas = (collect_data_files("pyqtgraph", excludes=["**/examples/**", "**/tests/**"])   # palettes, icônes
         + [(os.path.join("snoopy", "gui", "resources"), os.path.join("snoopy", "gui", "resources")),
            (os.path.join("snoopy", "plugins", "imu3d", "models"),
             os.path.join("snoopy", "plugins", "imu3d", "models")),            # modèles 3D fournis
            ("LICENSE", "."), ("README.md", "."), (os.path.join("docs", "FORMAT.md"), "docs"),
            (os.path.join("docs", "MANUAL.pdf"), "docs"),
            (os.path.join("docs", "MANUAL_en.pdf"), "docs"),                   # Aide ▸ Manuel
            (os.path.join("docs", "PLUGINS.md"), "docs"),                      # guide des plugins
            (os.path.join("docs", "plugin_template", "__init__.py"),
             os.path.join("docs", "plugin_template"))])                        # plugin modèle

a = Analysis(
    ["run_snoopy.py"],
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
    name="SnooPy",
    console=False,                       # application fenêtrée
    icon=os.path.join("snoopy", "gui", "resources", "snoopy.ico"),
    version_info=None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=f"SnooPy-{VERSION}")
