"""One-click Take Left / Right / Both for the change under the cursor of a three-way merge."""
import pytest

from qmeld.filediff import FileDiffView


def view(qtbot, local, base, remote):
    v = FileDiffView([local, base, remote])
    qtbot.addWidget(v)
    v.resize(1000, 500)
    v.show()
    qtbot.waitExposed(v)
    return v


def at(v, pane, line):
    ed = v.editors[pane]
    cur = ed.textCursor()
    cur.setPosition(ed.line_pos(line))
    ed.setTextCursor(cur)
    v.focus_pane = pane
    v._update_cursor_chunk()


CONFLICT = ("a\nL\nc\n", "a\nb\nc\n", "a\nR\nc\n")


@pytest.mark.parametrize(
    "kind, expected",
    [
        ("left", "a\nL\nc\n"),
        ("right", "a\nR\nc\n"),
        ("left-right", "a\nL\nR\nc\n"),
        ("right-left", "a\nR\nL\nc\n"),
    ],
)
@pytest.mark.parametrize("pane", [0, 1, 2])
def test_each_kind_gives_its_text_whichever_pane_has_the_cursor(qtbot, kind, expected, pane):
    v = view(qtbot, *CONFLICT)
    at(v, pane, 1)
    assert v.take(kind)
    assert v.editors[1].text() == expected


def test_one_undo_step_and_the_conflict_counts_as_resolved(qtbot):
    v = view(qtbot, *CONFLICT)
    at(v, 1, 1)
    assert v.unresolved_count() == 1
    v.take("left-right")
    v.flush()
    assert v.unresolved_count() == 0
    ed = v.editors[1]
    ed.undo()
    assert ed.text() == CONFLICT[1] and not ed.document().isUndoAvailable()
    ed.redo()
    assert ed.text() == "a\nL\nR\nc\n"


def test_multi_line_sides_keep_their_lines_in_order(qtbot):
    v = view(qtbot, "a\nL1\nL2\nc\n", "a\nb\nc\n", "a\nR1\nR2\nR3\nc\n")
    at(v, 1, 1)
    v.take("right-left")
    assert v.editors[1].text() == "a\nR1\nR2\nR3\nL1\nL2\nc\n"


def test_at_the_end_of_a_file_without_a_final_newline(qtbot):
    v = view(qtbot, "a\nL", "a\nb", "a\nR")
    at(v, 1, 1)
    v.take("left-right")
    assert v.editors[1].text() == "a\nL\nR"
    v.editors[1].undo()
    v.flush()
    at(v, 1, 1)
    assert v.take("right-left")
    assert v.editors[1].text() == "a\nR\nL"


def test_at_the_start_of_a_file(qtbot):
    v = view(qtbot, "L\nb\n", "b\n", "R\nb\n")
    at(v, 1, 0)
    v.take("left-right")
    assert v.editors[1].text() == "L\nR\nb\n"


def test_both_sides_making_the_same_change_keeps_it_once(qtbot):
    v = view(qtbot, "a\nX\nc\n", "a\nb\nc\n", "a\nX\nc\n")
    at(v, 1, 1)
    assert v.can_take("left-right")
    v.take("left-right")
    assert v.editors[1].text() == "a\nX\nc\n"


def test_both_needs_both_sides_to_have_changed_it(qtbot):
    v = view(qtbot, "a\nL\nc\n", "a\nb\nc\n", "a\nb\nc\n")  # only the left changed
    at(v, 1, 1)
    assert v.can_take("left") and not v.can_take("right")
    assert not v.can_take("left-right") and not v.take("left-right")
    assert v.editors[1].text() == "a\nb\nc\n"
    v.take("left")
    assert v.editors[1].text() == "a\nL\nc\n"


def test_nothing_happens_off_a_change_or_in_a_two_way_view_or_a_read_only_result(qtbot):
    v = view(qtbot, "a\nL\nc\nd\n", "a\nb\nc\nd\n", "a\nR\nc\nd\n")
    at(v, 1, 3)  # line d: no change here
    assert v.cursor_chunk is None
    assert not any(v.can_take(k) for k in v.TAKE_KINDS)
    assert not v.take("left")
    two = FileDiffView(["a\nX\n", "a\nb\n"])
    qtbot.addWidget(two)
    assert not two.take("left") and "take-left" in two._actions
    ro = view(qtbot, *CONFLICT)
    ro.set_read_only([1])
    at(ro, 1, 1)
    assert not ro.take("left")


def test_actions_follow_the_cursor_and_have_keys(qtbot):
    v = view(qtbot, *CONFLICT)
    at(v, 0, 1)
    assert all(v.action(f"take-{k}").isEnabled() for k in v.TAKE_KINDS)
    at(v, 0, 0)
    assert not any(v.action(f"take-{k}").isEnabled() for k in v.TAKE_KINDS)
    assert v.action("take-left").shortcut().toString() == "Ctrl+1"
    assert v.action("take-right").shortcut().toString() == "Ctrl+3"
    assert v.action("take-left-right").shortcut().toString() == "Ctrl+2"


def test_changes_menu_lists_them_for_three_way_only(qtbot):
    from qmeld.window import CompareWindow

    win = CompareWindow(view(qtbot, *CONFLICT))
    qtbot.addWidget(win)
    names = [a.text().replace("&", "") for a in win.changes_menu.actions()]
    assert any("Take Left" in n for n in names) and any("Right then Left" in n for n in names)
    win2 = CompareWindow(FileDiffView(["a\nX\n", "a\nb\n"]))
    qtbot.addWidget(win2)
    assert not any("Take" in a.text() for a in win2.changes_menu.actions())


