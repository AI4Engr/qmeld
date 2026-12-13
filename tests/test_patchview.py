"""A patch file opened as a tab: analysing, previewing and applying."""
import pytest
from PySide6.QtCore import QSettings

from qmeld import cli, patch
from qmeld.filediff import FileDiffView
from qmeld.patchview import PatchView
from qmeld.window import CompareWindow


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path_factory):
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path_factory.mktemp("s")))


PATCH = """diff --git a/a.txt b/a.txt
--- a/a.txt
+++ b/a.txt
@@ -1,3 +1,3 @@
 one
-two
+TWO
 three
diff --git a/b.txt b/b.txt
--- a/b.txt
+++ b/b.txt
@@ -1,2 +1,2 @@
-nope
+yes
 same
diff --git a/c.txt b/c.txt
new file mode 100644
--- /dev/null
+++ b/c.txt
@@ -0,0 +1 @@
+fresh
"""


def setup(tmp_path):
    (tmp_path / "a.txt").write_text("one\ntwo\nthree\n")
    (tmp_path / "b.txt").write_text("different\nsame\n")
    (tmp_path / "p.patch").write_text(PATCH)
    return tmp_path


def open_view(qtbot, tmp_path):
    setup(tmp_path)
    v = PatchView(str(tmp_path / "p.patch"), patch.parse(PATCH), str(tmp_path))
    qtbot.addWidget(v)
    v.show()
    return v


def statuses(v):
    return [a.status for a in v.analyses]


def test_each_file_gets_a_status(qtbot, tmp_path):
    v = open_view(qtbot, tmp_path)
    assert v.strip.value() == 1
    assert statuses(v) == ["applies", "failed", "new"]
    assert [v.tree.topLevelItem(i).text(1) for i in range(3)] == ["Applies cleanly", "Does not apply", "New file"]


def test_apply_all_writes_what_fits_and_leaves_the_rest(qtbot, tmp_path):
    v = open_view(qtbot, tmp_path)
    written = v.apply(confirm=False)
    assert sorted(w.replace("\\", "/").rsplit("/", 1)[1] for w in written) == ["a.txt", "c.txt"]
    assert (tmp_path / "a.txt").read_text() == "one\nTWO\nthree\n"
    assert (tmp_path / "c.txt").read_text() == "fresh\n"
    assert (tmp_path / "b.txt").read_text() == "different\nsame\n"
    assert statuses(v) == ["done", "failed", "done"]


def test_apply_keeps_the_line_endings_of_the_file(qtbot, tmp_path):
    v = open_view(qtbot, tmp_path)
    (tmp_path / "a.txt").write_bytes(b"one\r\ntwo\r\nthree\r\n")
    v.rescan()
    v.apply(confirm=False)
    assert (tmp_path / "a.txt").read_bytes() == b"one\r\nTWO\r\nthree\r\n"


def test_reverse_takes_the_patch_out_again(qtbot, tmp_path):
    v = open_view(qtbot, tmp_path)
    v.apply(confirm=False)
    v.reverse.setChecked(True)
    assert statuses(v)[0] == "applies" and statuses(v)[2] == "delete"
    v.apply(confirm=False)
    assert (tmp_path / "a.txt").read_text() == "one\ntwo\nthree\n"
    assert not (tmp_path / "c.txt").exists()


def test_apply_selected_only_touches_the_selected_rows(qtbot, tmp_path):
    v = open_view(qtbot, tmp_path)
    v.tree.clearSelection()
    v.tree.topLevelItem(2).setSelected(True)
    v.apply(selected_only=True, confirm=False)
    assert (tmp_path / "c.txt").exists()
    assert (tmp_path / "a.txt").read_text() == "one\ntwo\nthree\n"


def test_wrong_folder_says_file_not_found(qtbot, tmp_path):
    v = open_view(qtbot, tmp_path)
    other = tmp_path / "elsewhere"
    other.mkdir()
    v.set_base(str(other))
    assert statuses(v) == ["missing", "missing", "new"]


def test_preview_opens_a_comparison_and_saving_it_applies_the_file(qtbot, tmp_path):
    setup(tmp_path)
    win = CompareWindow()
    qtbot.addWidget(win)
    pv = win.open_patch(str(tmp_path / "p.patch"), base=str(tmp_path))
    pv.tree.clearSelection()
    pv.tree.topLevelItem(0).setSelected(True)
    pv.preview()
    view = win.tabs.currentWidget()
    assert isinstance(view, FileDiffView)
    assert view.editors[0].text() == "one\ntwo\nthree\n" and view.editors[1].text() == "one\nTWO\nthree\n"
    assert view.editors[0].isReadOnly()
    view.save(1)
    assert (tmp_path / "a.txt").read_text() == "one\nTWO\nthree\n"
    assert pv.analyses[0].status == "done"


def test_a_file_that_is_not_a_patch_is_refused(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    (tmp_path / "x.patch").write_text("hello\n")
    win = CompareWindow()
    qtbot.addWidget(win)
    assert win.open_patch(str(tmp_path / "x.patch")) is None and shown


def test_command_line_opens_a_patch(tmp_path):
    setup(tmp_path)
    args = cli.parse_args([str(tmp_path / "p.patch")])
    assert args.patch == str(tmp_path / "p.patch") and not args.start_page


def make_folders(tmp_path):
    left, right = tmp_path / "left", tmp_path / "right"
    for root in (left, right):
        (root / "sub").mkdir(parents=True)
    (left / "same.txt").write_text("s\n")
    (right / "same.txt").write_text("s\n")
    (left / "mod.txt").write_text("1\n2\n3\n")
    (right / "mod.txt").write_text("1\nTWO\n3\n")
    (left / "sub" / "gone.txt").write_text("bye\n")
    (right / "sub" / "new.txt").write_text("hi\n")
    (left / "bin.dat").write_bytes(b"\x00\x01")
    (right / "bin.dat").write_bytes(b"\x00\x02")
    return left, right


def test_folder_patch_turns_the_left_folder_into_the_right_one(qtbot, tmp_path):
    from qmeld.dirview import DirView

    left, right = make_folders(tmp_path)
    v = DirView([str(left), str(right)])
    qtbot.addWidget(v)
    v.scan_now()
    text, skipped = v.patch_text()
    assert skipped == ["bin.dat"]
    for fp in patch.parse(text):
        pass
    pv = PatchView(str(tmp_path / "x.patch"), patch.parse(text), str(left))
    qtbot.addWidget(pv)
    assert pv.strip.value() == 1
    assert all(a.status in ("applies", "new", "delete") for a in pv.analyses)
    pv.apply(confirm=False)
    assert (left / "mod.txt").read_text() == "1\nTWO\n3\n"
    assert (left / "sub" / "new.txt").read_text() == "hi\n"
    assert not (left / "sub" / "gone.txt").exists()


def test_save_patch_from_a_file_comparison(qtbot, tmp_path):
    win = CompareWindow(FileDiffView(["a\nb\n", "a\nB\n"], paths=["x/f.txt", "y/f.txt"]))
    qtbot.addWidget(win)
    out = tmp_path / "out.patch"
    assert win.save_patch(str(out))
    text = out.read_text()
    assert "-b\n+B\n" in text
    assert patch.apply("a\nb\n", patch.parse(text)[0]).text == "a\nB\n"


def test_save_patch_is_not_offered_for_three_way(qtbot, tmp_path):
    win = CompareWindow(FileDiffView(["a\n", "b\n", "c\n"]))
    qtbot.addWidget(win)
    assert win.save_patch(str(tmp_path / "o.patch")) is False
