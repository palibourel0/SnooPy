"""Test hors écran : banque de filtres, plage d'origine, menus, scorage (EXP v2 et EDF).
Travaille sur des données synthétiques. Usage : python tools/gui_scoring.py <dossier de travail>"""
import os
import shutil
import sys
import time
from datetime import datetime, timedelta, timezone

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from snoopy.gui import theme  # noqa: E402
from snoopy.gui.filterbank import FilterChainDialog  # noqa: E402
from snoopy.gui.mainwindow import MainWindow  # noqa: E402
from snoopy.io.exp import format_tstart, load_exp, write_exp_v2  # noqa: E402
from snoopy.scoring import State  # noqa: E402

work = sys.argv[1]
shutil.rmtree(work, ignore_errors=True)
os.makedirs(os.path.join(work, "Bin"))
FS, DUR = 128, 2 * 3600
t = np.arange(FS * DUR) / FS
rng = np.random.default_rng(0)
eeg = 3000 * np.sin(2 * np.pi * 10 * t) * (np.sin(2 * np.pi * t / 600) > 0) + 2000 * rng.standard_normal(len(t))
data = np.stack([eeg, eeg[::-1], 8000 + 0 * t, 4000 * np.sin(2 * np.pi * 0.2 * t)], 1).astype("<i2")
data.tofile(os.path.join(work, "Bin", "rec.bin"))
start = datetime(2026, 11, 1, 22, 0, 7, 300000).astimezone()
exp = os.path.join(work, "synth.exp")
write_exp_v2(exp, [{"Name": "Ephy", "SamplingRate": FS, "AcquisitionType": "int16", "NbChan": 4,
                    "Files": [{"FileName": os.path.join("Bin", "rec.bin"), "TStart": format_tstart(start)}],
                    "Channels": [{"Name": n, "Unit": "V", "AcquisitionRangeMax": 0.0128}
                                 for n in ("EEG1", "EEG2", "EMG", "RESP")]}])

# petit EDF (2 voies, 100 Hz, 10 min)
edf = os.path.join(work, "small.edf")
ns, nrec, n = 2, 600, 100
hdr = (f"{'0':<8}{'X X X X':<80}{'Startdate X X X X':<80}{'01.11.26':8}{'22.00.00':8}{256 * (ns + 1):<8}"
       f"{'':<44}{nrec:<8}{'1':<8}{ns:<4}")
lab = "".join(f"{x:<16}" for x in ("EEG1", "EMG"))
ext = lab + " " * 80 * ns + "".join(f"{'uV':<8}" for _ in range(ns)) + "".join(f"{'-3200':<8}" for _ in range(ns)) \
    + "".join(f"{'3200':<8}" for _ in range(ns)) + "".join(f"{'-32768':<8}" for _ in range(ns)) \
    + "".join(f"{'32767':<8}" for _ in range(ns)) + " " * 80 * ns + "".join(f"{n:<8}" for _ in range(ns)) + " " * 32 * ns
with open(edf, "wb") as f:
    f.write((hdr + ext).encode("latin1"))
    sig = (1000 * rng.standard_normal((nrec, ns, n))).astype("<i2")
    f.write(sig.tobytes())

app = QApplication(sys.argv)
theme.apply(app)

# réglages de l'utilisateur touchés par ce test (fichiers récents...) : restaurés à la fin
import atexit  # noqa: E402

from PySide6.QtCore import QSettings  # noqa: E402

_KEYS = ("recent", "last_dir", "score/autosave", "recent_layouts")
_st = QSettings("SnooPy", "SnooPy")
_saved = {k: _st.value(k) for k in _KEYS}


@atexit.register
def _restore_settings():
    for k, v in _saved.items():
        if v is None:
            _st.remove(k)
        else:
            _st.setValue(k, v)
    _st.sync()


def pump(k=10):
    for _ in range(k):
        app.processEvents()


def settle(w, limit=30):
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < limit and (any(not p.ready for p in w.ctx.pyramids.values()) or w.trace.tf_pending):
        pump(2)
        time.sleep(0.02)
    pump(20)


w = MainWindow()
w.resize(1600, 950)
w.show()
w.open_file(exp)
settle(w)
ctx, sc = w.ctx, w.ctx.scoring
L = {l.name: l for l in ctx.lanes}
ok = lambda c, msg: print(("OK   " if c else "ÉCHEC ") + msg)  # noqa: E731

# --- banque de filtres : ajouter HP 0.3 + LP 35, inverser, retirer
d = FilterChainDialog(ctx, [L["EEG1"]], w)
names = [x["name"] for x in d.bank]
for nm in ("HP 0.3 Hz", "LP 35 Hz"):
    d.bank_list.setCurrentRow(names.index(nm))
    d._add()