def test_both_is_off_when_the_sides_changed_different_lines(qtbot):
    # left changes line 1, right changes lines 1-2 of the result
    v = view(qtbot, "a\nL\nc\nd\n", "a\nb\nc\nd\n", "a\nR1\nR2\nd\n")
    at(v, 1, 1)
    left, right = v._side_chunks()
    if (left.start_b, left.end_b) != (right.start_b, right.end_b):
        assert not v.can_take("left-right")
    assert v.can_take("left") and v.can_take("right")


# -- an independent check: taking one side at every change gives that side ------

import random


def edit(lines, rng):
    lines = list(lines)
    for _ in range(rng.randint(0, 3)):
        op = rng.choice("ird")
        i = rng.randrange(0, len(lines) + 1)
        if op == "i":
            lines[i:i] = [f"new{rng.randint(0, 99)}"]
        elif op == "r" and lines:
            lines[min(i, len(lines) - 1)] = f"chg{rng.randint(0, 99)}"
        elif op == "d" and lines:
            del lines[min(i, len(lines) - 1)]
    return lines


def text(lines, final_newline):
    return "\n".join(lines) + ("\n" if final_newline else "")


def take_everywhere(v, pane, kind):
    """Click Take on every change that ``pane`` made, last one first."""
    for _ in range(60):
        differ = v.model.differ
        todo = [i for i in range(differ.diff_count()) if differ.get_chunk(i, pane, 1) is not None]
        if not todo:
            return
        v.cursor_chunk = todo[-1]
        assert v.take(kind)
        v.flush()
    raise AssertionError("taking did not settle")


@pytest.mark.parametrize("seed", range(4))
def test_taking_a_side_at_every_change_reproduces_that_side(qtbot, seed):
    """Wherever a side changed something, the result takes it; where it did not, the
    result already has that side's (= the base) text. So the result is that side."""
    from PySide6.QtCore import QCoreApplication, QEvent

    rng = random.Random(seed)
    for _ in range(10):
        base = [f"l{i}" for i in range(rng.randint(2, 10))]
        left, right = edit(base, rng), edit(base, rng)
        nl = rng.random() < 0.7
        texts = [text(left, nl), text(base, nl), text(right, nl)]
        for pane, kind in ((0, "left"), (2, "right")):
            v = FileDiffView(list(texts))
            try:
                take_everywhere(v, pane, kind)
                assert v.editors[1].text() == texts[pane], (kind, texts)
            finally:
                v.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_right_click_menu_offers_the_take_actions_on_the_change_clicked(qtbot):
    from PySide6.QtCore import QPoint

    v = view(qtbot, "a\nL\nc\nd\n", "a\nb\nc\nd\n", "a\nR\nc\nd\n")
    ed = v.editors[0]
    pos = QPoint(5, int(ed.y_for_line(1) + ed.line_height() / 2))
    menu = ed.build_context_menu(pos)
    names = [a.text().replace("&", "") for a in menu.actions()]
    assert "Take Left" in names and "Take Right" in names and "Take Both, Left then Right" in names
    assert v.cursor_chunk == 0  # the click chose the change
    assert all(a.isEnabled() for a in menu.actions() if a.text().startswith("Take"))
    menu.deleteLater()
    two = FileDiffView(["a\nX\n", "a\nb\n"])
    qtbot.addWidget(two)
    names = [a.text() for a in two.editors[0].build_context_menu(pos).actions()]
    assert not any("Take" in n for n in names)


TWO = ("a\nL1\nc\nd\nL2\nf\n", "a\nb1\nc\nd\nb2\nf\n", "a\nR1\nc\nd\nR2\nf\n")


@pytest.mark.parametrize("kind, expected", [("left", TWO[0]), ("right", TWO[2])])
def test_take_all_conflicts_is_one_undo_step(qtbot, kind, expected):
    v = view(qtbot, *TWO)
    assert v.unresolved_count() == 2
    assert v.take_all_conflicts(kind) == 2
    v.flush()
    assert v.editors[1].text() == expected
    assert v.unresolved_count() == 0
    v.editors[1].undo()
    assert v.editors[1].text() == TWO[1]


def test_take_all_leaves_settled_conflicts_alone(qtbot):
    v = view(qtbot, *TWO)
    at(v, 1, 1)
    v.take("right")
    v.flush()
    assert v.take_all_conflicts("left") == 1
    assert v.editors[1].text() == "a\nR1\nc\nd\nL2\nf\n"


def test_restore_base_undoes_a_take_for_that_change_only(qtbot):
    v = view(qtbot, *TWO)
    v.take_all_conflicts("left")
    v.flush()
    at(v, 1, 1)
    assert v.restore_base()
    v.flush()
    assert v.editors[1].text() == "a\nb1\nc\nd\nL2\nf\n"
    assert v.unresolved_count() == 1


def test_restore_base_after_a_hand_edit_and_when_nothing_changed(qtbot):
    v = view(qtbot, *TWO)
    at(v, 1, 1)
    assert not v.restore_base()  # the result still is the base
    v.take("left-right")
    v.flush()
    assert v.restore_base()
    assert v.editors[1].text() == TWO[1]


def test_restore_base_after_taking_every_change_gives_the_base_back(qtbot):
    v = view(qtbot, *TWO)
    v.take_all_conflicts("right")
    v.flush()
    for line in (4, 1):
        at(v, 1, line)
        v.restore_base()
        v.flush()
    assert v.editors[1].text() == TWO[1]
