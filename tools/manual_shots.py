"""Screenshots of the manual (docs/manual/img/*.png), taken off-screen on a real
recording, or on a simulated one (--demo: made by tools/manual_demo.py in a temporary folder). Nothing is saved into the data files: view not saved, dialogs captured on opening
then cancelled, file selectors short-circuited.

Usage: python tools/manual_shots.py <recording.exp>|--demo [output folder] [--lang fr|en]
  --lang en: English interface, images in docs/manual/img_en (English manual).
Run again after an interface change, then: python tools/build_manual.py"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")
if os.name == "nt":                         # hors écran, Qt ne trouve pas seul les polices Windows
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding="utf-8")

if "--demo" in sys.argv:                    # default settings, default plugins: nothing of this computer in the images
    import tempfile

    from PySide6 import QtCore
    _tmp = tempfile.mkdtemp()
    os.environ["APPDATA"] = _tmp

    class _Settings(QtCore.QSettings):
        def __init__(self, *_a):
            super().__init__(os.path.join(_tmp, "settings.ini"), QtCore.QSettings.IniFormat)

    QtCore.QSettings = _Settings
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QLabel, QLineEdit, QMessageBox, QPushButton  # noqa: E402

from snoopy.gui import i18n  # noqa: E402

LANG = sys.argv[sys.argv.index("--lang") + 1] if "--lang" in sys.argv else "fr"
args = [a for i, a in enumerate(sys.argv) if a != "--lang" and (i == 0 or sys.argv[i - 1] != "--lang")]
i18n.set_language(LANG)                     # interface dans la langue du manuel
tr = i18n.tr
FR_OF = {v: k for k, v in i18n.EN.items()} if LANG == "en" else {}
from snoopy.gui import livedlg, theme  # noqa: E402
from snoopy.gui.mainwindow import MainWindow  # noqa: E402

demo = None
if "--demo" in args:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import manual_demo
    args[args.index("--demo")] = ""
    args = args[:1] + [""] + [a for a in args[1:] if a]
    demo = manual_demo.make(os.path.join(_tmp, "Rat1"))
exp = demo["exp"] if demo else args[1]
DEMO_DIR = os.path.dirname(exp)
out = args[2] if len(args) > 2 else os.path.join(ROOT, "docs", "manual", "img" if LANG == "fr" else "img_en")
os.makedirs(out, exist_ok=True)
app = QApplication([])
theme.apply(app)

# réglages de l'utilisateur touchés par les captures (fichiers récents...) : restaurés à la fin
import atexit  # noqa: E402

from PySide6.QtCore import QSettings  # noqa: E402

_KEYS = ("recent", "last_dir", "recent_layouts")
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
MainWindow._toggle_gl = lambda self, on: None       # pas d'OpenGL hors écran
done = []


def pump(n=20, sleep=0.0):
    for _ in range(n):
        app.processEvents()
        if sleep:
            time.sleep(sleep)


def save(widget, name):
    pump(30, 0.01)
    app.sendPostedEvents(None, 52)          # DeferredDelete: widgets replaced in a table
    pump(5)
    if demo:                                # no path of this computer in the images
        for lab in widget.findChildren(QLabel) + widget.findChildren(QLineEdit):
            if DEMO_DIR in lab.text():
                lab.setText(lab.text().replace(DEMO_DIR, "D:\\Data\\Rat1"))
        if name in ("statespectra", "imucalib"):           # with a result
            for bt in widget.findChildren(QPushButton):
                if bt.text() == tr("Calculer"):
                    bt.click()
                    pump(400, 0.02)
                    break
            if name == "imucalib":                         # magnetometer: turned in many directions
                widget.show_sensor.setCurrentIndex(widget.show_sensor.count() - 1)
                pump(20, 0.02)
    widget.grab().save(os.path.join(out, name + ".png"))
    done.append(name)
    print("  ", name)


# ---- dialogues : capturés à l'ouverture, puis annulés (rien n'est appliqué)
_current = [None]


def _fake_exec(self, *_a):
    self.show()
    self.raise_()
    if _current[0]:
        save(self, _current[0])
        _current[0] = None
    self.reject()
    return 0


QDialog.exec = _fake_exec
QDialog.exec_ = _fake_exec
livedlg.run_dialog = lambda d: _fake_exec(d)
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: ("", ""))
QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([], ""))
QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("", ""))
QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: "")
for f in ("information", "warning", "critical"):
    setattr(QMessageBox, f, staticmethod(lambda *a, **k: QMessageBox.Ok))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)

w = MainWindow()
w.resize(1600, 980)
w.show()
w.save_view = lambda: None                  # ne pas toucher à la session de l'utilisateur
w.open_file(exp)
pump(60, 0.02)
w._reset_layout()                           # disposition par défaut (pas celle de l'utilisateur)
if "VideoPanel" in w.docks:
    w.resizeDocks([w.docks["VideoPanel"]], [560], Qt.Horizontal)
for n in ("EventListPanel", "GpsPanel"):
    if n in w.docks:
        w.docks[n].hide()
ctx, rec = w.ctx, w.ctx.rec
t0 = rec.duration * 0.4
if os.environ.get("SHOT_T0"):
    t0 = float(os.environ["SHOT_T0"])
elif rec.videos and rec.videos[0].files:
    t0 = rec.videos[0].files[0].start + 120  # un instant avec vidéo
w.trace.set_window(30)
ctx.set_view(t0, t0 + 30)
pump(80, 0.03)


def refresh_menus():
    for a in w.menuBar().actions():
        if a.menu():
            a.menu().aboutToShow.emit()


def action(text):
    """Action de menu dont le texte (sans & ni …) commence par `text` (libellé français ;
    en anglais : sa traduction)."""
    refresh_menus()
    wanted = [text]
    if LANG == "en":
        table = {**i18n.EN, **i18n.EXTRA["en"]}             # plugins included
        wanted = [v.replace("…", "").strip() for k, v in table.items()
                  if k.replace("&", "").replace("…", "").strip().startswith(text)] or wanted
    for a in w.findChildren(QAction):
        t = a.text().replace("&", "").replace("…", "").strip()
        if any(t.startswith(x) for x in wanted) and not a.menu() and a.isEnabled():
            return a
    raise KeyError(text)


def shot_call(fn, name):
    _current[0] = name
    try:
        fn()
    except Exception as e:                  # noqa: BLE001
        print("   (failed)", name, ":", repr(e))
    pump(10)
    if _current[0]:                         # pas de exec() : fenêtre ouverte autrement
        tops = [x for x in app.topLevelWidgets() if x.isVisible() and x is not w and x.windowTitle()
                and not x.inherits("QMenu")]
        if tops:
            save(tops[-1], name)
            tops[-1].close()
        else:
            print("   (nothing to capture)", name)
        _current[0] = None
    pump(10)


def shot_action(text, name):
    shot_call(lambda: action(text).trigger(), name)


print("main window and panels")
save(w, "main")
for dock, name in (("ChannelsPanel", "panel_channels"), ("ScoringPanel", "panel_scoring"),
                   ("navigator", "panel_navigator"), ("VideoPanel", "panel_video")):
    if dock in w.docks and w.docks[dock].isVisible():
        save(w.docks[dock], name)

# voies sélectionnées : menu Signaux complet, dialogues de traitement
eeg = [l for l in ctx.lanes if l.name.lower().startswith("eeg")][:2] or ctx.lanes[:2]
ctx.set_selected(eeg)
pump(20)

print("menus")
refresh_menus()
for a in w.menuBar().actions():
    m = a.menu()
    if m is None:
        continue
    label = a.text().replace("&", "")
    name = "menu_" + FR_OF.get(label, label).lower()          # mêmes noms de fichiers dans les deux langues
    m.popup(w.mapToGlobal(w.menuBar().geometry().bottomLeft()))
    save(m, name)
    m.hide()

print("dialogues")
from snoopy.gui import process as proc  # noqa: E402
from snoopy.gui.filterbank import FilterChainDialog  # noqa: E402

shot_call(lambda: FilterChainDialog(ctx, eeg, w).exec(), "preproc")
shot_call(lambda: proc.band_power(ctx, eeg[:1], w), "band")
shot_call(lambda: proc.add_tf(ctx, eeg[:1], w), "spectrogram")
shot_call(lambda: proc.BandsDialog(w).exec(), "bands")
for text, name in (("Importer (Phynitty", "import_phynitty"),
                   ("Informations sur l'enregistrement", "recinfo"),
                   ("Importer des vidéos", "videos"),
                   ("Options", "options"),
                   ("Gérer les plugins", "plugins"),
                   ("Gestionnaire de groupes", "groups"),
                   ("Gestionnaire des pistes", "tracks"),
                   ("Définitions des événements", "eventdefs"),
                   ("Spectres par état", "statespectra"),
                   ("Générer une vidéo", "videogen"),
                   ("Détection d'artefacts", "artefacts"),
                   ("Scorage automatique", "autoscore"),
                   ("Détection des micro-éveils", "microarousal"),
                   ("Détection de l'activité", "activity"),
                   ("Calibration IMU", "imucalib"),
                   ("Orientation 3D (IMU)", "imu3d"),
                   ("Comparer des scorages", "scorecompare"),
                   ("À propos", "about")):
    shot_action(text, name)

print("links, synchronisation")
from snoopy.core import timesync as TS  # noqa: E402

w.open_links()
w._link_dlg.resize(1000, 400)
save(w._link_dlg, "links")
w._link_dlg.close()
if rec.videos and rec.videos[0].files:      # marks of a camera that is late and drifts (nothing is applied)
    cam, grp = TS.key_of("camera", rec.videos[0].name), TS.key_of("group", rec.groups[0].name)
    for f, dt in zip(rec.videos[0].files[:2], (4.8, 5.6)):
        for a in (20, 100):
            ctx.sync.add_at(cam, f.start + a)
            ctx.sync.add_at(grp, f.start + a + dt + 0.04 * (a == 100))
    w.open_sync()
    d = w._sync_dlg
    i = d.ref.findData(grp)
    if i >= 0:
        d.ref.setCurrentIndex(i)
    d._set(cam, "drift", True)
    d._refresh()
    d.resize(1150, 900)
    save(d, "sync")
    d.close()
    ctx.sync.clear()
if demo:
    from snoopy.plugin import PluginAPI  # noqa: E402
    from snoopy.plugins.csvsignals import CsvSignalsPlugin  # noqa: E402
    from snoopy.plugins.csvsignals.dialog import CsvImportDialog  # noqa: E402
    from snoopy.plugins.gps.dialog import GpsImportDialog  # noqa: E402
    d = CsvImportDialog(PluginAPI(w.plugins, CsvSignalsPlugin()), demo["csv"], w)
    d.show()
    save(d, "csv_import")
    d.close()
    shot_call(lambda: GpsImportDialog(demo["gps"], rec, w).exec(), "gps_import")

print("quantification (computed)")
try:
    action("Quantification des états").trigger()                  # plugin quantif
    q = next(i.instance for i in w.plugins.infos if i.id == "quantif")._win
    q.resize(1500, 900)
    pump(20)
    q.compute()
    pump(60, 0.02)
    save(q, "quantif")
    tabs = q.findChildren(__import__("PySide6.QtWidgets", fromlist=["QTabWidget"]).QTabWidget)
    for tw in tabs:
        for i in range(tw.count()):
            if tw.tabText(i).replace("&", "") == tr("États"):
                tw.setCurrentIndex(i)
                save(q, "quantif_hypnos")
    q.close()
except Exception as e:                      # noqa: BLE001
    print("   (failed) quantification:", repr(e))

print("event list")
w.event_list()
pump(40, 0.02)
if "EventListPanel" in w.docks and w.docks["EventListPanel"].isVisible():
    d = w.docks["EventListPanel"]
    d.setFloating(True)
    d.resize(1000, 420)
    save(d, "panel_eventlist")

print(len(done), "images dans", out)
sys.stdout.flush()
_restore_settings()                         # os._exit saute atexit
os._exit(0)
