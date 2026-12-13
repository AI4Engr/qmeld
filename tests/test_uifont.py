"""The interface font chosen in the preferences."""
import pytest
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import QApplication

from qmeld import prefs


@pytest.fixture(autouse=True)
def restore_font(qtbot):
    prefs.apply_ui_font()  # remembers the system font before anything changes it
    system = QFont(prefs._system_font)
    yield
    QGuiApplication.setFont(system)


def test_default_is_the_system_font(qtbot):
    prefs.apply_ui_font()
    assert QGuiApplication.font().pointSize() == prefs._system_font.pointSize()


def test_chosen_size_applies_and_can_be_undone(qtbot):
    base = prefs._system_font.pointSize()
    prefs.settings().setValue("ui/font_size", base + 4)
    prefs.apply_ui_font()
    assert QGuiApplication.font().pointSize() == base + 4
    prefs.settings().setValue("ui/font_size", 0)
    prefs.apply_ui_font()
    assert QGuiApplication.font().pointSize() == base


def test_dialog_saves_and_window_applies_it(qtbot):
    from qmeld.prefsdialog import PreferencesDialog
    from qmeld.window import CompareWindow

    win = CompareWindow()
    qtbot.addWidget(win)
    dialog = PreferencesDialog(win)
    qtbot.addWidget(dialog)
    assert dialog.ui_system_font.isChecked() and not dialog.ui_font_size.isEnabled()
    dialog.ui_system_font.setChecked(False)
    assert dialog.ui_font_size.isEnabled()
    dialog.ui_font_size.setValue(prefs._system_font.pointSize() + 3)
    dialog.accept()
    win.apply_preferences()
    QApplication.processEvents()  # open windows pick the new font up in the event loop
    assert QGuiApplication.font().pointSize() == prefs._system_font.pointSize() + 3
    assert win.font().pointSize() == prefs._system_font.pointSize() + 3
