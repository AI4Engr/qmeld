"""Version control view: the changed files of a repository, as a tree."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QFile, QModelIndex, QProcess, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QFont, QKeySequence, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QStyle,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from qmeld import theme
from qmeld.chrome import style_header
from qmeld.panestatus import PaneHeader
from qmeld._vendor.meld.vc import _vc
from qmeld.dirtree import Node, State
from qmeld.prefs import settings
from qmeld.vctree import DEFAULT_FILTERS, STATE_FILTERS, DiffPlan, VcComparison, prepare_diff

COLUMNS = ("Name", "Status", "Options", "Location")
NODE_ROLE = Qt.ItemDataRole.UserRole + 1
STATE_ROLE = Qt.ItemDataRole.UserRole + 2

FILTER_LABELS = {
    "flatten": "&Flatten",
    "modified": "Show &Modified",
    "normal": "Show &Normal",
    "unknown": "Show &Unversioned",
    "ignored": "Show I&gnored",
}


def load_filters() -> frozenset[str]:
    kept = settings().value("vc/filters", None)
    if kept is None:
        return DEFAULT_FILTERS
    if isinstance(kept, str):  # comma separated; an empty string is "none"
        kept = kept.split(",")
    return frozenset(k for k in kept if k in STATE_FILTERS)


def status_text(state: int) -> str:
    return _vc.Entry.state_names.get(state, "").replace("<b>", "").replace("</b>", "")


class CommitDialog(QDialog):
    """Asks for a commit message."""

    def __init__(self, files: list[str], prefill: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Commit Files")
        self.message = QPlainTextEdit(self)
        self.message.setPlainText(prefill or "")
        self.message.setPlaceholderText("Commit message")
        label = QLabel(f"Commit {len(files)} selected item(s)", self)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Commit")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        self.buttons = buttons
        layout = QVBoxLayout(self)
        layout.addWidget(label)
        layout.addWidget(self.message, 1)
        layout.addWidget(buttons)
        self.resize(480, 300)

    def _accept(self) -> None:
        if self.message.toPlainText().strip():
            self.accept()
        else:
            self.message.setFocus()

    def text(self) -> str:
        return self.message.toPlainText().strip()


class VcView(QWidget):
    #: Emitted with a DiffPlan when a file row is activated.
    open_requested = Signal(object)
    status_changed = Signal(str)
    scan_finished = Signal()
    #: Emitted with the exit code when a version control command finishes.
    command_finished = Signal(int)

    def __init__(self, vc, filters=None, parent=None):
        super().__init__(parent)
        self.vc = vc
        self._persist = filters is None
        self.filters = frozenset(filters) if filters is not None else load_filters()
        self.comparison: VcComparison | None = None
        self.scanning = False
        self._steps = None
        self._expanded_before: set[str] | None = None
        self._selected_before: list[str] = []
        #: id(node) -> its first-column item, for finding a row quickly
        self._item_of: dict[int, QStandardItem] = {}

        self.model = QStandardItemModel(self)
        self.model.setHorizontalHeaderLabels(list(COLUMNS))
        self.tree = QTreeView(self)
        self.tree.setModel(self.model)
        theme.apply_to(self.tree)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setUniformRowHeights(True)
        header = self.tree.header()
        style_header(header)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.activated.connect(lambda _i: self.compare_selection())
        self.location_label = PaneHeader(self, save=False, folder=True)
        self.location_label.label.setText(f"{vc.NAME}: {os.path.abspath(vc.location)}")
        self.location_label.setToolTip(os.path.abspath(vc.location))
        self.status = QLabel("", self)
        self.console = QPlainTextEdit(self)
        self.console.setReadOnly(True)
        self.console.setMaximumHeight(160)
        self.console.hide()
        self._queue: list[tuple[list[str], str, bool]] = []
        self._process: QProcess | None = None
        self.tree.selectionModel().selectionChanged.connect(lambda *_: self._update_actions())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(self.location_label)
        layout.addWidget(self.tree, 1)
        layout.addWidget(self.console)
        layout.addWidget(self.status)

        style = self.style()
        self._dir_icon = style.standardIcon(QStyle.StandardPixmap.SP_DirIcon)
        self._file_icon = style.standardIcon(QStyle.StandardPixmap.SP_FileIcon)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._pump)

        self._make_actions()
        self.refresh()

    # -- actions ------------------------------------------------------------

    def _make_actions(self) -> None:
        self._actions: dict[str, QAction] = {}

        def add(name, text, shortcut, slot):
            act = QAction(text, self)
            if shortcut:
                act.setShortcut(QKeySequence(shortcut))
                act.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            act.triggered.connect(lambda _c=False: slot())
            self.addAction(act)
            self._actions[name] = act

        add("refresh", "&Refresh", "F5", self.refresh)
        add("compare", "&Compare", "Return", self.compare_selection)
        add("next-change", "Next Change", "Alt+Down", lambda: self.goto_change(1))
        add("previous-change", "Previous Change", "Alt+Up", lambda: self.goto_change(-1))
        add("expand-all", "&Expand All", "", self.tree.expandAll)
        add("collapse-all", "Co&llapse All", "", self.collapse_all)
        for name, text, slot in (
            ("add", "&Add", self.add),
            ("unstage", "&Unstage", self.unstage),
            ("commit", "Co&mmit…", self.commit),
            ("remove", "&Remove from Version Control", self.remove),
            ("revert", "Re&vert", self.revert),
            ("resolve", "Mark as Resol&ved", self.resolve),
            ("update", "Update (&Pull)", self.update_repo),
            ("push", "Pu&sh", self.push),
            ("delete-locally", "&Delete Locally", self.delete_locally),
        ):
            add(f"vc-{name}", text, "", slot)
        add("clear-console", "Clear Console", "", self.console.clear)
        for key, text in FILTER_LABELS.items():
            act = QAction(text, self)
            act.setCheckable(True)
            act.setChecked(key in self.filters)
            act.toggled.connect(lambda on, k=key: self.set_filter(k, on))
            self._actions[f"filter-{key}"] = act

    def action(self, name: str) -> QAction:
        return self._actions[name]

    def valid_actions(self) -> set[str]:
        states = {
            n.entries[0].path: int(n.entries[0].state)
            for n in self.selected_nodes()
            if n.kind == Node.ITEM
        }
        return set(self.vc.get_valid_actions(states)) if states else set()

    def _update_actions(self) -> None:
        if "vc-add" not in self._actions:
            return
        valid = self.valid_actions()
        paths = self.selected_paths()
        for name in ("add", "unstage", "commit", "remove", "revert", "update", "push"):
            self._actions[f"vc-{name}"].setEnabled(name in valid)
        # update and push do not depend on the selection
        for name in ("update", "push"):
            self._actions[f"vc-{name}"].setEnabled(True)
        self._actions["vc-resolve"].setEnabled("resolve" in valid)
        self._actions["vc-delete-locally"].setEnabled(
            bool(paths) and os.path.abspath(self.vc.root) not in map(os.path.abspath, paths)
        )
        self._actions["compare"].setEnabled("compare" in valid)

    def set_filter(self, key: str, on: bool) -> None:
        new = (self.filters | {key}) if on else (self.filters - {key})
        if new == self.filters:
            return
        self.filters = frozenset(new)
        if self._persist:
            settings().setValue("vc/filters", ",".join(sorted(self.filters)))
        self.refresh()

    # -- scanning -----------------------------------------------------------

    def refresh(self, path: str | None = None) -> None:
        """Ask the version control program again and rebuild the tree.

        With ``path`` only that file's state is re-read (after it was saved).
        """
        self._timer.stop()
        if self.comparison is not None and not self.scanning:
            self._expanded_before = {
                n.entries[0].path for n in self.comparison.rows() if n.kind == Node.ITEM and self.is_expanded(n)
            }
            self._selected_before = [n.entries[0].path for n in self.selected_nodes() if n.kind == Node.ITEM]
        self.comparison = VcComparison(self.vc, self.filters)
        if path is not None:
            self.vc.refresh_vc_state(path)
        self._steps = self.comparison.scan(refresh=path is None)
        self.scanning = True
        self.status.setText("Scanning…")
        self.status_changed.emit("Scanning…")
        self._timer.start()

    def scan_now(self) -> None:
        self._timer.stop()
        while self.scanning:
            self._pump(budget=None)

    def _pump(self, budget: float | None = 0.03) -> None:
        if not self.scanning:
            return
        deadline = None if budget is None else time.monotonic() + budget
        try:
            while deadline is None or time.monotonic() < deadline:
                self.status.setText(next(self._steps))
        except StopIteration:
            self._finish_scan()
            return
        self._timer.start()

    def _finish_scan(self) -> None:
        self.scanning = False
        self._steps = None
        self._item_of.clear()
        self.model.removeRows(0, self.model.rowCount())
        self._append(self.model.invisibleRootItem(), self.comparison.root)
        first = self._expanded_before is None
        wanted = self._expanded_before or set()
        for node in self.comparison.rows():
            if node.kind == Node.ITEM and node.children:
                if node.expand if first else node.entries[0].path in wanted:
                    self.expand_with_ancestors(node)
        self.tree.setExpanded(self.model.index(0, 0), True)
        sel = self.tree.selectionModel()
        sel.clearSelection()
        for path in self._selected_before:
            node = self.comparison.find(path)
            index = self.index_for(node) if node else None
            if index is not None:
                sel.select(index, sel.SelectionFlag.Select | sel.SelectionFlag.Rows)
        self._selected_before = []
        self._update_actions()
        count = sum(1 for n in self.comparison.rows() if n.kind == Node.ITEM and not n.is_dir)
        self.status.setText(f"{count} file(s) shown" if count else "No changes to show")
        self.status_changed.emit(self.status.text())
        self.scan_finished.emit()

    # -- model --------------------------------------------------------------

    def _append(self, parent_item: QStandardItem, node: Node) -> None:
        cells = self._cells(node)
        cells[0].setData(node, NODE_ROLE)
        self._item_of[id(node)] = cells[0]
        parent_item.appendRow(cells)
        for child in node.children:
            self._append(cells[0], child)

    def _cells(self, node: Node) -> list[QStandardItem]:
        name, status, extra, location = (QStandardItem() for _ in range(4))
        entry = node.entries[0]
        font = QFont(self.font())
        if node.kind == Node.EMPTY:
            name.setText(node.message)
            state = State.EMPTY
        elif node.kind == Node.ERROR:
            name.setText(node.message)
            state = State.ERROR
        else:
            state = entry.state
            name.setText(os.path.basename(entry.path) or entry.path if node.parent else self._root_text(entry))
            name.setIcon(self._dir_icon if entry.is_dir else self._file_icon)
            status.setText(status_text(int(state)))
            extra.setText(entry.meta)
            name.setToolTip(entry.path)
            if node.parent is not None and self.comparison.flattened:
                folder = os.path.relpath(os.path.dirname(entry.path), self.comparison.location)
                location.setText("" if folder == "." else folder)
        bg, fg = vc_colors(state, self.tree.palette().base().color())
        font.setItalic(state in (State.NONE, State.IGNORED, State.EMPTY))
        font.setStrikeOut(state in (State.REMOVED, State.MISSING))
        for item in (name, status, extra, location):
            item.setEditable(False)
            item.setData(int(state), STATE_ROLE)
            item.setFont(font)
            if bg is not None:
                item.setBackground(QBrush(bg))
            if fg is not None:
                item.setForeground(QBrush(fg))
        return [name, status, extra, location]

    def apply_theme(self) -> None:
        theme.apply_to(self.tree)
        theme.recolor_items(
            self.model, STATE_ROLE, lambda state, b: vc_colors(State(state), b), self.tree.palette().base().color()
        )

    @staticmethod
    def _root_text(entry) -> str:
        return os.path.basename(entry.path.rstrip("/\\")) or entry.path

    # -- lookups ------------------------------------------------------------

    def node_at(self, index: QModelIndex) -> Node | None:
        return index.siblingAtColumn(0).data(NODE_ROLE) if index.isValid() else None

    def index_for(self, node: Node) -> QModelIndex | None:
        item = self._item_of.get(id(node))
        if item is None or item.data(NODE_ROLE) is not node:
            return None
        return item.index()

    def is_expanded(self, node: Node) -> bool:
        index = self.index_for(node)
        return bool(index and self.tree.isExpanded(index))

    def expand_with_ancestors(self, node: Node) -> None:
        n = node
        while n is not None:
            index = self.index_for(n)
            if index is not None:
                self.tree.setExpanded(index, True)
            n = n.parent

    def selected_nodes(self) -> list[Node]:
        nodes = [self.node_at(i) for i in self.tree.selectionModel().selectedRows(0)]
        return [n for n in nodes if n is not None]

    def selected_paths(self) -> list[str]:
        return [n.entries[0].path for n in self.selected_nodes() if n.kind == Node.ITEM]

    def current_node(self) -> Node | None:
        return self.node_at(self.tree.currentIndex())

    def select_node(self, node: Node) -> None:
        index = self.index_for(node)
        if index is not None:
            self.tree.setCurrentIndex(index)

    # -- user actions -------------------------------------------------------

    def collapse_all(self) -> None:
        self.tree.collapseAll()
        self.tree.setExpanded(self.model.index(0, 0), True)

    def compare_selection(self) -> None:
        node = self.current_node()
        if node is None or node.kind != Node.ITEM:
            return
        entry = node.entries[0]
        if entry.is_dir:
            index = self.index_for(node)
            if index is not None:
                self.tree.setExpanded(index, not self.tree.isExpanded(index))
            return
        if entry.state in (State.NONE, State.IGNORED):
            return  # nothing in the repository to compare with
        self.open_requested.emit(entry.path)

    def plan_for(self, path: str, **kw) -> DiffPlan:
        return prepare_diff(self.vc, path, **kw)

    def goto_change(self, direction: int) -> bool:
        """Select the next (1) or previous (-1) row that is changed."""
        if self.comparison is None or self.scanning:
            return False
        rows = list(self.comparison.rows())
        order = {id(n): i for i, n in enumerate(rows)}
        here = order.get(id(self.current_node()), -1 if direction > 0 else len(rows))
        pool = [
            n
            for n in rows
            if n.kind == Node.ITEM and not n.is_dir
            and n.entries[0].state not in (State.NORMAL, State.NONE, State.IGNORED)
            and (order[id(n)] - here) * direction > 0
        ]
        if not pool:
            return False
        target = min(pool, key=lambda n: abs(order[id(n)] - here))
        self.expand_with_ancestors(target.parent) if target.parent else None
        self.select_node(target)
        index = self.index_for(target)
        if index is not None:
            self.tree.scrollTo(index)
        return True

    # -- version control commands -------------------------------------------

    def _confirm(self, title: str, text: str, button: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Warning, title, text, parent=self)
        ok = box.addButton(button, QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is ok

    def _ask_commit_message(self, files: list[str]) -> str | None:
        dialog = CommitDialog(files, self.vc.get_commit_message_prefill() or "", self)
        return dialog.text() if dialog.exec() else None

    def runner(self, command: list[str], files: list[str], refresh: bool, working_dir: str) -> None:
        """What the vendored ``Vc`` methods call to run a command (queued)."""
        args = [*command, *(os.path.relpath(f, working_dir) for f in files)]
        self._queue.append((args, working_dir, refresh))
        if self._process is None:
            self._start_next()

    def _write(self, text: str) -> None:
        if text:
            self.console.show()
            self.console.moveCursor(self.console.textCursor().MoveOperation.End)
            self.console.insertPlainText(text)

    def _start_next(self) -> None:
        if not self._queue:
            return
        args, working_dir, refresh = self._queue.pop(0)
        self._write(" ".join(f'"{a}"' if " " in a else a for a in args) + f"  (in {working_dir})\n")
        proc = QProcess(self)
        proc.setWorkingDirectory(working_dir)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.readyReadStandardOutput.connect(
            lambda p=proc: self._write(bytes(p.readAllStandardOutput()).decode("utf-8", "replace"))
        )
        proc.finished.connect(lambda code, _status, p=proc, r=refresh: self._finished(p, code, r))
        proc.errorOccurred.connect(lambda err, p=proc, r=refresh: self._failed(p, err, r))
        self._process = proc
        proc.start(args[0], args[1:])

    def _finished(self, proc: QProcess, code: int, refresh: bool) -> None:
        if proc is not self._process:
            return
        self._write(bytes(proc.readAllStandardOutput()).decode("utf-8", "replace"))
        self._process = None
        proc.deleteLater()
        if code:
            self._write(f"(exit status {code})\n")
        self._write("\n")
        if refresh and not self._queue:
            self.refresh()
        self.command_finished.emit(code)
        self._start_next()

    def _failed(self, proc: QProcess, error, refresh: bool) -> None:
        if error == QProcess.ProcessError.FailedToStart and proc is self._process:
            self._write(f"Could not run the command: {proc.errorString()}\n")
            self._finished(proc, 127, refresh)

    def busy(self) -> bool:
        return self._process is not None or bool(self._queue)

    def add(self) -> None:
        self.vc.add(self.runner, self.selected_paths())

    def unstage(self) -> None:
        self.vc.unstage(self.runner, self.selected_paths())

    def resolve(self) -> None:
        self.vc.resolve(self.runner, self.selected_paths())

    def revert(self) -> None:
        paths = self.selected_paths()
        if paths and self._confirm(
            "Revert changes?",
            "The changes to the selected files will be lost.",
            "&Revert",
        ):
            self.vc.revert(self.runner, paths)

    def remove(self) -> None:
        paths = self.selected_paths()
        if any(os.path.isdir(p) for p in paths) and not self._confirm(
            "Remove folder and all its files?",
            "This will remove all selected files and folders, and all files "
            "within any selected folders, from version control.",
            "&Remove",
        ):
            return
        self.vc.remove(self.runner, paths)

    def commit(self) -> None:
        paths = self.selected_paths()
        message = self._ask_commit_message(paths)
        if message:
            self.vc.commit(self.runner, paths, message)

    def update_repo(self) -> None:
        self.vc.update(self.runner)

    def push(self) -> None:
        if self._confirm("Push local commits to remote?", "The commits in your branch will be pushed to the remote repository.", "&Push"):
            self.vc.push(self.runner)

    def delete_locally(self) -> None:
        paths = self.selected_paths()
        # A selected folder takes its selected contents with it.
        norm = [os.path.normcase(os.path.abspath(p)) for p in paths]
        paths = [
            p
            for p, n in zip(paths, norm)
            if not any(n != o and n.startswith(o + os.sep) for o in norm)
        ]
        if not paths:
            return
        for path in paths:
            if QFile.moveToTrash(path):
                continue
            if not self._confirm(
                f"Cannot move “{os.path.basename(path)}” to the trash",
                f"Delete {path} permanently?",
                "&Delete",
            ):
                break
            try:
                if os.path.isdir(path) and not os.path.islink(path):
                    import shutil

                    shutil.rmtree(path)
                else:
                    os.remove(path)
            except OSError as err:
                QMessageBox.warning(self, f"Error deleting {path}", str(err))
                break
        self.refresh()

    def sizeHint(self) -> QSize:
        return QSize(900, 600)


def vc_colors(state: State, base: QColor):
    """(background, foreground) for a version control state."""
    colors = theme.chunk_colors(base)
    if state == State.NEW:
        return colors["insert"].fill, None
    if state in (State.MODIFIED, State.RENAMED):
        return colors["replace"].fill, None
    if state in (State.CONFLICT, State.ERROR):
        return colors["conflict"].fill, None
    if state in (State.REMOVED, State.MISSING):
        return None, QColor("#999999")
    if state in (State.NONE, State.IGNORED, State.EMPTY):
        return None, QColor("#888888")
    return None, None
