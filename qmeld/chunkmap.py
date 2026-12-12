"""Overview strip (diff map): where a pane's changes are in the whole file.

It is also the pane's vertical scroll bar: dragging scrolls, and clicking on a
mark goes to that change. The current change is outlined, and conflicts that
are still open stand out from the ones already settled.
"""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QToolTip, QWidget

from qmeld import theme

WIDTH = 14
# meld:overscroll / map-overlay: translucent box marking the visible part
OVERLAY = QColor(128, 128, 128, 55)
OVERLAY_EDGE = QColor(128, 128, 128, 140)
MIN_MARK = 3.0  # px; a one-line change in a huge file must still be visible
HIT_SLOP = 3.0  # px around a mark that still count as a click on it
TAG_NAMES = {"insert": "Added", "delete": "Deleted", "replace": "Changed", "conflict": "Conflict"}


@dataclass(frozen=True)
class Mark:
    index: int  # the change's number (go_to_chunk, differ.conflicts)
    chunk: object
    open: bool  # an unresolved conflict
    dimmed: bool  # settled: drawn faded
    top: float
    bottom: float


class ChunkMap(QWidget):
    def __init__(self, view, pane: int, parent=None):
        super().__init__(parent)
        self.view = view
        self.pane = pane
        self.chunks: list = []  # (index, chunk), in file order
        self.open_changes: set[int] = set()
        self.dimmed_changes: set[int] = set()
        self.marks: list[Mark] = []
        self._tops: list[float] = []
        self._pixmap: QPixmap | None = None
        self._pixmap_key = None
        self._dragging = False
        self._hover: Mark | None = None
        self.setFixedWidth(WIDTH)
        self.setMouseTracking(True)

    def set_chunks(self, chunks: list, open_changes=(), dimmed_changes=()) -> None:
        """``chunks``: ``(index, chunk)`` pairs, or bare chunks (numbered in order)."""
        if chunks and not isinstance(chunks[0], tuple):
            chunks = list(enumerate(chunks))
        self.chunks = chunks
        self.open_changes = set(open_changes)
        self.dimmed_changes = set(dimmed_changes)
        self._pixmap = None
        self.update()

    def _editor(self):
        return self.view.editors[self.pane]

    def _lines(self) -> float:
        """Lines the strip stands for: the whole file, but at least what fits on
        screen. A file shorter than the window then keeps its marks level with
        its lines, as a scroll bar's thumb does, instead of being stretched."""
        ed = self._editor()
        return max(1.0, ed.document().blockCount(), ed.visible_lines())

    def _scale(self) -> float:
        return self.height() / self._lines()

    # -- drawing --------------------------------------------------------------

    def _layout_marks(self) -> None:
        scale = self._scale()
        self.marks = []
        for index, chunk in self.chunks:
            top = chunk.start_a * scale
            bottom = top + max(MIN_MARK, (chunk.end_a - chunk.start_a) * scale)
            self.marks.append(
                Mark(index, chunk, index in self.open_changes, index in self.dimmed_changes, top, bottom)
            )
        self._tops = [m.top for m in self.marks]

    def _render_chunks(self) -> QPixmap:
        """The marks only change with the chunks or the size, not with
        scrolling or the cursor, so they are drawn once and reused."""
        dpr = self.devicePixelRatioF()
        pix = QPixmap(self.size() * dpr)
        pix.setDevicePixelRatio(dpr)
        painter = QPainter(pix)
        base = self._editor().palette().base()
        painter.fillRect(self.rect(), base)
        colors = theme.chunk_colors(base.color())
        three = self.view.num_panes == 3
        self._layout_marks()
        for mark in self.marks:
            tag = mark.chunk.tag
            if tag == "conflict" and three and not mark.open:
                # settled by hand: no longer a conflict, drawn as an ordinary change
                tag = "replace"
            color = colors[tag].line
            if mark.dimmed:
                color = theme.dimmed(color, base.color())
            if mark.open:  # full width, with a dark edge so it stands out
                painter.fillRect(QRectF(0, mark.top, self.width(), mark.bottom - mark.top), color)
                painter.fillRect(QRectF(0, mark.top, 2, mark.bottom - mark.top), colors["conflict"].line.darker(160))
            else:
                painter.fillRect(
                    QRectF(2, mark.top, self.width() - 4, mark.bottom - mark.top), color
                )
        painter.end()
        return pix

    def _ensure_marks(self) -> QPixmap:
        ed = self._editor()
        key = (self.size(), self.devicePixelRatioF(), ed.document().blockCount(), round(self._lines(), 2), theme.generation)
        if self._pixmap is None or self._pixmap_key != key:
            self._pixmap, self._pixmap_key = self._render_chunks(), key
        return self._pixmap

    def _current_mark(self) -> Mark | None:
        cur = self.view.cursor_chunk
        if cur is None:
            return None
        return next((m for m in self.marks if m.index == cur), None)

    def paintEvent(self, event):
        ed = self._editor()
        pix = self._ensure_marks()
        painter = QPainter(self)
        painter.drawPixmap(0, 0, pix)
        scale = self._scale()
        total = ed.document().blockCount()

        mark = self._current_mark()
        if mark is not None:
            base = ed.palette().base().color()
            pen = QPen(QColor(255, 255, 255) if theme.is_dark(base) else QColor(0, 0, 0))
            pen.setWidthF(1.0)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(0.5, mark.top - 0.5, self.width() - 1, mark.bottom - mark.top + 1))

        visible = ed.visible_lines()
        if visible < total:  # not when everything shows
            top = ed.line_position() * scale
            box = QRectF(0, top, self.width(), max(MIN_MARK, visible * scale))
            painter.fillRect(box, OVERLAY)
            painter.setPen(OVERLAY_EDGE)
            painter.drawLine(box.topLeft(), box.topRight())
            painter.drawLine(box.bottomLeft(), box.bottomRight())
        painter.end()

    # -- hit testing ----------------------------------------------------------

    def mark_at(self, y: float) -> Mark | None:
        """The mark under (or within a few pixels of) ``y``; the nearest wins."""
        self._ensure_marks()
        if not self.marks:
            return None
        # marks are sorted by top; only those starting within reach can match
        lo = bisect_left(self._tops, y - HIT_SLOP - 2 * MIN_MARK)
        best, best_dist = None, None
        for mark in self.marks[max(0, lo - 8) :]:
            if mark.top > y + HIT_SLOP:
                break
            if mark.top - HIT_SLOP <= y <= mark.bottom + HIT_SLOP:
                dist = abs((mark.top + mark.bottom) / 2 - y)
                if best is None or dist < best_dist:
                    best, best_dist = mark, dist
        return best

    def describe(self, mark: Mark) -> str:
        total = self.view.model.differ.diff_count()
        chunk = mark.chunk
        first, last = chunk.start_a + 1, max(chunk.end_a, chunk.start_a + 1)
        where = f"line {first}" if last == first else f"lines {first}–{last}"
        what = "Unresolved conflict" if mark.open else TAG_NAMES.get(chunk.tag, "Change")
        return f"{what}: change {mark.index + 1} of {total}, {where}"

    # -- mouse ----------------------------------------------------------------

    def _scroll_to(self, y: float) -> None:
        ed = self._editor()
        frac = min(max(y / max(1, self.height()), 0.0), 1.0)
        ed.stop_scrolling()
        ed.scroll_to_pixel((frac * self._lines() - ed.visible_lines() / 2) * ed.line_height())

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        mark = self.mark_at(event.position().y())
        if mark is not None:
            self._dragging = False
            self.view.go_to_chunk(mark.index, self.pane)
        else:
            self._dragging = True
            self._scroll_to(event.position().y())

    def mouseReleaseEvent(self, event):
        self._dragging = False

    def mouseMoveEvent(self, event):
        y = event.position().y()
        if event.buttons() & Qt.MouseButton.LeftButton:
            if self._dragging:
                self._scroll_to(y)
            return
        mark = self.mark_at(y)
        if mark is not self._hover:
            self._hover = mark
            self.setCursor(Qt.CursorShape.PointingHandCursor if mark else Qt.CursorShape.ArrowCursor)
            self.setToolTip(self.describe(mark) if mark else "")
            if mark is not None and QToolTip.isVisible():
                QToolTip.showText(event.globalPosition().toPoint(), self.describe(mark), self)

    def leaveEvent(self, event):
        self._hover = None
        self.unsetCursor()
        super().leaveEvent(event)
