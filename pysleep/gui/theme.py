"""Thème sombre épuré (palette type « Tokyo Night »)."""
import pyqtgraph as pg
from PySide6.QtGui import QColor, QFont, QPalette

BG = "#1a1b26"
BG2 = "#16161e"
PANEL = "#1f2335"
FG = "#c0caf5"
DIM = "#565f89"
ACCENT = "#7aa2f7"
ORANGE = "#ff9e64"

QSS = f"""
* {{ font-family: "Segoe UI"; font-size: 9pt; }}
QMainWindow, QWidget {{ background: {BG}; color: {FG}; }}
QDockWidget {{ titlebar-close-icon: none; color: {FG}; }}
QDockWidget::title {{ background: {PANEL}; padding: 4px 8px; border-bottom: 1px solid {BG2}; }}
QToolBar {{ background: {PANEL}; border: none; spacing: 4px; padding: 3px; }}
QToolBar QToolButton {{ padding: 3px 7px; border-radius: 4px; }}
QToolButton:hover, QPushButton:hover {{ background: #292e42; }}
QToolButton:checked {{ background: #2f3b63; color: {ACCENT}; }}
QStatusBar {{ background: {PANEL}; color: {DIM}; }}
QStatusBar QLabel {{ color: {FG}; padding: 0 6px; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: {BG2}; border: 1px solid #292e42;
    border-radius: 4px; padding: 3px 6px; selection-background-color: {ACCENT}; }}
QComboBox QAbstractItemView {{ background: {BG2}; selection-background-color: #2f3b63; }}
QListWidget, QTreeWidget, QTableWidget {{ background: {BG2}; border: none; outline: 0; }}
QListWidget::item {{ padding: 2px 4px; }}
QListWidget::item:selected {{ background: #2f3b63; color: {FG}; }}
QMenuBar {{ background: {PANEL}; }}
QMenuBar::item:selected, QMenu::item:selected {{ background: #2f3b63; }}
QMenu {{ background: {PANEL}; border: 1px solid #292e42; }}
QProgressBar {{ background: {BG2}; border: none; border-radius: 3px; text-align: center; max-height: 12px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QSplitter::handle, QMainWindow::separator {{ background: {BG2}; width: 4px; height: 4px; }}
QMainWindow::separator:hover {{ background: {ACCENT}; }}
QScrollBar:vertical, QScrollBar:horizontal {{ background: {BG2}; width: 10px; height: 10px; }}
QScrollBar::handle {{ background: #292e42; border-radius: 4px; min-height: 20px; min-width: 20px; }}
QToolTip {{ background: {PANEL}; color: {FG}; border: 1px solid #292e42; }}
"""


def apply(app):
    app.setStyle("Fusion")
    pal = QPalette()
    for role, c in [(QPalette.Window, BG), (QPalette.WindowText, FG), (QPalette.Base, BG2),
                    (QPalette.AlternateBase, PANEL), (QPalette.Text, FG), (QPalette.Button, PANEL),
                    (QPalette.ButtonText, FG), (QPalette.Highlight, "#2f3b63"),
                    (QPalette.HighlightedText, FG), (QPalette.ToolTipBase, PANEL), (QPalette.ToolTipText, FG)]:
        pal.setColor(role, QColor(c))
    app.setPalette(pal)
    app.setStyleSheet(QSS)
    app.setFont(QFont("Segoe UI", 9))
    pg.setConfigOptions(background=BG, foreground=DIM, antialias=False, useOpenGL=False)
