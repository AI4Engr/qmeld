import random

import pytest
from PySide6.QtGui import QTextCursor

from qmeld.filediff import FileDiffView, block_lines
from test_incremental import assert_valid


def assert_in_step(view: FileDiffView):
    for i, ed in enumerate(view.editors):
        assert view.model.lines[i] == block_lines(ed), f"pane {i} out of step"
    assert_valid(view.model)


def random_text(rng):
    return "\n".join(f"w{rng.randrange(5)}" for _ in range(rng.randrange(1, 6)))


@pytest.mark.parametrize("panes", [2, 3])
def test_random_qt_edits_keep_model_in_step(qtbot, panes):
    rng = random.Random(99 + panes)
    base = "\n".join(f"l{i % 7}" for i in range(20))
    view = FileDiffView([base] * panes)
    qtbot.addWidget(view)
    for _ in range(400):
        pane = rng.randrange(panes)
        ed = view.editors[pane]
        doc = ed.document()
        cur = QTextCursor(doc)
        op = rng.choice(["insert", "insert", "delete", "undo", "redo", "replace"])
        n = doc.characterCount() - 1
        if op == "undo":
            doc.undo()
        elif op == "redo":
            doc.redo()
        else:
            a = rng.randrange(n + 1)
            b = min(n, a + rng.randrange(0, 12))
            cur.setPosition(a)
            if op in ("delete", "replace"):
                cur.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
                if op == "delete":
                    cur.removeSelectedText()
            if op in ("insert", "replace"):
                cur.insertText(random_text(rng))
        assert_in_step(view)
    assert view.resync_count == 0


def test_nbsp_and_line_separator_survive(qtbot):
    text = "a\xa0b\nc d\ne\x0cf\n"
    assert "\xa0" in text and " " in text
    view = FileDiffView([text, text])
    qtbot.addWidget(view)
    assert view.editors[0].text() == text
    assert view.model.chunks(0, 1) == []
