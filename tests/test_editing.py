import random

import pytest

from qmeld.filediff import FileDiffView
from test_incremental import assert_valid


def assert_in_step(view: FileDiffView):
    for i, ed in enumerate(view.editors):
        assert view.model.lines[i] == ed.lines(), f"pane {i} out of step"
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
        op = rng.choice(["insert", "insert", "delete", "undo", "redo", "replace"])
        n = ed.length()
        if op == "undo":
            ed.undo()
        elif op == "redo":
            ed.redo()
        else:
            # positions are bytes; stay on character boundaries
            a = ed.positionRelative(0, rng.randrange(ed.countCharacters(0, n) + 1))
            b = ed.positionRelative(a, rng.randrange(0, 12))
            if op in ("delete", "replace"):
                ed.delete_range(a, b)
            if op in ("insert", "replace"):
                ed.insert_at(a, random_text(rng))
        assert_in_step(view)
    assert view.resync_count == 0


def test_nbsp_and_line_separator_survive(qtbot):
    text = "a\xa0b\nc d\ne\x0cf\n"
    assert "\xa0" in text and " " in text
    view = FileDiffView([text, text])
    qtbot.addWidget(view)
    assert view.editors[0].text() == text
    assert view.model.chunks(0, 1) == []
