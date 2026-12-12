"""HTML reports of a comparison: one self-contained file that opens in any browser.

The styles are inline and nothing is loaded from elsewhere; there are no
scripts. Every piece of text that came from a file or a file name is escaped.
Pure Python (no widgets), so it also runs from the command line.
"""
from __future__ import annotations

import os
import time
from html import escape

from qmeld.inline import differing_ranges, to_segments
from qmeld.model import CompareOptions, ComparisonModel

#: Lines kept around a change when only the differences are shown.
CONTEXT = 3

# A light palette that also prints (Meld's light colours).
_CSS = """
body { font-family: system-ui, sans-serif; margin: 16px; color: #222; background: #fff; }
h1 { font-size: 18px; margin: 0 0 4px 0; }
.meta { color: #555; margin: 0 0 12px 0; font-size: 13px; }
table.diff { border-collapse: collapse; width: 100%; table-layout: fixed;
  font-family: ui-monospace, Consolas, monospace; font-size: 13px; }
table.diff th { text-align: left; font-weight: 600; background: #eee; border: 1px solid #ccc;
  padding: 3px 6px; overflow-wrap: anywhere; }
table.diff td { vertical-align: top; padding: 0 6px; border-left: 1px solid #ddd;
  white-space: pre-wrap; overflow-wrap: anywhere; }
td.n { width: 3.5em; text-align: right; color: #888; background: #f6f6f6; user-select: none; }
td.insert, td.delete { background: #d0ffa3; }
td.replace { background: #bdddff; }
td.conflict { background: #ffa5a3; }
td.gap { background: #f2f2f2; }
mark { background: #8ac2ff; color: inherit; }
td.conflict mark { background: #ff7f7c; }
tr.skip td { background: #fafafa; color: #777; text-align: center; font-style: italic;
  border-top: 1px dashed #ccc; border-bottom: 1px dashed #ccc; }
table.files { border-collapse: collapse; width: 100%; font-size: 13px; }
table.files th, table.files td { border: 1px solid #ccc; padding: 3px 8px; text-align: left; }
table.files th { background: #eee; }
table.files td.num { text-align: right; white-space: nowrap; }
tr.modified td.status { background: #bdddff; }
tr.only td.status { background: #d0ffa3; }
tr.error td.status { background: #ffa5a3; }
tr.same td { color: #666; }
@media print { body { margin: 0; } }
"""


def _page(title: str, body: str) -> str:
    return (
        "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        f"<title>{escape(title)}</title>\n<style>{_CSS}</style>\n</head>\n<body>\n{body}\n</body>\n</html>\n"
    )


# -- file comparison -----------------------------------------------------------


def _blocks(model: ComparisonModel):
    """The comparison as aligned blocks: ``("same", spans)`` for a run of lines that
    are equal in every pane (``spans[pane]`` is its ``(start, end)``), and
    ``("change", index, ranges, tags)`` for a change, where ``ranges[pane]`` are the
    lines it covers in each pane and ``tags[pane]`` the colour class or None.

    A change covers the same stretch of the middle pane in every pane: where a
    side did not change, or changed less than the other side, its lines there
    are the middle's, so the three columns stay level."""
    differ = model.differ
    n = model.num_panes
    pos = [0] * n
    out = []
    for index in range(differ.diff_count()):
        sides = {p: differ.get_chunk(index, p, 1) for p in range(n) if p != 1}
        present = [c for c in sides.values() if c is not None]
        if not present:
            continue
        ms = min(c.start_b for c in present)
        me = max(c.end_b for c in present)
        lead = ms - pos[1]
        if lead > 0:
            out.append(("same", [(pos[p], pos[p] + lead) for p in range(n)]))
            for p in range(n):
                pos[p] += lead
        conflict = index in differ.conflicts
        ranges, tags = [], []
        for p in range(n):
            if p == 1:
                ranges.append((ms, me))
                chunk = model.pane_chunk(index, 1)
                tag = chunk.tag if chunk is not None else "replace"
                tags.append("conflict" if conflict else ("insert" if tag == "delete" else tag))
                continue
            c = sides[p]
            start = pos[p]
            if c is None:
                ranges.append((start, start + me - ms))
                tags.append(None)
            else:
                ranges.append((start, c.end_a + (me - c.end_b)))
                tags.append("conflict" if conflict else ("insert" if c.tag == "delete" else c.tag))
        out.append(("change", index, ranges, tags))
        for p in range(n):
            pos[p] = ranges[p][1]
    ends = [len(model.lines[p]) for p in range(n)]
    # the empty "line" after a final newline is not a line of text worth a row
    if all(pos[p] < ends[p] and model.lines[p][-1] == "" for p in range(n)):
        ends = [e - 1 for e in ends]
    if any(pos[p] < ends[p] for p in range(n)):
        out.append(("same", [(pos[p], ends[p]) for p in range(n)]))
    return out


