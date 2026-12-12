import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QTextCursor

from qmeld.filediff import FileDiffView
from qmeld.gutter import ActionMode, classify_action
from qmeld.model import ComparisonModel


def shown(qtbot, texts, size=(900, 400)):
    v = FileDiffView(texts)
    qtbot.addWidget(v)
    v.resize(*size)
    v.show()
    qtbot.waitExposed(v)
    v.grab()  # force a paint so gutters know where their buttons are
    return v


def two_way(qtbot, **kw):
    return shown(qtbot, ["a\nX\nc\nd\n", "a\nb\nc\n"], **kw)


def chunk_of(model, src, dst, idx=0):
    return model.differ.get_chunk(idx, src, dst)


# -- classification (port of ActionGutter._classify_change_actions) ---------


@pytest.mark.parametrize(
    "texts, src, dst, mode, expected",
    [
        # replace chunk: every mode acts
        (["a\nX\nc", "a\nb\nc"], 0, 1, ActionMode.Replace, ActionMode.Replace),
        (["a\nX\nc", "a\nb\nc"], 0, 1, ActionMode.Delete, ActionMode.Delete),
        (["a\nX\nc", "a\nb\nc"], 0, 1, ActionMode.Insert, ActionMode.Insert),
        # source has lines the target lacks ("delete"): copy menu is pointless
        (["a\nX\nc", "a\nc"], 0, 1, ActionMode.Insert, ActionMode.Replace),
        # source has nothing here ("insert"): no button at all
        (["a\nc", "a\nX\nc"], 0, 1, ActionMode.Replace, None),
    ],
)
def test_classify_action(texts, src, dst, mode, expected):
    m = ComparisonModel(texts)
    assert classify_action(chunk_of(m, src, dst), mode) == expected


# -- geometry regression: siblings, not ancestors ---------------------------


def test_viewport_offset_is_relative_to_sibling(qtbot):
    v = two_way(qtbot)
    for gutter in v.gutters:
        ed = v.editors[gutter.source]
        # Same grid row, so the editor's viewport sits a frame width below the
        # gutter's top. The old mapTo() version returned the whole view height.
        assert 0 <= ed.viewport_top_in(gutter) <= 6
    for link in v.linkmaps:
        assert all(0 <= y <= 6 for y in link._offsets()[1])


# -- buttons -----------------------------------------------------------------


def test_buttons_exist_only_for_actionable_chunks(qtbot):
    v = two_way(qtbot)
    forward, backward = v.gutters
    # Left has an extra "X" line (replace) and an extra "d" line (delete);
    # the right side has nothing the left lacks.
    assert [c.tag for _r, c in forward._buttons] == ["replace", "delete"]
    assert [c.tag for _r, c in backward._buttons] == ["replace"]


def click(qtbot, gutter, index=0):
    rect, chunk = gutter._buttons[index]
    qtbot.mouseClick(gutter, Qt.MouseButton.LeftButton, pos=rect.center().toPoint())
    return chunk


def test_click_replace_pushes_chunk(qtbot):
    v = two_way(qtbot)
    click(qtbot, v.gutters[0], 0)
    assert v.editors[1].text() == "a\nX\nc\n"


def test_click_backward_gutter_pulls_into_source_side(qtbot):
    v = two_way(qtbot)
    click(qtbot, v.gutters[1], 0)  # right pane's "b" replaces left's "X"
    assert v.editors[0].text() == "a\nb\nc\nd\n"


def test_shift_mode_deletes_from_source(qtbot):
    v = two_way(qtbot)
    v.action_mode = ActionMode.Delete
    v.grab()
    click(qtbot, v.gutters[0], 0)
    assert v.editors[0].text() == "a\nc\nd\n"


def test_click_outside_button_does_nothing(qtbot):
    v = two_way(qtbot)
    before = [ed.text() for ed in v.editors]
    qtbot.mouseClick(v.gutters[0], Qt.MouseButton.LeftButton, pos=QPoint(5, 380))
    assert [ed.text() for ed in v.editors] == before


def test_buttons_follow_the_text_after_an_edit(qtbot):
    v = two_way(qtbot)
    # Insert lines above the first chunk in the left pane.
    cur = QTextCursor(v.editors[0].document())
    cur.insertText("1\n2\n3\n")
    v.flush()
    v.grab()
    rect, chunk = v.gutters[0]._buttons[0]
    ed = v.editors[0]
    expected = ed.y_for_line(chunk.start_a) + ed.viewport_top_in(v.gutters[0])
    assert rect.top() == pytest.approx(expected + 1)


# -- current chunk -----------------------------------------------------------


def test_current_chunk_follows_cursor(qtbot):
    v = two_way(qtbot)
    ed = v.editors[0]
    ed.setFocus()
    qtbot.waitUntil(lambda: v.focus_pane == 0 and ed.hasFocus())
    ed.setTextCursor(QTextCursor(ed.document().findBlockByNumber(1)))
    assert v.cursor_chunk == 0
    assert ed._current == v.model.pane_chunk(0, 0)
    ed.setTextCursor(QTextCursor(ed.document().findBlockByNumber(0)))
    assert v.cursor_chunk is None
    assert ed._current is None


# -- link map ----------------------------------------------------------------


def numbered(n, change=()):
    return "\n".join(f"CH {i}" if i in change else f"l{i}" for i in range(n))


@pytest.mark.parametrize("panes", [2, 3])
@pytest.mark.parametrize("scroll", [0, 40, 170, 10_000])
def test_linkmap_paints_at_any_scroll_without_error(qtbot, panes, scroll):
    changed = numbered(300, change=range(5, 300, 17))
    base = numbered(300)
    texts = [changed, base] if panes == 2 else [changed, base, changed]
    v = shown(qtbot, texts, size=(1000, 360))
    v.editors[0].verticalScrollBar().setValue(scroll)
    for link in v.linkmaps:
        img = link.grab().toImage()
        assert not img.isNull()


def test_linkmap_draws_a_band_for_a_visible_chunk(qtbot):
    v = shown(qtbot, ["a\nX\nc\nd\ne\n", "a\nb\nc\nd\ne\n"])
    link = v.linkmaps[0]
    img = link.grab().toImage()
    bg = img.pixelColor(2, link.height() - 3)  # far from any chunk
    ed = v.editors[0]
    y = int(ed.y_for_line(1) + ed.viewport_top_in(link) + ed.line_height() / 2)
    mid = img.pixelColor(link.width() // 2, y)
    assert mid != bg  # the band crosses the middle of the widget at the chunk


def test_chunkmap_click_scrolls_pane(qtbot):
    v = shown(qtbot, [numbered(500)] * 2, size=(800, 300))
    cmap = v.chunkmaps[0]
    bar = v.editors[0].verticalScrollBar()
    assert bar.value() == 0
    qtbot.mouseClick(
        cmap, Qt.MouseButton.LeftButton, pos=QPoint(3, int(cmap.height() * 0.8))
    )
    assert bar.value() > bar.maximum() // 2
