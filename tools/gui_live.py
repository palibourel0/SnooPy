"""Test hors écran : réglages en direct des voies TF et des voies de bande,
échelles Y à droite. Rien n'est enregistré dans les fichiers de l'utilisateur.
Usage : python tools/gui_live.py <exp> <dossier sortie>"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PySide6.QtWidgets import QApplication  # noqa: E402

from pysleep.gui import livedlg, theme  # noqa: E402
from pysleep.gui import process as P  # noqa: E402
from pysleep.gui.mainwindow import MainWindow  # noqa: E402

exp, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
app = QApplication([])
theme.apply(app)
ok = lambda c, m: print(("OK   " if c else "ÉCHEC ") + m)  # noqa: E731


def pump(n=20, sleep=0.0):
    for _ in range(n):
        app.processEvents()
        if sleep:
            time.sleep(sleep)


w = MainWindow()
w.resize(1700, 1050)
w.show()
w.save_view = lambda: None                 # ne pas toucher à la session de l'utilisateur
w.open_file(exp)
pump(40)
ctx, tv = w.ctx, w.trace
L = {l.name: l for l in ctx.lanes}
eeg = L.get("eegfl") or ctx.lanes[0]
tv.set_window(30)
ctx.set_view(36000, 36030)
pump()

dialogs = []
livedlg.run_dialog = lambda d: dialogs.append(d) or 0      # le test pilote le dialogue lui-même

# ---- TF de voie : création + réglages en direct
n0 = len(ctx.lanes)
P.add_tf(ctx, [eeg], w, tv)
d = dialogs.pop()
lane = next(l for l in ctx.lanes if l.mode == "tf" and l.name == f"TF {eeg.name}")
ok(len(ctx.lanes) == n0 + 1, "voie TF créée immédiatement (avant OK)")
pump(30, 0.02)
key0 = tv._tf_key(lane)
ok(set(d.tfp.visible_keys()) >= {"win", "step", "nw"} and "cycles" not in d.tfp.visible_keys(),
   f"MTT : {d.tfp.visible_keys()}")
d.tfp.w["step"].setValue(0.5)
pump(30, 0.02)
ok(lane.tf["step"] == 0.5, "pas temporel MTT appliqué en direct")
d.tfp.w["fmax"].setValue(20.0)
pump(30, 0.02)                                             # délai de 350 ms écoulé
ok(lane.tf["fmax"] == 20.0 and tv._tf_key(lane) != key0, "f max changé -> appliqué et TF relancé sans OK")
d.tfp.method.setCurrentIndex(d.tfp.method.findData("wavelet"))
pump(30, 0.02)
vk = d.tfp.visible_keys()
ok(lane.tf["method"] == "wavelet" and "win" not in vk and "nw" not in vk and "cycles" in vk
   and d.tfp.form.isRowVisible(d.tfp.wavelet), f"ondelettes (Morlet) : {vk}")
d.tfp.wavelet.setCurrentIndex(d.tfp.wavelet.findData("paul"))
pump(30, 0.02)
vk = d.tfp.visible_keys()
ok(lane.tf["wavelet"] == "paul" and "order" in vk and "cycles" not in vk, f"ondelette de Paul : {vk}")
d.tfp.method.setCurrentIndex(d.tfp.method.findData("superlet"))
pump(30, 0.02)
vk = d.tfp.visible_keys()
ok(lane.tf["method"] == "superlet" and {"cycles", "sl_order"} <= set(vk) and not d.tfp.form.isRowVisible(d.tfp.wavelet),
   f"superlets : {vk}")
t_ = time.perf_counter()
while tv.tf_pending and time.perf_counter() - t_ < 60:
    pump(2, 0.02)
ok(lane.uid in tv.tf and tv.tf[lane.uid]["P"].size > 0, f"TF superlets calculé ({time.perf_counter() - t_:.1f} s)")
d.cmap.setCurrentText("viridis")
pump(5)
ok(lane.tf["cmap"] == "viridis", "palette appliquée en direct")
d.reject()
pump()
ok(lane not in ctx.lanes and len(ctx.lanes) == n0, "Annuler sur une nouvelle voie TF : voie retirée")

P.add_tf(ctx, [eeg], w, tv)
d = dialogs.pop()
d.accept()
lane = next(l for l in ctx.lanes if l.mode == "tf" and l.name == f"TF {eeg.name}")
P.edit_tf(ctx, [lane], w, tv)
d = dialogs.pop()
d.tfp.w["fmin"].setValue(2.0)
pump(30, 0.02)
ok(lane.tf["fmin"] == 2.0, "réglages d'une voie TF existante appliqués en direct")
d.reject()
pump()
ok(lane.tf["fmin"] == 0.5, "Annuler : réglages d'origine rétablis")

# ---- voie de bande : bande, méthode, lissage, affichage
new = P.band_amplitude(ctx, [eeg], ("delta", 0.5, 4.0), parent=w, dialog=True)
d = dialogs.pop()
bl = new[0]
ok(livedlg.is_band_lane(bl), f"voie de bande créée : {bl.name}")
ok(not hasattr(d, "smooth"), "plus de « Lissage » séparé (fenêtre glissante Hilbert / RMS)")
d.band.preset.setCurrentIndex(next(i for i in range(d.band.preset.count())
                                   if (d.band.preset.itemData(i) or [""])[0] == "theta"))
pump(30, 0.02)
info = livedlg.parse_band_spec(bl.traces[0].spec)
ok(info["f1"] >= 4 and "theta" in bl.name, f"bande changée en direct : {info['f1']:g}–{info['f2']:g} Hz, nom « {bl.name} »")
d.win.setValue(0.25)
pump(30, 0.02)
info = livedlg.parse_band_spec(bl.traces[0].spec)
ok(info["method"] == "hilbert" and info["win"] == 0.25, "Hilbert : fenêtre glissante 0,25 s")
d.method.setCurrentIndex(d.method.findData("rms"))
d.win.setValue(0.5)
pump(30, 0.02)
info = livedlg.parse_band_spec(bl.traces[0].spec)
ok(info["method"] == "rms" and info["win"] == 0.5, "RMS 0,5 s appliquée")
d.mode.setCurrentIndex(1)
d.cmap.setCurrentText("viridis")
pump(10)
ok(bl.mode == "map" and bl.cmap == "viridis" and d.form.isRowVisible(d.cmap), "affichage en code couleur (viridis)")
pump(30, 0.03)
w.grab().save(os.path.join(out, "live_band.png"))
d.accept()
P.edit_band(ctx, [bl], w)
d = dialogs.pop()
d.mode.setCurrentIndex(0)
pump(5)
ok(bl.mode == "line", "réglages de la bande rouverts : retour en courbe")
d.reject()
ok(bl.mode == "map", "Annuler : affichage d'origine rétabli")
items = []


def walk(m):
    for a in m.actions():
        if a.menu():
            walk(a.menu())
        elif a.text():
            items.append(a.text())


from pysleep.gui.lanes import build_menu  # noqa: E402
pm = next(a.menu() for a in build_menu(ctx, [eeg], w, tv).actions() if a.menu() and a.text() in ("Process", "Traitement"))
names = [a.text() for a in pm.actions() if a.text()]
ok(names in (["Filter…", "Band power…", "Time-frequency…"], ["Filtre…", "Puissance de bande…", "Temps-fréquence…"])
   and not any(a.menu() for a in pm.actions()), f"menu Process d'une voie : {names}")
# Band power… sur une voie brute : nouvelle voie en puissance (µV²) ; sur une voie de bande : ses réglages
n1 = len(ctx.lanes)
P.band_power(ctx, [eeg], w)
d = dialogs.pop()
bp = d.lanes[0]
info = livedlg.parse_band_spec(bp.traces[0].spec)
ok(len(ctx.lanes) == n1 + 1 and info["power"] and bp.unit.endswith("²"), f"Band power… : nouvelle voie {bp.name} en {bp.unit}")
from pysleep.gui.display import fmt_amp  # noqa: E402
print("      échelle :", fmt_amp(2.5e-10, bp.unit), "|", fmt_amp(3e-9, bp.unit))
d.out.setCurrentIndex(1)
pump(5)
ok(not livedlg.parse_band_spec(bp.traces[0].spec)["power"] and not bp.unit.endswith("²"), "sortie Amplitude appliquée en direct")
d.accept()
P.band_power(ctx, [bp], w)
d = dialogs.pop()
ok(d.lanes == [bp] and len(ctx.lanes) == n1 + 1, "Band power… sur une voie de bande : ouvre ses réglages")
d.reject()

# ---- power spectrum : mêmes réglages que le TF
sp = w.docks["SpectrumPanel"].widget()
w.show_panel("SpectrumPanel")
ctx.set_selected([eeg])
pump(10, 0.03)
sp.update_psd()
n0_ = len(sp.curve.getData()[0] if sp.curve.getData()[0] is not None else [])
sd = []
livedlg.run_dialog = lambda d_: sd.append(d_) or 0
sp._settings()
dd = sd.pop()
dd.tfp.method.setCurrentIndex(dd.tfp.method.findData("wavelet"))
pump(30, 0.02)
xs = sp.curve.getData()[0]
ok(sp.params["method"] == "wavelet" and xs is not None and len(xs) > 10 and "step" not in dd.tfp.visible_keys(),
   f"power spectrum en ondelettes, en direct ({len(xs)} fréquences ; pas masqué)")
dd.reject()
pump(5)
ok(sp.params["method"] != "wavelet", "Annuler : réglages du spectre rétablis")
livedlg.run_dialog = lambda d: dialogs.append(d) or 0

from pysleep.gui import display as DSP  # noqa: E402
DSP.set_amp_prefix("µ")
tv._ticks()
mu = [t for _y, t in tv.raxis._tickLevels[0]]
DSP.set_amp_prefix(None)
tv._ticks()
ok(all(("µV" in t) for t in mu if "V" in t) and any("µV" in t for t in mu), f"unité imposée µV : {mu[:4]}")

# ---- échelles Y à droite
pump(20, 0.02)
ticks = tv.raxis._tickLevels[0] if tv.raxis._tickLevels else []
nvis = len(ctx.visible_lanes())
ok(len(ticks) >= nvis, f"échelle Y : {len(ticks)} étiquettes pour {nvis} voies visibles ; largeur {tv.raxis.width():.0f} px")
from PySide6.QtGui import QFontMetrics  # noqa: E402
fm = QFontMetrics(tv.raxis.style.get("tickFont") or tv.font())
too_wide = [t for _y, t in ticks if fm.horizontalAdvance(t) + 8 > tv.raxis.width()]
ok(not too_wide, f"toutes les étiquettes tiennent dans l'axe {too_wide}")
print("     ", [t for _y, t in ticks][:8])
w.grab().save(os.path.join(out, "live_scales.png"))
ctx.rec._tracks_meta_changed = False
for t in ctx.rec.tracks:
    t.dirty = False
ctx.rec.tracks.clear()
