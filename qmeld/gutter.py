"""Per-chunk action buttons between a pane and the link map.

Ported from Meld's ``meld/actiongutter.py``. The gutter belongs to a source
pane and acts on a target pane. Plain click replaces the target's lines with
the source's, Shift switches to delete-from-source, Ctrl to copy up/down.
"""
from __future__ import annotations

import enum
from bisect import bisect

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QMenu, QWidget

from qmeld import theme

WIDTH = 20


class ActionMode(enum.Enum):
    Replace = "replace"
    Delete = "delete"
    Insert = "insert"


class ChunkAction(enum.Enum):
    replace = "replace"
    delete = "delete"
    copy_up = "copy-up"
    copy_down = "copy-down"


def classify_action(chunk, mode: ActionMode) -> ActionMode | None:
    """What clicking the button for ``chunk`` does in ``mode``, if anything.

    Both panes are always editable here, so only the chunk type matters.
    """
    change_type = chunk.tag
    # Conflicts are treated like a normal two-way change for actions.
    if change_type == "conflict":
        if chunk.start_a == chunk.end_a:
            change_type = "insert"
        elif chunk.start_b == chunk.end_b:
            change_type = "delete"
        else:
            change_type = "replace"
    if change_type == "insert":
        return None  # nothing in the source pane to act on
    if mode == ActionMode.Insert and change_type == "delete":
        return ActionMode.Replace
    return mode


