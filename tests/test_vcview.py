import os
import shutil
import subprocess

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMessageBox

from qmeld import cli
from qmeld.dirtree import Node, State
from qmeld.filediff import FileDiffView
from qmeld.vctree import find_vcs
from qmeld.vcview import CommitDialog, VcView
from qmeld.window import CompareWindow

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path_factory):
    QSettings.setPath(
        QSettings.Format.IniFormat,
        QSettings.Scope.UserScope,
        str(tmp_path_factory.mktemp("settings")),
    )


def git(repo, *args, check=True):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
        cwd=repo, check=check, capture_output=True, text=True,
    )


def write(repo, rel, text):
    p = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", newline="") as f:
        f.write(text)
    return p


@pytest.fixture
def repo(tmp_path):
    r = str(tmp_path / "repo")
    os.mkdir(r)
    git(r, "init", "-q")
    for rel, text in (("keep.txt", "keep\n"), ("mod.txt", "one\n"), ("sub/deep.txt", "deep\n")):
        write(r, rel, text)
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "init")
    return os.path.abspath(r)


def make_view(qtbot, repo, filters=None):
    v = VcView(find_vcs(repo)[0](repo), filters=filters or {"flatten", "modified", "unknown"})
    qtbot.addWidget(v)
    v.resize(800, 400)
    v.show()
    v.scan_now()
    return v


def rows(v):
    return {
        os.path.relpath(n.entries[0].path, v.comparison.location).replace("\\", "/"): n
        for n in v.comparison.rows()
        if n.kind == Node.ITEM
    }


def wait_idle(qtbot, v):
    qtbot.waitUntil(lambda: not v.busy(), timeout=15000)
    v.scan_now()


def test_shows_changed_and_unversioned_files(qtbot, repo):
    write(repo, "mod.txt", "two\n")
    write(repo, "new.txt", "n\n")
    v = make_view(qtbot, repo)
    r = rows(v)
    assert set(r) == {"mod.txt", "new.txt"}
    top = v.model.item(0, 0)
    cells = {top.child(i, 0).text(): (top.child(i, 1).text(), top.child(i, 2).text()) for i in range(top.rowCount())}
    assert cells["mod.txt"][0] == "Modified"
    assert cells["new.txt"][0] == "Unversioned"
    assert v.status.text() == "2 file(s) shown"
    write(repo, "sub/deep.txt", "x" + chr(10))
    v.refresh()
    v.scan_now()
    top = v.model.item(0, 0)
    locations = {top.child(i, 0).text(): top.child(i, 3).text() for i in range(top.rowCount())}
    assert locations["deep.txt"] == "sub" and locations["new.txt"] == ""


def test_clean_repository_says_so(qtbot, repo):
    v = make_view(qtbot, repo)
    assert v.status.text() == "No changes to show"


def test_filter_actions_rescan_and_are_remembered(qtbot, repo):
    write(repo, "mod.txt", "two\n")
    v = VcView(find_vcs(repo)[0](repo))
    qtbot.addWidget(v)
    v.scan_now()
    assert set(rows(v)) == {"mod.txt"}
    v.action("filter-flatten").setChecked(False)
    v.scan_now()
    assert "keep.txt" not in rows(v)  # still only modified
    v.action("filter-normal").setChecked(True)
    v.scan_now()
    assert "keep.txt" in rows(v) and "sub" in rows(v)
    v2 = VcView(find_vcs(repo)[0](repo))
    qtbot.addWidget(v2)
    assert v2.action("filter-normal").isChecked() and not v2.action("filter-flatten").isChecked()


def test_tree_mode_expands_folders_with_changes(qtbot, repo):
    write(repo, "sub/deep.txt", "changed\n")
    v = make_view(qtbot, repo, {"modified", "normal"})
    r = rows(v)
    assert v.is_expanded(r["sub"])
    assert r["sub"].entries[0].is_dir


def test_valid_actions_and_enabled_state(qtbot, repo):
    write(repo, "mod.txt", "two\n")
    write(repo, "new.txt", "n\n")
    v = make_view(qtbot, repo)
    v.select_node(rows(v)["mod.txt"])
    assert v.action("vc-commit").isEnabled() and v.action("vc-revert").isEnabled()
    v.select_node(rows(v)["new.txt"])
    assert v.action("vc-add").isEnabled()
    assert not v.action("vc-commit").isEnabled() and not v.action("vc-revert").isEnabled()


def test_add_then_commit(qtbot, repo, monkeypatch):
    write(repo, "new.txt", "n\n")
    v = make_view(qtbot, repo)
    v.select_node(rows(v)["new.txt"])
    v.add()
    wait_idle(qtbot, v)
    assert rows(v)["new.txt"].state == State.NEW
    assert "git add" in v.console.toPlainText()
    for var, value in (("NAME", "t"), ("EMAIL", "t@t")):
        monkeypatch.setenv(f"GIT_AUTHOR_{var}", value)
        monkeypatch.setenv(f"GIT_COMMITTER_{var}", value)
    monkeypatch.setattr(VcView, "_ask_commit_message", lambda self, files: "add new")
    v.select_node(rows(v)["new.txt"])
    v.commit()
    wait_idle(qtbot, v)
    assert "new.txt" not in rows(v)
    assert "add new" in git(repo, "log", "-1", "--format=%s").stdout


