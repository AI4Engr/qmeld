"""Folder comparison view: one tree per folder, rows lined up across them.

All the trees show the same ``QStandardItemModel``; each hides the columns of
the other panes. Selection, expansion and scrolling are kept in step, so a
row is one file (or folder) seen in every pane.
"""
from __future__ import annotations

import os
import shutil
from datetime import datetime

from PySide6.QtCore import QFile, QFileSystemWatcher, QModelIndex, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QFont, QKeySequence, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QStyle,
    QTreeView,
    QWidget,
)

from qmeld import theme
from qmeld.chrome import style_header
from qmeld.panestatus import PaneHeader
from qmeld._vendor.meld import misc
from qmeld.prefs import load_scan_options, save_scan_options
from qmeld.dirtree import STATUS_FILTER_STATES, DirComparison, Node, ScanOptions, State

COLUMNS = ("Name", "Size", "Modification time")
NODE_ROLE = Qt.ItemDataRole.UserRole + 1
STATE_ROLE = Qt.ItemDataRole.UserRole + 2


def format_size(size: int) -> str:
    if size < 0:
        return ""
    if size < 1024:
        return f"{size} B"
    value = float(size)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}"
    return ""


def format_time(mtime: float) -> str:
    if mtime <= -2147483648:
        return ""
    try:
        return datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
    except (OverflowError, OSError, ValueError):
        return ""


def copy_item(dst: QStandardItem, src: QStandardItem) -> None:
    """Make ``dst`` look like ``src`` (text, icon, colours, font, tooltip)."""
    dst.setText(src.text())
    dst.setIcon(src.icon())
    dst.setBackground(src.background())
    dst.setForeground(src.foreground())
    dst.setFont(src.font())
    dst.setToolTip(src.toolTip())
    dst.setTextAlignment(src.textAlignment())


