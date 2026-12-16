import os
import sys

os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from . import theme  # noqa: E402
from .mainwindow import MainWindow  # noqa: E402


def migrate_settings(new=None, old=None) -> int:
    """Premier démarrage sous le nom SnooPy (anciennement PySleep) : recopie les réglages
    (récents, layouts, espaces de travail, options des outils…). Les anciens restent en place
    (autre PC encore sur l'ancienne version). Renvoie le nombre de réglages recopiés."""
    from PySide6.QtCore import QSettings
    new = new or QSettings("SnooPy", "SnooPy")
    if new.allKeys():
        return 0
    old = old or QSettings("PySleep", "PySleep")
    keys = old.allKeys()
    for k in keys:
        new.setValue(k, old.value(k))
    new.setValue("migrated_from", "PySleep")
    new.sync()
    return len(keys)


def main(argv=None):
    argv = sys.argv if argv is None else argv
    if QApplication.instance() is None:
        # vues 3D (pyqtgraph.opengl) : certains objets (GLScatterPlotItem, GLLinePlotItem…)
        # compilent leur shader UNE fois pour toute la classe ; sans partage, il n'est valable
        # que dans le premier contexte OpenGL (2e vue 3D, fenêtre rouverte : « Error while
        # drawing item », glUseProgram invalide). Contextes partagés : valable partout.
        from PySide6.QtCore import QCoreApplication, Qt
        QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("SnooPy")
    app.setOrganizationName("SnooPy")
    from .. import __version__
    app.setApplicationVersion(__version__)
    from PySide6.QtGui import QIcon
    ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources", "snoopy.ico")
    if os.path.isfile(ico):
        app.setWindowIcon(QIcon(ico))               # logo SLEEEP (barre des tâches, fenêtres)
    theme.apply(app)
    from .fitscreen import install
    install(app)                                    # aucune fenêtre plus grande que l'écran
    migrate_settings()
    from PySide6.QtCore import QSettings
    from .i18n import set_language
    set_language(QSettings("SnooPy", "SnooPy").value("language", "en"))
    w = MainWindow()
    w.show()
    if len(argv) > 1 and os.path.isfile(argv[1]):
        w.open_file(argv[1])
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
