"""Opening very large files without freezing the window.

The slow parts of opening two files are reading them and running the diff.
Both run on a worker thread while the window shows how far it has got and can
cancel; the panes (Scintilla fills one in about a second per 500 MB) are then
filled in one go on the GUI thread.
"""
from __future__ import annotations

import os
import sys
import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from qmeld.fileio import FileInfo, load_for_compare
from qmeld.model import ComparisonModel, CompareOptions, split_lines

#: Open in the background when the files together are larger than this (bytes).
BIG_BYTES = 32 * 2**20
#: Memory in use per byte of file text, all panes together: the lines the diff
#: works on, the panes' own copy and what is built on the way (about 6x measured).
BYTES_PER_BYTE = 8


def is_big(paths: list[str | None]) -> bool:
    total = 0
    for p in paths:
        if p and os.path.isfile(p):
            total += os.path.getsize(p)
    return total > BIG_BYTES


def estimated_memory(paths: list[str | None]) -> int:
    return BYTES_PER_BYTE * sum(os.path.getsize(p) for p in paths if p and os.path.isfile(p))


def available_memory() -> int | None:
    """Bytes of memory free for programs, or None when it cannot be found."""
    try:
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [
                    ("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                    ("total", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                    ("pagetotal", ctypes.c_ulonglong), ("pageavail", ctypes.c_ulonglong),
                    ("vtotal", ctypes.c_ulonglong), ("vavail", ctypes.c_ulonglong),
                    ("extended", ctypes.c_ulonglong),
                ]

            status = Status()
            status.length = ctypes.sizeof(Status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.avail)
            return None
        return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (ImportError, OSError, AttributeError, ValueError):
        return None


class LoadingView(QWidget):
    """What the tab shows while the files are being read and compared."""

    cancel_requested = Signal()

    def __init__(self, paths: list[str | None], parent=None):
        super().__init__(parent)
        names = " — ".join(os.path.basename(p) if p else "<empty>" for p in paths)
        self.title = f"Opening {names}"
        self.label = QLabel("Reading…", self)
        self.bar = QProgressBar(self)
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(True)
        self.bar.setMinimumWidth(360)
        cancel = QPushButton("Cancel", self)
        cancel.clicked.connect(self.cancel_requested)
        column = QVBoxLayout()
        column.addWidget(QLabel(f"<b>{names}</b>", self))
        column.addWidget(self.label)
        column.addWidget(self.bar)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(cancel)
        column.addLayout(row)
        outer = QHBoxLayout(self)
        outer.addStretch(1)
        outer.addLayout(column)
        outer.addStretch(1)

    def show_progress(self, text: str, percent: int) -> None:
        self.label.setText(text)
        self.bar.setRange(0, 100 if percent >= 0 else 0)
        if percent >= 0:
            self.bar.setValue(percent)


class BigLoad(QObject):
    """Reads and compares the files; then ``done`` gives everything a
    ``FileDiffView`` needs (``failed`` gives a message instead)."""

    progress = Signal(str, int)
    done = Signal(object)  # dict: model, texts, infos
    failed = Signal(str)

    def __init__(self, paths: list[str | None], options: CompareOptions | None = None, parent=None):
        super().__init__(parent)
        self.paths = list(paths)
        self.options = options
        self.cancelled = False
        self._stage = "reading"  # reading -> comparing -> compared | error
        self._error = ""
        self._infos: list[FileInfo] = []
        self._texts: list[str] = []
        self._model: ComparisonModel | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        threading.Thread(target=self._work, daemon=True).start()
        self._timer.start()

    def cancel(self) -> None:
        self.cancelled = True
        self._timer.stop()

    # -- worker thread: read, split, run the diff --------------------------------

    def _work(self) -> None:
        try:
            lines, infos, texts = [], [], []
            for path in self.paths:
                text, info = load_for_compare(path)
                lines.append(split_lines(text))
                texts.append(text)
                infos.append(info or FileInfo())
                del text
                if self.cancelled:
                    return
            self._infos, self._texts = infos, texts
            self._stage = "comparing"
            self._model = ComparisonModel(lines=lines, options=self.options)
            self._stage = "compared"
        except Exception as err:  # reported in the window, not lost in a thread
            self._error = f"{type(err).__name__}: {err}"
            self._stage = "error"

    # -- GUI thread: report ------------------------------------------------------

    def _tick(self) -> None:
        if self.cancelled:
            return
        if self._stage == "error":
            self._timer.stop()
            self.failed.emit(self._error)
        elif self._stage == "reading":
            self.progress.emit("Reading the files…", -1)
        elif self._stage == "comparing":
            self.progress.emit("Comparing…", -1)
        else:
            self._timer.stop()
            self.progress.emit("Filling the panes…", -1)
            texts, self._texts = self._texts, []  # the view takes them; this must not keep them alive
            self.done.emit({"model": self._model, "texts": texts, "infos": self._infos})
