import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QTextCursor

from qmeld import theme
from qmeld.editor import DiffEditor
from qmeld.filediff import FileDiffView
from qmeld.window import CompareWindow


def shown(qtbot, texts, size=(1000, 360), **kw):
    v = FileDiffView(texts, **kw)
    qtbot.addWidget(v)
    v.resize(*size)
    v.show()
    qtbot.waitExposed(v)
    return v


def selected(ed):
    return ed.textCursor().selectedText()


@pytest.fixture
def editor(qtbot):
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.setPlainText("Alpha beta\nbeta ALPHA\nalphabet gamma\nBeta")
    return ed


# -- DiffEditor.find_text ---------------------------------------------------


def test_find_is_case_insensitive_by_default_and_moves_forward(editor):
    hits = []
    for _ in range(4):
        found, wrapped = editor.find_text("alpha")
        assert found
        hits.append((editor.textCursor().blockNumber(), selected(editor), wrapped))
    assert hits == [
        (0, "Alpha", False),
        (1, "ALPHA", False),
        (2, "alpha", False),  # the start of "alphabet"
        (0, "Alpha", True),  # wrapped back to the start
    ]


def test_find_reports_wrapping(editor):
    # "beta" occurs on lines 0, 1 and 3 ("alphabet" has "bet" but no "beta").
    results = [editor.find_text("beta") for _ in range(5)]
    assert [r[0] for r in results] == [True] * 5
    assert [r[1] for r in results] == [False, False, False, True, False]


def test_find_backward(editor):
    editor.moveCursor(QTextCursor.MoveOperation.End)
    assert editor.find_text("beta", forward=False) == (True, False)
    assert (editor.textCursor().blockNumber(), selected(editor)) == (3, "Beta")
    editor.find_text("beta", forward=False)
    assert editor.textCursor().blockNumber() == 1  # skips "alphabet"


def test_match_case_and_whole_word(editor):
    assert editor.find_text("beta", match_case=True) == (True, False)
    assert editor.textCursor().blockNumber() == 0
    editor.moveCursor(QTextCursor.MoveOperation.Start)
    lines = []
    for _ in range(3):
        editor.find_text("alpha", whole_word=True)
        lines.append(editor.textCursor().blockNumber())
    # Lines 0 and 1, never the "alphabet" on line 2, then wrapped to 0.
    assert lines == [0, 1, 0]


def test_regex_search_and_invalid_regex(editor):
    assert editor.find_text(r"be\w+", regex=True)[0]
    assert selected(editor) == "beta"
    with pytest.raises(ValueError):
        editor.find_text("(", regex=True)


def test_regex_whole_word(editor):
    lines = []
    for _ in range(3):
        editor.find_text("alpha", regex=True, whole_word=True)
        lines.append(editor.textCursor().blockNumber())
    assert lines == [0, 1, 0]  # "alphabet" on line 2 is skipped


def test_not_found_and_empty_pattern(editor):
    assert editor.find_text("zzz") == (False, False)
    assert editor.find_text("") == (False, False)


def test_incremental_search_keeps_current_match(editor):
    editor.find_text("beta")
    editor.find_text("beta")  # now on line 1
    editor.find_text("bet", from_selection_start=True)
    assert editor.textCursor().blockNumber() == 1  # did not jump ahead


# -- find bar in the view ---------------------------------------------------


def test_find_bar_searches_the_focused_pane(qtbot):
    v = shown(qtbot, ["one\ntwo\nthree", "one\nTWO\nthree"])
    v.focus_pane = 1
    v.open_find()
    assert v.findbar.isVisible()
    qtbot.keyClicks(v.findbar.entry, "two")
    assert v.editors[1].textCursor().blockNumber() == 1
    assert selected(v.editors[1]) == "TWO"
    assert not v.editors[0].textCursor().hasSelection()
    assert v.findbar.status.text() == ""


def test_find_bar_status_messages(qtbot):
    v = shown(qtbot, ["abc\nabd", "abc\nabd"])
    v.open_find()
    qtbot.keyClicks(v.findbar.entry, "zzz")
    assert v.findbar.status.text() == "Not found"
    v.findbar.entry.setText("ab")
    v.findbar.find_requested.emit(True)
    v.findbar.find_requested.emit(True)
    assert v.findbar.status.text() == "Wrapped around"
    v.findbar.regex.setChecked(True)
    v.findbar.entry.setText("(")
    assert v.findbar.status.text().startswith("Invalid regex")


def test_find_prefills_from_selection_and_escape_closes(qtbot):
    v = shown(qtbot, ["hello world", "hello world"])
    ed = v.editors[0]
    ed.setFocus()
    cur = ed.textCursor()
    cur.setPosition(6)
    cur.setPosition(11, QTextCursor.MoveMode.KeepAnchor)
    ed.setTextCursor(cur)
    v.open_find()
    assert v.findbar.pattern() == "world"
    qtbot.keyClick(v.findbar.entry, Qt.Key.Key_Escape)
    assert not v.findbar.isVisible()


def test_find_next_with_empty_pattern_opens_the_bar(qtbot):
    v = shown(qtbot, ["a", "a"])
    v.find_next()
    assert v.findbar.isVisible()


