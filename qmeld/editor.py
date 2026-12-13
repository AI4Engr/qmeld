"""Text pane that paints Meld-style diff chunk backgrounds."""
from __future__ import annotations

import math
import re
from bisect import bisect_left, bisect_right

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QRegularExpression,
    QSize,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPainter, QTextCursor, QTextDocument, QTextOption
from PySide6.QtWidgets import QApplication, QMenu, QPlainTextEdit, QWidget

from qmeld import theme


#: Nicer than the system's fixed font (Courier New on Windows), best first.
PREFERRED_MONOSPACE = (
    "Cascadia Mono", "Cascadia Code", "Consolas", "JetBrains Mono", "DejaVu Sans Mono",
    "Menlo", "SF Mono", "Liberation Mono",
)


def default_font() -> QFont:
    """The editor font when the preferences name none."""
    families = set(QFontDatabase.families())
    for name in PREFERRED_MONOSPACE:
        if name in families:
            font = QFont(name)
            font.setPointSize(QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).pointSize() + 1)
            font.setStyleHint(QFont.StyleHint.Monospace)
            return font
    return QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)


#: Thin, flat scroll bars that follow the palette (set on the editor only).
SLIM_SCROLLBARS = """
QScrollBar:vertical { width: 10px; background: transparent; margin: 0; }
QScrollBar:horizontal { height: 10px; background: transparent; margin: 0; }
QScrollBar::handle { background: palette(mid); border-radius: 3px; margin: 1px; min-height: 24px; min-width: 24px; }
QScrollBar::handle:hover { background: palette(dark); }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
"""

#: How long a wheel notch takes to scroll into place.
SCROLL_MS = 120


class LineNumberArea(QWidget):
    """The strip of line numbers left of the text (the standard Qt recipe)."""

    def __init__(self, editor: DiffEditor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self.editor.line_number_width(), 0)

    def paintEvent(self, event):
        self.editor.paint_line_numbers(event)


