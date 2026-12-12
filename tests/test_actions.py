from PySide6.QtGui import QTextCursor

from qmeld.fileio import FileInfo, decode, encode
from qmeld.filediff import FileDiffView


def make(qtbot, texts, **kw):
    view = FileDiffView(texts, **kw)
    qtbot.addWidget(view)
    return view


def put_cursor(view, pane, line):
    ed = view.editors[pane]
    cur = QTextCursor(ed.document().findBlockByNumber(line))
    ed.setTextCursor(cur)
    view.focus_pane = pane


def texts(view):
    return [ed.text() for ed in view.editors]


def test_push_right_replaces_chunk(qtbot):
    v = make(qtbot, ["a\nX\nc\n", "a\nb\nc\n"])
    put_cursor(v, 0, 1)
    v.push_right()
    assert texts(v) == ["a\nX\nc\n", "a\nX\nc\n"]
    assert v.model.chunks(0, 1) == []


def test_push_left_and_undo(qtbot):
    v = make(qtbot, ["a\nX\nc\n", "a\nb\nc\n"])
    put_cursor(v, 1, 1)
    v.push_left()
    assert texts(v)[0] == "a\nb\nc\n"
    v.editors[0].undo()  # one edit block -> one undo step
    assert texts(v)[0] == "a\nX\nc\n"
    assert len(v.model.chunks(0, 1)) == 1


def test_push_insert_chunk_at_end_of_buffer(qtbot):
    v = make(qtbot, ["a\nb", "a\nb\nc\nd"])
    put_cursor(v, 1, 2)
    v.push_left()
    # The left buffer has no final newline, so Meld adds one before the text.
    assert texts(v) == ["a\nb\nc\nd", "a\nb\nc\nd"]
    assert v.model.chunks(0, 1) == []


def test_pull_from_neighbour(qtbot):
    v = make(qtbot, ["a\nX\nc", "a\nb\nc", "a\nZ\nc"])
    put_cursor(v, 1, 1)  # middle pane, focused
    v.pull_left()  # pull from the left neighbour into the middle
    assert texts(v)[1] == "a\nX\nc"


def test_copy_up_and_down(qtbot):
    v = make(qtbot, ["a\nX\nc\n", "a\nb\nc\n"])
    put_cursor(v, 0, 1)
    v.copy_chunk(0, 1, v.model.differ.get_chunk(0, 0, 1), copy_up=True)
    assert texts(v)[1] == "a\nX\nb\nc\n"
    v2 = make(qtbot, ["a\nX\nc\n", "a\nb\nc\n"])
    v2.copy_chunk(0, 1, v2.model.differ.get_chunk(0, 0, 1), copy_up=False)
    assert texts(v2)[1] == "a\nb\nX\nc\n"


def test_delete_change(qtbot):
    v = make(qtbot, ["a\nX\nc\n", "a\nb\nc\n"])
    put_cursor(v, 0, 1)
    v.delete_change()
    assert texts(v)[0] == "a\nc\n"


def test_delete_change_at_end_removes_previous_newline(qtbot):
    v = make(qtbot, ["a\nb", "a"])
    put_cursor(v, 0, 1)
    v.delete_change()
    assert texts(v)[0] == "a"


def test_merge_all_changes(qtbot):
    v = make(qtbot, ["1\n2\n3\nlocal\n", "1\n2\n3\n", "start\n1\n2\n3\n"])
    v.merge_all_changes()
    assert texts(v)[1] == "start\n1\n2\n3\nlocal\n"
    # Middle now differs from each side only by the other side's change.
    assert [c.tag for c in v.model.chunks(1, 0)] == ["delete"]
    assert [c.tag for c in v.model.chunks(1, 2)] == ["delete"]
    assert v.model.differ.conflicts == []


def test_pull_all_changes(qtbot):
    v = make(qtbot, ["a\nX\nc\n", "a\nb\nc\n"])
    put_cursor(v, 1, 0)
    v.pull_all_changes(-1)  # pull everything from the left into the right
    assert texts(v)[1] == "a\nX\nc\n"


def test_navigation(qtbot):
    base = "\n".join(f"l{i}" for i in range(40))
    other = base.replace("l5\n", "C5\n").replace("l30\n", "C30\n")
    v = make(qtbot, [base, other])
    put_cursor(v, 0, 0)
    v.next_diff()
    assert v.cursor_line(0) == 5
    v.next_diff()
    assert v.cursor_line(0) == 30
    v.prev_diff()
    assert v.cursor_line(0) == 5


def test_save_roundtrip_keeps_encoding_and_eol(qtbot, tmp_path):
    raw = "a\r\nb\r\n".encode("utf-8-sig")
    text, info = decode(raw)
    assert text == "a\nb\n" and info == FileInfo("utf-8-sig", "\r\n")
    path = tmp_path / "f.txt"
    path.write_bytes(raw)
    v = make(qtbot, [text, "a\nb\n"], paths=[str(path), None], infos=[info, FileInfo()])
    assert not v.is_modified()
    cur = QTextCursor(v.editors[0].document())
    cur.insertText("new\n")
    assert v.modified_panes() == [0]
    assert v.save(0)
    assert path.read_bytes() == encode("new\na\nb\n", info)
    assert not v.is_modified()
    assert v.save(1) is False  # no path
