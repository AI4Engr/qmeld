from qmeld.model import ComparisonModel


def test_identical_has_no_chunks():
    m = ComparisonModel(["a\nb\n", "a\nb\n"])
    assert m.differ.sequences_identical()
    assert m.chunks(0, 1) == []


def test_two_way_replace_chunk():
    m = ComparisonModel(["a\nb\nc\n", "a\nX\nc\n"])
    (chunk,) = m.chunks(0, 1)
    assert chunk.tag == "replace"
    assert (chunk.start_a, chunk.end_a) == (1, 2)
    assert (chunk.start_b, chunk.end_b) == (1, 2)


def test_two_way_insert_and_delete():
    m = ComparisonModel(["a\nb\n", "a\nb\nc\n"])
    (chunk,) = m.chunks(0, 1)
    assert chunk.tag == "insert"
    # Seen from the other side the same change is a delete.
    (chunk,) = m.chunks(1, 0)
    assert chunk.tag == "delete"


def test_three_way_merge_non_conflicting():
    base = "1\n2\n3\n"
    left = "1\n2\n3\nlocal\n"
    right = "start\n1\n2\n3\n"
    m = ComparisonModel([left, base, right])
    assert m.merge_all() == "start\n1\n2\n3\nlocal\n"


def test_three_way_conflict_keeps_base():
    base = "1\n2\n3\n"
    m = ComparisonModel(["1\nL\n3\n", base, "1\nR\n3\n"])
    assert m.merge_all() == "1\n2\n3\n"
    assert any(
        c is not None and c.tag == "conflict" for c in m.chunks(1, 0) + m.chunks(1, 2)
    )
