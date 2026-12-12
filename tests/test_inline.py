import pytest

from qmeld import inline


@pytest.fixture(autouse=True)
def fresh_cache():
    inline.clear_cache()


def marked(text, ranges):
    """Render ``text`` with the highlighted parts in [brackets]."""
    out, pos = [], 0
    for lo, hi in ranges:
        out.append(text[pos:lo] + "[" + text[lo:hi] + "]")
        pos = hi
    return "".join(out) + text[pos:]


def test_single_character_change():
    a, b = "hello world\n", "hello wurld\n"
    ra, rb = inline.inline_ranges(a, b)
    assert marked(a, ra) == "hello w[o]rld\n"
    assert marked(b, rb) == "hello w[u]rld\n"


def test_insertion_only_highlights_the_added_side():
    a, b = "foo bar\n", "foo big bar\n"
    ra, rb = inline.inline_ranges(a, b)
    assert ra == []
    # Character-level alignment may shift the inserted run ("ig b" rather
    # than "big "); what matters is that removing it gives the other side.
    inserted = "".join(b[lo:hi] for lo, hi in rb)
    assert len(inserted) == len(b) - len(a)
    kept = "".join(b[i] for i in range(len(b)) if not any(lo <= i < hi for lo, hi in rb))
    assert kept == a


def test_short_equal_run_inside_a_change_is_folded_in():
    # The "1" between two changes is shorter than MIN_EQUAL_RUN, so it is
    # highlighted as part of one change rather than leaving a hole.
    a, b = "AAA1BBB", "CCC1DDD"
    ra, rb = inline.inline_ranges(a, b)
    assert marked(a, ra) == "[AAA1BBB]"
    assert marked(b, rb) == "[CCC1DDD]"
    # A run of exactly MIN_EQUAL_RUN characters is kept as unchanged.
    ra, _ = inline.inline_ranges("AAA123BBB", "CCC123DDD")
    assert marked("AAA123BBB", ra) == "[AAA]123[BBB]"


def test_long_equal_run_is_not_highlighted():
    a, b = "AAA same text BBB", "CCC same text DDD"
    ra, rb = inline.inline_ranges(a, b)
    assert marked(a, ra) == "[AAA] same text [BBB]"
    assert marked(b, rb) == "[CCC] same text [DDD]"


def test_identical_text_has_no_ranges():
    assert inline.inline_ranges("same\n", "same\n") == ([], [])


def test_oversized_chunk_highlights_everything():
    a = "a" * (inline.INLINE_LIMIT // 2 + 1)
    b = "b" * (inline.INLINE_LIMIT // 2 + 1)
    assert inline.inline_ranges(a, b) == ([(0, len(a))], [(0, len(b))])


def test_cache_serves_swapped_arguments_without_recomputing(monkeypatch):
    inline.inline_ranges("one two", "one too")
    monkeypatch.setattr(inline, "_compute", lambda *a: pytest.fail("recomputed"))
    ra, rb = inline.inline_ranges("one too", "one two")
    assert marked("one too", ra) == "one t[o]o"
    assert marked("one two", rb) == "one t[w]o"


def test_to_segments_splits_ranges_at_line_breaks():
    text = "abc\ndef\nghi\n"
    # Range covers "c\nde" -> end of line 0 and start of line 1
    lo = text.index("c")
    hi = text.index("e") + 1
    assert inline.to_segments(text, [(lo, hi)]) == [(0, 2, 3), (1, 0, 2)]


def test_to_segments_ignores_newline_only_ranges():
    text = "abc\ndef\n"
    assert inline.to_segments(text, [(3, 4)]) == []


def test_utf16_columns_count_astral_characters_twice():
    assert inline.utf16_col("a\U0001F600b", 2) == 3
    assert inline.utf16_col("abc", 2) == 2
