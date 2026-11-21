"""Test hors écran des lignes d'aperçu du navigateur (TF, courbe, code couleur).
Rien n'est enregistré dans les fichiers de l'utilisateur.
Usage : python tools/gui_navrows.py <exp> <dossier sortie>"""
import os
import sys
import time

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pysleep.gui import theme  # noqa: E402
from pysleep.gui.mainwindow import MainWindow  # noqa: E402
from pysleep.gui.navrows import NavRow  # noqa: E402

exp, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
app = QApplication([])
theme.apply(app)
ok = lambda c, m: print(("OK   " if c else "ÉCHEC ") + m)  # noqa: E731


def pump(n=20):
    for _ in range(n):
        app.processEvents()


w = MainWindow()
w.resize(1700, 1050)
w.show()
w.save_view = lambda: None            # ne jamais toucher à la vue de l'utilisateur
w.open_file(exp)
pump(40)
ctx, nav = w.ctx, w.nav
nav.set_rows([])                      # partir d'un navigateur sans ligne (vue de l'utilisateur ignorée)
ok("FullTFPanel" not in w.docks, "plus de panneau TF séparé")
L = {l.name: l for l in ctx.lanes}
print("     voies :", ", ".join(L))
eeg = L.get("eegfl") or ctx.lanes[0]
emg = L.get("emg") or ctx.lanes[0]
acc = next((l for n, l in L.items() if "acc" in n.lower()), ctx.lanes[-1])
h0 = nav.height()

r_tf = NavRow(kind="tf", spec=eeg.traces[0].spec, name=eeg.name, height=4, band="stack")
r_tf.tf.update(step=10.0, fmax=30.0)
nav.insert_row(r_tf)
nav.insert_row(NavRow(kind="curve", spec=acc.traces[0].spec, name=acc.name, height=2, color="#9ece6a"))
nav.insert_row(NavRow(kind="color", spec=emg.traces[0].spec, name=emg.name, height=1, cmap="viridis"))
pump()
t1 = time.perf_counter()
while any(rr.job is not None for rr in nav.rows) and time.perf_counter() - t1 < 400:
    pump(2)
    time.sleep(0.05)
pump(30)
print(f"     TF : {time.perf_counter() - t1:.1f} s")
tf, cu, co = nav.rows
ok(tf.tf is not None and len(tf.items) > 3, f"ligne TF dessinée ({len(tf.items)} éléments, bandes empilées)")
ok(cu.data is not None and len(cu.data[0]) > 100, f"courbe {acc.name} : {len(cu.data[0]) if cu.data else 0} points")
ok(co.data is not None and len(co.items) >= 2, f"code couleur {emg.name}")
ok(tf.y1 <= 0 and co.y0 < cu.y0 < tf.y0, "lignes empilées dans l'ordre")
print(f"     hauteur navigateur : {h0} -> {nav.height()} px (min {nav.minimumHeight()})")
ok(nav.maximumHeight() > 10000, "navigateur redimensionnable avec des lignes d'aperçu")
d = w.docks["navigator"]
w.resizeDocks([d], [520], Qt.Vertical)
pump(30)
time.sleep(0.1)
pump(30)
ok(nav._ov_scale > 1.2, f"agrandi : lignes d'aperçu étirées ×{nav._ov_scale:.2f} ({nav.height()} px)")
w.grab().save(os.path.join(out, "navrows.png"))

# zoom du navigateur -> courbe relue plus finement
n_before = cu.data_span
nav.vb.setXRange(ctx.t0 - 3600, ctx.t0 + 3600, padding=0)
pump()
time.sleep(0.25)
pump(30)
ok(cu.data_span != n_before and cu.data_span[1] - cu.data_span[0] < 8000, f"zoom : courbe relue sur {cu.data_span[1] - cu.data_span[0]:.0f} s")
nav.show_all()
pump()

