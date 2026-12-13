from PySide6.QtCore import QPoint, Qt

from qmeld.filediff import FileDiffView
from qmeld.header import edge_cursor, resize_edges
from qmeld.window import CompareWindow


def make(qtbot, **kw):
    w = CompareWindow(FileDiffView(["a\n", "b\n"]), **kw)
    qtbot.addWidget(w)
    return w


def test_header_replaces_menu_bar_and_system_title(qtbot):
    w = make(qtbot, custom_header=True)
    assert w.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert w.menuWidget() is w.header
    assert w.toolbar.parent() is w.header
    titles = [a.text() for a in w.header.menu.actions()]
    assert titles == ["&File", "&Edit", "&Changes", "&View"]


def test_native_mode_keeps_menu_bar(qtbot):
    w = make(qtbot, custom_header=False)
    assert not (w.windowFlags() & Qt.WindowType.FramelessWindowHint)
    assert w.header is None and w.menuBar().actions()


def test_environment_switches_to_native(qtbot, monkeypatch):
    monkeypatch.setenv("QMELD_NATIVE_TITLEBAR", "1")
    assert make(qtbot).header is None


def test_title_follows_the_window_title(qtbot):
    w = make(qtbot, custom_header=True)
    w.setWindowTitle("something")
    assert w.header.title.text() == "something"


def test_window_buttons(qtbot):
    w = make(qtbot, custom_header=True)
    w.show()
    w.header.max_button.click()
    assert w.isMaximized()
    w.header.max_button.click()
    assert not w.isMaximized()
    w.header.close_button.click()
    assert not w.isVisible()


def test_shortcuts_survive_without_a_menu_bar(qtbot):
    w = make(qtbot, custom_header=True)
    for act in (w.close_tab_action, w.preferences_action, w.quit_action):
        assert act in w.actions()


def test_border_hit_testing(qtbot):
    w = make(qtbot, custom_header=True)
    w.resize(400, 300)
    w.move(100, 100)
    w.show()
    g = w.frameGeometry()
    assert resize_edges(w, QPoint(g.left() + 1, g.center().y())) == Qt.Edge.LeftEdge
    assert resize_edges(w, QPoint(g.right() - 1, g.bottom() - 1)) == Qt.Edge.RightEdge | Qt.Edge.BottomEdge
    assert resize_edges(w, g.center()) is None
    assert edge_cursor(Qt.Edge.LeftEdge) == Qt.CursorShape.SizeHorCursor
    assert edge_cursor(Qt.Edge.TopEdge | Qt.Edge.LeftEdge) == Qt.CursorShape.SizeFDiagCursor
    w.showMaximized()
    assert resize_edges(w, QPoint(w.frameGeometry().left() + 1, 300)) is None


def test_rounding_the_corners_never_raises(qtbot):
    from qmeld.header import round_window_corners

    w = make(qtbot, custom_header=True)
    w.show()
    assert round_window_corners(w) in (True, False)


def test_toolbar_groups_and_meld_sizes(qtbot):
    """Each button knows its place in its group (the style sheet joins them on
    it); ``pos`` would clash with QWidget's own property and never be set."""
    from PySide6.QtWidgets import QToolButton

    w = make(qtbot, custom_header=True)
    w.show()
    buttons = [b for b in w.toolbar.findChildren(QToolButton) if b.isVisible()]
    groups = [b.property("group") for b in buttons]
    assert groups[:3] == ["first", "middle", "last"]  # save, undo, redo
    assert set(groups) <= {"single", "first", "middle", "last"}
    assert all(b.height() == 34 for b in buttons)
    assert w.header.height() == 47


def test_header_colours_follow_activation(qtbot):
    from qmeld import chrome

    w = make(qtbot, custom_header=True)
    w.show()
    active = chrome.colors(w.header.palette(), True)
    backdrop = chrome.colors(w.header.palette(), False)
    assert active["bar_top"] != backdrop["bar_top"]
    assert active["border"] in w.toolbar.styleSheet() or backdrop["border"] in w.toolbar.styleSheet()
