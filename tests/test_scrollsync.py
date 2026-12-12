import pytest

from qmeld.model import ComparisonModel
from qmeld.scrollsync import calc_syncpoint, map_line


def test_syncpoint_top_middle_bottom():
    # 100 lines, 20-line page: top of doc -> 0, middle -> 0.5, bottom -> 1.
    assert calc_syncpoint(0, 0, 100, 20) == 0
    assert calc_syncpoint(40, 0, 100, 20) == pytest.approx(0.5)
    assert calc_syncpoint(80, 0, 100, 20) == pytest.approx(1.0)


def test_map_line_identity_without_changes():
    m = ComparisonModel(["a\nb\nc\n", "a\nb\nc\n"])
    assert map_line(m.differ.pair_changes(0, 1), 1.5, 3, 3) == pytest.approx(1.5)


def test_map_line_after_insert_is_offset():
    # Right pane has two extra lines inserted at the top.
    m = ComparisonModel(["a\nb\nc\n", "x\ny\na\nb\nc\n"])
    assert map_line(m.differ.pair_changes(0, 1), 2.0, 3, 5) == pytest.approx(4.0)


def test_pane_chunks_are_in_pane_coordinates():
    m = ComparisonModel(["a\nb\n", "a\nb\nc\nd\n"])
    left = m.pane_chunks(0)
    right = m.pane_chunks(1)
    assert [(c.start_a, c.end_a) for c in left] == [(2, 2)]
    assert [(c.start_a, c.end_a) for c in right] == [(2, 4)]
