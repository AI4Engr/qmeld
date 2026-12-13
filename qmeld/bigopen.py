"""Opening very large files without freezing the window.

The slow parts of opening two files are reading them, running the diff, and
filling Qt's text documents. The diff runs on a worker thread. Qt holds the
interpreter lock for as long as one ``setPlainText`` takes (seconds, for a big
file), so the documents are instead filled in small slices from the GUI thread:
the window stays alive, shows how far it has got, and can be cancelled.
"""
from __future__ import annotations

import os
import sys
import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QPlainTextDocumentLayout,
    QWidget,
)

from qmeld.fileio import FileInfo, load_for_compare
from qmeld.model import ComparisonModel, CompareOptions, split_lines

#: Open in the background when the files together are larger than this (bytes).
BIG_BYTES = 32 * 2**20
#: Lines put into a document per turn of the event loop (about 50 ms at most).
SLICE_LINES = 20000
#: Memory in use per byte of file text, all panes together (measured: 14 GB for two 500 MB files).
BYTES_PER_BYTE = 15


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
    """Reads and compares the files and fills the documents; then ``done`` gives
    everything a ``FileDiffView`` needs (``failed`` gives a message instead)."""

    progress = Signal(str, int)
    done = Signal(object)  # dict: model, documents, infos
    failed = Signal(str)

    def __init__(self, paths: list[str | None], options: CompareOptions | None = None, parent=None):
        super().__init__(parent)
        self.paths = list(paths)
        self.options = options
        self.cancelled = False
        self._stage = "reading"  # reading -> split -> compared | error
        self._error = ""
        self._lines: list[list[str]] = []
        self._infos: list[FileInfo] = []
        self._model: ComparisonModel | None = None
        self._docs: list[QTextDocument] = []
        self._fill_pane = 0
        self._fill_line = 0
        self._cursor: QTextCursor | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        threading.Thread(target=self._work, daemon=True).start()
        self._timer.setInterval(30)
        self._timer.start()

    def cancel(self) -> None:
        self.cancelled = True
        self._timer.stop()
        self._docs.clear()
        self._cursor = None

    # -- worker thread: read, split, run the diff --------------------------------

    def _work(self) -> None:
        try:
            lines, infos = [], []
            for path in self.paths:
                text, info = load_for_compare(path)
                lines.append(split_lines(text))
                infos.append(info or FileInfo())
                del text
                if self.cancelled:
                    return
            self._lines, self._infos = lines, infos
            self._stage = "split"
            self._model = ComparisonModel(lines=lines, options=self.options)
            self._stage = "compared"
        except Exception as err:  # reported in the window, not lost in a thread
            self._error = f"{type(err).__name__}: {err}"
            self._stage = "error"

    # -- GUI thread: fill the documents in slices --------------------------------

    def _tick(self) -> None:
        if self.cancelled:
            return
        if self._stage == "error":
            self._timer.stop()
            self.failed.emit(self._error)
            return
        if self._stage == "reading":
            self.progress.emit("Reading the files…", -1)
            return
        self._timer.setInterval(0)
        if not self._docs:
            for _ in self._lines:
                doc = QTextDocument()
                doc.setDocumentLayout(QPlainTextDocumentLayout(doc))
                doc.setUndoRedoEnabled(False)
                self._docs.append(doc)
            self._cursor = QTextCursor(self._docs[0])
        total = sum(len(x) for x in self._lines)
        if self._fill_pane < len(self._lines):
            lines = self._lines[self._fill_pane]
            chunk = lines[self._fill_line : self._fill_line + SLICE_LINES]
            self._cursor.insertText(("\n" if self._fill_line else "") + "\n".join(chunk))
            self._fill_line += len(chunk)
            if self._fill_line >= len(lines):
                self._fill_pane += 1
                self._fill_line = 0
                if self._fill_pane < len(self._lines):
                    self._cursor = QTextCursor(self._docs[self._fill_pane])
            done = sum(len(x) for x in self._lines[: self._fill_pane]) + self._fill_line
            self.progress.emit("Filling the panes…", int(100 * done / max(total, 1)))
            return
        if self._stage != "compared":
            self._timer.setInterval(30)
            self.progress.emit("Comparing…", -1)
            return
        self._timer.stop()
        for doc in self._docs:
            doc.setUndoRedoEnabled(True)
        self.done.emit({"model": self._model, "documents": self._docs, "infos": self._infos})
