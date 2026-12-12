from qmeld.filediff import FileDiffView
from qmeld.prefs import settings
from qmeld.window import CompareWindow


def names(window):
    return [a.text().replace("&", "") for a in window.toolbar.actions() if not a.isSeparator()]


def test_toolbar_follows_the_current_tab(qtbot, tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    from qmeld.dirview import DirView

    w = CompareWindow(FileDiffView(["a\n", "b\n"]))
    qtbot.addWidget(w)
    assert "Save" in names(w) and "Next Change" in names(w) and "Push Change Right" in names(w)
    d = DirView([str(tmp_path / "a"), str(tmp_path / "b")])
    w.add_tab(d)
    qtbot.waitUntil(lambda: not d.scanning, timeout=3000)
    assert "Save" not in names(w) and any("Compare" in n for n in names(w))
    w.tabs.setCurrentIndex(0)
    assert "Save" in names(w)


def test_toolbar_buttons_run_the_actions(qtbot):
    v = FileDiffView(["a\nb\n", "a\nc\n"])
    w = CompareWindow(v)
    qtbot.addWidget(w)
    w.show()
    nxt = next(a for a in w.toolbar.actions() if a.text().replace("&", "") == "Next Change")
    nxt.trigger()
    assert v.cursor_chunk is not None


def test_toolbar_can_be_hidden_and_remembers(qtbot):
    w = CompareWindow(FileDiffView(["a\n", "b\n"]))
    qtbot.addWidget(w)
    w.show()
    assert w.toolbar.isVisible()
    w.toolbar_action.setChecked(False)
    assert not w.toolbar.isVisible()
    assert settings().value("view/toolbar", True, type=bool) is False
    w.toolbar_action.setChecked(True)


def test_undo_redo_find_have_drawn_icons(qtbot):
    w = CompareWindow(FileDiffView(["a\n", "b\n"]))
    qtbot.addWidget(w)
    by_name = {a.text().replace("&", ""): a for a in w.toolbar.actions() if not a.isSeparator()}
    for name in ("Undo", "Redo", "Find…"):
        icon = by_name[name].icon()
        assert not icon.isNull()
        assert not icon.pixmap(16, 16).toImage().isNull()


def test_open_paths_opens_files_folders_and_a_file_in_a_folder(qtbot, tmp_path):
    from qmeld.dirview import DirView

    (tmp_path / "x").mkdir()
    (tmp_path / "y").mkdir()
    (tmp_path / "x" / "f.txt").write_text("one\n")
    (tmp_path / "y" / "f.txt").write_text("two\n")
    (tmp_path / "g.txt").write_text("three\n")
    w = CompareWindow(FileDiffView(["a\n", "b\n"]))
    qtbot.addWidget(w)
    assert isinstance(w.open_paths([str(tmp_path / "x"), str(tmp_path / "y")]), DirView)
    fv = w.open_paths([str(tmp_path / "x" / "f.txt"), str(tmp_path / "y" / "f.txt")])
    assert isinstance(fv, FileDiffView)
    # a folder and a file: the file against its namesake in the folder
    fv2 = w.open_paths([str(tmp_path / "x"), str(tmp_path / "y" / "f.txt")])
    assert fv2.paths == [str(tmp_path / "x" / "f.txt"), str(tmp_path / "y" / "f.txt")]


def test_open_paths_refuses_bad_input_without_crashing(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    (tmp_path / "a.txt").write_text("a\n")
    (tmp_path / "d").mkdir()
    w = CompareWindow(FileDiffView(["a\n", "b\n"]))
    qtbot.addWidget(w)
    assert w.open_paths([str(tmp_path / "a.txt")]) is None  # one path
    assert w.open_paths([str(tmp_path / "a.txt"), str(tmp_path / "nope.txt")]) is None
    assert w.open_paths([str(tmp_path / "a.txt"), str(tmp_path / "d")]) is not None  # same-name file in d: created on save
    assert len(shown) == 2


def test_dropping_two_files_compares_them(qtbot, tmp_path):
    from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
    from PySide6.QtGui import QDropEvent

    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("1\n")
    b.write_text("2\n")
    w = CompareWindow(FileDiffView(["x\n", "y\n"]))
    qtbot.addWidget(w)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(a)), QUrl.fromLocalFile(str(b))])
    before = w.tabs.count()
    event = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    w.dropEvent(event)
    assert w.tabs.count() == before + 1
    assert w.view.paths == [str(a), str(b)]


def test_file_menu_offers_open_commands(qtbot):
    w = CompareWindow(FileDiffView(["a\n", "b\n"]))
    qtbot.addWidget(w)
    acts = w.file_menu.actions()
    assert acts[0] is w.new_comparison_action
    assert acts[1] is w.open_files_action and acts[2] is w.open_folders_action
