import pytest
from PySide6.QtCore import QSettings

from qmeld.filediff import FileDiffView
from qmeld.model import CompareOptions, ComparisonModel
from qmeld.prefs import settings
from qmeld.window import CompareWindow


def chunks(model, pane=0):
    return [(c.tag, c.start_a, c.end_a) for c in model.pane_chunks(pane)]


A = "int main() {\n    return 0;\n}\n"
B = "int  main()  {\n\treturn 0;   \n}\n"  # same code, different spacing


def test_keys():
    k = lambda **kw: CompareOptions(**kw).key
    assert k()("  a  b ") == "  a  b "
    assert k(space="trailing")("  a  b  ") == "  a  b"
    assert k(space="change")("  a \t b  ") == "a b"
    assert k(space="all")("  a \t b  ") == "ab"
    assert k(ignore_case=True)("AbC") == "abc"
    with pytest.raises(ValueError):
        CompareOptions(space="bogus")
    assert not CompareOptions().active and CompareOptions(ignore_case=True).active


def test_default_sees_every_space_difference():
    m = ComparisonModel([A, B])
    assert len(chunks(m)) == 1


@pytest.mark.parametrize("space,expected_chunks", [("trailing", 1), ("change", 0), ("all", 0)])
def test_space_modes_on_two_files(space, expected_chunks):
    m = ComparisonModel([A, B], options=CompareOptions(space=space))
    assert len(chunks(m)) == expected_chunks


def test_trailing_mode_still_sees_leading_and_inner_changes():
    m = ComparisonModel(["a b\n", "a  b\n"], options=CompareOptions(space="trailing"))
    assert chunks(m)
    m = ComparisonModel(["a b  \n", "a b\n"], options=CompareOptions(space="trailing"))
    assert not chunks(m)


def test_case_and_real_differences_survive():
    m = ComparisonModel(["Hello\nWorld\n", "HELLO\nWorlds\n"], options=CompareOptions(ignore_case=True))
    assert chunks(m) == [("replace", 1, 2)]


def test_blank_lines_can_be_ignored():
    m = ComparisonModel(["a\nb\n", "a\n\n\nb\n"])
    assert chunks(m)
    m = ComparisonModel(["a\nb\n", "a\n\n\nb\n"], options=CompareOptions(ignore_blank_lines=True))
    assert not chunks(m)


def test_options_can_change_later_and_the_lines_stay_as_typed():
    m = ComparisonModel([A, B])
    assert chunks(m)
    m.set_options(CompareOptions(space="all"))
    assert not chunks(m)
    assert m.texts[1] == B  # nothing was altered
    m.set_options(CompareOptions())
    assert chunks(m)


def test_incremental_edits_use_the_keys():
    m = ComparisonModel(["a\nb\nc\n", "a\nb\nc\n"], options=CompareOptions(space="all", ignore_case=True))
    m.apply_edit(1, 1, 1, ["  B  "])  # only spacing and case
    assert not chunks(m)
    m.apply_edit(1, 1, 1, ["  X  "])
    assert chunks(m) == [("replace", 1, 2)]
    m.apply_edit(1, 1, 1, ["b", "extra"])  # a line added
    assert chunks(m)
    assert m.keys[1][:4] == ["a", "b", "extra", "c"] and m.lines[1][:4] == ["a", "b", "extra", "c"]


def test_three_way_merge_uses_the_real_text():
    base = "x\nBase\n"
    left = "x\nBASE\n"  # only case differs from base
    right = "x\nBase\nnew\n"
    m = ComparisonModel([left, base, right], options=CompareOptions(ignore_case=True))
    merged = m.merge_all()
    assert "new" in merged and "BASE" not in merged


def test_view_applies_and_reports_options(qtbot):
    v = FileDiffView([A, B])
    qtbot.addWidget(v)
    assert v.model.differ.diff_count() == 1 and "ignoring" not in v.progress_text()
    v.set_compare_options(CompareOptions(space="all"))
    assert v.model.differ.diff_count() == 0
    assert v.progress_text() == "No changes · ignoring all space"
    # the text in the panes is untouched
    assert v.editors[1].text() == B


def test_editing_in_a_view_follows_the_options(qtbot):
    v = FileDiffView(["a\nb\n", "a\nb\n"], options=CompareOptions(ignore_case=True))
    qtbot.addWidget(v)
    v.editors[1].setPlainText("a\nB\n")
    v.flush()
    assert v.model.differ.diff_count() == 0
    v.editors[1].setPlainText("a\nc\n")
    v.flush()
    assert v.model.differ.diff_count() == 1


def test_window_menu_applies_remembers_and_restores(qtbot):
    v = FileDiffView([A, B])
    w = CompareWindow(v)
    qtbot.addWidget(w)
    assert w.compare_options == CompareOptions()
    w.space_actions["all"].setChecked(True)
    w.ignore_case_action.setChecked(True)
    assert v.compare_options() == CompareOptions(space="all", ignore_case=True)
    assert v.model.differ.diff_count() == 0
    assert settings().value("compare/space", "none", type=str) == "all"
    # a view opened afterwards, and a new window, both follow
    w.add_tab(FileDiffView([A, B]))
    assert w.views()[-1].compare_options().space == "all"
    w2 = CompareWindow(FileDiffView([A, B]))
    qtbot.addWidget(w2)
    assert w2.compare_options == CompareOptions(space="all", ignore_case=True)


def test_ignore_menu_is_in_the_view_menu(qtbot):
    w = CompareWindow(FileDiffView([A, B]))
    qtbot.addWidget(w)
    sub = [m for m in w.view_menu.findChildren(type(w.view_menu)) if "Ignore" in m.title()]
    assert sub and set(w.space_actions.values()) <= set(sub[0].actions())


def test_command_line_options_win_but_are_not_remembered(qtbot):
    from qmeld.cli import parse_args

    args = parse_args(["--ignore-space", "all", "-i", "a.txt", "b.txt"])
    assert args.ignore_space == "all" and args.ignore_case and not args.ignore_blank_lines
    w = CompareWindow(FileDiffView([A, B]))
    qtbot.addWidget(w)
    w.use_compare_options(CompareOptions("all", True, False))
    assert w.views()[0].compare_options() == CompareOptions("all", True, False)
    assert settings().value("compare/space", "none", type=str) == "none"
