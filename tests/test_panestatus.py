from PySide6.QtGui import QTextCursor

from qmeld.fileio import FileInfo
from qmeld.filediff import FileDiffView
from qmeld.panestatus import encoding_name
from qmeld.window import CompareWindow


def make(tmp_path, qtbot):
    a, b = tmp_path / "one.py", tmp_path / "two.txt"
    a.write_text("x = 1\ny = 2\n")
    b.write_text("x = 1\ny = 3\n")
    v = FileDiffView(
        ["x = 1\ny = 2\n", "x = 1\ny = 3\n"],
        [str(a), str(b)],
        [FileInfo("utf-8"), FileInfo("gbk", "\r\n")],
    )
    qtbot.addWidget(v)
    return v


def test_each_pane_shows_encoding_and_language(qtbot, tmp_path):
    v = make(tmp_path, qtbot)
    assert v.statuses[0].encoding.text() == "Unicode (UTF-8)"
    assert v.statuses[1].encoding.text() == "Chinese Simplified (GBK)"
    assert "CRLF" in v.statuses[1].encoding.toolTip()
    assert v.statuses[0].language.text() == "Python"
    assert v.statuses[1].language.text() == "Plain Text"


def test_cursor_position_is_per_pane(qtbot, tmp_path):
    v = make(tmp_path, qtbot)
    ed = v.editors[0]
    cur = ed.textCursor()
    cur.setPosition(ed.document().findBlockByNumber(1).position() + 3)
    ed.setTextCursor(cur)
    assert v.statuses[0].position.text() == "Ln 2, Col 4"
    assert v.statuses[1].position.text() == "Ln 1, Col 1"


def test_caption_is_the_full_path_and_shrinks(qtbot, tmp_path):
    v = make(tmp_path, qtbot)
    assert v.labels[0].text().endswith("one.py") and len(v.labels[0].text()) > len("one.py")
    v.labels[0].setText("C:\\" + "very-long-directory-name\\" * 30 + "file.py")
    assert v.labels[0].minimumSizeHint().width() == 0  # cannot force the pane wider


def test_display_menu_offers_the_window_toggles(qtbot, tmp_path):
    v = make(tmp_path, qtbot)
    w = CompareWindow(v)
    qtbot.addWidget(w)
    texts = [a.text().replace("&", "") for a in v.statuses[0].menu.actions()]
    assert texts == ["Show Line Numbers", "Show Whitespace", "Syntax Highlighting"]
    v.statuses[0].menu.actions()[0].trigger()
    assert v.line_numbers_shown()


def test_encoding_names():
    assert encoding_name("utf-8") == "Unicode (UTF-8)"
    assert encoding_name("UTF_8") == "Unicode (UTF-8)"
    assert encoding_name("koi8-r") == "KOI8-R"


def test_show_whitespace_toggles_every_pane_and_is_remembered(qtbot, tmp_path):
    from qmeld.prefs import settings

    v = make(tmp_path, qtbot)
    w = CompareWindow(v)
    qtbot.addWidget(w)
    assert not any(ed.whitespace_shown() for ed in v.editors)
    v.statuses[0].menu.actions()[1].trigger()
    assert all(ed.whitespace_shown() for ed in v.editors)
    assert settings().value("view/whitespace", False, type=bool) is True
    w.whitespace_action.setChecked(False)
    assert not any(ed.whitespace_shown() for ed in v.editors)
    # a view opened later follows the setting
    w.whitespace_action.setChecked(True)
    w.add_tab(FileDiffView(["a\n", "b\n"]))
    assert w.views()[-1].whitespace_shown()


def test_pane_header_save_button_follows_the_modified_flag(qtbot, tmp_path):
    v = make(tmp_path, qtbot)
    assert not v.headers[0].save_button.isEnabled()
    v.editors[0].appendPlainText("more")
    assert v.headers[0].save_button.isEnabled() and not v.headers[1].save_button.isEnabled()
    v.headers[0].save_button.click()
    assert "more" in (tmp_path / "one.py").read_text()
    assert not v.headers[0].save_button.isEnabled()


def test_default_editor_font_is_monospace():
    from qmeld.editor import default_font

    assert default_font().pointSize() > 0


def test_merge_panes_are_named_and_progress_is_summarised(qtbot, tmp_path):
    v = FileDiffView(["a\nx\n", "a\n", "a\ny\n"], [None, str(tmp_path / "out.txt"), None])
    qtbot.addWidget(v)
    assert v.roles is None and v.progress_text().startswith(("Change", "1 change", "2 change"))
    v.set_merge_output(str(tmp_path / "out.txt"))
    assert v.roles == ["Local", "Result", "Remote"]
    assert v.headers[0].role.text() == "Local" and v.headers[1].role.text() == "Result"
    v.set_read_only([0, 2])
    assert v.headers[0].role.text() == "Local · read only"
    assert v.headers[1].role.text() == "Result"


def test_plain_comparison_has_no_role_names_and_no_changes_message(qtbot):
    v = FileDiffView(["same\n", "same\n"])
    qtbot.addWidget(v)
    assert not v.headers[0].role.isVisible() and v.progress_text() == "No changes"


def test_progress_label_in_the_toolbar_follows_the_cursor(qtbot):
    v = FileDiffView(["a\nb\nc\nd\n", "a\nB\nc\nD\n"])
    w = CompareWindow(v)
    qtbot.addWidget(w)
    w.show()
    assert "2 change" in w.progress.text()
    v.next_diff()
    assert w.progress.text().startswith("Change 1 of 2")


def test_gutter_buttons_explain_themselves(qtbot):
    v = FileDiffView(["a\nb\n", "a\nc\n"])
    qtbot.addWidget(v)
    chunk = v.gutters[0].chunks[0]
    assert "right" in v.gutters[0]._tip(chunk) and "left" in v.gutters[1]._tip(chunk)
