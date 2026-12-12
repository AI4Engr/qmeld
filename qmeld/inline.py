"""Character-level highlighting inside 'replace' chunks.

Ported from the highlight step of Meld's ``FileDiff.on_diffs_changed``: the
two sides of a replace chunk are compared again at character level and the
parts that differ are highlighted. Everything here is pure Python so it can be
tested without widgets.
"""
from __future__ import annotations

from collections import OrderedDict

from qmeld._vendor.meld.matchers.myers import InlineMyersSequenceMatcher

#: Same limit as Meld: beyond this, highlight the whole chunk rather than run a
#: slow comparison.
INLINE_LIMIT = 20000
#: Equal runs shorter than this inside a change are folded into the highlight.
MIN_EQUAL_RUN = 3
_CACHE_SIZE = 4096

Range = tuple[int, int]
_cache: OrderedDict[tuple[str, str], tuple[list[Range], list[Range]]] = OrderedDict()


def _compute(a: str, b: str) -> tuple[list[Range], list[Range]]:
    if len(a) + len(b) > INLINE_LIMIT:
        return [(0, len(a))], [(0, len(b))]
    ranges_a: list[Range] = []
    ranges_b: list[Range] = []
    for m in InlineMyersSequenceMatcher(None, a, b).get_opcodes():
        if m.tag == "equal":
            # Equal runs at the very start or end are never highlighted, and
            # neither are long ones; short ones inside a change are folded in
            # so that "a1c" vs "a2c" style noise reads as one change.
            at_start = m.start_a == 0 and m.start_b == 0
            at_end = m.end_a == len(a) and m.end_b == len(b)
            too_short = (m.end_a - m.start_a < MIN_EQUAL_RUN) or (
                m.end_b - m.start_b < MIN_EQUAL_RUN
            )
            if at_start or at_end or not too_short:
                continue
        _add(ranges_a, m.start_a, m.end_a)
        _add(ranges_b, m.start_b, m.end_b)
    return ranges_a, ranges_b


def _add(ranges: list[Range], lo: int, hi: int) -> None:
    """Append a range, merging it into the previous one if they touch."""
    if lo == hi:
        return
    if ranges and lo <= ranges[-1][1]:
        ranges[-1] = (ranges[-1][0], max(hi, ranges[-1][1]))
    else:
        ranges.append((lo, hi))


def inline_ranges(a: str, b: str) -> tuple[list[Range], list[Range]]:
    """Character ranges of ``a`` and of ``b`` that differ (cached)."""
    key = (a, b)
    hit = _cache.get(key)
    if hit is not None:
        _cache.move_to_end(key)
        return hit
    swapped = _cache.get((b, a))
    if swapped is not None:
        return swapped[1], swapped[0]
    result = _cache[key] = _compute(a, b)
    if len(_cache) > _CACHE_SIZE:
        _cache.popitem(last=False)
    return result


def clear_cache() -> None:
    _cache.clear()


def to_segments(text: str, ranges: list[Range]) -> list[tuple[int, int, int]]:
    """Turn character ranges of ``text`` into per-line ``(line, col_lo, col_hi)``.

    ``line`` is relative to the first line of ``text``. Line breaks themselves
    are not part of any segment, and empty segments are dropped.
    """
    lines = text.split("\n")
    starts = []
    pos = 0
    for ln in lines:
        starts.append(pos)
        pos += len(ln) + 1
    out = []
    for lo, hi in ranges:
        for k, ln in enumerate(lines):
            seg_lo = max(lo, starts[k])
            seg_hi = min(hi, starts[k] + len(ln))
            if seg_lo < seg_hi:
                out.append((k, seg_lo - starts[k], seg_hi - starts[k]))
            if starts[k] > hi:
                break
    return out


def utf16_col(line: str, col: int) -> int:
    """Qt columns count UTF-16 units; Python's count code points."""
    if line.isascii():
        return col
    return col + sum(1 for ch in line[:col] if ord(ch) > 0xFFFF)


def _union(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for lo, hi in sorted(ranges):
        if out and lo <= out[-1][1]:
            out[-1] = (out[-1][0], max(hi, out[-1][1]))
        else:
            out.append((lo, hi))
    return out


def differing_ranges(texts: list[str | None]) -> list[list[tuple[int, int]]]:
    """Character ranges that differ, per pane. Two panes are compared with each
    other; of three, the outer ones with the middle one (which gets both sets)."""
    out: list[list[tuple[int, int]]] = [[] for _ in texts]
    pairs = [(0, 1)] if len(texts) == 2 else [(0, 1), (2, 1)]
    for a, b in pairs:
        if texts[a] and texts[b] and texts[a] != texts[b]:
            ra, rb = inline_ranges(texts[a], texts[b])
            out[a] += ra
            out[b] += rb
    return [_union(r) for r in out]