class DiffEditor(QPlainTextEdit):
    focused = Signal()
    #: Emitted whenever the scroll position changed, by any means.
    scrolled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._show_numbers = False
        self._sub = 0
        self._pad = 0
        self._ready = False  # changeEvent fires for setFont() below
        self.setFont(default_font())
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setFrameShape(QPlainTextEdit.Shape.NoFrame)
        self.setStyleSheet(SLIM_SCROLLBARS)
        # The chunk map beside the pane is the vertical scroll bar (as in Meld).
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # We paint the base fill ourselves so chunk colours sit under the text.
        self.setBackgroundVisible(False)
        self._numbers = LineNumberArea(self)
        self._numbers.hide()
        self.blockCountChanged.connect(self._update_number_width)
        self.updateRequest.connect(self._scroll_numbers)
        self._starts: list[int] = []
        self._chunks: list = []
        self._dimmed: frozenset = frozenset()
        #: Called for extra entries of the right-click menu.
        self.extra_menu_actions = None
        self._empty_starts: list[int] = []
        self._empty: list = []
        self._current = None
        #: Called as ``provider(first, last)`` -> {line: [(col_lo, col_hi)]}
        #: for the visible lines, in UTF-16 columns (what Qt uses).
        self.inline_provider = None

        #: Ease mouse wheel scrolling.
        self.smooth_scroll = True
        #: Pixels the text is shifted up from a whole-line position. Qt scrolls
        #: this widget in whole lines only; the rest is done by moving the
        #: viewport up (a negative top margin), so every coordinate seen from
        #: inside or outside the viewport already includes it.
        self._setting = False  # we are the ones moving the scroll bar
        self._scroll_target: float | None = None
        self._scroll_anim = QVariantAnimation(self)
        self._scroll_anim.setDuration(SCROLL_MS)
        self._scroll_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._scroll_anim.valueChanged.connect(lambda v: self.scroll_to_pixel(float(v)))
        self._scroll_anim.finished.connect(self._scroll_done)
        self.verticalScrollBar().valueChanged.connect(self._bar_changed)
        self._ready = True
        self._apply_margins()

    def refresh_for_document(self) -> None:
        """After ``setDocument``: what depends on the number of lines."""
        self._update_number_width()
        self.update()

    def changeEvent(self, event):
        super().changeEvent(event)
        if self._ready and event.type() == event.Type.FontChange:
            self._sub = 0
            self._apply_margins()

    # -- pixel scrolling ----------------------------------------------------

    def pixel_position(self) -> float:
        """Scroll position in pixels (whole lines times line height, plus the shift)."""
        return self.verticalScrollBar().value() * self.line_height() + self._sub

    def view_height(self) -> int:
        """Height of what is really shown (the viewport is one line taller)."""
        return max(0, self.viewport().height() - self._pad)

    def pixel_maximum(self) -> float:
        """Last scroll position: the end of the text at the bottom edge."""
        lines = self.document().blockCount()
        return max(0.0, lines * self.line_height() - self.view_height())

    def visible_lines(self) -> float:
        return self.view_height() / self.line_height()

    def line_position(self) -> float:
        """Scroll position in lines, fractional."""
        return self.pixel_position() / self.line_height()

    def scroll_to_pixel(self, pixels: float) -> None:
        lh = self.line_height()
        pixels = max(0.0, min(pixels, self.pixel_maximum()))
        line = int(pixels // lh)
        sub = int(round(pixels - line * lh))
        if sub >= lh:
            line, sub = line + 1, 0
        top = self.verticalScrollBar().maximum()
        if line > top:  # the last, partial line of scrolling lives in the shift
            line, sub = top, min(self._pad, sub + (line - top) * int(round(lh)))
        if line == self.verticalScrollBar().value() and sub == self._sub:
            return
        self._setting = True
        try:
            self.verticalScrollBar().setValue(line)
            self._set_sub(sub)
        finally:
            self._setting = False
        self.scrolled.emit()

    def _set_sub(self, sub: int) -> None:
        if sub != self._sub:
            self._sub = sub
            self._apply_margins()
            self._numbers.update()

    def _apply_margins(self) -> None:
        """Shift the viewport up by ``_sub`` pixels, keeping its height constant.

        The viewport is one line taller than what shows; moving its top up
        moves its bottom up too, so Qt's page size (and with it the scroll
        range) does not change while we scroll between two whole lines.
        """
        width = self.line_number_width() if self._show_numbers else 0
        self._pad = int(math.ceil(self.line_height()))
        sub = min(self._sub, self._pad)
        self.setViewportMargins(width, -sub, 0, -(self._pad - sub))

    def reveal_cursor(self) -> None:
        """Bring the cursor line fully into what is shown.

        Qt keeps the cursor inside the viewport, which is one line taller than
        the visible area, so it could stay hidden in the padding below.
        """
        if self._ready is False or not self.isVisible():
            return
        rect = self.cursorRect()
        top = rect.top() - self._sub
        bottom = rect.bottom() + 1 - self._sub
        height = self.view_height()
        if bottom > height:
            self.scroll_to_pixel(self.pixel_position() + bottom - height)
        elif top < 0:
            self.scroll_to_pixel(self.pixel_position() + top)

    def setTextCursor(self, cursor) -> None:
        super().setTextCursor(cursor)
        self.reveal_cursor()

    def keyPressEvent(self, event):
        super().keyPressEvent(event)
        self.reveal_cursor()

    def _bar_changed(self, _value: int) -> None:
        """The scroll bar moved without us: keys, cursor, dragging, a sync."""
        if self._setting:
            return
        self.stop_scrolling()
        self._set_sub(0)
        self.scrolled.emit()

    # -- smooth wheel scrolling ---------------------------------------------

    def wheelEvent(self, event):
        mods = event.modifiers()
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            super().wheelEvent(event)
            return
        pixel = event.pixelDelta().y()
        angle = event.angleDelta().y()
        if pixel:  # a touchpad: follow the fingers, pixel by pixel
            self.stop_scrolling()
            self.scroll_to_pixel(self.pixel_position() - pixel)
            event.accept()
            return
        if angle == 0:
            super().wheelEvent(event)
            return
        lh = self.line_height()
        delta = -angle / 120 * QApplication.wheelScrollLines() * lh
        if not self.smooth_scroll:
            self.scroll_to_pixel(round(self.pixel_position() / lh + delta / lh) * lh)
            event.accept()
            return
        base = self._scroll_target if self._scroll_target is not None else self.pixel_position()
        target = max(0.0, min(self.pixel_maximum(), base + delta))
        event.accept()
        if target == self.pixel_position() and self._scroll_target is None:
            return
        self._scroll_target = target
        self._scroll_anim.stop()
        self._scroll_anim.setStartValue(float(self.pixel_position()))
        self._scroll_anim.setEndValue(float(target))
        self._scroll_anim.start()

    def _scroll_done(self) -> None:
        self._scroll_target = None

    def stop_scrolling(self) -> None:
        if self._scroll_anim.state() != QVariantAnimation.State.Stopped:
            self._scroll_anim.stop()
        self._scroll_target = None

    def apply_prefs(self, prefs) -> None:
        """Font and tab width from the preferences (``qmeld.prefs.EditorPrefs``)."""
        font = default_font()
        if prefs.font_family:
            font.setFamily(prefs.font_family)
        if prefs.font_size > 0:
            font.setPointSize(prefs.font_size)
        self.setFont(font)
        self.smooth_scroll = getattr(prefs, "smooth_scroll", True)
        if not self.smooth_scroll:
            self.stop_scrolling()
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * prefs.tab_width)
        self._update_number_width()
        self.viewport().update()

    def whitespace_shown(self) -> bool:
        flags = self.document().defaultTextOption().flags()
        return bool(flags & QTextOption.Flag.ShowTabsAndSpaces)

    def set_show_whitespace(self, show: bool) -> None:
        option = self.document().defaultTextOption()
        flags = option.flags()
        if show:
            flags |= QTextOption.Flag.ShowTabsAndSpaces
        else:
            flags &= ~QTextOption.Flag.ShowTabsAndSpaces
        option.setFlags(flags)
        self.document().setDefaultTextOption(option)

    # -- line numbers -------------------------------------------------------

    def line_numbers_shown(self) -> bool:
        return self._show_numbers

    def set_line_numbers(self, show: bool) -> None:
        self._show_numbers = show
        self._numbers.setVisible(show)
        self._update_number_width()

    def line_number_width(self) -> int:
        digits = max(3, len(str(self.document().blockCount())))
        return 8 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_number_width(self, *_ignored) -> None:
        self._apply_margins()
        self._place_numbers()

    def _place_numbers(self) -> None:
        rect = self.contentsRect()
        self._numbers.setGeometry(QRect(rect.left(), rect.top(), self.line_number_width(), rect.height()))

    def _scroll_numbers(self, rect, dy) -> None:
        # The strip is repainted rather than scrolled: Qt's dy is in whole
        # lines and knows nothing of our pixel shift.
        self._numbers.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_numbers()

    def paint_line_numbers(self, event) -> None:
        painter = QPainter(self._numbers)
        pal = self.palette()
        painter.fillRect(event.rect(), pal.window())
        painter.setPen(QColor(pal.color(pal.ColorRole.PlaceholderText)))
        block = self.firstVisibleBlock()
        height = self.viewport().height()
        offset = self.contentOffset() - QPointF(0, self._sub)  # the strip does not move with the viewport
        width = self._numbers.width() - 4
        while block.isValid():
            geo = self.blockBoundingGeometry(block).translated(offset)
            if geo.top() > height:
                break
            if block.isVisible() and geo.bottom() >= 0:
                painter.drawText(
                    0,
                    int(geo.top()),
                    width,
                    int(geo.height()),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    str(block.blockNumber() + 1),
                )
            block = block.next()
        painter.end()

    # -- searching ----------------------------------------------------------

    def find_text(
        self,
        pattern: str,
        *,
        forward: bool = True,
        match_case: bool = False,
        whole_word: bool = False,
        regex: bool = False,
        from_selection_start: bool = False,
    ) -> tuple[bool, bool]:
        """Select the next (or previous) match. Returns ``(found, wrapped)``.

        Searching wraps around the document. ``from_selection_start`` keeps a
        current match that is still valid, which incremental search needs.
        Raises ``ValueError`` for an invalid regular expression.
        """
        if not pattern:
            return False, False
        flags = QTextDocument.FindFlag(0)
        if not forward:
            flags |= QTextDocument.FindFlag.FindBackward
        if match_case:
            flags |= QTextDocument.FindFlag.FindCaseSensitively
        if regex:
            body = rf"\b(?:{pattern})\b" if whole_word else pattern
            opts = (
                QRegularExpression.PatternOption.NoPatternOption
                if match_case
                else QRegularExpression.PatternOption.CaseInsensitiveOption
            )
            query = QRegularExpression(body, opts)
            if not query.isValid():
                raise ValueError(query.errorString())
        else:
            query = pattern
            if whole_word:
                flags |= QTextDocument.FindFlag.FindWholeWords
        doc = self.document()
        cursor = self.textCursor()
        if from_selection_start and cursor.hasSelection():
            cursor.setPosition(cursor.selectionStart())
        found = doc.find(query, cursor, flags)
        wrapped = False
        if found.isNull():
            wrapped = True
            edge = QTextCursor(doc)
            edge.movePosition(
                QTextCursor.MoveOperation.Start if forward else QTextCursor.MoveOperation.End
            )
            found = doc.find(query, edge, flags)
        if found.isNull():
            return False, False
        self.setTextCursor(found)
        self.ensureCursorVisible()
        return True, wrapped

    @staticmethod
    def _query(pattern: str, match_case: bool, whole_word: bool, regex: bool):
        """What ``QTextDocument.find`` takes for these options, and its flags."""
        flags = QTextDocument.FindFlag(0)
        if match_case:
            flags |= QTextDocument.FindFlag.FindCaseSensitively
        if not regex:
            if whole_word:
                flags |= QTextDocument.FindFlag.FindWholeWords
            return pattern, flags
        body = rf"\b(?:{pattern})\b" if whole_word else pattern
        opts = (
            QRegularExpression.PatternOption.NoPatternOption
            if match_case
            else QRegularExpression.PatternOption.CaseInsensitiveOption
        )
        query = QRegularExpression(body, opts)
        if not query.isValid():
            raise ValueError(query.errorString())
        return query, flags

    @staticmethod
    def _replacement(matched: str, pattern: str, replacement: str, match_case: bool, whole_word: bool, regex: bool) -> str:
        """The text that replaces ``matched``: the replacement as written, or for
        a regular expression with ``\1`` and the like filled in. (The pattern is
        matched again against the matched text alone, so look-around that needs
        the text around it does not see it; the replacement is then used as is.)"""
        if not regex:
            return replacement
        body = rf"\b(?:{pattern})\b" if whole_word else pattern
        try:
            m = re.fullmatch(body, matched, 0 if match_case else re.IGNORECASE)
            return m.expand(replacement) if m else replacement
        except re.error as err:
            raise ValueError(str(err)) from err

    def replace_selection(
        self, pattern: str, replacement: str, *, match_case=False, whole_word=False, regex=False
    ) -> bool:
        """Replace the selected text if it is a match of ``pattern``."""
        cursor = self.textCursor()
        if not pattern or not cursor.hasSelection() or self.isReadOnly():
            return False
        query, flags = self._query(pattern, match_case, whole_word, regex)
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        probe = QTextCursor(self.document())
        probe.setPosition(start)
        found = self.document().find(query, probe, flags)
        if found.isNull() or found.selectionStart() != start or found.selectionEnd() != end:
            return False
        text = self._replacement(found.selectedText(), pattern, replacement, match_case, whole_word, regex)
        cursor.insertText(text)
        return True

    def replace_all(
        self, pattern: str, replacement: str, *, match_case=False, whole_word=False, regex=False
    ) -> int:
        """Replace every match, as one undo step. Returns how many."""
        if not pattern or self.isReadOnly():
            return 0
        query, flags = self._query(pattern, match_case, whole_word, regex)
        doc = self.document()
        spans: list[tuple[int, int, str]] = []
        at = QTextCursor(doc)
        while True:
            found = doc.find(query, at, flags)
            if found.isNull():
                break
            start, end = found.selectionStart(), found.selectionEnd()
            if end > start:
                text = self._replacement(found.selectedText(), pattern, replacement, match_case, whole_word, regex)
                spans.append((start, end, text))
                at = found
            elif end < doc.characterCount() - 1:  # an empty match (``x*``): not worth replacing
                at.setPosition(end + 1)
            else:
                break
        if not spans:
            return 0
        edit = QTextCursor(doc)
        edit.beginEditBlock()
        for start, end, text in reversed(spans):  # from the end, so positions stay valid
            edit.setPosition(start)
            edit.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            edit.insertText(text)
        edit.endEditBlock()
        return len(spans)

    def set_chunks(self, chunks, dimmed=()) -> None:
        """``chunks``: sorted, non-overlapping, in this pane's line numbers.
        ``dimmed``: those of them to draw faded (changes already settled)."""
        self._dimmed = frozenset(dimmed)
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

    def screen_y_for_line(self, line: int) -> float:
        """Like :meth:`y_for_line`, measured from the top of what is shown
        (the viewport itself starts ``_sub`` pixels above that)."""
        return self.y_for_line(line) - self._sub

    def y_for_line(self, line: int) -> float:
        """Top of ``line`` in viewport coordinates; for a line past the end,
        the bottom of the text."""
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
                    settled = chunk in self._dimmed
                    if settled:
                        col = theme.ChunkColors(
                            theme.dimmed(col.fill, base.color()), theme.dimmed(col.line, base.color())
                        )
                    painter.fillRect(0, int(top), width, int(bottom - top), col.fill)
                    if chunk == self._current:
                        painter.fillRect(
                            0,
                            int(top),
                            width,
                            int(bottom - top),
                            theme.current_chunk_highlight(base.color()),
                        )
                        # a bar on the edge marks it for anyone who misses the tint
                        painter.fillRect(0, int(top), 3, int(bottom - top), col.line.darker(135))
                    if not settled:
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
        base = self.palette().base().color()
        for chunk in self._empty[lo:hi]:
            y = int(self.y_for_line(chunk.start_a))
            line = colors[chunk.tag].line
            if chunk in self._dimmed:
                line = theme.dimmed(line, base)
            painter.fillRect(0, y - 1, width, 2, line)

    def build_context_menu(self, pos) -> QMenu:
        """The usual edit menu, plus the owner's own actions (Take Left, ...)."""
        if not self.textCursor().hasSelection():
            self.setTextCursor(self.cursorForPosition(pos))
        menu = self.createStandardContextMenu()
        extra = self.extra_menu_actions() if self.extra_menu_actions else []
        if extra:
            menu.addSeparator()
            for act in extra:
                menu.addAction(act)
        return menu

    def contextMenuEvent(self, event) -> None:
        menu = self.build_context_menu(event.pos())
        menu.exec(event.globalPos())
        menu.deleteLater()

    def line_height(self) -> float:
        return self.blockBoundingRect(self.document().firstBlock()).height() or 1.0