class DirView(QWidget):
    #: Emitted with one path per pane when a file row is activated; a file
    #: that does not exist yet is compared as empty.
    open_requested = Signal(list)
    #: Progress and result text for the status line.
    status_changed = Signal(str)
    #: Emitted when a scan has finished and the rows are in place.
    scan_finished = Signal()

    def __init__(
        self,
        roots: list[str],
        options: ScanOptions | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.roots = [os.path.abspath(r) for r in roots]
        self.num_panes = len(roots)
        #: Options given by the caller are used as they are; otherwise the saved
        #: ones are used, and changes are saved.
        self._persist = options is None
        self.options = options or load_scan_options()
        self.comparison: DirComparison | None = None
        self.focus_pane = 0
        self.scanning = False
        self._steps = None
        self._expanded_before: set[str] | None = None
        self._start_watching()
        self._selected_before: list[str] = []
        self._syncing = False
        #: id(node) -> its first-column item, for finding a row quickly
        self._item_of: dict[int, QStandardItem] = {}

        self.model = QStandardItemModel(self)
        self.model.setHorizontalHeaderLabels(list(COLUMNS) * self.num_panes)
        self._labels = [PaneHeader(self, save=False, folder=True) for _ in self.roots]
        self.views: list[QTreeView] = []
        for i in range(self.num_panes):
            self.views.append(self._make_view(i))
        self.apply_theme()
        self.status = QLabel("", self)
        self.views[0].selectionModel().selectionChanged.connect(
            lambda *_: self._update_actions()
        )

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(2)
        for i in range(self.num_panes):
            self._labels[i].label.setText(self.roots[i])
            self._labels[i].setToolTip(self.roots[i])
            grid.addWidget(self._labels[i], 0, i)
            grid.addWidget(self.views[i], 1, i)
            grid.setColumnStretch(i, 1)
        self.stop_button = QPushButton("Stop", self)
        self.stop_button.setToolTip("Stop scanning and show what was compared so far (Esc)")
        self.stop_button.clicked.connect(self.stop_scan)
        self.stop_button.hide()
        bottom = QHBoxLayout()
        bottom.setContentsMargins(4, 0, 4, 2)
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.stop_button)
        grid.addLayout(bottom, 2, 0, 1, self.num_panes)
        #: Set when the last scan was stopped before it finished.
        self.scan_stopped = False

        style = self.style()
        self._dir_icon = style.standardIcon(QStyle.StandardPixmap.SP_DirIcon)
        self._file_icon = style.standardIcon(QStyle.StandardPixmap.SP_FileIcon)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._pump)

        self._make_actions()
        self.refresh()

    # -- construction -------------------------------------------------------

    def _make_view(self, pane: int) -> QTreeView:
        view = QTreeView(self)
        view.setModel(self.model)
        if pane:
            # One selection for all the panes.
            first = self.views[0]
            old = view.selectionModel()
            view.setSelectionModel(first.selectionModel())
            old.deleteLater()
        view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        view.setUniformRowHeights(True)
        view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setAlternatingRowColors(False)
        view.setExpandsOnDoubleClick(True)
        base = 3 * pane
        for col in range(self.model.columnCount()):
            view.setColumnHidden(col, not base <= col < base + 3)
        view.setTreePosition(base)
        header = view.header()
        style_header(header)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(base, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(base + 1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(base + 2, QHeaderView.ResizeMode.ResizeToContents)
        view.activated.connect(self._on_activated)
        view.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        view.expanded.connect(lambda idx, v=view: self._on_expansion(v, idx, True))
        view.collapsed.connect(lambda idx, v=view: self._on_expansion(v, idx, False))
        view.installEventFilter(self)
        if pane != self.num_panes - 1:
            view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.verticalScrollBar().valueChanged.connect(
            lambda value, v=view: self._on_scroll(v, value)
        )
        return view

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
        add("stop", "&Stop Scanning", "Escape", self.stop_scan)
        add("compare", "&Compare", "Return", self.activate_selection)
        add("next-change", "Next Change", "Alt+Down", lambda: self.goto_change(1))
        add("previous-change", "Previous Change", "Alt+Up", lambda: self.goto_change(-1))
        add("expand-all", "&Expand All", "", self.expand_all)
        add("collapse-all", "Co&llapse All", "", self.collapse_all)
        add("copy-left", "Copy to &Left", "Alt+Left", lambda: self.copy_selected(-1))
        add("copy-right", "Copy to &Right", "Alt+Right", lambda: self.copy_selected(1))
        add("delete", "&Delete Selected", "Delete", self.delete_selected)

        def check(name, text, checked, slot):
            act = QAction(text, self)
            act.setCheckable(True)
            act.setChecked(checked)
            act.toggled.connect(slot)
            self._actions[name] = act
            return act

        opts = self.options
        for kind, label in (("same", "Show &Same"), ("modified", "Show &Modified"), ("new", "Show &New")):
            states = STATUS_FILTER_STATES[kind]
            check(
                f"show-{kind}", label, bool(states & set(opts.state_filters)),
                lambda on, k=kind: self.set_status_filter(k, on),
            )
        check("ignore-case", "Ignore Filename &Case", opts.ignore_case,
              lambda on: self.set_option("ignore_case", on))
        check("ignore-symlinks", "Ignore &Symbolic Links", opts.ignore_symlinks,
              lambda on: self.set_option("ignore_symlinks", on))
        check("shallow", "Compare by Size and &Time Only", opts.shallow_comparison,
              lambda on: self.set_option("shallow_comparison", on))
        check("ignore-blank-lines", "Ignore &Blank Lines", opts.ignore_blank_lines,
              lambda on: self.set_option("ignore_blank_lines", on))
        self._make_filter_actions()
        for v in self.views:
            for name in ("compare", "copy-left", "copy-right", "delete", "refresh"):
                v.addAction(self._actions[name])
        self._update_actions()

    def _make_filter_actions(self) -> None:
        opts = self.options
        self.name_filter_actions = [self._filter_action(f, "name") for f in opts.name_filters]
        self.text_filter_actions = [self._filter_action(f, "text") for f in opts.text_filters]

    def reload_filters(self) -> None:
        """Use the filters saved in the preferences (after they were edited).

        A view given explicit options keeps them.
        """
        from qmeld.prefs import load_filters

        if not self._persist:
            return
        for act in (*self.name_filter_actions, *self.text_filter_actions):
            act.deleteLater()
        self.options.name_filters = load_filters("name")
        self.options.text_filters = load_filters("text")
        self._make_filter_actions()
        self.refresh()

    def _filter_action(self, entry, kind: str) -> QAction:
        act = QAction(entry.label, self)
        act.setCheckable(True)
        act.setChecked(entry.active)

        def toggled(on: bool) -> None:
            entry.active = on
            self._options_changed()

        act.toggled.connect(toggled)
        return act

    def set_option(self, name: str, value) -> None:
        if getattr(self.options, name) != value:
            setattr(self.options, name, value)
            self._options_changed()

    def _options_changed(self) -> None:
        if self._persist:
            save_scan_options(self.options)
        self.refresh()

    def set_status_filter(self, kind: str, on: bool) -> None:
        """Show or hide rows of one kind: "same", "modified" or "new"."""
        states = set(self.options.state_filters)
        if on:
            states |= STATUS_FILTER_STATES[kind]
        else:
            states -= STATUS_FILTER_STATES[kind]
        self.set_option("state_filters", frozenset(states))

    def action(self, name: str) -> QAction:
        return self._actions[name]

    # -- events -------------------------------------------------------------

    def eventFilter(self, obj, event):
        if event.type() == event.Type.FocusIn and obj in self.views:
            self.focus_pane = self.views.index(obj)
            self._update_actions()
        return super().eventFilter(obj, event)

    def _on_scroll(self, source: QTreeView, value: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            for v in self.views:
                if v is not source:
                    v.verticalScrollBar().setValue(value)
        finally:
            self._syncing = False

    def _on_expansion(self, source: QTreeView, index: QModelIndex, expanded: bool) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            index = index.siblingAtColumn(0)
            for v in self.views:
                if v is not source:
                    v.setExpanded(index, expanded)
        finally:
            self._syncing = False
        self._sync_watched()

    # -- watching the folders on show ----------------------------------------

    #: Wait this long after the last change before scanning again.
    WATCH_DELAY_MS = 1000
    #: Never watch more folders than this (inotify has a limit per user).
    WATCH_LIMIT = 400

    def _start_watching(self) -> None:
        self._watcher = QFileSystemWatcher(self)
        self._watch_timer = QTimer(self)
        self._watch_timer.setSingleShot(True)
        self._watch_timer.setInterval(self.WATCH_DELAY_MS)
        self._watch_timer.timeout.connect(self._folders_settled)
        self._watcher.directoryChanged.connect(lambda _p: self._watch_timer.start())
        self._watcher.fileChanged.connect(lambda _p: self._watch_timer.start())

    def _sync_watched(self) -> None:
        """Watch the roots, the folders that are open and the files shown in them:
        what is on screen, not the whole tree. A folder reports files added or
        removed; a file reports its own changes."""
        if self.comparison is None:
            return
        wanted = {r for r in self.roots if os.path.isdir(r)}
        for node in self.comparison.rows():
            if len(wanted) >= self.WATCH_LIMIT:
                break
            parent = node.parent
            shown = parent is None or parent.parent is None or self.is_expanded(parent)
            if not shown or node.kind != Node.ITEM:
                continue
            if node.is_dir:
                if self.is_expanded(node):
                    wanted.update(e.path for e in node.entries if e.is_dir and e.exists)
            else:
                wanted.update(e.path for e in node.entries if e.exists)
        have = set(self._watcher.directories()) | set(self._watcher.files())
        if have - wanted:
            self._watcher.removePaths(list(have - wanted))
        new = [p for p in wanted - have if os.path.exists(p)]
        if new:
            self._watcher.addPaths(new)

    def _folders_settled(self) -> None:
        if self.scanning:  # try again when the scan in progress is over
            self._watch_timer.start()
            return
        self.refresh()

    def _on_activated(self, index: QModelIndex) -> None:
        node = self.node_at(index)
        if node is not None and node.kind == Node.ITEM and not node.is_dir:
            self.open_node(node)

    def _update_actions(self) -> None:
        if "copy-left" not in self._actions:
            return
        selected = bool(self.selected_nodes()) if self.views else False
        self._actions["copy-left"].setEnabled(selected and self.focus_pane > 0)
        self._actions["copy-right"].setEnabled(selected and self.focus_pane < self.num_panes - 1)
        self._actions["delete"].setEnabled(selected)

    # -- scanning -----------------------------------------------------------

    def refresh(self) -> None:
        """Scan again, keeping which folders are open and what is selected."""
        self._timer.stop()
        if self.comparison is not None and not self.scanning:
            self._expanded_before = {
                n.relative_path()
                for n in self.comparison.rows()
                if n.kind == Node.ITEM and self.is_expanded(n)
            }
            self._selected_before = [
                n.relative_path() for n in self.selected_nodes() if n.kind == Node.ITEM
            ]
        self.comparison = DirComparison(self.roots, self.options)
        self._steps = self.comparison.scan()
        self.scanning = True
        self.scan_stopped = False
        self.stop_button.show()
        self.status_changed.emit("Scanning…")
        self.status.setText("Scanning…")
        self._timer.start()

    def scan_now(self) -> None:
        """Finish the current scan synchronously (for tests and scripts)."""
        self._timer.stop()
        while self.scanning:
            self._pump(budget=None)

    def _pump(self, budget: float | None = 0.03) -> None:
        if not self.scanning:
            return
        import time

        deadline = None if budget is None else time.monotonic() + budget
        try:
            while deadline is None or time.monotonic() < deadline:
                text = next(self._steps)
                self.status.setText(text)
        except StopIteration:
            self._finish_scan()
            return
        self._timer.start()

    def stop_scan(self) -> None:
        """Give up on the rest of the scan and show what was compared so far."""
        if not self.scanning:
            return
        self._timer.stop()
        if self._steps is not None:
            self._steps.close()
        self.scan_stopped = True
        self.comparison.update_state(self.comparison.root)
        self._finish_scan()

    def _finish_scan(self) -> None:
        self.scanning = False
        self._steps = None
        self.stop_button.hide()
        self._populate()
        self._sync_watched()
        self.scan_finished.emit()

    def _populate(self) -> None:
        cmp = self.comparison
        self._item_of.clear()
        self.model.removeRows(0, self.model.rowCount())
        self._append(self.model.invisibleRootItem(), cmp.root)
        top = self.model.index(0, 0)
        self._syncing = True
        try:
            first = self._expanded_before is None
            wanted = self._expanded_before or set()
            for node in cmp.rows():
                if node.kind != Node.ITEM or not node.children:
                    continue
                if node.expand if first else node.relative_path() in wanted:
                    self._expand_with_ancestors(node)
            for v in self.views:
                v.setExpanded(top, True)
        finally:
            self._syncing = False
        self._restore_selection()
        self._update_actions()
        for v in self.views:
            v.update()
        self._set_final_status()

    def patch_text(self, context: int = 3, style: str = "unified") -> tuple[str, list[str]] | None:
        """A patch from the first folder to the second (two folders, scan finished);
        None otherwise. Also the names of files that were left out."""
        if self.comparison is None or self.scanning or self.num_panes != 2:
            return None
        from qmeld import patch

        return patch.folder_patch(self.comparison, context, style)

    def report_html(self, only_differences: bool = False) -> str | None:
        """The finished comparison as an HTML page; None while it is still scanning."""
        if self.comparison is None or self.scanning:
            return None
        from qmeld import report

        return report.folder_report(self.comparison, only_differences=only_differences)

    PANE_NAMES = {2: ("left", "right"), 3: ("left", "middle", "right")}

    def summary_counts(self) -> dict:
        """Counts of the files shown: total, modified, only in one pane, errors."""
        counts = {"files": 0, "modified": 0, "errors": 0, "only": [0] * self.num_panes}
        for r in self.comparison.rows():
            if r.kind == Node.ERROR:
                counts["errors"] += 1
                continue
            if r.kind != Node.ITEM or r.is_dir:
                continue
            counts["files"] += 1
            present = [e.exists for e in r.entries]
            if sum(present) == 1:
                counts["only"][present.index(True)] += 1
            elif r.state == State.MODIFIED:
                counts["modified"] += 1
            elif r.state == State.ERROR:
                counts["errors"] += 1
        return counts

    def summary_text(self) -> str:
        """"127 files · 18 modified · 6 left only"; what the filters let through."""
        c = self.summary_counts()
        names = self.PANE_NAMES[self.num_panes]
        parts = [f"{c['files']} file{'s' if c['files'] != 1 else ''}"]
        if c["modified"]:
            parts.append(f"{c['modified']} modified")
        parts += [f"{n} {names[i]} only" for i, n in enumerate(c["only"]) if n]
        if c["errors"]:
            parts.append(f"{c['errors']} error{'s' if c['errors'] != 1 else ''}")
        return " · ".join(parts)

    def _set_final_status(self) -> None:
        cmp = self.comparison
        n_problems = len(cmp.problems)
        if cmp.identical() and not n_problems and not self.scan_stopped:
            text = "Folders are identical"
        else:
            text = self.summary_text()
        if n_problems:
            text += f" — {n_problems} name problem(s)"
        if self.scan_stopped:
            text = f"Stopped: {text}. Folders not reached are shown empty; F5 scans again"
        self.status.setText(text)
        self.status_changed.emit(text)

    def _restore_selection(self) -> None:
        sel = self.views[0].selectionModel()
        sel.clearSelection()
        for rel in self._selected_before:
            node = self.comparison.find(rel)
            index = self.index_for(node) if node else None
            if index is not None:
                self.views[0].selectionModel().select(
                    index,
                    sel.SelectionFlag.Select | sel.SelectionFlag.Rows,
                )
        self._selected_before = []

    # -- model --------------------------------------------------------------

    def _append(self, parent_item: QStandardItem, node: Node) -> None:
        items = []
        for pane in range(self.num_panes):
            items.extend(self._cells(node, pane))
        items[0].setData(node, NODE_ROLE)
        self._item_of[id(node)] = items[0]
        parent_item.appendRow(items)
        for child in node.children:
            self._append(items[0], child)

    def _cells(self, node: Node, pane: int) -> list[QStandardItem]:
        entry = node.entries[pane]
        name, size, mtime = QStandardItem(), QStandardItem(), QStandardItem()
        italic = False
        if node.kind == Node.EMPTY:
            name.setText(node.message)
            italic = True
            state = State.EMPTY
        elif node.kind == Node.ERROR:
            state = State.ERROR if pane == node.pane else State.NONEXIST
            if pane == node.pane:
                name.setText(node.message)
        else:
            state = entry.state
            if entry.exists:
                name.setText(entry.name if node.parent else os.path.basename(entry.path) or entry.path)
                name.setIcon(self._dir_icon if entry.is_dir else self._file_icon)
                if not entry.is_dir:
                    size.setText(format_size(entry.size))
                mtime.setText(format_time(entry.mtime))
            else:
                italic = True
        size.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        base = self.views[0].palette().base().color()
        bg, fg = self._colors_for(state, base)
        for item in (name, size, mtime):
            item.setEditable(False)
            item.setData(int(state), STATE_ROLE)
            if bg is not None:
                item.setBackground(QBrush(bg))
            if fg is not None:
                item.setForeground(QBrush(fg))
            if italic:
                font = QFont(self.font())
                font.setItalic(True)
                item.setFont(font)
        name.setToolTip(entry.path if entry.exists else "")
        return [name, size, mtime]

    @staticmethod
    def _colors_for(state: State, base: QColor):
        """(background, foreground) for a cell, from the diff colours."""
        colors = theme.chunk_colors(base)
        dark = theme.is_dark(base)
        if state == State.NEW:
            return colors["insert"].fill, None
        if state == State.MODIFIED:
            return colors["replace"].fill, None
        if state in (State.ERROR, State.CONFLICT):
            return colors["conflict"].fill, None
        if state == State.NONEXIST:
            return base.lighter(125) if dark else base.darker(106), None
        if state in (State.NOCHANGE, State.EMPTY):
            return None, QColor("#888888")
        return None, None

    def apply_theme(self) -> None:
        """Colours of the chosen theme, for the tree and the rows already shown."""
        for v in self.views:
            theme.apply_to(v)
        base = self.views[0].palette().base().color()
        theme.recolor_items(
            self.model, STATE_ROLE, lambda state, b: self._colors_for(State(state), b), base
        )

    def update_node(self, node: Node) -> None:
        """Re-read one row from disk and redraw it (after a file changed)."""
        self.comparison.update_state(node)
        index = self.index_for(node)
        if index is None:
            return
        parent_item = self.model.itemFromIndex(index.parent()) or self.model.invisibleRootItem()
        row = index.row()
        # Change the cells in place so selection and open folders stay as they are.
        for pane in range(self.num_panes):
            for j, new in enumerate(self._cells(node, pane)):
                copy_item(parent_item.child(row, 3 * pane + j), new)

    def update_paths(self, paths: list[str | None]) -> None:
        """Refresh the row whose files are ``paths`` (as given to open_requested)."""
        if self.comparison is None or self.scanning:
            return
        for node in self.comparison.rows():
            if node.kind == Node.ITEM and [e.path for e in node.entries] == list(paths):
                self.update_node(node)
                return

    # -- lookups ------------------------------------------------------------

    def node_at(self, index: QModelIndex) -> Node | None:
        if not index.isValid():
            return None
        return index.siblingAtColumn(0).data(NODE_ROLE)

    def index_for(self, node: Node) -> QModelIndex | None:
        """The model index (column 0) of a row, found by walking its path."""
        item = self._item_of.get(id(node))
        if item is None or item.data(NODE_ROLE) is not node:
            return None
        return item.index()

    def is_expanded(self, node: Node) -> bool:
        index = self.index_for(node)
        return bool(index and self.views[0].isExpanded(index))

    def _expand_with_ancestors(self, node: Node) -> None:
        n = node
        while n is not None:
            index = self.index_for(n)
            if index is not None:
                for v in self.views:
                    v.setExpanded(index, True)
            n = n.parent

    def selected_nodes(self) -> list[Node]:
        rows = self.views[0].selectionModel().selectedRows(0)
        nodes = [self.node_at(i) for i in rows]
        return [n for n in nodes if n is not None]

    def current_node(self) -> Node | None:
        return self.node_at(self.views[0].currentIndex())

    def select_node(self, node: Node) -> None:
        index = self.index_for(node)
        if index is not None:
            self.views[0].setCurrentIndex(index)

    # -- user actions -------------------------------------------------------

    def expand_all(self) -> None:
        for v in self.views:
            v.expandAll()

    def collapse_all(self) -> None:
        for v in self.views:
            v.collapseAll()
        top = self.model.index(0, 0)
        for v in self.views:
            v.setExpanded(top, True)

    def goto_change(self, direction: int) -> bool:
        """Select the next (1) or previous (-1) row that differs.

        Folders on the way are opened. Returns False if there is none.
        """
        if self.comparison is None or self.scanning:
            return False
        rows = [
            n
            for n in self.comparison.rows()
            if n.kind == Node.ERROR
            or (n.kind == Node.ITEM and not n.is_dir and n.state not in (State.NORMAL, State.NOCHANGE))
        ]
        current = self.current_node()
        order = {id(n): i for i, n in enumerate(self.comparison.rows())}
        here = order.get(id(current), -1 if direction > 0 else len(order))
        candidates = [n for n in rows if (order[id(n)] - here) * direction > 0]
        if not candidates:
            return False
        target = min(candidates, key=lambda n: abs(order[id(n)] - here))
        parent = target.parent
        while parent is not None:
            index = self.index_for(parent)
            if index is not None:
                for v in self.views:
                    v.setExpanded(index, True)
            parent = parent.parent
        self.select_node(target)
        index = self.index_for(target)
        if index is not None:
            self.views[self.focus_pane].scrollTo(index)
        return True

    def activate_selection(self) -> None:
        node = self.current_node()
        if node is None or node.kind != Node.ITEM:
            return
        if node.is_dir:
            index = self.index_for(node)
            if index is not None:
                expanded = self.views[0].isExpanded(index)
                for v in self.views:
                    v.setExpanded(index, not expanded)
        else:
            self.open_node(node)

    def open_node(self, node: Node) -> None:
        """Ask to compare a file row; panes without the file are empty."""
        if any(e.exists and not e.is_dir for e in node.entries):
            self.open_requested.emit([e.path for e in node.entries])

    # -- copying and deleting ------------------------------------------------

    def _top_level_selection(self) -> list[Node]:
        """Selected rows, leaving out any whose folder is selected too."""
        nodes = [n for n in self.selected_nodes() if n.kind == Node.ITEM and n.parent]
        chosen = set(map(id, nodes))
        out = []
        for n in nodes:
            p = n.parent
            while p is not None and id(p) not in chosen:
                p = p.parent
            if p is None:
                out.append(n)
        return out

    def _error(self, title: str, text: str) -> None:
        QMessageBox.warning(self, title, text)

    def _confirm(self, title: str, text: str, button: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Warning, title, text, parent=self)
        ok = box.addButton(button, QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is ok

    def copy_selected(self, direction: int) -> None:
        """Copy the selected rows from the focused pane to its neighbour."""
        src_pane = self.focus_pane
        dst_pane = src_pane + direction
        if direction not in (-1, 1) or not 0 <= dst_pane < self.num_panes or self.scanning:
            return
        need_refresh = False
        copied: list[Node] = []
        for node in self._top_level_selection():
            src, dst = node.entries[src_pane], node.entries[dst_pane]
            if not src.exists:
                continue
            try:
                if src.is_dir:
                    if dst.exists and not self._confirm(
                        f"Replace folder “{os.path.basename(dst.path)}”?",
                        "Another folder with the same name already exists in "
                        f"“{os.path.dirname(dst.path)}”.\nIf you replace the "
                        "existing folder, all files in it will be lost.",
                        "&Replace",
                    ):
                        continue
                    misc.copytree(src.path, dst.path)
                    need_refresh = True
                else:
                    if dst.exists and not dst.is_dir and dst.mtime > src.mtime + 2 and not self._confirm(
                        f"Overwrite a newer “{os.path.basename(dst.path)}”?",
                        f"The copy in “{os.path.dirname(dst.path)}” is newer than the one being "
                        "copied over it. Its changes will be lost.",
                        "&Overwrite",
                    ):
                        continue
                    parent = os.path.dirname(dst.path)
                    if not os.path.isdir(parent):
                        os.makedirs(parent)
                        need_refresh = True
                    misc.copy2(src.path, dst.path)
                    copied.append(node)
            except (OSError, shutil.Error) as err:
                self._error(
                    "Error copying file",
                    f"Couldn’t copy {src.path}\nto {dst.path}.\n\n{err}",
                )
                need_refresh = True
        self._after_change(copied, need_refresh)

    def delete_selected(self) -> None:
        """Move the selected rows of the focused pane to the trash."""
        pane = self.focus_pane
        if self.scanning:
            return
        gone: list[Node] = []
        need_refresh = False
        for node in self._top_level_selection():
            entry = node.entries[pane]
            if not entry.exists:
                continue
            if not self._delete_path(entry.path):
                break
            gone.append(node)
            need_refresh |= entry.is_dir or not any(
                e.exists for i, e in enumerate(node.entries) if i != pane
            )
        self._after_change(gone, need_refresh)

    def _delete_path(self, path: str) -> bool:
        if QFile.moveToTrash(path):
            return True
        if not self._confirm(
            f"Cannot move “{os.path.basename(path)}” to the trash",
            f"Delete {path} permanently?",
            "&Delete",
        ):
            return False
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            else:
                os.remove(path)
        except OSError as err:
            self._error(f"Error deleting {path}", str(err))
            return False
        return True

    def _after_change(self, nodes: list[Node], need_refresh: bool) -> None:
        if need_refresh:
            self.refresh()
            return
        for node in nodes:
            self.update_node(node)
        self._update_actions()

    def sizeHint(self) -> QSize:
        return QSize(1000, 600)
