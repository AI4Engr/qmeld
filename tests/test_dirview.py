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
    assert v.status.text() == "4 files · 2 modified · 1 left only"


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
    assert v.action("copy-left") in win.changes_menu.actions()
    assert v.action("refresh") in win.file_menu.actions()
    v.select_node(v.comparison.find("mod.txt"))
    v.activate_selection()
    fv = win.view
    assert fv.action("push-left") in win.changes_menu.actions()
    assert v.action("copy-left") not in win.changes_menu.actions()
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


# -- copy, delete, filters ------------------------------------------------------


def focus(v, pane):
    v.views[pane].setFocus()
    v.focus_pane = pane  # the offscreen platform does not always deliver FocusIn


def refuse_dialogs(monkeypatch, answer=True):
    """Replace the confirm and error boxes; returns the list of what was asked."""
    asked = []
    monkeypatch.setattr(DirView, "_confirm", lambda self, t, x, b: asked.append((t, b)) or answer)
    monkeypatch.setattr(DirView, "_error", lambda self, t, x: asked.append(("error", t)))
    return asked


def test_copy_right_overwrites_and_updates_the_row(qtbot, tmp_path, monkeypatch):
    roots = make(tmp_path, *TREES)
    v = shown(qtbot, roots)
    focus(v, 0)
    v.select_node(v.comparison.find("mod.txt"))
    v.copy_selected(1)
    assert (tmp_path / "d1" / "mod.txt").read_text() == "1"
    assert v.comparison.find("mod.txt").state == State.NORMAL


def test_copy_creates_missing_files_and_folders(qtbot, tmp_path):
    trees = ({"sub/new.txt": "n", "top.txt": "t"}, {"keep.txt": "k"})
    roots = make(tmp_path, *trees)
    v = shown(qtbot, roots)
    focus(v, 0)
    v.select_node(v.comparison.find("sub"))
    v.copy_selected(1)
    v.scan_now()
    assert (tmp_path / "d1" / "sub" / "new.txt").read_text() == "n"
    # Copying a folder refreshes the scan: the rows are now identical.
    assert v.comparison.find("sub/new.txt").state == State.NORMAL


def test_copy_left_from_the_right_pane(qtbot, tmp_path):
    roots = make(tmp_path, {"f": "old"}, {"f": "newer"})
    v = shown(qtbot, roots)
    focus(v, 1)
    v.select_node(v.comparison.find("f"))
    v.copy_selected(-1)
    assert (tmp_path / "d0" / "f").read_text() == "newer"


def test_copy_past_the_last_pane_does_nothing(qtbot, tmp_path):
    roots = make(tmp_path, {"f": "a"}, {"f": "b"})
    v = shown(qtbot, roots)
    focus(v, 1)
    v.select_node(v.comparison.find("f"))
    v.copy_selected(1)
    assert (tmp_path / "d1" / "f").read_text() == "b"
    assert not v.action("copy-right").isEnabled()
    assert v.action("copy-left").isEnabled()


def test_copying_a_folder_over_an_existing_one_asks(qtbot, tmp_path, monkeypatch):
    trees = ({"d/a.txt": "1"}, {"d/b.txt": "2"})
    roots = make(tmp_path, *trees)
    v = shown(qtbot, roots)
    asked = refuse_dialogs(monkeypatch, answer=False)
    focus(v, 0)
    v.select_node(v.comparison.find("d"))
    v.copy_selected(1)
    assert asked and asked[0][1] == "&Replace"
    assert not (tmp_path / "d1" / "d" / "a.txt").exists()  # declined
    refuse_dialogs(monkeypatch, answer=True)
    v.copy_selected(1)
    v.scan_now()
    assert (tmp_path / "d1" / "d" / "a.txt").exists()


