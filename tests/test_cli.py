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
