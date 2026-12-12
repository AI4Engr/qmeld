"""The curved bands joining matching chunks of two neighbouring panes.

Geometry is a port of Meld's ``meld/linkmap.py``.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from qmeld import theme

# Rounded corner radius for changes whose other end is off-screen.
RADIUS = 3
WIDTH = 28


class LinkMap(QWidget):
    def __init__(self, view, left: int, right: int, parent=None):
        super().__init__(parent)
        self.view = view
        self.left = left
        self.right = right
        self.setFixedWidth(WIDTH)

    def _offsets(self):
        eds = (self.view.editors[self.left], self.view.editors[self.right])
        return eds, [ed.viewport_top_in(self) for ed in eds]

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), self.view.editors[self.left].palette().base())

        eds, y_off = self._offsets()
        heights = [ed.viewport().height() for ed in eds]
        painter.setClipRect(0, min(y_off), self.width(), max(heights))
        colors = theme.chunk_colors(eds[0].palette().base().color())
        highlight = theme.current_chunk_highlight(eds[0].palette().base().color())
        current = self.view.current_chunk_for(self.left, self.right)

        # Chunk visibility is judged against the shorter viewport, like Meld
        # (which uses the widget height for both).
        height = self.height()
        visible = (
            eds[0].line_for_y(0),
            eds[0].line_for_y(height),
            eds[1].line_for_y(0),
            eds[1].line_for_y(height),
        )

        x0, x1, x2 = -0.5, self.width() / 2, self.width() + 0.5

        def y_of(side: int, line: int) -> float:
            return eds[side].y_for_line(line) + y_off[side]

        differ = self.view.model.differ
        for c in differ.pair_changes(self.left, self.right, visible):
            f0, f1 = (y_of(0, line) for line in (c.start_a, c.end_a))
            t0, t1 = (y_of(1, line) for line in (c.start_b, c.end_b))
            # We want the last pixel of the previous line.
            f1 = f1 if f1 == f0 else f1 - 1
            t1 = t1 if t1 == t0 else t1 - 1

            path = QPainterPath()
            if (t0 < 0 and t1 < 0) or (t0 > height and t1 > height):
                # Far end off-screen: just a small rounded tab on this side.
                if f0 == f1:
                    continue
                self._tab(path, x0, f0 - 0.5, f1 + 0.5, left_side=True)
            elif (f0 < 0 and f1 < 0) or (f0 > height and f1 > height):
                if t0 == t1:
                    continue
                self._tab(path, x2, t0 - 0.5, t1 + 0.5, left_side=False)
            else:
                path.moveTo(x0, f0 - 0.5)
                path.cubicTo(x1, f0 - 0.5, x1, t0 - 0.5, x2, t0 - 0.5)
                path.lineTo(x2, t1 + 0.5)
                path.cubicTo(x1, t1 + 0.5, x1, f1 + 0.5, x0, f1 + 0.5)
                path.closeSubpath()

            col = colors[c.tag]
            if self.view.is_settled(self.left, self.right, c):
                base = eds[0].palette().base().color()
                col = theme.ChunkColors(theme.dimmed(col.fill, base), theme.dimmed(col.line, base))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.fillPath(path, col.fill)
            if c == current:
                painter.fillPath(path, highlight)
            painter.setPen(QPen(col.line, 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        painter.end()

    @staticmethod
    def _tab(path: QPainterPath, x: float, top: float, bottom: float, left_side: bool):
        """A half-rounded bar hugging the left or right edge of the widget.

        ``arcTo`` angles are counter-clockwise, unlike cairo's clockwise ones
        used by Meld, so the sweeps are mirrored.
        """
        r = RADIUS
        d = 2 * r
        if left_side:
            path.moveTo(x, top)
            path.arcTo(QRectF(x - r, top, d, d), 90, -90)
            path.lineTo(x + r, bottom - r)
            path.arcTo(QRectF(x - r, bottom - d, d, d), 0, -90)
        else:
            path.moveTo(x, top)
            path.arcTo(QRectF(x - r, top, d, d), 90, 90)
            path.lineTo(x - r, bottom - r)
            path.arcTo(QRectF(x - r, bottom - d, d, d), 180, 90)
        path.closeSubpath()
