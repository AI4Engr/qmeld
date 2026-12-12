import pytest
from PySide6.QtGui import QTextCursor

from qmeld import theme
from qmeld.filediff import FileDiffView


def shown(qtbot, texts, size=(1000, 300)):
    v = FileDiffView(texts)
    qtbot.addWidget(v)
    v.resize(*size)
    v.show()
    qtbot.waitExposed(v)
    return v


def marked(view, pane, line):
    """The text of ``line`` with the inline-highlighted columns in [brackets]."""
    text = view.model.lines[pane][line]
    segs = view.inline_segments(pane, line, line).get(line, [])
    out, pos = "", 0
    for lo, hi in sorted(segs):
        out += text[pos:lo] + "[" + text[lo:hi] + "]"
        pos = hi
    return out + text[pos:]


def test_two_way_highlights_both_sides(qtbot):
    v = shown(qtbot, ["a\nhello world\nc", "a\nhello wurld\nc"])
    assert marked(v, 0, 1) == "hello w[o]rld"
    assert marked(v, 1, 1) == "hello w[u]rld"
    assert marked(v, 0, 0) == "a"  # unchanged lines get nothing


def test_only_replace_chunks_are_highlighted(qtbot):
    v = shown(qtbot, ["a\nextra\nb", "a\nb"])  # a pure delete chunk
    assert v.inline_segments(0, 0, 2) == {}


def test_three_way_middle_pane_combines_both_comparisons(qtbot):
    # The left pane changes line 0 and the right pane changes line 2, so each
    # change is a plain replace against the middle pane.
    v = shown(qtbot, ["alpha\nsame\nbeta", "alpHa\nsame\nbeta", "alpHa\nsame\nbetA"])
    assert marked(v, 0, 0) == "alp[h]a"
    assert marked(v, 1, 0) == "alp[H]a"
    assert marked(v, 1, 2) == "bet[a]"
    assert marked(v, 2, 2) == "bet[A]"
    assert marked(v, 2, 0) == "alpHa"  # right pane agrees with the middle here


def test_conflict_chunks_get_no_inline_highlight(qtbot):
    # Same line changed on both sides: Meld classes it as a conflict and only
    # highlights plain replace chunks, so we match that.
    v = shown(qtbot, ["alpha beta", "alpHa beta", "alpHa betA"])
    assert [c.tag for c in v.model.pane_chunks(1)] == ["conflict"]
    assert v.inline_segments(1, 0, 0) == {}


def test_multiline_chunk_spans_lines(qtbot):
    v = shown(qtbot, ["one\ntwo\nthree", "one\nTWO\nthree"])
    assert marked(v, 0, 1) == "[two]"
    assert marked(v, 1, 1) == "[TWO]"


def test_columns_are_utf16_for_astral_characters(qtbot):
    v = shown(qtbot, ["x \U0001F600 old y", "x \U0001F600 new y"])
    segs = v.inline_segments(0, 0, 0)[0]
    # Python indices of "old" are 4..7 but the emoji takes two UTF-16 units.
    assert segs == [(5, 8)]
    # Check with Qt's own (UTF-16) positions rather than Python indices.
    block = v.editors[0].document().findBlockByNumber(0)
    cur = QTextCursor(block)
    cur.setPosition(block.position() + 5)
    cur.setPosition(block.position() + 8, QTextCursor.MoveMode.KeepAnchor)
    assert cur.selectedText() == "old"


def test_follows_edits(qtbot):
    v = shown(qtbot, ["abc xyz", "abc xyz"])
    assert v.inline_segments(0, 0, 0) == {}
    cur = QTextCursor(v.editors[0].document())
    cur.setPosition(4)
    cur.insertText("Q")
    v.flush()
    assert marked(v, 0, 0) == "abc [Q]xyz"
    assert marked(v, 1, 0) == "abc xyz"  # pure insert: nothing to mark in the other pane


def test_only_visible_chunks_are_computed(qtbot, monkeypatch):
    left = "\n".join(f"line {i} text" for i in range(2000))
    right = "\n".join(f"line {i} TEXT" if i % 2 == 0 else f"line {i} text" for i in range(2000))
    v = shown(qtbot, [left, right])
    calls = []
    real = v._chunk_segments
    monkeypatch.setattr(v, "_chunk_segments", lambda o, c: calls.append(c) or real(o, c))
    v.grab()
    assert 0 < len(calls) < 40, len(calls)  # one screenful, not 1000 chunks


def test_highlight_is_painted_at_the_right_columns(qtbot):
    v = shown(qtbot, ["abcdef ghijkl", "abcdef GHIJKL"])
    v.grab()
    ed = v.editors[1]
    img = ed.viewport().grab().toImage()
    color = theme.inline_color(ed.palette().base().color())
    block = ed.document().findBlockByNumber(0)

    def caret_x(col):
        cur = QTextCursor(block)
        cur.setPosition(block.position() + col)
        return ed.cursorRect(cur).left()

    y = int(ed.y_for_line(0) + ed.line_height() - 3)  # below the glyphs' baseline area
    inside = img.pixelColor(int((caret_x(7) + caret_x(13)) / 2), y)
    before = img.pixelColor(int(caret_x(2)), y)
    assert inside == color
    assert before != color
