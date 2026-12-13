"""Large files open in the background: the window stays usable and the result is
the same as opening them directly."""
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMessageBox

from qmeld import bigopen
from qmeld.filediff import FileDiffView
from qmeld.window import CompareWindow


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path_factory):
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path_factory.mktemp("s")))


def files(tmp_path, n=5000, changed=(10, 4000)):
    a = [f"line {i}\n" for i in range(n)]
    b = list(a)
    for i in changed:
        b[i] = f"CHANGED {i}\n"
    (tmp_path / "a.txt").write_text("".join(a))
    (tmp_path / "b.txt").write_text("".join(b))
    return [str(tmp_path / "a.txt"), str(tmp_path / "b.txt")]


@pytest.fixture
def small_limit(monkeypatch):
    monkeypatch.setattr(bigopen, "BIG_BYTES", 1000)
    monkeypatch.setattr(bigopen, "SLICE_LINES", 700)  # several turns of the event loop


def test_small_files_still_open_at_once(qtbot, tmp_path):
    win = CompareWindow()
    qtbot.addWidget(win)
    assert isinstance(win.open_files(files(tmp_path)), FileDiffView)


def test_big_files_open_in_the_background_and_match_a_direct_open(qtbot, tmp_path, small_limit):
    paths = files(tmp_path)
    win = CompareWindow()
    qtbot.addWidget(win)
    page = win.open_files(paths)
    assert isinstance(page, bigopen.LoadingView) and win.tabs.currentWidget() is page
    with qtbot.waitSignal(win.big_load_finished, timeout=20000) as blocker:
        pass
    view = blocker.args[0]
    assert win.tabs.currentWidget() is view and win.tabs.count() == 1
    direct = FileDiffView([open(p).read() for p in paths], paths=paths)
    qtbot.addWidget(direct)
    assert [ed.text() for ed in view.editors] == [ed.text() for ed in direct.editors]
    assert view.model.differ.diff_count() == direct.model.differ.diff_count() == 2
    assert [(c.start_a, c.end_a) for c in view.model.chunks(0)] == [(c.start_a, c.end_a) for c in direct.model.chunks(0)]
    assert not view.is_modified()


def test_the_view_edits_and_saves_like_any_other(qtbot, tmp_path, small_limit):
    from PySide6.QtGui import QTextCursor

    paths = files(tmp_path)
    win = CompareWindow()
    qtbot.addWidget(win)
    win.open_files(paths)
    with qtbot.waitSignal(win.big_load_finished, timeout=20000) as blocker:
        pass
    view = blocker.args[0]
    cur = QTextCursor(view.editors[1].document())
    cur.setPosition(view.editors[1].line_pos(10))
    cur.insertText("X")
    assert view.is_modified(1)
    view.flush()
    assert view.model.lines[1][10].startswith("X")
    assert view.save(1)
    assert (tmp_path / "b.txt").read_text().splitlines()[10].startswith("XCHANGED")


def test_cancel_closes_the_tab_and_drops_the_result(qtbot, tmp_path, small_limit):
    paths = files(tmp_path)
    win = CompareWindow()
    qtbot.addWidget(win)
    win.open_blank()
    page = win.open_files(paths)
    win.close_tab(win.tabs.indexOf(page))
    assert win.tabs.count() == 1
    qtbot.wait(300)
    assert win.tabs.count() == 1 and not any(isinstance(w, FileDiffView) and w.paths == paths for w in win._widgets())


def test_opening_the_same_files_again_switches_to_the_loading_tab(qtbot, tmp_path, small_limit):
    paths = files(tmp_path)
    win = CompareWindow()
    qtbot.addWidget(win)
    win.open_blank()
    page = win.open_files(paths)
    win.tabs.setCurrentIndex(0)
    assert win.open_files(paths) is page and win.tabs.currentWidget() is page


def test_warns_when_the_memory_will_not_be_enough(qtbot, tmp_path, small_limit, monkeypatch):
    paths = files(tmp_path)
    monkeypatch.setattr(bigopen, "available_memory", lambda: 1000)
    asked = []

    def exec_(self):
        asked.append(self.text())
        return 0

    monkeypatch.setattr(QMessageBox, "exec", exec_)
    win = CompareWindow()
    qtbot.addWidget(win)
    win.open_blank()
    assert win.open_files(paths) is None and asked and "memory" in asked[0]
    assert win.tabs.count() == 1


def test_an_unreadable_file_is_reported_not_lost(qtbot, tmp_path, small_limit, monkeypatch):
    paths = files(tmp_path)
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    monkeypatch.setattr(bigopen, "load_for_compare", lambda p: (_ for _ in ()).throw(OSError("boom")))
    win = CompareWindow()
    qtbot.addWidget(win)
    win.open_blank()
    win.open_files(paths)
    qtbot.waitUntil(lambda: bool(shown), timeout=10000)
    assert "boom" in shown[0] and win.tabs.count() == 1
