#!/usr/bin/env python
"""Vendor Meld's UI-independent engine into qmeld/_vendor/meld.

Usage: python maint/vendor.py <path-to-meld-checkout>

Two kinds of files are produced:

* FILES are copied whole, with mechanical import rewrites (see REWRITES).
* EXTRACTS pull named top-level definitions out of Meld modules that mix
  GTK code with plain logic (dirdiff.py, misc.py). The definitions are cut out
  with ``ast`` and are otherwise untouched; only the import preamble is ours.

The upstream commit is recorded in qmeld/_vendor/UPSTREAM.
"""
import ast
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "qmeld" / "_vendor" / "meld"

# Upstream paths (relative to meld/) to copy.
FILES = [
    "matchers/__init__.py",
    "matchers/diffutil.py",
    "matchers/helpers.py",
    "matchers/merge.py",
    "matchers/myers.py",
    "filters.py",
    "task.py",
]

# (regex, replacement) applied to every copied file, in order.
REWRITES = [
    (r"^from gi\.repository import GObject$", "from qmeld.gi_shim import GObject"),
    (r"^from gi\.repository import GLib$", "from qmeld.gi_shim import GLib"),
    # Only used in a TYPE_CHECKING block for annotations.
    (r"^(\s+)from gi\.repository import Gtk$", r"\1Gtk = object"),
    (r"\bfrom meld\.", "from qmeld._vendor.meld."),
]

HEADER = (
    "# Vendored from GNOME Meld ({commit}); import lines rewritten by "
    "maint/vendor.py.\n"
)

EXTRACT_HEADER = (
    "# Extracted from GNOME Meld's meld/{source} ({commit}) by maint/vendor.py.\n"
    "# Only the imports below are not Meld's; the definitions are verbatim.\n"
)

#: (upstream file, output file, import preamble, names to extract)
EXTRACTS = [
    (
        "misc.py",
        "misc.py",
        """\
import collections
import errno
import functools
import os
import shutil
from collections.abc import Callable, Sequence
from pathlib import PurePath
from re import Pattern
from typing import AnyStr


def _(message: str) -> str:  # Meld's gettext hook; no translations here
    return message


""",
        [
            "all_same",
            "shorten_names",
            "copy2",
            "copytree",
            "merge_intervals",
            "apply_text_filters",
        ],
    ),
    (
        "dirdiff.py",
        "dircompare.py",
        """\
import collections
import os
import stat
import unicodedata
from collections import namedtuple
from decimal import Decimal
from mmap import ACCESS_COPY, mmap

from qmeld._vendor.meld.misc import all_same, apply_text_filters


""",
        [
            "StatItem",
            "CacheResult",
            "_cache",
            "Same",  # also binds SameFiltered .. FileError (one tuple assignment)
            "CHUNK_SIZE",
            "remove_blank_lines",
            "_files_contents",
            "_contents_same",
            "_normalize",
            "_files_same",
            "ComparisonOptions",
            "CanonicalListing",
        ],
    ),
]


def _bound_names(node: ast.stmt) -> set[str]:
    if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
        return {node.name}
    if isinstance(node, ast.Assign):
        names = set()
        for target in node.targets:
            for sub in ast.walk(target):
                if isinstance(sub, ast.Name):
                    names.add(sub.id)
        return names
    return set()


def extract(source: str, wanted: list[str]) -> str:
    """Return the source of the wanted top-level definitions, in file order."""
    lines = source.splitlines(keepends=True)
    tree = ast.parse(source)
    pieces, found = [], set()
    for node in tree.body:
        names = _bound_names(node)
        hit = names & set(wanted)
        if not hit:
            continue
        found |= hit
        start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
        # Keep comment lines directly above the definition.
        while start > 1 and lines[start - 2].lstrip().startswith("#"):
            start -= 1
        pieces.append("".join(lines[start - 1 : node.end_lineno]))
    missing = set(wanted) - found
    if missing:
        raise SystemExit(f"not found upstream: {sorted(missing)}")
    return "\n\n".join(pieces) + "\n"


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    upstream = Path(sys.argv[1]).resolve()
    commit = subprocess.check_output(
        ["git", "-C", str(upstream), "rev-parse", "HEAD"], text=True
    ).strip()

    if DEST.exists():
        shutil.rmtree(DEST)
    for rel in FILES:
        src = upstream / "meld" / rel
        dst = DEST / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        text = src.read_text(encoding="utf-8")
        for pattern, repl in REWRITES:
            text = re.sub(pattern, repl, text, flags=re.M)
        dst.write_text(HEADER.format(commit=commit[:8]) + text, encoding="utf-8")

    for source, out, preamble, names in EXTRACTS:
        text = (upstream / "meld" / source).read_text(encoding="utf-8")
        body = extract(text, names)
        (DEST / out).write_text(
            EXTRACT_HEADER.format(source=source, commit=commit[:8]) + preamble + body,
            encoding="utf-8",
        )

    (DEST / "__init__.py").write_text("", encoding="utf-8")
    shutil.copy(upstream / "COPYING", ROOT / "LICENSE")
    (DEST.parent / "UPSTREAM").write_text(commit + "\n", encoding="utf-8")
    print(f"vendored {len(FILES)} files and {len(EXTRACTS)} extracts @ {commit}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
