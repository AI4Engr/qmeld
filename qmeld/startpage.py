"""The "New comparison" page: what qmeld shows when started without arguments.

Pick files, folders or a repository, or open a blank comparison, or go back to
one of the recent comparisons.
"""
from __future__ import annotations

import json
import os

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from qmeld import icons
from qmeld.prefs import settings

MAX_RECENT = 12
KINDS = ("file", "folder", "repository")
LABELS = {"file": "File", "folder": "Folder", "repository": "Version control"}
ICONS = {"file": "new-file", "folder": "new-folder", "repository": "new-repository"}


def load_recent() -> list[tuple[str, list[str]]]:
    """``(kind, paths)`` of the comparisons opened lately, newest first."""
    try:
        items = json.loads(settings().value("recent/comparisons", "[]", type=str))
    except ValueError:
        return []
    out = []
    for item in items if isinstance(items, list) else []:
        if (
            isinstance(item, list)
            and len(item) == 2
            and item[0] in KINDS
            and isinstance(item[1], list)
            and all(isinstance(p, str) for p in item[1])
        ):
            out.append((item[0], item[1]))
    return out


def remember(kind: str, paths: list[str]) -> None:
    """Put a comparison at the top of the recent list (once, whatever its age)."""
    entry = (kind, [os.path.abspath(p) for p in paths])
    items = [entry] + [r for r in load_recent() if r != entry]
    settings().setValue("recent/comparisons", json.dumps(items[:MAX_RECENT]))


def forget_recent() -> None:
    settings().remove("recent/comparisons")


def describe(kind: str, paths: list[str]) -> str:
    names = [os.path.basename(p.rstrip("/\\")) or p for p in paths]
    if kind == "repository":
        return f"{names[0]} (repository)"
    return " — ".join(names)


class PathRow(QWidget):
    """A line for a path with a Browse button."""

    changed = Signal()

    def __init__(self, label: str, directory: bool, parent=None):
        super().__init__(parent)
        self.directory = directory
        self.label = label
        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText(label)
        self.edit.setAcceptDrops(True)
        self.browse = QPushButton("Browse…", self)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.edit, 1)
        layout.addWidget(self.browse)
        self.edit.textChanged.connect(lambda _t: self.changed.emit())
        self.browse.clicked.connect(self._browse)

    def path(self) -> str:
        return self.edit.text().strip().strip('"')

    def _browse(self) -> None:
        start = self.path() or settings().value("dialogs/last_dir", "", type=str)
        if self.directory:
            chosen = QFileDialog.getExistingDirectory(self, self.label, start)
        else:
            chosen, _filter = QFileDialog.getOpenFileName(self, self.label, start)
        if chosen:
            self.edit.setText(chosen)
            settings().setValue("dialogs/last_dir", os.path.dirname(chosen))


