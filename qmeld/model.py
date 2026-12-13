"""Headless comparison model wrapping Meld's vendored Differ.

Pane indices follow Meld: 0 = left, 1 = middle (or right in a 2-way
comparison), 2 = right. Chunks are always read through ``Differ.get_chunk``
because merge-cache indices do not map 1:1 onto per-pane chunk lists.

The model keeps each pane as a list of lines (no terminators, one entry per
editor block) and feeds edits to ``Differ.change_sequence`` incrementally,
exactly like Meld's FileDiff does.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from qmeld._vendor.meld.matchers import merge
from qmeld._vendor.meld.matchers.diffutil import Differ

# Above this many touched lines an incremental update is not worth it.
FULL_REFRESH_THRESHOLD = 2000


def split_lines(text: str, keepends: bool = False) -> list[str]:
    """Split ``text`` into lines the way a Gtk/Qt text buffer sees them.

    Text must already use LF line endings. The tail after the final newline
    counts as its own (possibly empty) line, so the result always has exactly
    as many lines as the editor has blocks, and a missing trailing newline
    shows up as a difference, as it does in Meld.
    """
    lines = text.split("\n")
    if keepends:
        lines = [ln + "\n" for ln in lines[:-1]] + lines[-1:]
    return lines


def _drain(iterator) -> None:
    for _ in iterator:
        pass


SPACE_MODES = ("none", "trailing", "change", "all")
_RUNS = re.compile(r"\s+")


@dataclass(frozen=True)
class CompareOptions:
    """What the comparison treats as equal (the lines shown are never changed).

    ``space``: ``none`` compares as is, ``trailing`` ignores white space at
    the end of a line, ``change`` also treats any run of white space as one
    space and ignores it at both ends, ``all`` ignores white space entirely.
    """

    space: str = "none"
    ignore_case: bool = False
    ignore_blank_lines: bool = False

    def __post_init__(self):
        if self.space not in SPACE_MODES:
            raise ValueError(f"unknown white space mode {self.space!r}")

    @property
    def active(self) -> bool:
        return self.space != "none" or self.ignore_case or self.ignore_blank_lines

    def key(self, line: str) -> str:
        """What stands in for ``line`` when lines are compared."""
        if self.space == "trailing":
            line = line.rstrip()
        elif self.space == "change":
            line = _RUNS.sub(" ", line).strip()
        elif self.space == "all":
            line = _RUNS.sub("", line)
        return line.casefold() if self.ignore_case else line

    def summary(self) -> str:
        parts = []
        if self.space != "none":
            parts.append({"trailing": "trailing space", "change": "space changes", "all": "all space"}[self.space])
        if self.ignore_case:
            parts.append("case")
        if self.ignore_blank_lines:
            parts.append("blank lines")
        return "ignoring " + ", ".join(parts) if parts else ""


def compute_differ(
    lines: list[list[str]], auto_merge: bool = False, ignore_blank_lines: bool = False
) -> Differ:
    """Build a fully computed Differ from per-pane line lists."""
    # Like Meld's view, the AutoMergeDiffer only tracks unresolved lines here;
    # the resolving itself is done by the Merger (see auto_merge_middle).
    differ: Differ = merge.AutoMergeDiffer() if auto_merge else Differ()
    differ.auto_merge = False
    differ.unresolved = []
    differ.ignore_blanks = ignore_blank_lines
    _drain(differ.set_sequences_iter(lines))
    return differ


class ComparisonModel:
    def __init__(
        self,
        texts: list[str] | None = None,
        auto_merge: bool = False,
        options: CompareOptions | None = None,
        lines: list[list[str]] | None = None,
    ):
        """``lines`` (already split, see ``split_lines``) can be given instead of ``texts``."""
        assert lines is not None or texts is not None
        assert 2 <= len(texts if lines is None else lines) <= 3
        self.auto_merge = auto_merge
        self.options = options or CompareOptions()
        #: The lines as they are in the editors; ``keys`` are what gets compared.
        self.lines: list[list[str]] = lines if lines is not None else [split_lines(t) for t in texts]
        self.keys: list[list[str]] = self._make_keys()
        self.differ: Differ = compute_differ(
            self.keys, auto_merge, self.options.ignore_blank_lines
        )

    def _make_keys(self) -> list[list[str]]:
        key = self.options.key
        return [[key(line) for line in lines] for lines in self.lines]

    def set_options(self, options: CompareOptions) -> None:
        """Compare with different rules (recomputes everything)."""
        self.options = options
        self.refresh()

    @property
    def num_panes(self) -> int:
        return len(self.lines)

    @property
    def texts(self) -> list[str]:
        return ["\n".join(ln) for ln in self.lines]

    # -- updating -----------------------------------------------------------

    def refresh(self) -> None:
        """Recompute all diffs from scratch."""
        self.keys = self._make_keys()
        self.differ = compute_differ(self.keys, self.auto_merge, self.options.ignore_blank_lines)

    def set_text(self, pane: int, text: str) -> None:
        self.lines[pane] = split_lines(text)
        self.refresh()

    def apply_edit(
        self, pane: int, first: int, old_count: int, new_lines: list[str]
    ) -> None:
        """Replace ``old_count`` lines starting at ``first`` with ``new_lines``.

        Mirrors how Meld feeds buffer edits to the differ: an edit is a
        deletion of ``old_count - 1`` line breaks followed by an insertion of
        ``len(new_lines) - 1`` line breaks, each reported with its own
        ``change_sequence`` call so only the chunks around the edit are
        re-matched.
        """
        lines = self.lines[pane]
        keys = self.keys[pane]
        key = self.options.key
        assert old_count >= 1 and new_lines
        assert first + old_count <= len(lines)
        new_keys = [key(line) for line in new_lines]
        if old_count + len(new_lines) > FULL_REFRESH_THRESHOLD:
            lines[first : first + old_count] = new_lines
            self.refresh()
            return

        removed = old_count - 1
        added = len(new_lines) - 1
        if removed == 0 and added == 0:
            lines[first] = new_lines[0]
            keys[first] = new_keys[0]
            self.differ.change_sequence(pane, first, 0, self.keys)
            return
        # Collapse the old region into one line first, then expand it.
        lines[first : first + old_count] = [new_lines[0]]
        keys[first : first + old_count] = [new_keys[0]]
        if removed:
            self.differ.change_sequence(pane, first, -removed, self.keys)
        lines[first : first + 1] = new_lines
        keys[first : first + 1] = new_keys
        if added:
            self.differ.change_sequence(pane, first, added, self.keys)

    # -- querying -----------------------------------------------------------

    def chunks(self, from_pane: int, to_pane: int | None = None):
        """All changes seen from ``from_pane`` (optionally vs ``to_pane``)."""
        out = []
        for i in range(self.differ.diff_count()):
            c = self.differ.get_chunk(i, from_pane, to_pane)
            if c is not None:
                out.append(c)
        return out

    def _other(self, pane: int) -> int | None:
        """The pane ``pane`` is painted against: its neighbour, or for the
        middle pane of a 3-way comparison, everything."""
        if self.num_panes == 2:
            return 1 - pane
        return 1 if pane != 1 else None

    def pane_chunks(self, pane: int):
        """Chunks to paint in ``pane``, expressed in that pane's line numbers.

        ``start_a/end_a`` of each returned chunk are lines of ``pane``.
        In a 3-way comparison the outer panes are compared with the middle
        one; the middle pane shows all changes.
        """
        return self.chunks(pane, self._other(pane))

    def pane_chunks_indexed(self, pane: int):
        """``(index, chunk)`` for the changes painted in ``pane``; the index is
        the change's number, as ``go_to_chunk`` and ``differ.conflicts`` use it."""
        other = self._other(pane)
        out = []
        for i in range(self.differ.diff_count()):
            c = self.differ.get_chunk(i, pane, other)
            if c is not None:
                out.append((i, c))
        return out

    def pane_chunk(self, index: int | None, pane: int):
        """Change ``index`` as painted in ``pane`` (None if absent there)."""
        if index is None or not 0 <= index < self.differ.diff_count():
            return None
        return self.differ.get_chunk(index, pane, self._other(pane))

    def locate(self, pane: int, line: int):
        """``(current, previous, next)`` chunk indices around ``line``."""
        return self.differ.locate_chunk(pane, line)

    def chunk_start(self, index: int, pane: int) -> int | None:
        """First line of change ``index`` as seen in ``pane``, if present."""
        chunk = self.pane_chunk(index, pane)
        return None if chunk is None else chunk.start_a

    # -- merging ------------------------------------------------------------

    def _merger(self) -> merge.Merger:
        # Like Meld, reuse the live differ so the result matches what the
        # chunk colours show. Merger works on newline-stripped lines.
        m = merge.Merger()
        m.differ = self.differ
        m.texts = self.lines
        return m

    def auto_merge_middle(self) -> None:
        """Put the 3-way merge into the middle pane, marking conflicts "(??)".

        Meld's ``--auto-merge``: non-conflicting changes from both sides are
        applied, and each line where they conflict is prefixed with ``(??)``.
        The differ is then recomputed from the merged text.
        """
        assert self.num_panes == 3 and self.auto_merge
        # A Merger of its own, whose differ also resolves complex conflicts
        # (auto_merge=True), as in Meld's FileDiff._merge_files.
        merger = merge.Merger()
        _drain(merger.initialize(self.keys, self.lines))
        text = None
        for text in merger.merge_3_files(True):
            pass
        unresolved = list(merger.unresolved)
        self.set_text(1, text)
        self.differ.unresolved = unresolved

    def merge_all(self) -> str:
        """3-way merge into the middle pane; conflicts keep the base text."""
        assert self.num_panes == 3
        result = None
        for result in self._merger().merge_3_files(False):
            pass
        return result

    def merge_pair(self, src: int, dst: int) -> str:
        """New text for ``dst`` with every non-conflicting change from ``src``."""
        result = None
        for result in self._merger().merge_2_files(src, dst):
            pass
        return result
