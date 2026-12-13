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


def test_line_mapper_agrees_with_map_line():
    import random

    from qmeld.model import ComparisonModel
    from qmeld.scrollsync import LineMapper

    rng = random.Random(4)
    a = [f"l{i}" for i in range(200)]
    b = list(a)
    for _ in range(25):
        k = rng.randrange(len(b))
        b[k : k + rng.randrange(0, 3)] = [f"n{rng.random()}" for _ in range(rng.randrange(0, 4))]
    m = ComparisonModel(["\n".join(a), "\n".join(b)])
    mapper = LineMapper(m.differ.pair_changes(0, 1))
    for target in [0, 0.5, 1, 17.25, 60, 99.9, 150, 199, 200] + [rng.uniform(0, 200) for _ in range(300)]:
        want = map_line(m.differ.pair_changes(0, 1), target, len(a), len(b))
        assert mapper.map(target, len(a), len(b)) == pytest.approx(want)
