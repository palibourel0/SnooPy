"""Test hors écran : liste des événements (45 000 artefacts), pistes actives (clavier),
icônes d'en-tête du panneau Voies. Données synthétiques.
Usage : python tools/gui_eventlist.py <dossier de travail>"""
import os
import shutil
import sys
import time
from datetime import datetime

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from pysleep.gui import theme  # noqa: E402
from pysleep.gui.mainwindow import MainWindow  # noqa: E402
from pysleep.io.exp import format_tstart, new_epoch_track, new_event_track, new_marker_track, write_exp_v2  # noqa: E402
from pysleep.scoring import State  # noqa: E402
from pysleep.scoring.tracks import Event  # noqa: E402

work = sys.argv[1]
shutil.rmtree(work, ignore_errors=True)
os.makedirs(os.path.join(work, "Bin"))
FS, DUR = 128, 2 * 3600
rng = np.random.default_rng(0)
(1000 * rng.standard_normal((FS * DUR, 2))).astype("<i2").tofile(os.path.join(work, "Bin", "rec.bin"))
start = datetime(2026, 11, 1, 22, 0, 7, 300000).astimezone()
exp = os.path.join(work, "synth.exp")
write_exp_v2(exp, [{"Name": "Ephy", "SamplingRate": FS, "AcquisitionType": "int16", "NbChan": 2,
                    "Files": [{"FileName": os.path.join("Bin", "rec.bin"), "TStart": format_tstart(start)}],
                    "Channels": [{"Name": n, "Unit": "V", "AcquisitionRangeMax": 0.0128} for n in ("EEG1", "EEG2")]}])

app = QApplication(sys.argv)
theme.apply(app)
ok = lambda c, msg: print(("OK   " if c else "ÉCHEC ") + msg)  # noqa: E731


def pump(k=10):
    for _ in range(k):
        app.processEvents()


w = MainWindow()
w.resize(1600, 950)
w.show()
w.open_file(exp)
pump(30)
ctx, sc = w.ctx, w.ctx.scoring
rec = ctx.rec

hyp = new_epoch_track(rec, "Hypno", [State(0, "ND", "0", "#808080"), State(1, "Wake", "1", "#f7768e")])
hyp.ensure_covers(rec.duration)
# pistes : artefacts (45 000 événements, 8 états), stims (marqueurs)
art = new_event_track(rec, "Artefacts", [State(c, f"Raison {c}", "", "#e0af68") for c in range(1, 9)])
st = np.sort(rng.uniform(0, DUR - 5, 45000))
art.events = [Event(float(a), float(a) + 2, int(c), "", "EEG1" if c % 2 else "EEG2")
              for a, c in zip(st, rng.integers(1, 9, len(st)))]
art._reindex()
mk = new_marker_track(rec, "Stims", [State(1, "Stim", "s", "#9ece6a")])
mk.add(100.0, 1)
ctx.tracksChanged.emit()
sc.actives = []
sc.set_active(hyp)
pump()

# --- pistes actives : une seule notion
ok(sc.active is hyp and sc.actives == [hyp], "au départ : hypnogramme actif")
cp = w.docks["ChannelsPanel"].widget()
rows = {t.name: (vis, act) for t, _r, vis, act, _l in cp._rows}
ok(set(rows) >= {"Artefacts", "Stims"} and rows[hyp.name][1].isChecked(), "panneau Voies : case clavier par piste")
rows["Stims"][1].click()
pump()
ok(sc.is_active(mk) and sc.active is hyp, "cocher ⌨ Stims : active, courante inchangée")
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
mk.states[0].key = "1"                        # même touche que Wake (hypnogramme)
rows["Stims"][1].click()
pump()
ok(not sc.is_active(mk), "décocher Stims")
rows["Stims"][1].click()
pump()
ok(sc.is_active(mk) and not sc.is_active(hyp) and sc.active is mk,
   "conflit de touche « 1 » : Stims activée, hypnogramme désactivé après confirmation")
rows["Stims"][1].click()                      # dernière piste active : refus
pump()
ok(sc.is_active(mk), "la dernière piste active reste active")
mk.states[0].key = "s"
sc.set_active(hyp)
ok(sc.is_active(hyp), "set_active : hypnogramme de nouveau actif")
head = cp.tracks_head
ok(head.isVisible() and len([c for c in head.children() if hasattr(c, "pixmap") and not c.pixmap().isNull()]) == 3,
   "en-tête des pistes : œil, clavier, cadenas")