def test_revert_asks_first(qtbot, repo, monkeypatch):
    p = write(repo, "mod.txt", "two\n")
    v = make_view(qtbot, repo)
    v.select_node(rows(v)["mod.txt"])
    monkeypatch.setattr(VcView, "_confirm", lambda *a: False)
    v.revert()
    assert not v.busy() and open(p).read() == "two\n"
    monkeypatch.setattr(VcView, "_confirm", lambda *a: True)
    v.revert()
    wait_idle(qtbot, v)
    assert open(p).read() == "one\n" and "mod.txt" not in rows(v)


def test_unstage(qtbot, repo):
    write(repo, "mod.txt", "two\n")
    git(repo, "add", "mod.txt")
    v = make_view(qtbot, repo)
    assert rows(v)["mod.txt"].entries[0].meta == "Staged"
    v.select_node(rows(v)["mod.txt"])
    v.unstage()
    wait_idle(qtbot, v)
    assert rows(v)["mod.txt"].entries[0].meta == ""


def test_remove_from_version_control(qtbot, repo):
    v = make_view(qtbot, repo, {"flatten", "modified", "normal"})
    # nothing changed, so pick a normal file from a non-flat tree
    v.action("filter-flatten").setChecked(False)
    v.scan_now()
    v.select_node(rows(v)["keep.txt"])
    v.remove()
    wait_idle(qtbot, v)
    assert rows(v)["keep.txt"].state == State.REMOVED


def test_failed_commands_are_shown_in_the_console(qtbot, repo):
    v = make_view(qtbot, repo)
    v.vc.add(v.runner, [os.path.join(repo, "no-such-file.txt")])
    wait_idle(qtbot, v)
    assert "exit status" in v.console.toPlainText()
    assert not v.console.isHidden()


def test_commands_run_one_after_another(qtbot, repo):
    write(repo, "a.txt", "a\n")
    write(repo, "b.txt", "b\n")
    v = make_view(qtbot, repo)
    v.vc.add(v.runner, [os.path.join(repo, "a.txt")])
    v.vc.add(v.runner, [os.path.join(repo, "b.txt")])
    wait_idle(qtbot, v)
    assert {"a.txt", "b.txt"} <= set(rows(v))
    assert all(rows(v)[n].state == State.NEW for n in ("a.txt", "b.txt"))


def test_commit_dialog_needs_a_message(qtbot):
    d = CommitDialog(["a"], "prefilled")
    qtbot.addWidget(d)
    assert d.text() == "prefilled"
    d.message.setPlainText("   ")
    d._accept()
    assert d.result() == 0
    d.message.setPlainText("fix it")
    d._accept()
    assert d.result() == 1 and d.text() == "fix it"


def test_next_and_previous_change(qtbot, repo):
    write(repo, "mod.txt", "two\n")
    write(repo, "sub/deep.txt", "x\n")
    v = make_view(qtbot, repo)
    seen = []
    while v.goto_change(1):
        seen.append(os.path.relpath(v.current_node().entries[0].path, repo).replace("\\", "/"))
    assert seen == ["mod.txt", "sub/deep.txt"]
    assert v.goto_change(-1)


# -- in the window ----------------------------------------------------------------


def window_for(qtbot, repo):
    v = VcView(find_vcs(repo)[0](repo))
    win = CompareWindow(v)
    qtbot.addWidget(win)
    win.show()
    v.scan_now()
    return win, v


def test_compare_opens_working_file_against_head(qtbot, repo):
    write(repo, "mod.txt", "two\n")
    win, v = window_for(qtbot, repo)
    v.select_node(rows(v)["mod.txt"])
    v.compare_selection()
    fv = win.view
    assert isinstance(fv, FileDiffView) and win.tabs.count() == 2
    assert [e.text() for e in fv.editors] == ["two\n", "one\n"]
    assert fv.label_overrides == [None, "mod.txt — repository"]
    assert win.tabs.tabText(1) == "mod.txt (working, repository)"
    assert fv.editors[1].isReadOnly() and not fv.editors[0].isReadOnly()
    # The repository side cannot be changed through chunk actions either.
    fv.replace_chunk(0, 1, fv.model.differ.get_chunk(0, 0, 1))
    assert fv.editors[1].text() == "one\n"
    # Activating again switches to the existing tab.
    win.tabs.setCurrentIndex(0)
    v.compare_selection()
    assert win.tabs.count() == 2
    # Closing removes the temporary copy.
    temp = win._vc_plans[fv][1].temps[0]
    assert os.path.exists(temp)
    win.close_tab(1)
    assert not os.path.exists(temp)


def test_saving_in_the_compare_tab_refreshes_the_status(qtbot, repo):
    write(repo, "mod.txt", "two\n")
    win, v = window_for(qtbot, repo)
    v.select_node(rows(v)["mod.txt"])
    v.compare_selection()
    fv = win.view

    fv.replace_chunk(1, 0, fv.model.differ.get_chunk(0, 1, 0))  # working := repository
    fv.save(0)
    v.scan_now()
    assert "mod.txt" not in rows(v)


