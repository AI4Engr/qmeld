import pytest
from PySide6.QtCore import QPoint, QPointF, QVariantAnimation, Qt
from PySide6.QtGui import QTextCursor, QWheelEvent
from PySide6.QtWidgets import QApplication

from qmeld import prefs
from qmeld.editor import DiffEditor
from qmeld.filediff import FileDiffView
from qmeld.prefsdialog import PreferencesDialog


def wheel(widget, notches=-1, pixel=0, mods=Qt.KeyboardModifier.NoModifier):
    """Wheel towards you (negative notches) scrolls down."""
    pos = QPointF(10, 10)
    ev = QWheelEvent(
        pos, widget.mapToGlobal(pos), QPoint(0, pixel), QPoint(0, 0 if pixel else 120 * notches),
        Qt.MouseButton.NoButton, mods, Qt.ScrollPhase.NoScrollPhase, False,
    )
    QApplication.sendEvent(widget.viewport(), ev)
    return ev


def make(qtbot, lines=500, size=(400, 200)):
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.setPlainText("\n".join(f"line {i}" for i in range(lines)))
    ed.resize(*size)
    ed.show()
    qtbot.waitExposed(ed)
    return ed


@pytest.fixture
def editor(qtbot):
    return make(qtbot)


# -- pixel positions ----------------------------------------------------------


def test_scrolling_by_pixels_shifts_the_viewport(editor):
    lh = editor.line_height()
    editor.scroll_to_pixel(2 * lh + 7)
    assert editor.verticalScrollBar().value() == 2
    assert editor._sub == 7
    assert editor.pixel_position() == pytest.approx(2 * lh + 7)
    # The first line on screen is partly above the top edge by exactly the shift.
    assert editor.screen_y_for_line(2) == pytest.approx(-7, abs=0.5)
    assert editor.viewport().geometry().top() == editor.contentsRect().top() - 7


def test_text_really_moves_by_the_shift(qtbot, editor):
    editor.scroll_to_pixel(0)
    top0 = editor.viewport().mapToGlobal(QPoint(0, 0)).y() + editor.y_for_line(5)
    editor.scroll_to_pixel(9)
    top9 = editor.viewport().mapToGlobal(QPoint(0, 0)).y() + editor.y_for_line(5)
    assert top0 - top9 == pytest.approx(9, abs=1)  # five lines down, nine pixels up


def test_viewport_height_does_not_change_while_shifting(editor):
    heights = set()
    page = editor.verticalScrollBar().pageStep()
    for px in range(0, 60, 5):
        editor.scroll_to_pixel(px)
        heights.add(editor.viewport().height())
        assert editor.verticalScrollBar().pageStep() == page
    assert len(heights) == 1


def test_the_end_of_the_text_can_be_brought_to_the_bottom_edge(editor):
    editor.scroll_to_pixel(editor.pixel_maximum())
    last = editor.document().blockCount()
    assert editor.screen_y_for_line(last) == pytest.approx(editor.view_height(), abs=1.5)
    # and not one pixel further
    editor.scroll_to_pixel(editor.pixel_maximum() + 100)
    assert editor.screen_y_for_line(last) == pytest.approx(editor.view_height(), abs=1.5)


def test_pixel_position_round_trips(editor):
    for px in (0, 1, 16, 17, 18, 100, 1234.4, editor.pixel_maximum()):
        editor.scroll_to_pixel(px)
        assert editor.pixel_position() == pytest.approx(min(px, editor.pixel_maximum()), abs=1)


def test_line_numbers_follow_the_shift(qtbot, editor):
    editor.set_line_numbers(True)
    editor.scroll_to_pixel(editor.line_height() * 3 + 6)
    nums = editor._numbers
    assert nums.geometry().top() == editor.contentsRect().top()  # the strip itself stays put
    assert nums.height() == editor.view_height()


def test_scroll_signal_fires_for_a_pure_shift(editor):
    hits = []
    editor.scrolled.connect(lambda: hits.append(1))
    editor.scroll_to_pixel(5)  # same line, different shift
    assert hits == [1]
    editor.scroll_to_pixel(5)
    assert hits == [1]  # no change, no signal


def test_scroll_bar_use_resets_the_shift(editor):
    editor.scroll_to_pixel(editor.line_height() * 4 + 8)
    editor.verticalScrollBar().setValue(20)
    assert editor._sub == 0 and editor.pixel_position() == pytest.approx(20 * editor.line_height())


# -- mouse wheel --------------------------------------------------------------


def test_wheel_scrolls_gradually_and_lands_on_the_target(qtbot, editor):
    lh = editor.line_height()
    seen = []
    editor.scrolled.connect(lambda: seen.append(editor.pixel_position()))
    wheel(editor, notches=-1)
    assert editor.pixel_position() == 0  # nothing jumps at once
    goal = QApplication.wheelScrollLines() * lh
    qtbot.waitUntil(lambda: editor.pixel_position() == pytest.approx(goal, abs=1), timeout=2000)
    assert seen == sorted(seen) and len(seen) >= 3
    # Steps are finer than a line.
    assert min(b - a for a, b in zip(seen, seen[1:]) if b > a) < lh
    assert editor._scroll_target in (None, pytest.approx(goal))


