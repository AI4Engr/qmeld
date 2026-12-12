"""Top-level window around a FileDiffView."""
from __future__ import annotations

import os

from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QMainWindow, QMessageBox

from qmeld.filediff import FileDiffView


class CompareWindow(QMainWindow):
    def __init__(self, view: FileDiffView, parent=None):
        super().__init__(parent)
        self.view = view
        self.setCentralWidget(view)
        view.state_changed.connect(self._update_title)
        self._update_title()
        self.resize(1200, 800)
        QShortcut(QKeySequence("Ctrl+W"), self, activated=self.close)
        QShortcut(QKeySequence("Ctrl+Q"), self, activated=self.close)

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