d.chain_list.setCurrentRow(1)
d._move(-1)
d.apply()
chain = [c["name"] for c in d.chain]
spec = L["EEG1"].traces[0].spec
ok(spec["op"] == "filter" and spec["p"]["type"] == "hp" and spec["args"][0]["p"]["type"] == "lp",
   f"chaîne appliquée dans l'ordre {chain} -> {L['EEG1'].traces[0].channel.name}")
ok(L["EEG1"].name == "EEG1", f"nom court conservé : {L['EEG1'].name!r}")
d.chain_list.setCurrentRow(0)
d._remove()
d.apply()
ok(L["EEG1"].traces[0].spec["p"]["type"] == "hp" and L["EEG1"].traces[0].spec["args"][0]["op"] == "ch",
   "retrait d'un filtre de la chaîne")

# --- plage d'origine
from snoopy.gui.process import original_range  # noqa: E402
original_range(ctx, [L["EMG"]])
ok(np.allclose(L["EMG"].range, (-0.0064, 0.0064 - 0.0128 / 65536)), f"plage d'origine EMG {L['EMG'].range}")

# --- menus
for m in (w.m_sig, w.m_score):
    ctx.set_selected([L["EEG1"], L["EEG2"]])
    m.aboutToShow.emit()
ok(True, "menus : " + " | ".join(m.title() for m in (w.m_sig, w.m_score)))

# --- scorage : piste époques, touches clavier
ctx.set_selected([])
hyp = sc.new_track("Epoch", "Hypno", [State(*s) for s in
                                      [(0, "ND", "0", "#808080"), (1, "Wake", "1", "#f7768e"),
                                       (2, "N2", "2", "#7aa2f7"), (3, "REM", "3", "#9ece6a")]], 30, 1)
ok(hyp.files[0].tstart.second % 30 == 0 and hyp.files[0].tstart.microsecond == 0,
   f"hypno aligné : début {hyp.files[0].tstart:%H:%M:%S.%f}")
w.trace.set_window(30)
ctx.set_view(hyp.origin + 300, hyp.origin + 330)
ctx.set_cursor(hyp.origin + 301)
w.trace.setFocus()
for key in "1122":
    QTest.keyClick(w.trace, key)
    pump(3)
codes = [hyp.value_at(hyp.origin + 300 + 30 * i + 1) for i in range(4)]
ok(codes == [1, 1, 2, 2], f"touches 1 1 2 2 -> époques {codes}, vue avancée à {ctx.t0 - hyp.origin:.0f} s")
sc.undo()
ok(hyp.value_at(hyp.origin + 391) == 0, "Ctrl+Z annule la dernière époque")

# --- événements et marqueurs
ev = sc.new_track("Event", "Arousals", [State(1, "Arousal", "a", "#f7768e")])
sc.current_code = 1
w.trace._shift_drag(1000.0, 1012.5, True)
mk = sc.new_track("Marker", "Stims", [State(1, "Stim", "s", "#9ece6a")])
sc.current_code = 1
for x in (1100.0, 1105.0):
    w.trace._plot_clicked(x, 0.0, Qt.ShiftModifier, Qt.LeftButton)
ok(len(ev.events) == 1 and ev.events[0].end - ev.events[0].start == 12.5 and len(mk.markers) == 2,
   f"événement {ev.events[0].start:.1f}-{ev.events[0].end:.1f} s, {len(mk.markers)} marqueurs")

ctx.set_view(1000 - 10, 1000 + 110)
sc.set_active(hyp)
settle(w)
w.grab().save(os.path.join(work, "scoring.png"))

# --- enregistrement + relecture
w.save_scoring(quiet=True)
rec2 = load_exp(exp)
tr2 = {t.name: t for t in rec2.tracks}
ok(set(tr2) == {"Hypno", "Arousals", "Stims"} and tr2["Hypno"].value_at(hyp.origin + 301) == 1
   and len(tr2["Stims"].markers) == 2, f"relecture .exp : {sorted(tr2)} ; dossier Events : "
                                        f"{sorted(os.listdir(os.path.join(work, 'Events')))}")

# --- EDF : pistes mémorisées dans la session
w.open_file(edf)
settle(w)
mk2 = sc.new_track("Marker", "Notes", [State(1, "Note", "n", "#e0af68")])
sc.current_code = 1
sc.add_marker(42.0)
w.save_scoring(quiet=True)
w.close()
w2 = MainWindow()
w2.show()
w2.open_file(edf)
pump(20)
tt = {t.name: t for t in w2.ctx.rec.tracks}
ok("Notes" in tt and [m.time for m in tt["Notes"].markers] == [42.0], f"EDF : pistes relues {sorted(tt)}")
w2.close()

