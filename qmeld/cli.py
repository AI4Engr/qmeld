"""Command line entry point.

Exit status (so qmeld can be a ``git mergetool`` with ``trustExitCode``):

* 0  normal; for a 3-way comparison, only if the middle (merge) pane was saved
* 1  3-way comparison closed without saving the middle pane
* 2  usage or file error

A single ``*.qmeld`` argument opens that saved session.

Arguments may also be folders (2 or 3 of them) for a folder comparison.
"""
from __future__ import annotations

import argparse
import os
import sys


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="qmeld",
        description="Meld, ported to Qt. Compare two files or folders, or merge "
        "three files (LOCAL BASE REMOTE: the middle pane is the merge result).",
    )
    p.add_argument(
        "files",
        nargs="*",
        metavar="PATH",
        help="2 or 3 files or folders; a *.qmeld session file; a *.patch or *.diff file (the files it changes, "
        "relative to the current folder); - for a patch on standard input; or one folder in a git repository to "
        "see its changes; none opens the New comparison page",
    )
    p.add_argument(
        "--auto-merge",
        action="store_true",
        help="merge the three files automatically, marking conflicts with (??)",
    )
    p.add_argument(
        "--ignore-space",
        choices=("trailing", "change", "all"),
        help="ignore white space at line ends, changes in its amount, or all of it",
    )
    p.add_argument("-i", "--ignore-case", action="store_true", help="ignore case")
    p.add_argument("--ignore-blank-lines", action="store_true", help="ignore blank lines")
    p.add_argument(
        "-o", "--output", help="file the middle pane saves to (3-way merge only)"
    )
    p.add_argument(
        "--html", metavar="FILE",
        help="write the comparison to FILE as an HTML report and exit (no window)",
    )
    p.add_argument(
        "--html-only-differences", action="store_true",
        help="with --html: leave out identical parts (a few lines are kept around each change)",
    )
    args = p.parse_args(argv)
    args.vc = None
    args.session = None
    args.patch = None
    args.patch_data = None
    if args.files == ["-"]:
        if args.html or args.output or args.auto_merge:
            p.error("a patch from standard input cannot be combined with --html, --output or --auto-merge")
        if sys.stdin is None or sys.stdin.isatty():
            p.error("'-' reads a patch from standard input, but there is none (try: git diff | qmeld -)")
        args.patch_data = sys.stdin.buffer.read()
        args.patch = "<standard input>"
        args.start_page = False
        args.folders = False
        return args
    if len(args.files) == 1 and args.files[0].lower().endswith((".patch", ".diff")) and os.path.isfile(args.files[0]):
        if args.html or args.output or args.auto_merge:
            p.error("a patch file cannot be combined with --html, --output or --auto-merge")
        args.patch = os.path.abspath(args.files[0])
        args.start_page = False
        args.folders = False
        return args
    if len(args.files) == 1 and args.files[0].lower().endswith(".qmeld") and os.path.isfile(args.files[0]):
        if args.html or args.output or args.auto_merge:
            p.error("a session file cannot be combined with --html, --output or --auto-merge")
        args.session = os.path.abspath(args.files[0])
        args.start_page = False
        args.folders = False
        return args
    if args.html_only_differences and not args.html:
        p.error("--html-only-differences needs --html")
    if args.html and (args.output or args.auto_merge or not args.files or len(args.files) == 1):
        p.error("--html needs two or three files or folders, and not --output or --auto-merge")
    args.start_page = not args.files
    if args.start_page:
        if args.output or args.auto_merge:
            p.error("--output and --auto-merge need three files")
        args.folders = False
        return args
    if len(args.files) == 1:
        from qmeld.vctree import find_vcs

        path = os.path.abspath(args.files[0])
        if not os.path.exists(path):
            p.error(f"{args.files[0]}: no such file or folder")
        found = find_vcs(path if os.path.isdir(path) else os.path.dirname(path))
        if not found:
            p.error(f"{args.files[0]} is not in a version controlled folder")
        args.vc = (found[0], path if os.path.isdir(path) else os.path.dirname(path))
        args.folders = False
        return args
    if len(args.files) not in (2, 3):
        p.error("expected 2 or 3 files or folders, or 1 folder in a repository")
    if args.output and len(args.files) != 3:
        p.error("--output needs three files")
    if args.auto_merge and len(args.files) != 3:
        p.error("can't auto-merge less than 3 files")
    dirs = [os.path.isdir(f) for f in args.files]
    if args.auto_merge and any(dirs):
        p.error("can't auto-merge directories")
    if any(dirs) and args.output:
        p.error("--output only applies to files")
    if any(dirs) and not all(dirs):
        # "qmeld folder file": compare the file with its namesake in the folder.
        names = [os.path.basename(f) for f, d in zip(args.files, dirs) if not d]
        if len(set(names)) != 1:
            p.error("cannot compare files with different names to a folder")
        args.files = [
            os.path.join(f, names[0]) if d else f for f, d in zip(args.files, dirs)
        ]
    args.folders = all(dirs)
    return args


