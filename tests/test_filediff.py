import pytest

from qmeld.filediff import FileDiffView

pytest.importorskip("pytestqt")


def _numbered(n, change=None):
    lines = [f"line {i}\n" for i in range(n)]
    for i in change or ():
        lines[i] = f"CHANGED {i}\n"
    return "".join(lines)


def test_two_pane_chunks_reach_editors(qtbot):
    v = FileDiffView([_numbered(50), _numbered(50, change=[5])])
    qtbot.addWidget(v)
    for ed in v.editors:
        assert [(c.tag, c.start_a, c.end_a) for c in ed._chunks] == [("replace", 5, 6)]


def test_scroll_sync_follows_inserted_lines(qtbot):
    # Right pane has 10 extra lines at the top, so it must scroll further.
    left = _numbered(300)
    right = "".join(f"new {i}\n" for i in range(10)) + left
    v = FileDiffView([left, right])
    qtbot.addWidget(v)
    v.resize(600, 400)
    v.show()
    qtbot.waitExposed(v)
    lbar = v.editors[0].verticalScrollBar()
    rbar = v.editors[1].verticalScrollBar()
    lbar.setValue(100)
    assert 108 <= rbar.value() <= 111


def test_three_pane_middle_shows_all_changes(qtbot):
    base = _numbered(30)
    v = FileDiffView([_numbered(30, change=[3]), base, _numbered(30, change=[20])])
    qtbot.addWidget(v)
    assert [c.start_a for c in v.editors[1]._chunks] == [3, 20]
    assert [c.start_a for c in v.editors[0]._chunks] == [3]
    assert [c.start_a for c in v.editors[2]._chunks] == [20]
