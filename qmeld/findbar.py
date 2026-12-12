"""Find bar shown under the panes (Ctrl+F)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QVBoxLayout,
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
    #: The user asked to replace the current match / every match.
    replace_requested = Signal()
    replace_all_requested = Signal()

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

        self.replacement = QLineEdit(self)
        self.replacement.setPlaceholderText("Replace with")
        self.replace_button = QPushButton("Replace", self)
        self.replace_all_button = QPushButton("Replace All", self)
        self.replace_row = QWidget(self)
        rrow = QHBoxLayout(self.replace_row)
        rrow.setContentsMargins(0, 0, 0, 0)
        label = QLabel("Replace:", self)
        find_label = QLabel("Find:", self)
        label.setMinimumWidth(find_label.sizeHint().width())
        rrow.addWidget(label)
        rrow.addWidget(self.replacement, 1)
        rrow.addWidget(self.replace_button)
        rrow.addWidget(self.replace_all_button)
        rrow.addStretch(1)
        self.replace_row.hide()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 3, 6, 3)
        outer.setSpacing(3)
        top = QWidget(self)
        outer.addWidget(top)
        outer.addWidget(self.replace_row)
        layout = QHBoxLayout(top)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(find_label)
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
        self.replace_button.clicked.connect(self.replace_requested)
        self.replace_all_button.clicked.connect(self.replace_all_requested)
        self.replacement.returnPressed.connect(self.replace_requested)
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

    def replace_text(self) -> str:
        return self.replacement.text()

    def set_replace_enabled(self, enabled: bool) -> None:
        """Off when the focused pane cannot be edited."""
        for w in (self.replacement, self.replace_button, self.replace_all_button):
            w.setEnabled(enabled)

    def open_bar(self, initial: str = "", replace: bool = False) -> None:
        if initial:
            self.entry.setText(initial)
        self.replace_row.setVisible(replace)
        self.show()
        field = self.replacement if replace and initial else self.entry
        field.setFocus()
        field.selectAll()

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
