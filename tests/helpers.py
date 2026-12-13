"""Small helpers for driving the Scintilla panes from tests."""


def append_line(ed, text: str) -> None:
    """Add a new last line (an edit: it counts as a change)."""
    ed.appendText("\n" + text)


def put_cursor(ed, line: int, column: int = 0) -> None:
    ed.place_cursor(line, column)


def select(ed, start: int, end: int) -> None:
    """Select between two positions (bytes; the same as characters for ASCII)."""
    ed.setSel(start, end)


def type_at(ed, line: int, text: str, column: int = 0) -> None:
    """Type ``text`` into ``ed`` at a place in a line."""
    pos = ed.line_pos(line)
    if column:
        pos = ed.positionRelative(pos, column)
    ed.insertText(pos, text)


def type_at_end(ed, text: str) -> None:
    ed.insertText(ed.length(), text)


def replace_line(ed, line: int, text: str) -> None:
    """Retype the contents of one line (an edit)."""
    ed.replace_range(ed.positionFromLine(line), ed.lineEndPosition(line), text)
