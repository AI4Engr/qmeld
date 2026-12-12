"""The diff map: an overview of every change that also navigates."""
import pytest
from PySide6.QtCore import QPoint, Qt

from qmeld.chunkmap import MIN_MARK
from qmeld.filediff import FileDiffView


def numbered(n, change=()):
    return "\n".join(f"CH {i}" if i in change else f"l{i}" for i in range(n)) + "\n"


def shown(qtbot, texts, size=(900, 500)):
    v = FileDiffView(texts)
    qtbot.addWidget(v)
    v.resize(*size)
    v.show()
    qtbot.waitExposed(v)
    v.grab()
    return v


CHANGES = [100, 1200, 2500, 4000, 4990]


@pytest.fixture
def big(qtbot):
    return shown(qtbot, [numbered(5000, CHANGES), numbered(5000)])


def test_every_change_of_a_5000_line_file_has_a_visible_mark(big):
    cmap = big.chunkmaps[0]
    cmap._ensure_marks()
    assert [m.index for m in cmap.marks] == list(range(len(CHANGES)))
    for m in cmap.marks:
        assert m.bottom - m.top >= MIN_MARK  # one line is far below one pixel here
    tops = [m.top for m in cmap.marks]
    assert tops == sorted(tops)
    assert cmap.marks[0].top == pytest.approx(100 * cmap.height() / big.editors[0].document().blockCount())


def test_clicking_a_mark_goes_to_that_change(big):
    cmap, ed = big.chunkmaps[0], big.editors[0]
    cmap._ensure_marks()
    mark = cmap.marks[2]
    qtbot_click(cmap, int((mark.top + mark.bottom) / 2))
    assert ed.textCursor().blockNumber() == 2500
    assert big.cursor_chunk == 2
    first, last = ed.line_for_y(0), ed.line_for_y(ed.viewport().height())
    assert first <= 2500 <= last  # and it is on screen


def qtbot_click(widget, y):
    from PySide6.QtTest import QTest

    QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=QPoint(4, y))


def test_a_few_pixels_off_a_mark_still_hits_it(big):
    cmap = big.chunkmaps[0]
    cmap._ensure_marks()
    mark = cmap.marks[1]
    assert cmap.mark_at(mark.top - 2) is mark
    assert cmap.mark_at(mark.bottom + 2) is mark
    assert cmap.mark_at(mark.top - 40) is None


def test_clicking_between_marks_scrolls_instead(big):
    cmap, ed = big.chunkmaps[0], big.editors[0]
    cmap._ensure_marks()
    y = int((cmap.marks[1].bottom + cmap.marks[2].top) / 2)
    assert cmap.mark_at(y) is None
    before = big.cursor_chunk
    qtbot_click(cmap, y)
    assert big.cursor_chunk == before
    assert ed.verticalScrollBar().value() > 0


def test_current_change_is_known_to_the_map(big):
    cmap = big.chunkmaps[0]
    big.go_to_chunk(3, 0)
    assert big.cursor_chunk == 3
    assert cmap._current_mark().index == 3


def test_overlay_follows_pixel_scrolling_fractionally(big):
    ed = big.editors[0]
    ed.scroll_to_pixel(ed.line_height() * 1000 + 7)
    assert ed.line_position() == pytest.approx(1000 + 7 / ed.line_height(), abs=0.05)
    img = big.chunkmaps[0].grab().toImage()
    assert not img.isNull()


def test_map_is_not_rebuilt_while_scrolling_or_moving_the_cursor(big, monkeypatch):
    cmap = big.chunkmaps[0]
    cmap.grab()
    calls = []
    original = cmap._render_chunks
    monkeypatch.setattr(cmap, "_render_chunks", lambda: calls.append(1) or original())
    ed = big.editors[0]
    for y in (50, 900, 3000):
        ed.scroll_to_pixel(y * ed.line_height())
        cmap.grab()
    big.go_to_chunk(1, 0)
    cmap.grab()
    assert calls == []


def test_map_tracks_edits(big):
    cmap = big.chunkmaps[0]
    ed = big.editors[0]
    ed.setPlainText(numbered(5000, CHANGES + [3000]))
    big.flush()
    assert len(cmap.chunks) == len(CHANGES) + 1
    cmap._ensure_marks()
    assert len(cmap.marks) == len(CHANGES) + 1


def test_tooltip_names_the_change(big):
    cmap = big.chunkmaps[0]
    cmap._ensure_marks()
    text = cmap.describe(cmap.marks[1])
    assert "change 2 of 5" in text and "line 1201" in text and "Changed" in text


def test_works_for_three_panes_and_for_a_file_without_changes(qtbot):
    v = shown(qtbot, [numbered(300, [10]), numbered(300), numbered(300, [200])])
    for cmap in v.chunkmaps:
        cmap._ensure_marks()
    assert [len(c.marks) for c in v.chunkmaps] == [1, 2, 1]
    same = shown(qtbot, [numbered(50), numbered(50)])
    same.chunkmaps[0]._ensure_marks()
    assert same.chunkmaps[0].marks == []
    qtbot_click(same.chunkmaps[0], 100)  # no marks: just scrolls, no error


def test_open_conflicts_are_marked_and_settled_ones_are_not(qtbot):
    local = numbered(400, [50, 300])
    base = numbered(400)
    remote = "".join(
        line if i not in (50, 300) else "R\n" for i, line in enumerate(base.splitlines(True))
    )
    v = shown(qtbot, [local, base, remote])
    mid = v.chunkmaps[1]
    mid._ensure_marks()
    assert [m.open for m in mid.marks] == [True, True]
    assert all(m.chunk.tag == "conflict" for m in mid.marks)
    # settle the first conflict by hand
    ed = v.editors[1]
    block = ed.document().findBlockByNumber(50)
    cur = ed.textCursor()
    cur.setPosition(block.position())
    cur.movePosition(cur.MoveOperation.EndOfBlock, cur.MoveMode.KeepAnchor)
    cur.insertText("CH 50")
    v.flush()
    mid._ensure_marks()
    assert [m.open for m in mid.marks] == [False, True]
    assert "Unresolved" not in mid.describe(mid.marks[0])
    assert "Unresolved conflict" in mid.describe(mid.marks[1])


def test_marks_of_a_short_file_stay_level_with_its_lines(qtbot):
    """A 4-line file in a tall window: the change on line 4 is near the top, not
    three quarters of the way down."""
    v = shown(qtbot, [numbered(4, [3]), numbered(4)], size=(900, 700))
    cmap, ed = v.chunkmaps[0], v.editors[0]
    cmap._ensure_marks()
    mark = cmap.marks[0]
    assert mark.top == pytest.approx(3 * ed.line_height() * cmap.height() / ed.view_height(), abs=1.5)
    assert mark.top < cmap.height() * 0.2
    img = cmap.grab().toImage()
    assert img.height() > 0


def test_a_long_file_still_fills_the_strip(big):
    cmap = big.chunkmaps[0]
    assert cmap._lines() == big.editors[0].document().blockCount()