# ---- mesures : puissance de bande, ratio, puissance filtrée
from pysleep.gui.navrows import NavRowDialog  # noqa: E402
spec = eeg.traces[0].spec
nav.set_rows([
    NavRow(kind="curve", spec=spec, name="δ dB", measure="band", fa=["delta", 0.5, 4.0], vscale="db",
           smooth_s=60, height=2).to_json(),
    NavRow(kind="curve", spec=spec, name="θ/δ", measure="ratio", fa=["theta", 6.0, 9.0],
           fb=["delta", 0.5, 4.0], smooth_s=60, height=2, color="#bb9af7").to_json(),
    NavRow(kind="color", spec=emg.traces[0].spec, name="EMG P", measure="fpower", fa=["", 10.0, 40.0],
           fp_method="rms", fp_win=1.0, fp_out="power", vscale="db", height=1, cmap="magma").to_json(),
    NavRow(kind="curve", spec=emg.traces[0].spec, name="EMG Hilb", measure="fpower", fa=["", 10.0, 40.0],
           fp_method="hilbert", fp_out="amp", height=2, color="#f7768e").to_json(),
])
t1 = time.perf_counter()
while (any(rr.job is not None or "index" in rr.status for rr in nav.rows) or ctx.pool.activeThreadCount())         and time.perf_counter() - t1 < 600:
    pump(2)
    time.sleep(0.1)
nav._draw()
pump(20)
print(f"     mesures prêtes en {time.perf_counter() - t1:.1f} s")
for rr in nav.rows:
    d_ = rr.data
    n_ = len(d_[0]) if d_ is not None else 0
    fin_ = np.isfinite(d_[1]).mean() if n_ else 0
    ok(n_ > 100 and fin_ > 0.5, f"{rr.row.name:9s} ({rr.row.measure}) : {n_} points, {100 * fin_:.0f} % finis, "
       f"niveaux {rr.levels()[0]:.3g} … {rr.levels()[1]:.3g}")
w.resizeDocks([d], [460], Qt.Vertical)
pump(30)
w.grab().save(os.path.join(out, "navrows_measures.png"))
# ---- échelle à droite : molette / glisser / double-clic
ok(nav.svb.isVisible() and nav.svb.width() > 50, f"colonne d'échelle visible ({nav.svb.width():.0f} px)")
ok(all(len(rr.sitems) >= 3 or (rr.lbar is not None and len(rr.lbar.lines) == 2) for rr in nav.rows),
   "barre de couleur à 2 poignées (TF / code couleur) ou axe + limites (courbe) pour chaque ligne")
rr = nav.rows[0]                                       # courbe δ
lo0, hi0 = rr.levels()
nav._scale_wheel((rr.y0 + rr.y1) / 2, 120)
lo1, hi1 = rr.levels()
ok(hi1 - lo1 < hi0 - lo0 and rr.row.levels is not None, f"molette : {lo0:.3g}…{hi0:.3g} -> {lo1:.3g}…{hi1:.3g}")
hgt = rr.y1 - rr.y0
nav._scale_drag(rr.y0 + 0.5 * hgt, 0.0, True, False)
nav._scale_drag(rr.y0 + 0.5 * hgt, 0.25 * hgt, False, True)
lo2, hi2 = rr.levels()
ok(abs((hi2 - lo2) - (hi1 - lo1)) < 1e-6 * abs(hi1 - lo1) + 1e-12 and lo2 < lo1, f"glisser : décalé à {lo2:.3g}…{hi2:.3g}")
nav._scale_auto((rr.y0 + rr.y1) / 2)
ok(rr.row.levels is None, "double-clic : limites automatiques")
rc = nav.rows[2]                                       # code couleur EMG
img_before = rc.img
nav._scale_wheel((rc.y0 + rc.y1) / 2, -240)
ok(rc.img is img_before and tuple(np.round(rc.img.levels, 3)) == tuple(np.round(rc.levels(), 3)),
   f"code couleur : niveaux appliqués sans redessiner ({rc.levels()[0]:.3g}…{rc.levels()[1]:.3g})")
pump(5)
w.grab().save(os.path.join(out, "navrows_scale.png"))
dl = NavRowDialog(ctx, None, w)
dl.kind.setCurrentIndex(dl.kind.findData("curve"))
dl.measure.setCurrentIndex(dl.measure.findData("ratio"))
pump()
ok(dl.form.isRowVisible(dl.fb) and dl.form.isRowVisible(dl.tfp) and not dl.form.isRowVisible(dl.scale),
   f"dialogue ratio : bandes A et B + réglages TF ; nom auto « {dl.name.text()} »")