# --- menu Scorage
w._fill_score_menu()
am = next(a.menu() for a in w.m_score.actions()
          if a.menu() is not None and hyp.name in [x.text() for x in a.menu().actions()])
acts = {a.text(): a for a in am.actions()}
ok(acts[hyp.name].isChecked() and not acts["Artefacts"].isChecked(), "menu Pistes actives : cases")
acts["Artefacts"].trigger()
ok(sc.is_active(art), "menu : activer Artefacts")
ok(any(a.text().endswith("Ctrl+E") for a in w.m_score.actions()), "menu : Liste des événements")

# --- liste des événements
t0 = time.perf_counter()
w.event_list()
pump()
dlg = sc._event_list
dt = time.perf_counter() - t0
m = dlg.model
ok(m.rowCount() == 45001, f"liste : {m.rowCount()} lignes en {dt * 1000:.0f} ms")
ok(dt < 3, "ouverture rapide")
t0 = time.perf_counter()
dlg.view.sortByColumn(5, Qt.DescendingOrder)
pump()
ok(time.perf_counter() - t0 < 1.5, f"tri par état : {1000 * (time.perf_counter() - t0):.0f} ms")
dlg.f_track.setCurrentIndex(dlg.f_track.findData(art))
pump()
dlg.f_state.setCurrentIndex(dlg.f_state.findData("Raison 3"))
pump()
n3 = sum(e.code == 3 for e in art.events)
ok(m.rowCount() == n3, f"filtre piste + état : {m.rowCount()} = {n3}")
dlg.view.sortByColumn(1, Qt.AscendingOrder)
pump()
# clic = aller à l'événement
_t, e = m.item(10)
dlg.view.setCurrentIndex(m.index(10, 0))
pump()
ok(ctx.t0 <= e.start < ctx.t1 and abs(ctx.cursor - e.start) < 1e-9, "clic : vue et curseur sur l'événement")
# modifier l'état, le commentaire, la durée
depth = len(sc.undo_stack)
ok(m.setData(m.index(10, 5), 4), "changer l'état (setData)")
pump(5)
ok(not any(x is e for x in art.events) and any(x.start == e.start and x.code == 4 for x in art.events),
   "état modifié (objet remplacé)")
ok(m.rowCount() == n3 - 1, "la ligne quitte le filtre « Raison 3 »")
dlg.f_state.setCurrentIndex(0)
pump()
r = m.row_of(next(x for x in art.events if x.start == e.start and x.code == 4))
m.setData(m.index(r, 7), "à revoir")
pump(5)
r = m.row_of(next(x for x in art.events if x.start == e.start))
m.setData(m.index(r, 4), "5.5")
pump(5)
e2 = next(x for x in art.events if x.start == e.start)
ok((e2.comment, round(e2.end - e2.start, 3)) == ("à revoir", 5.5), "commentaire et durée modifiés")
ok(art.dirty and len(sc.undo_stack) == depth + 3, "piste modifiée, 3 étapes d'annulation")
# supprimer plusieurs lignes, puis Ctrl+Z
n0 = len(art.events)
dlg.view.clearSelection()
from PySide6.QtCore import QItemSelectionModel  # noqa: E402
for k in (0, 1, 2):
    dlg.view.selectionModel().select(m.index(k, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
dlg.delete_selected()
pump()
ok(len(art.events) == n0 - 3 and m.rowCount() == n0 - 3, "Suppr : 3 lignes supprimées")
QTest.keyClick(dlg, Qt.Key_Z, Qt.ControlModifier)
pump(5)
dlg.refresh()
ok(len(art.events) == n0 and m.rowCount() == n0, "Ctrl+Z dans la liste : restaurées")
for _ in range(3):
    sc.undo()
dlg.refresh()
e3 = next(x for x in art.events if x.start == e.start)
ok((e3.code, e3.comment) == (3, ""), "Ctrl+Z ×3 : événement d'origine")

# scorage au clavier pendant que la liste est ouverte : pas de reconstruction immédiate
sc.set_active(hyp)
pump()
t0 = time.perf_counter()
for _ in range(20):
    sc.press("1")
dt = time.perf_counter() - t0
pump(5)
ok(dt < 1.0, f"20 époques scorées liste ouverte : {dt * 1000:.0f} ms")
dlg.close()
w.close()
print("fin")
