"""Meld's header bar: toolbar, title and window buttons in one row, no menu bar.

Used when the window draws its own frame (``ui/custom_header``): the system
title bar is switched off, this widget moves and maximises the window, and
the menus live behind the button at its right end.
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QMenu, QToolButton, QWidget

from qmeld import chrome
from qmeld.panestatus import ElidedLabel

EDGE = 5  # px of the window border that resizes


def _glyph(kind: str, color: QColor, size: int = 16) -> QIcon:
    """Adwaita's window and menu glyphs: an 8px box with 2px strokes (three
    14x2 bars for the menu), drawn for each scale so they stay sharp."""
    icon = QIcon()
    for dpr in (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0):
        n = round(size * dpr)
        pm = QPixmap(n, n)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(n / size, n / size)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        if kind == "minimize":
            p.drawRect(QRectF(4, 10, 8, 2))
        elif kind == "maximize":
            ring = QPainterPath()
            ring.addRect(QRectF(4, 4, 8, 8))
            ring.addRect(QRectF(6, 6, 4, 4))
            p.drawPath(ring)
        elif kind == "restore":
            p.drawRect(QRectF(6, 3, 7, 1.5))
            p.drawRect(QRectF(11.5, 3, 1.5, 7))
            ring = QPainterPath()
            ring.addRect(QRectF(3, 6, 7, 7))
            ring.addRect(QRectF(4.5, 7.5, 4, 4))
            p.drawPath(ring)
        elif kind == "close":
            p.setPen(QPen(color, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            p.drawLine(QPointF(4.4, 4.4), QPointF(11.6, 11.6))
            p.drawLine(QPointF(4.4, 11.6), QPointF(11.6, 4.4))
        elif kind == "menu":
            for y in (2, 7, 12):
                p.drawRect(QRectF(1, y, 14, 2))
        p.end()
        pm.setDevicePixelRatio(dpr)
        icon.addPixmap(pm)
    return icon


class HeaderBar(QWidget):
    """Draggable top row. ``toolbar`` goes on the left, ``menu`` behind the right button."""

    def __init__(self, window, toolbar, menus: list[QMenu], parent=None):
        super().__init__(parent)
        self.win = window
        self.toolbar = toolbar
        self.setObjectName("header-bar")
        layout = QHBoxLayout(self)
        layout.addWidget(toolbar)
        layout.addStretch(1)
        # The title is centred on the whole bar (not on what is left between the
        # toolbar and the buttons), so it is placed by hand: see ``_place_title``.
        self.title = ElidedLabel(self)
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)
        self.title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        toolbar.installEventFilter(self)  # its width changes with the tab

        self.menu = QMenu(self)
        for m in menus:
            self.menu.addMenu(m)
        self.menu_button = self._button("menu")
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu_button.setMenu(self.menu)
        self.menu_button.setToolTip("Menu")
        layout.addWidget(self.menu_button)
        layout.addSpacing(8)
        self.min_button = self._button("minimize", window=True)
        self.max_button = self._button("maximize", window=True)
        self.close_button = self._button("close", window=True)
        self.min_button.clicked.connect(window.showMinimized)
        self.max_button.clicked.connect(self.toggle_maximized)
        self.close_button.clicked.connect(window.close)
        for b in (self.min_button, self.max_button, self.close_button):
            layout.addWidget(b)
        # Meld's measures: a 47px bar (1px shine, 5px, 34px buttons, 6px, 1px
        # line), 6px at both ends and between buttons.
        layout.setSpacing(6)
        layout.setContentsMargins(6, 6, 6, 7)
        self.setFixedHeight(47)
        self.restyle()

    def colors(self) -> dict[str, str]:
        return chrome.colors(self.palette(), self.win.isActiveWindow() or not self.win.isVisible())

    def restyle(self) -> None:
        """Colours for the scheme and for whether the window is active."""
        c = self.colors()
        self.toolbar.setStyleSheet(chrome.toolbar_style(c))
        self.menu_button.setStyleSheet(
            chrome.button_rules(c) + "QToolButton { padding: 0px; } QToolButton::menu-indicator { image: none; }"
        )
        for b in (self.min_button, self.max_button, self.close_button):
            b.setStyleSheet(chrome.title_button_style(c))
        self.title.setStyleSheet(f"color: {c['fg']};")
        self.refresh_icons()
        self.update()

    def _button(self, kind: str, window: bool = False) -> QToolButton:
        b = QToolButton(self)
        b.setAutoRaise(True)
        b.setProperty("glyph", kind)
        b.setIconSize(QSize(16, 16))
        b.setFixedSize(34 if window else 36, chrome.BUTTON_HEIGHT)
        if window:
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        else:
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        return b

    def refresh_icons(self) -> None:
        """Redraw the glyphs in the current text colour (scheme changes)."""
        color = QColor(chrome.colors(self.palette())["fg"])
        maxed = self.win.isMaximized()
        self.menu_button.setIcon(_glyph("menu", color))
        self.min_button.setIcon(_glyph("minimize", color))
        self.max_button.setIcon(_glyph("restore" if maxed else "maximize", color))
        self.close_button.setIcon(_glyph("close", color))
        self.max_button.setToolTip("Restore" if maxed else "Maximize")

    def set_title(self, text: str) -> None:
        self.title.setText(text)
        self._place_title()

    def _place_title(self) -> None:
        """Centre the title on the bar, as wide as fits between the toolbar and the
        menu button, with the same room kept free on both sides."""
        left = self.toolbar.geometry().right() + 12 if self.toolbar.isVisible() else 0
        right_start = self.menu_button.geometry().left() - 12
        width = max(0, self.width() - 2 * max(left, self.width() - right_start))
        self.title.setGeometry((self.width() - width) // 2, 0, width, self.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_title()

    def eventFilter(self, obj, event):
        if obj is self.toolbar and event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide):
            self._place_title()
        return super().eventFilter(obj, event)

    def toggle_maximized(self) -> None:
        if self.win.isMaximized():
            self.win.showNormal()
        else:
            self.win.showMaximized()
        self.refresh_icons()

    # The empty parts of the bar behave like a title bar.

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and (handle := self.win.windowHandle()):
            handle.startSystemMove()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_maximized()
            event.accept()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.PaletteChange:
            self.restyle()

    def paintEvent(self, event):
        c = self.colors()
        h = self.height()
        p = QPainter(self)
        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0, QColor(c["bar_top"]))
        grad.setColorAt(1 - 4 / h, QColor(c["bar_bottom"]))
        grad.setColorAt(1, QColor(c["bar_foot"]))
        p.fillRect(self.rect(), grad)
        p.fillRect(0, 0, self.width(), 1, QColor(c["bar_shine"]))
        p.fillRect(0, h - 1, self.width(), 1, QColor(c["bar_line"]))
        p.end()


def round_window_corners(window) -> bool:
    """Ask Windows 11 for rounded corners and a shadow on a frameless window.

    Does nothing (and returns False) elsewhere, or on Windows 10, which has
    no such option.
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        hwnd = wintypes.HWND(int(window.winId()))
        dwm = ctypes.windll.dwmapi
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        # 33 = DWMWA_WINDOW_CORNER_PREFERENCE
        if dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref)) != 0:
            return False
        margins = (ctypes.c_int * 4)(0, 0, 1, 0)  # a sliver of "glass" brings the shadow
        dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
    except (ImportError, OSError, AttributeError):  # decoration only: never stop the app
        return False
    return True


