import os

import pytest
from PySide6.QtCore import QSettings, Qt

from qmeld import cli
from qmeld.dirtree import Node, ScanOptions, State
from qmeld.dirview import DirView, format_size
from qmeld.filediff import FileDiffView
from qmeld.window import CompareWindow


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path_factory):
    QSettings.setPath(
        QSettings.Format.IniFormat,
        QSettings.Scope.UserScope,
        str(tmp_path_factory.mktemp("settings")),
    )


def make(tmp_path, *trees):
    roots = []
    for i, tree in enumerate(trees):
        root = tmp_path / f"d{i}"
        root.mkdir()
        for rel, text in tree.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        roots.append(str(root))
    return roots


def shown(qtbot, roots, **kw):
    v = DirView(roots, **kw)
    qtbot.addWidget(v)
    v.resize(900, 400)
    v.show()
    v.scan_now()
    return v


def texts(v, pane=0):
    """(depth, name) of each row in a pane, in display order."""
    out = []

    def walk(item, depth):
        for r in range(item.rowCount()):
            out.append((depth, item.child(r, 3 * pane).text()))
            walk(item.child(r, 0), depth + 1)

    walk(v.model.invisibleRootItem(), 0)
    return out


TREES = (
    {"same.txt": "s", "mod.txt": "1", "sub/deep.txt": "x", "only_a.txt": "a"},
    {"same.txt": "s", "mod.txt": "22", "sub/deep.txt": "y"},
)


def test_rows_lined_up_across_panes(qtbot, tmp_path):
    v = shown(qtbot, make(tmp_path, *TREES))
    left, right = texts(v, 0), texts(v, 1)
    assert [n for _d, n in left] == ["d0", "sub", "deep.txt", "mod.txt", "only_a.txt", "same.txt"]
    assert len(left) == len(right)
    # The file that is not in the right folder leaves an empty cell there.
    assert right[left.index((1, "only_a.txt"))][1] == ""
    assert [d for d, _n in left] == [0, 1, 2, 1, 1, 1]


def test_status_line(qtbot, tmp_path):
    v = shown(qtbot, make(tmp_path, *TREES))
    assert v.status.text() == "3 file(s) differ"


def test_identical_status(qtbot, tmp_path):
    same = {"a.txt": "1", "b/c.txt": "2"}
    v = shown(qtbot, make(tmp_path, same, same))
    assert v.status.text() == "Folders are identical"


def test_differing_folders_start_expanded_and_others_not(qtbot, tmp_path):
    trees = (
        {"ok/same.txt": "s", "bad/f.txt": "1"},
        {"ok/same.txt": "s", "bad/f.txt": "2"},
    )
    v = shown(qtbot, make(tmp_path, *trees))
    cmp = v.comparison
    assert v.is_expanded(cmp.find("bad"))
    assert not v.is_expanded(cmp.find("ok"))
    # All panes agree on what is open.
    index = v.index_for(cmp.find("bad"))
    assert all(view.isExpanded(index) for view in v.views)


def test_expanding_in_one_pane_expands_all(qtbot, tmp_path):
    trees = ({"ok/same.txt": "s", "bad/f.txt": "1"}, {"ok/same.txt": "s", "bad/f.txt": "2"})
    v = shown(qtbot, make(tmp_path, *trees))
    index = v.index_for(v.comparison.find("ok"))
    v.views[1].expand(index)
    assert v.views[0].isExpanded(index)
    v.views[0].collapse(index)
    assert not v.views[1].isExpanded(index)


def test_scroll_is_shared(qtbot, tmp_path):
    many = {f"f{i:03}.txt": "1" for i in range(200)}
    other = {f"f{i:03}.txt": "2" for i in range(200)}
    v = shown(qtbot, make(tmp_path, many, other))
    qtbot.waitUntil(lambda: v.views[0].verticalScrollBar().maximum() >= 50)
    v.views[1].verticalScrollBar().setValue(50)
    assert v.views[0].verticalScrollBar().value() == 50