def test_notches_in_a_row_accumulate(qtbot, editor):
    lh = editor.line_height()
    lines = QApplication.wheelScrollLines()
    for _ in range(4):
        wheel(editor, notches=-1)
    qtbot.waitUntil(lambda: editor.pixel_position() == pytest.approx(4 * lines * lh, abs=1), timeout=3000)
    wheel(editor, notches=2)
    qtbot.waitUntil(lambda: editor.pixel_position() == pytest.approx(2 * lines * lh, abs=1), timeout=3000)


def test_target_is_clamped_to_the_scroll_range(qtbot, editor):
    wheel(editor, notches=3)  # up at the top
    assert editor._scroll_target is None and editor.pixel_position() == 0
    editor.scroll_to_pixel(editor.pixel_maximum())
    wheel(editor, notches=-5)
    qtbot.wait(300)
    assert editor.pixel_position() == pytest.approx(editor.pixel_maximum(), abs=1)


def test_turned_off_it_jumps_by_whole_lines_at_once(qtbot, editor):
    editor.smooth_scroll = False
    editor.scroll_to_pixel(5)
    wheel(editor, notches=-1)
    assert editor.pixel_position() == pytest.approx(round(5 / editor.line_height() + QApplication.wheelScrollLines()) * editor.line_height(), abs=1)


def test_touchpad_scrolls_by_exact_pixels(qtbot, editor):
    wheel(editor, pixel=-7)  # fingers up: content moves up, we go down 7 px
    assert editor.pixel_position() == pytest.approx(7, abs=1)
    wheel(editor, pixel=-4)
    assert editor.pixel_position() == pytest.approx(11, abs=1)
    wheel(editor, pixel=20)
    assert editor.pixel_position() == 0


def test_modified_wheels_are_left_to_qt(qtbot, editor):
    wheel(editor, notches=-1, mods=Qt.KeyboardModifier.ShiftModifier)
    assert editor._scroll_target is None and editor._scroll_anim.state() == QVariantAnimation.State.Stopped


def test_moving_the_scroll_bar_by_hand_stops_the_animation(qtbot, editor):
    bar = editor.verticalScrollBar()
    wheel(editor, notches=-10)
    qtbot.wait(20)
    bar.setValue(100)  # e.g. dragging the slider
    qtbot.wait(300)
    assert bar.value() == 100 and editor._sub == 0
    assert editor._scroll_target is None


# -- the other panes ----------------------------------------------------------


def two_panes(qtbot):
    text = "\n".join(f"line {i}" for i in range(300))
    v = FileDiffView([text, text])
    qtbot.addWidget(v)
    v.resize(900, 300)
    v.show()
    qtbot.waitExposed(v)
    for ed in v.editors:  # let the scroll bars settle after the first layout
        ed.scroll_to_pixel(1)
        ed.scroll_to_pixel(0)
    return v


def test_other_panes_follow_every_step_in_pixels(qtbot):
    v = two_panes(qtbot)
    left, right = v.editors
    steps = []
    right.scrolled.connect(lambda: steps.append(right.pixel_position()))
    left.scroll_to_pixel(37)
    assert right.pixel_position() == pytest.approx(left.pixel_position(), abs=1.5)
    wheel(left, notches=-2)
    goal = 37 + 2 * QApplication.wheelScrollLines() * left.line_height()
    qtbot.waitUntil(lambda: left.pixel_position() == pytest.approx(goal, abs=1), timeout=2000)
    assert right.pixel_position() == pytest.approx(goal, abs=1.5)
    assert len(steps) >= 3


def test_panes_stay_aligned_across_a_change(qtbot):
    a = "\n".join(f"line {i}" for i in range(100))
    b = "\n".join(["x"] * 20 + [f"line {i}" for i in range(100)])  # 20 extra lines on top
    v = FileDiffView([a, b])
    qtbot.addWidget(v)
    v.resize(900, 300)
    v.show()
    qtbot.waitExposed(v)
    left, right = v.editors
    for px in (0, 13, 100, 333):
        left.scroll_to_pixel(px)
        # Line N of the left is line N+20 of the right; once past the insert
        # they must be on screen at the same height (to a pixel).
        if left.line_position() > 25:
            ly = left.y_for_line(40)
            ry = right.y_for_line(60)
            assert ly == pytest.approx(ry, abs=2)


# -- cursor -------------------------------------------------------------------


def test_cursor_is_kept_inside_the_visible_area(qtbot):
    ed = make(qtbot, lines=100)
    ed.scroll_to_pixel(ed.line_height() * 10 + 9)
    cur = ed.textCursor()
    cur.setPosition(ed.document().findBlockByNumber(10).position())
    ed.setTextCursor(cur)  # line 10 is only partly visible at the top
    qtbot.waitUntil(lambda: ed.y_for_line(10) >= -0.5, timeout=1000)
    cur.setPosition(ed.document().findBlockByNumber(60).position())
    ed.setTextCursor(cur)
    qtbot.waitUntil(lambda: ed.y_for_line(61) - ed._sub <= ed.view_height() + 1, timeout=1000)


# -- preferences --------------------------------------------------------------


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
