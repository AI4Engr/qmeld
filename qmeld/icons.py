"""Small toolbar icons drawn in the current text colour.

There is no icon theme to ask on Windows, and the stock Qt icons lack
undo, redo and find.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

SIZE = 32  # drawn at 2x for sharpness; Qt scales it down


def _pixmap(draw, color: QColor) -> QPixmap:
    pm = QPixmap(SIZE, SIZE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(color, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    draw(p, color)
    p.end()
    pm.setDevicePixelRatio(2.0)
    return pm


def _undo(p: QPainter, color: QColor, flip: bool = False) -> None:
    if flip:
        p.translate(SIZE, 0)
        p.scale(-1, 1)
    arc = QPainterPath()
    arc.moveTo(9, 13)
    arc.cubicTo(26, 6, 30, 24, 14, 26)
    p.drawPath(arc)
    head = QPainterPath()
    head.moveTo(4, 14)
    head.lineTo(13, 6)
    head.lineTo(13, 20)
    head.closeSubpath()
    p.setBrush(color)
    p.drawPath(head)


def _redo(p: QPainter, color: QColor) -> None:
    _undo(p, color, flip=True)


def _find(p: QPainter, color: QColor) -> None:
    p.drawEllipse(QRectF(5, 5, 15, 15))
    p.drawLine(QPointF(18, 18), QPointF(27, 27))


DRAWERS = {"undo": _undo, "redo": _redo, "find": _find}


def icon(name: str, color: QColor) -> QIcon | None:
    draw = DRAWERS.get(name)
    return QIcon(_pixmap(draw, color)) if draw else None