dl.measure.setCurrentIndex(dl.measure.findData("fpower"))
pump()
ok(not dl.form.isRowVisible(dl.fb) and not dl.form.isRowVisible(dl.tfp), f"dialogue puissance filtrée ; nom « {dl.name.text()} »")
# ---- réglages TF cohérents avec la méthode
dt_ = NavRowDialog(ctx, None, w)
dt_.kind.setCurrentIndex(dt_.kind.findData("tf"))
vis = {}
for m_ in ("multitaper", "wavelet", "welch", "superlet"):
    dt_.tfp.method.setCurrentIndex(dt_.tfp.method.findData(m_))
    pump(2)
    vis[m_] = {k for k, sp in dt_.tfp.w.items() if dt_.tfp.form.isRowVisible(sp)}
ok("cycles" in vis["wavelet"] and "cycles" not in vis["multitaper"] and "cycles" not in vis["welch"],
   "cycles d'ondelettes : seulement en ondelettes")
ok("nw" in vis["multitaper"] and "nw" not in (vis["wavelet"] | vis["welch"] | vis["superlet"]) and "tapers" not in vis["multitaper"],
   "NW : seulement en multitaper (tapers automatiques)")
ok("welch_sub" in vis["welch"] and "welch_sub" not in vis["multitaper"] and "win" not in vis["wavelet"],
   "sous-fenêtre : Welch seulement ; fenêtre absente en ondelettes")

# ---- modification d'une ligne en direct (Annuler rétablit)
from pysleep.gui import navigator as NV  # noqa: E402
nav.set_rows([NavRow(kind="curve", spec=acc.traces[0].spec, name=acc.name, height=2, color="#9ece6a").to_json()])
pump(5)
rr0 = nav.rows[0]
seen = {}


def drive(d_):
    d_.kind.setCurrentIndex(d_.kind.findData("color"))
    d_.cmap.setCurrentText("magma")                   # (la hauteur se règle dans Hauteur des lignes…)
    t_ = time.perf_counter()
    while time.perf_counter() - t_ < 1.0:
        pump(2)
        time.sleep(0.02)
    seen["kind"], seen["cmap"] = nav.rows[0].row.kind, nav.rows[0].row.cmap
    return 0                                          # Annuler


NV.run_row_dialog = drive
nav.edit_row(rr0)
ok(seen == {"kind": "color", "cmap": "magma"}, f"modification appliquée en direct pendant le dialogue : {seen}")
ok(rr0.row.kind == "curve" and rr0.row.height == 2, "Annuler : ligne d'origine rétablie")
NV.run_row_dialog = lambda d_: (d_.cmap.setCurrentText("viridis"), d_.kind.setCurrentIndex(d_.kind.findData("color")), 1)[2]
nav.edit_row(rr0)
ok(rr0.row.kind == "color" and rr0.row.cmap == "viridis", "OK : modification conservée")

nav.set_rows([])
pump()
nav.set_rows([r_tf.to_json(), NavRow(kind="curve", spec=acc.traces[0].spec, name=acc.name, height=2).to_json(),
              NavRow(kind="color", spec=emg.traces[0].spec, name=emg.name, height=1).to_json()])
pump(10)

# aller-retour JSON (session)
js = nav.rows_to_json()
nav.set_rows(js)
pump(10)
ok([r.row.kind for r in nav.rows] == ["tf", "curve", "color"] and nav.rows[0].tf is not None,
   "lignes restaurées depuis la session (TF relu depuis le cache)")
tfr = nav.rows[0]
im0 = tfr.img
t_ = time.perf_counter()
nav._scale_wheel((tfr.y0 + tfr.y1) / 2, 120)
ok(tfr.img is im0 and time.perf_counter() - t_ < 0.2, f"TF : limites couleur en {1000 * (time.perf_counter() - t_):.0f} ms, sans recalcul")
nav.move_row(nav.rows[2], -1)
ok([r.row.kind for r in nav.rows] == ["tf", "color", "curve"], "monter une ligne")
nav.remove_row(nav.rows[1])
ok(len(nav.rows) == 2, "supprimer une ligne")
nav.set_rows([])
pump()
ok(nav.minimumHeight() == nav._h and nav.maximumHeight() > 10000,
   f"sans ligne d'aperçu : redimensionnable, au moins sa hauteur naturelle ({nav._h} px)")
ctx.rec._tracks_meta_changed = False
for t in ctx.rec.tracks:
    t.dirty = False
ctx.rec.tracks.clear()
w.save_view = lambda: None            # ne pas toucher à la session de l'utilisateur