def test_copy_error_is_reported(qtbot, tmp_path, monkeypatch):
    roots = make(tmp_path, {"f": "a"}, {})
    v = shown(qtbot, roots)
    asked = refuse_dialogs(monkeypatch)
    (tmp_path / "d1").rmdir()
    (tmp_path / "d1").write_text("not a folder")  # destination root is a file
    focus(v, 0)
    v.select_node(v.comparison.find("f"))
    v.copy_selected(1)
    assert ("error", "Error copying file") in asked


def test_selected_folder_swallows_its_selected_children(qtbot, tmp_path):
    roots = make(tmp_path, {"d/a": "1", "d/b": "2"}, {"x": "x"})
    v = shown(qtbot, roots)
    cmp = v.comparison
    for node in (cmp.find("d"), cmp.find("d/a")):
        index = v.index_for(node)
        v.views[0].selectionModel().select(
            index, v.views[0].selectionModel().SelectionFlag.Select | v.views[0].selectionModel().SelectionFlag.Rows
        )
    assert [n.relative_path() for n in v._top_level_selection()] == ["d"]


def test_delete_moves_to_trash_or_removes(qtbot, tmp_path, monkeypatch):
    from PySide6.QtCore import QFile

    roots = make(tmp_path, *TREES)
    v = shown(qtbot, roots)
    trashed = []

    def fake_trash(path):
        trashed.append(path)
        os.remove(path)
        return True

    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(fake_trash))
    focus(v, 0)
    v.select_node(v.comparison.find("mod.txt"))
    v.delete_selected()
    assert trashed == [os.path.join(roots[0], "mod.txt")]
    node = v.comparison.find("mod.txt")
    assert [e.exists for e in node.entries] == [False, True]
    assert node.state == State.NEW


def test_delete_falls_back_to_permanent_after_confirmation(qtbot, tmp_path, monkeypatch):
    from PySide6.QtCore import QFile

    roots = make(tmp_path, {"f": "a"}, {"f": "a"})
    v = shown(qtbot, roots)
    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(lambda p: False))
    asked = refuse_dialogs(monkeypatch, answer=False)
    focus(v, 0)
    v.select_node(v.comparison.find("f"))
    v.delete_selected()
    assert (tmp_path / "d0" / "f").exists() and asked  # declined
    refuse_dialogs(monkeypatch, answer=True)
    v.delete_selected()
    assert not (tmp_path / "d0" / "f").exists()


def test_deleting_the_only_copy_refreshes_the_tree(qtbot, tmp_path, monkeypatch):
    from PySide6.QtCore import QFile

    roots = make(tmp_path, {"only.txt": "a", "k": "1"}, {"k": "1"})
    v = shown(qtbot, roots)
    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(lambda p: os.remove(p) or True))
    focus(v, 0)
    v.select_node(v.comparison.find("only.txt"))
    v.delete_selected()
    v.scan_now()
    assert v.comparison.find("only.txt") is None


def test_status_filter_actions_rescan(qtbot, tmp_path):
    v = shown(qtbot, make(tmp_path, *TREES))
    assert "same.txt" in [n for _d, n in texts(v)]
    v.action("show-same").setChecked(False)
    v.scan_now()
    assert "same.txt" not in [n for _d, n in texts(v)]
    assert "mod.txt" in [n for _d, n in texts(v)]
    v.action("show-same").setChecked(True)
    v.scan_now()
    assert "same.txt" in [n for _d, n in texts(v)]


def test_name_filter_action_toggles_a_filter(qtbot, tmp_path):
    roots = make(tmp_path, {"a.pyc": "1", "b.txt": "1"}, {"a.pyc": "2", "b.txt": "2"})
    v = shown(qtbot, roots)
    assert "a.pyc" not in [n for _d, n in texts(v)]
    binaries = next(a for a in v.name_filter_actions if a.text() == "Binaries")
    binaries.setChecked(False)
    v.scan_now()
    assert "a.pyc" in [n for _d, n in texts(v)]


