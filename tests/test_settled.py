"""In a three-way merge, changes that were dealt with fade; the open ones keep their colour."""
import pytest

from qmeld.filediff import FileDiffView


def numbered(n, change=None, tag="X"):
    return "".join((f"{tag}{i}\n" if i in (change or ()) else f"l{i}\n") for i in range(n))


@pytest.fixture
def merge(qtbot):
    base = numbered(40)
    local = numbered(40, {5, 20}, "L")  # left changes lines 5 and 20
    remote = numbered(40, {30}, "R")  # right changes line 30 only
    local = local.replace("L20\n", "L20\n")
    v = FileDiffView([local, base, remote])
    qtbot.addWidget(v)
    v.resize(1000, 500)
    v.show()
    qtbot.waitExposed(v)
    return v


def test_nothing_is_settled_when_the_merge_opens(merge):
    assert merge.model.differ.diff_count() == 3
    assert merge.settled_changes() == set()


def take(view, src, index):
    chunk = view.model.differ.get_chunk(index, src, 1)
    view.replace_chunk(src, 1, chunk)
    view.flush()


def test_a_change_taken_from_a_side_is_settled_and_the_others_are_not(merge):
    differ = merge.model.differ
    first_left = next(i for i in range(differ.diff_count()) if differ.get_chunk(i, 0, 1) is not None)
    take(merge, 0, first_left)
    settled = merge.settled_changes()
    assert len(settled) == 1
    assert merge.model.differ.diff_count() == 3  # the pane that did not make the change still differs
    # the other two are still to be decided
    assert len(merge.model.differ.conflicts) == 0


def test_settled_chunks_reach_the_editors_linkmaps_and_map(merge):
    differ = merge.model.differ
    i = next(i for i in range(differ.diff_count()) if differ.get_chunk(i, 0, 1) is not None)
    take(merge, 0, i)
    settled = merge.settled_changes()
    assert settled
    # the left pane now agrees with the result there; the other two show it faded
    assert not merge.editors[0]._dimmed
    assert merge.editors[1]._dimmed and merge.editors[2]._dimmed
    assert merge.chunkmaps[1].dimmed_changes == settled
    merge.chunkmaps[1]._ensure_marks()
    assert {m.index for m in merge.chunkmaps[1].marks if m.dimmed} == settled
    for lm in merge.linkmaps:
        img = lm.grab().toImage()
        assert not img.isNull()
    assert any(merge._settled_pairs.values())


def test_a_hand_edit_settles_a_change(merge):
    ed = merge.editors[1]
    block = ed.document().findBlockByNumber(30)  # right's change, in the result
    cur = ed.textCursor()
    cur.setPosition(block.position())
    cur.movePosition(cur.MoveOperation.EndOfBlock, cur.MoveMode.KeepAnchor)
    cur.insertText("typed by hand")
    merge.flush()
    assert len(merge.settled_changes()) == 1


def test_an_open_conflict_is_never_faded(qtbot):
    v = FileDiffView(["a\nL\nc\n", "a\nb\nc\n", "a\nR\nc\n"])
    qtbot.addWidget(v)
    assert v.unresolved_changes() == {0}
    assert v.settled_changes() == set()
    v.editors[1].setPlainText("a\nL\nc\n")  # settle it by hand
    v.flush()
    assert v.unresolved_changes() == set()
    assert v.settled_changes() == {0}


def test_two_way_comparisons_never_fade(qtbot):
    v = FileDiffView(["a\nX\nc\n", "a\nb\nc\n"])
    qtbot.addWidget(v)
    v.editors[1].setPlainText("a\nX\nc\n")
    v.flush()
    assert v.settled_changes() == set()


def test_changing_ignore_options_does_not_fade_everything(merge):
    from qmeld.model import CompareOptions

    merge.set_compare_options(CompareOptions(space="all"))
    assert merge.settled_changes() == set()


def test_undo_unsettles(merge):
    differ = merge.model.differ
    i = next(i for i in range(differ.diff_count()) if differ.get_chunk(i, 0, 1) is not None)
    take(merge, 0, i)
    assert merge.settled_changes()
    merge.editors[1].undo()
    merge.flush()
    assert merge.settled_changes() == set()
