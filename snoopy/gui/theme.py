"""Thèmes sombre (palette « Tokyo Night ») et clair (« Tokyo Night Day »).

Le thème est choisi au démarrage (réglage « theme » : "dark" ou "light").
Le code dessine avec les couleurs de la palette sombre ; en thème clair, `ink()`
les convertit en leurs équivalents lisibles sur fond clair (et assombrit toute
autre couleur trop pâle, p. ex. une couleur de voie choisie par l'utilisateur).
"""
import re

import pyqtgraph as pg
from PySide6.QtGui import QColor, QFont, QPalette

THEMES = (("dark", "Sombre"), ("light", "Clair"))

_DARK = dict(BG="#1a1b26", BG2="#16161e", PANEL="#1f2335", FG="#c0caf5", DIM="#565f89",
             ACCENT="#7aa2f7", ORANGE="#ff9e64", HOVER="#292e42", SEL="#2f3b63", BORDER="#292e42")
_LIGHT = dict(BG="#f5f6fa", BG2="#ffffff", PANEL="#e4e6ee", FG="#2a2f45", DIM="#6c7394",
              ACCENT="#2e7de9", ORANGE="#b15c00", HOVER="#d5d9e6", SEL="#c4d4f5", BORDER="#c8ccda")

# couleurs de la palette sombre -> équivalents sur fond clair
_LIGHT_MAP = {
    "#c0caf5": "#2a2f45", "#a9b1d6": "#4c5372", "#7f88b5": "#5f6787", "#565f89": "#6c7394",
    "#7aa2f7": "#2e7de9", "#9ece6a": "#4f7a1f", "#e0af68": "#8c6c3e", "#f7768e": "#d0204f",
    "#bb9af7": "#7847bd", "#2ac3de": "#007197", "#73daca": "#1a8f7c", "#7dcfff": "#0a6fa8",
    "#ff9e64": "#b15c00", "#e6e9f5": "#e6e9f5", "#2a2e42": "#dfe2ec", "#1a1b26": "#1a1b26",
}

MODE = "dark"
BG = BG2 = PANEL = FG = DIM = ACCENT = ORANGE = HOVER = SEL = BORDER = ""


def _use(mode):
    global MODE
    MODE = mode if mode in ("dark", "light") else "dark"
    globals().update(_LIGHT if MODE == "light" else _DARK)


_use("dark")


def is_light():
    return MODE == "light"


def ink(c):
    """Couleur adaptée au thème courant (identité en thème sombre).

    Accepte "#rrggbb", un nom Qt ou une QColor ; renvoie le même type (str ou QColor)."""
    if MODE != "light" or c is None:
        return c
    as_q = isinstance(c, QColor)
    q = QColor(c)
    if not q.isValid():
        return c
    key = q.name()
    if key in _LIGHT_MAP:
        out = QColor(_LIGHT_MAP[key])
    else:
        out = QColor(q)
        h, s, l, _a = q.getHslF()
        if l > 0.45:                                    # trop pâle sur fond clair : on assombrit
            out.setHslF(max(h, 0.0), s, 0.45 - (l - 0.45) * 0.3, 1.0)
    out.setAlpha(q.alpha())
    return out if as_q else out.name()


_HEX = re.compile(r"#[0-9a-fA-F]{6}\b")


def css(sheet):
    """Feuille de style Qt dont les couleurs sont adaptées au thème."""
    return sheet if MODE != "light" else _HEX.sub(lambda m: ink(m.group(0)), sheet)


def _qss():
    return f"""
* {{ font-family: "Segoe UI"; font-size: 9pt; }}
QMainWindow, QWidget {{ background: {BG}; color: {FG}; }}
QDockWidget {{ titlebar-close-icon: none; color: {FG}; }}
QDockWidget::title {{ background: {PANEL}; padding: 4px 8px; border-bottom: 1px solid {BORDER}; }}
QToolBar {{ background: {PANEL}; border: none; spacing: 4px; padding: 3px; }}
QToolBar QToolButton {{ padding: 3px 7px; border-radius: 4px; }}
QToolButton:hover, QPushButton:hover {{ background: {HOVER}; }}
QToolButton:checked {{ background: {SEL}; color: {ACCENT}; }}
QStatusBar {{ background: {PANEL}; color: {DIM}; }}
QStatusBar QLabel {{ color: {FG}; padding: 0 6px; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: {BG2}; border: 1px solid {BORDER};
    border-radius: 4px; padding: 3px 6px; selection-background-color: {ACCENT}; }}
QComboBox QAbstractItemView {{ background: {BG2}; selection-background-color: {SEL}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    background: {BG}; color: {DIM}; border: 1px dashed {BORDER}; }}
QLabel:disabled, QCheckBox:disabled, QRadioButton:disabled, QPushButton:disabled, QGroupBox:disabled {{
    color: {DIM}; }}
QListWidget, QTreeWidget, QTableWidget {{ background: {BG2}; border: none; outline: 0; }}
QListWidget::item {{ padding: 2px 4px; }}
QListWidget::item:selected {{ background: {SEL}; color: {FG}; }}
QMenuBar {{ background: {PANEL}; }}
QMenuBar::item:selected, QMenu::item:selected {{ background: {SEL}; }}
QMenu {{ background: {PANEL}; border: 1px solid {BORDER}; }}
QProgressBar {{ background: {BG2}; border: none; border-radius: 3px; text-align: center; max-height: 12px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QSplitter::handle, QMainWindow::separator {{ background: {BORDER}; width: 4px; height: 4px; }}
QMainWindow::separator:hover {{ background: {ACCENT}; }}
QScrollBar:vertical, QScrollBar:horizontal {{ background: {BG2}; width: 10px; height: 10px; }}
QScrollBar::handle {{ background: {BORDER}; border-radius: 4px; min-height: 20px; min-width: 20px; }}
QToolTip {{ background: {PANEL}; color: {FG}; border: 1px solid {BORDER}; }}
"""


def apply(app, mode=None):
    if mode is None:
        from PySide6.QtCore import QSettings
        mode = QSettings("SnooPy", "SnooPy").value("theme", "dark")
    _use(mode)
    app.setStyle("Fusion")
    pal = QPalette()
    for role, c in [(QPalette.Window, BG), (QPalette.WindowText, FG), (QPalette.Base, BG2),
                    (QPalette.AlternateBase, PANEL), (QPalette.Text, FG), (QPalette.Button, PANEL),
                    (QPalette.ButtonText, FG), (QPalette.Highlight, SEL),
                    (QPalette.HighlightedText, FG), (QPalette.ToolTipBase, PANEL), (QPalette.ToolTipText, FG),
                    (QPalette.PlaceholderText, DIM)]:
        pal.setColor(role, QColor(c))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):    # désactivé : estompé
        pal.setColor(QPalette.Disabled, role, QColor(DIM))
    app.setPalette(pal)
    app.setStyleSheet(_qss())
    app.setFont(QFont("Segoe UI", 9))
    pg.setConfigOptions(background=BG, foreground=DIM, antialias=False, useOpenGL=False)