def test_text_filter_action_changes_the_result(qtbot, tmp_path):
    roots = make(tmp_path, {"f.py": "x = 1  # a\n"}, {"f.py": "x = 1  # b\n"})
    v = shown(qtbot, roots)
    assert v.comparison.find("f.py").state == State.MODIFIED
    comment = next(a for a in v.text_filter_actions if a.text() == "Script Comment")
    comment.setChecked(True)
    v.scan_now()
    assert v.comparison.find("f.py").state == State.NOCHANGE


def test_dir_tab_menus_list_filters_and_copy(qtbot, tmp_path):
    win, v, roots = window_with_dir(qtbot, tmp_path)
    assert win.changes_menu.menuAction().isVisible()
    assert v.action("copy-right") in win.changes_menu.actions()
    assert v.action("show-new") in win.view_menu.actions()
    titles = [m.title() for m in win.view_menu.findChildren(type(win.view_menu))]
    assert "File &Name Filters" in titles


def test_shortcuts_do_not_clash_with_the_file_view(qtbot, tmp_path):
    win, v, roots = window_with_dir(qtbot, tmp_path)
    v.select_node(v.comparison.find("mod.txt"))
    v.activate_selection()
    keys = {}
    for widget in (v, win.view):
        for act in widget.actions():
            for k in act.shortcuts():
                keys.setdefault(k.toString(), set()).add(act)
    # Alt+Left means push in a file tab and copy in a folder tab, never both
    # in the same widget tree.
    assert len(keys["Alt+Left"]) == 2


# -- change navigation and saved options ----------------------------------------


NAV = (
    {"a.txt": "1", "b/same.txt": "s", "b/diff.txt": "1", "c.txt": "same", "z.txt": "1"},
    {"a.txt": "2", "b/same.txt": "s", "b/diff.txt": "2", "c.txt": "same", "z.txt": "2"},
)


def test_next_and_previous_change(qtbot, tmp_path):
    v = shown(qtbot, make(tmp_path, *NAV))
    seen = []
    while v.goto_change(1):
        seen.append(v.current_node().relative_path())
    assert seen == ["b/diff.txt", "a.txt", "z.txt"]  # display order: folders first
    assert v.goto_change(-1)
    assert v.current_node().relative_path() == "a.txt"
    assert v.goto_change(-1) and v.current_node().relative_path() == "b/diff.txt"
    assert not v.goto_change(-1)


def test_next_change_opens_collapsed_folders(qtbot, tmp_path):
    v = shown(qtbot, make(tmp_path, *NAV))
    v.collapse_all()
    assert not v.is_expanded(v.comparison.find("b"))
    v.goto_change(1)
    assert v.current_node().relative_path() == "b/diff.txt"
    assert v.is_expanded(v.comparison.find("b"))


def test_change_navigation_actions_and_keys(qtbot, tmp_path):
    v = shown(qtbot, make(tmp_path, *NAV))
    v.action("next-change").trigger()
    assert v.current_node().relative_path() == "b/diff.txt"
    v.action("previous-change").trigger()  # nothing before it
    assert v.current_node().relative_path() == "b/diff.txt"


def test_no_changes_means_nowhere_to_go(qtbot, tmp_path):
    same = {"a": "1"}
    v = shown(qtbot, make(tmp_path, same, same))
    assert not v.goto_change(1)


def test_options_are_saved_and_restored(qtbot, tmp_path):
    v = shown(qtbot, make(tmp_path, *NAV))
    v.action("show-same").setChecked(False)
    v.action("ignore-case").setChecked(True)
    next(a for a in v.name_filter_actions if a.text() == "Binaries").setChecked(False)
    next(a for a in v.text_filter_actions if a.text() == "Script Comment").setChecked(True)

    v2 = DirView(v.roots)
    qtbot.addWidget(v2)
    assert not v2.action("show-same").isChecked()
    assert v2.action("show-modified").isChecked()
    assert v2.action("ignore-case").isChecked()
    assert not next(a for a in v2.name_filter_actions if a.text() == "Binaries").isChecked()
    assert next(a for a in v2.name_filter_actions if a.text() == "Backups").isChecked()
    assert next(a for a in v2.text_filter_actions if a.text() == "Script Comment").isChecked()
    assert not next(a for a in v2.text_filter_actions if a.text() == "C Comment").isChecked()