def test_activating_a_file_requests_a_comparison(qtbot, tmp_path):
    roots = make(tmp_path, *TREES)
    v = shown(qtbot, roots)
    got = []
    v.open_requested.connect(got.append)
    v.select_node(v.comparison.find("mod.txt"))
    v.activate_selection()
    assert got == [[os.path.join(r, "mod.txt") for r in roots]]


def test_activating_a_folder_toggles_it(qtbot, tmp_path):
    trees = ({"ok/same.txt": "s", "bad/f.txt": "1"}, {"ok/same.txt": "s", "bad/f.txt": "2"})
    v = shown(qtbot, make(tmp_path, *trees))
    ok = v.comparison.find("ok")
    got = []
    v.open_requested.connect(got.append)
    v.select_node(ok)
    v.activate_selection()
    assert v.is_expanded(ok) and not got
    v.activate_selection()
    assert not v.is_expanded(ok)


def test_refresh_keeps_expansion_and_selection(qtbot, tmp_path):
    trees = ({"ok/same.txt": "s", "bad/f.txt": "1"}, {"ok/same.txt": "s", "bad/f.txt": "2"})
    roots = make(tmp_path, *trees)
    v = shown(qtbot, roots)
    v.select_node(v.comparison.find("bad/f.txt"))
    v.expand_all()
    (tmp_path / "d1" / "bad" / "f.txt").write_text("1")  # now identical
    v.refresh()
    v.scan_now()
    cmp = v.comparison
    assert v.is_expanded(cmp.find("ok"))  # was opened by expand_all
    assert cmp.find("bad/f.txt").state == State.NORMAL
    assert [n.relative_path() for n in v.selected_nodes()] == ["bad/f.txt"]


def test_scan_runs_in_the_background(qtbot, tmp_path):
    v = DirView(make(tmp_path, *TREES))
    qtbot.addWidget(v)
    assert v.scanning
    with qtbot.waitSignal(v.scan_finished, timeout=5000):
        pass
    assert not v.scanning and v.model.rowCount() == 1


def test_update_node_redraws_one_row(qtbot, tmp_path):
    roots = make(tmp_path, *TREES)
    v = shown(qtbot, roots)
    v.select_node(v.comparison.find("mod.txt"))
    (tmp_path / "d1" / "mod.txt").write_text("1")
    v.update_paths([os.path.join(r, "mod.txt") for r in roots])
    assert v.comparison.find("mod.txt").state == State.NORMAL
    assert [n.relative_path() for n in v.selected_nodes()] == ["mod.txt"]
    assert ("mod.txt" in [n for _d, n in texts(v, 1)])


def test_options_are_applied(qtbot, tmp_path):
    v = shown(
        qtbot,
        make(tmp_path, *TREES),
        options=ScanOptions(state_filters=frozenset({State.MODIFIED})),
    )
    assert "same.txt" not in [n for _d, n in texts(v)]
    assert "mod.txt" in [n for _d, n in texts(v)]


def test_format_size():
    assert format_size(-1) == ""
    assert format_size(10) == "10 B"
    assert format_size(2048) == "2.0 KB"
    assert format_size(5 * 1024 * 1024) == "5.0 MB"


# -- tabs ---------------------------------------------------------------------


def window_with_dir(qtbot, tmp_path):
    roots = make(tmp_path, *TREES)
    v = DirView(roots)
    win = CompareWindow(v)
    qtbot.addWidget(win)
    win.show()
    v.scan_now()
    return win, v, roots


def test_opening_a_file_adds_a_tab(qtbot, tmp_path):
    win, v, roots = window_with_dir(qtbot, tmp_path)
    assert win.tabs.count() == 1 and win.view is None
    v.select_node(v.comparison.find("mod.txt"))
    v.activate_selection()
    assert win.tabs.count() == 2
    assert isinstance(win.view, FileDiffView)
    assert win.view.paths == [os.path.join(r, "mod.txt") for r in roots]
    assert win.tabs.tabText(1) == "mod.txt — mod.txt"
    # Activating it again switches to the tab instead of opening another.
    win.tabs.setCurrentIndex(0)
    v.activate_selection()
    assert win.tabs.count() == 2 and win.tabs.currentIndex() == 1


