"""The New comparison page: what opens when qmeld is started without arguments."""
import subprocess
import sys

import pytest
from PySide6.QtWidgets import QMessageBox

from qmeld import cli, startpage
from qmeld.dirview import DirView
from qmeld.filediff import FileDiffView
from qmeld.startpage import StartPage
from qmeld.window import CompareWindow


@pytest.fixture
def files(tmp_path):
    out = []
    for name, text in (("a.txt", "1\n2\n"), ("b.txt", "1\nX\n"), ("c.txt", "1\n2\nY\n")):
        p = tmp_path / name
        p.write_text(text)
        out.append(str(p))
    return out


@pytest.fixture
def folders(tmp_path):
    out = []
    for name in "xyz":
        d = tmp_path / name
        d.mkdir()
        (d / "f.txt").write_text(name)
        out.append(str(d))
    return out


def window(qtbot):
    win = CompareWindow(StartPage())
    qtbot.addWidget(win)
    win.show()
    return win, win.tabs.widget(0)


def test_no_arguments_is_allowed_and_shows_the_page(qtbot):
    args = cli.parse_args([])
    assert args.start_page
    assert isinstance(cli.build_view(args), StartPage)
    assert cli.exit_code(StartPage()) == 0


def test_options_that_need_files_are_refused_without_them(capsys):
    with pytest.raises(SystemExit) as e:
        cli.parse_args(["-o", "x"])
    assert e.value.code == 2


def test_main_without_arguments_runs_and_exits_0(qtbot, monkeypatch):
    from PySide6.QtWidgets import QApplication

    shown = []
    monkeypatch.setattr(
        QApplication, "exec", lambda app: shown.append(type(app.activeWindow() or object()).__name__) or 0
    )
    assert cli.main([]) == 0


def test_compare_needs_every_path(qtbot, files):
    win, page = window(qtbot)
    assert not page.compare_button.isEnabled()
    page.rows["file"][0].edit.setText(files[0])
    assert not page.compare_button.isEnabled()
    page.rows["file"][1].edit.setText(files[1])
    assert page.compare_button.isEnabled()
    page.three_way["file"].setChecked(True)
    assert not page.compare_button.isEnabled()  # the third is empty
    page.rows["file"][2].edit.setText(files[2])
    assert page.compare_button.isEnabled()


def test_comparing_files_replaces_the_page_with_the_comparison(qtbot, files):
    win, page = window(qtbot)
    page.rows["file"][0].edit.setText(files[0])
    page.rows["file"][1].edit.setText(files[1])
    page.compare()
    assert win.tabs.count() == 1
    view = win.tabs.widget(0)
    assert isinstance(view, FileDiffView) and view.num_panes == 2


def test_three_files(qtbot, files):
    win, page = window(qtbot)
    page.three_way["file"].setChecked(True)
    for row, path in zip(page.rows["file"], files):
        row.edit.setText(path)
    page.compare()
    assert win.tabs.widget(0).num_panes == 3


def test_folders(qtbot, folders):
    win, page = window(qtbot)
    page.set_kind("folder")
    page.rows["folder"][0].edit.setText(folders[0])
    page.rows["folder"][1].edit.setText(folders[1])
    page.compare()
    assert isinstance(win.tabs.widget(0), DirView)


def test_a_missing_path_is_reported_and_the_page_stays(qtbot, files, monkeypatch, tmp_path):
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[-1]))
    win, page = window(qtbot)
    page.rows["file"][0].edit.setText(files[0])
    page.rows["file"][1].edit.setText(str(tmp_path / "nope.txt"))
    page.compare()
    assert warned and "does not exist" in warned[0]
    assert win.tabs.count() == 1 and isinstance(win.tabs.widget(0), StartPage)


def test_blank_comparison(qtbot):
    win, page = window(qtbot)
    page.blank_button.click()
    view = win.tabs.widget(0)
    assert isinstance(view, FileDiffView) and view.paths == [None, None]
    view.editors[0].setPlainText("typed\n")
    view.flush()
    assert view.model.differ.diff_count() == 1


def test_repository(qtbot, tmp_path, monkeypatch):
    if subprocess.run(["git", "--version"], capture_output=True).returncode:
        pytest.skip("needs git")
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "f.txt").write_text("x\n")
    win, page = window(qtbot)
    page.set_kind("repository")
    assert not page.compare_button.isEnabled()
    page.rows["repository"][0].edit.setText(str(repo))
    assert page.compare_button.isEnabled()
    page.compare()
    from qmeld.vcview import VcView

    assert isinstance(win.tabs.widget(0), VcView)
    assert startpage.load_recent()[0][0] == "repository"


def test_not_a_repository_is_reported(qtbot, tmp_path, monkeypatch):
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[-1]))
    monkeypatch.setattr("qmeld.vctree.find_vcs", lambda path: [])  # temp dirs may sit inside a repo
    win, page = window(qtbot)
    win.open_repository(str(tmp_path))
    assert warned and "version controlled" in warned[0]


def test_recent_list_remembers_without_duplicates_and_can_be_reopened(qtbot, files, folders):
    win, page = window(qtbot)
    win.open_paths(files[:2])
    win.open_paths(folders[:2])
    win.open_paths(files[:2])  # again: moves to the top, no second entry
    recent = startpage.load_recent()
    assert [k for k, _ in recent] == ["file", "folder"]
    assert recent[0][1] == files[:2]

    win.show_start_page()
    page = win.tabs.currentWidget()
    assert isinstance(page, StartPage) and page.recent.count() == 2
    page._open_recent(page.recent.item(1))  # the folders
    assert isinstance(win.tabs.currentWidget(), DirView)
    assert not any(isinstance(w, StartPage) for w in win._widgets())


def test_recent_list_is_capped_and_survives_bad_data(qtbot, tmp_path):
    for i in range(startpage.MAX_RECENT + 5):
        startpage.remember("file", [str(tmp_path / f"a{i}"), str(tmp_path / "b")])
    assert len(startpage.load_recent()) == startpage.MAX_RECENT
    startpage.settings().setValue("recent/comparisons", "{not json")
    assert startpage.load_recent() == []
    startpage.settings().setValue("recent/comparisons", '[["file", 3], ["bogus", []], 5]')
    assert startpage.load_recent() == []


def test_clear_list(qtbot, files):
    win, page = window(qtbot)
    win.open_paths(files[:2])
    win.show_start_page()
    page = win.tabs.currentWidget()
    page._clear_recent()
    assert startpage.load_recent() == [] and page.recent.count() == 0


def test_new_comparison_reuses_the_open_page(qtbot, files):
    win = CompareWindow(None)
    qtbot.addWidget(win)
    first = win.show_start_page()
    assert win.show_start_page() is first
    assert win.tabs.count() == 1
    assert win.windowTitle().startswith("New comparison")


def test_page_is_in_the_file_menu(qtbot):
    win, _page = window(qtbot)
    assert win.new_comparison_action in win.file_menu.actions()
