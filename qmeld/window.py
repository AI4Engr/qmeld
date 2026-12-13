"""Top-level window: a tab per comparison (files or folders)."""
from __future__ import annotations

import os
import sys
from functools import partial

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QGuiApplication, QKeySequence, QPainter
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QMainWindow, QMenu, QMessageBox, QStyle, QTabWidget, QToolBar, QToolButton, QWidget

from qmeld import icons
from qmeld import bigopen, chrome
from qmeld.header import HeaderBar, edge_cursor, resize_edges, round_window_corners
from qmeld.dirview import DirView
from qmeld.filediff import FileDiffView
from qmeld.model import CompareOptions
from qmeld.patchview import PatchView
from qmeld.prefsdialog import PreferencesDialog
from qmeld.startpage import StartPage, remember
from qmeld.vcview import VcView
from qmeld.vctree import DiffPlan
from qmeld.fileio import FileInfo, load_file, load_for_compare, looks_binary
from qmeld.prefs import apply_color_scheme, apply_ui_font, load_editor_prefs, load_scan_options, settings


def use_custom_header() -> bool:
    """Whether to draw Meld's header bar instead of the system title bar."""
    if os.environ.get("QMELD_NATIVE_TITLEBAR") or sys.platform == "darwin":
        return False
    return settings().value("ui/custom_header", True, type=bool)