def _mark(line: str, spans: list[tuple[int, int]]) -> str:
    if not spans:
        return escape(line)
    out, at = [], 0
    for lo, hi in sorted(spans):
        out.append(escape(line[at:lo]))
        out.append(f"<mark>{escape(line[lo:hi])}</mark>")
        at = hi
    out.append(escape(line[at:]))
    return "".join(out)


def _inline_by_line(model: ComparisonModel, ranges) -> list[dict[int, list]]:
    """Per pane, ``{line: [(col_lo, col_hi)]}`` of the characters that differ."""
    n = model.num_panes
    texts = []
    for p in range(n):
        lo, hi = ranges[p]
        texts.append("\n".join(model.lines[p][lo:hi]) if hi > lo else None)
    out: list[dict[int, list]] = [{} for _ in range(n)]
    if sum(t is not None for t in texts) < 2:
        return out
    for p, spans in enumerate(differing_ranges(texts)):
        for k, lo, hi in to_segments(texts[p] or "", spans):
            out[p].setdefault(ranges[p][0] + k, []).append((lo, hi))
    return out


def file_report(
    texts: list[str],
    names: list[str],
    *,
    options: CompareOptions | None = None,
    only_differences: bool = False,
    context: int = CONTEXT,
    roles: list[str] | None = None,
) -> str:
    """HTML for a two- or three-way comparison of ``texts`` (LF line endings).

    ``names`` are what to show above each column; ``roles`` (Local, Result,
    Remote) go in front of them for a merge.
    """
    model = ComparisonModel(texts, options=options)
    n = model.num_panes
    blocks = _blocks(model)
    changes = [b for b in blocks if b[0] == "change"]
    conflicts = sum(1 for b in changes if "conflict" in b[3])
    head = "".join(
        "<th colspan=\"2\">{}</th>".format(
            escape(f"{roles[p]}: {names[p]}" if roles else names[p])
        )
        for p in range(n)
    )
    rows: list[str] = []

    def line_cells(p: int, line: int | None, tag: str | None, marks: dict) -> str:
        if line is None:
            return "<td class=\"n gap\"></td><td class=\"gap\"></td>"
        cls = f" class=\"{tag}\"" if tag else ""
        return (
            f"<td class=\"n\">{line + 1}</td>"
            f"<td{cls}>{_mark(model.lines[p][line], marks.get(line, []))}</td>"
        )

    def same_rows(span, first: bool, last: bool) -> None:
        length = span[0][1] - span[0][0]
        if only_differences:
            keep_head = 0 if first else context
            keep_tail = 0 if last else context
            if length > keep_head + keep_tail + 1:
                hidden = length - keep_head - keep_tail
                for k in range(keep_head):
                    rows.append(_same_row(span, k))
                rows.append(
                    f"<tr class=\"skip\"><td colspan=\"{2 * n}\">⋯ {hidden} identical "
                    f"line{'s' if hidden != 1 else ''} ⋯</td></tr>"
                )
                for k in range(length - keep_tail, length):
                    rows.append(_same_row(span, k))
                return
        for k in range(length):
            rows.append(_same_row(span, k))

    def _same_row(span, k: int) -> str:
        cells = "".join(line_cells(p, span[p][0] + k, None, {}) for p in range(n))
        return f"<tr>{cells}</tr>"

    for at, block in enumerate(blocks):
        if block[0] == "same":
            same_rows(block[1], at == 0, at == len(blocks) - 1)
            continue
        _, _index, ranges, tags = block
        marks = _inline_by_line(model, ranges) if "replace" in tags or "conflict" in tags else [{}] * n
        height = max(hi - lo for lo, hi in ranges) or 1
        for k in range(height):
            cells = []
            for p in range(n):
                lo, hi = ranges[p]
                line = lo + k if lo + k < hi else None
                cells.append(line_cells(p, line, tags[p] if line is not None else None, marks[p]))
            rows.append(f"<tr>{''.join(cells)}</tr>")
    count = len(changes)
    summary = "Identical" if not count else f"{count} change{'s' if count != 1 else ''}"
    if conflicts:
        summary += f", {conflicts} conflict{'s' if conflicts != 1 else ''}"
    if only_differences and count:
        summary += f" (only the differences, with {context} lines around them)"
    notes = [summary]
    if model.options.active:
        notes.append(model.options.summary())
    title = "qmeld: " + " ⟷ ".join(os.path.basename(x) or x for x in names)
    body = (
        f"<h1>{escape(title)}</h1>\n<p class=\"meta\">{escape(' · '.join(notes))}</p>\n"
        f"<table class=\"diff\">\n<tr>{head}</tr>\n" + "\n".join(rows) + "\n</table>"
    )
    return _page(title, body)


