"""Text pane that paints Meld-style diff chunk backgrounds."""
from __future__ import annotations

from bisect import bisect_left, bisect_right

from PySide6.QtCore import QPoint, QRectF, Signal
from PySide6.QtGui import QFontDatabase, QPainter
from PySide6.QtWidgets import QPlainTextEdit

from qmeld import theme


class DiffEditor(QPlainTextEdit):
    focused = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        # We paint the base fill ourselves so chunk colours sit under the text.
        self.setBackgroundVisible(False)
        self._starts: list[int] = []
        self._chunks: list = []
        self._empty_starts: list[int] = []
        self._empty: list = []
        self._current = None
        #: Called as ``provider(first, last)`` -> {line: [(col_lo, col_hi)]}
        #: for the visible lines, in UTF-16 columns (what Qt uses).
        self.inline_provider = None

    def set_chunks(self, chunks) -> None:
        """``chunks``: sorted, non-overlapping, in this pane's line numbers."""
        self._chunks = sorted(chunks, key=lambda c: c.start_a)
        self._starts = [c.start_a for c in self._chunks]
        # Chunks with no lines in this pane (the other side inserted text) are
        # drawn as a marker line between two lines.
        self._empty = [c for c in self._chunks if c.start_a == c.end_a]
        self._empty_starts = [c.start_a for c in self._empty]
        self.viewport().update()

    def _paint_inline(self, painter, block, top, height, color, inline) -> None:
        segments = inline.get(block.blockNumber())
        layout = block.layout()
        if not segments or layout is None or layout.lineCount() == 0:
            return
        line = layout.lineAt(0)
        dx = self.contentOffset().x()
        for lo, hi in segments:
            x0 = line.cursorToX(lo)[0]
            x1 = line.cursorToX(hi)[0]
            painter.fillRect(QRectF(dx + x0, top, x1 - x0, height), color)

    def set_current_chunk(self, chunk) -> None:
        """Chunk (in this pane's coordinates) to highlight, or None."""
        if chunk != self._current:
            self._current = chunk
            self.viewport().update()

    # -- geometry (viewport coordinates) ------------------------------------
    #
    # With wrapping off every block has the same height and scrolling is by
    # whole lines, so positions are extrapolated from the first visible block.
    # That also works for lines far off-screen, which the link map needs.

    def _first_line_and_top(self) -> tuple[int, float]:
        block = self.firstVisibleBlock()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        return block.blockNumber(), top

    def viewport_top_in(self, widget) -> int:
        """Where this editor's viewport starts, in ``widget``'s coordinates.

        ``QWidget.mapTo`` only works for ancestors; the link map and gutters
        are siblings, so go via global coordinates.
        """
        return widget.mapFromGlobal(self.viewport().mapToGlobal(QPoint(0, 0))).y()

    def y_for_line(self, line: int) -> float:
        """Top of ``line``; for a line past the end, the bottom of the text."""
        count = self.document().blockCount()
        first, top = self._first_line_and_top()
        return top + (min(line, count) - first) * self.line_height()

    def line_for_y(self, y: float) -> int:
        """Line containing viewport ``y``, clamped to the document."""
        first, top = self._first_line_and_top()
        line = first + int((y - top) // self.line_height())
        return max(0, min(line, self.document().blockCount() - 1))

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focused.emit()

    def text(self) -> str:
        """Document text with LF line ends, one line per block.

        ``toPlainText()`` is not usable for comparing or saving: it turns
        non-breaking spaces into plain spaces and splits U+2028 into extra
        lines, which would silently alter files.
        """
        doc = self.document()
        return "\n".join(
            doc.findBlockByNumber(i).text() for i in range(doc.blockCount())
        )

    def line_text(self, start: int, end: int) -> str:
        """Text of lines [start, end) as Meld's ``get_text`` between the
        start-of-line iterators: the final newline is included unless the
        range reaches the end of the buffer."""
        doc = self.document()
        count = doc.blockCount()
        if start >= end or start >= count:
            return ""
        last = min(end, count)
        text = "\n".join(doc.findBlockByNumber(i).text() for i in range(start, last))
        return text + "\n" if end < count else text

    def line_pos(self, line: int) -> int:
        """Document position of the start of ``line``, or the end of the
        document if ``line`` is past the last one."""
        doc = self.document()
        if line >= doc.blockCount():
            return doc.characterCount() - 1
        return doc.findBlockByNumber(line).position()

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
        inline = (
            self.inline_provider(block.blockNumber(), self.line_for_y(height))
            if self.inline_provider
            else {}
        )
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
                    if chunk == self._current:
                        painter.fillRect(
                            0,
                            int(top),
                            width,
                            int(bottom - top),
                            theme.current_chunk_highlight(base.color()),
                        )
                    self._paint_inline(
                        painter,
                        block,
                        top,
                        bottom - top,
                        theme.inline_color(base.color()),
                        inline,
                    )
                    painter.setPen(col.line)
                    if line == chunk.start_a:
                        painter.drawLine(0, int(top), width, int(top))
                    if line == chunk.end_a - 1:
                        y = int(bottom) - 1
                        painter.drawLine(0, y, width, y)
            block = block.next()
        self._paint_empty_chunks(painter, colors, width, height)
        painter.end()
        super().paintEvent(event)

    def _paint_empty_chunks(self, painter, colors, width, height) -> None:
        if not self._empty:
            return
        lo = bisect_left(self._empty_starts, self.line_for_y(0))
        hi = bisect_right(self._empty_starts, self.line_for_y(height) + 1)
        for chunk in self._empty[lo:hi]:
            y = int(self.y_for_line(chunk.start_a))
            painter.fillRect(0, y - 1, width, 2, colors[chunk.tag].line)

    def line_height(self) -> float:
        return self.blockBoundingRect(self.document().firstBlock()).height() or 1.0
