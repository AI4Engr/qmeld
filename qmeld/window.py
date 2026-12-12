"""Top-level window around a FileDiffView."""
from __future__ import annotations

import os

from PySide6.QtCore import QSettings
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMainWindow, QMessageBox

from qmeld.filediff import FileDiffView


def settings() -> QSettings:
    # Explicit INI format: the same on every platform, and tests can redirect
    # it with QSettings.setPath().
    return QSettings(
        QSettings.Format.IniFormat, QSettings.Scope.UserScope, "qmeld", "qmeld"
    )


class CompareWindow(QMainWindow):
    def __init__(self, view: FileDiffView, parent=None):
        super().__init__(parent)
        self.view = view
        self.setCentralWidget(view)
        view.state_changed.connect(self._update_title)
        self._update_title()
        self.resize(1200, 800)
        self._make_menus()
        view.set_line_numbers(settings().value("view/line_numbers", False, type=bool))
        self.line_numbers_action.setChecked(view.line_numbers_shown())

    # -- menus --------------------------------------------------------------

    def _make_menus(self) -> None:
        v = self.view
        bar = self.menuBar()

        close = QAction("&Close", self)
        close.setShortcut(QKeySequence("Ctrl+W"))
        close.triggered.connect(self.close)
        quit_ = QAction("&Quit", self)
        quit_.setShortcut(QKeySequence("Ctrl+Q"))
        quit_.triggered.connect(self.close)

        file_menu = bar.addMenu("&File")
        file_menu.addAction(v.action("save"))
        file_menu.addAction(v.action("save-all"))
        file_menu.addSeparator()
        file_menu.addAction(close)
        file_menu.addAction(quit_)

        edit = bar.addMenu("&Edit")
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
                edit.addSeparator()
                continue
            # No shortcut here: the text editors already handle these keys
            # themselves, and a second binding would be ambiguous.
            act = QAction(text, self)
            act.setShortcutVisibleInContextMenu(False)
            act.setToolTip(QKeySequence(std).toString())
            act.triggered.connect(
                lambda _c=False, m=method: getattr(self._focused_editor(), m)()
            )
            edit.addAction(act)
        edit.addSeparator()
        for name in ("find", "find-next", "find-previous", "go-to-line"):
            edit.addAction(v.action(name))

        changes = bar.addMenu("&Changes")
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

        view_menu = bar.addMenu("&View")
        self.line_numbers_action = QAction("Show &Line Numbers", self)
        self.line_numbers_action.setCheckable(True)
        self.line_numbers_action.toggled.connect(self._toggle_line_numbers)
        view_menu.addAction(self.line_numbers_action)
        view_menu.addSeparator()
        view_menu.addAction(v.action("previous-pane"))
        view_menu.addAction(v.action("next-pane"))

    def _focused_editor(self):
        return self.view.editors[self.view.focus_pane]

    def _toggle_line_numbers(self, show: bool) -> None:
        self.view.set_line_numbers(show)
        settings().setValue("view/line_numbers", show)

    # -- title and closing --------------------------------------------------

    def _update_title(self) -> None:
        names = [os.path.basename(p) if p else "<unnamed>" for p in self.view.paths]
        mark = "*" if self.view.is_modified() else ""
        self.setWindowTitle(f"{mark}{' — '.join(names)} — qmeld")

    def closeEvent(self, event) -> None:
        if not self.view.is_modified():
            event.accept()
            return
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
            event.ignore()
        elif choice == QMessageBox.StandardButton.Save and not self.view.save_all():
            QMessageBox.warning(self, "Cannot save", "A modified pane has no file.")
            event.ignore()
        else:
            event.accept()
