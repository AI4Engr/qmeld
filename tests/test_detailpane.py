"""The detail pane at the bottom of a file comparison."""
from qmeld.detailpane import differing_ranges
from qmeld.filediff import FileDiffView


def shown(qtbot, texts, **kw):
    v = FileDiffView(texts, **kw)
    qtbot.addWidget(v)
    v.resize(1000, 500)
    v.show()
    qtbot.waitExposed(v)
    return v


def put_cursor_on(v, pane, line):
    v.goto_line(pane, line)
    v.focus_pane = pane
    v._update_cursor_chunk()


def test_hidden_by_default_and_costs_nothing(qtbot):
    v = shown(qtbot, ["a\nb\n", "a\nc\n"])
    assert not v.detail_pane_shown()
    assert v.detail._shown is None


def test_shows_the_change_under_the_cursor_in_every_pane(qtbot):
    v = shown(qtbot, ["a\nold one\nold two\nz\n", "a\nnew\nz\n"], paths=["left.txt", "right.txt"])
    v.set_detail_pane(True)
    put_cursor_on(v, 0, 2)
    assert [b.toPlainText() for b in v.detail.boxes] == ["old one\nold two", "new"]
    assert [c.text() for c in v.detail.captions] == ["left.txt", "right.txt"]


def test_follows_the_cursor_to_another_change(qtbot):
    v = shown(qtbot, ["a\nx\nb\ny\nc\n", "a\nX\nb\nY\nc\n"])
    v.set_detail_pane(True)
    put_cursor_on(v, 0, 2)
    assert v.detail.boxes[1].toPlainText() == "X"
    put_cursor_on(v, 0, 4)
    assert v.detail.boxes[1].toPlainText() == "Y"


def test_no_change_under_the_cursor_shows_the_placeholder(qtbot):
    v = shown(qtbot, ["a\nx\nb\n", "a\nX\nb\n"])
    v.set_detail_pane(True)
    put_cursor_on(v, 0, 1)
    assert not v.detail.placeholder.isHidden()
    assert all(row.isHidden() for row in v.detail._rows)


def test_an_insertion_shows_no_lines_on_the_other_side(qtbot):
    v = shown(qtbot, ["a\nnew\nb\n", "a\nb\n"])
    v.set_detail_pane(True)
    put_cursor_on(v, 0, 2)
    assert v.detail.boxes[0].toPlainText() == "new"
    assert v.detail.boxes[1].toPlainText() == "(no lines)"


def test_character_differences_are_marked(qtbot):
    v = shown(qtbot, ["the quick brown fox\n", "the quick red fox\n"])
    v.set_detail_pane(True)
    put_cursor_on(v, 0, 1)
    marked = []
    for box in v.detail.boxes:
        marked.append([s.cursor.selectedText() for s in box.extraSelections()])
    assert marked[0] and marked[1]
    assert "brown" in "".join(marked[0]) and "red" in "".join(marked[1])


def test_long_lines_wrap_inside_the_strip(qtbot):
    long = "word " * 200
    v = shown(qtbot, [long + "A\n", long + "B\n"])
    v.set_detail_pane(True)
    put_cursor_on(v, 0, 1)
    box = v.detail.boxes[0]
    assert box.lineWrapMode() == box.LineWrapMode.WidgetWidth
    assert not box.horizontalScrollBar().isVisible()
    assert v.detail.height() < 400  # limited: does not take the whole window


def test_three_way_pane_without_a_change_reads_as_the_middle(qtbot):
    v = shown(qtbot, ["a\nL\nc\n", "a\nb\nc\n", "a\nb\nc\n"], paths=["l", "m", "r"])
    v.set_detail_pane(True)
    put_cursor_on(v, 0, 2)
    assert [b.toPlainText() for b in v.detail.boxes] == ["L", "b", "b"]


def test_conflict_is_coloured_as_a_conflict(qtbot):
    v = shown(qtbot, ["a\nL\nc\n", "a\nb\nc\n", "a\nR\nc\n"])
    v.set_detail_pane(True)
    put_cursor_on(v, 0, 2)
    assert v.detail._shown[2][0] == "conflict"


def test_edits_refresh_it(qtbot):
    v = shown(qtbot, ["a\nx\nb\n", "a\nX\nb\n"])
    v.set_detail_pane(True)
    put_cursor_on(v, 0, 2)
    assert v.detail.boxes[0].toPlainText() == "x"
    from PySide6.QtGui import QTextCursor

    cur = QTextCursor(v.editors[0].document())
    cur.setPosition(v.editors[0].document().findBlockByNumber(1).position() + 1)
    cur.insertText("yz")
    v.flush()
    assert v.detail.boxes[0].toPlainText() == "xyz"


def test_big_change_is_cut_off(qtbot):
    left = "".join(f"l{i}\n" for i in range(500))
    v = shown(qtbot, [left, "x\n"])
    v.set_detail_pane(True)
    put_cursor_on(v, 0, 1)
    text = v.detail.boxes[0].toPlainText()
    assert text.splitlines()[-1].startswith("… 300 more lines")


def test_unicode_ranges_use_utf16_positions(qtbot):
    v = shown(qtbot, ["𝄞 abc def\n", "𝄞 abc xyz\n"])
    v.set_detail_pane(True)
    put_cursor_on(v, 0, 1)
    sels = v.detail.boxes[0].extraSelections()
    assert [s.cursor.selectedText() for s in sels] == ["def"]


def test_differing_ranges_pairs(qtbot):
    assert differing_ranges(["abc", None]) == [[], []]
    assert differing_ranges(["abcd", "abxd"]) == [[(2, 3)], [(2, 3)]]
    out = differing_ranges(["abcd", "abxd", "abyd"])
    assert out[0] == [(2, 3)] and out[2] == [(2, 3)] and out[1] == [(2, 3)]


def test_window_menu_toggles_and_remembers(qtbot):
    from qmeld.window import CompareWindow

    win = CompareWindow(FileDiffView(["a\nb\n", "a\nc\n"]))
    qtbot.addWidget(win)
    win.show()
    view = win.view
    assert not view.detail_pane_shown()
    win.detail_action.setChecked(True)
    assert view.detail_pane_shown()
    win2 = CompareWindow(FileDiffView(["a\nb\n", "a\nc\n"]))
    qtbot.addWidget(win2)
    assert win2.detail_action.isChecked() and win2.view.detail_pane_shown()
