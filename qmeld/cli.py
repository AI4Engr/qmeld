from __future__ import annotations

import argparse
import sys


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="qmeld", description="Meld, ported to Qt")
    p.add_argument("files", nargs="+", metavar="FILE", help="2 or 3 files to compare")
    p.add_argument("-o", "--output", help="save the middle pane here (merge mode)")
    args = p.parse_args(argv)
    if len(args.files) not in (2, 3):
        p.error("expected 2 or 3 files")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)

    from PySide6.QtWidgets import QApplication

    from qmeld.fileio import load_file
    from qmeld.filediff import FileDiffView
    from qmeld.window import CompareWindow

    app = QApplication(sys.argv[:1])
    try:
        loaded = [load_file(f) for f in args.files]
    except OSError as e:
        print(f"qmeld: cannot read {e.filename or 'file'}: {e.strerror}", file=sys.stderr)
        return 2
    view = FileDiffView(
        [text for text, _info in loaded],
        paths=list(args.files),
        infos=[info for _text, info in loaded],
    )
    win = CompareWindow(view)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
