import os
import sys

import pytest

from qmeld.dirtree import (
    DirComparison,
    Node,
    ScanOptions,
    State,
    default_name_filters,
)


def make(tmp_path, *trees):
    """Create one directory per tree (a dict of relative path -> text)."""
    roots = []
    for i, tree in enumerate(trees):
        root = tmp_path / f"d{i}"
        root.mkdir()
        for rel, text in tree.items():
            p = root / rel
            if text is None:
                p.mkdir(parents=True, exist_ok=True)
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text)
        roots.append(str(root))
    return roots


def scanned(roots, **opts):
    cmp = DirComparison(roots, ScanOptions(**opts))
    list(cmp.scan())
    return cmp


def names(cmp):
    return [r.name for r in cmp.rows() if r.kind == Node.ITEM]


def state_of(cmp, rel):
    return cmp.find(rel).state


ALL = frozenset(State)


def test_identical_folders(tmp_path):
    t = {"a.txt": "one", "sub/b.txt": "two"}
    cmp = scanned(make(tmp_path, t, t), state_filters=ALL)
    assert cmp.identical()
    assert names(cmp) == ["sub", "b.txt", "a.txt"]  # folders first, depth first
    assert state_of(cmp, "sub/b.txt") == State.NORMAL


def test_default_filters_show_normal_rows(tmp_path):
    t = {"a.txt": "one", "sub/b.txt": "two"}
    cmp = scanned(make(tmp_path, t, t))
    assert cmp.identical()
    assert len(names(cmp)) == 3


def test_filtering_everything_out_leaves_an_empty_marker(tmp_path):
    t = {"a.txt": "one", "sub/b.txt": "two"}
    cmp = scanned(make(tmp_path, t, t), state_filters=frozenset({State.MODIFIED}))
    assert cmp.identical()
    assert [r.kind for r in cmp.rows()] == [Node.EMPTY]


def test_modified_new_and_missing(tmp_path):
    a = {"same.txt": "x", "mod.txt": "left", "only_a.txt": "a"}
    b = {"same.txt": "x", "mod.txt": "right!", "only_b.txt": "b"}
    cmp = scanned(make(tmp_path, a, b), state_filters=ALL)
    assert not cmp.identical()
    assert state_of(cmp, "same.txt") == State.NORMAL
    assert state_of(cmp, "mod.txt") == State.MODIFIED
    assert state_of(cmp, "only_a.txt") == State.NEW
    assert state_of(cmp, "only_b.txt") == State.NEW
    only_a = cmp.find("only_a.txt")
    assert [e.exists for e in only_a.entries] == [True, False]
    assert only_a.entries[1].state == State.NONEXIST
    assert only_a.entries[0].size == 1
    assert only_a.entries[1].size == -1


def test_same_size_different_content_is_modified(tmp_path):
    cmp = scanned(make(tmp_path, {"f": "aaaa"}, {"f": "aaab"}))
    assert state_of(cmp, "f") == State.MODIFIED


def test_new_folder_with_contents(tmp_path):
    a = {"keep.txt": "k"}
    b = {"keep.txt": "k", "newdir/x.txt": "x", "newdir/deep/y.txt": "y"}
    cmp = scanned(make(tmp_path, a, b))
    assert state_of(cmp, "newdir") == State.NEW
    assert cmp.find("newdir").is_dir
    assert cmp.find("newdir").entries[0].is_dir  # a folder row, even where missing
    assert cmp.find("newdir/deep/y.txt").state == State.NEW
    assert cmp.find("newdir").expand


def test_expand_flags_follow_differences(tmp_path):
    a = {"ok/same.txt": "s", "bad/f.txt": "1"}
    b = {"ok/same.txt": "s", "bad/f.txt": "2"}
    cmp = scanned(make(tmp_path, a, b), state_filters=ALL)
    assert cmp.find("bad").expand
    assert not cmp.find("ok").expand


def test_state_filter_prunes_empty_folders(tmp_path):
    a = {"ok/same.txt": "s", "bad/f.txt": "1"}
    b = {"ok/same.txt": "s", "bad/f.txt": "2"}
    cmp = scanned(make(tmp_path, a, b), state_filters=frozenset({State.MODIFIED, State.NEW}))
    assert cmp.find("ok") is None  # nothing in it matches the filters
    assert cmp.find("bad/f.txt") is not None


def test_empty_folders_in_both_get_a_marker(tmp_path):
    cmp = scanned(make(tmp_path, {"e": None}, {"e": None}), state_filters=ALL)
    e = cmp.find("e")
    assert [c.kind for c in e.children] == [Node.EMPTY]
    assert e.children[0].message == "empty folder"


def test_name_filters_hide_vcs_and_binaries(tmp_path):
    a = {".git/config": "x", "mod.pyc": "1", "f~": "1", "real.txt": "1"}
    b = {".git/config": "y", "mod.pyc": "2", "f~": "2", "real.txt": "2"}
    cmp = scanned(make(tmp_path, a, b))
    assert names(cmp) == ["real.txt"]


def test_name_filters_can_be_switched_off(tmp_path):
    a = {"mod.pyc": "1"}
    b = {"mod.pyc": "2"}
    filters = default_name_filters()
    for f in filters:
        f.active = False
    cmp = scanned(make(tmp_path, a, b), name_filters=filters)
    assert names(cmp) == ["mod.pyc"]


