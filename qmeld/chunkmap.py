"""Overview strip showing where a pane's changes are in the whole file."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

from qmeld import theme

WIDTH = 14
# meld:overscroll / map-overlay: translucent box marking the visible part
OVERLAY = QColor(100, 100, 100, 100)


class ChunkMap(QWidget):
    def __init__(self, view, pane: int, parent=None):
        super().__init__(parent)
        self.view = view
        self.pane = pane
        self.chunks: list = []
        self.setFixedWidth(WIDTH)

    def set_chunks(self, chunks: list) -> None:
        self.chunks = chunks
        self.update()

    def _editor(self):
        return self.view.editors[self.pane]

    def _scale(self) -> float:
        return self.height() / max(1, self._editor().document().blockCount())

    def paintEvent(self, event):
        ed = self._editor()
        painter = QPainter(self)
        base = ed.palette().base()
        painter.fillRect(self.rect(), base)
        colors = theme.chunk_colors(base.color())
        scale = self._scale()
        for chunk in self.chunks:
            top = chunk.start_a * scale
            h = max(2.0, (chunk.end_a - chunk.start_a) * scale)
            col = colors[chunk.tag]
            painter.fillRect(QRectF(1, top, self.width() - 2, h), col.line)

        first = ed.line_for_y(0)
        last = ed.line_for_y(ed.viewport().height())
        painter.fillRect(
            QRectF(0, first * scale, self.width(), max(2.0, (last - first + 1) * scale)),
            OVERLAY,
        )
        painter.end()

    def _scroll_to(self, y: float) -> None:
        bar = self._editor().verticalScrollBar()
        frac = min(max(y / max(1, self.height()), 0.0), 1.0)
        total = bar.maximum() + bar.pageStep()
        bar.setValue(int(frac * total - bar.pageStep() / 2))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._scroll_to(event.position().y())

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._scroll_to(event.position().y())