def test_explicit_options_are_not_saved(qtbot, tmp_path):
    v = shown(qtbot, make(tmp_path, *NAV), options=ScanOptions())
    v.action("ignore-case").setChecked(True)
    v2 = DirView(v.roots)
    qtbot.addWidget(v2)
    assert not v2.action("ignore-case").isChecked()


def test_turning_every_status_off_is_remembered(qtbot, tmp_path):
    v = shown(qtbot, make(tmp_path, *NAV))
    for k in ("same", "modified", "new"):
        v.action(f"show-{k}").setChecked(False)
    v2 = DirView(v.roots)
    qtbot.addWidget(v2)
    assert not any(v2.action(f"show-{k}").isChecked() for k in ("same", "modified", "new"))


# -- regressions from code review --------------------------------------------------


def test_saving_after_the_folder_tab_was_closed_is_harmless(qtbot, tmp_path):
    win, v, roots = window_with_dir(qtbot, tmp_path)
    v.select_node(v.comparison.find("mod.txt"))
    v.activate_selection()
    fv = win.view
    win.close_tab(0)
    qtbot.wait(50)
    fv.editors[0].insertPlainText("x")
    assert fv.save(0)  # used to raise: the folder view was already deleted


def test_refreshing_during_a_scan_keeps_the_open_folders(qtbot, tmp_path):
    trees = ({"ok/same.txt": "s", "bad/f.txt": "1"}, {"ok/same.txt": "s", "bad/f.txt": "2"})
    v = shown(qtbot, make(tmp_path, *trees))
    v.expand_all()
    v.refresh()
    v.refresh()  # second refresh while the first scan has not finished
    v.scan_now()
    assert v.is_expanded(v.comparison.find("ok"))


def test_explicit_options_survive_reloading_filters(qtbot, tmp_path):
    opts = ScanOptions()
    opts.name_filters = opts.name_filters[:1]
    v = shown(qtbot, make(tmp_path, *TREES), options=opts)
    v.reload_filters()
    assert len(v.options.name_filters) == 1


def test_empty_status_selection_is_remembered_exactly(qtbot, tmp_path):
    from qmeld import prefs

    opts = ScanOptions(state_filters=frozenset())
    prefs.save_scan_options(opts)
    assert prefs.load_scan_options().state_filters == frozenset()


def test_copying_several_rows_keeps_them_selected(qtbot, tmp_path):
    trees = ({"a": "1", "b": "1", "c": "1"}, {"a": "2", "b": "2", "c": "2"})
    v = shown(qtbot, make(tmp_path, *trees))
    focus(v, 0)
    sel = v.views[0].selectionModel()
    for name in ("a", "b", "c"):
        sel.select(v.index_for(v.comparison.find(name)), sel.SelectionFlag.Select | sel.SelectionFlag.Rows)
    v.copy_selected(1)
    assert sorted(n.relative_path() for n in v.selected_nodes()) == ["a", "b", "c"]
    assert all((tmp_path / "d1" / n).read_text() == "1" for n in "abc")


def test_updating_a_row_keeps_its_folder_open(qtbot, tmp_path):
    trees = ({"d/f": "1", "d/g": "1"}, {"d/f": "2", "d/g": "1"})
    v = shown(qtbot, make(tmp_path, *trees))
    d = v.comparison.find("d")
    assert v.is_expanded(d)
    v.update_node(v.comparison.find("d/f"))
    assert v.is_expanded(d)