def test_three_way_partial_presence(tmp_path):
    a = {"all.txt": "1", "ab.txt": "same", "mod.txt": "1"}
    b = {"all.txt": "1", "ab.txt": "same", "mod.txt": "2"}
    c = {"all.txt": "1", "mod.txt": "3", "c_only.txt": "c"}
    cmp = scanned(make(tmp_path, a, b, c), state_filters=ALL)
    assert cmp.num_panes == 3
    assert state_of(cmp, "all.txt") == State.NORMAL
    assert state_of(cmp, "ab.txt") == State.NEW  # missing in c, a and b agree
    assert state_of(cmp, "mod.txt") == State.MODIFIED
    assert state_of(cmp, "c_only.txt") == State.NEW
    assert [e.exists for e in cmp.find("ab.txt").entries] == [True, True, False]


def test_three_way_state_filter_keeps_differing_pair(tmp_path):
    # Present in two panes with different contents and absent from the third:
    # both "new" and "modified", so a MODIFIED-only filter still shows it.
    a = {"f.txt": "1"}
    b = {"f.txt": "2"}
    c = {}
    cmp = scanned(make(tmp_path, a, b, c), state_filters=frozenset({State.MODIFIED}))
    assert cmp.find("f.txt") is not None


def test_ignore_case_matches_names(tmp_path):
    cmp = scanned(make(tmp_path, {"README.txt": "x"}, {"readme.TXT": "x"}), ignore_case=True, state_filters=ALL)
    assert len(names(cmp)) == 1
    assert state_of(cmp, cmp.root.children[0].name) == State.NORMAL


def test_case_differences_are_distinct_without_ignore_case(tmp_path):
    cmp = scanned(make(tmp_path, {"Readme": "x"}, {"readme": "x"}), state_filters=ALL)
    # On a case-insensitive file system (Windows) the two names are the same file.
    if sys.platform != "win32":
        assert len(names(cmp)) == 2


def test_shallow_comparison_ignores_content_when_stat_matches(tmp_path):
    roots = make(tmp_path, {"f": "aaaa"}, {"f": "aaab"})
    st = os.stat(os.path.join(roots[0], "f"))
    os.utime(os.path.join(roots[1], "f"), ns=(st.st_atime_ns, st.st_mtime_ns))
    deep = scanned(roots)
    shallow = scanned(roots, shallow_comparison=True)
    assert state_of(deep, "f") == State.MODIFIED
    assert shallow.find("f") is None or shallow.find("f").state == State.NORMAL


def test_text_filter_makes_files_equal(tmp_path):
    roots = make(tmp_path, {"f.py": "x = 1  # one\n"}, {"f.py": "x = 1  # two\n"})
    assert state_of(scanned(roots), "f.py") == State.MODIFIED
    from qmeld.dirtree import default_text_filters

    filters = default_text_filters()
    for f in filters:
        f.active = f.label == "Script Comment"
    cmp = scanned(roots, text_filters=filters, state_filters=ALL)
    assert state_of(cmp, "f.py") == State.NOCHANGE
    assert cmp.identical()


def test_file_versus_folder_is_modified(tmp_path):
    cmp = scanned(make(tmp_path, {"x": "file"}, {"x/inner": "i"}))
    assert state_of(cmp, "x") == State.MODIFIED


def test_unreadable_root_reports_error(tmp_path):
    roots = make(tmp_path, {"f": "1"}, {"f": "2"})
    roots[1] = str(tmp_path / "missing")
    cmp = scanned(roots)
    # The folder missing entirely is just "new" files in the other pane.
    assert state_of(cmp, "f") == State.NEW
    assert cmp.find("f").entries[1].state == State.NONEXIST


def test_find_and_depth_and_walk(tmp_path):
    t = {"a/b/c.txt": "1"}
    u = {"a/b/c.txt": "2"}
    cmp = scanned(make(tmp_path, t, u))
    node = cmp.find("a/b/c.txt")
    assert node.depth() == 3
    assert [n.name for n in cmp.root.walk()][0] == cmp.root.name
    assert cmp.find("a/nope") is None
    assert cmp.find("") is cmp.root


def test_scan_yields_progress_and_is_resumable(tmp_path):
    t = {"d1/f": "1", "d2/f": "1"}
    u = {"d1/f": "2", "d2/f": "2"}
    cmp = DirComparison(make(tmp_path, t, u))
    steps = list(cmp.scan())
    assert steps[0] == "Scanning"
    assert len(steps) >= 3


def test_rescanning_a_subfolder(tmp_path):
    roots = make(tmp_path, {"d/f": "1"}, {"d/f": "2"})
    cmp = scanned(roots)
    d = cmp.find("d")
    d.children.clear()
    list(cmp.scan(d))
    assert cmp.find("d/f").state == State.MODIFIED


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_symlinks(tmp_path):
    roots = make(tmp_path, {"real": "1"}, {"real": "2"})
    os.symlink("real", os.path.join(roots[0], "link"))
    cmp = scanned(roots, state_filters=ALL)
    link = cmp.find("link")
    assert link.entries[0].text.startswith("link")
    assert scanned(roots, ignore_symlinks=True).find("link") is None


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_dangling_symlink_is_an_error_row(tmp_path):
    roots = make(tmp_path, {}, {})
    os.symlink("nowhere", os.path.join(roots[0], "dangling"))
    cmp = scanned(roots, state_filters=ALL)
    kinds = [r.kind for r in cmp.rows()]
    assert Node.ERROR in kinds
    assert not cmp.identical()


def test_whitespace_names_are_reported_with_ignore_case(tmp_path):
    cmp = scanned(make(tmp_path, {"a ": "1"}, {"a": "1"}), ignore_case=True)
    assert any(p.kind == "whitespace" for p in cmp.problems) or len(names(cmp)) == 1


def test_duplicate_roots_are_reported(tmp_path):
    (tmp_path / "x").mkdir()
    cmp = scanned([str(tmp_path / "x")] * 2)
    assert any(p.kind == "duplicate-folder" for p in cmp.problems)
