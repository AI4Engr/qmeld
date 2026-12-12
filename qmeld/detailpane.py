"""The detail pane: the change under the cursor, in full, one pane above the next.

Long lines wrap inside this strip only, so a change that runs off the side of
the editors can still be read, with the character-level differences coloured.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QTextEdit, QVBoxLayout, QWidget

from qmeld import theme
from qmeld.inline import inline_ranges

#: Lines of one pane shown at most: a change of thousands of lines is not for this strip.
MAX_LINES = 200
#: Rows of text each pane may take before it scrolls inside the strip.
MAX_ROWS = {2: 6, 3: 4}


def _utf16(text: str, offset: int) -> int:
    """Qt counts text in UTF-16 units; Python in characters."""
    return len(text[:offset].encode("utf-16-le")) // 2


def _union(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for lo, hi in sorted(ranges):
        if out and lo <= out[-1][1]:
            out[-1] = (out[-1][0], max(hi, out[-1][1]))
        else:
            out.append((lo, hi))
    return out


def differing_ranges(texts: list[str | None]) -> list[list[tuple[int, int]]]:
    """Character ranges that differ, per pane. Two panes are compared with each
    other; of three, the outer ones with the middle one (which gets both sets)."""
    out: list[list[tuple[int, int]]] = [[] for _ in texts]
    pairs = [(0, 1)] if len(texts) == 2 else [(0, 1), (2, 1)]
    for a, b in pairs:
        if texts[a] and texts[b] and texts[a] != texts[b]:
            ra, rb = inline_ranges(texts[a], texts[b])
            out[a] += ra
            out[b] += rb
    return [_union(r) for r in out]


class DetailPane(QWidget):
    """One caption and one read-only, wrapping text box for each pane."""

    def __init__(self, panes: int, parent=None):
        super().__init__(parent)
        self.panes = panes
        self.captions: list[QLabel] = []
        self.boxes: list[QPlainTextEdit] = []
        self.placeholder = QLabel("No change selected", self)
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setEnabled(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        layout.addWidget(self.placeholder)
        self._rows: list[QWidget] = []
        for _ in range(panes):
            row = QWidget(self)
            h = QHBoxLayout(row)
            h.setContentsMargins(4, 0, 0, 0)
            h.setSpacing(6)
            caption = QLabel(row)
            caption.setFixedWidth(112)
            caption.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            caption.setEnabled(False)  # the quieter text colour
            box = QPlainTextEdit(row)
            box.setReadOnly(True)
            box.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
            box.setFrameShape(QPlainTextEdit.Shape.NoFrame)
            box.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            h.addWidget(caption)
            h.addWidget(box, 1)
            layout.addWidget(row)
            self.captions.append(caption)
            self.boxes.append(box)
            self._rows.append(row)
        self._shown: object = None
        self.clear()

    # -- content ------------------------------------------------------------

    def clear(self) -> None:
        self._shown = None
        self.placeholder.show()
        for row in self._rows:
            row.hide()
        self.setFixedHeight(self.placeholder.sizeHint().height() + 6)

    def set_change(
        self,
        captions: list[str],
        texts: list[str | None],
        tags: list[str | None],
        font=None,
    ) -> None:
        """Show one change. ``texts[i]`` is the lines of pane ``i`` joined with
        newlines, or None where the pane has none of it; ``tags`` are the colour
        keys ("insert", "replace", "delete", "conflict")."""
        key = (tuple(captions), tuple(texts), tuple(tags))
        if key == self._shown:
            return
        self._shown = key
        self.placeholder.hide()
        base = self.palette().base().color()
        colors = theme.chunk_colors(base)
        inline = theme.inline_color(base)
        diffs = differing_ranges(texts)
        for i in range(self.panes):
            box, text = self.boxes[i], texts[i]
            if font is not None:
                box.setFont(font)
            self.captions[i].setText(captions[i])
            self._rows[i].show()
            pal = box.palette()
            fill = colors[tags[i]].fill if text is not None and tags[i] in colors else base
            pal.setColor(QPalette.ColorRole.Base, fill)
            pal.setColor(QPalette.ColorRole.Text, self.palette().text().color())
            if text is None:
                text = "(no lines)"
                pal.setColor(QPalette.ColorRole.Text, self.palette().placeholderText().color())
            box.setPalette(pal)
            box.setPlainText(text)
            box.setExtraSelections(self._inline_selections(box, text, diffs[i], inline))
        self._fit()

    @staticmethod
    def _inline_selections(box, text, ranges, color: QColor):
        fmt = QTextCharFormat()
        fmt.setBackground(color)
        out = []
        for lo, hi in ranges:
            sel = QTextEdit.ExtraSelection()
            cur = QTextCursor(box.document())
            cur.setPosition(_utf16(text, lo))
            cur.setPosition(_utf16(text, hi), QTextCursor.MoveMode.KeepAnchor)
            sel.cursor, sel.format = cur, fmt
            out.append(sel)
        return out

    # -- size ---------------------------------------------------------------

    def _fit(self) -> None:
        """Each box as tall as its (wrapped) text, up to a limit, so the strip
        takes only the room the change needs."""
        limit = MAX_ROWS.get(self.panes, 4)
        total = 0
        for box, row in zip(self.boxes, self._rows):
            layout = box.document().documentLayout()
            lines = max(int(layout.documentSize().height()), 1)
            height = min(lines, limit) * box.fontMetrics().lineSpacing() + 2 * int(box.document().documentMargin()) + 2
            box.setFixedHeight(height)
            row.setFixedHeight(height)
            total += height + 1
        self.setFixedHeight(total)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._shown is not None and event.oldSize().width() != event.size().width():
            self._fit()
