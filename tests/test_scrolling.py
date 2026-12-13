"""Scrolling of the panes: by lines (what Scintilla does), in step with each other."""
import pytest

from qmeld.editor import DiffEditor
from qmeld.filediff import FileDiffView


def make(qtbot, lines=500, size=(400, 200)):
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.set_text("\n".join(f"line {i}" for i in range(lines)))
    ed.resize(*size)
    ed.show()
    qtbot.waitExposed(ed)
    return ed


@pytest.fixture
def editor(qtbot):
    return make(qtbot)


# -- positions ----------------------------------------------------------------


def test_scrolling_to_a_pixel_goes_to_the_nearest_line(editor):
    lh = editor.line_height()
    editor.scroll_to_pixel(2 * lh + 3)
    assert editor.firstVisibleLine() == 2
    assert editor.pixel_position() == pytest.approx(2 * lh)
    assert editor.line_position() == 2
    assert editor.y_for_line(2) == pytest.approx(0)
    editor.scroll_to_pixel(2 * lh + lh * 0.9)
    assert editor.firstVisibleLine() == 3


def test_the_end_of_the_text_can_be_brought_to_the_bottom_edge(editor):
    editor.scroll_to_pixel(editor.pixel_maximum())
    last = editor.line_count()
    assert editor.y_for_line(last) == pytest.approx(editor.view_height(), abs=editor.line_height())
    # and not further
    before = editor.firstVisibleLine()
    editor.scroll_to_pixel(editor.pixel_maximum() + 1000)
    assert editor.firstVisibleLine() == before


def test_scroll_signal_fires_once_per_move(editor):
    hits = []
    editor.scrolled.connect(lambda: hits.append(1))
    editor.setFirstVisibleLine(5)
    assert hits == [1]
    editor.setFirstVisibleLine(5)
    assert hits == [1]  # no change, no signal


def test_visible_lines_count_what_fits(editor):
    assert editor.visible_lines() == pytest.approx(editor.view_height() / editor.line_height())


# -- the other panes ----------------------------------------------------------


def two_panes(qtbot, a=None, b=None):
    text = "\n".join(f"line {i}" for i in range(300))
    v = FileDiffView([a or text, b or text])
    qtbot.addWidget(v)
    v.resize(900, 300)
    v.show()
    qtbot.waitExposed(v)
    return v


def test_other_panes_follow_a_scroll(qtbot):
    v = two_panes(qtbot)
    left, right = v.editors
    steps = []
    right.scrolled.connect(lambda: steps.append(right.firstVisibleLine()))
    left.setFirstVisibleLine(37)
    assert right.firstVisibleLine() == 37
    left.setFirstVisibleLine(40)
    assert steps == [37, 40]


def test_panes_stay_aligned_across_a_change(qtbot):
    a = "\n".join(f"line {i}" for i in range(100))
    b = "\n".join(["x"] * 20 + [f"line {i}" for i in range(100)])  # 20 extra lines on top
    v = two_panes(qtbot, a, b)
    left, right = v.editors
    for line in (0, 13, 100, 333):
        left.setFirstVisibleLine(min(line, 90))
        # Line N of the left is line N+20 of the right; once past the insert
        # they must be on screen at the same height (to a line).
        if left.firstVisibleLine() > 25:
            assert left.y_for_line(40) == pytest.approx(right.y_for_line(60), abs=left.line_height())


# -- cursor -------------------------------------------------------------------


def test_placing_the_cursor_scrolls_it_into_view(qtbot):
    ed = make(qtbot, lines=100)
    ed.place_cursor(60)
    assert ed.firstVisibleLine() <= 60 < ed.firstVisibleLine() + ed.visible_lines()
    ed.place_cursor(2)
    assert ed.firstVisibleLine() <= 2


def test_centering_a_line(qtbot):
    ed = make(qtbot, lines=300)
    ed.center_on_line(100)
    first, shown = ed.firstVisibleLine(), ed.visible_lines()
    assert first < 100 < first + shown
    assert abs((100 - first) - shown / 2) <= 1.5


# -- preferences --------------------------------------------------------------


def test_editor_preferences_round_trip(qtbot, tmp_path):
    from PySide6.QtCore import QSettings

    from qmeld import prefs
    from qmeld.prefsdialog import PreferencesDialog

    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path))
    d = PreferencesDialog()
    qtbot.addWidget(d)
    d.tab_width.setValue(3)
    d.accept()
    assert prefs.load_editor_prefs().tab_width == 3
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.apply_prefs(prefs.load_editor_prefs())
    assert ed.tabWidth() == 3