def test_unreadable_entries_report_a_readable_message(qtbot, tmp_path, monkeypatch):
    import errno

    from qmeld import dirtree

    roots = make(tmp_path, {"f": "1"}, {"f": "1"})
    real = os.lstat

    def lstat(p, *a, **k):
        if p.endswith("f") and "d0" in p:
            raise OSError(errno.EACCES, "Permission denied")
        return real(p, *a, **k)

    monkeypatch.setattr(dirtree.os, "lstat", lstat)
    cmp = dirtree.DirComparison(roots, ScanOptions(state_filters=frozenset(State)))
    list(cmp.scan())
    errors = [n.message for n in cmp.rows() if n.kind == Node.ERROR]
    assert errors == ["f: Permission denied"]


def test_summary_counts_follow_the_filters(qtbot, tmp_path):
    v = shown(qtbot, make(tmp_path, *TREES))
    assert v.summary_text() == "4 files · 2 modified · 1 left only"
    v.set_status_filter("same", False)  # hide identical files
    v.scan_now()
    assert v.summary_text() == "3 files · 2 modified · 1 left only"
    v.set_status_filter("modified", False)
    v.scan_now()
    assert v.summary_text() == "1 file · 1 left only"


def test_three_way_summary_names_the_panes(qtbot, tmp_path):
    v = shown(
        qtbot,
        make(tmp_path, {"a.txt": "1", "x.txt": "x"}, {"a.txt": "1", "y.txt": "y"}, {"a.txt": "2"}),
    )
    text = v.summary_text()
    assert text.startswith("3 files") and "1 left only" in text and "1 middle only" in text


def test_copying_over_a_newer_file_asks_first(qtbot, tmp_path, monkeypatch):
    import os
    import time

    roots = make(tmp_path, *TREES)
    src, dst = tmp_path / "d0" / "mod.txt", tmp_path / "d1" / "mod.txt"
    now = time.time()
    os.utime(src, (now - 3600, now - 3600))  # the source is older
    os.utime(dst, (now, now))
    v = shown(qtbot, roots)
    focus(v, 0)
    v.select_node(v.comparison.find("mod.txt"))
    asked = refuse_dialogs(monkeypatch, answer=False)
    v.copy_selected(1)
    assert asked and "newer" in asked[0][0] and dst.read_text() == "22"  # declined: untouched
    asked.clear()
    refuse_dialogs(monkeypatch, answer=True)
    v.copy_selected(1)
    assert dst.read_text() == "1"


def test_copying_over_an_older_file_does_not_ask(qtbot, tmp_path, monkeypatch):
    roots = make(tmp_path, *TREES)  # written in order: the destination is not older, but within 2 s
    v = shown(qtbot, roots)
    focus(v, 0)
    v.select_node(v.comparison.find("mod.txt"))
    asked = refuse_dialogs(monkeypatch)
    v.copy_selected(1)
    assert not asked


def test_next_change_skips_files_that_differ_only_in_filtered_text(qtbot, tmp_path):
    """Meld issue #105: with a text filter on, a file whose only difference is
    filtered out is not a change to stop at."""
    trees = (
        {"a.py": "x = 1  # old\n", "b.py": "y = 1\n"},
        {"a.py": "x = 1  # new\n", "b.py": "y = 2\n"},
    )
    v = shown(qtbot, make(tmp_path, *trees))
    for f in v.options.text_filters:
        f.active = f.label == "Script Comment"
    v.refresh()
    v.scan_now()
    seen = []
    while v.goto_change(1):
        seen.append(v.current_node().relative_path())
    assert seen == ["b.py"]


# -- many files: compared in parallel, progress, stopping ------------------------


def big_trees(tmp_path, n=60):
    left = {f"d{i % 6}/f{i}.txt": f"file {i}\n" for i in range(n)}
    right = dict(left)
    for i in range(0, n, 10):
        right[f"d{i % 6}/f{i}.txt"] = f"file {i} changed\n"
    return make(tmp_path, left, right)


