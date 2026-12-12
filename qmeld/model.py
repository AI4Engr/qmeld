"""Headless comparison model wrapping Meld's vendored Differ.

Pane indices follow Meld: 0 = left, 1 = middle (or right in a 2-way
comparison), 2 = right. Chunks are always read through ``Differ.get_chunk``
because merge-cache indices do not map 1:1 onto per-pane chunk lists.
"""
from __future__ import annotations

import re

from qmeld._vendor.meld.matchers import merge
from qmeld._vendor.meld.matchers.diffutil import Differ


_LINE_RE = re.compile(r"[^\r\n]*(?:\r\n|\n|\r)|[^\r\n]+")


def split_lines(text: str, keepends: bool = True) -> list[str]:
    """Split on \\n, \\r\\n and \\r only (matching Qt/Gtk text blocks).

    Unlike ``str.splitlines`` this does not split on \\x0b, \\x0c, \\u2028
    etc., so line numbers always agree with the editor's blocks.
    """
    lines = _LINE_RE.findall(text)
    if not keepends:
        lines = [ln.rstrip("\r\n") for ln in lines]
    return lines


def _drain(iterator) -> None:
    for _ in iterator:
        pass


class ComparisonModel:
    def __init__(self, texts: list[str], auto_merge: bool = False):
        assert 2 <= len(texts) <= 3
        self.texts = list(texts)
        self.differ: Differ = merge.AutoMergeDiffer() if auto_merge else Differ()
        self.differ.auto_merge = auto_merge
        self.differ.unresolved = []
        self.refresh()

    @property
    def num_panes(self) -> int:
        return len(self.texts)

    def refresh(self) -> None:
        """Recompute all diffs from ``self.texts``."""
        self.differ.clear()
        _drain(self.differ.set_sequences_iter([split_lines(t) for t in self.texts]))

    def set_text(self, pane: int, text: str) -> None:
        self.texts[pane] = text
        self.refresh()

    def chunks(self, from_pane: int, to_pane: int | None = None):
        """All changes seen from ``from_pane`` (optionally vs ``to_pane``)."""
        out = []
        for i in range(self.differ.diff_count()):
            c = self.differ.get_chunk(i, from_pane, to_pane)
            if c is not None:
                out.append(c)
        return out

    def pane_chunks(self, pane: int):
        """Chunks to paint in ``pane``, expressed in that pane's line numbers.

        ``start_a/end_a`` of each returned chunk are lines of ``pane``.
        In a 3-way comparison the outer panes are compared with the middle
        one; the middle pane shows all changes.
        """
        if self.num_panes == 2:
            other = 1 - pane
        else:
            other = 1 if pane != 1 else None
        return self.chunks(pane, other)

    def merge_all(self) -> str:
        """3-way auto merge; conflicts keep the base (middle) text."""
        assert self.num_panes == 3
        m = merge.Merger()
        # Merger works on newline-stripped lines and joins with "\n".
        lines = [split_lines(t, keepends=False) for t in self.texts]
        _drain(m.initialize(lines, lines))
        result = None
        for result in m.merge_3_files(mark_conflicts=False):
            pass
        return result
