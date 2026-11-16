"""Validation croisée sur l'exemple PA : EXP v2 (bruts) vs EXP v1 (fusionné) vs EDF,
puis construction + contrôle de la pyramide."""
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pysleep.io import open_recording  # noqa: E402
from pysleep.core import Pyramid, query  # noqa: E402

B = sys.argv[1] if len(sys.argv) > 1 else r"Exemple\PA sleep\PA_2026-10-25_11-09-00-880"
v1 = open_recording(os.path.join(B, "MergedBin", "PA wake.exp"))
v2 = open_recording(os.path.join(B, "PA wake v2.exp"))
edf = open_recording(os.path.join(B, "PA wake.edf"))

S0 = 1_000_000          # on teste au milieu du fichier
N = 256 * 60

print("== v2 (bruts) vs v1 (fusionné, tout ré-échantillonné à 256 Hz)")
for name in ["D1", "M12", "embedded", "light", "AccX Onboard", "MagnZ Onboard", "IR_L", "GREEN_R"]:
    a, b = v2.channel(name), v1.channel(name)
    r = int(b.fs / a.fs)                         # facteur de sur-échantillonnage du fusionné
    s = S0 // r
    ya = a.read(s, s + N // r)
    yb = b.read(s * r, s * r + N)[::r]           # échantillons d'origine (interp1 exacte)
    err = np.max(np.abs(ya - yb))
    q = abs(b.scale)                             # pas de quantification du fusionné
    print(f"  {name:14s} fs {a.fs:5g}  max|diff| = {err:.3g}  (pas int16 fusionné {q:.3g})  "
          f"{'OK' if err <= q * 0.51 + 1e-9 else 'ÉCART'}")

print("== EDF vs v2 (D1, unités : EDF µV, EXP V)")
a, e = v2.channel("D1"), edf.channel("D1")
ya = a.read(S0, S0 + N).astype(np.float64) * 1e6
best = None
for lag in range(-512, 513):
    ye = e.read(S0 + lag, S0 + lag + N).astype(np.float64)
    c = np.corrcoef(ya, ye)[0, 1]
    if best is None or c > best[1]:
        best = (lag, c, ye)
lag, c, ye = best
k = np.dot(ya, ye) / np.dot(ya, ya)
print(f"  décalage EDF = {lag} échantillons ({lag / 256 * 1000:.0f} ms), corr = {c:.6f}, gain EDF/EXP = {k:.4f}")
print(f"  (début EXP {v2.start}, début EDF {edf.start})")

print("== Pyramide")
for g in v2.groups + edf.groups[:1]:
    p = Pyramid(g)
    t = time.perf_counter()
    was = p.ready
    p.build()
    print(f"  {g.name:8s} {'cache' if was else 'calculée'} en {time.perf_counter() - t:.2f} s, "
          f"niveaux {p.blocks}, dossier {p.dir}")

g = v2.groups[0]
p = Pyramid(g)
ch = g.channels[0]
for (t0, t1) in [(0, 10), (100, 400), (3600, 7200), (0, v2.duration)]:
    t = time.perf_counter()
    for _ in range(20):
        r = query(ch, t0, t1, 1800, p)
    dt = (time.perf_counter() - t) / 20 * 1000
    msg = f"  vue {t1 - t0:8.0f} s : mode {r['mode']}, {len(r['x'])} pts, {dt:.2f} ms/voie"
    if r["mode"] == "env":   # contrôle : min/max global de la vue == brut
        s0, s1 = int(t0 * ch.fs), int(t1 * ch.fs)
        raw = ch.read(s0, s1)
        msg += f"  min {r['ymin'].min():.3g}/{raw.min():.3g} max {r['ymax'].max():.3g}/{raw.max():.3g}"
    print(msg)
