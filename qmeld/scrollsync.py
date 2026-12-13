"""Cross-pane scroll mapping, ported from Meld's FileDiff._sync_vscroll.

Everything here works in (fractional) line units so it can be tested without
widgets. The editors scroll by whole lines, so callers round the result.
"""
from __future__ import annotations

from bisect import bisect_left

# In Meld all influence flows through the middle pane.
SCROLLBAR_INFLUENCE = ((1, 2), (0, 2), (1, 0))


def calc_syncpoint(value: float, lower: float, upper: float, page: float) -> float:
    """Port of meld.misc.calc_syncpoint.

    The sync point is the middle of the screen, scaled back to the top in the
    first half screen of the document and to the bottom in the last.
    """
    half = page / 2
    if not half:
        return 0.0
    first_scale = (value - lower) / half
    syncpoint = 0.5 * min(1, first_scale)
    bottom_val = upper - 1.5 * page
    last_scale = (value - bottom_val) / half
    syncpoint += 0.5 * max(0, last_scale)
    return syncpoint


def map_line(pair_changes, target_line: float, master_len: int, other_len: int) -> float:
    """Map ``target_line`` in the master pane to the corresponding other line.

    ``pair_changes`` iterates chunks with ``start_a/end_a`` in master lines and
    ``start_b/end_b`` in other-pane lines. The target is interpolated linearly
    within the chunk (or the gap between chunks) that contains it.
    """
    mbegin, mend = 0, master_len
    obegin, oend = 0, other_len
    for chunk in pair_changes:
        if chunk.start_a >= target_line:
            mend = chunk.start_a
            oend = chunk.start_b
            break
        elif chunk.end_a >= target_line:
            mbegin, mend = chunk.start_a, chunk.end_a
            obegin, oend = chunk.start_b, chunk.end_b
            break
        else:
            mbegin = chunk.end_a
            obegin = chunk.end_b
    fraction = (target_line - mbegin) / ((mend - mbegin) or 1)
    return obegin + fraction * (oend - obegin)


class LineMapper:
    """``map_line`` for one pair of panes, for any number of lookups.

    The scan in ``map_line`` visits every chunk before the target, which is slow
    to repeat on every step of a scroll through a file with a hundred thousand
    changes; this keeps the chunks and finds the place by bisecting.
    """

    def __init__(self, pair_changes):
        self.chunks = list(pair_changes)
        self._ends = [c.end_a for c in self.chunks]

    def map(self, target_line: float, master_len: int, other_len: int) -> float:
        i = bisect_left(self._ends, target_line)  # the first chunk that has not ended before the target
        mbegin, obegin = 0, 0
        if i > 0:
            prev = self.chunks[i - 1]
            mbegin, obegin = prev.end_a, prev.end_b
        mend, oend = master_len, other_len
        if i < len(self.chunks):
            chunk = self.chunks[i]
            if chunk.start_a >= target_line:
                mend, oend = chunk.start_a, chunk.start_b
            else:
                mbegin, mend = chunk.start_a, chunk.end_a
                obegin, oend = chunk.start_b, chunk.end_b
        fraction = (target_line - mbegin) / ((mend - mbegin) or 1)
        return obegin + fraction * (oend - obegin)