class ActionGutter(QWidget):
    def __init__(self, view, source: int, target: int, parent=None):
        super().__init__(parent)
        self.view = view
        self.source = source
        self.target = target
        self.chunks: list = []
        self._starts: list[int] = []
        self._buttons: list[tuple[QRectF, object]] = []
        self._hover = None
        self._pressed = None
        self.setFixedWidth(WIDTH)
        self.setMouseTracking(True)

    def set_chunks(self, chunks: list) -> None:
        self.chunks = chunks
        self._starts = [c.start_a for c in chunks]
        self._hover = self._pressed = None
        self.update()

    def _chunk_range(self, first_line: int, last_line: int) -> list:
        """Port of ActionGutter.get_chunk_range."""
        start = bisect(self._starts, first_line)
        end = bisect(self._starts, last_line)
        if start > 0 and first_line <= self.chunks[start - 1].end_a:
            start -= 1
        return self.chunks[start:end]

    def paintEvent(self, event):
        painter = QPainter(self)
        base = self.view.editors[self.source].palette().base()
        painter.fillRect(self.rect(), base)
        ed = self.view.editors[self.source]
        colors = theme.chunk_colors(base.color())
        highlight = theme.current_chunk_highlight(base.color())
        current = self.view.current_chunk_for(self.source, self.target)
        y_off = ed.viewport_top_in(self)
        lh = ed.line_height()
        width, height = self.width(), self.height()
        mode = self.view.action_mode

        self._buttons = []
        first, last = ed.line_for_y(0), ed.line_for_y(height - y_off)
        if ed.y_for_line(last + 1) < height - y_off:
            last += 1  # include a trailing empty chunk past the last line
        for chunk in self._chunk_range(first, last):
            top = ed.y_for_line(chunk.start_a) + y_off
            rect_h = max(2.0, ed.y_for_line(chunk.end_a) + y_off - top + 1)
            col = colors[chunk.tag]
            if chunk.start_a != chunk.end_a:
                painter.fillRect(QRectF(-0.5, top, width + 1, rect_h), col.fill)
                if chunk == current:
                    painter.fillRect(QRectF(-0.5, top, width + 1, rect_h), highlight)
            painter.setPen(QPen(col.line, 1.0))
            painter.drawLine(0, int(top), width, int(top))
            painter.drawLine(0, int(top + rect_h - 1), width, int(top + rect_h - 1))

            action = classify_action(chunk, mode)
            if action is None:
                continue
            rect = QRectF(1, top + 1, width - 2, lh - 2)
            self._buttons.append((rect, chunk))
            self._paint_button(painter, rect, action, chunk)
        painter.end()

    def _paint_button(self, painter, rect: QRectF, action: ActionMode, chunk) -> None:
        """Meld's flat button: just the glyph, a faint plate under the pointer."""
        pal = self.palette()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if chunk == self._hover:
            plate = QColor(pal.color(pal.ColorRole.WindowText))
            plate.setAlpha(60 if chunk == self._pressed else 30)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(plate)
            painter.drawRoundedRect(rect, 3, 3)
        ink = pal.color(pal.ColorRole.WindowText)
        size = min(rect.height() - 4, 14.0)
        c = rect.center()
        painter.setBrush(ink)
        if action == ActionMode.Delete:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(ink, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            h = size / 3
            painter.drawLine(QPointF(c.x() - h, c.y() - h), QPointF(c.x() + h, c.y() + h))
            painter.drawLine(QPointF(c.x() - h, c.y() + h), QPointF(c.x() + h, c.y() - h))
        elif action == ActionMode.Insert:
            painter.setPen(QPen(ink, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            h = size / 3
            painter.drawLine(QPointF(c.x() - h, c.y()), QPointF(c.x() + h, c.y()))
            painter.drawLine(QPointF(c.x(), c.y() - h), QPointF(c.x(), c.y() + h))
        else:
            sign = 1 if self.target > self.source else -1
            half, tail = size / 2, size / 6
            thick = size / 7
            head = size / 2.6
            pts = [
                (-half, -thick), (tail, -thick), (tail, -head), (half, 0),
                (tail, head), (tail, thick), (-half, thick),
            ]
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPolygon([QPointF(c.x() + sign * x, c.y() + y) for x, y in pts])

    # -- mouse --------------------------------------------------------------

    def _chunk_at(self, pos):
        for rect, chunk in self._buttons:
            if rect.contains(pos):
                return chunk
        return None

    def mouseMoveEvent(self, event):
        chunk = self._chunk_at(event.position())
        if chunk != self._hover:
            self._hover = chunk
            self.setToolTip(self._tip(chunk))
            self.update()

    def _tip(self, chunk) -> str:
        """What the button under the pointer does (the arrows alone are cryptic)."""
        if chunk is None:
            return ""
        action = classify_action(chunk, self.view.action_mode)
        side = "right" if self.target > self.source else "left"
        if action == ActionMode.Delete:
            return "Delete this change (Shift)"
        if action == ActionMode.Insert:
            return f"Insert this change in the {side} pane"
        return f"Replace the {side} pane's text with this change"

    def leaveEvent(self, event):
        if self._hover is not None:
            self._hover = None
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._hover = self._pressed = self._chunk_at(event.position())
            self.update()

    def mouseReleaseEvent(self, event):
        pressed, self._pressed = self._pressed, None
        if pressed is not None and pressed == self._chunk_at(event.position()):
            self.activate(pressed, event.globalPosition().toPoint())
        self.update()

    # -- acting -------------------------------------------------------------

    def activate(self, chunk, global_pos=None) -> None:
        action = classify_action(chunk, self.view.action_mode)
        if action == ActionMode.Replace:
            self.perform(ChunkAction.replace, chunk)
        elif action == ActionMode.Delete:
            self.perform(ChunkAction.delete, chunk)
        elif action == ActionMode.Insert:
            menu = QMenu(self)
            menu.addAction("Copy up", lambda: self.perform(ChunkAction.copy_up, chunk))
            menu.addAction(
                "Copy down", lambda: self.perform(ChunkAction.copy_down, chunk)
            )
            menu.popup(global_pos or self.mapToGlobal(QPoint(self.width(), 0)))

    def perform(self, action: ChunkAction, chunk) -> None:
        view = self.view
        if action == ChunkAction.replace:
            view.replace_chunk(self.source, self.target, chunk)
        elif action == ChunkAction.delete:
            view.delete_chunk(self.source, chunk)
        elif action == ChunkAction.copy_up:
            view.copy_chunk(self.source, self.target, chunk, copy_up=True)
        elif action == ChunkAction.copy_down:
            view.copy_chunk(self.source, self.target, chunk, copy_up=False)
