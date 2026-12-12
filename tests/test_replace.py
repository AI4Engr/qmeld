"""Find and Replace: the editor's replace functions and the find bar's second row."""
import pytest
from PySide6.QtGui import QTextCursor

from qmeld.editor import DiffEditor
from qmeld.filediff import FileDiffView


@pytest.fixture
def editor(qtbot):
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.setPlainText("Alpha beta\nbeta ALPHA\nalphabet gamma\nBeta")
    return ed


def shown(qtbot, texts, **kw):
    v = FileDiffView(texts, **kw)
    qtbot.addWidget(v)
    v.resize(1000, 360)
    v.show()
    qtbot.waitExposed(v)
    return v


# -- the editor ---------------------------------------------------------------


def test_replace_all_is_case_insensitive_by_default(editor):
    assert editor.replace_all("alpha", "X") == 3
    assert editor.toPlainText() == "X beta\nbeta X\nXbet gamma\nBeta"


def test_replace_all_match_case_and_whole_word(editor):
    assert editor.replace_all("Alpha", "X", match_case=True) == 1
    assert editor.replace_all("beta", "B", whole_word=True) == 3  # Beta counts: case is ignored
    assert editor.toPlainText() == "X B\nB ALPHA\nalphabet gamma\nB"


def test_replace_all_is_one_undo_step(editor):
    before = editor.toPlainText()
    editor.replace_all("a", "-")
    assert editor.toPlainText() != before
    editor.undo()
    assert editor.toPlainText() == before


def test_replace_all_with_regex_groups(editor):
    n = editor.replace_all(r"(\w+) (\w+)", r"\2 \1", regex=True)
    assert n == 3
    assert editor.toPlainText().splitlines()[0] == "beta Alpha"
    assert editor.toPlainText().splitlines()[1] == "ALPHA beta"


def test_replacement_is_literal_without_regex(editor):
    editor.replace_all("beta", r"\1 $1", match_case=True)
    assert editor.toPlainText().splitlines()[0] == r"Alpha \1 $1"


def test_empty_matches_are_skipped(editor):
    assert editor.replace_all("z*", "-", regex=True) == 0
    assert editor.toPlainText() == "Alpha beta\nbeta ALPHA\nalphabet gamma\nBeta"


def test_invalid_regex_raises(editor):
    with pytest.raises(ValueError):
        editor.replace_all("(", "x", regex=True)


def test_nothing_is_replaced_in_a_read_only_editor(editor):
    editor.setReadOnly(True)
    assert editor.replace_all("beta", "x") == 0
    assert editor.replace_selection("beta", "x") is False


def test_non_ascii_text(qtbot):
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.setPlainText("𝄞 café\n中文 café")
    assert ed.replace_all("café", "tea") == 2
    assert ed.toPlainText() == "𝄞 tea\n中文 tea"


def test_replace_selection_only_when_the_selection_is_a_match(editor):
    editor.find_text("beta")
    assert editor.replace_selection("beta", "X")
    assert editor.toPlainText().startswith("Alpha X\n")
    cur = editor.textCursor()
    cur.setPosition(0)
    cur.setPosition(3, QTextCursor.MoveMode.KeepAnchor)  # "Alp": not a match for "beta"
    editor.setTextCursor(cur)
    assert editor.replace_selection("beta", "X") is False
    assert editor.toPlainText().startswith("Alpha X\n")


# -- the view -----------------------------------------------------------------


def test_replace_row_opens_with_ctrl_h_and_not_with_find(qtbot):
    v = shown(qtbot, ["a b a", "a b a"])
    v.open_find()
    assert v.findbar.isVisible() and not v.findbar.replace_row.isVisible()
    v.open_replace()
    assert v.findbar.replace_row.isVisible()


def test_replace_all_in_the_focused_pane_keeps_the_diff_in_step(qtbot):
    v = shown(qtbot, ["a b a\nsame\n", "a b a\nsame\n"])
    assert v.model.differ.diff_count() == 0
    v.focus_pane = 0
    v.open_replace()
    v.findbar.entry.setText("a")
    v.findbar.replacement.setText("X")
    v.findbar.replace_all_button.click()
    assert v.editors[0].text() == "X b X\nsXme\n"
    assert v.editors[1].text() == "a b a\nsame\n"  # the other pane is untouched
    assert v.model.differ.diff_count() == 1
    assert v.resync_count == 0
    assert v.findbar.status.text() == "Replaced 3 matches"
    assert v.is_modified(0) and not v.is_modified(1)


def test_replace_steps_through_matches(qtbot):
    v = shown(qtbot, ["one two one", "x"])
    v.focus_pane = 0
    v.open_replace()
    v.findbar.entry.setText("one")
    v.findbar.replacement.setText("1")
    v.findbar.replace_button.click()  # nothing selected yet or selected by the incremental find
    v.findbar.replace_button.click()
    v.findbar.replace_button.click()
    assert v.editors[0].text() == "1 two 1"


def test_replace_in_a_read_only_pane_is_refused(qtbot):
    v = shown(qtbot, ["abc", "abc", "abc"])
    v.set_read_only([0])
    v.focus_pane = 0
    v.open_replace()
    assert not v.findbar.replace_button.isEnabled()
    v.findbar.entry.setText("abc")
    v.findbar.replacement.setText("x")
    assert v.replace_all_matches() == 0
    assert v.findbar.status.text() == "This pane is read only"
    assert v.editors[0].text() == "abc"


def test_replace_status_for_no_match_and_bad_regex(qtbot):
    v = shown(qtbot, ["abc", "abc"])
    v.open_replace()
    v.findbar.entry.setText("zzz")
    v.findbar.replacement.setText("x")
    assert v.replace_all_matches() == 0
    assert v.findbar.status.text() == "Not found"
    v.findbar.regex.setChecked(True)
    v.findbar.entry.setText("(")
    assert v.replace_all_matches() == 0
    assert v.findbar.status.text().startswith("Invalid regex")
