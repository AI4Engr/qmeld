import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QTextCursor

from qmeld import syntax
from qmeld.editor import DiffEditor
from qmeld.filediff import FileDiffView
from qmeld.window import CompareWindow

pytestmark = pytest.mark.skipif(not syntax.available(), reason="Pygments not installed")


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path_factory):
    QSettings.setPath(
        QSettings.Format.IniFormat,
        QSettings.Scope.UserScope,
        str(tmp_path_factory.mktemp("settings")),
    )


def formats(ed, line):
    """(text, foreground colour name or None, bold) runs on a line."""
    block = ed.document().findBlockByNumber(line)
    return [
        (block.text()[r.start : r.start + r.length], r.format.foreground().color().name(), r.format.fontWeight() > 500)
        for r in block.layout().formats()
    ]


def colour_of(ed, line, word):
    for text, colour, _bold in formats(ed, line):
        if text == word:
            return colour
    return None


def test_lexer_choice_by_file_name():
    assert syntax.lexer_for("x/prog.py").name == "Python"
    assert syntax.lexer_for("a.c").name == "C"
    assert syntax.lexer_for("notes.txt") is None  # plain text: nothing to do
    assert syntax.lexer_for("weird.zzzz") is None
    assert syntax.lexer_for(None) is None


def test_lex_lines_splits_multiline_tokens_and_uses_utf16():
    lexer = syntax.lexer_for("a.py")
    lines = ['"""doc', "more", '"""', "x = '😀' + 1"]
    spans = syntax.lex_lines(lexer, lines)
    assert [bool(s) for s in spans] == [True, True, True, True]
    # The docstring covers the whole of its first three lines.
    assert spans[1][0][:2] == (0, 4)
    # '😀' is two UTF-16 units: the number after it starts at column 11.
    start, length, _token = spans[3][-1]
    assert (start, length) == (11, 1)


def test_keywords_get_a_style_and_plain_text_does_not(qtbot, tmp_path):
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.setPlainText("def f():\n    return 1\n")
    hl = syntax.SyntaxHighlighter(ed.document(), syntax.lexer_for("a.py"))
    hl.relex()
    texts = [t for t, _c, _b in formats(ed, 0)]
    assert "def" in texts
    assert not any(t == "f" for t in texts) or colour_of(ed, 0, "f") != colour_of(ed, 0, "def")


def test_multiline_string_state_is_kept(qtbot):
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.setPlainText('x = """\nimport os\n"""\nimport sys')
    hl = syntax.SyntaxHighlighter(ed.document(), syntax.lexer_for("a.py"))
    hl.relex()
    inside = colour_of(ed, 1, "import os")
    keyword_line = [c for t, c, _b in formats(ed, 3) if t == "import"]
    assert inside is not None  # whole line styled as string
    assert keyword_line and keyword_line[0] != inside


def test_edited_lines_are_styled_at_once_and_relexed_later(qtbot):
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.setPlainText("a = 1\nb = 2")
    hl = syntax.SyntaxHighlighter(ed.document(), syntax.lexer_for("a.py"))
    hl.relex()
    cur = ed.textCursor()
    cur.movePosition(QTextCursor.MoveOperation.Start)
    cur.insertText("def ")
    assert "def" in [t for t, _c, _b in formats(ed, 0)]  # no waiting for the timer
    qtbot.waitUntil(lambda: not hl._timer.isActive(), timeout=2000)
    assert hl._cache[0][0] == "def a = 1"


def test_closing_a_docstring_restyles_the_lines_after_it(qtbot):
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.setPlainText('x = 1\n"""\nimport os\n"""')
    hl = syntax.SyntaxHighlighter(ed.document(), syntax.lexer_for("a.py"))
    hl.relex()
    before = colour_of(ed, 2, "import os")
    ed.setPlainText('x = 1\n"""\nimport os')  # string never closed: still a string
    hl.relex()
    assert colour_of(ed, 2, "import os") == before
    ed.setPlainText('x = 1\nimport os')
    hl.relex()
    assert colour_of(ed, 1, "import os") is None  # now code, split in tokens


