"""Saved sessions: the file format and opening one in the window."""
import json
import os

import pytest
from PySide6.QtWidgets import QMessageBox

from qmeld import cli, session
from qmeld.dirview import DirView
from qmeld.filediff import FileDiffView
from qmeld.model import CompareOptions
from qmeld.window import CompareWindow


def two_files(tmp_path, sub="w"):
    d = tmp_path / sub
    d.mkdir(exist_ok=True)
    a, b = d / "a.txt", d / "b.txt"
    a.write_text("x\n")
    b.write_text("y\n")
    return str(a), str(b)


# -- the format --------------------------------------------------------------------


def test_round_trip_keeps_comparisons_and_options(tmp_path):
    a, b = two_files(tmp_path)
    s = session.Session(
        [session.Item("file", [a, b]), session.Item("folder", [str(tmp_path / "w"), str(tmp_path)], {"ignore_case": True, "status": ["modified"]})],
        CompareOptions("trailing", True, False),
    )
    out = tmp_path / "s.qmeld"
    session.save_session(str(out), s)
    back = session.load_session(str(out))
    assert back.options == s.options
    assert [(i.kind, i.paths) for i in back.items] == [(i.kind, [os.path.normpath(p) for p in i.paths]) for i in s.items]
    assert back.items[1].folder == {"ignore_case": True, "status": ["modified"]}


def test_paths_are_stored_relative_to_the_session_file(tmp_path):
    a, b = two_files(tmp_path)
    out = tmp_path / "s.qmeld"
    session.save_session(str(out), session.Session([session.Item("file", [a, b])]))
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["comparisons"][0]["paths"] == ["w/a.txt", "w/b.txt"]
    assert str(tmp_path) not in out.read_text(encoding="utf-8").replace("\\", "/")


def test_a_moved_session_with_its_files_still_resolves(tmp_path):
    a, b = two_files(tmp_path, "proj")
    out = tmp_path / "proj" / "s.qmeld"
    session.save_session(str(out), session.Session([session.Item("file", [a, b])]))
    moved = tmp_path / "elsewhere"
    os.rename(tmp_path / "proj", moved)
    back = session.load_session(str(moved / "s.qmeld"))
    assert back.items[0].paths == [str(moved / "a.txt"), str(moved / "b.txt")]


def test_file_holds_no_file_contents(tmp_path):
    a, b = two_files(tmp_path)
    out = tmp_path / "s.qmeld"
    session.save_session(str(out), session.Session([session.Item("file", [a, b])]))
    assert "x" not in json.loads(out.read_text())["comparisons"][0]["paths"][0].replace("a.txt", "")


@pytest.mark.parametrize(
    "text",
    ["", "not json", "[]", '{"comparisons": 3}', '{"comparisons": [{"kind": "file", "paths": ["a"]}]}',
     '{"comparisons": [{"kind": "zip", "paths": ["a", "b"]}]}', '{"comparisons": [{"kind": "file", "paths": ["a", 3]}]}',
     '{"comparisons": ["x"]}', '{"version": 99, "comparisons": []}'],
)
def test_bad_files_are_refused(tmp_path, text):
    p = tmp_path / "s.qmeld"
    p.write_text(text, encoding="utf-8")
    with pytest.raises(session.SessionError):
        session.load_session(str(p))


def test_unknown_options_fall_back_to_defaults(tmp_path):
    p = tmp_path / "s.qmeld"
    p.write_text(json.dumps({"options": {"ignore_space": "banana"}, "comparisons": []}), encoding="utf-8")
    assert session.load_session(str(p)).options == CompareOptions()


def test_utf8_bom_and_non_ascii_names(tmp_path):
    d = tmp_path / "文档"
    d.mkdir()
    a, b = d / "é.txt", d / "b.txt"
    a.write_text("1")
    b.write_text("2")
    out = tmp_path / "s.qmeld"
    session.save_session(str(out), session.Session([session.Item("file", [str(a), str(b)])]))
    raw = out.read_bytes()
    out.write_bytes(b"\xef\xbb\xbf" + raw)
    assert session.load_session(str(out)).items[0].paths == [str(a), str(b)]


# -- the window --------------------------------------------------------------------


def test_save_and_reopen_a_session_in_the_window(qtbot, tmp_path):
    a, b = two_files(tmp_path)
    folder_a, folder_b = tmp_path / "fa", tmp_path / "fb"
    folder_a.mkdir()
    folder_b.mkdir()
    win = CompareWindow()
    qtbot.addWidget(win)
    win.show()
    win.open_paths([a, b])
    win.open_paths([str(folder_a), str(folder_b)])
    win.use_compare_options(CompareOptions("all", True, False))
    out = tmp_path / "s.qmeld"
    assert win.save_session(str(out))

    other = CompareWindow()
    qtbot.addWidget(other)
    other.show()
    opened = other.open_session(str(out))
    assert len(opened) == 2
    assert isinstance(opened[0], FileDiffView) and opened[0].paths == [a, b]
    assert isinstance(opened[1], DirView) and opened[1].roots == [str(folder_a), str(folder_b)]
    assert other.compare_options == CompareOptions("all", True, False)
    assert other.tabs.currentWidget() is opened[0]


