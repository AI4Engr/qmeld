#!/usr/bin/env python
"""Vendor Meld's UI-independent engine into qmeld/_vendor/meld.

Usage: python maint/vendor.py <path-to-meld-checkout>

Files are copied verbatim except for mechanical import rewrites (see REWRITES).
The upstream commit is recorded in qmeld/_vendor/UPSTREAM.
"""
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

    (DEST / "__init__.py").write_text("", encoding="utf-8")
    shutil.copy(upstream / "COPYING", ROOT / "LICENSE")
    (DEST.parent / "UPSTREAM").write_text(commit + "\n", encoding="utf-8")
    print(f"vendored {len(FILES)} files @ {commit}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