def build_view(args: argparse.Namespace):
    """Build the comparison view (files or folders). Raises OSError."""
    if args.start_page:
        from qmeld.startpage import StartPage

        return StartPage()
    if args.vc:
        from qmeld.vcview import VcView

        cls, path = args.vc
        return VcView(cls(path))
    if args.folders:
        from qmeld.dirview import DirView

        return DirView(args.files)
    from qmeld.filediff import FileDiffView
    from qmeld.fileio import load_file

    loaded = [load_file(f) for f in args.files]
    paths = list(args.files)
    if args.auto_merge and not args.output:
        paths[1] = None  # the merge result must not overwrite the base file
    view = FileDiffView(
        [text for text, _info in loaded],
        paths=paths,
        infos=[info for _text, info in loaded],
        auto_merge=args.auto_merge,
    )
    if args.output:
        # Keep the newline style and encoding of an existing output file (git
        # pre-creates MERGED), otherwise those of the base.
        info = load_file(args.output)[1] if os.path.exists(args.output) else None
        view.set_merge_output(args.output, info)
    return view


def exit_code(view) -> int:
    from qmeld.filediff import FileDiffView

    if not isinstance(view, FileDiffView) or view.num_panes != 3:
        return 0
    return 1 if (not view.merge_saved() or view.merge_abandoned) else 0


def write_html_report(args: argparse.Namespace) -> int:
    """``--html``: compare, write the report, no window. 0 done, 2 error."""
    from qmeld import report
    from qmeld.model import CompareOptions

    try:
        if args.folders:
            from qmeld.dirtree import DirComparison
            from qmeld.prefs import load_scan_options

            comparison = DirComparison(args.files, load_scan_options())
            for _ in comparison.scan():
                pass
            html = report.folder_report(comparison, only_differences=args.html_only_differences)
        else:
            from qmeld.fileio import load_file

            loaded = [load_file(f) for f in args.files]
            options = CompareOptions(
                args.ignore_space or "none", args.ignore_case, args.ignore_blank_lines
            )
            html = report.file_report(
                [text for text, _info in loaded],
                list(args.files),
                options=options,
                only_differences=args.html_only_differences,
            )
        report.write_report(args.html, html)
    except OSError as e:
        print(f"qmeld: {e.filename or 'cannot write'}: {e.strerror}", file=sys.stderr)
        return 2
    return 0


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.html:
        return write_html_report(args)

    from PySide6.QtWidgets import QApplication

    from qmeld.window import CompareWindow

    app = QApplication.instance() or QApplication(sys.argv[:1])
    from qmeld.prefs import apply_color_scheme, apply_ui_font

    apply_color_scheme()
    apply_ui_font()
    if args.session:
        win = CompareWindow()
        win.show()
        if not win.open_session(args.session):
            return 2
        app.exec()
        return 0
    if args.patch:
        win = CompareWindow()
        win.show()
        title = "standard input" if args.patch_data is not None else None
        if win.open_patch(args.patch, base=os.getcwd(), data=args.patch_data, title=title) is None:
            return 2
        app.exec()
        return 0
    try:
        view = build_view(args)
    except OSError as e:
        print(f"qmeld: cannot read {e.filename or 'file'}: {e.strerror}", file=sys.stderr)
        return 2
    win = CompareWindow(view)
    if args.ignore_space or args.ignore_case or args.ignore_blank_lines:
        from qmeld.model import CompareOptions

        win.use_compare_options(
            CompareOptions(args.ignore_space or "none", args.ignore_case, args.ignore_blank_lines)
        )
    win.show()
    app.exec()
    return exit_code(view)


if __name__ == "__main__":
    sys.exit(main())