# --- renommer / durée d'époque / retirer une piste (dialogues simulés)
from PySide6.QtWidgets import QInputDialog, QMessageBox  # noqa: E402
w3 = MainWindow()
w3.show()
w3.open_file(exp)
pump(20)
sc3 = w3.ctx.scoring
T = {t.name: t for t in w3.ctx.rec.tracks}
QInputDialog.getText = staticmethod(lambda *a, **k: ("Hypnogramme expert", True))
sc3.rename_track(T["Hypno"])
QInputDialog.getDouble = staticmethod(lambda *a, **k: (10.0, True))
sc3.set_epoch_length(T["Hypno"])
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QMessageBox.exec = lambda self: QMessageBox.Yes      # boîte « Retirer la piste »
sc3.delete_track(T["Stims"])
names = [w3.ctx.scoring.track.name if False else t.name for t in w3.ctx.rec.tracks]
w3.ctx.scoring.track = None
w3.save_scoring(quiet=True)
rec4 = load_exp(exp)
t4 = {t.name: t for t in rec4.tracks}
ok(set(t4) == {"Hypnogramme expert", "Arousals"} and t4["Hypnogramme expert"].epoch == 10,
   f"après renommage / époque 10 s / retrait : {sorted(t4)} (époque {t4['Hypnogramme expert'].epoch:g} s)")
ok(t4["Hypnogramme expert"].value_at(t4["Hypnogramme expert"].origin + 301) == 1, "scorage conservé")
ok(any(f.startswith("synth_Stims") for _r, _d, fs in os.walk(os.path.join(work, "Events")) for f in fs),
   "fichier de la piste retirée conservé sur le disque (Events/Deleted)")
w3.close()

# --- touches lettres prioritaires, défilement d'une époque, raccourcis Alt
w5 = MainWindow()
w5.resize(1400, 900)
w5.show()
w5.open_file(exp)
settle(w5)
sc5 = w5.ctx.scoring
h5 = sc5.new_track("Epoch", "Lettres", [State(0, "ND", "0", "#808080"), State(1, "Active wake", "a", "#f7768e"),
                                        State(2, "Calm", "c", "#7aa2f7"), State(3, "Plus", "+", "#9ece6a")], 30, 1)
w5.trace.set_window(60)
w5.ctx.set_view(h5.origin + 600, h5.origin + 660)
w5.ctx.set_cursor(h5.origin + 601)
w5.trace.setFocus()
pump(5)
views = []
for key in ("a", "c", "+"):
    QTest.keyClick(w5.trace, key)
    pump(3)
    views.append(round(w5.ctx.t0 - h5.origin))
codes = [h5.value_at(h5.origin + 600 + 30 * i + 1) for i in range(3)]
ok(codes == [1, 2, 3], f"touches a / c / + -> époques {codes} (a = Active wake, c et + ne déclenchent plus clip / zoom)")
ok(views == [630, 660, 690], f"la vue avance d'une époque à chaque touche : début de vue {views} s")
# Retour arrière : efface l'époque précédente et y revient (inverse d'une touche d'état)
QTest.keyClick(w5.trace, Qt.Key_Backspace)
pump(3)
codes = [h5.value_at(h5.origin + 600 + 30 * i + 1) for i in range(3)]
ok(codes == [1, 2, 0] and round(w5.ctx.t0 - h5.origin) == 660
   and h5.epoch_bounds(w5.ctx.cursor)[0] - h5.origin == 660,
   f"Retour arrière : époques {codes}, vue {round(w5.ctx.t0 - h5.origin)} s, curseur dans l'époque effacée")
QTest.keyClick(w5.trace, Qt.Key_Backspace)
pump(3)
codes = [h5.value_at(h5.origin + 600 + 30 * i + 1) for i in range(3)]
ok(codes == [1, 0, 0] and round(w5.ctx.t0 - h5.origin) == 630, f"2e Retour arrière : époques {codes}")
QTest.keyClick(w5.trace, Qt.Key_Z, Qt.ControlModifier)
pump(3)
ok(h5.value_at(h5.origin + 631) == 2, "Ctrl+Z rétablit l'époque effacée")
QTest.keyClick(w5.trace, "c")
pump(3)
for l in w5.ctx.lanes:
    l.amp = 123.0
QTest.keyClick(w5.trace, Qt.Key_A, Qt.AltModifier)
pump(5)
ok(all(l.amp != 123.0 for l in w5.ctx.visible_lanes()), "Alt+A = échelle automatique")
clip0 = w5.trace.clip
QTest.keyClick(w5.trace, Qt.Key_C, Qt.AltModifier)
pump(3)
ok(w5.trace.clip != clip0, "Alt+C = clip")
ok([m.title() for m in w5.menuBar().findChildren(type(w5.m_sig)) if m.title()][:6] and
   all("&" not in a.text() for a in w5.menuBar().actions()), "menus sans raccourci Alt+lettre : "
   + " | ".join(a.text() for a in w5.menuBar().actions()))
w5.ctx.scoring.undo_stack.clear()
for t in w5.ctx.rec.tracks:
    t.dirty = False
w5.ctx.rec._tracks_meta_changed = False
w5.close()
