"""Test de l'import Phynitty sur l'exemple (dialogue hors écran, fichiers non déplacés)."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pysleep.gui import theme  # noqa: E402
from pysleep.plugins.phynitty.import_dialog import ImportDialog  # noqa: E402
from pysleep.io import open_recording  # noqa: E402

src, out_dir = sys.argv[1], sys.argv[2]
os.makedirs(out_dir, exist_ok=True)
app = QApplication([])
theme.apply(app)
d = ImportDialog()
d.folder.setText(src)
d._folder_changed()
print("cfg détecté :", os.path.basename(d.cfg.text()))
print("groupes :", [d.table.item(r, 0).text() + " " + d.table.item(r, 1).text() + " " + d.table.item(r, 4).text()
                    for r in range(d.table.rowCount())])
print("avertissements :", d.warn.text() or "aucun")
before = sorted(os.listdir(src))
out_exp = os.path.join(out_dir, "PA_import.exp")
if os.path.exists(out_exp):
    os.remove(out_exp)                       # sinon le dialogue demande s'il faut remplacer
d.out.setText(out_exp)
d.hyp.setChecked(True)
d._do()
print("exp créé :", d.result_path, "| dossier source inchangé :", sorted(os.listdir(src)) == before)

imp = open_recording(d.result_path)
ref = open_recording(os.path.join(src, "PA wake v2.exp"))
print(imp.summary())
for name in ("D1", "M12", "embedded", "AccX Onboard", "GyroZ Onboard", "IR_L"):
    a, b = imp.channel(name), ref.channel(name)
    s0 = int(3600 * a.fs)
    print(f"  {name:14s} identique à la référence : {np.array_equal(a.read(s0, s0 + 1000), b.read(s0, s0 + 1000))}")
print("hypnogramme :", [(t.name, t.epoch, f"{t.files[0].tstart:%H:%M:%S}") for t in imp.tracks])
