"""Reading unified diffs (``diff -u``, ``git diff``) and applying them to text.

No dependency on Qt: ``parse`` turns the text of a patch into ``FilePatch``
objects, ``apply`` puts one of them onto the text of a file and says which
hunks fitted. Text is the way ``fileio`` hands it out: lines end in ``\\n``.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class PatchError(ValueError):
    """The text is not a patch we can read."""


@dataclass
class Hunk:
    old_start: int
    old_len: int
    new_start: int
    new_len: int
    #: ``(tag, text, no_eol)`` with tag one of " ", "-", "+"; ``no_eol`` when the
    #: line had no newline at the end of the file (the ``\ No newline`` marker).
    lines: list[tuple[str, str, bool]] = field(default_factory=list)

    @property
    def old_lines(self) -> list[str]:
        return [t for tag, t, _ in self.lines if tag != "+"]

    @property
    def new_lines(self) -> list[str]:
        return [t for tag, t, _ in self.lines if tag != "-"]

    @property
    def added(self) -> int:
        return sum(1 for tag, _t, _e in self.lines if tag == "+")

    @property
    def removed(self) -> int:
        return sum(1 for tag, _t, _e in self.lines if tag == "-")


@dataclass
class FilePatch:
    old_path: str | None = None  # None: the file is new
    new_path: str | None = None  # None: the file is deleted
    hunks: list[Hunk] = field(default_factory=list)
    binary: bool = False
    #: ``a/`` and ``b/`` prefixes were seen (a git patch): ``-p1`` is the likely strip.
    git: bool = False

    @property
    def is_new(self) -> bool:
        return self.old_path is None

    @property
    def is_delete(self) -> bool:
        return self.new_path is None

    @property
    def added(self) -> int:
        return sum(h.added for h in self.hunks)

    @property
    def removed(self) -> int:
        return sum(h.removed for h in self.hunks)

    @property
    def display_name(self) -> str:
        return self.new_path or self.old_path or "?"


def _unquote(path: str) -> str:
    path = path.strip()
    if path.startswith('"') and path.endswith('"') and len(path) >= 2:
        try:
            return bytes(path[1:-1], "latin-1").decode("unicode_escape").encode("latin-1").decode("utf-8")
        except (UnicodeError, ValueError):
            return path[1:-1]
    return path


def _header_path(rest: str) -> str | None:
    """The path of a ``---`` / ``+++`` line, without the timestamp after a tab."""
    rest = rest.split("\t", 1)[0].rstrip()
    path = _unquote(rest)
    return None if path in ("/dev/null", "") else path


def parse(text: str) -> list[FilePatch]:
    """The files a patch changes. Raises ``PatchError`` when there is no hunk."""
    lines = text.replace("\r\n", "\n").split("\n")
    patches: list[FilePatch] = []
    cur: FilePatch | None = None
    git_new = git_delete = False
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if line.startswith("diff --git "):
            cur = FilePatch(git=True)
            patches.append(cur)
            git_new = git_delete = False
            m = re.match(r'diff --git (?:"?a/(.*?)"?) (?:"?b/(.*?)"?)$', line)
            if m:
                cur.old_path, cur.new_path = "a/" + m.group(1), "b/" + m.group(2)
        elif line.startswith("new file mode") and cur is not None:
            git_new = True
        elif line.startswith("deleted file mode") and cur is not None:
            git_delete = True
        elif (line.startswith("Binary files ") or line.startswith("GIT binary patch")) and cur is not None:
            cur.binary = True
        elif line.startswith("rename from ") and cur is not None:
            cur.old_path = "a/" + line[len("rename from "):]
        elif line.startswith("rename to ") and cur is not None:
            cur.new_path = "b/" + line[len("rename to "):]
        elif (
            line.startswith("*** ") and i + 2 < n and lines[i + 1].startswith("--- ")
            and lines[i + 2].startswith("***************")
        ):
            cur = FilePatch(old_path=_header_path(line[4:]), new_path=_header_path(lines[i + 1][4:]))
            patches.append(cur)
            git_new = git_delete = False
            i = _context_hunks(lines, i + 2, cur)
            continue
        elif line.startswith("--- ") and i + 1 < n and lines[i + 1].startswith("+++ "):
            old, new = _header_path(line[4:]), _header_path(lines[i + 1][4:])
            if cur is None or cur.hunks or (cur.old_path is None and cur.new_path is None and not cur.git):
                cur = FilePatch()
                patches.append(cur)
                git_new = git_delete = False
            cur.old_path, cur.new_path = old, new
            if git_new:
                cur.old_path = None
            if git_delete:
                cur.new_path = None
            i += 2
            continue
        elif (m := HUNK_RE.match(line)) and cur is not None:
            hunk = Hunk(
                int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1),
                int(m.group(3)), int(m.group(4) if m.group(4) is not None else 1),
            )
            i += 1
            old_left, new_left = hunk.old_len, hunk.new_len
            while i < n and (old_left > 0 or new_left > 0 or lines[i].startswith("\\")):
                body = lines[i]
                if body.startswith("\\"):
                    if hunk.lines:
                        tag, t, _ = hunk.lines[-1]
                        hunk.lines[-1] = (tag, t, True)
                    i += 1
                    continue
                tag = body[:1] if body else " "
                if tag not in (" ", "-", "+"):
                    break
                text_ = body[1:]
                hunk.lines.append((tag, text_, False))
                if tag in (" ", "-"):
                    old_left -= 1
                if tag in (" ", "+"):
                    new_left -= 1
                i += 1
            cur.hunks.append(hunk)
            continue
        i += 1
    patches = [p for p in patches if p.hunks or p.binary or (p.git and (p.is_new or p.is_delete or p.old_path != p.new_path))]
    if not patches:
        raise PatchError("There is no unified or context diff in this file.")
    return patches


CONTEXT_RANGE_RE = re.compile(r"^(?:\*\*\*|---) (\d+)(?:,(\d+))? (?:\*\*\*\*|----)\s*$")


def _range(match) -> tuple[int, int]:
    """``(start, length)`` of a ``*** 3,5 ****`` range (one number: one line)."""
    first = int(match.group(1))
    if match.group(2) is None:
        return first, 1 if first else 0
    return first, int(match.group(2)) - first + 1


def _body(lines: list[str], i: int, tags: str) -> tuple[list[tuple[str, str]], int]:
    """Lines of one half of a context hunk: a tag character, a space, the text."""
    out = []
    while i < len(lines) and lines[i] and lines[i][0] in tags and (len(lines[i]) == 1 or lines[i][1] == " "):
        out.append((lines[i][:1], lines[i][2:]))
        i += 1
    return out, i


def _context_hunks(lines: list[str], i: int, fp: FilePatch) -> int:
    """Read the hunks of a context diff (``diff -c``) that start at the
    ``***************`` line ``i``, as the same ``Hunk`` objects unified diffs give.
    Returns the index of the first line after them."""
    n = len(lines)
    while i < n and lines[i].startswith("***************"):
        i += 1
        if i >= n or not (m := CONTEXT_RANGE_RE.match(lines[i])) or not lines[i].startswith("***"):
            break
        old_start, old_len = _range(m)
        i += 1
        old, i = _body(lines, i, " -!")
        if i >= n or not (m := CONTEXT_RANGE_RE.match(lines[i])):
            break
        new_start, new_len = _range(m)
        i += 1
        new, i = _body(lines, i, " +!")
        # A half with no changes is left out of the file: its context is the other half's
        if not any(t in "-!" for t, _x in old):
            old = [(" ", x) for t, x in new if t == " "]
        if not any(t in "+!" for t, _x in new):
            new = [(" ", x) for t, x in old if t == " "]
        hunk = Hunk(old_start, old_len, new_start, new_len)
        a = b = 0
        while a < len(old) or b < len(new):
            while a < len(old) and old[a][0] in "-!":
                hunk.lines.append(("-", old[a][1], False))
                a += 1
            while b < len(new) and new[b][0] in "+!":
                hunk.lines.append(("+", new[b][1], False))
                b += 1
            if a < len(old) and b < len(new):
                hunk.lines.append((" ", old[a][1], False))
                a += 1
                b += 1
        fp.hunks.append(hunk)
    return i


def reversed_file(fp: FilePatch) -> FilePatch:
    """The patch that undoes ``fp``: sides swapped, added lines removed and back."""
    flip = {" ": " ", "+": "-", "-": "+"}
    hunks = [
        Hunk(h.new_start, h.new_len, h.old_start, h.old_len, [(flip[t], x, e) for t, x, e in h.lines])
        for h in fp.hunks
    ]
    return FilePatch(fp.new_path, fp.old_path, hunks, fp.binary, fp.git)


def format_hunks(fp: FilePatch, indices: list[int]) -> str:
    """The given hunks of ``fp`` written as a unified diff (the content of a
    ``.rej`` file)."""
    out = [f"--- {fp.old_path or '/dev/null'}\n+++ {fp.new_path or '/dev/null'}\n"]
    for k in indices:
        h = fp.hunks[k]
        out.append(f"@@ -{h.old_start},{h.old_len} +{h.new_start},{h.new_len} @@\n")
        for tag, text, no_eol in h.lines:
            out.append(f"{tag}{text}\n")
            if no_eol:
                out.append("\\ No newline at end of file\n")
    return "".join(out)


def strip_path(path: str, strip: int) -> str:
    parts = path.replace("\\", "/").split("/")
    return "/".join(parts[strip:]) if len(parts) > strip else parts[-1]


def targets(fp: FilePatch, base: str, strip: int) -> tuple[str | None, str | None]:
    """``(read from, write to)`` paths of a file patch below ``base``."""
    old = os.path.join(base, strip_path(fp.old_path, strip)) if fp.old_path else None
    new = os.path.join(base, strip_path(fp.new_path, strip)) if fp.new_path else None
    return old, new


def guess_strip(patches: list[FilePatch], base: str) -> int:
    """How many leading path parts to drop so that the files are found below
    ``base``: the count under which most of the files that must exist do (the
    smallest on a tie; ``-p1`` for a git patch when none is found)."""
    needed = [p for p in patches if p.old_path]
    scores = [
        sum(1 for p in needed if os.path.isfile(os.path.join(base, strip_path(p.old_path, strip))))
        for strip in range(5)
    ]
    if not needed or max(scores) == 0:
        return 1 if any(p.git for p in patches) else 0
    return scores.index(max(scores))


@dataclass
class ApplyResult:
    text: str
    #: For each hunk: how far from where the patch said it should go it fitted
    #: (0 = exactly there), or None when it did not fit and was left out.
    offsets: list[int | None]
    #: Whitespace at line ends differed in these hunks (they were still applied).
    loose: list[int] = field(default_factory=list)

    @property
    def failed(self) -> list[int]:
        return [i for i, o in enumerate(self.offsets) if o is None]

    @property
    def clean(self) -> bool:
        return not self.failed


def _split(text: str) -> tuple[list[str], bool]:
    lines = text.split("\n")
    ends = lines[-1] == ""
    if ends:
        lines.pop()
    return lines, ends


def _find(lines: list[str], old: list[str], want: int, low: int, loose: bool) -> int | None:
    """Where ``old`` occurs in ``lines`` nearest to ``want``, not before ``low``."""
    n = len(old)
    key = (lambda s: s.rstrip()) if loose else (lambda s: s)
    target = [key(s) for s in old]
    top = len(lines) - n
    for delta in range(0, len(lines) + 1):
        for pos in ((want,) if delta == 0 else (want - delta, want + delta)):
            if low <= pos <= top and [key(s) for s in lines[pos:pos + n]] == target:
                return pos
        if want - delta < low and want + delta > top:
            break
    return None


def apply(text: str, fp: FilePatch, reverse: bool = False) -> ApplyResult:
    """The text with the hunks of ``fp`` applied (or taken out, with ``reverse``).
    Hunks that do not fit are left out and reported in ``offsets``."""
    lines, ends = _split(text) if text else ([], True)
    out: list[str] = []
    cursor = 0  # lines before this are already copied
    offsets: list[int | None] = []
    loose: list[int] = []
    final_newline = ends
    for index, hunk in enumerate(fp.hunks):
        if reverse:
            old = [t for tag, t, _ in hunk.lines if tag != "-"]
            new = [t for tag, t, _ in hunk.lines if tag != "+"]
            start = hunk.new_start
        else:
            old, new, start = hunk.old_lines, hunk.new_lines, hunk.old_start
        want = start if not old else start - 1
        want = max(want, 0)
        pos = _find(lines, old, want, cursor, loose=False)
        was_loose = False
        if pos is None:
            pos = _find(lines, old, want, cursor, loose=True)
            was_loose = pos is not None
        if pos is None:
            offsets.append(None)
            continue
        offsets.append(pos - want)
        if was_loose:
            loose.append(index)
        out.extend(lines[cursor:pos])
        out.extend(new)
        cursor = pos + len(old)
        if cursor >= len(lines):  # the hunk reaches the end of the file
            side = [(tag, e) for tag, _t, e in hunk.lines if tag != ("+" if reverse else "-")]
            if side:
                final_newline = not side[-1][1]
    out.extend(lines[cursor:])
    result = "\n".join(out)
    if out and final_newline:
        result += "\n"
    return ApplyResult(result, offsets, loose)


def already_applied(text: str, fp: FilePatch) -> bool:
    """Whether the patch is already in the text (taking it out fits every hunk)."""
    return bool(fp.hunks) and apply(text, fp, reverse=True).clean


# -- making a patch ---------------------------------------------------------------


def _lines(text: str) -> list[str]:
    """Lines with their newline; only ``\\n`` ends a line (``splitlines`` also
    splits at form feeds and other characters a file may hold)."""
    parts = text.split("\n")
    out = [p + "\n" for p in parts[:-1]]
    if parts[-1]:
        out.append(parts[-1])
    return out


def unified(
    old: str, new: str, old_name: str | None, new_name: str | None, context: int = 3, git: bool = False,
    style: str = "unified",
) -> str:
    """A unified diff of two texts. ``old_name`` / ``new_name`` are the paths written
    in the headers (None: the file does not exist on that side). With ``git`` a
    ``diff --git`` line leads, so ``git apply`` takes it as well as ``patch``.
    ``style="context"`` writes the older ``diff -c`` form instead (no git header).
    Returns "" when there is nothing to say."""
    import difflib

    if old == new and old_name == new_name:
        return ""
    head = ""
    context_style = style == "context"
    git = git and not context_style
    if git:
        head = f"diff --git a/{new_name or old_name} b/{new_name or old_name}\n"
        if old_name is None:
            head += "new file mode 100644\n"
        elif new_name is None:
            head += "deleted file mode 100644\n"
    src = "/dev/null" if old_name is None else f"a/{old_name}"
    dst = "/dev/null" if new_name is None else f"b/{new_name}"
    body = []
    make = difflib.context_diff if context_style else difflib.unified_diff
    for line in make(_lines(old), _lines(new), src, dst, n=context):
        if line.endswith("\n"):
            body.append(line)
        else:  # the last line of a file without a newline
            body.append(line + "\n\\ No newline at end of file\n")
    if not body:
        return head if git and (old_name is None or new_name is None) else ""
    return head + "".join(body)


def folder_patch(comparison, context: int = 3, style: str = "unified") -> tuple[str, list[str]]:
    """A patch that turns the first folder of a finished two-folder comparison into
    the second, and the names of files left out (binary, unreadable)."""
    from qmeld.dirtree import Node, State
    from qmeld.fileio import load_file, looks_binary

    if comparison.num_panes != 2:
        raise ValueError("A patch needs exactly two folders.")
    parts: list[str] = []
    skipped: list[str] = []
    for node in comparison.rows():
        if node.kind != Node.ITEM or node.is_dir:
            continue
        left, right = node.entries
        rel = node.relative_path()
        both = left.exists and right.exists
        if both and node.state != State.MODIFIED:
            continue
        texts: list[str] = []
        try:
            for entry in (left, right):
                text = ""
                if entry.exists:
                    if looks_binary(entry.path):
                        raise ValueError("binary")
                    text, info = load_file(entry.path)
                    if info.eol != "\n":
                        text = text.replace("\n", info.eol)
                texts.append(text)
        except (OSError, ValueError):
            skipped.append(rel)
            continue
        old_text, new_text = texts
        old_name = rel if left.exists else None
        new_name = rel if right.exists else None
        piece = unified(old_text, new_text, old_name, new_name, context, git=True, style=style)
        if piece:
            parts.append(piece)
    return "".join(parts), skipped
