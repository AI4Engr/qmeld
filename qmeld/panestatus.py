"""The strip under each text pane (Meld's per-pane status bar), and the file
name caption above it."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QPainter, QPalette
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QStyle, QToolButton, QWidget

from qmeld import chrome, icons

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

#: Encodings offered in the status menu: (Python codec, label).
MENU_ENCODINGS = (
    ("utf-8", "Unicode (UTF-8)"),
    ("utf-8-sig", "Unicode (UTF-8 with BOM)"),
    ("utf-16", "Unicode (UTF-16)"),
    ("gb18030", "Chinese Simplified (GB18030)"),
    ("gbk", "Chinese Simplified (GBK)"),
    ("big5", "Chinese Traditional (Big5)"),
    ("shift_jis", "Japanese (Shift_JIS)"),
    ("euc-jp", "Japanese (EUC-JP)"),
    ("cp949", "Korean (CP949)"),
    ("cp1252", "Western (Windows-1252)"),
    ("latin-1", "Western (ISO-8859-1)"),
    ("cp1251", "Cyrillic (Windows-1251)"),
    ("koi8-r", "Cyrillic (KOI8-R)"),
)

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
        painter.drawText(rect, int(self.alignment()), text)  # (left and centred by the label's own setting)
        painter.end()


class PaneStatus(QWidget):
    """Display menu, encoding, language and cursor position of one pane.

    The encoding button opens a menu: read the file again as another encoding,
    write it with another one, or change its line endings.
    """

    reload_requested = Signal(str)  # codec
    save_encoding_requested = Signal(str)
    eol_requested = Signal(str)  # LF, CRLF or CR as the characters themselves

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
        self.encoding = QToolButton(self)
        self.encoding.setAutoRaise(True)
        self.encoding.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.encoding_menu = QMenu(self.encoding)
        self.encoding.setMenu(self.encoding_menu)
        self.encoding.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        self._codec = "utf-8"
        self._eol = "\n"
        self._can_reload = True
        self.encoding_menu.aboutToShow.connect(self._fill_encoding_menu)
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
            pal.setColor(QPalette.ColorRole.ButtonText, quiet)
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

    def set_file(self, encoding: str, eol: str, language: str, guessed: bool = False) -> None:
        self._codec, self._eol = encoding, eol
        self.encoding.setText(encoding_name(encoding) + (" (guessed)" if guessed else ""))
        tip = f"Line endings: {EOL_NAMES.get(eol, repr(eol))}"
        if guessed:
            tip += "\nThe encoding is a guess: click to read the file as another one."
        self.encoding.setToolTip(tip)
        self.language.setText(language)

    def set_reload_enabled(self, enabled: bool) -> None:
        self._can_reload = enabled

    def _fill_encoding_menu(self) -> None:
        menu = self.encoding_menu
        menu.clear()
        for title, signal, current in (
            ("&Reload with Encoding", self.reload_requested, self._codec),
            ("&Save with Encoding", self.save_encoding_requested, self._codec),
        ):
            sub = menu.addMenu(title)
            if signal is self.reload_requested:
                sub.setEnabled(self._can_reload)
            for codec, label in MENU_ENCODINGS:
                act = sub.addAction(label)
                act.setCheckable(True)
                act.setChecked(codec.replace("_", "-") == current.replace("_", "-"))
                act.triggered.connect(lambda _c=False, c=codec, sig=signal: sig.emit(c))
        eols = menu.addMenu("&Line Endings")
        for eol, label in EOL_NAMES.items():
            act = eols.addAction(label)
            act.setCheckable(True)
            act.setChecked(eol == self._eol)
            act.triggered.connect(lambda _c=False, e=eol: self.eol_requested.emit(e))


class PaneHeader(QWidget):
    """Above each pane: a save button and the file's path in a box, like the
    file chooser Meld shows there."""

    save_clicked = Signal()

    def __init__(self, parent=None, save: bool = True, folder: bool = False):
        """``save=False``: no save button (folder views). ``folder=True``: a folder
        icon in front of the path."""
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)
        style = self.style()
        self.save_button = QToolButton(self)
        self.save_button.setToolTip("Save")
        self.save_button.setFixedSize(36, chrome.BUTTON_HEIGHT)
        self.box = QFrame(self)
        self.box.setObjectName("path-box")
        self.box.setFixedHeight(chrome.BUTTON_HEIGHT)
        inner = QHBoxLayout(self.box)
        inner.setContentsMargins(10, 0, 10, 0)
        #: Local / Result / Remote and "read only"; hidden when there is nothing to say.
        self.role = QLabel(self.box)
        self.role.setObjectName("role")
        self.role.hide()
        inner.addWidget(self.role)
        self.icon = QLabel(self.box)
        self.icon.setPixmap(style.standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon).pixmap(16, 16))
        self.icon.setVisible(folder)
        inner.addWidget(self.icon)
        self.label = ElidedLabel(self.box)
        inner.addWidget(self.label, 1)
        layout.addWidget(self.save_button)
        layout.addWidget(self.box, 1)
        self.save_button.clicked.connect(self.save_clicked)
        if save:
            policy = self.save_button.sizePolicy()
            policy.setRetainSizeWhenHidden(True)  # the path box must not jump
            self.save_button.setSizePolicy(policy)
        else:
            self.save_button.hide()
        self._restyle()

    def _restyle(self) -> None:
        """Meld's file chooser: the path in a button-like box, the save button beside it."""
        c = chrome.colors(self.palette())
        self.save_button.setIcon(icons.icon("save", QColor(c["fg"])))
        self.setStyleSheet(
            chrome.button_rules(c, "QToolButton")
            + chrome.button_rules(c, "#path-box")
            + f"""
            QToolButton {{ padding: 0px; }}
            #path-box[accent="true"] {{ border: 1px solid palette(highlight); }}
            #role {{ font-weight: bold; color: palette(highlight); padding-right: 6px; }}
            QLabel {{ background: transparent; color: {c['fg']}; }}
            """
        )

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == event.Type.PaletteChange:
            self._restyle()

    def set_role(self, text: str, accent: bool = False) -> None:
        """The pane's part in a merge ("Local", "Result", "Remote")."""
        self.role.setText(text)
        self.role.setVisible(bool(text))
        self.box.setProperty("accent", accent)
        self.box.style().unpolish(self.box)
        self.box.style().polish(self.box)
