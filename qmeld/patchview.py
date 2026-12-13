"""A patch file opened as a tab: the files it changes, whether each would apply,
a preview as a comparison, and applying it to the files."""
from __future__ import annotations

import os
from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qmeld import patch
from qmeld.chrome import style_header
from qmeld.fileio import FileInfo, load_file, save_file

#: Statuses in which "Apply" writes the file.
APPLIES = ("applies", "moved", "loose", "partial", "new", "delete")


@dataclass
class Analysis:
    """What a file patch would do to its target."""

    status: str
    text: str  # what the status line says
    target: str | None  # path the result is written to (None: no such place)
    source: str  # the file's text now
    result: str  # the text after the patch (hunks that fit applied)
    info: FileInfo
    fitted: int = 0
    total: int = 0
    #: a renamed file: the old path goes away when the new one is written
    remove: str | None = None
    #: the hunks that did not fit, as a unified diff (written to ``<file>.rej``)
    rejects: str = ""


class PatchView(QWidget):
    """The list of files in a patch, and what applying it would do to each."""

    #: (analysis, file patch): open the preview comparison for one file
    preview_requested = Signal(object, object)
    #: the folder, the strip count or the direction changed
    changed = Signal()

    def __init__(
        self, patch_path: str, patches: list[patch.FilePatch], base: str | None = None, parent=None,
        title: str | None = None,
    ):
        super().__init__(parent)
        self.patch_path = os.path.abspath(patch_path)
        #: what the tab says (a patch read from standard input has no file)
        self.title = title or os.path.basename(self.patch_path)
        self.patches = patches
        self.base = os.path.abspath(base or os.path.dirname(self.patch_path))
        self.analyses: list[Analysis] = []
        #: ``.rej`` files the last Apply wrote
        self.rejects_written: list[str] = []

        self.base_edit = QLineEdit(self.base, self)
        self.base_edit.setToolTip("The folder the paths in the patch are relative to")
        browse = QPushButton("Browse…", self)
        self.strip = QSpinBox(self)
        self.strip.setRange(0, 8)
        self.strip.setValue(patch.guess_strip(patches, self.base))
        self.strip.setToolTip("Leading path parts to drop (patch -p)")
        self.reverse = QCheckBox("Reverse patch", self)
        self.reverse.setToolTip("Take the patch out instead of putting it in")

        top = QHBoxLayout()
        top.addWidget(QLabel("Apply in:", self))
        top.addWidget(self.base_edit, 1)
        top.addWidget(browse)
        top.addWidget(QLabel("Strip:", self))
        top.addWidget(self.strip)
        top.addWidget(self.reverse)

        self.tree = QTreeWidget(self)
        self.tree.setHeaderLabels(["File", "Result", "+", "−"])
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setUniformRowHeights(True)
        header = self.tree.header()
        style_header(header)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, header.ResizeMode.Stretch)
        header.setSectionResizeMode(1, header.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, header.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, header.ResizeMode.ResizeToContents)

        self.preview_button = QPushButton("&Preview", self)
        self.apply_button = QPushButton("Apply &Selected", self)
        self.apply_all_button = QPushButton("Apply &All", self)
        self.summary = QLabel("", self)
        bottom = QHBoxLayout()
        bottom.addWidget(self.summary, 1)
        bottom.addWidget(self.preview_button)
        bottom.addWidget(self.apply_button)
        bottom.addWidget(self.apply_all_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addLayout(top)
        layout.addWidget(self.tree, 1)
        layout.addLayout(bottom)

        browse.clicked.connect(self.choose_base)
        self.base_edit.editingFinished.connect(self._base_edited)
        self.strip.valueChanged.connect(lambda _v: self.rescan())
        self.reverse.toggled.connect(lambda _on: self.rescan())
        self.tree.itemDoubleClicked.connect(lambda *_: self.preview())
        self.tree.itemSelectionChanged.connect(self._update_buttons)
        self.preview_button.clicked.connect(self.preview)
        self.apply_button.clicked.connect(lambda: self.apply(selected_only=True))
        self.apply_all_button.clicked.connect(lambda: self.apply(selected_only=False))
        self.rescan()

    # -- analysing ------------------------------------------------------------

    def places(self, fp: patch.FilePatch) -> tuple[str | None, str | None]:
        """``(read from, write to)`` for a file patch. A plain ``diff`` of two
        differently named files is not a rename: it changes the one that exists,
        as ``patch`` does. Only a git patch moves a file."""
        old, new = patch.targets(fp, self.base, self.strip.value())
        if not fp.git and old and new and os.path.normcase(old) != os.path.normcase(new):
            old = new = old if os.path.isfile(old) or not os.path.isfile(new) else new
        if self.reverse.isChecked():
            old, new = new, old
        return old, new

    def analyse(self, fp: patch.FilePatch) -> Analysis:
        a = self._analyse(fp)
        old, new = self.places(fp)
        if a.status in APPLIES and old and new and os.path.normcase(old) != os.path.normcase(new):
            a.remove = old
        return a

    def _analyse(self, fp: patch.FilePatch) -> Analysis:
        reverse = self.reverse.isChecked()
        old, new = self.places(fp)
        total = len(fp.hunks)
        if fp.binary:
            return Analysis("binary", "Binary file, skipped", None, "", "", FileInfo(), 0, total)
        if reverse:
            is_new, is_delete = fp.is_delete, fp.is_new
        else:
            is_new, is_delete = fp.is_new, fp.is_delete
        path = new if new is not None else old  # where the file lives afterwards
        if is_new:
            if os.path.exists(path):
                text, info = load_file(path)
                done = patch.already_applied(text, fp) if not reverse else False
                new_text = "".join(t + "\n" for h in fp.hunks for tag, t, _ in h.lines if tag == ("-" if reverse else "+"))
                if done or text == new_text:
                    return Analysis("done", "Already applied", path, text, text, info, total, total)
                return Analysis("exists", "File already exists", path, text, text, info, 0, total)
            added = patch.apply("", fp, reverse=reverse)
            return Analysis("new", "New file", path, "", added.text, FileInfo(), total, total)
        source = old
        if source is None or not os.path.isfile(source):
            return Analysis("missing", "File not found", source, "", "", FileInfo(), 0, total)
        try:
            text, info = load_file(source)
        except OSError as err:
            return Analysis("missing", err.strerror or "Cannot read", source, "", "", FileInfo(), 0, total)
        if patch.apply(text, fp, reverse=not reverse).clean and fp.hunks and not is_delete:
            return Analysis("done", "Already applied", source, text, text, info, total, total)
        res = patch.apply(text, fp, reverse=reverse)
        fitted = total - len(res.failed)
        if is_delete:
            if res.clean and res.text.strip() == "":
                return Analysis("delete", "Deletes the file", source, text, "", info, fitted, total)
            return Analysis("failed", "File differs from the patch", source, text, res.text, info, fitted, total)
        if fitted == 0 and total:
            return Analysis("failed", "Does not apply", path, text, text, info, 0, total)
        if res.failed:
            source_fp = patch.reversed_file(fp) if reverse else fp
            return Analysis(
                "partial", f"{fitted} of {total} hunks apply, the rest go to .rej", path, text, res.text, info,
                fitted, total, rejects=patch.format_hunks(source_fp, res.failed),
            )
        if any(o for o in res.offsets):
            return Analysis("moved", "Applies, at another line", path, text, res.text, info, fitted, total)
        if res.loose:
            return Analysis("loose", "Applies, ignoring trailing space", path, text, res.text, info, fitted, total)
        return Analysis("applies", "Applies cleanly", path, text, res.text, info, fitted, total)

    def rescan(self) -> None:
        self.analyses = [self.analyse(fp) for fp in self.patches]
        self.tree.clear()
        dark = self.palette().window().color().lightness() < 128
        colours = {
            "failed": QColor("#ff7b63" if dark else "#c01c28"),
            "partial": QColor("#f5c211" if dark else "#9a6700"),
            "exists": QColor("#ff7b63" if dark else "#c01c28"),
            "missing": QColor("#ff7b63" if dark else "#c01c28"),
            "moved": QColor("#f5c211" if dark else "#9a6700"),
            "loose": QColor("#f5c211" if dark else "#9a6700"),
            "done": self.palette().placeholderText().color(),
            "binary": self.palette().placeholderText().color(),
        }
        for fp, a in zip(self.patches, self.analyses):
            item = QTreeWidgetItem([patch.strip_path(fp.display_name, self.strip.value()), a.text, f"+{fp.added}", f"−{fp.removed}"])
            item.setToolTip(0, a.target or fp.display_name)
            if a.status in colours:
                item.setForeground(1, QBrush(colours[a.status]))
            for col in (2, 3):
                item.setTextAlignment(col, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.tree.addTopLevelItem(item)
        if self.tree.topLevelItemCount() and not self.tree.selectedItems():
            self.tree.topLevelItem(0).setSelected(True)
        ok = sum(1 for a in self.analyses if a.status in APPLIES)
        self.summary.setText(f"{len(self.patches)} files in the patch, {ok} can be applied")
        self._update_buttons()
        self.changed.emit()

    def _update_buttons(self) -> None:
        rows = self.selected_rows()
        self.preview_button.setEnabled(len(rows) == 1 and self.analyses[rows[0]].status != "binary")
        self.apply_button.setEnabled(any(self.analyses[i].status in APPLIES for i in rows))
        self.apply_all_button.setEnabled(any(a.status in APPLIES for a in self.analyses))

    def selected_rows(self) -> list[int]:
        return sorted(self.tree.indexOfTopLevelItem(i) for i in self.tree.selectedItems())

    # -- folder ---------------------------------------------------------------

    def choose_base(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Apply the patch in", self.base)
        if folder:
            self.set_base(folder)

    def _base_edited(self) -> None:
        text = self.base_edit.text().strip()
        if text and os.path.abspath(text) != self.base and os.path.isdir(text):
            self.set_base(text)
        else:
            self.base_edit.setText(self.base)

    def set_base(self, folder: str, guess: bool = True) -> None:
        self.base = os.path.abspath(folder)
        self.base_edit.setText(self.base)
        if guess:
            self.strip.blockSignals(True)
            self.strip.setValue(patch.guess_strip(self.patches, self.base))
            self.strip.blockSignals(False)
        self.rescan()

    # -- actions --------------------------------------------------------------

    def preview(self) -> None:
        rows = self.selected_rows()
        if len(rows) == 1 and self.analyses[rows[0]].status != "binary":
            self.preview_requested.emit(self.analyses[rows[0]], self.patches[rows[0]])

    def apply(self, selected_only: bool = False, confirm: bool = True) -> list[str]:
        """Write the files that the patch fits. Returns the paths written (a deleted
        file is listed too). Files that do not fit are left alone and named."""
        rows = self.selected_rows() if selected_only else range(len(self.analyses))
        todo = [i for i in rows if self.analyses[i].status in APPLIES]
        skipped = [self.patches[i].display_name for i in rows if self.analyses[i].status not in APPLIES]
        if not todo:
            return []
        if confirm:
            box = QMessageBox(
                QMessageBox.Icon.Question, "Apply patch",
                f"Change {len(todo)} file{'s' if len(todo) != 1 else ''} on disk?", parent=self,
            )
            notes = []
            partial = [self.patches[i].display_name for i in todo if self.analyses[i].status == "partial"]
            if partial:
                notes.append("Hunks that do not fit go to a .rej file next to:\n" + "\n".join(partial[:12]))
            if skipped:
                notes.append("These do not apply and are left alone:\n" + "\n".join(skipped[:12]))
            box.setInformativeText("\n\n".join(notes))
            ok = box.addButton("&Apply", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() is not ok:
                return []
        written: list[str] = []
        self.rejects_written = []
        problems: list[str] = []
        for i in todo:
            a = self.analyses[i]
            try:
                if a.status == "delete":
                    os.remove(a.target)
                else:
                    save_file(a.target, a.result, a.info)
                    if a.remove and os.path.exists(a.remove):
                        os.remove(a.remove)
                    if a.rejects:
                        with open(a.target + ".rej", "w", encoding="utf-8", newline="") as f:
                            f.write(a.rejects)
                        self.rejects_written.append(a.target + ".rej")
                written.append(a.target)
            except OSError as err:
                problems.append(f"{a.target}: {err.strerror or err}")
        if problems:
            QMessageBox.warning(self, "Apply patch", "Some files could not be written:\n\n" + "\n".join(problems))
        self.rescan()
        return written
