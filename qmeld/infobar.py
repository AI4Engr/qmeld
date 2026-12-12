"""A one-line notice with buttons, shown under the panes (Meld's info bars)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget


class InfoBar(QWidget):
    """A message and two answers; hidden until ``show_message`` is called."""

    accepted = Signal()
    dismissed = Signal()

    def __init__(self, accept_text: str, dismiss_text: str, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            "InfoBar { background: palette(tooltip-base); border-top: 1px solid palette(mid); }"
            "InfoBar QLabel { color: palette(tooltip-text); }"
        )
        self.label = QLabel(self)
        self.label.setWordWrap(True)
        self.accept_button = QPushButton(accept_text, self)
        self.dismiss_button = QPushButton(dismiss_text, self)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.addWidget(self.label, 1)
        layout.addWidget(self.accept_button)
        layout.addWidget(self.dismiss_button)
        self.accept_button.clicked.connect(self.accepted)
        self.dismiss_button.clicked.connect(self.dismissed)
        self.hide()

    def show_message(self, text: str) -> None:
        self.label.setText(text)
        self.show()