# -- folder comparison -----------------------------------------------------------


def _size(n: int) -> str:
    if n < 0:
        return ""
    if n < 1024:
        return f"{n:,} B"
    size = float(n)
    for unit in ("KB", "MB", "GB"):
        size /= 1024
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}"
    return f"{n:,} B"


def _when(mtime: float) -> str:
    if mtime <= 0 or mtime < -1e9:
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime))
    except (OverflowError, OSError, ValueError):
        return ""


def folder_rows(comparison):
    """``(node, status text, css class)`` for every file or folder row."""
    from qmeld.dirtree import Node, State

    names = {2: ("left", "right"), 3: ("left", "middle", "right")}[comparison.num_panes]
    for node in comparison.rows():
        if node.kind == Node.ERROR:
            yield node, f"Error: {node.message}", "error"
            continue
        if node.kind != Node.ITEM:
            continue
        present = [e.exists for e in node.entries]
        if sum(present) == 1:
            yield node, f"Only in {names[present.index(True)]}", "only"
        elif node.state == State.MODIFIED:
            yield node, "Modified", "modified"
        elif node.state == State.ERROR:
            yield node, "Error", "error"
        else:
            yield node, "Identical", "same"


def folder_report(comparison, *, only_differences: bool = False) -> str:
    """HTML table of a finished folder comparison, as the window shows it (the
    filters that were on are what limited the rows; they are listed on top)."""
    n = comparison.num_panes
    opts = comparison.options
    rows = [r for r in folder_rows(comparison) if not (only_differences and r[2] == "same")]
    files = [r for r in rows if not r[0].is_dir]
    counts = {
        "modified": sum(1 for r in files if r[2] == "modified"),
        "only": sum(1 for r in files if r[2] == "only"),
        "error": sum(1 for r in files if r[2] == "error"),
    }
    summary = [f"{len(files)} file{'s' if len(files) != 1 else ''}"]
    if counts["modified"]:
        summary.append(f"{counts['modified']} modified")
    if counts["only"]:
        summary.append(f"{counts['only']} in one folder only")
    if counts["error"]:
        summary.append(f"{counts['error']} with errors")
    if only_differences:
        summary.append("identical files left out")
    filters = [f.label for f in opts.name_filters if f.active] + [
        f.label for f in opts.text_filters if f.active and opts.apply_text_filters
    ]
    flags = [
        text
        for on, text in (
            (opts.ignore_case, "file name case ignored"),
            (opts.ignore_symlinks, "symbolic links ignored"),
            (opts.shallow_comparison, "compared by size and time only"),
            (opts.ignore_blank_lines, "blank lines ignored"),
        )
        if on
    ]
    head = "".join(f"<th colspan=\"2\">{escape(r)}</th>" for r in comparison.roots)
    lines = [f"<tr><th rowspan=\"2\">Name</th><th rowspan=\"2\">Status</th>{head}</tr>"]
    lines.append("<tr>" + "<th>Size</th><th>Modified</th>" * n + "</tr>")
    for node, status, css in rows:
        rel = node.relative_path() + ("/" if node.is_dir else "")
        cells = ""
        for e in node.entries:
            if e.exists and not e.is_dir:
                cells += f"<td class=\"num\">{escape(_size(e.size))}</td><td>{escape(_when(e.mtime))}</td>"
            else:
                cells += "<td></td><td></td>"
        lines.append(
            f"<tr class=\"{css}\"><td>{escape(rel)}</td>"
            f"<td class=\"status\">{escape(status)}</td>{cells}</tr>"
        )
    meta = [" · ".join(summary)]
    if filters:
        meta.append("filters on: " + ", ".join(filters))
    if flags:
        meta.append("; ".join(flags))
    title = "qmeld: " + " ⟷ ".join(os.path.basename(r.rstrip("/\\")) or r for r in comparison.roots)
    body = (
        f"<h1>{escape(title)}</h1>\n"
        + "".join(f"<p class=\"meta\">{escape(m)}</p>\n" for m in meta)
        + "<table class=\"files\">\n" + "\n".join(lines) + "\n</table>"
    )
    return _page(title, body)


def write_report(path: str, html: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
