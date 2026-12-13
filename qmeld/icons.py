"""Small toolbar icons drawn in the current text colour.

There is no icon theme to ask on Windows, and the stock Qt icons lack
undo, redo and find.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

SIZE = 32  # drawn at 2x for sharpness; Qt scales it down


def _pixmap(draw, color: QColor, px: int = SIZE, width: float = 3.0) -> QPixmap:
    """``draw`` works on a 32 x 32 canvas; it is scaled to ``px`` pixels."""
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(px / SIZE, px / SIZE)
    pen = QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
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


def _plus_badge(p: QPainter) -> None:
    """A plus in the bottom right corner, with a gap cut around it."""
    p.save()
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(Qt.GlobalColor.black)
    p.drawEllipse(QRectF(15.5, 15.5, 16, 16))
    p.restore()
    p.drawLine(QPointF(23.5, 18.5), QPointF(23.5, 28.5))
    p.drawLine(QPointF(18.5, 23.5), QPointF(28.5, 23.5))


def _new_file(p: QPainter, color: QColor) -> None:
    page = QPainterPath()
    page.moveTo(17, 3.5)
    page.lineTo(6.5, 3.5)
    page.lineTo(6.5, 28.5)
    page.lineTo(14, 28.5)
    p.drawPath(page)
    top = QPainterPath()
    top.moveTo(17, 3.5)
    top.lineTo(25.5, 12)
    top.lineTo(25.5, 15)
    p.drawPath(top)
    fold = QPainterPath()
    fold.moveTo(17, 3.5)
    fold.lineTo(17, 12)
    fold.lineTo(25.5, 12)
    p.drawPath(fold)
    _plus_badge(p)


def _new_folder(p: QPainter, color: QColor) -> None:
    folder = QPainterPath()
    folder.moveTo(14, 25.5)
    folder.lineTo(4.5, 25.5)
    folder.lineTo(4.5, 7.5)
    folder.lineTo(12, 7.5)
    folder.lineTo(15, 11)
    folder.lineTo(27.5, 11)
    folder.lineTo(27.5, 15)
    p.drawPath(folder)
    _plus_badge(p)


def _new_repository(p: QPainter, color: QColor) -> None:
    clock = QPainterPath()
    clock.arcMoveTo(QRectF(4.5, 4.5, 22, 22), 270)
    clock.arcTo(QRectF(4.5, 4.5, 22, 22), 270, -285)
    p.drawPath(clock)
    p.drawLine(QPointF(15.5, 9.5), QPointF(15.5, 15.5))
    p.drawLine(QPointF(15.5, 15.5), QPointF(11.5, 18))
    _plus_badge(p)


def _chevron(*points: tuple[float, float]):
    def draw(p: QPainter, color: QColor) -> None:
        path = QPainterPath()
        path.moveTo(*points[0])
        for pt in points[1:]:
            path.lineTo(*pt)
        p.drawPath(path)
    return draw


def _refresh(p: QPainter, color: QColor) -> None:
    box = QRectF(6, 6, 20, 20)
    arc = QPainterPath()
    arc.arcMoveTo(box, 70)
    arc.arcTo(box, 70, 290)
    p.drawPath(arc)
    head = QPainterPath()  # at the open end, pointing along the arc
    head.moveTo(14, 2.5)
    head.lineTo(22, 6.5)
    head.lineTo(15, 12)
    head.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawPath(head)


def _delete(p: QPainter, color: QColor) -> None:
    p.drawLine(QPointF(6, 8.5), QPointF(26, 8.5))
    p.drawPolyline([QPointF(12.5, 8.5), QPointF(12.5, 4.5), QPointF(19.5, 4.5), QPointF(19.5, 8.5)])
    p.drawPolyline([QPointF(9, 8.5), QPointF(10.5, 27.5), QPointF(21.5, 27.5), QPointF(23, 8.5)])
    p.drawLine(QPointF(14, 13), QPointF(14, 23))
    p.drawLine(QPointF(18, 13), QPointF(18, 23))


def _save(p: QPainter, color: QColor) -> None:
    p.drawLine(QPointF(16, 4), QPointF(16, 19))
    p.drawPolyline([QPointF(9.5, 13), QPointF(16, 19.5), QPointF(22.5, 13)])
    p.drawPolyline([QPointF(5, 20), QPointF(5, 27), QPointF(27, 27), QPointF(27, 20)])


DRAWERS = {
    # Adwaita's symbolic icons, as Meld shows them
    "save": _save,
    "previous-change": _chevron((7, 20.5), (16, 11.5), (25, 20.5)),
    "next-change": _chevron((7, 11.5), (16, 20.5), (25, 11.5)),
    "push-left": _chevron((20.5, 7), (11.5, 16), (20.5, 25)),
    "push-right": _chevron((11.5, 7), (20.5, 16), (11.5, 25)),
    "copy-left": _chevron((20.5, 7), (11.5, 16), (20.5, 25)),
    "copy-right": _chevron((11.5, 7), (20.5, 16), (11.5, 25)),
    "refresh": _refresh,
    "delete": _delete,
    "undo": _undo,
    "redo": _redo,
    "find": _find,
    "new-file": _new_file,
    "new-folder": _new_folder,
    "new-repository": _new_repository,
}


TOOL_WIDTH = 4.0  # 2px at 16px: Adwaita's stroke


def icon(name: str, color: QColor, size: int = 16) -> QIcon | None:
    """A toolbar icon, drawn for each screen scale so the lines stay sharp."""
    draw = DRAWERS.get(name)
    if draw is None:
        return None
    result = QIcon()
    for dpr in (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0):
        pm = _pixmap(draw, color, round(size * dpr), width=TOOL_WIDTH)
        pm.setDevicePixelRatio(dpr)
        result.addPixmap(pm)
    return result


def large_icon(name: str, color: QColor, size: int = 48, dpr: float = 2.0) -> QIcon:
    """A big, thin-lined icon (the New comparison page), sharp at ``dpr``."""
    pm = _pixmap(DRAWERS[name], color, int(size * dpr), width=2.2)
    pm.setDevicePixelRatio(dpr)
    return QIcon(pm)
