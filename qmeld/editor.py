"""Text pane that paints Meld-style diff chunk backgrounds."""
from __future__ import annotations

from bisect import bisect_right

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QPainter
from PySide6.QtWidgets import QPlainTextEdit

from qmeld import theme


class DiffEditor(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        # We paint the base fill ourselves so chunk colours sit under the text.
        self.setBackgroundVisible(False)
        self._starts: list[int] = []
        self._chunks: list = []

    def set_chunks(self, chunks) -> None:
        """``chunks``: sorted, non-overlapping, in this pane's line numbers."""
        self._chunks = sorted(chunks, key=lambda c: c.start_a)
        self._starts = [c.start_a for c in self._chunks]
        self.viewport().update()

    def _chunk_at(self, line: int):
        i = bisect_right(self._starts, line) - 1
        if i >= 0:
            c = self._chunks[i]
            if line < c.end_a:
                return c
        return None

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        base = self.palette().base()
        painter.fillRect(event.rect(), base)
        colors = theme.chunk_colors(base.color())

        width = self.viewport().width()
        height = self.viewport().height()
        block = self.firstVisibleBlock()
        offset = self.contentOffset()
        while block.isValid():
            geo = self.blockBoundingGeometry(block).translated(offset)
            top, bottom = geo.top(), geo.bottom()
            if top > height:
                break
            if bottom >= 0 and block.isVisible():
                line = block.blockNumber()
                chunk = self._chunk_at(line)
                if chunk is not None:
                    col = colors[chunk.tag]
                    painter.fillRect(0, int(top), width, int(bottom - top), col.fill)
                    painter.setPen(col.line)
                    if line == chunk.start_a:
                        painter.drawLine(0, int(top), width, int(top))
                    if line == chunk.end_a - 1:
                        y = int(bottom) - 1
                        painter.drawLine(0, y, width, y)
            block = block.next()
        painter.end()
        super().paintEvent(event)

    def line_height(self) -> float:
        return self.blockBoundingRect(self.document().firstBlock()).height() or 1.0