class CompareWindow(QMainWindow):
    #: A comparison opened in the background is ready (the view).
    big_load_finished = Signal(object)

    def __init__(self, widget: QWidget | None = None, parent=None, custom_header: bool | None = None):
        super().__init__(parent)
        if custom_header is None:
            custom_header = use_custom_header()
        #: Meld's header bar (toolbar, title and window buttons in one row, the
        #: menus behind a button) instead of the system title bar and a menu bar.
        self.custom_header = custom_header
        self.header: HeaderBar | None = None
        self._edge_cursor = False
        self._rounded = False
        if custom_header:
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.tabs = QTabWidget(self)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.setTabBarAutoHide(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._on_current_changed)
        if app := QGuiApplication.instance():
            app.applicationStateChanged.connect(self._on_application_state)
        self.setCentralWidget(self.tabs)
        self.resize(1200, 800)
        self._restore_geometry()
        self.setAcceptDrops(True)
        #: file tab -> (folder view it was opened from, its paths there)
        self._origins: dict[FileDiffView, tuple[DirView, list[str]]] = {}
        #: file tab opened from a version control view -> (that view, its plan)
        self._vc_plans: dict[FileDiffView, tuple[VcView, DiffPlan]] = {}
        self._make_menus()
        self._make_toolbar()
        self.line_numbers = settings().value("view/line_numbers", False, type=bool)
        self.line_numbers_action.setChecked(self.line_numbers)
        self.editor_prefs = load_editor_prefs()
        self.syntax = settings().value("view/syntax_highlighting", True, type=bool)
        self.syntax_action.setChecked(self.syntax)
        self.whitespace = settings().value("view/whitespace", False, type=bool)
        self.whitespace_action.setChecked(self.whitespace)
        self.detail_pane = settings().value("view/detail_pane", False, type=bool)
        self.detail_action.setChecked(self.detail_pane)
        if widget is not None:
            self.add_tab(widget)

    # -- tabs ---------------------------------------------------------------

    @property
    def view(self) -> FileDiffView | None:
        """The current tab if it is a file comparison."""
        w = self.tabs.currentWidget()
        return w if isinstance(w, FileDiffView) else None

    def views(self) -> list[FileDiffView]:
        return [w for w in self._widgets() if isinstance(w, FileDiffView)]

    def _widgets(self) -> list[QWidget]:
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    def add_tab(self, widget: QWidget) -> int:
        if isinstance(widget, FileDiffView):
            widget.apply_editor_prefs(self.editor_prefs)
            widget.set_line_numbers(self.line_numbers)
            widget.set_show_whitespace(self.whitespace)
            widget.set_detail_pane(self.detail_pane)
            widget.set_compare_options(self.compare_options)
            widget.set_display_actions(
                [self.line_numbers_action, self.whitespace_action, self.syntax_action]
            )
            widget.set_syntax_highlighting(self.syntax)
            widget.state_changed.connect(self._update_titles)
            widget.progress_changed.connect(self._update_progress)
            widget.saved.connect(lambda _pane, w=widget: self._file_saved(w))
        elif isinstance(widget, DirView):
            widget.open_requested.connect(
                lambda paths, w=widget: self.open_files(paths, origin=w)
            )
        elif isinstance(widget, VcView):
            widget.open_requested.connect(lambda path, w=widget: self.open_vc_file(path, w))
        elif isinstance(widget, bigopen.LoadingView):
            pass
        elif isinstance(widget, PatchView):
            widget.preview_requested.connect(lambda a, fp, w=widget: self.preview_patch(w, a, fp))
        elif isinstance(widget, StartPage):
            widget.compare_requested.connect(lambda paths, w=widget: self._start_compare(w, paths))
            widget.repository_requested.connect(lambda path, w=widget: self._start_repository(w, path))
            widget.blank_requested.connect(lambda w=widget: self._start_blank(w))
            widget.recent_requested.connect(lambda kind, paths, w=widget: self._start_recent(w, kind, paths))
        index = self.tabs.addTab(widget, "")
        self.tabs.setCurrentIndex(index)
        self._update_titles()
        self._rebuild_menus()
        return index

    # -- opening from inside the window ---------------------------------------

    def open_paths(self, paths: list[str]) -> QWidget | None:
        """Compare two or three files, or two or three folders, in a new tab.

        One folder and one file compare the file with its namesake in the
        folder, as on the command line. Returns the new view, or None if the
        paths cannot be compared (the reason is shown).
        """
        paths = [os.path.abspath(p) for p in paths]
        if not 2 <= len(paths) <= 3:
            QMessageBox.warning(self, "Cannot compare", "Choose two or three files or folders.")
            return None
        missing = [p for p in paths if not os.path.exists(p)]
        if missing:
            QMessageBox.warning(self, "Cannot compare", f"{missing[0]} does not exist.")
            return None
        dirs = [os.path.isdir(p) for p in paths]
        if all(dirs):
            view = DirView(paths)
            self.add_tab(view)
            view.refresh()
            remember("folder", paths)
            return view
        if any(dirs):
            names = {os.path.basename(p) for p, d in zip(paths, dirs) if not d}
            if len(names) != 1:
                QMessageBox.warning(
                    self, "Cannot compare", "A folder can only be compared with a file of the same name."
                )
                return None
            name = names.pop()
            paths = [os.path.join(p, name) if d else p for p, d in zip(paths, dirs)]
        view = self.open_files(paths)
        if view is not None:
            remember("file", paths)
        return view

    # -- the New comparison page ------------------------------------------------

    def show_start_page(self) -> StartPage:
        for w in self._widgets():
            if isinstance(w, StartPage):
                w.reload_recent()
                self.tabs.setCurrentWidget(w)
                return w
        page = StartPage()
        self.add_tab(page)
        return page

    def _replace_start_page(self, page: StartPage, opened: QWidget | None) -> None:
        """Once something opened from the page, the page has done its job."""
        if opened is not None and self.tabs.indexOf(page) >= 0 and self.tabs.count() > 1:
            self.close_tab(self.tabs.indexOf(page))

    def _start_compare(self, page: StartPage, paths: list[str]) -> None:
        self._replace_start_page(page, self.open_paths(paths))

    def _start_recent(self, page: StartPage, kind: str, paths: list[str]) -> None:
        if kind == "repository":
            self._start_repository(page, paths[0])
        else:
            self._start_compare(page, paths)

    def _start_repository(self, page: StartPage, path: str) -> None:
        self._replace_start_page(page, self.open_repository(path))

    def _start_blank(self, page: StartPage) -> None:
        self._replace_start_page(page, self.open_blank())

    def open_blank(self) -> FileDiffView:
        """Two empty panes to type or paste into."""
        view = FileDiffView(["", ""], paths=[None, None], infos=[FileInfo(), FileInfo()])
        self.add_tab(view)
        return view

    def open_repository(self, path: str) -> QWidget | None:
        """The changes of the repository containing ``path`` (a folder or a file)."""
        from qmeld.vctree import find_vcs

        path = os.path.abspath(path)
        if not os.path.exists(path):
            QMessageBox.warning(self, "Cannot open", f"{path} does not exist.")
            return None
        folder = path if os.path.isdir(path) else os.path.dirname(path)
        found = find_vcs(folder)
        if not found:
            QMessageBox.warning(self, "Cannot open", f"{folder} is not in a version controlled folder.")
            return None
        view = VcView(found[0](folder))
        self.add_tab(view)
        remember("repository", [folder])
        return view

    def open_patch(
        self, path: str, base: str | None = None, data: bytes | None = None, title: str | None = None
    ) -> PatchView | None:
        """A ``.patch`` / ``.diff`` file in a tab: which files it changes and whether it fits.
        ``data`` is the patch itself when it did not come from ``path`` (standard input)."""
        from qmeld import patch
        from qmeld.fileio import decode

        try:
            if data is None:
                with open(path, "rb") as f:
                    data = f.read()
            text, _info = decode(data)
            patches = patch.parse(text)
        except (OSError, patch.PatchError) as err:
            QMessageBox.warning(self, "Cannot open patch", f"{path}\n\n{getattr(err, 'strerror', None) or err}")
            return None
        view = PatchView(path, patches, base, title=title)
        self.add_tab(view)
        return view

    def preview_patch(self, patch_view: PatchView, analysis, fp) -> FileDiffView:
        """The file as it is now against the file with the patch applied. Saving the
        right pane writes the file, which is the same as Apply for it."""
        target = None if analysis.status == "delete" else analysis.target
        # The left pane has no path: it is a copy of the file as it is now, and
        # must not be reloaded when the right pane is saved over the file.
        view = FileDiffView(
            [analysis.source, analysis.result],
            paths=[None, target],
            infos=[FileInfo(), analysis.info if analysis.status != "new" else FileInfo()],
        )
        view.set_read_only([0])
        view.set_labels(
            [f"{os.path.normpath(analysis.target or fp.display_name)} (now)", "with the patch applied"],
            f"{os.path.basename(fp.display_name)} (patch)",
        )
        view.saved.connect(lambda _pane, w=patch_view: w.rescan())
        self.add_tab(view)
        return view

    def ask_patch(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Patch", self._start_dir(), "Patches (*.patch *.diff);;All files (*)"
        )
        if path:
            self.open_patch(path)

    def ask_files(self) -> None:
        paths, _filter = QFileDialog.getOpenFileNames(
            self, "Compare files (choose two or three)", self._start_dir()
        )
        if paths:
            self.open_paths(paths)

    # -- sessions -------------------------------------------------------------

    def session_snapshot(self):
        """The comparisons open now, as a ``Session`` (None for ones that cannot be
        saved: blank panes, panes without a file)."""
        from qmeld import session
        from qmeld.dirtree import STATUS_FILTER_STATES

        items = []
        for w in self._widgets():
            if isinstance(w, FileDiffView):
                if all(w.paths):
                    items.append(session.Item("file", list(w.paths)))
            elif isinstance(w, DirView):
                opts = w.options
                folder = {k: bool(getattr(opts, k)) for k in session.FOLDER_FLAGS}
                folder["status"] = [
                    k for k, states in STATUS_FILTER_STATES.items() if states & set(opts.state_filters)
                ]
                items.append(session.Item("folder", list(w.roots), folder))
            elif isinstance(w, VcView):
                items.append(session.Item("repository", [w.vc.location]))
        return session.Session(items, self.compare_options)

    def save_session(self, path: str | None = None) -> bool:
        from qmeld import session

        snapshot = self.session_snapshot()
        if not snapshot.items:
            QMessageBox.information(self, "Save session", "There is no comparison open to save.")
            return False
        if path is None:
            path, _ = QFileDialog.getSaveFileName(
                self, "Save Session", os.path.join(self._start_dir(), "comparison" + session.SUFFIX),
                f"qmeld session (*{session.SUFFIX})",
            )
            if not path:
                return False
            if not os.path.splitext(path)[1]:
                path += session.SUFFIX
        try:
            session.save_session(path, snapshot)
        except OSError as err:
            QMessageBox.critical(self, "Cannot save", f"{path}\n\n{err.strerror or err}")
            return False
        return True

    def open_session(self, path: str | None = None) -> list[QWidget]:
        """Open every comparison of a session in tabs. Returns the new views;
        what could not be opened is listed in one message."""
        from qmeld import session
        from qmeld.dirtree import STATUS_FILTER_STATES

        if path is None:
            path, _ = QFileDialog.getOpenFileName(
                self, "Open Session", self._start_dir(), f"qmeld session (*{session.SUFFIX});;All files (*)"
            )
            if not path:
                return []
        try:
            loaded = session.load_session(path)
        except (OSError, session.SessionError) as err:
            detail = err.strerror if isinstance(err, OSError) and err.strerror else err
            QMessageBox.critical(self, "Cannot open session", f"{path}\n\n{detail}")
            return []
        self.use_compare_options(loaded.options)
        opened: list[QWidget] = []
        problems: list[str] = []
        for item in loaded.items:
            missing = [p for p in item.paths if not os.path.exists(p)]
            if missing:
                problems.append(f"{missing[0]} does not exist")
                continue
            if item.kind == "folder":
                opts = load_scan_options()
                for flag in session.FOLDER_FLAGS:
                    if flag in item.folder:
                        setattr(opts, flag, item.folder[flag])
                if "status" in item.folder:
                    opts.state_filters = frozenset().union(
                        frozenset(), *(STATUS_FILTER_STATES[k] for k in item.folder["status"])
                    )
                view = DirView(item.paths, opts)
                self.add_tab(view)
                view.refresh()
            elif item.kind == "repository":
                view = self.open_repository(item.paths[0])
            else:
                view = self.open_files(item.paths)
            if view is None:
                problems.append(f"{item.paths[0]} could not be opened")
            else:
                opened.append(view)
        if problems:
            QMessageBox.warning(
                self, "Open session",
                "Some comparisons were not opened:\n\n" + "\n".join(problems),
            )
        if opened:
            self.tabs.setCurrentWidget(opened[0])
        return opened

    def export_html(self, path: str | None = None, only_differences: bool | None = None) -> bool:
        """Write the current comparison as an HTML page. Without arguments the
        user is asked what to leave out and where to save it."""
        w = self.tabs.currentWidget()
        if not isinstance(w, (FileDiffView, DirView)):
            return False
        if only_differences is None:
            box = QMessageBox(
                QMessageBox.Icon.Question,
                "Export as HTML",
                "What should the page contain?",
                parent=self,
            )
            everything = box.addButton("&Everything", QMessageBox.ButtonRole.AcceptRole)
            differences = box.addButton("Only the &differences", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() not in (everything, differences):
                return False
            only_differences = box.clickedButton() is differences
        if isinstance(w, DirView) and w.scanning:
            QMessageBox.information(self, "Export as HTML", "Wait for the comparison to finish first.")
            return False
        if path is None:
            first = next((p for p in getattr(w, "paths", None) or getattr(w, "roots", []) if p), "comparison")
            suggested = os.path.join(self._start_dir(), os.path.basename(str(first).rstrip("/\\")) + ".html")
            path, _ = QFileDialog.getSaveFileName(self, "Export as HTML", suggested, "HTML (*.html)")
            if not path:
                return False
        from qmeld import report

        try:
            report.write_report(path, w.report_html(only_differences))
        except OSError as err:
            QMessageBox.critical(self, "Cannot export", f"{path}\n\n{err.strerror or err}")
            return False
        return True

    def save_patch(self, path: str | None = None, style: str | None = None) -> bool:
        """Write the current comparison (two files, or two folders) as a unified diff
        that turns the left side into the right one."""
        w = self.tabs.currentWidget()
        if not isinstance(w, (FileDiffView, DirView)) or w.num_panes != 2:
            return False
        if isinstance(w, DirView) and w.scanning:
            QMessageBox.information(self, "Save as Patch", "Wait for the comparison to finish first.")
            return False
        if path is not None and style is None:
            style = "unified"
        if style is None:  # asked below, with the file name
            unified_filter, context_filter = "Unified patch (*.patch *.diff)", "Context patch (*.patch *.diff)"
            first = next((p for p in getattr(w, "paths", None) or getattr(w, "roots", []) if p), "changes")
            suggested = os.path.join(self._start_dir(), os.path.basename(str(first).rstrip("/\\")) + ".patch")
            path, chosen = QFileDialog.getSaveFileName(
                self, "Save as Patch", suggested, f"{unified_filter};;{context_filter}", unified_filter
            )
            if not path:
                return False
            style = "context" if chosen == context_filter else "unified"
        result = w.patch_text(style=style)
        skipped: list[str] = []
        if isinstance(result, tuple):
            result, skipped = result
        if not result:
            QMessageBox.information(self, "Save as Patch", "There are no differences to write.")
            return False
        try:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(result)
        except OSError as err:
            QMessageBox.critical(self, "Cannot save", f"{path}\n\n{err.strerror or err}")
            return False
        if skipped:
            QMessageBox.information(
                self, "Save as Patch",
                "These files are not in the patch (binary or unreadable):\n\n" + "\n".join(skipped[:20]),
            )
        return True

    def ask_folders(self) -> None:
        paths: list[str] = []
        for label in ("first", "second"):
            path = QFileDialog.getExistingDirectory(self, f"Choose the {label} folder", self._start_dir())
            if not path:
                return
            paths.append(path)
        if (
            QMessageBox.question(self, "Compare folders", "Add a third folder?")
            == QMessageBox.StandardButton.Yes
        ):
            path = QFileDialog.getExistingDirectory(self, "Choose the third folder", self._start_dir())
            if path:
                paths.append(path)
        self.open_paths(paths)

    def _start_dir(self) -> str:
        w = self.tabs.currentWidget()
        if isinstance(w, FileDiffView):
            for p in w.paths:
                if p:
                    return os.path.dirname(p)
        return settings().value("dialogs/last_dir", "", type=str)

    # -- drag and drop --------------------------------------------------------

    @staticmethod
    def _dropped_paths(mime) -> list[str]:
        return [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]

    def dragEnterEvent(self, event) -> None:
        if self._dropped_paths(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = self._dropped_paths(event.mimeData())
        event.acceptProposedAction()
        if len(paths) == 1 and os.path.isfile(paths[0]) and paths[0].lower().endswith((".patch", ".diff")):
            self.open_patch(paths[0])
            return
        if len(paths) == 1:
            # One item: ask for the one to compare it with.
            other = (
                QFileDialog.getExistingDirectory(self, "Compare with folder", os.path.dirname(paths[0]))
                if os.path.isdir(paths[0])
                else QFileDialog.getOpenFileName(self, "Compare with file", os.path.dirname(paths[0]))[0]
            )
            paths = [paths[0], other] if other else []
        if paths:
            self.open_paths(paths)

    def open_files(self, paths: list[str | None], origin: DirView | None = None):
        """Compare files in a new tab, or switch to the tab already showing them."""
        paths = list(paths)
        for w in self.views():
            if w.paths == paths:
                self.tabs.setCurrentWidget(w)
                return w
        for w in self._widgets():
            if isinstance(w, bigopen.LoadingView) and w.paths == paths:
                self.tabs.setCurrentWidget(w)
                return w
        if len(paths) in (2, 3) and bigopen.is_big(paths):
            return self._open_big(paths, origin)
        try:
            if any(p and os.path.exists(p) and looks_binary(p) for p in paths):
                raise ValueError("Binary files cannot be compared as text.")
            loaded = [load_for_compare(p) for p in paths]
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Cannot compare", str(e))
            return None
        view = FileDiffView(
            [text for text, _info in loaded],
            paths=paths,
            infos=[info or FileInfo() for _text, info in loaded],
        )
        if origin is not None:
            self._origins[view] = (origin, paths)
        self.add_tab(view)
        return view

    def _open_big(self, paths: list[str | None], origin: DirView | None):
        """Large files: read and compare in the background, with a
        progress page in the tab meanwhile (see ``bigopen``)."""
        need, free = bigopen.estimated_memory(paths), bigopen.available_memory()
        if free is not None and need > free:
            box = QMessageBox(
                QMessageBox.Icon.Warning, "Large files",
                f"Comparing these files needs about {need / 2**30:.1f} GB of memory and "
                f"{free / 2**30:.1f} GB is free.", parent=self,
            )
            box.setInformativeText("The computer may become very slow or the program may be stopped.")
            go = box.addButton("&Open Anyway", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() is not go:
                return None
        page = bigopen.LoadingView(paths)
        page.paths = list(paths)
        load = bigopen.BigLoad(paths, self.compare_options, parent=page)
        load.progress.connect(page.show_progress)

        def finished(parts: dict) -> None:
            index = self.tabs.indexOf(page)
            if index < 0:
                return
            previous = self.tabs.currentWidget()
            texts = parts.pop("texts")
            view = FileDiffView(texts, paths=paths, infos=parts["infos"], model=parts["model"])
            del texts  # the panes hold their own copy now
            if origin is not None:
                self._origins[view] = (origin, list(paths))
            self.tabs.removeTab(index)
            page.deleteLater()
            new = self.add_tab(view)
            self.tabs.tabBar().moveTab(new, index)
            if previous is not page and previous is not None:  # the user went elsewhere meanwhile
                self.tabs.setCurrentWidget(previous)
            self.big_load_finished.emit(view)

        def failed(message: str) -> None:
            QMessageBox.warning(self, "Cannot compare", message)
            self._close_loading(page)

        def cancelled() -> None:
            load.cancel()
            self._close_loading(page)

        load.done.connect(finished)
        load.failed.connect(failed)
        page.cancel_requested.connect(cancelled)
        self.add_tab(page)
        load.start()
        return page

    def _close_loading(self, page) -> None:
        index = self.tabs.indexOf(page)
        if index >= 0:
            self.tabs.removeTab(index)
            page.deleteLater()
            if self.tabs.count() == 0:
                self.close()

    def open_vc_file(self, path: str, origin: VcView):
        """Compare a file with the repository (or resolve its conflict) in a tab."""
        for view, (o, plan) in list(self._vc_plans.items()):
            if o is origin and os.path.normcase(plan.source) == os.path.normcase(path):
                self.tabs.setCurrentWidget(view)
                return view
        try:
            plan = origin.plan_for(path)
            plan.source = path
            loaded = [load_for_compare(p) for p in plan.paths]
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Cannot compare", str(e))
            return None
        view = FileDiffView(
            [text for text, _info in loaded],
            paths=list(plan.paths),
            infos=[info or FileInfo() for _text, info in loaded],
        )
        if plan.merge_output:
            info = load_for_compare(plan.merge_output)[1]
            view.set_merge_output(plan.merge_output, info)
        view.set_labels(plan.labels, plan.title)
        view.set_read_only(
            i
            for i, p in enumerate(plan.paths)
            if p in plan.temps and not (plan.merge_output and i == 1)
        )
        self._vc_plans[view] = (origin, plan)
        self.add_tab(view)
        return view

    def _forget_view(self, widget: QWidget) -> None:
        """Drop what was kept for a closing tab and delete its temporary files."""
        self._origins.pop(widget, None)
        # File tabs opened from a closing folder or version control tab no
        # longer have anything to report back to.
        self._origins = {v: o for v, o in self._origins.items() if o[0] is not widget}
        self._vc_plans = {
            v: ((None if o is widget else o), plan) for v, (o, plan) in self._vc_plans.items()
        }
        entry = self._vc_plans.pop(widget, None)
        if entry is not None:
            for temp in entry[1].temps:
                try:
                    os.chmod(temp, 0o600)
                    os.remove(temp)
                except OSError:
                    pass

    def _offer_to_resolve(self, view: FileDiffView, now: bool = False) -> None:
        """After a conflict was merged and saved, offer to mark it resolved.

        ``now`` runs the command to completion (when the window is closing).
        """
        origin, plan = self._vc_plans.get(view, (None, None))
        if origin is None or not plan.merge_output or not view.merge_saved():
            return
        if self._ask_resolved(os.path.basename(plan.merge_output)):
            origin.vc.resolve(
                _run_now if now else origin.runner, [plan.merge_output]
            )

    def _ask_resolved(self, name: str) -> bool:
        answer = QMessageBox.question(
            self,
            "Mark as resolved?",
            f"“{name}” was saved. Mark the conflict as resolved in version control?",
        )
        return answer == QMessageBox.StandardButton.Yes

    def close_tab(self, index: int) -> bool:
        widget = self.tabs.widget(index)
        if isinstance(widget, bigopen.LoadingView):
            widget.cancel_requested.emit()  # stops the load and removes the tab
            return True
        if isinstance(widget, FileDiffView):
            if not self._confirm_discard(widget) or not self._confirm_unresolved(widget):
                return False
            self._offer_to_resolve(widget)
        if self.tabs.count() == 1:
            self.tabs.removeTab(index)
            self._forget_view(widget)
            widget.deleteLater()
            self.close()
            return True
        self.tabs.removeTab(index)
        self._forget_view(widget)
        widget.deleteLater()
        return True

    def _file_saved(self, view: FileDiffView) -> None:
        origin = self._origins.get(view)
        if origin is not None:
            origin[0].update_paths(origin[1])
        vc = self._vc_plans.get(view)
        if vc is not None and vc[0] is not None and not vc[0].scanning:
            vc[0].refresh()

    def _on_current_changed(self, _index: int) -> None:
        self._rebuild_menus()
        self._update_titles()
        self.check_external_changes()

    def check_external_changes(self) -> None:
        """Tell the user about files another program changed (current tab only)."""
        if view := self.view:
            view.check_external_changes()

    def _on_application_state(self, state) -> None:
        if state == Qt.ApplicationState.ApplicationActive:
            self.check_external_changes()

    # -- menus --------------------------------------------------------------

    def _make_menus(self) -> None:
        self.close_tab_action = QAction("&Close Tab", self)
        self.close_tab_action.setShortcut(QKeySequence("Ctrl+W"))
        self.close_tab_action.triggered.connect(
            lambda: self.close_tab(self.tabs.currentIndex())
        )
        self.open_files_action = QAction("&Compare Files…", self)
        self.open_files_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_files_action.triggered.connect(self.ask_files)
        self.open_folders_action = QAction("Compare &Folders…", self)
        self.save_session_action = QAction("&Save Session…", self)
        self.save_session_action.triggered.connect(lambda: self.save_session())
        self.open_patch_action = QAction("Open &Patch…", self)
        self.open_patch_action.triggered.connect(self.ask_patch)
        self.open_session_action = QAction("Open Sess&ion…", self)
        self.open_session_action.triggered.connect(lambda: self.open_session())
        self.save_patch_action = QAction("Save as &Patch…", self)
        self.save_patch_action.triggered.connect(lambda: self.save_patch())
        self.export_html_action = QAction("&Export as HTML…", self)
        self.export_html_action.triggered.connect(lambda: self.export_html())
        self.open_folders_action.triggered.connect(self.ask_folders)
        self.new_comparison_action = QAction("&New Comparison", self)
        self.new_comparison_action.setShortcut(QKeySequence.StandardKey.New)
        self.new_comparison_action.triggered.connect(self.show_start_page)
        self.preferences_action = QAction("&Preferences…", self)
        self.preferences_action.setShortcut(QKeySequence("Ctrl+,"))
        self.preferences_action.triggered.connect(self.show_preferences)
        self.quit_action = QAction("&Quit", self)
        self.quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        self.quit_action.triggered.connect(self.close)

        if self.custom_header:
            # No menu bar to carry the shortcuts, so the window owns them.
            for act in (self.new_comparison_action, self.open_files_action, self.close_tab_action, self.preferences_action, self.quit_action):
                self.addAction(act)
            self.file_menu = QMenu("&File", self)
            self.edit_menu = QMenu("&Edit", self)
            self.changes_menu = QMenu("&Changes", self)
            self.view_menu = QMenu("&View", self)
        else:
            bar = self.menuBar()
            self.file_menu = bar.addMenu("&File")
            self.edit_menu = bar.addMenu("&Edit")
            self.changes_menu = bar.addMenu("&Changes")
            self.view_menu = bar.addMenu("&View")

        # The generic edit actions act on whichever pane has the focus.
        self._edit_actions: list[QAction | None] = []
        for text, std, method in (
            ("&Undo", QKeySequence.StandardKey.Undo, "undo"),
            ("&Redo", QKeySequence.StandardKey.Redo, "redo"),
            (None, None, None),
            ("Cu&t", QKeySequence.StandardKey.Cut, "cut"),
            ("&Copy", QKeySequence.StandardKey.Copy, "copy"),
            ("&Paste", QKeySequence.StandardKey.Paste, "paste"),
            ("Select &All", QKeySequence.StandardKey.SelectAll, "selectAll"),
        ):
            if text is None:
                self._edit_actions.append(None)
                continue
            # No shortcut here: the text editors already handle these keys
            # themselves, and a second binding would be ambiguous.
            act = QAction(text, self)
            act.setShortcutVisibleInContextMenu(False)
            act.setToolTip(QKeySequence(std).toString())
            act.triggered.connect(
                lambda _c=False, m=method: getattr(self._focused_editor(), m)()
            )
            self._edit_actions.append(act)

        self.toolbar_action = QAction("Show &Toolbar", self)
        self.toolbar_action.setCheckable(True)
        self.toolbar_action.setChecked(settings().value("view/toolbar", True, type=bool))
        self.line_numbers_action = QAction("Show &Line Numbers", self)
        self.line_numbers_action.setCheckable(True)
        self.line_numbers_action.toggled.connect(self._toggle_line_numbers)
        self.detail_action = QAction("Show &Detail Pane", self)
        self.detail_action.setCheckable(True)
        self.detail_action.toggled.connect(self._toggle_detail)
        self.whitespace_action = QAction("Show &Whitespace", self)
        self.whitespace_action.setCheckable(True)
        self.whitespace_action.toggled.connect(self._toggle_whitespace)
        # What counts as a difference between two files.
        self.space_group = QActionGroup(self)
        self.space_actions: dict[str, QAction] = {}
        for mode, text in (
            ("none", "Compare &White Space"),
            ("trailing", "Ignore &Trailing White Space"),
            ("change", "Ignore Changes in the &Amount of White Space"),
            ("all", "Ignore &All White Space"),
        ):
            act = QAction(text, self)
            act.setCheckable(True)
            act.setData(mode)
            self.space_group.addAction(act)
            self.space_actions[mode] = act
        self.ignore_case_action = QAction("Ignore &Case", self)
        self.ignore_case_action.setCheckable(True)
        self.ignore_blank_action = QAction("Ignore &Blank Lines", self)
        self.ignore_blank_action.setCheckable(True)
        saved = settings()
        mode = saved.value("compare/space", "none", type=str)
        self.space_actions.get(mode, self.space_actions["none"]).setChecked(True)
        self.ignore_case_action.setChecked(saved.value("compare/ignore_case", False, type=bool))
        self.ignore_blank_action.setChecked(saved.value("compare/ignore_blank_lines", False, type=bool))
        for act in (*self.space_actions.values(), self.ignore_case_action, self.ignore_blank_action):
            act.toggled.connect(self._compare_options_changed)
        self.syntax_action = QAction("Syntax &Highlighting", self)
        self.syntax_action.setCheckable(True)
        self.syntax_action.toggled.connect(self._toggle_syntax)

    def _rebuild_menus(self) -> None:
        w = self.tabs.currentWidget()
        for menu in (self.file_menu, self.edit_menu, self.changes_menu, self.view_menu):
            menu.clear()
        self.file_menu.addAction(self.new_comparison_action)
        self.file_menu.addAction(self.open_files_action)
        self.file_menu.addAction(self.open_folders_action)
        self.file_menu.addAction(self.open_patch_action)
        self.file_menu.addAction(self.open_session_action)
        self.file_menu.addAction(self.save_session_action)
        self.file_menu.addSeparator()
        if isinstance(w, (FileDiffView, DirView)):
            self.file_menu.addAction(self.export_html_action)
            self.file_menu.addAction(self.save_patch_action)
            self.save_patch_action.setEnabled(w.num_panes == 2)
        if isinstance(w, FileDiffView):
            self._file_menus(w)
        elif isinstance(w, DirView):
            self._dir_menus(w)
        elif isinstance(w, VcView):
            self._vc_menus(w)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.preferences_action)
        self.file_menu.addAction(self.close_tab_action)
        self.file_menu.addAction(self.quit_action)
        self.changes_menu.menuAction().setVisible(self.changes_menu.actions() != [])
        self.edit_menu.menuAction().setVisible(self.edit_menu.actions() != [])
        self.view_menu.addSeparator()
        self.view_menu.addAction(self.toolbar_action)
        self._fill_toolbar(w)

    # -- toolbar ------------------------------------------------------------

    #: The buttons of each kind of tab, in order; ``None`` is a separator.
    FILE_TOOLS = ("save", "undo", "redo", None, "previous-change", "next-change", None,
                  "push-left", "push-right", None, "find")
    DIR_TOOLS = ("compare", "refresh", None, "previous-change", "next-change", None,
                 "copy-left", "copy-right", "delete")
    VC_TOOLS = ("refresh", None, "previous-change", "next-change", None, "vc-commit",
                "vc-update", "vc-push", None, "vc-add", "vc-revert")

    #: Stock icons: there is no icon theme on Windows to ask.
    TOOL_ICONS = {
        "save": QStyle.StandardPixmap.SP_DialogSaveButton,
        "previous-change": QStyle.StandardPixmap.SP_ArrowUp,
        "next-change": QStyle.StandardPixmap.SP_ArrowDown,
        "push-left": QStyle.StandardPixmap.SP_ArrowLeft,
        "push-right": QStyle.StandardPixmap.SP_ArrowRight,
        "copy-left": QStyle.StandardPixmap.SP_ArrowLeft,
        "copy-right": QStyle.StandardPixmap.SP_ArrowRight,
        "refresh": QStyle.StandardPixmap.SP_BrowserReload,
        "delete": QStyle.StandardPixmap.SP_TrashIcon,
        "vc-revert": QStyle.StandardPixmap.SP_DialogResetButton,
        "vc-commit": QStyle.StandardPixmap.SP_DialogApplyButton,
    }

    def _make_toolbar(self) -> None:
        self.toolbar = QToolBar("Main", None if self.custom_header else self)
        self.toolbar.setObjectName("main-toolbar")
        self.toolbar.setMovable(False)
        self.toolbar.setFloatable(False)
        self.toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toolbar.setIconSize(QSize(16, 16) if self.custom_header else QSize(20, 20))
        #: "Change 2 of 8 · 1 conflict"; rebuilt with the toolbar (clear() deletes it).
        self.progress: QLabel | None = None
        self.toolbar.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        if self.custom_header:
            self.setContentsMargins(1, 1, 1, 1)  # room for the outline (paintEvent)
            self.header = HeaderBar(
                self, self.toolbar,
                [self.file_menu, self.edit_menu, self.changes_menu, self.view_menu],
            )
            self.setMenuWidget(self.header)
            self.windowTitleChanged.connect(self.header.set_title)
            self.header.set_title(self.windowTitle())
            if app := QApplication.instance():
                app.installEventFilter(self)
        else:
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbar)
        self.toolbar_action.toggled.connect(self._toggle_toolbar)
        self.toolbar.setVisible(self.toolbar_action.isChecked())

    def eventFilter(self, obj, event) -> bool:
        """Resize from the border of the frameless window."""
        kind = event.type()
        if (
            self.custom_header
            and kind in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress)
            and isinstance(obj, QWidget)
            and obj.window() is self
        ):
            edges = resize_edges(self, event.globalPosition())
            if kind == QEvent.Type.MouseButtonPress:
                if edges is not None and event.button() == Qt.MouseButton.LeftButton:
                    if handle := self.windowHandle():
                        handle.startSystemResize(edges)
                        return True
            elif edges is not None and not self._edge_cursor:
                QApplication.setOverrideCursor(edge_cursor(edges))
                self._edge_cursor = True
            elif edges is None and self._edge_cursor:
                QApplication.restoreOverrideCursor()
                self._edge_cursor = False
        return super().eventFilter(obj, event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.custom_header and not self._rounded:
            self._rounded = round_window_corners(self)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.custom_header and not self.isMaximized():
            painter = QPainter(self)
            painter.setPen(self.palette().mid().color())
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
            painter.end()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if self.header is not None:
            if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ActivationChange):
                self.header.restyle()
            elif event.type() == QEvent.Type.WindowStateChange:
                self.header.refresh_icons()

    def _toggle_toolbar(self, show: bool) -> None:
        settings().setValue("view/toolbar", show)
        self.toolbar.setVisible(show)

    def _update_progress(self, *_args) -> None:
        view = self.view
        if self.progress is not None and view is not None:
            self.progress.setText(view.progress_text())

    def _fill_toolbar(self, w: QWidget | None) -> None:
        self.toolbar.clear()
        self.progress = None
        if isinstance(w, FileDiffView):
            names, lookup = self.FILE_TOOLS, self._file_tool
        elif isinstance(w, DirView):
            names, lookup = self.DIR_TOOLS, partial(self._tool_of, w)
        elif isinstance(w, VcView):
            names, lookup = self.VC_TOOLS, partial(self._tool_of, w)
        else:
            return
        style = self.style()
        group: list[QToolButton] = []

        def close_group() -> None:
            """Tell the buttons of a finished group where they sit in it."""
            for i, b in enumerate(group):
                b.setProperty(
                    "group",
                    "single" if len(group) == 1 else "first" if i == 0 else "last" if i == len(group) - 1 else "middle",
                )
                if self.custom_header:  # Meld's sizes; the group shares the borders between buttons
                    b.setFixedHeight(chrome.BUTTON_HEIGHT)
                    if b.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly:
                        b.setFixedWidth(36 if i == 0 else 35)
                b.style().unpolish(b)
                b.style().polish(b)
            group.clear()

        for name in names:
            if name is None:
                close_group()
                self.toolbar.addSeparator()
                continue
            act = lookup(name)
            if act is None:
                continue
            ink = QColor(chrome.colors(self.palette())["fg"]) if self.custom_header else self.palette().windowText().color()
            drawn = icons.icon(name, ink, self.toolbar.iconSize().width())
            if drawn is not None:  # redrawn each time: the colour follows the scheme
                act.setIcon(drawn)
                act.setIconVisibleInMenu(False)
            elif act.icon().isNull() and name in self.TOOL_ICONS:
                act.setIcon(style.standardIcon(self.TOOL_ICONS[name]))
                act.setIconVisibleInMenu(False)
            self.toolbar.addAction(act)
            button = self.toolbar.widgetForAction(act)
            if isinstance(button, QToolButton):
                group.append(button)
                # Icon alone where there is one (the tooltip says what it is),
                # a short word where there is not.
                has_icon = not act.icon().isNull()
                button.setToolButtonStyle(
                    Qt.ToolButtonStyle.ToolButtonIconOnly if has_icon else Qt.ToolButtonStyle.ToolButtonTextOnly
                )
                tip = act.text().replace("&", "")
                keys = act.shortcut().toString() or act.toolTip() if name in ("undo", "redo") else act.shortcut().toString()
                button.setToolTip(f"{tip} ({keys})" if keys else tip)
        close_group()
        if isinstance(w, FileDiffView):
            self.toolbar.addSeparator()
            self.progress = QLabel()
            self.progress.setContentsMargins(6, 0, 4, 0)
            self.progress.setEnabled(False)  # drawn in the quiet colour
            self.toolbar.addWidget(self.progress)
            self._update_progress()

    @staticmethod
    def _tool_of(view, name: str) -> QAction | None:
        try:
            return view.action(name)
        except KeyError:
            return None

    def _file_tool(self, name: str) -> QAction | None:
        v = self.view
        if name in ("undo", "redo"):
            return self._edit_actions[0 if name == "undo" else 1]
        return v.action(name) if v is not None else None

    def _file_menus(self, v: FileDiffView) -> None:
        self.file_menu.addAction(v.action("save"))
        self.file_menu.addAction(v.action("save-all"))

        for act in self._edit_actions:
            if act is None:
                self.edit_menu.addSeparator()
            else:
                self.edit_menu.addAction(act)
        self.edit_menu.addSeparator()
        for name in ("find", "replace", "find-next", "find-previous", "go-to-line"):
            self.edit_menu.addAction(v.action(name))

        changes = self.changes_menu
        for name in (
            "previous-change",
            "next-change",
            "previous-conflict",
            "next-conflict",
        ):
            changes.addAction(v.action(name))
        changes.addSeparator()
        for name in ("push-left", "push-right", "pull-left", "pull-right"):
            changes.addAction(v.action(name))
        changes.addSeparator()
        if v.num_panes == 3:
            for name in (
                "take-left", "take-left-right", "take-right-left", "take-right", "restore-base",
                "take-all-left", "take-all-right",
            ):
                changes.addAction(v.action(name))
            changes.addSeparator()
        for name in (
            "copy-left-up",
            "copy-left-down",
            "copy-right-up",
            "copy-right-down",
            "delete-change",
        ):
            changes.addAction(v.action(name))
        changes.addSeparator()
        if v.num_panes == 3:
            changes.addAction(v.action("merge-all"))
        changes.addAction(v.action("pull-all-left"))
        changes.addAction(v.action("pull-all-right"))

        self.view_menu.addAction(self.line_numbers_action)
        self.view_menu.addAction(self.whitespace_action)
        self.view_menu.addAction(self.syntax_action)
        self.view_menu.addAction(self.detail_action)
        self.view_menu.addSeparator()
        ignore = self.view_menu.addMenu("&Ignore Differences")
        ignore.addActions(list(self.space_actions.values()))
        ignore.addSeparator()
        ignore.addAction(self.ignore_case_action)
        ignore.addAction(self.ignore_blank_action)
        self.view_menu.addSeparator()
        self.view_menu.addAction(v.action("previous-pane"))
        self.view_menu.addAction(v.action("next-pane"))

    def _dir_menus(self, d: DirView) -> None:
        self.file_menu.addAction(d.action("compare"))
        self.file_menu.addAction(d.action("refresh"))

        self.changes_menu.addAction(d.action("previous-change"))
        self.changes_menu.addAction(d.action("next-change"))
        self.changes_menu.addSeparator()
        self.changes_menu.addAction(d.action("copy-left"))
        self.changes_menu.addAction(d.action("copy-right"))
        self.changes_menu.addSeparator()
        self.changes_menu.addAction(d.action("delete"))

        view = self.view_menu
        for name in ("show-same", "show-modified", "show-new"):
            view.addAction(d.action(name))
        view.addSeparator()
        for name in ("ignore-case", "ignore-symlinks", "shallow", "ignore-blank-lines"):
            view.addAction(d.action(name))
        view.addSeparator()
        names = view.addMenu("File &Name Filters")
        names.addActions(d.name_filter_actions)
        texts = view.addMenu("&Text Filters")
        texts.addActions(d.text_filter_actions)
        view.addSeparator()
        view.addAction(d.action("expand-all"))
        view.addAction(d.action("collapse-all"))

    def _vc_menus(self, d: VcView) -> None:
        self.file_menu.addAction(d.action("compare"))
        self.file_menu.addAction(d.action("refresh"))
        changes = self.changes_menu
        changes.addAction(d.action("previous-change"))
        changes.addAction(d.action("next-change"))
        changes.addSeparator()
        for name in ("commit", "update", "push", "add", "unstage", "remove", "revert", "resolve"):
            changes.addAction(d.action(f"vc-{name}"))
        changes.addSeparator()
        changes.addAction(d.action("vc-delete-locally"))
        view = self.view_menu
        for key in ("flatten", "modified", "normal", "unknown", "ignored"):
            view.addAction(d.action(f"filter-{key}"))
        view.addSeparator()
        view.addAction(d.action("expand-all"))
        view.addAction(d.action("collapse-all"))
        view.addSeparator()
        view.addAction(d.action("clear-console"))

    def _focused_editor(self):
        v = self.view
        if v is None:
            return _NoEditor()
        return v.editors[v.focus_pane]

    def _toggle_line_numbers(self, show: bool) -> None:
        self.line_numbers = show
        for v in self.views():
            v.set_line_numbers(show)
        settings().setValue("view/line_numbers", show)

    def show_preferences(self) -> None:
        dialog = PreferencesDialog(self)
        if dialog.exec():
            self.apply_preferences()

    def apply_preferences(self) -> None:
        """Pick up changed preferences in everything that is open."""
        self.editor_prefs = load_editor_prefs()
        apply_color_scheme()
        apply_ui_font()
        for w in self._widgets():
            if isinstance(w, FileDiffView):
                w.apply_editor_prefs(self.editor_prefs)
                w.apply_theme()
                w.set_syntax_highlighting(self.syntax)  # the colours follow the scheme
            elif isinstance(w, DirView):
                w.reload_filters()
                w.apply_theme()
            elif isinstance(w, VcView):
                w.apply_theme()
        self._rebuild_menus()

    @property
    def compare_options(self) -> CompareOptions:
        # (the group's own checkedAction() is stale after use_compare_options)
        space = next((mode for mode, act in self.space_actions.items() if act.isChecked()), "none")
        return CompareOptions(
            space=space,
            ignore_case=self.ignore_case_action.isChecked(),
            ignore_blank_lines=self.ignore_blank_action.isChecked(),
        )

    def use_compare_options(self, options: CompareOptions) -> None:
        """Show these options now without making them the remembered ones."""
        actions = (*self.space_actions.values(), self.ignore_case_action, self.ignore_blank_action)
        for act in actions:
            act.blockSignals(True)
        # With the signals blocked the group does not uncheck the old choice itself.
        self.space_group.setExclusive(False)
        for mode, act in self.space_actions.items():
            act.setChecked(mode == options.space)
        self.space_group.setExclusive(True)
        self.ignore_case_action.setChecked(options.ignore_case)
        self.ignore_blank_action.setChecked(options.ignore_blank_lines)
        for act in actions:
            act.blockSignals(False)
        for v in self.views():
            v.set_compare_options(options)

    def _compare_options_changed(self, _checked: bool = False) -> None:
        options = self.compare_options
        s = settings()
        s.setValue("compare/space", options.space)
        s.setValue("compare/ignore_case", options.ignore_case)
        s.setValue("compare/ignore_blank_lines", options.ignore_blank_lines)
        for v in self.views():
            v.set_compare_options(options)

    def _toggle_whitespace(self, show: bool) -> None:
        self.whitespace = show
        for v in self.views():
            v.set_show_whitespace(show)
        settings().setValue("view/whitespace", show)

    def _toggle_detail(self, show: bool) -> None:
        self.detail_pane = show
        for v in self.views():
            v.set_detail_pane(show)
        settings().setValue("view/detail_pane", show)

    def _toggle_syntax(self, on: bool) -> None:
        self.syntax = on
        for v in self.views():
            v.set_syntax_highlighting(on)
        settings().setValue("view/syntax_highlighting", on)

    # -- titles -------------------------------------------------------------

    @staticmethod
    def _title_for(widget: QWidget) -> str:
        if isinstance(widget, FileDiffView):
            names = [os.path.basename(p) if p else "<unnamed>" for p in widget.paths]
            mark = "*" if widget.is_modified() else ""
            return mark + (widget.tab_title or " — ".join(names))
        if isinstance(widget, VcView):
            return os.path.basename(os.path.abspath(widget.vc.location)) + f" ({widget.vc.NAME})"
        if isinstance(widget, DirView):
            return " — ".join(os.path.basename(r.rstrip("/\\")) or r for r in widget.roots)
        if isinstance(widget, bigopen.LoadingView):
            return widget.title
        if isinstance(widget, PatchView):
            return widget.title
        if isinstance(widget, StartPage):
            return "New comparison"
        return ""

    def _update_titles(self) -> None:
        for i, w in enumerate(self._widgets()):
            self.tabs.setTabText(i, self._title_for(w))
        current = self.tabs.currentWidget()
        title = self._title_for(current) if current is not None else ""
        self.setWindowTitle(f"{title} — qmeld" if title else "qmeld")

    # -- closing ------------------------------------------------------------

    def _confirm_unresolved(self, view: FileDiffView) -> bool:
        """A merge result was saved with conflicts left in it. False: keep editing.

        "Mark as merged" keeps the usual status (0, as the result was saved);
        "Leave unresolved" makes qmeld exit with 1 so Git does not take the
        file as resolved.
        """
        count = view.saved_unresolved  # what is on disk, not what is in the editor now
        if not (view.merge_saved() and count):
            return True
        self.tabs.setCurrentWidget(view)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Unresolved conflicts")
        box.setText(f"The merge result still has {count} unresolved conflict{'s' if count != 1 else ''}.")
        box.setInformativeText(
            "A tool that started qmeld (such as git mergetool) will take the saved file "
            "as merged unless you choose Leave Unresolved."
        )
        keep = box.addButton("&Keep Editing", QMessageBox.ButtonRole.RejectRole)
        merged = box.addButton("Mark as &Merged", QMessageBox.ButtonRole.AcceptRole)
        leave = box.addButton("&Leave Unresolved", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(keep)
        box.exec()
        clicked = box.clickedButton()
        if clicked is leave:
            view.merge_abandoned = True
            return True
        return clicked is merged

    def _confirm_discard(self, view: FileDiffView) -> bool:
        """Ask what to do with unsaved changes; False means keep the tab."""
        if not view.is_modified():
            return True
        self.tabs.setCurrentWidget(view)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Save changes?")
        box.setText("Some files have unsaved changes.")
        box.setInformativeText("If you don't save, your changes will be lost.")
        box.setStandardButtons(
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel
        )
        box.setDefaultButton(QMessageBox.StandardButton.Save)
        choice = box.exec()
        if choice == QMessageBox.StandardButton.Cancel:
            return False
        if choice == QMessageBox.StandardButton.Save and not view.save_all():
            QMessageBox.warning(self, "Cannot save", "A modified pane has no file.")
            return False
        return True

    def _restore_geometry(self) -> None:
        """Size, position and maximised state of the last window that was closed."""
        data = settings().value("window/geometry")
        if not data or not self.restoreGeometry(data):
            return
        # A monitor that is gone leaves the window out of reach: start over.
        if not any(screen.availableGeometry().intersects(self.frameGeometry())
                   for screen in QGuiApplication.screens()):
            self.resize(1200, 800)
            if screen := QGuiApplication.primaryScreen():
                self.move(screen.availableGeometry().center() - self.rect().center())

    def closeEvent(self, event) -> None:
        if all(self._confirm_discard(v) and self._confirm_unresolved(v) for v in self.views()):
            settings().setValue("window/geometry", self.saveGeometry())
            for view in list(self._vc_plans):
                self._offer_to_resolve(view, now=True)
                self._forget_view(view)
            event.accept()
        else:
            event.ignore()


def _run_now(command: list[str], files: list[str], refresh: bool, working_dir: str) -> None:
    """A synchronous stand-in for a VcView's command runner."""
    import subprocess

    args = [*command, *(os.path.relpath(f, working_dir) for f in files)]
    try:
        subprocess.run(args, cwd=working_dir, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass


class _NoEditor:
    """Stands in for the focused editor when the current tab has none."""

    def __getattr__(self, name):
        return lambda *a, **k: None
