"""The main window: remembered geometry."""

def test_window_remembers_size_and_position(qtbot):
    from qmeld.window import CompareWindow

    first = CompareWindow()
    qtbot.addWidget(first)
    first.show()
    first.resize(640, 480)
    first.move(20, 30)
    first.close()
    second = CompareWindow()
    qtbot.addWidget(second)
    assert second.size() == first.size()
    assert second.pos() == first.pos()


def test_a_window_saved_off_screen_comes_back_on_screen(qtbot):
    from PySide6.QtGui import QGuiApplication

    from qmeld.window import CompareWindow

    first = CompareWindow()
    qtbot.addWidget(first)
    first.show()
    first.move(30000, 30000)
    first.close()
    second = CompareWindow()
    qtbot.addWidget(second)
    screens = [s.availableGeometry() for s in QGuiApplication.screens()]
    assert any(g.intersects(second.frameGeometry()) for g in screens)


def test_maximised_state_is_remembered(qtbot):
    from qmeld.window import CompareWindow

    first = CompareWindow()
    qtbot.addWidget(first)
    first.showMaximized()
    first.close()
    second = CompareWindow()
    qtbot.addWidget(second)
    second.show()
    assert second.isMaximized()
