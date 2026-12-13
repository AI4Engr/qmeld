"""Text pane (a Scintilla editor) that paints Meld-style diff chunk backgrounds.

Scintilla keeps the text in a gap buffer (about three times its size in memory,
against fifteen times for Qt's text widgets) and styles only what is on screen,
so a pane with ten million lines opens in a second. Positions in Scintilla are
byte offsets into the UTF-8 text; everything outside this module talks in
lines, which is what the diff engine knows, and in UTF-16 columns for the
inline highlights.
"""
from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from contextlib import contextmanager

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPainter
from PySide6.QtWidgets import QMenu, QWidget
from pyside6_scintilla import Scintilla as S
from pyside6_scintilla import ScintillaEdit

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

INDIC_INLINE = 0
#: How many screens above and below the visible lines get their markers and
#: inline highlights; the rest is filled in as the pane scrolls.
WINDOW_SCREENS = 2
#: Longer texts are handed to Scintilla in pieces of about this many characters.
SLICE_CHARS = 4_000_000
#: Markers 0..11: chunk kind (3) x settled (2) x current (2), each a whole-line
#: background. Scintilla keeps 25..31 for folding; none are used here.
MARKERS = 12

_TAG_KIND = {"insert": 0, "delete": 0, "replace": 1, "conflict": 2}


def _blend(top: QColor, bottom: QColor) -> QColor:
    """``top`` (with its alpha) laid over the opaque ``bottom``."""
    a = top.alphaF()
    mix = lambda t, b: int(round(t * a + b * (1 - a)))
    return QColor(
        mix(top.red(), bottom.red()), mix(top.green(), bottom.green()), mix(top.blue(), bottom.blue())
    )


def _marker(kind: int, settled: bool, current: bool) -> int:
    return kind * 4 + (2 if settled else 0) + (1 if current else 0)


