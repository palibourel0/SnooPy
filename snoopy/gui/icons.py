"""Petites icônes dessinées (pas de fichier image) : œil (visibilité), cadenas
(lecture seule), clavier (piste active = scorée au clavier). Couleur = texte de la palette."""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _color(color):
    if color:
        return QColor(color)
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    return app.palette().windowText().color() if app is not None else QColor("#c0caf5")


def _pix(size):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    return pm, p


@lru_cache(maxsize=32)
def _eye(size, color):
    pm, p = _pix(size)
    c = _color(color)
    pen = QPen(c, max(1.2, size / 11))
    p.setPen(pen)
    s = float(size)
    path = QPainterPath(QPointF(0.06 * s, 0.5 * s))
    path.quadTo(QPointF(0.5 * s, 0.05 * s), QPointF(0.94 * s, 0.5 * s))
    path.quadTo(QPointF(0.5 * s, 0.95 * s), QPointF(0.06 * s, 0.5 * s))
    p.drawPath(path)
    p.setBrush(c)
    r = 0.16 * s
    p.drawEllipse(QPointF(0.5 * s, 0.5 * s), r, r)
    p.end()
    return pm


@lru_cache(maxsize=32)
def _lock(size, color):
    pm, p = _pix(size)
    c = _color(color)
    s = float(size)
    p.setPen(QPen(c, max(1.2, s / 10)))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(0.3 * s, 0.08 * s, 0.4 * s, 0.5 * s), 0, 180 * 16)
    p.drawLine(QPointF(0.3 * s, 0.33 * s), QPointF(0.3 * s, 0.46 * s))
    p.drawLine(QPointF(0.7 * s, 0.33 * s), QPointF(0.7 * s, 0.46 * s))
    p.setPen(Qt.NoPen)
    p.setBrush(c)
    p.drawRoundedRect(QRectF(0.18 * s, 0.44 * s, 0.64 * s, 0.48 * s), 0.08 * s, 0.08 * s)
    p.end()
    return pm


@lru_cache(maxsize=32)
def _keyboard(size, color):
    pm, p = _pix(size)
    c = _color(color)
    s = float(size)
    p.setPen(QPen(c, max(1.0, s / 14)))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(0.05 * s, 0.22 * s, 0.9 * s, 0.56 * s), 0.08 * s, 0.08 * s)
    p.setPen(Qt.NoPen)
    p.setBrush(c)
    k = 0.11 * s
    for row, y in enumerate((0.32, 0.47)):
        for i in range(5 - row):
            p.drawRect(QRectF((0.15 + row * 0.07 + i * 0.15) * s, y * s, k, k))
    p.drawRect(QRectF(0.3 * s, 0.62 * s, 0.4 * s, 0.08 * s))
    p.end()
    return pm


def eye_pixmap(size=14, color=None):
    return _eye(size, color)


def lock_pixmap(size=14, color=None):
    return _lock(size, color)


def keyboard_pixmap(size=14, color=None):
    return _keyboard(size, color)


def eye_icon(size=14, color=None):
    return QIcon(_eye(size, color))


def lock_icon(size=14, color=None):
    return QIcon(_lock(size, color))


def keyboard_icon(size=14, color=None):
    return QIcon(_keyboard(size, color))


@lru_cache(maxsize=8)
def track_icon(active, read_only, color=None):
    """Icône d'une piste dans une liste : clavier si active, cadenas si lecture seule (30 × 14)."""
    pm = QPixmap(30, 14)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    if active:
        p.drawPixmap(0, 0, _keyboard(14, color))
    if read_only:
        p.drawPixmap(16, 1, _lock(12, color))
    p.end()
    return QIcon(pm)
