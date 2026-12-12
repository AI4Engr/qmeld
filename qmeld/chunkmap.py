"""Overview strip showing where a pane's changes are in the whole file."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from qmeld import theme

WIDTH = 12
# meld:overscroll / map-overlay: translucent box marking the visible part
OVERLAY = QColor(128, 128, 128, 55)


class ChunkMap(QWidget):
    def __init__(self, view, pane: int, parent=None):
        super().__init__(parent)
        self.view = view
        self.pane = pane
        self.chunks: list = []
        self._pixmap: QPixmap | None = None
        self._pixmap_key = None
        self.setFixedWidth(WIDTH)

    def set_chunks(self, chunks: list) -> None:
        self.chunks = chunks
        self._pixmap = None
        self.update()

    def _editor(self):
        return self.view.editors[self.pane]

    def _scale(self) -> float:
        return self.height() / max(1, self._editor().document().blockCount())

    def _render_chunks(self) -> QPixmap:
        """The chunk marks only change with the chunks or the size, not with
        scrolling, so they are drawn once and reused."""
        dpr = self.devicePixelRatioF()
        pix = QPixmap(self.size() * dpr)
        pix.setDevicePixelRatio(dpr)
        painter = QPainter(pix)
        base = self._editor().palette().base()
        painter.fillRect(self.rect(), base)
        colors = theme.chunk_colors(base.color())
        scale = self._scale()
        for chunk in self.chunks:
            top = chunk.start_a * scale
            h = max(2.0, (chunk.end_a - chunk.start_a) * scale)
            painter.fillRect(QRectF(1, top, self.width() - 2, h), colors[chunk.tag].line)
        painter.end()
        return pix

    def paintEvent(self, event):
        ed = self._editor()
        key = (self.size(), self.devicePixelRatioF(), ed.document().blockCount())
        if self._pixmap is None or self._pixmap_key != key:
            self._pixmap, self._pixmap_key = self._render_chunks(), key
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._pixmap)
        scale = self._scale()

        first = ed.line_for_y(0)
        last = ed.line_for_y(ed.viewport().height())
        if first > 0 or last < ed.document().blockCount() - 1:  # not when everything shows
            painter.fillRect(
                QRectF(0, first * scale, self.width(), max(2.0, (last - first + 1) * scale)),
                OVERLAY,
            )
        painter.end()

    def _scroll_to(self, y: float) -> None:
        ed = self._editor()
        frac = min(max(y / max(1, self.height()), 0.0), 1.0)
        total = ed.document().blockCount()
        ed.stop_scrolling()
        ed.scroll_to_pixel((frac * total - ed.visible_lines() / 2) * ed.line_height())

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._scroll_to(event.position().y())

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._scroll_to(event.position().y())