# -- go to line ---------------------------------------------------------------


def test_goto_line_clamps_and_moves_cursor(qtbot):
    v = shown(qtbot, ["\n".join(str(i) for i in range(100))] * 2)
    v.goto_line(0, 50)
    assert v.cursor_line(0) == 49
    v.goto_line(0, 9999)
    assert v.cursor_line(0) == 99
    v.goto_line(0, -3)
    assert v.cursor_line(0) == 0


# -- line numbers -------------------------------------------------------------


def test_line_numbers_hidden_by_default_and_reserve_space_when_shown(qtbot):
    v = shown(qtbot, ["a\nb\nc", "a\nb\nc"])
    ed = v.editors[0]
    assert not ed.line_numbers_shown()
    assert ed.viewportMargins().left() == 0
    x0 = ed.viewport().x()
    v.set_line_numbers(True)
    assert ed.viewportMargins().left() == ed.line_number_width() > 0
    assert ed.viewport().x() == x0 + ed.line_number_width()
    v.set_line_numbers(False)
    assert ed.viewport().x() == x0


def test_line_number_width_grows_with_digits(qtbot):
    v = shown(qtbot, ["\n".join(["x"] * 5), "\n".join(["x"] * 5)])
    ed = v.editors[0]
    small = ed.line_number_width()
    ed.setPlainText("\n".join(["x"] * 12345))
    assert ed.line_number_width() > small


def test_line_numbers_do_not_move_chunk_geometry(qtbot):
    v = shown(qtbot, ["a\nX\nc", "a\nb\nc"])
    ed = v.editors[0]
    y = ed.y_for_line(1)
    v.set_line_numbers(True)
    assert ed.y_for_line(1) == y
    gutter = v.gutters[0]
    assert ed.viewport_top_in(gutter) == ed.viewport_top_in(gutter)


def test_line_numbers_are_painted(qtbot):
    v = shown(qtbot, ["one\ntwo\nthree", "one\ntwo\nthree"])
    v.set_line_numbers(True)
    ed = v.editors[0]
    ed.show()
    img = ed._numbers.grab().toImage()
    base = ed.palette().window().color()
    # Some pixel in the strip differs from the plain background: digits drawn.
    assert any(
        img.pixelColor(x, y) != base
        for x in range(img.width())
        for y in range(0, 3 * int(ed.line_height()))
    )


# -- actions, shortcuts and the window ---------------------------------------


@pytest.fixture
def isolated_settings(tmp_path):
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path))
    return tmp_path


def test_ctrl_s_saves_through_the_action(qtbot, tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("one\n")
    v = shown(qtbot, ["one\n", "two\n"], paths=[str(f), None])
    v.editors[0].setFocus()
    qtbot.waitUntil(lambda: v.editors[0].hasFocus())
    v.editors[0].insertPlainText("new ")
    qtbot.keyClick(v.editors[0], Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert f.read_text() == "new one\n"


def test_find_shortcut_opens_the_bar(qtbot):
    v = shown(qtbot, ["a", "b"])
    v.editors[0].setFocus()
    qtbot.waitUntil(lambda: v.editors[0].hasFocus())
    qtbot.keyClick(v.editors[0], Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert v.findbar.isVisible()


def test_every_shortcut_is_unique(qtbot, isolated_settings):
    v = shown(qtbot, ["a", "b", "c"])
    win = CompareWindow(v)
    qtbot.addWidget(win)
    seen = {}
    for act in {*v.actions(), *win.findChildren(type(v.action("save")))}:
        for key in act.shortcuts():
            text = key.toString()
            assert text not in seen or seen[text] is act, f"{text} bound twice"
            seen[text] = act
    assert "Ctrl+S" in seen and "Alt+Left" in seen


def test_window_menus_use_the_views_actions(qtbot, isolated_settings):
    v = shown(qtbot, ["a", "b", "c"])
    win = CompareWindow(v)
    qtbot.addWidget(win)
    menus = {m.title(): m for m in win.menuBar().findChildren(type(win.menuBar().addMenu("x")))}
    assert v.action("save") in menus["&File"].actions()
    assert v.action("find") in menus["&Edit"].actions()
    assert v.action("merge-all") in menus["&Changes"].actions()  # 3-way only


def test_two_way_window_has_no_merge_all_entry(qtbot, isolated_settings):
    v = shown(qtbot, ["a", "b"])
    win = CompareWindow(v)
    qtbot.addWidget(win)
    changes = [m for m in win.menuBar().findChildren(type(win.menuBar().addMenu("x"))) if m.title() == "&Changes"][0]
    assert v.action("merge-all") not in changes.actions()


def test_line_number_setting_is_saved_and_restored(qtbot, isolated_settings):
    v1 = shown(qtbot, ["a", "b"])
    win1 = CompareWindow(v1)
    qtbot.addWidget(win1)
    assert not v1.line_numbers_shown()
    win1.line_numbers_action.setChecked(True)
    assert v1.line_numbers_shown()

    v2 = shown(qtbot, ["a", "b"])
    win2 = CompareWindow(v2)
    qtbot.addWidget(win2)
    assert v2.line_numbers_shown()
    assert win2.line_numbers_action.isChecked()