class StartPage(QWidget):
    #: Files or folders to compare (two or three).
    compare_requested = Signal(list)
    repository_requested = Signal(str)
    blank_requested = Signal()
    recent_requested = Signal(str, list)

    def __init__(self, parent=None):
        super().__init__(parent)
        title = QLabel("New comparison", self)
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 2.2)
        title.setFont(font)
        title.setEnabled(False)  # the page's heading is quiet, as in Meld

        self.kind_buttons: dict[str, QToolButton] = {}
        group = QButtonGroup(self)
        modes = QHBoxLayout()
        for kind in KINDS:
            b = QToolButton(self)
            b.setText(LABELS[kind])
            b.setCheckable(True)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setIconSize(QSize(44, 44))
            b.setMinimumSize(150, 88)
            # the chosen kind gets an outline, not the loud fill of the default style
            b.setStyleSheet(
                "QToolButton { border: 1px solid palette(mid); border-radius: 5px; padding: 8px; }"
                "QToolButton:hover { background: palette(alternate-base); }"
                "QToolButton:checked { border: 2px solid palette(highlight); background: palette(alternate-base); }"
            )
            group.addButton(b)
            modes.addWidget(b)
            b.clicked.connect(lambda _c=False, k=kind: self.set_kind(k))
            self.kind_buttons[kind] = b
        modes.addStretch(1)

        self.rows = {
            "file": [PathRow(n, False, self) for n in ("First file", "Second file", "Third file")],
            "folder": [PathRow(n, True, self) for n in ("First folder", "Second folder", "Third folder")],
            "repository": [PathRow("Repository or a folder in it", True, self)],
        }
        self.three_way = {
            "file": QCheckBox("3-way comparison", self),
            "folder": QCheckBox("3-way comparison", self),
        }
        self.stack = QStackedWidget(self)
        for kind in KINDS:
            page = QWidget(self.stack)
            box = QVBoxLayout(page)
            box.setContentsMargins(0, 8, 0, 0)
            for row in self.rows[kind]:
                box.addWidget(row)
                row.changed.connect(self._update_buttons)
            if kind in self.three_way:
                box.addWidget(self.three_way[kind])
                self.three_way[kind].toggled.connect(lambda _on, k=kind: self._show_rows(k))
            box.addStretch(1)
            self.stack.addWidget(page)

        self.blank_button = QPushButton("Blank comparison", self)
        self.compare_button = QPushButton("Compare", self)
        self.compare_button.setDefault(True)
        self.blank_button.clicked.connect(self.blank_requested)
        self.compare_button.clicked.connect(self.compare)
        buttons = QHBoxLayout()
        buttons.addWidget(self.blank_button)
        buttons.addStretch(1)
        buttons.addWidget(self.compare_button)

        self.recent_label = QLabel("Recent", self)
        self.recent_label.setEnabled(False)
        self.recent = QListWidget(self)
        self.recent.setMaximumHeight(170)
        self.recent.itemActivated.connect(self._open_recent)
        self.clear_button = QPushButton("Clear list", self)
        self.clear_button.clicked.connect(self._clear_recent)

        column = QVBoxLayout()
        column.addWidget(title)
        column.addLayout(modes)
        column.addWidget(self.stack)
        column.addLayout(buttons)
        column.addSpacing(16)
        column.addWidget(self.recent_label)
        column.addWidget(self.recent)
        column.addWidget(self.clear_button, 0, Qt.AlignmentFlag.AlignRight)
        column.addStretch(1)
        holder = QWidget(self)
        holder.setLayout(column)
        holder.setMaximumWidth(640)
        outer = QHBoxLayout(self)
        outer.addStretch(1)
        outer.addWidget(holder, 4)
        outer.addStretch(1)

        self.kind = "file"
        self._draw_icons()
        self.setAcceptDrops(False)
        self.set_kind("file")
        self.reload_recent()

    def _draw_icons(self) -> None:
        """Large grey icons; redrawn when the colour scheme changes."""
        color = self.palette().color(QPalette.ColorRole.WindowText)
        color.setAlpha(175)
        dpr = self.devicePixelRatioF()
        for kind, button in self.kind_buttons.items():
            button.setIcon(icons.large_icon(ICONS[kind], color, 44, dpr))

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (event.Type.PaletteChange, event.Type.ThemeChange):
            self._draw_icons()

    # -- state ---------------------------------------------------------------

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        self.kind_buttons[kind].setChecked(True)
        self.stack.setCurrentIndex(KINDS.index(kind))
        self._show_rows(kind)

    def _show_rows(self, kind: str) -> None:
        rows = self.rows[kind]
        if kind in self.three_way:
            rows[2].setVisible(self.three_way[kind].isChecked())
        self._update_buttons()

    def active_paths(self) -> list[str]:
        rows = self.rows[self.kind]
        if self.kind in self.three_way and not self.three_way[self.kind].isChecked():
            rows = rows[:2]
        return [r.path() for r in rows]

    def _update_buttons(self) -> None:
        paths = self.active_paths()
        ready = all(paths) if self.kind != "repository" else bool(paths[0])
        self.compare_button.setEnabled(ready)

    def set_paths(self, kind: str, paths: list[str]) -> None:
        self.set_kind(kind)
        rows = self.rows[kind]
        if kind in self.three_way:
            self.three_way[kind].setChecked(len(paths) == 3)
        for row, path in zip(rows, paths):
            row.edit.setText(path)
        self._update_buttons()

    def compare(self) -> None:
        if not self.compare_button.isEnabled():
            return
        paths = self.active_paths()
        if self.kind == "repository":
            self.repository_requested.emit(paths[0])
        else:
            self.compare_requested.emit(paths)

    # -- recent --------------------------------------------------------------

    def reload_recent(self) -> None:
        self.recent.clear()
        items = load_recent()
        for kind, paths in items:
            item = QListWidgetItem(describe(kind, paths))
            item.setToolTip("\n".join(paths))
            item.setData(Qt.ItemDataRole.UserRole, (kind, paths))
            self.recent.addItem(item)
        for w in (self.recent_label, self.recent, self.clear_button):
            w.setVisible(bool(items))

    def _open_recent(self, item: QListWidgetItem) -> None:
        kind, paths = item.data(Qt.ItemDataRole.UserRole)
        self.recent_requested.emit(kind, paths)

    def _clear_recent(self) -> None:
        forget_recent()
        self.reload_recent()
