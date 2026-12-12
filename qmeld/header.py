"""Meld's header bar: toolbar, title and window buttons in one row, no menu bar.

Used when the window draws its own frame (``ui/custom_header``): the system
title bar is switched off, this widget moves and maximises the window, and
the menus live behind the button at its right end.
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QToolButton, QWidget

EDGE = 5  # px of the window border that resizes


def _glyph(kind: str, color: QColor, size: int = 16) -> QIcon:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(color, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    s = size * 2
    a, b = s * 0.3, s * 0.7
    if kind == "minimize":
        p.drawLine(QPointF(a, s * 0.5), QPointF(b, s * 0.5))
    elif kind == "maximize":
        p.drawRect(QRectF(a, a, b - a, b - a))
    elif kind == "restore":
        d = s * 0.1
        p.drawRect(QRectF(a, a + d, b - a - d, b - a - d))
        p.drawPolyline([QPointF(a + d, a + d), QPointF(a + d, a), QPointF(b, a), QPointF(b, b - d), QPointF(b - d, b - d)])
    elif kind == "close":
        p.drawLine(QPointF(a, a), QPointF(b, b))
        p.drawLine(QPointF(a, b), QPointF(b, a))
    elif kind == "menu":
        for y in (0.32, 0.5, 0.68):
            p.drawLine(QPointF(a - 1, s * y), QPointF(b + 1, s * y))
    p.end()
    pm.setDevicePixelRatio(2.0)
    return QIcon(pm)


class HeaderBar(QWidget):
    """Draggable top row. ``toolbar`` goes on the left, ``menu`` behind the right button."""

    def __init__(self, window, toolbar, menus: list[QMenu], parent=None):
        super().__init__(parent)
        self.win = window
        self.toolbar = toolbar
        self.setObjectName("header-bar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 3, 0, 3)
        layout.setSpacing(4)
        layout.addWidget(toolbar)
        self.title = QLabel(self)
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)
        self.title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.title.setMinimumWidth(0)
        layout.addWidget(self.title, 1)

        self.menu = QMenu(self)
        for m in menus:
            self.menu.addMenu(m)
        self.menu_button = self._button("menu")
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu_button.setMenu(self.menu)
        self.menu_button.setToolTip("Menu")
        layout.addWidget(self.menu_button)
        layout.addSpacing(6)
        self.min_button = self._button("minimize", window=True)
        self.max_button = self._button("maximize", window=True)
        self.close_button = self._button("close", window=True)
        self.min_button.clicked.connect(window.showMinimized)
        self.max_button.clicked.connect(self.toggle_maximized)
        self.close_button.clicked.connect(window.close)
        for b in (self.min_button, self.max_button, self.close_button):
            layout.addWidget(b)
        self.close_button.setStyleSheet(
            "QToolButton:hover { background: #e81123; border-radius: 0; }"
        )
        self.menu_button.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        self.setAutoFillBackground(True)
        self.refresh_icons()

    def _button(self, kind: str, window: bool = False) -> QToolButton:
        b = QToolButton(self)
        b.setAutoRaise(True)
        b.setProperty("glyph", kind)
        b.setIconSize(QSize(16, 16))
        if window:
            b.setFixedSize(46, 32)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        else:
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        return b

    def refresh_icons(self) -> None:
        """Redraw the glyphs in the current text colour (scheme changes)."""
        color = self.palette().windowText().color()
        maxed = self.win.isMaximized()
        self.menu_button.setIcon(_glyph("menu", color))
        self.min_button.setIcon(_glyph("minimize", color))
        self.max_button.setIcon(_glyph("restore" if maxed else "maximize", color))
        self.close_button.setIcon(_glyph("close", color))
        self.max_button.setToolTip("Restore" if maxed else "Maximize")

    def set_title(self, text: str) -> None:
        self.title.setText(text)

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
            self.refresh_icons()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setPen(self.palette().mid().color())
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        p.end()


def round_window_corners(window) -> bool:
    """Ask Windows 11 for rounded corners and a shadow on a frameless window.

    Does nothing (and returns False) elsewhere, or on Windows 10, which has
    no such option.
    """
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    try:
        hwnd = wintypes.HWND(int(window.winId()))
        dwm = ctypes.windll.dwmapi
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        # 33 = DWMWA_WINDOW_CORNER_PREFERENCE
        if dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref)) != 0:
            return False
        margins = (ctypes.c_int * 4)(0, 0, 1, 0)  # a sliver of "glass" brings the shadow
        dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
    except (OSError, AttributeError):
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
