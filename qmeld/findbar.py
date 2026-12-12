"""Find bar shown under the panes (Ctrl+F)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)


class FindBar(QWidget):
    #: Emitted with ``forward`` when the user asks for the next/previous match.
    find_requested = Signal(bool)
    #: Emitted while typing, so the view can search incrementally.
    pattern_edited = Signal()
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entry = QLineEdit(self)
        self.entry.setPlaceholderText("Find")
        self.entry.setClearButtonEnabled(True)
        self.match_case = QCheckBox("Match case", self)
        self.whole_word = QCheckBox("Whole word", self)
        self.regex = QCheckBox("Regex", self)
        self.status = QLabel(self)
        prev_button = QPushButton("▲", self)
        next_button = QPushButton("▼", self)
        close_button = QPushButton("✕", self)
        for button, tip in (
            (prev_button, "Previous match (Shift+F3)"),
            (next_button, "Next match (F3)"),
            (close_button, "Close (Esc)"),
        ):
            button.setToolTip(tip)
            button.setFixedWidth(28)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 3, 6, 3)
        layout.addWidget(QLabel("Find:", self))
        layout.addWidget(self.entry, 1)
        layout.addWidget(prev_button)
        layout.addWidget(next_button)
        for box in (self.match_case, self.whole_word, self.regex):
            layout.addWidget(box)
        layout.addWidget(self.status)
        layout.addWidget(close_button)

        self.entry.textChanged.connect(lambda _text: self.pattern_edited.emit())
        for box in (self.match_case, self.whole_word, self.regex):
            box.toggled.connect(lambda _checked: self.pattern_edited.emit())
        self.entry.returnPressed.connect(lambda: self.find_requested.emit(True))
        prev_button.clicked.connect(lambda: self.find_requested.emit(False))
        next_button.clicked.connect(lambda: self.find_requested.emit(True))
        close_button.clicked.connect(self.close_bar)
        self.hide()

    def pattern(self) -> str:
        return self.entry.text()

    def options(self) -> dict:
        return {
            "match_case": self.match_case.isChecked(),
            "whole_word": self.whole_word.isChecked(),
            "regex": self.regex.isChecked(),
        }

    def set_status(self, text: str, error: bool = False) -> None:
        self.status.setText(text)
        self.status.setStyleSheet("color: #cc3333;" if error else "")

    def open_bar(self, initial: str = "") -> None:
        if initial:
            self.entry.setText(initial)
        self.show()
        self.entry.setFocus()
        self.entry.selectAll()

    def close_bar(self) -> None:
        self.hide()
        self.closed.emit()

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.close_bar()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self.find_requested.emit(False)
        else:
            super().keyPressEvent(event)
