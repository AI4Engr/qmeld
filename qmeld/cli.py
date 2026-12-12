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

    from PySide6.QtWidgets import QApplication, QMainWindow

    from qmeld.filediff import FileDiffView, read_text

    app = QApplication(sys.argv[:1])
    view = FileDiffView([read_text(f) for f in args.files])
    win = QMainWindow()
    win.setWindowTitle("qmeld — " + " ↔ ".join(args.files))
    win.setCentralWidget(view)
    win.resize(1200, 800)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
