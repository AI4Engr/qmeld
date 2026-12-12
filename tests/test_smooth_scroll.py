import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from qmeld import prefs
from qmeld.editor import DiffEditor
from qmeld.filediff import FileDiffView
from qmeld.prefsdialog import PreferencesDialog


def wheel(widget, notches=-1, pixel=False, mods=Qt.KeyboardModifier.NoModifier):
    pos = QPointF(10, 10)
    angle = QPoint(0, 120 * notches)  # negative: wheel towards you = scroll down
    pix = QPoint(0, 15 * notches) if pixel else QPoint(0, 0)
    ev = QWheelEvent(
        pos, widget.mapToGlobal(pos), pix, angle,
        Qt.MouseButton.NoButton, mods, Qt.ScrollPhase.NoScrollPhase, False,
    )
    QApplication.sendEvent(widget.viewport(), ev)
    return ev


@pytest.fixture
def editor(qtbot):
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.setPlainText("\n".join(f"line {i}" for i in range(500)))
    ed.resize(400, 200)
    ed.show()
    qtbot.waitExposed(ed)
    return ed


def test_wheel_scrolls_gradually_and_lands_on_the_target(qtbot, editor):
    bar = editor.verticalScrollBar()
    seen = []
    bar.valueChanged.connect(seen.append)
    wheel(editor, notches=-1)  # one notch down
    assert bar.value() == 0  # nothing jumps at once
    lines = QApplication.wheelScrollLines()
    qtbot.waitUntil(lambda: bar.value() == lines, timeout=2000)
    assert seen == sorted(seen) and len(seen) >= 2  # several steps, never backwards
    assert editor._scroll_target in (None, lines)


def test_notches_in_a_row_accumulate(qtbot, editor):
    bar = editor.verticalScrollBar()
    for _ in range(4):
        wheel(editor, notches=-1)
    lines = QApplication.wheelScrollLines()
    qtbot.waitUntil(lambda: bar.value() == 4 * lines, timeout=3000)
    wheel(editor, notches=2)  # and back up
    qtbot.waitUntil(lambda: bar.value() == 2 * lines, timeout=3000)


def test_target_is_clamped_to_the_scroll_range(qtbot, editor):
    bar = editor.verticalScrollBar()
    wheel(editor, notches=3)  # up at the top
    assert editor._scroll_target is None and bar.value() == 0
    bar.setValue(bar.maximum())
    wheel(editor, notches=-5)
    qtbot.wait(300)
    assert bar.value() == bar.maximum()


def test_turned_off_it_jumps_at_once(qtbot, editor):
    editor.smooth_scroll = False
    wheel(editor, notches=-1)
    assert editor.verticalScrollBar().value() == QApplication.wheelScrollLines()


def test_touchpad_and_modified_wheels_are_left_to_qt(qtbot, editor):
    called = []
    editor._scroll_anim.start = lambda *a: called.append("anim")
    wheel(editor, notches=-1, pixel=True)
    wheel(editor, notches=-1, mods=Qt.KeyboardModifier.ShiftModifier)
    assert called == []


def test_moving_the_scroll_bar_by_hand_stops_the_animation(qtbot, editor):
    bar = editor.verticalScrollBar()
    wheel(editor, notches=-10)
    qtbot.wait(20)
    bar.setValue(100)  # e.g. dragging the slider
    qtbot.wait(300)
    assert bar.value() == 100
    assert editor._scroll_target is None


def test_other_panes_follow_every_step(qtbot):
    text = "\n".join(f"line {i}" for i in range(300))
    v = FileDiffView([text, text])
    qtbot.addWidget(v)
    v.resize(900, 300)
    v.show()
    qtbot.waitExposed(v)
    left, right = v.editors
    steps = []
    right.verticalScrollBar().valueChanged.connect(steps.append)
    wheel(left, notches=-2)
    lines = 2 * QApplication.wheelScrollLines()
    qtbot.waitUntil(lambda: left.verticalScrollBar().value() == lines, timeout=2000)
    assert right.verticalScrollBar().value() == lines
    assert len(steps) >= 2


def test_preference_round_trip_and_dialog(qtbot, tmp_path):
    from PySide6.QtCore import QSettings

    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path))
    assert prefs.load_editor_prefs().smooth_scroll is True
    d = PreferencesDialog()
    qtbot.addWidget(d)
    assert d.smooth.isChecked()
    d.smooth.setChecked(False)
    d.accept()
    assert prefs.load_editor_prefs().smooth_scroll is False
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.apply_prefs(prefs.load_editor_prefs())
    assert ed.smooth_scroll is False