def resize_edges(window, global_pos) -> Qt.Edge | None:
    """Which border of ``window`` the point is on (None when inside or maximised)."""
    if window.isMaximized() or window.isFullScreen():
        return None
    g = window.frameGeometry()
    x, y = global_pos.x(), global_pos.y()
    if not g.adjusted(-EDGE, -EDGE, EDGE, EDGE).contains(int(x), int(y)):
        return None
    edges = Qt.Edge(0)
    if x < g.left() + EDGE:
        edges |= Qt.Edge.LeftEdge
    elif x > g.right() - EDGE:
        edges |= Qt.Edge.RightEdge
    if y < g.top() + EDGE:
        edges |= Qt.Edge.TopEdge
    elif y > g.bottom() - EDGE:
        edges |= Qt.Edge.BottomEdge
    return edges or None


def edge_cursor(edges: Qt.Edge) -> Qt.CursorShape:
    h = bool(edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge))
    v = bool(edges & (Qt.Edge.TopEdge | Qt.Edge.BottomEdge))
    if h and v:
        diag = (edges & Qt.Edge.LeftEdge and edges & Qt.Edge.TopEdge) or (
            edges & Qt.Edge.RightEdge and edges & Qt.Edge.BottomEdge
        )
        return Qt.CursorShape.SizeFDiagCursor if diag else Qt.CursorShape.SizeBDiagCursor
    return Qt.CursorShape.SizeHorCursor if h else Qt.CursorShape.SizeVerCursor