def make_conflict(repo):
    git(repo, "checkout", "-q", "-b", "other")
    write(repo, "mod.txt", "theirs\n")
    git(repo, "commit", "-q", "-am", "theirs")
    git(repo, "checkout", "-q", "-")
    write(repo, "mod.txt", "ours\n")
    git(repo, "commit", "-q", "-am", "ours")
    git(repo, "merge", "other", check=False)


def test_conflict_opens_three_panes_and_can_be_resolved(qtbot, repo, monkeypatch):
    make_conflict(repo)
    win, v = window_for(qtbot, repo)
    node = rows(v)["mod.txt"]
    assert node.state == State.CONFLICT
    v.select_node(node)
    v.compare_selection()
    fv = win.view
    assert fv.num_panes == 3
    assert fv.labels[0].text().startswith("mod.txt — local") and fv.labels[2].text().startswith("mod.txt — remote")
    assert win.tabs.tabText(1) == "mod.txt (local, merge, remote)"
    assert [fv.editors[i].isReadOnly() for i in range(3)] == [True, False, True]
    assert fv.paths[1] == os.path.join(repo, "mod.txt")  # saves into the working file
    fv.editors[1].setPlainText("resolved\n")
    fv.save(1)
    assert open(os.path.join(repo, "mod.txt")).read() == "resolved\n"
    asked = []
    monkeypatch.setattr(CompareWindow, "_ask_resolved", lambda self, name: asked.append(name) or True)
    win.close_tab(1)
    assert asked == ["mod.txt"]
    wait_idle(qtbot, v)
    assert "mod.txt" not in rows(v) or rows(v)["mod.txt"].state != State.CONFLICT


def test_vc_menus(qtbot, repo):
    win, v = window_for(qtbot, repo)
    assert v.action("vc-commit") in win.changes_menu.actions()
    assert v.action("filter-flatten") in win.view_menu.actions()
    assert win.tabs.tabText(0) == "repo (Git)"


# -- command line -----------------------------------------------------------------


def test_cli_single_folder_in_a_repository(qtbot, repo):
    args = cli.parse_args([repo])
    assert args.vc is not None
    view = cli.build_view(args)
    qtbot.addWidget(view)
    assert isinstance(view, VcView) and cli.exit_code(view) == 0


def test_cli_single_file_uses_its_folder(repo):
    args = cli.parse_args([os.path.join(repo, "mod.txt")])
    assert args.vc[1] == repo


def test_cli_single_path_outside_a_repository_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr("qmeld.vctree.find_vcs", lambda path: [])
    with pytest.raises(SystemExit) as e:
        cli.parse_args([str(tmp_path)])
    assert e.value.code == 2


# -- regressions from code review --------------------------------------------------


def test_delete_locally_skips_children_of_a_selected_folder(qtbot, repo, monkeypatch):
    from PySide6.QtCore import QFile

    write(repo, "sub/deep.txt", "changed\n")
    v = make_view(qtbot, repo, {"modified", "normal"})
    trashed = []

    def trash(path):
        trashed.append(os.path.relpath(path, repo).replace("\\", "/"))
        return True

    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(trash))
    monkeypatch.setattr(VcView, "_confirm", lambda *a: pytest.fail("no prompt expected"))
    sel = v.tree.selectionModel()
    for name in ("sub", "sub/deep.txt"):
        sel.select(v.index_for(rows(v)[name]), sel.SelectionFlag.Select | sel.SelectionFlag.Rows)
    v.delete_locally()
    assert trashed == ["sub"]


def test_empty_filter_selection_is_remembered(qtbot, repo):
    v = VcView(find_vcs(repo)[0](repo))
    qtbot.addWidget(v)
    for k in ("flatten", "modified"):
        v.action(f"filter-{k}").setChecked(False)
    v2 = VcView(find_vcs(repo)[0](repo))
    qtbot.addWidget(v2)
    assert v2.filters == frozenset()


def test_saving_after_the_vc_tab_was_closed_is_harmless(qtbot, repo):
    write(repo, "mod.txt", "two\n")
    win, v = window_for(qtbot, repo)
    v.select_node(rows(v)["mod.txt"])
    v.compare_selection()
    fv = win.view
    win.close_tab(0)
    qtbot.wait(50)
    fv.editors[0].insertPlainText("x")
    assert fv.save(0)


def test_quitting_resolves_a_merged_conflict_before_exiting(qtbot, repo, monkeypatch):
    make_conflict(repo)
    win, v = window_for(qtbot, repo)
    v.select_node(rows(v)["mod.txt"])
    v.compare_selection()
    fv = win.view
    fv.editors[1].setPlainText("resolved\n")
    fv.save(1)
    monkeypatch.setattr(CompareWindow, "_ask_resolved", lambda self, name: True)
    win.close()
    status = git(repo, "status", "--short").stdout
    assert "UU" not in status and "mod.txt" in status
