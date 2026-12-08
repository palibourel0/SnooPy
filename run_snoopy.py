"""Point d'entrée de la version autonome (PyInstaller) : SnooPy.exe [fichier.exp|.edf].

Vérification d'une version construite (sans fenêtre) :
    SnooPy.exe --selftest <fichier.exp> <rapport.txt>
ouvre l'enregistrement hors écran, lit des signaux, décode une image vidéo, vérifie HDF5,
et écrit le rapport (OK / ERREUR par point)."""
import multiprocessing
import os
import sys
import traceback


def selftest(path, out):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    lines = []

    def check(name, fn):
        try:
            lines.append(f"OK      {name} : {fn()}")
        except Exception as e:      # noqa: BLE001
            lines.append(f"ERREUR  {name} : {e!r}\n{traceback.format_exc()}")
    import snoopy
    lines.append(f"SnooPy {snoopy.__version__}  (frozen={getattr(sys, 'frozen', False)})")
    from PySide6.QtWidgets import QApplication
    app = QApplication([sys.argv[0]])
    from snoopy.gui import theme
    theme.apply(app, "dark")
    from snoopy.io import open_recording
    rec = None

    def _open():
        nonlocal rec
        rec = open_recording(path)
        return f"{rec.meta.get('format')} · {len(rec.groups)} groupes · {len(rec.tracks)} pistes · {len(rec.videos)} caméras"
    check("ouverture", _open)
    if rec is not None:
        check("lecture des signaux", lambda: f"{rec.channels[0].name} : {rec.channels[0].read(0, 1000).shape}")

    def _win():
        from snoopy.gui.mainwindow import MainWindow
        w = MainWindow()
        w.save_view = lambda: None
        w.show()
        w.open_file(path, save_current=False)
        for _ in range(50):
            app.processEvents()
        return f"fenêtre : {len(w.ctx.lanes)} voies"
    check("fenêtre principale", _win)

    def _video():
        import av
        vf = next((f for v in rec.videos for f in v.files if os.path.isfile(f.path)), None)
        if vf is None:
            return f"PyAV {av.__version__} (aucune vidéo à décoder)"
        with av.open(vf.path) as c:
            fr = next(c.decode(video=0))
            return f"{os.path.basename(vf.path)} : image {fr.width}×{fr.height}"
    check("décodage vidéo (FFmpeg)", _video)
    check("HDF5 (.mat v7.3)", lambda: __import__("h5py").version.hdf5_version)
    check("scipy.signal", lambda: __import__("scipy.signal", fromlist=["x"]).butter(2, 0.1)[0].shape)

    def _sklearn():                       # scorage automatique / micro-éveils
        import numpy as np
        import sklearn
        from sklearn.ensemble import RandomForestClassifier
        X = np.random.default_rng(0).normal(size=(400, 5))
        y = (X[:, 0] > 0).astype(int)
        rf = RandomForestClassifier(n_estimators=20, n_jobs=-1, random_state=0).fit(X, y)
        return f"scikit-learn {sklearn.__version__} : forêt aléatoire, exactitude {rf.score(X, y):.2f}"
    check("scikit-learn", _sklearn)

    def _fusion():                        # orientation 3D : filtre de Mahony compilé par numba
        import numpy as np
        from snoopy.plugins.imu3d import fusion
        n = 200
        acc = np.tile([0.0, 0.0, 1.0], (n, 1))
        q = fusion.run(acc, np.zeros((n, 3)), np.tile([0.0, 1.0, 0.0], (n, 1)), 100.0)
        return f"numba {__import__('numba').__version__} : quaternion final {np.round(q[-1], 3).tolist()}"
    check("numba (fusion IMU)", _fusion)

    def _gl():                            # vues 3D (orientation 3D, calibration IMU)
        import OpenGL
        import pyqtgraph.opengl  # noqa: F401
        return f"PyOpenGL {OpenGL.__version__}"
    check("OpenGL (vues 3D)", _gl)

    def _plugins():
        from snoopy.gui.mainwindow import MainWindow
        w = next((x for x in app.topLevelWidgets() if isinstance(x, MainWindow)), None)
        if w is None:
            raise RuntimeError("pas de fenêtre principale")
        bad = [f"{i.id} ({i.error})" for i in w.plugins.infos if i.state in ("error", "incompatible")]
        if bad:
            raise RuntimeError("plugins en erreur : " + "; ".join(bad))
        return f"{sum(i.state == 'active' for i in w.plugins.infos)} plugins actifs"
    check("plugins", _plugins)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return 0 if not any(ln.startswith("ERREUR") for ln in lines) else 1


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if len(sys.argv) >= 4 and sys.argv[1] == "--selftest":
        sys.exit(selftest(sys.argv[2], sys.argv[3]))
    from snoopy.gui.app import main
    sys.exit(main())