def test_parallel_comparison_gives_the_same_states_as_one_at_a_time(qtbot, tmp_path, monkeypatch):
    import qmeld.dirtree as dirtree

    roots = big_trees(tmp_path)
    v = shown(qtbot, roots)
    parallel = {n.relative_path(): n.state for n in v.comparison.rows() if n.kind == Node.ITEM}
    monkeypatch.setattr(dirtree, "compare_many", lambda options, groups: [options.compare(g) for g in groups])
    w = shown(qtbot, roots)
    serial = {n.relative_path(): n.state for n in w.comparison.rows() if n.kind == Node.ITEM}
    assert parallel == serial and sum(s == State.MODIFIED for s in parallel.values()) == 6


def test_compare_many_keeps_the_order(tmp_path):
    from qmeld.dirtree import ScanOptions, compare_many

    groups = []
    for i in range(12):
        a, b = tmp_path / f"a{i}", tmp_path / f"b{i}"
        a.write_text("x" * i)
        b.write_text("x" * i + ("y" if i % 3 == 0 else ""))
        groups.append([str(a), str(b)])
    opts = ScanOptions()
    assert compare_many(opts, groups) == [opts.compare(g) for g in groups]


def test_status_counts_files_while_scanning(qtbot, tmp_path):
    v = DirView(big_trees(tmp_path, 30))
    qtbot.addWidget(v)
    seen = []
    steps = v.comparison.scan()
    seen = list(steps)
    assert any("files" in m and m != "Scanning" for m in seen)
    assert "30 files" in seen[-1] or "files" in seen[-1]


def test_stop_ends_the_scan_and_says_so(qtbot, tmp_path):
    v = DirView(big_trees(tmp_path))
    qtbot.addWidget(v)
    v.show()
    assert v.scanning and v.stop_button.isVisibleTo(v)
    v._pump(budget=0.0)  # one step only
    v.stop_scan()
    assert not v.scanning and v.scan_stopped
    assert not v.stop_button.isVisibleTo(v)
    assert v.status.text().startswith("Stopped")
    assert "identical" not in v.status.text()
    v.refresh()  # a new scan starts normally
    v.scan_now()
    assert not v.scan_stopped and "Stopped" not in v.status.text()


def test_escape_stops_and_does_nothing_when_idle(qtbot, tmp_path):
    v = DirView(big_trees(tmp_path))
    qtbot.addWidget(v)
    v.show()
    v.action("stop").trigger()
    assert v.scan_stopped
    v.action("stop").trigger()  # idle: harmless
    assert v.scan_stopped


def test_huge_files_skip_the_text_filters(tmp_path):
    from qmeld.dirtree import ScanOptions

    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("x = 1  # one\n" * 50)
    b.write_text("x = 1  # two\n" * 50)
    opts = ScanOptions()
    for f in opts.text_filters:
        f.active = f.label == "Script Comment"
    filtered = opts.compare([str(a), str(b)])
    opts.text_filter_max_bytes = 10  # these files count as huge now
    unfiltered = opts.compare([str(a), str(b)])
    assert filtered != unfiltered  # filtered: same after comments; unfiltered: different


def test_new_file_in_a_watched_folder_shows_up_by_itself(qtbot, tmp_path):
    roots = make(tmp_path, {"a.txt": "1\n"}, {"a.txt": "1\n"})
    v = shown(qtbot, roots)
    v.WATCH_DELAY_MS = 100
    v._watch_timer.setInterval(100)
    assert ("only.txt" not in [n for _d, n in texts(v, 0)])
    (tmp_path / "d0" / "only.txt").write_text("x\n")
    qtbot.waitUntil(lambda: "only.txt" in [n for _d, n in texts(v, 0)], timeout=5000)


def test_changed_file_content_is_noticed(qtbot, tmp_path):
    roots = make(tmp_path, {"a.txt": "1\n"}, {"a.txt": "1\n"})
    v = shown(qtbot, roots)
    v._watch_timer.setInterval(100)
    assert v.summary_counts()["modified"] == 0
    p = tmp_path / "d1" / "a.txt"
    p.write_text("changed, longer\n")
    st = os.stat(p)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    qtbot.waitUntil(lambda: not v.scanning and v.summary_counts()["modified"] == 1, timeout=5000)
