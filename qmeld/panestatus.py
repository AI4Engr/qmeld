"""The strip under each text pane (Meld's per-pane status bar), and the file
name caption above it."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QAction, QPainter, QPalette
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QStyle, QToolButton, QWidget

#: Python codec name -> what to call it. Unknown ones are shown upper-cased.
ENCODING_NAMES = {
    "utf-8": "Unicode (UTF-8)",
    "utf-8-sig": "Unicode (UTF-8 with BOM)",
    "utf-16": "Unicode (UTF-16)",
    "utf-16-le": "Unicode (UTF-16 LE)",
    "utf-16-be": "Unicode (UTF-16 BE)",
    "ascii": "US-ASCII",
    "latin-1": "Western (ISO-8859-1)",
    "iso8859-1": "Western (ISO-8859-1)",
    "cp1252": "Western (Windows-1252)",
    "gbk": "Chinese Simplified (GBK)",
    "gb18030": "Chinese Simplified (GB18030)",
    "big5": "Chinese Traditional (Big5)",
    "shift_jis": "Japanese (Shift_JIS)",
    "euc-jp": "Japanese (EUC-JP)",
    "euc-kr": "Korean (EUC-KR)",
}

EOL_NAMES = {"\n": "Unix/Linux (LF)", "\r\n": "Windows (CRLF)", "\r": "Classic Mac (CR)"}


def encoding_name(encoding: str) -> str:
    key = (encoding or "utf-8").lower().replace("_", "-")
    return ENCODING_NAMES.get(key) or ENCODING_NAMES.get(key.replace("-", "")) or encoding.upper()


class ElidedLabel(QLabel):
    """A caption that shortens itself in the middle instead of widening its pane."""

    def minimumSizeHint(self) -> QSize:
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        rect = self.contentsRect()
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideMiddle, rect.width())
        painter.setPen(self.palette().windowText().color())
        painter.drawText(rect, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), text)
        painter.end()


class PaneStatus(QWidget):
    """Display menu, encoding, language and cursor position of one pane."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 1, 4, 1)
        layout.setSpacing(10)
        self.display = QToolButton(self)
        self.display.setText("Display")
        self.display.setAutoRaise(True)
        self.display.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu = QMenu(self.display)
        self.display.setMenu(self.menu)
        self.encoding = QLabel(self)
        self.language = QLabel(self)
        self.position = QLabel(self)
        layout.addWidget(self.display)
        layout.addStretch(1)
        for label in (self.encoding, self.language, self.position):
            layout.addWidget(label)
        self.position.setMinimumWidth(self.fontMetrics().horizontalAdvance("Ln 99999, Col 999"))
        self.set_position(1, 1)
        self._dim()

    def _dim(self) -> None:
        """Quieter than the text: the status strip is for glancing at."""
        quiet = self.palette().color(QPalette.ColorRole.PlaceholderText)
        for label in (self.encoding, self.language, self.position):
            pal = label.palette()
            pal.setColor(QPalette.ColorRole.WindowText, quiet)
            label.setPalette(pal)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == event.Type.PaletteChange and hasattr(self, "position"):
            self._dim()

    def set_display_actions(self, actions: list[QAction]) -> None:
        self.menu.clear()
        self.menu.addActions(actions)
        self.display.setVisible(bool(actions))

    def set_position(self, line: int, column: int) -> None:
        self.position.setText(f"Ln {line}, Col {column}")

    def set_file(self, encoding: str, eol: str, language: str) -> None:
        self.encoding.setText(encoding_name(encoding))
        self.encoding.setToolTip(f"Line endings: {EOL_NAMES.get(eol, repr(eol))}")
        self.language.setText(language)


class PaneHeader(QWidget):
    """Above each pane: a save button and the file's path in a box, like the
    file chooser Meld shows there."""

    save_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)
        style = self.style()
        self.save_button = QToolButton(self)
        self.save_button.setIcon(style.standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self.save_button.setToolTip("Save")
        self.box = QFrame(self)
        self.box.setObjectName("path-box")
        inner = QHBoxLayout(self.box)
        inner.setContentsMargins(8, 3, 8, 3)
        #: Local / Result / Remote and "read only"; hidden when there is nothing to say.
        self.role = QLabel(self.box)
        self.role.setObjectName("role")
        self.role.hide()
        inner.addWidget(self.role)
        self.label = ElidedLabel(self.box)
        inner.addWidget(self.label, 1)
        layout.addWidget(self.save_button)
        layout.addWidget(self.box, 1)
        self.save_button.clicked.connect(self.save_clicked)
        policy = self.save_button.sizePolicy()
        policy.setRetainSizeWhenHidden(True)  # the path box must not jump
        self.save_button.setSizePolicy(policy)
        self.setStyleSheet(
            """
            QToolButton, #path-box {
                border: 1px solid palette(mid); border-radius: 6px; background: palette(button);
            }
            QToolButton { padding: 3px 6px; border-color: transparent; background: transparent; }
            QToolButton:hover { background: palette(midlight); border-color: palette(mid); }
            QToolButton:pressed { background: palette(mid); }
            #path-box[accent="true"] { border: 1px solid palette(highlight); }
            #role { font-weight: bold; color: palette(highlight); padding-right: 6px; }
            """
        )

    def set_role(self, text: str, accent: bool = False) -> None:
        """The pane's part in a merge ("Local", "Result", "Remote")."""
        self.role.setText(text)
        self.role.setVisible(bool(text))
        self.box.setProperty("accent", accent)
        self.box.style().unpolish(self.box)
        self.box.style().polish(self.box)