def test_session_folder_options_do_not_change_the_saved_preferences(qtbot, tmp_path):
    fa, fb = tmp_path / "fa", tmp_path / "fb"
    fa.mkdir()
    fb.mkdir()
    out = tmp_path / "s.qmeld"
    session.save_session(
        str(out), session.Session([session.Item("folder", [str(fa), str(fb)], {"shallow_comparison": True, "status": ["modified"]})])
    )
    win = CompareWindow()
    qtbot.addWidget(win)
    view = win.open_session(str(out))[0]
    assert view.options.shallow_comparison and not view.options.ignore_case
    from qmeld.prefs import load_scan_options

    assert not load_scan_options().shallow_comparison


def test_missing_files_are_reported_and_the_rest_opens(qtbot, tmp_path, monkeypatch):
    a, b = two_files(tmp_path)
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: shown.append(args[2]))
    out = tmp_path / "s.qmeld"
    session.save_session(
        str(out),
        session.Session([session.Item("file", [a, str(tmp_path / "gone.txt")]), session.Item("file", [a, b])]),
    )
    win = CompareWindow()
    qtbot.addWidget(win)
    opened = win.open_session(str(out))
    assert len(opened) == 1
    assert len(shown) == 1 and "gone.txt" in shown[0]


def test_bad_session_file_shows_an_error(qtbot, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: shown.append(args[1]))
    bad = tmp_path / "bad.qmeld"
    bad.write_text("nonsense")
    win = CompareWindow()
    qtbot.addWidget(win)
    assert win.open_session(str(bad)) == []
    assert shown == ["Cannot open session"]


def test_nothing_to_save_says_so(qtbot, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: shown.append(args[1]))
    win = CompareWindow()
    qtbot.addWidget(win)
    assert not win.save_session(str(tmp_path / "s.qmeld"))
    assert shown == ["Save session"] and not (tmp_path / "s.qmeld").exists()


def test_blank_and_unnamed_comparisons_are_left_out(qtbot, tmp_path):
    a, b = two_files(tmp_path)
    win = CompareWindow()
    qtbot.addWidget(win)
    win.open_blank()
    win.open_paths([a, b])
    snap = win.session_snapshot()
    assert [i.kind for i in snap.items] == ["file"]


def test_menu_offers_open_and_save_session(qtbot):
    win = CompareWindow(FileDiffView(["a\n", "b\n"]))
    qtbot.addWidget(win)
    actions = win.file_menu.actions()
    assert win.open_session_action in actions and win.save_session_action in actions


# -- the command line -----------------------------------------------------------------


def test_cli_recognises_a_session_argument(tmp_path):
    a, b = two_files(tmp_path)
    out = tmp_path / "s.qmeld"
    session.save_session(str(out), session.Session([session.Item("file", [a, b])]))
    args = cli.parse_args([str(out)])
    assert args.session == str(out) and not args.start_page


def test_cli_session_cannot_be_combined_with_html(tmp_path):
    out = tmp_path / "s.qmeld"
    session.save_session(str(out), session.Session([]))
    with pytest.raises(SystemExit):
        cli.parse_args([str(out), "--html", "x.html"])


def test_cli_opens_a_session_and_exits_zero(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    a, b = two_files(tmp_path)
    out = tmp_path / "s.qmeld"
    session.save_session(str(out), session.Session([session.Item("file", [a, b])]))
    seen = []

    def fake_exec(app):
        win = next(w for w in QApplication.topLevelWidgets() if isinstance(w, CompareWindow) and w.isVisible())
        seen.append([v.paths for v in win.views()])
        win.close()
        return 0

    monkeypatch.setattr(QApplication, "exec", fake_exec)
    assert cli.main([str(out)]) == 0
    assert seen == [[[a, b]]]


def test_cli_session_with_nothing_openable_exits_2(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    out = tmp_path / "s.qmeld"
    out.write_text("junk")
    monkeypatch.setattr(QMessageBox, "critical", lambda *a: None)
    monkeypatch.setattr(QApplication, "exec", lambda app: 0)
    assert cli.main([str(out)]) == 2


def test_use_compare_options_leaves_exactly_one_white_space_choice(qtbot):
    win = CompareWindow()
    qtbot.addWidget(win)
    for mode in ("all", "trailing", "none", "change"):
        win.use_compare_options(CompareOptions(mode, False, False))
        assert [m for m, a in win.space_actions.items() if a.isChecked()] == [mode]
        assert win.compare_options.space == mode
