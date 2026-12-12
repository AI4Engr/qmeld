import os
import shutil
import subprocess

import pytest

from qmeld._vendor.meld.vc import _vc
from qmeld.dirtree import Node, State
from qmeld.vctree import VcComparison, find_vcs, prepare_diff

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def git(repo, *args, check=True):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
        cwd=repo,
        check=check,
        capture_output=True,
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
    write(r, "keep.txt", "keep\n")
    write(r, "mod.txt", "one\n")
    write(r, "gone.txt", "bye\n")
    write(r, "sub/deep.txt", "deep\n")
    write(r, ".gitignore", "*.log\n")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "init")
    return os.path.abspath(r)


def comparison(repo, filters=None, **kw):
    cls = find_vcs(repo)[0]
    cmp = VcComparison(cls(repo), **({"filters": filters} if filters else {}), **kw)
    list(cmp.scan())
    return cmp


def names(cmp):
    return [os.path.relpath(n.entries[0].path, cmp.location).replace("\\", "/") for n in cmp.rows() if n.kind == Node.ITEM]


def test_find_vcs(repo, monkeypatch):
    assert [c.NAME for c in find_vcs(repo)] == ["Git"]
    monkeypatch.setattr(find_vcs.__globals__["git_vc"].Vc, "is_installed", classmethod(lambda cls: False))
    assert find_vcs(repo) == []


def test_clean_repo_flattened_shows_nothing(repo):
    cmp = comparison(repo)
    assert names(cmp) == []


def test_modified_new_removed_and_untracked(repo):
    write(repo, "mod.txt", "two\n")
    os.remove(os.path.join(repo, "gone.txt"))
    write(repo, "added.txt", "a\n")
    git(repo, "add", "added.txt")
    write(repo, "untracked.txt", "u\n")
    write(repo, "debug.log", "ignored\n")
    cmp = comparison(repo, {"flatten", "modified"})
    states = {n: cmp.find(os.path.join(repo, n)).state for n in names(cmp)}
    assert states == {
        "added.txt": State.NEW,
        "gone.txt": State.REMOVED,
        "mod.txt": State.MODIFIED,
    }
    cmp = comparison(repo, {"flatten", "modified", "unknown", "ignored"})
    states = {n: cmp.find(os.path.join(repo, n)).state for n in names(cmp)}
    assert states["untracked.txt"] == State.NONE
    assert states["debug.log"] == State.IGNORED


def test_staged_status_is_in_the_extra_text(repo):
    write(repo, "mod.txt", "two\n")
    git(repo, "add", "mod.txt")
    cmp = comparison(repo)
    assert cmp.find(os.path.join(repo, "mod.txt")).entries[0].meta == "Staged"
    write(repo, "mod.txt", "three\n")
    assert comparison(repo).find(os.path.join(repo, "mod.txt")).entries[0].meta == "Partially staged"


def test_tree_layout_without_flatten(repo):
    write(repo, "sub/deep.txt", "changed\n")
    cmp = comparison(repo, {"modified", "normal"})
    top = [c for c in cmp.root.children]
    assert [c.basename for c in top if c.kind == Node.ITEM][0] == "sub"  # folders first
    sub = cmp.find(os.path.join(repo, "sub"))
    assert sub.is_dir and sub.expand  # holds a change: starts open
    assert [c.basename for c in sub.children] == ["deep.txt"]
    keep = cmp.find(os.path.join(repo, "keep.txt"))
    assert keep.state == State.NORMAL and not keep.is_dir


def test_flatten_lists_files_of_changed_folders_directly(repo):
    write(repo, "sub/deep.txt", "changed\n")
    cmp = comparison(repo)
    assert names(cmp) == ["sub/deep.txt"]
    assert cmp.find(os.path.join(repo, "sub/deep.txt")).parent is cmp.root


def test_empty_folder_marker_when_not_flattened(repo):
    os.mkdir(os.path.join(repo, "empty"))
    cmp = comparison(repo, {"modified", "unknown", "normal"})
    empty = cmp.find(os.path.join(repo, "empty"))
    # git does not track empty folders; with nothing in it there is a marker.
    assert empty is None or [c.kind for c in empty.children] == [Node.EMPTY]


def test_ignored_folders_are_not_entered(repo):
    write(repo, "build/out.o", "x")
    write(repo, ".gitignore", "build/\n")
    cmp = comparison(repo, {"modified", "unknown", "ignored"})
    build = cmp.find(os.path.join(repo, "build"))
    assert build is not None and build.state == State.IGNORED and build.children == []


def test_conflict_state_and_diff_plan(repo):
    git(repo, "checkout", "-q", "-b", "other")
    write(repo, "mod.txt", "theirs\n")
    git(repo, "commit", "-q", "-am", "theirs")
    git(repo, "checkout", "-q", "-")
    write(repo, "mod.txt", "ours\n")
    git(repo, "commit", "-q", "-am", "ours")
    git(repo, "merge", "other", check=False)
    cmp = comparison(repo)
    node = cmp.find(os.path.join(repo, "mod.txt"))
    assert node.state == State.CONFLICT
    plan = prepare_diff(cmp.vc, node.entries[0].path)
    try:
        assert plan.merge_output == node.entries[0].path
        assert len(plan.paths) == 3 and plan.labels[1] is None
        assert open(plan.paths[0]).read() == "ours\n"
        assert open(plan.paths[2]).read() == "theirs\n"
        assert "mod.txt (local, merge, remote)" == plan.title
        merged = open(plan.paths[1]).read()
        assert "<<<<<<<" not in merged and "one" in merged  # base where they conflict
    finally:
        for t in plan.temps:
            os.chmod(t, 0o600)
            os.remove(t)


def test_diff_plan_for_a_modified_file_compares_with_head(repo):
    path = write(repo, "mod.txt", "two\n")
    cmp = comparison(repo)
    plan = prepare_diff(cmp.vc, path)
    try:
        assert plan.paths[0] == path
        assert open(plan.paths[1]).read() == "one\n"
        assert plan.labels == [None, "mod.txt — repository"]
        assert plan.merge_output is None
    finally:
        for t in plan.temps:
            os.remove(t)
    flipped = prepare_diff(cmp.vc, path, left_is_local=False)
    assert flipped.paths[1] == path and open(flipped.paths[0]).read() == "one\n"
    for t in flipped.temps:
        os.remove(t)


def test_valid_actions_follow_states(repo):
    write(repo, "mod.txt", "two\n")
    write(repo, "untracked.txt", "u\n")
    cmp = comparison(repo, {"flatten", "modified", "unknown"})
    mod = os.path.join(repo, "mod.txt")
    unt = os.path.join(repo, "untracked.txt")
    actions = cmp.vc.get_valid_actions({mod: _vc.STATE_MODIFIED})
    assert {"compare", "commit", "add", "revert", "remove"} <= actions
    actions = cmp.vc.get_valid_actions({unt: _vc.STATE_NONE})
    assert "add" in actions and "commit" not in actions and "revert" not in actions


def test_rescan_picks_up_changes(repo):
    cmp = comparison(repo)
    assert names(cmp) == []
    write(repo, "mod.txt", "changed\n")
    list(cmp.scan())
    assert names(cmp) == ["mod.txt"]