def test_menus_follow_the_current_tab(qtbot, tmp_path):
    win, v, roots = window_with_dir(qtbot, tmp_path)
    assert not win.changes_menu.menuAction().isVisible()
    assert v.action("refresh") in win.file_menu.actions()
    v.select_node(v.comparison.find("mod.txt"))
    v.activate_selection()
    fv = win.view
    assert win.changes_menu.menuAction().isVisible()
    assert fv.action("save") in win.file_menu.actions()
    assert v.action("refresh") not in win.file_menu.actions()
    win.tabs.setCurrentIndex(0)
    assert v.action("refresh") in win.file_menu.actions()


def test_saving_in_a_file_tab_refreshes_the_folder_row(qtbot, tmp_path):
    win, v, roots = window_with_dir(qtbot, tmp_path)
    v.select_node(v.comparison.find("mod.txt"))
    v.activate_selection()
    fv = win.view
    assert v.comparison.find("mod.txt").state == State.MODIFIED
    fv.pull_all_changes(1)  # make the left side equal to the right
    fv.save_all()
    assert v.comparison.find("mod.txt").state == State.NORMAL


def test_missing_side_is_empty_and_saving_creates_it(qtbot, tmp_path):
    win, v, roots = window_with_dir(qtbot, tmp_path)
    v.select_node(v.comparison.find("only_a.txt"))
    v.activate_selection()
    fv = win.view
    assert fv.editors[1].text() == ""
    target = os.path.join(roots[1], "only_a.txt")
    assert not os.path.exists(target)
    fv.editors[1].insertPlainText("a")
    fv.save(1)
    assert open(target).read() == "a"


def test_save_creates_missing_folders(qtbot, tmp_path):
    from qmeld.fileio import FileInfo, save_file

    target = tmp_path / "new" / "deeper" / "f.txt"
    save_file(str(target), "x\n", FileInfo())
    assert target.read_text() == "x\n"


def test_closing_a_tab_keeps_the_others(qtbot, tmp_path):
    win, v, roots = window_with_dir(qtbot, tmp_path)
    v.select_node(v.comparison.find("mod.txt"))
    v.activate_selection()
    assert win.close_tab(1)
    assert win.tabs.count() == 1 and win.tabs.currentWidget() is v


def test_binary_files_are_refused(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    shown_boxes = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: shown_boxes.append(a[2]))
    a, b = tmp_path / "a.bin", tmp_path / "b.bin"
    a.write_bytes(b"\x00\x01\x02")
    b.write_bytes(b"\x00\x01\x03")
    win = CompareWindow(FileDiffView(["x", "y"]))
    qtbot.addWidget(win)
    assert win.open_files([str(a), str(b)]) is None
    assert "Binary" in shown_boxes[0]


# -- command line -------------------------------------------------------------


def test_cli_with_folders_builds_a_dir_view(qtbot, tmp_path):
    roots = make(tmp_path, *TREES)
    args = cli.parse_args(roots)
    assert args.folders
    view = cli.build_view(args)
    qtbot.addWidget(view)
    assert isinstance(view, DirView)
    assert cli.exit_code(view) == 0


def test_cli_folder_and_file_compares_the_namesake(tmp_path):
    roots = make(tmp_path, *TREES)
    f = tmp_path / "mod.txt"
    f.write_text("z")
    args = cli.parse_args([roots[0], str(f)])
    assert not args.folders
    assert args.files == [os.path.join(roots[0], "mod.txt"), str(f)]


def test_cli_rejects_output_with_folders(tmp_path, capsys):
    roots = make(tmp_path, *TREES)
    with pytest.raises(SystemExit):
        cli.parse_args([roots[0], roots[1], roots[0], "-o", "x"])
