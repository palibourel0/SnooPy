import os
import sys

os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from . import theme  # noqa: E402
from .mainwindow import MainWindow  # noqa: E402


def main(argv=None):
    argv = sys.argv if argv is None else argv
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("PySleep")
    app.setOrganizationName("PySleep")
    from .. import __version__
    app.setApplicationVersion(__version__)
    from PySide6.QtGui import QIcon
    ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources", "pysleep.ico")
    if os.path.isfile(ico):
        app.setWindowIcon(QIcon(ico))               # logo SLEEEP (barre des tâches, fenêtres)
    theme.apply(app)
    from PySide6.QtCore import QSettings
    from .i18n import set_language
    set_language(QSettings("PySleep", "PySleep").value("language", "en"))
    w = MainWindow()
    w.show()
    if len(argv) > 1 and os.path.isfile(argv[1]):
        w.open_file(argv[1])
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
