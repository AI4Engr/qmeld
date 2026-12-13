"""A file changed by another program while it is open."""
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor

from qmeld.filediff import FileDiffView
from qmeld.fileio import load_file


def open_view(qtbot, tmp_path, a=b"one\n", b=b"two\n"):
    paths = []
    for name, data in (("a.txt", a), ("b.txt", b)):
        p = tmp_path / name
        p.write_bytes(data)
        paths.append(str(p))
    texts, infos = zip(*(load_file(p) for p in paths))
    v = FileDiffView(list(texts), paths=paths, infos=list(infos))
    qtbot.addWidget(v)
    v.show()
    return v, paths


def type_into(v, pane, text):
    """A real edit (setPlainText would reset the modified flag)."""
    cur = QTextCursor(v.editors[pane].document())
    cur.movePosition(QTextCursor.MoveOperation.End)
    cur.insertText(text)
    assert v.is_modified(pane)


def touch_later(path, data):
    """Rewrite the file and make sure its mtime differs from before."""
    with open(path, "wb") as f:
        f.write(data)
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))


def test_no_notice_when_nothing_changed(qtbot, tmp_path):
    v, _ = open_view(qtbot, tmp_path)
    assert v.check_external_changes() == []
    assert not v.changebar.isVisible()


def test_notice_names_the_changed_file(qtbot, tmp_path):
    v, paths = open_view(qtbot, tmp_path)
    touch_later(paths[1], b"two changed\n")
    assert v.check_external_changes() == [1]
    assert v.changebar.isVisible()
    assert "b.txt" in v.changebar.label.text() and "a.txt" not in v.changebar.label.text()


def test_reload_takes_the_new_text_and_hides_the_notice(qtbot, tmp_path):
    v, paths = open_view(qtbot, tmp_path)
    touch_later(paths[1], b"two changed\n")
    v.check_external_changes()
    v.changebar.accept_button.click()
    assert v.editors[1].text() == "two changed\n"
    assert not v.changebar.isVisible()
    assert v.check_external_changes() == []
    assert not v.is_modified(1)


def test_ignore_keeps_the_text_and_asks_again_only_after_another_change(qtbot, tmp_path):
    v, paths = open_view(qtbot, tmp_path)
    touch_later(paths[1], b"two changed\n")
    v.check_external_changes()
    v.changebar.dismiss_button.click()
    assert v.editors[1].text() == "two\n" and not v.changebar.isVisible()
    assert v.check_external_changes() == []  # same change: stay quiet
    touch_later(paths[1], b"two changed again\n")
    st = os.stat(paths[1])
    os.utime(paths[1], ns=(st.st_atime_ns, st.st_mtime_ns + 7_000_000_000))
    assert v.check_external_changes() == [1]


def test_saving_after_ignoring_asks_before_overwriting_and_clears_the_notice(qtbot, tmp_path, monkeypatch):
    v, paths = open_view(qtbot, tmp_path)
    touch_later(paths[1], b"theirs\n")
    v.check_external_changes()
    v.changebar.dismiss_button.click()
    type_into(v, 1, "mine\n")
    monkeypatch.setattr(FileDiffView, "confirm_overwrite", lambda self, path: True)
    assert v.save(1)
    assert open(paths[1], "rb").read() == b"two\nmine\n"
    assert v.check_external_changes() == []


def test_notice_warns_about_unsaved_edits(qtbot, tmp_path):
    v, paths = open_view(qtbot, tmp_path)
    type_into(v, 1, "mine\n")
    touch_later(paths[1], b"theirs\n")
    v.check_external_changes()
    assert "unsaved" in v.changebar.label.text()


def test_reload_of_an_edited_pane_asks_first(qtbot, tmp_path, monkeypatch):
    v, paths = open_view(qtbot, tmp_path)
    type_into(v, 1, "mine\n")
    touch_later(paths[1], b"theirs\n")
    monkeypatch.setattr(FileDiffView, "confirm_discard_edits", lambda self, pane: False)
    v.check_external_changes()
    v.changebar.accept_button.click()
    assert v.editors[1].text() == "two\nmine\n"
    assert v.changebar.isVisible()  # still unresolved


def test_a_deleted_file_is_not_reported(qtbot, tmp_path):
    v, paths = open_view(qtbot, tmp_path)
    os.remove(paths[0])
    assert v.check_external_changes() == []


def test_window_checks_the_current_tab_when_activated(qtbot, tmp_path):
    from PySide6.QtWidgets import QApplication

    from qmeld.window import CompareWindow

    win = CompareWindow()
    qtbot.addWidget(win)
    win.show()
    v, paths = open_view(qtbot, tmp_path)
    win.add_tab(v)
    touch_later(paths[0], b"changed\n")
    win._on_application_state(Qt.ApplicationState.ApplicationActive)
    assert v.changebar.isVisible()


def test_unedited_pane_reloads_by_itself_when_the_file_changes(qtbot, tmp_path):
    v, paths = open_view(qtbot, tmp_path)
    touch_later(paths[1], b"two changed\n")
    qtbot.waitUntil(lambda: v.editors[1].text() == "two changed\n", timeout=5000)
    assert not v.changebar.isVisible()
    assert v.changed_panes() == []


def test_edited_pane_is_not_replaced_only_announced(qtbot, tmp_path):
    v, paths = open_view(qtbot, tmp_path)
    type_into(v, 1, "mine")
    touch_later(paths[1], b"theirs\n")
    qtbot.waitUntil(lambda: v.changebar.isVisible(), timeout=5000)
    assert v.editors[1].text() == "two\nmine"


def test_file_replaced_by_rename_is_still_noticed(qtbot, tmp_path):
    v, paths = open_view(qtbot, tmp_path)
    tmp = tmp_path / "b.new"
    tmp.write_bytes(b"swapped in\n")
    st = os.stat(paths[1])
    os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    os.replace(tmp, paths[1])
    qtbot.waitUntil(lambda: v.editors[1].text() == "swapped in\n", timeout=5000)
    # and the next change after the swap is noticed too
    touch_later(paths[1], b"again\n")
    qtbot.waitUntil(lambda: v.editors[1].text() == "again\n", timeout=5000)
