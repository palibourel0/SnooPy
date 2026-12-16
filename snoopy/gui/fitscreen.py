"""Aucune fenêtre plus grande que l'écran : les boutons du bas ne passent jamais sous la barre des
tâches. Vaut pour toutes les fenêtres (plugins compris), sans rien à faire dans chacune.

Une fenêtre trop grande est réduite à la place disponible et remontée si besoin. Si son contenu ne
peut pas être réduit assez, il passe dans une zone défilante ; la dernière ligne (boutons) reste
toujours visible."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer
from PySide6.QtWidgets import (QAbstractButton, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QMessageBox,
                               QScrollArea, QVBoxLayout, QWidget)


class _Body(QScrollArea):
    """Contenu défilant verticalement, à sa largeur minimale au moins."""

    def __init__(self, inner):
        super().__init__()
        self.setFrameShape(QFrame.NoFrame)
        self.setWidgetResizable(True)
        self.setWidget(inner)

    def minimumSizeHint(self):
        return QSize(self.widget().minimumSizeHint().width() + self.verticalScrollBar().sizeHint().width(), 120)

    def sizeHint(self):
        return self.widget().sizeHint()


def _has_buttons(item) -> bool:
    w, lay = item.widget(), item.layout()
    if w is not None:
        return isinstance(w, (QDialogButtonBox, QAbstractButton))
    return isinstance(lay, QHBoxLayout) and any(
        isinstance(lay.itemAt(i).widget(), (QAbstractButton, QDialogButtonBox)) for i in range(lay.count()))


def _scroll(dlg) -> bool:
    """Contenu du dialogue mis dans une zone défilante, la ligne de boutons du bas exceptée."""
    old = dlg.layout()
    if dlg.property("fit_scrolled") or not isinstance(old, QVBoxLayout) or old.count() < 1:
        return False
    foot = old.takeAt(old.count() - 1) if old.count() > 1 and _has_buttons(old.itemAt(old.count() - 1)) else None
    inner = QWidget()
    inner.setLayout(old)                              # widgets et disposition changent de parent
    lay = QVBoxLayout(dlg)
    lay.addWidget(_Body(inner), 1)
    if foot is not None:
        if foot.widget() is not None:
            lay.addWidget(foot.widget())
        else:
            foot.layout().setParent(None)
            lay.addLayout(foot.layout())
    dlg.setProperty("fit_scrolled", True)
    return True


def fit(w, area=None) -> None:
    """Ramène la fenêtre `w` dans la place disponible de son écran (barre des tâches exclue)."""
    if not w.isVisible() or w.isMaximized() or w.isFullScreen() or w.isMinimized():
        return
    area = area or w.screen().availableGeometry()
    extra_h = w.frameGeometry().height() - w.height()
    extra_w = w.frameGeometry().width() - w.width()
    room_h, room_w = area.height() - extra_h, area.width() - extra_w
    least = max(w.minimumSizeHint().height(), w.minimumHeight())
    if least > room_h and isinstance(w, QDialog) and not isinstance(w, QMessageBox):
        w.setMinimumHeight(0)
        _scroll(w)
    if w.height() > room_h or w.width() > room_w:
        w.resize(min(w.width(), room_w), min(w.height(), room_h))
    f = w.frameGeometry()
    x = max(area.left(), min(f.left(), area.right() + 1 - f.width()))
    y = max(area.top(), min(f.top(), area.bottom() + 1 - f.height()))
    if (x, y) != (f.left(), f.top()):
        w.move(x, y)


class _Filter(QObject):
    def eventFilter(self, w, ev):
        if ev.type() == QEvent.Type.Show and isinstance(w, QWidget) and w.isWindow() \
                and w.windowType() in (Qt.WindowType.Window, Qt.WindowType.Dialog):
            QTimer.singleShot(0, w, lambda: fit(w))        # le cadre de la fenêtre est connu ensuite
        return False


def install(app) -> None:
    if getattr(app, "_fit_filter", None) is None:
        app._fit_filter = _Filter(app)
        app.installEventFilter(app._fit_filter)
