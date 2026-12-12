"""Command line entry point.

Exit status (so qmeld can be a ``git mergetool`` with ``trustExitCode``):

* 0  normal; for a 3-way comparison, only if the middle (merge) pane was saved
* 1  3-way comparison closed without saving the middle pane
* 2  usage or file error
"""
from __future__ import annotations

import argparse
import os
import sys


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="qmeld",
        description="Meld, ported to Qt. Compare two files, or merge three "
        "(LOCAL BASE REMOTE: the middle pane is the merge result).",
    )
    p.add_argument("files", nargs="+", metavar="FILE", help="2 or 3 files to compare")
    p.add_argument(
        "-o", "--output", help="file the middle pane saves to (3-way merge only)"
    )
    args = p.parse_args(argv)
    if len(args.files) not in (2, 3):
        p.error("expected 2 or 3 files")
    if args.output and len(args.files) != 3:
        p.error("--output needs three files")
    return args


def build_view(args: argparse.Namespace):
    """Load the files and build the comparison view. Raises OSError."""
    from qmeld.filediff import FileDiffView
    from qmeld.fileio import load_file

    loaded = [load_file(f) for f in args.files]
    view = FileDiffView(
        [text for text, _info in loaded],
        paths=list(args.files),
        infos=[info for _text, info in loaded],
    )
    if args.output:
        # Keep the newline style and encoding of an existing output file (git
        # pre-creates MERGED), otherwise those of the base.
        info = load_file(args.output)[1] if os.path.exists(args.output) else None
        view.set_merge_output(args.output, info)
    return view


def exit_code(view) -> int:
    if view.num_panes == 3 and not view.merge_saved():
        return 1
    return 0


def main(argv=None) -> int:
    args = parse_args(argv)

    from PySide6.QtWidgets import QApplication

    from qmeld.window import CompareWindow

    app = QApplication(sys.argv[:1])
    try:
        view = build_view(args)
    except OSError as e:
        print(f"qmeld: cannot read {e.filename or 'file'}: {e.strerror}", file=sys.stderr)
        return 2
    win = CompareWindow(view)
    win.show()
    app.exec()
    return exit_code(view)


if __name__ == "__main__":
    sys.exit(main())
