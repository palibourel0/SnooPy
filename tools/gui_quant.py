"""Test hors écran de la quantification : 6 sujets synthétiques (2 groupes, 3 jours),
captures de chaque onglet, export CSV. Usage : python tools/gui_quant.py <dossier sortie>"""
import csv
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pysleep.gui import theme  # noqa: E402
from pysleep.gui.context import AppContext  # noqa: E402
from pysleep.plugins.quantif.window import QuantWindow  # noqa: E402
from pysleep.scoring.tracks import EpochTrack, State  # noqa: E402

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
STATES = [State(0, "ND", "0", "#808080"), State(1, "AW", "a", "#f7768e"), State(2, "QW", "q", "#e0af68"),
          State(3, "SWS", "s", "#7aa2f7"), State(4, "REM", "r", "#9ece6a")]
TZ = timezone(timedelta(hours=1))


def synth(seed, frag):
    """Chaîne de Markov par époque (10 s) dont les probabilités dépendent de la phase."""
    rng = np.random.default_rng(seed)
    ep, days = 10, 3
    n = days * 8640
    start = datetime(2026, 3, 2, 8, 0, 0, tzinfo=TZ)
    vals = np.zeros(n, np.int16)
    s = 1
    for i in range(n):
        h = (8 + i * ep / 3600) % 24
        light = 7 <= h < 19
        stay = {1: 0.97, 2: 0.9, 3: 0.985 - frag, 4: 0.95}[s]
        if rng.random() > stay:
            if s in (1, 2):
                s = 3 if rng.random() < (0.7 if light else 0.35) else (2 if s == 1 else 1)
            elif s == 3:
                s = 4 if rng.random() < 0.25 else (2 if rng.random() < 0.5 else 1)
            else:
                s = 1 if rng.random() < 0.6 else 3
        if not light and s == 3 and rng.random() < 0.012:
            s = 1
        vals[i] = s
    vals[rng.integers(0, n - 30):][:30] = 0                      # un trou non scoré
    t = EpochTrack("Hypnogram", STATES, epoch=ep, rate=1)
    t.origin, t.origin_dt = 0.0, start
    t.values = np.repeat(vals, ep)
    return t


app = QApplication([])
theme.apply(app)
ctx = AppContext()
w = QuantWindow(ctx)
w.resize(1600, 950)
w.show()
for k in range(6):
    grp = "WT" if k < 3 else "KO"
    rec = SimpleNamespace(tracks=[synth(k, 0.0 if grp == "WT" else 0.012)], path=f"C:/data/mouse{k + 1}.exp")
    w._add(rec, rec.path)
    w.subj.item(k, 1).setText(grp)
# regroupement : AW + QW -> Wake
for r in range(w.cat.rowCount()):
    lab = w.cat.item(r, 0).text()
    w.cat.item(r, 1).setText({"AW": "Wake", "QW": "Wake", "SWS": "NREM", "REM": "REM"}.get(lab, ""))
w.bin.setCurrentIndex(2)
w.compute()
print(w.status.text())
ok = lambda c, m: print(("OK   " if c else "ÉCHEC ") + m)  # noqa: E731
res = w.res
nrem = {g: np.mean([r["value"] for r in res.summary if r["parameter"] == "pct" and r["period"] == "light"
                    and r["state"] == "NREM" and r["group"] == g]) for g in ("WT", "KO")}
frag = {g: np.mean([r["value"] for r in res.summary if r["parameter"] == "transitions_per_h"
                    and r["period"] == "total" and r["group"] == g]) for g in ("WT", "KO")}
ok(res.settings.order == ["Wake", "NREM", "REM"], f"catégories {res.settings.order}")
print(f"     NREM en phase claire : WT {nrem['WT']:.1f} % / KO {nrem['KO']:.1f} % ; "
      f"transitions/h : WT {frag['WT']:.1f} / KO {frag['KO']:.1f}")
ok(frag["KO"] > frag["WT"], "le groupe KO (plus fragmenté) a plus de transitions")
cz = [r for r in res.cosinor if r["state"] == "NREM"]
ok(all(9 < r["acrophase_h"] < 17 for r in cz), "acrophase du NREM en phase claire : "
   + ", ".join(f"{r['acrophase_h']:.1f} h" for r in cz))
app.processEvents()
for i in range(w.tabs.count()):
    w.tabs.setCurrentIndex(i)
    for _ in range(10):
        app.processEvents()
    w.grab().save(os.path.join(out, f"quant_{i}_{w.tabs.tabText(i).replace(' ', '_')}.png"))
from pysleep.plugins.quantif.stats import export  # noqa: E402
files = export(res, os.path.join(out, "export"), "test")
for k, p in files.items():
    n = sum(1 for _ in open(p, encoding="utf-8")) - 1 if p.endswith(".csv") else 0
    print(f"     {os.path.basename(p):32s} {n} lignes")
rows = list(csv.DictReader(open(files["summary"], encoding="utf-8")))
print("     exemple :", {k: rows[5][k] for k in ("subject", "group", "period", "state", "parameter", "value", "unit")})
