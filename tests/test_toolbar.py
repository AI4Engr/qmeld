from qmeld.filediff import FileDiffView
from qmeld.prefs import settings
from qmeld.window import CompareWindow


def names(window):
    return [a.text().replace("&", "") for a in window.toolbar.actions() if not a.isSeparator()]


def test_toolbar_follows_the_current_tab(qtbot, tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    from qmeld.dirview import DirView

    w = CompareWindow(FileDiffView(["a\n", "b\n"]))
    qtbot.addWidget(w)
    assert "Save" in names(w) and "Next Change" in names(w) and "Push Change Right" in names(w)
    d = DirView([str(tmp_path / "a"), str(tmp_path / "b")])
    w.add_tab(d)
    qtbot.waitUntil(lambda: not d.scanning, timeout=3000)
    assert "Save" not in names(w) and any("Compare" in n for n in names(w))
    w.tabs.setCurrentIndex(0)
    assert "Save" in names(w)


def test_toolbar_buttons_run_the_actions(qtbot):
    v = FileDiffView(["a\nb\n", "a\nc\n"])
    w = CompareWindow(v)
    qtbot.addWidget(w)
    w.show()
    nxt = next(a for a in w.toolbar.actions() if a.text().replace("&", "") == "Next Change")
    nxt.trigger()
    assert v.cursor_chunk is not None


def test_toolbar_can_be_hidden_and_remembers(qtbot):
    w = CompareWindow(FileDiffView(["a\n", "b\n"]))
    qtbot.addWidget(w)
    w.show()
    assert w.toolbar.isVisible()
    w.toolbar_action.setChecked(False)
    assert not w.toolbar.isVisible()
    assert settings().value("view/toolbar", True, type=bool) is False
    w.toolbar_action.setChecked(True)


def test_undo_redo_find_have_drawn_icons(qtbot):
    w = CompareWindow(FileDiffView(["a\n", "b\n"]))
    qtbot.addWidget(w)
    by_name = {a.text().replace("&", ""): a for a in w.toolbar.actions() if not a.isSeparator()}
    for name in ("Undo", "Redo", "Find…"):
        icon = by_name[name].icon()
        assert not icon.isNull()
        assert not icon.pixmap(16, 16).toImage().isNull()
