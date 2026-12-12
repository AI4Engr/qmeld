"""2/3-pane file comparison view."""
from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QWidget

from qmeld.editor import DiffEditor
from qmeld.model import ComparisonModel
from qmeld.scrollsync import SCROLLBAR_INFLUENCE, calc_syncpoint, map_line


def read_text(path: str) -> str:
    with open(path, "rb") as f:
        data = f.read()
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1")


class FileDiffView(QWidget):
    def __init__(self, texts: list[str], parent=None):
        super().__init__(parent)
        self.model = ComparisonModel(texts, auto_merge=len(texts) == 3)
        self.editors = [DiffEditor(self) for _ in texts]
        self._syncing = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        for i, (ed, text) in enumerate(zip(self.editors, texts)):
            ed.setReadOnly(True)  # editing arrives with the re-diff milestone
            ed.setPlainText(text)
            ed.verticalScrollBar().valueChanged.connect(
                lambda _v, pane=i: self._sync_vscroll(pane)
            )
            layout.addWidget(ed)
        self.update_chunks()

    @property
    def num_panes(self) -> int:
        return len(self.editors)

    def update_chunks(self) -> None:
        for i, ed in enumerate(self.editors):
            ed.set_chunks(self.model.pane_chunks(i))

    def _sync_vscroll(self, master: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self._do_sync(master)
        finally:
            self._syncing = False

    def _do_sync(self, master: int) -> None:
        bar = self.editors[master].verticalScrollBar()
        page = bar.pageStep()
        upper = bar.maximum() + page
        syncpoint = calc_syncpoint(bar.value(), bar.minimum(), upper, page)
        target = bar.value() + page * syncpoint
        master_len = self.editors[master].document().blockCount()

        for i in SCROLLBAR_INFLUENCE[master][: self.num_panes - 1]:
            other = self.editors[i]
            other_len = other.document().blockCount()
            other_line = map_line(
                self.model.differ.pair_changes(master, i), target, master_len, other_len
            )
            obar = other.verticalScrollBar()
            val = other_line - obar.pageStep() * syncpoint
            val = min(max(val, obar.minimum()), obar.maximum())
            obar.setValue(int(val))
            if i == 1:
                # The middle pane becomes the reference for the remaining one.
                master, target = 1, other_line