def test_huge_text_is_left_alone(qtbot, monkeypatch):
    monkeypatch.setattr(syntax, "MAX_CHARS", 10)
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.setPlainText("def f(): pass\n" * 3)
    hl = syntax.SyntaxHighlighter(ed.document(), syntax.lexer_for("a.py"))
    hl.relex()
    assert formats(ed, 0) == []


def test_view_highlights_by_each_panes_file_name(qtbot):
    v = FileDiffView(["def a(): pass", "int main;"], paths=["a.py", "b.c"])
    qtbot.addWidget(v)
    assert v.highlighters == [None, None]
    v.set_syntax_highlighting(True)
    assert v.highlighters[0].lexer.name == "Python"
    assert v.highlighters[1].lexer.name == "C"
    v.set_syntax_highlighting(False)
    assert v.highlighters == [None, None]
    assert formats(v.editors[0], 0) == []


def test_unnamed_panes_are_not_highlighted(qtbot):
    v = FileDiffView(["def a(): pass", "def a(): pass"], paths=["a.py", None])
    qtbot.addWidget(v)
    v.set_syntax_highlighting(True)
    assert v.highlighters[0] is not None and v.highlighters[1] is None


def test_saving_under_a_new_name_changes_the_language(qtbot, tmp_path):
    v = FileDiffView(["x = 1", "x = 1"], paths=[None, None])
    qtbot.addWidget(v)
    v.set_syntax_highlighting(True)
    assert v.highlighters == [None, None]
    v.save(0, str(tmp_path / "new.py"))
    assert v.highlighters[0] is not None


def test_highlighting_does_not_disturb_diff_behaviour(qtbot):
    v = FileDiffView(["a = 1\nb = 2\nc = 3", "a = 1\nb = 5\nc = 3"], paths=["a.py", "b.py"])
    qtbot.addWidget(v)
    v.set_syntax_highlighting(True)
    v.editors[0].insertPlainText("# ")
    qtbot.wait(300)
    assert v.resync_count == 0
    assert len(v.model.chunks(0, 1)) == 1


def test_window_toggle_is_remembered(qtbot):
    win = CompareWindow(FileDiffView(["a", "b"], paths=["a.py", "b.py"]))
    qtbot.addWidget(win)
    assert win.view.syntax_enabled()  # on by default
    win.syntax_action.setChecked(False)
    assert not win.view.syntax_enabled() and win.view.highlighters == [None, None]
    win2 = CompareWindow(FileDiffView(["a", "b"], paths=["a.py", "b.py"]))
    qtbot.addWidget(win2)
    assert not win2.view.syntax_enabled()


def test_growing_past_the_limit_clears_the_styles(qtbot, monkeypatch):
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.setPlainText("def f(): pass")
    hl = syntax.SyntaxHighlighter(ed.document(), syntax.lexer_for("a.py"))
    hl.relex()
    assert formats(ed, 0)
    monkeypatch.setattr(syntax, "MAX_CHARS", 20)
    ed.appendPlainText("x" * 50)
    hl.relex()
    assert formats(ed, 0) == []


def test_very_long_lines_are_skipped_once_not_every_time(qtbot, monkeypatch):
    ed = DiffEditor()
    qtbot.addWidget(ed)
    ed.setPlainText("x = 1\n" + "y = 2; " * 1000)
    hl = syntax.SyntaxHighlighter(ed.document(), syntax.lexer_for("a.py"))
    hl.relex()
    calls = []
    original = hl.rehighlightBlock
    monkeypatch.setattr(hl, "rehighlightBlock", lambda b: calls.append(b.blockNumber()) or original(b))
    hl.relex()
    assert calls == []


def test_a_deleted_highlighter_does_not_fire_late(qtbot):
    ed = DiffEditor()
    qtbot.addWidget(ed)
    hl = syntax.SyntaxHighlighter(ed.document(), syntax.lexer_for("a.py"))
    hl.setDocument(None)
    hl.deleteLater()
    qtbot.wait(50)  # the first-pass timer belongs to the highlighter and dies with it
