import subprocess
import sys

import pytest

from qmeld import cli


def write(path, data: bytes | str):
    if isinstance(data, str):
        data = data.encode()
    path.write_bytes(data)
    return str(path)


@pytest.fixture
def three(tmp_path):
    return (
        write(tmp_path / "local", "1\n2\n3\nlocal\n"),
        write(tmp_path / "base", "1\n2\n3\n"),
        write(tmp_path / "remote", "start\n1\n2\n3\n"),
    )


# -- argument handling ------------------------------------------------------


@pytest.mark.parametrize("argv", [["a"], ["a", "b", "c", "d"], []])
def test_rejects_wrong_file_count(argv, capsys):
    with pytest.raises(SystemExit) as e:
        cli.parse_args(argv)
    assert e.value.code == 2


def test_output_needs_three_files(capsys):
    with pytest.raises(SystemExit) as e:
        cli.parse_args(["a", "b", "-o", "out"])
    assert e.value.code == 2
    assert "three files" in capsys.readouterr().err


def test_missing_file_exits_2_without_traceback(tmp_path):
    r = subprocess.run(
        [sys.executable, "-m", "qmeld", str(tmp_path / "nope"), str(tmp_path / "x")],
        capture_output=True,
        text=True,
        env={"QT_QPA_PLATFORM": "offscreen", "SYSTEMROOT": "C:\\Windows", "PATH": ""},
    )
    assert r.returncode == 2
    assert "cannot read" in r.stderr and "Traceback" not in r.stderr


# -- merge output and exit status ------------------------------------------


def test_two_way_exit_code_is_zero(qtbot, tmp_path):
    a = write(tmp_path / "a", "x\n")
    b = write(tmp_path / "b", "y\n")
    view = cli.build_view(cli.parse_args([a, b]))
    qtbot.addWidget(view)
    assert cli.exit_code(view) == 0


def test_three_way_unsaved_exits_1(qtbot, three):
    view = cli.build_view(cli.parse_args(list(three)))
    qtbot.addWidget(view)
    view.merge_all_changes()
    assert cli.exit_code(view) == 1  # merged but never saved


def test_three_way_saved_middle_exits_0(qtbot, three):
    view = cli.build_view(cli.parse_args(list(three)))
    qtbot.addWidget(view)
    view.merge_all_changes()
    assert view.save(1)
    assert cli.exit_code(view) == 0
    # Without --output the middle pane saves over the base file.
    assert open(three[1], "rb").read() == b"start\n1\n2\n3\nlocal\n"


def test_saving_another_pane_does_not_count(qtbot, three):
    view = cli.build_view(cli.parse_args(list(three)))
    qtbot.addWidget(view)
    view.editors[0].insertPlainText("x")
    assert view.save(0)
    assert cli.exit_code(view) == 1


def test_output_redirects_middle_pane_save(qtbot, three, tmp_path):
    merged = str(tmp_path / "MERGED")
    view = cli.build_view(cli.parse_args([*three, "-o", merged]))
    qtbot.addWidget(view)
    view.merge_all_changes()
    assert view.save(1)
    assert open(merged, "rb").read() == b"start\n1\n2\n3\nlocal\n"
    assert open(three[1], "rb").read() == b"1\n2\n3\n"  # base untouched
    assert cli.exit_code(view) == 0


def test_output_keeps_existing_files_newline_style(qtbot, three, tmp_path):
    merged = write(tmp_path / "MERGED", b"old\r\nstuff\r\n")
    view = cli.build_view(cli.parse_args([*three, "-o", merged]))
    qtbot.addWidget(view)
    view.merge_all_changes()
    view.save(1)
    assert open(merged, "rb").read() == b"start\r\n1\r\n2\r\n3\r\nlocal\r\n"


def conflict_view(tmp_path):
    from qmeld.filediff import FileDiffView

    out = tmp_path / "merged"
    view = FileDiffView(
        ["a\nL\nc\n", "a\nb\nc\n", "a\nR\nc\n"], [None, str(out), None]
    )
    return view


def answer_with(monkeypatch, *choices):
    """Make the next message boxes act as if these buttons were pressed."""
    from PySide6.QtWidgets import QMessageBox

    queue = iter(choices)
    chosen = {}

    def fake_exec(box):
        chosen["want"] = next(queue, "mark")
        return 0

    def fake_clicked(box):
        want = chosen["want"]
        return next(b for b in box.buttons() if b.text().replace("&", "").lower().startswith(want))

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    monkeypatch.setattr(QMessageBox, "clickedButton", fake_clicked)


def test_closing_with_conflicts_left_asks_and_can_report_failure(qtbot, tmp_path, monkeypatch):
    from qmeld.window import CompareWindow

    view = conflict_view(tmp_path)
    win = CompareWindow(view)
    qtbot.addWidget(win)
    assert view.unresolved_count() == 1
    assert view.save(1)
    assert cli.exit_code(view) == 0  # saved: the usual status
    answer_with(monkeypatch, "keep", "mark", "leave")
    assert win._confirm_unresolved(view) is False  # keep editing
    assert not view.merge_abandoned and cli.exit_code(view) == 0
    assert win._confirm_unresolved(view) is True  # mark as merged
    assert cli.exit_code(view) == 0
    assert win._confirm_unresolved(view) is True  # leave unresolved
    assert view.merge_abandoned and cli.exit_code(view) == 1
    win.close()  # still asks (and gets "mark"): nothing left to block the test teardown


def test_no_question_once_the_conflict_is_resolved(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from qmeld.window import CompareWindow

    view = conflict_view(tmp_path)
    win = CompareWindow(view)
    qtbot.addWidget(win)
    view.editors[1].setPlainText("a\nL\nc\n")
    view.flush()
    view.save(1)
    assert view.unresolved_count() == 0
    monkeypatch.setattr(QMessageBox, "exec", lambda box: pytest.fail("should not ask"))
    assert win._confirm_unresolved(view) is True


def test_unsaved_merge_is_not_asked_about_here(qtbot, tmp_path, monkeypatch):
    """Nothing saved: the usual unsaved-changes question covers it, and exit status is 1."""
    from PySide6.QtWidgets import QMessageBox

    from qmeld.window import CompareWindow

    view = conflict_view(tmp_path)
    win = CompareWindow(view)
    qtbot.addWidget(win)
    monkeypatch.setattr(QMessageBox, "exec", lambda box: pytest.fail("should not ask"))
    assert win._confirm_unresolved(view) is True
    assert cli.exit_code(view) == 1


def test_automerge_markers_count_as_unresolved(qtbot, tmp_path):
    from qmeld.filediff import FileDiffView

    view = FileDiffView(
        ["a\nL\nc\n", "a\nb\nc\n", "a\nR\nc\n"], [None, str(tmp_path / "m"), None], auto_merge=True
    )
    qtbot.addWidget(view)
    assert view.unresolved_count() >= 1


def test_settling_a_conflict_by_hand_counts_as_resolved(qtbot, tmp_path):
    """Both sides still differ from a hand-written result, so Meld's own conflict
    flag stays on; qmeld must not keep asking about it."""
    view = conflict_view(tmp_path)
    qtbot.addWidget(view)
    assert view.unresolved_count() == 1 and "1 unresolved conflict" in view.progress_text()
    view.editors[1].setPlainText("a\nsomething else\nc\n")
    view.flush()
    assert view.model.differ.conflicts  # the engine still calls it a conflict
    assert view.unresolved_count() == 0
    assert "unresolved" not in view.progress_text()
    view.editors[1].setPlainText("a\nb\nc\n")  # put the base text back: open again
    view.flush()
    assert view.unresolved_count() == 1