class DiffEditor(ScintillaEdit):
    focused = Signal()
    #: Emitted whenever the scroll position changed, by any means.
    scrolled = Signal()
    #: ``(first, old_count, new_count)``: lines [first, first + old_count) were
    #: replaced by ``new_count`` lines, as the text changed (typing, undo, ...).
    lines_edited = Signal(int, int, int)
    #: The modified flag changed (typing, saving, undo back to the saved text).
    modification_changed = Signal(bool)
    #: The caret moved to another place.
    cursorPositionChanged = Signal()
    #: The default style was set again (font, colours): whoever defines styles
    #: of its own (syntax highlighting) has to do so again.
    restyled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._show_numbers = False
        self._forced_modified = False
        self._loading = False
        self._digits = 0
        self._starts: list[int] = []
        self._chunks: list = []
        self._dimmed: frozenset = frozenset()
        self._empty_starts: list[int] = []
        self._empty: list = []
        self._current = None
        #: Called for extra entries of the right-click menu.
        self.extra_menu_actions = None
        #: Called as ``provider(first, last)`` -> {line: [(col_lo, col_hi)]}
        #: for the lines asked for, in UTF-16 columns.
        self.inline_provider = None
        self._last_first = 0
        self._last_caret = (-1, -1)
        self._window = (0, -1)  # lines that have their markers and indicators now
        self._marked: list[tuple[int, int]] = []  # (line, marker) set for it
        self._inlined: list[tuple[int, int]] = []  # (start, length) of its indicators

        self.setStyleSheet(SLIM_SCROLLBARS)
        # The chunk map beside the pane is the vertical scroll bar (as in Meld).
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(self.Shape.NoFrame)
        self.setCodePage(65001)
        self.setEOLMode(S.EndOfLine.Lf)
        self.setPasteConvertEndings(True)
        self.setWrapMode(S.Wrap.None_)
        self.setScrollWidth(1)
        self.setScrollWidthTracking(True)
        self.setMarginLeft(4)
        self.setMarginTypeN(0, S.MarginType.Number)
        for n in range(5):
            self.setMarginWidthN(n, 0)
        self.setSelectionLayer(S.Layer.OverText)
        self.setMultipleSelection(False)
        self.setModEventMask(
            S.ModificationFlags.InsertText | S.ModificationFlags.DeleteText
        )
        self.indicSetStyle(INDIC_INLINE, S.IndicatorStyle.StraightBox)
        self.indicSetUnder(INDIC_INLINE, True)
        self.indicSetOutlineAlpha(INDIC_INLINE, 0)
        for n in range(MARKERS):
            self.markerDefine(n, S.MarkerSymbol.Background)
        # Scintilla's own line commands (cut, transpose, duplicate and change case of
        # a line) are not what a diff pane's users expect to get from a stray key.
        for ch in "LTUD":
            for mods in (S.KeyMod.Ctrl, S.KeyMod.Ctrl | S.KeyMod.Shift):
                self.clearCmdKey(ord(ch) | (int(mods) << 16))
        self.modified.connect(self._on_modified)
        self.updateUi.connect(self._on_update_ui)
        self.verticalScrolled.connect(self._on_vscroll)
        self.savePointChanged.connect(self._on_save_point)
        self.setFont(default_font())
        self._apply_colors()
        self.setTabWidth(4)

    # -- fonts and colours ----------------------------------------------------

    def setFont(self, font: QFont) -> None:
        super().setFont(font)
        self.styleSetFont(S.StylesCommon.Default, font.family())
        size = font.pointSizeF()
        self.styleSetSizeFractional(S.StylesCommon.Default, int(round((size if size > 0 else 10) * 100)))
        self.styleSetBold(S.StylesCommon.Default, font.bold())
        self.styleSetItalic(S.StylesCommon.Default, font.italic())
        self._restyle()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.PaletteChange and hasattr(self, "modified"):
            self._apply_colors()

    def _restyle(self) -> None:
        pal = self.palette()
        text = pal.text().color()
        self.styleSetFore(S.StylesCommon.Default, text)
        self.styleSetBack(S.StylesCommon.Default, pal.base().color())
        self.styleClearAll()
        self.styleSetFore(S.StylesCommon.LineNumber, _blend(
            QColor(text.red(), text.green(), text.blue(), 130), pal.window().color()
        ))
        self.styleSetBack(S.StylesCommon.LineNumber, pal.window().color())
        self._digits = 0
        self._update_number_width()
        self.restyled.emit()

    def _apply_colors(self) -> None:
        pal = self.palette()
        base = pal.base().color()
        text = pal.text().color()
        self._restyle()
        sel = pal.highlight().color()
        self.setElementColour(S.Element.SelectionBack, QColor(sel.red(), sel.green(), sel.blue(), 110))
        self.setElementColour(
            S.Element.SelectionInactiveBack, QColor(sel.red(), sel.green(), sel.blue(), 60)
        )
        self.setElementColour(S.Element.Caret, text)
        ink = theme.inline_color(base)
        self.indicSetFore(INDIC_INLINE, QColor(ink.red(), ink.green(), ink.blue()))
        self.indicSetAlpha(INDIC_INLINE, ink.alpha())
        self._define_markers()
        self.update()

    def _define_markers(self) -> None:
        base = self.palette().base().color()
        colors = theme.chunk_colors(base)
        highlight = theme.current_chunk_highlight(base)
        for tag, kind in (("insert", 0), ("replace", 1), ("conflict", 2)):
            fill = colors[tag].fill
            for settled in (False, True):
                color = theme.dimmed(fill, base) if settled else fill
                for current in (False, True):
                    c = _blend(highlight, color) if current else color
                    self.markerSetBack(_marker(kind, settled, current), c)

    # -- preferences -------------------------------------------------------------

    def apply_prefs(self, prefs) -> None:
        """Font and tab width from the preferences (``qmeld.prefs.EditorPrefs``)."""
        font = default_font()
        if prefs.font_family:
            font.setFamily(prefs.font_family)
        if prefs.font_size > 0:
            font.setPointSize(prefs.font_size)
        self.setFont(font)
        self.setTabWidth(max(1, prefs.tab_width))
        self.viewport().update()

    def whitespace_shown(self) -> bool:
        return self.viewWS() != S.WhiteSpace.Invisible

    def set_show_whitespace(self, show: bool) -> None:
        self.setViewWS(S.WhiteSpace.VisibleAlways if show else S.WhiteSpace.Invisible)

    # -- line numbers -------------------------------------------------------------

    def line_numbers_shown(self) -> bool:
        return self._show_numbers

    def set_line_numbers(self, show: bool) -> None:
        self._show_numbers = show
        self._digits = 0
        self._update_number_width()

    def line_number_width(self) -> int:
        """Width of the strip of line numbers (0 when hidden)."""
        return self.marginWidthN(0)

    def _update_number_width(self) -> None:
        if not self._show_numbers:
            self._digits = 0
            self.setMarginWidthN(0, 0)
            return
        digits = max(3, len(str(self.lineCount())))
        if digits != self._digits:
            self._digits = digits
            self.setMarginWidthN(0, self.textWidth(S.StylesCommon.LineNumber, "9" * digits) + 10)

    def _text_left(self) -> int:
        """Where the text area starts (after the margins)."""
        return self.marginLeft() + sum(self.marginWidthN(n) for n in range(5))

    # -- the text -------------------------------------------------------------------

    def line_count(self) -> int:
        return self.lineCount()

    def text(self) -> str:
        """The text with LF line ends, one line per line of the pane."""
        return self.getText()

    def lines(self) -> list[str]:
        return self.getText().split("\n")

    def line_string(self, line: int) -> str:
        """Line ``line`` without its line end."""
        if not 0 <= line < self.lineCount():
            return ""
        return self.get_text_range(self.positionFromLine(line), self.lineEndPosition(line))

    def line_text(self, start: int, end: int) -> str:
        """Text of lines [start, end) as Meld's ``get_text`` between the
        start-of-line iterators: the final newline is included unless the
        range reaches the end of the buffer."""
        if start >= end or start >= self.lineCount():
            return ""
        return self.get_text_range(self.line_pos(start), self.line_pos(end))

    def line_pos(self, line: int) -> int:
        """Position of the start of ``line``, or the end of the text if
        ``line`` is past the last one."""
        if line >= self.lineCount():
            return self.length()
        return self.positionFromLine(max(line, 0))

    def set_text(self, text: str) -> None:
        """Replace everything, forget the undo history and call the text saved."""
        read_only = self.readOnly()
        was = self.is_modified()
        old_lines = self.lineCount()
        self._loading = True  # one report at the end, not one per step
        try:
            self.setReadOnly(False)
            if len(text) <= SLICE_CHARS:
                self.setText(text)
            else:
                # In pieces: handing a huge str over at once makes a copy of it in
                # UTF-16 and another in UTF-8 on the way, several times its size.
                self.clearAll()
                pos, size = 0, len(text)
                while pos < size:
                    end = min(size, pos + SLICE_CHARS)
                    if end < size:
                        newline = text.find("\n", end)
                        end = size if newline < 0 else newline + 1
                    self.appendText(text[pos:end])
                    pos = end
            self.emptyUndoBuffer()
            self.setSavePoint()
            self.setReadOnly(read_only)
        finally:
            self._loading = False
        self._forced_modified = False
        self._update_number_width()
        self._window = (0, -1)
        self._last_first = self.firstVisibleLine()
        self._ensure_window()
        if was:
            self.modification_changed.emit(False)
        self.lines_edited.emit(0, old_lines, self.lineCount())

    def isReadOnly(self) -> bool:
        return self.readOnly()

    # -- editing ------------------------------------------------------------------

    @contextmanager
    def edit_block(self):
        """Edits inside are one undo step."""
        self.beginUndoAction()
        try:
            yield self
        finally:
            self.endUndoAction()

    def replace_range(self, start: int, end: int, text: str) -> None:
        self.setTargetRange(start, end)
        self.replaceTarget(text)

    def delete_range(self, start: int, end: int) -> None:
        if end > start:
            self.deleteRange(start, end - start)

    def insert_at(self, pos: int, text: str) -> None:
        if text:
            self.insertText(pos, text)

    def is_modified(self) -> bool:
        return self._forced_modified or self.modify()

    def set_modified(self, modified: bool) -> None:
        """Call the text saved (``False``) or changed. Scintilla has no way to
        say the latter without an edit, so it is remembered here."""
        was = self.is_modified()
        self._forced_modified = bool(modified)
        if not modified:
            self.setSavePoint()
        if was != self.is_modified():
            self.modification_changed.emit(self.is_modified())

    def clear_undo(self) -> None:
        self.emptyUndoBuffer()

    def _on_save_point(self, _reached: bool) -> None:
        if not self._loading:
            if self._forced_modified and self.modify():
                self._forced_modified = False
            self.modification_changed.emit(self.is_modified())

    def _on_modified(self, flags, pos, length, lines_added, _text, *_rest) -> None:
        if self._loading:
            return
        flags = int(flags)
        insert = flags & S.ModificationFlags.InsertText
        if not (insert or flags & S.ModificationFlags.DeleteText):
            return
        if lines_added:
            self._update_number_width()
        first = self.lineFromPosition(pos)
        if insert:
            self.lines_edited.emit(first, 1, 1 + lines_added)
        else:
            self.lines_edited.emit(first, 1 - lines_added, 1)
        self._window = (0, -1)

    # -- cursor and selection ------------------------------------------------------

    def cursor_line(self) -> int:
        return self.lineFromPosition(self.currentPos())

    def cursor_column(self) -> int:
        """Column of the caret, counting characters."""
        pos = self.currentPos()
        return self.countCharacters(self.positionFromLine(self.lineFromPosition(pos)), pos)

    def has_selection(self) -> bool:
        return self.selectionStart() != self.selectionEnd()

    def selected_text(self) -> str:
        return self.getSelText()

    def set_cursor(self, pos: int, anchor: int | None = None) -> None:
        """Put the caret at ``pos`` (selecting back to ``anchor``) and show it."""
        if anchor is None:
            self.setEmptySelection(pos)
        else:
            self.setSel(anchor, pos)
        self.scrollCaret()
        self._check_caret()

    def place_cursor(self, line: int, column: int = 0) -> None:
        pos = self.line_pos(line)
        if column:
            end = self.lineEndPosition(min(line, self.lineCount() - 1))
            pos = min(self.positionRelative(pos, column), end)
        self.set_cursor(pos)

    def center_on_line(self, line: int) -> None:
        line = max(0, min(line, self.lineCount() - 1))
        self.setFirstVisibleLine(max(0, line - int(self.visible_lines() // 2)))

    def reveal_cursor(self) -> None:
        self.scrollCaret()

    def _on_vscroll(self, _value: int) -> None:
        first = self.firstVisibleLine()
        if first != self._last_first:
            self._last_first = first
            self._ensure_window()
            self.scrolled.emit()

    def _on_update_ui(self, flags) -> None:
        flags = int(flags)
        if flags & (S.Update.Content | S.Update.Text):
            self._ensure_window()
        if flags & S.Update.Selection:
            self._check_caret()

    def _check_caret(self) -> None:
        """Tell whoever listens when the caret is somewhere else (Scintilla
        reports it a moment after the move; our own moves say so at once)."""
        caret = (self.cursor_line(), self.cursor_column())
        if caret != self._last_caret:
            self._last_caret = caret
            self.cursorPositionChanged.emit()

    # -- scrolling (in pixels and lines, as the sync and the maps count) ------------

    def line_height(self) -> float:
        return float(self.textHeight(0)) or 1.0

    def view_height(self) -> int:
        return self.viewport().height()

    def visible_lines(self) -> float:
        return self.view_height() / self.line_height()

    def line_position(self) -> float:
        """Scroll position in lines."""
        return float(self.firstVisibleLine())

    def pixel_position(self) -> float:
        return self.firstVisibleLine() * self.line_height()

    def pixel_maximum(self) -> float:
        """Last scroll position: the end of the text at the bottom edge."""
        return max(0.0, self.lineCount() * self.line_height() - self.view_height())

    def scroll_to_pixel(self, pixels: float) -> None:
        pixels = max(0.0, min(pixels, self.pixel_maximum()))
        line = int(round(pixels / self.line_height()))
        if line != self.firstVisibleLine():
            self.setFirstVisibleLine(line)

    def stop_scrolling(self) -> None:
        """Nothing to stop: scrolling is not animated."""

    # -- geometry (viewport coordinates) -------------------------------------------

    def viewport_top_in(self, widget) -> int:
        """Where this editor's viewport starts, in ``widget``'s coordinates.

        ``QWidget.mapTo`` only works for ancestors; the link map and gutters
        are siblings, so go via global coordinates.
        """
        return widget.mapFromGlobal(self.viewport().mapToGlobal(QPoint(0, 0))).y()

    def screen_y_for_line(self, line: int) -> float:
        return self.y_for_line(line)

    def y_for_line(self, line: int) -> float:
        """Top of ``line`` in viewport coordinates; for a line past the end,
        the bottom of the text."""
        return (min(line, self.lineCount()) - self.firstVisibleLine()) * self.line_height()

    def line_for_y(self, y: float) -> int:
        """Line containing viewport ``y``, clamped to the document."""
        line = self.firstVisibleLine() + int(y // self.line_height())
        return max(0, min(line, self.lineCount() - 1))

    def setFocus(self, *args) -> None:
        """Take the keyboard focus (Scintilla's own ``setFocus(bool)`` is the
        message that sets its focus state, and QWidget's takes no argument)."""
        if args:
            super().setFocus(*args)
        else:
            QWidget.setFocus(self)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focused.emit()

    # -- chunks: markers for the fills, a paint pass for the lines -------------------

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
        self._window = (0, -1)
        self._ensure_window()
        self.viewport().update()

    def set_current_chunk(self, chunk) -> None:
        """Chunk (in this pane's coordinates) to highlight, or None."""
        if chunk != self._current:
            self._current = chunk
            self._window = (0, -1)
            self._ensure_window()
            self.viewport().update()

    def _ensure_window(self) -> None:
        """Markers and inline highlights for the lines on screen and the
        screens around them; set again once the view leaves that range."""
        first = self.firstVisibleLine()
        shown = int(self.visible_lines()) + 1
        lo, hi = self._window
        last = self.lineCount() - 1
        if (lo == 0 or first - shown >= lo) and (hi >= last or first + 2 * shown <= hi) and hi >= 0:
            return
        self._fill_window(first, shown)

    def _fill_window(self, first: int, shown: int) -> None:
        count = self.lineCount()
        lo = max(0, first - WINDOW_SCREENS * shown)
        hi = min(count - 1, first + (WINDOW_SCREENS + 1) * shown)
        self._window = (lo, hi)
        # Taking back what was set, one by one: ``markerDeleteAll`` walks every
        # line of the text, which is long when there are millions.
        for line, marker in self._marked:
            self.markerDelete(line, marker)
        self._marked = []
        self.setIndicatorCurrent(INDIC_INLINE)
        for start, length in self._inlined:
            self.indicatorClearRange(start, length)
        self._inlined = []
        if not self._chunks:
            return
        wanted = []
        for chunk in self._chunks[max(0, bisect_right(self._starts, lo) - 1):]:
            if chunk.start_a > hi:
                break
            if chunk.end_a <= lo or chunk.start_a == chunk.end_a:
                continue
            wanted.append(chunk)
            marker = _marker(_TAG_KIND[chunk.tag], chunk in self._dimmed, chunk == self._current)
            for line in range(max(chunk.start_a, lo), min(chunk.end_a, hi + 1)):
                self.markerAdd(line, marker)
                self._marked.append((line, marker))
        if self.inline_provider and wanted:
            segments = self.inline_provider(lo, hi)
            for chunk in wanted:
                if chunk in self._dimmed:
                    continue
                for line in range(max(chunk.start_a, lo), min(chunk.end_a, hi + 1)):
                    begin = self.positionFromLine(line)
                    for col_lo, col_hi in segments.get(line, ()):
                        start = self.positionRelativeCodeUnits(begin, col_lo)
                        end = self.positionRelativeCodeUnits(begin, col_hi)
                        if end > start:
                            self.indicatorFillRange(start, end - start)
                            self._inlined.append((start, end - start))

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self._chunks:
            return
        painter = QPainter(self.viewport())
        base = self.palette().base().color()
        colors = theme.chunk_colors(base)
        left = self._text_left()
        width = self.viewport().width()
        first = self.firstVisibleLine()
        last = self.line_for_y(self.viewport().height())
        for chunk in self._chunks[max(0, bisect_right(self._starts, first) - 1):]:
            if chunk.start_a > last:
                break
            if chunk.start_a == chunk.end_a or chunk.end_a <= first:
                continue
            col = colors[chunk.tag].line
            if chunk in self._dimmed:
                col = theme.dimmed(col, base)
            top = int(self.y_for_line(chunk.start_a))
            bottom = int(self.y_for_line(chunk.end_a)) - 1
            painter.setPen(col)
            painter.drawLine(left, top, width, top)
            painter.drawLine(left, bottom, width, bottom)
            if chunk == self._current:
                # a bar on the edge marks it for anyone who misses the tint
                painter.fillRect(left, top, 3, bottom - top + 1, colors[chunk.tag].line.darker(135))
        self._paint_empty_chunks(painter, colors, left, width, first, last)
        painter.end()

    def _paint_empty_chunks(self, painter, colors, left, width, first, last) -> None:
        if not self._empty:
            return
        lo = bisect_left(self._empty_starts, first)
        hi = bisect_right(self._empty_starts, last + 1)
        base = self.palette().base().color()
        for chunk in self._empty[lo:hi]:
            y = int(self.y_for_line(chunk.start_a))
            line = colors[chunk.tag].line
            if chunk in self._dimmed:
                line = theme.dimmed(line, base)
            painter.fillRect(left, y - 1, width - left, 2, line)

    # -- searching ----------------------------------------------------------------

    @staticmethod
    def _pattern(pattern: str, whole_word: bool, regex: bool) -> str:
        if not regex:
            return pattern
        try:
            re.compile(pattern)
        except re.error as err:
            raise ValueError(str(err)) from err
        return rf"\b(?:{pattern})\b" if whole_word else pattern

    @staticmethod
    def _flags(match_case: bool, whole_word: bool, regex: bool) -> int:
        flags = 0
        if match_case:
            flags |= S.FindOption.MatchCase
        if regex:
            flags |= S.FindOption.RegExp | S.FindOption.Cxx11RegEx
        elif whole_word:
            flags |= S.FindOption.WholeWord
        return int(flags)

    def _search(self, pattern: str, start: int, end: int) -> tuple[int, int] | None:
        """First match (or last, when ``end`` < ``start``) in the range."""
        self.setTargetRange(start, end)
        if self.searchInTarget(pattern) < 0:
            return None
        return self.targetStart(), self.targetEnd()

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
        query = self._pattern(pattern, whole_word, regex)
        self.setSearchFlags(self._flags(match_case, whole_word, regex))
        end = self.length()
        wrapped = False
        if forward:
            pos = self.selectionStart() if from_selection_start else self.selectionEnd()
            found = self._search(query, pos, end)
            if found is None:
                wrapped = True
                found = self._search(query, 0, end)
        else:
            found = self._search(query, self.selectionStart(), 0)
            if found is None:
                wrapped = True
                found = self._search(query, end, 0)
        if found is None:
            return False, False
        self.set_cursor(found[1], found[0])
        return True, wrapped

    def replace_selection(
        self, pattern: str, replacement: str, *, match_case=False, whole_word=False, regex=False
    ) -> bool:
        """Replace the selected text if it is a match of ``pattern``."""
        if not pattern or not self.has_selection() or self.readOnly():
            return False
        query = self._pattern(pattern, whole_word, regex)
        self.setSearchFlags(self._flags(match_case, whole_word, regex))
        start, end = self.selectionStart(), self.selectionEnd()
        if self._search(query, start, end) != (start, end):
            return False
        self._replace_target(replacement, regex)
        self.set_cursor(self.targetEnd())
        return True

    def _replace_target(self, replacement: str, regex: bool) -> None:
        if regex:
            self.replaceTargetRE(replacement)
        else:
            self.replaceTarget(replacement)

    def replace_all(
        self, pattern: str, replacement: str, *, match_case=False, whole_word=False, regex=False
    ) -> int:
        """Replace every match, as one undo step. Returns how many."""
        if not pattern or self.readOnly():
            return 0
        query = self._pattern(pattern, whole_word, regex)
        self.setSearchFlags(self._flags(match_case, whole_word, regex))
        count, pos = 0, 0
        with self.edit_block():
            while pos <= self.length():
                found = self._search(query, pos, self.length())
                if found is None:
                    break
                start, end = found
                if end == start:  # an empty match (``x*``): not worth replacing
                    pos = self.positionAfter(end) if end < self.length() else self.length() + 1
                    continue
                self._replace_target(replacement, regex)
                pos = self.targetEnd()
                count += 1
        return count

    # -- context menu --------------------------------------------------------------

    def build_context_menu(self, pos=None) -> QMenu:
        """The usual edit menu, plus the owner's own actions (Take Left, ...)."""
        if pos is not None and not self.has_selection():  # a click chooses its place
            vp = self.viewport().mapFrom(self, pos)
            self.setEmptySelection(self.positionFromPoint(vp.x(), vp.y()))
            self._check_caret()
        menu = QMenu(self)
        read_only = self.readOnly()
        selected = self.has_selection()
        items = [
            ("&Undo", self.undo, self.canUndo() and not read_only),
            ("&Redo", self.redo, self.canRedo() and not read_only),
            None,
            ("Cu&t", self.cut, selected and not read_only),
            ("&Copy", self.copy, selected),
            ("&Paste", self.paste, self.canPaste() and not read_only),
            ("&Delete", self.clear, selected and not read_only),
            None,
            ("Select &All", self.selectAll, True),
        ]
        for item in items:
            if item is None:
                menu.addSeparator()
                continue
            label, slot, enabled = item
            menu.addAction(label, slot).setEnabled(bool(enabled))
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
