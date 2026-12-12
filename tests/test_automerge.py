import pytest

from qmeld import cli
from qmeld.filediff import FileDiffView
from qmeld.model import ComparisonModel

BASE = "a\nb\nc\nd\ne\n"
LOCAL = "a\nB-local\nc\nd\ne\nlocal-tail\n"  # changes b, adds a tail
REMOTE = "start\na\nb\nc\nD-remote\ne\n"  # adds a head, changes d
CLASH_LOCAL = "a\nb\nC-local\nd\ne\n"
CLASH_REMOTE = "a\nb\nC-remote\nd\ne\n"


def test_non_conflicting_changes_from_both_sides_are_applied():
    m = ComparisonModel([LOCAL, BASE, REMOTE], auto_merge=True)
    m.auto_merge_middle()
    assert m.texts[1] == "start\na\nB-local\nc\nD-remote\ne\nlocal-tail\n"
    assert m.differ.unresolved == []


def test_conflicts_are_marked_and_counted():
    m = ComparisonModel([CLASH_LOCAL, BASE, CLASH_REMOTE], auto_merge=True)
    m.auto_merge_middle()
    lines = m.texts[1].split("\n")
    assert lines[2] == "(??)c"  # the base line, flagged
    assert m.differ.unresolved == [2]


def test_conflict_with_deleted_base_lines_gets_a_bare_marker():
    base = "a\nb\n"
    m = ComparisonModel(["a\nL\nb\n", base, "a\nR\nb\n"], auto_merge=True)
    m.auto_merge_middle()
    assert "(??)" in m.texts[1].split("\n")
    assert len(m.differ.unresolved) == 1


def test_the_view_differ_still_shows_ordinary_chunks():
    m = ComparisonModel([CLASH_LOCAL, BASE, CLASH_REMOTE], auto_merge=True)
    m.auto_merge_middle()
    # Middle (merged) vs local differs at the flagged line only.
    chunks = list(m.differ.pair_changes(1, 0))
    assert chunks and all(c.tag in ("replace", "conflict", "insert", "delete") for c in chunks)


def test_editing_a_flagged_line_resolves_it():
    m = ComparisonModel([CLASH_LOCAL, BASE, CLASH_REMOTE], auto_merge=True)
    m.auto_merge_middle()
    assert m.differ.unresolved == [2]
    m.apply_edit(1, 2, 1, ["c resolved"])
    assert m.differ.unresolved == []


def test_view_in_auto_merge_mode(qtbot):
    v = FileDiffView([LOCAL, BASE, REMOTE], paths=["l", None, "r"], auto_merge=True)
    qtbot.addWidget(v)
    assert v.editors[1].text() == "start\na\nB-local\nc\nD-remote\ne\nlocal-tail\n"
    assert [e.isReadOnly() for e in v.editors] == [True, False, True]
    assert v.is_modified(1) and not v.is_modified(0)
    assert v.resync_count == 0


def test_two_way_view_ignores_auto_merge(qtbot):
    v = FileDiffView(["a", "b"], auto_merge=True)
    qtbot.addWidget(v)
    assert v.editors[1].text() == "b"


def test_cli_flag_needs_three_plain_files(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        cli.parse_args(["--auto-merge", "a", "b"])
    assert e.value.code == 2
    assert "less than 3" in capsys.readouterr().err
    d = tmp_path / "d"
    d.mkdir()
    with pytest.raises(SystemExit):
        cli.parse_args(["--auto-merge", str(d), str(d), str(d)])
    assert "directories" in capsys.readouterr().err


def test_cli_auto_merge_end_to_end(qtbot, tmp_path):
    for name, text in (("local", CLASH_LOCAL), ("base", BASE), ("remote", CLASH_REMOTE)):
        (tmp_path / name).write_text(text)
    out = tmp_path / "merged"
    args = cli.parse_args(
        ["--auto-merge", str(tmp_path / "local"), str(tmp_path / "base"), str(tmp_path / "remote"), "-o", str(out)]
    )
    view = cli.build_view(args)
    qtbot.addWidget(view)
    assert "(??)c" in view.editors[1].text()
    assert cli.exit_code(view) == 1  # nothing saved yet
    view.editors[1].setPlainText("a\nb\nresolved\nd\ne\n")
    assert view.save(1)
    assert out.read_text() == "a\nb\nresolved\nd\ne\n"
    assert cli.exit_code(view) == 0
    assert (tmp_path / "base").read_text() == BASE  # never overwritten


def test_without_output_the_base_is_not_a_save_target(qtbot, tmp_path):
    for name, text in (("local", LOCAL), ("base", BASE), ("remote", REMOTE)):
        (tmp_path / name).write_text(text)
    args = cli.parse_args(
        ["--auto-merge", str(tmp_path / "local"), str(tmp_path / "base"), str(tmp_path / "remote")]
    )
    view = cli.build_view(args)
    qtbot.addWidget(view)
    assert view.paths[1] is None
    assert not view.save(1)


def test_complex_conflicts_are_resolved_line_by_line():
    # Both sides rewrite the same block, but at different lines of it: the
    # auto-merge differ resolves what a plain 3-way diff would call a conflict.
    base = "1\n2\n3\n4\n"
    local = "1\nL2\n3\n4\n"
    remote = "1\n2\n3\nR4\n"
    m = ComparisonModel([local, base, remote], auto_merge=True)
    m.auto_merge_middle()
    assert m.texts[1] == "1\nL2\n3\nR4\n"
    assert m.differ.unresolved == []
