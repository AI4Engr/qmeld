import pytest

from qmeld.editor import DiffEditor


def make_editor(qtbot, n=500):
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.setPlainText("\n".join(f"line {i}" for i in range(n)))
    ed.resize(400, 300)
    ed.show()
    qtbot.waitExposed(ed)
    return ed


def actual_top(ed, line):
    block = ed.document().findBlockByNumber(line)
    return ed.blockBoundingGeometry(block).translated(ed.contentOffset()).top()


@pytest.mark.parametrize("scroll", [0, 1, 137, 480])
def test_y_for_line_matches_qt_for_visible_lines(qtbot, scroll):
    ed = make_editor(qtbot)
    ed.verticalScrollBar().setValue(scroll)
    first = ed.firstVisibleBlock().blockNumber()
    for line in range(first, min(first + 15, 500)):
        assert ed.y_for_line(line) == pytest.approx(actual_top(ed, line), abs=0.5)


def test_line_for_y_roundtrip(qtbot):
    ed = make_editor(qtbot)
    ed.verticalScrollBar().setValue(60)
    for line in range(60, 70):
        y = ed.y_for_line(line)
        assert ed.line_for_y(y + 1) == line
        assert ed.line_for_y(y + ed.line_height() - 1) == line


def test_y_for_line_past_end_is_bottom_of_text(qtbot):
    ed = make_editor(qtbot, n=10)
    last = ed.document().blockCount() - 1
    bottom = ed.y_for_line(last) + ed.line_height()
    assert ed.y_for_line(10) == pytest.approx(bottom)
    assert ed.y_for_line(999) == pytest.approx(bottom)
