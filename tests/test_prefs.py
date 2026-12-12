import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QMessageBox

from qmeld import prefs
from qmeld._vendor.meld.filters import FilterEntry
from qmeld.dirtree import ScanOptions, default_name_filters
from qmeld.dirview import DirView
from qmeld.filediff import FileDiffView
from qmeld.prefsdialog import PreferencesDialog
from qmeld.window import CompareWindow


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path_factory):
    QSettings.setPath(
        QSettings.Format.IniFormat,
        QSettings.Scope.UserScope,
        str(tmp_path_factory.mktemp("settings")),
    )


def test_editor_prefs_round_trip_and_clamp():
    assert prefs.load_editor_prefs() == prefs.EditorPrefs()
    prefs.save_editor_prefs(prefs.EditorPrefs("Courier New", 14, 4))
    assert prefs.load_editor_prefs() == prefs.EditorPrefs("Courier New", 14, 4)
    prefs.save_editor_prefs(prefs.EditorPrefs("", 0, 500))
    assert prefs.load_editor_prefs().tab_width == 32


def test_filters_round_trip_including_custom_and_empty():
    entries = default_name_filters()
    entries[0].active = False
    prefs.save_filters("name", entries)
    back = prefs.load_filters("name")
    assert [(f.label, f.active, f.filter_string) for f in back] == [
        (f.label, f.active, f.filter_string) for f in entries
    ]
    prefs.save_filters("name", [])
    assert prefs.load_filters("name") == []


def test_scan_options_use_saved_filter_lists():
    opts = ScanOptions()
    opts.name_filters = opts.name_filters[:1]
    prefs.save_scan_options(opts)
    assert len(prefs.load_scan_options().name_filters) == 1


def test_font_and_tab_width_reach_the_editors(qtbot):
    v = FileDiffView(["a\tb", "a\tb"])
    qtbot.addWidget(v)
    v.apply_editor_prefs(prefs.EditorPrefs("", 18, 2))
    ed = v.editors[0]
    assert ed.font().pointSize() == 18
    assert ed.tabStopDistance() == pytest.approx(ed.fontMetrics().horizontalAdvance(" ") * 2)
    v.apply_editor_prefs(prefs.EditorPrefs("", 18, 8))
    assert ed.tabStopDistance() == pytest.approx(ed.fontMetrics().horizontalAdvance(" ") * 8)


def test_geometry_follows_a_font_change(qtbot):
    v = FileDiffView(["a\nb\nc", "a\nB\nc"])
    qtbot.addWidget(v)
    v.show()
    qtbot.waitExposed(v)
    ed = v.editors[0]
    before = ed.line_height()
    v.apply_editor_prefs(prefs.EditorPrefs("", 30, 8))
    assert ed.line_height() > before
    assert ed.y_for_line(2) > 2 * before


def test_dialog_shows_and_saves_editor_prefs(qtbot):
    d = PreferencesDialog()
    qtbot.addWidget(d)
    assert d.system_font.isChecked() and not d.font_box.isEnabled()
    d.system_font.setChecked(False)
    assert d.font_box.isEnabled()
    d.font_size.setValue(15)
    d.tab_width.setValue(3)
    d.scheme.setCurrentIndex(d.scheme.findData("dark"))
    d.accept()
    p = prefs.load_editor_prefs()
    assert (p.font_size, p.tab_width) == (15, 3) and p.font_family
    assert prefs.settings().value("ui/color_scheme") == "dark"
    d2 = PreferencesDialog()
    qtbot.addWidget(d2)
    assert not d2.system_font.isChecked()
    assert d2.tab_width.value() == 3
    assert d2.scheme.currentData() == "dark"


def test_dialog_edits_filters(qtbot):
    d = PreferencesDialog()
    qtbot.addWidget(d)
    t = d.name_filters
    assert t.table.rowCount() == len(default_name_filters())
    t.add_row("Logs", True, "*.log")
    t.table.selectRow(0)
    t.remove_selected()
    d.accept()
    back = prefs.load_filters("name")
    assert back[-1].label == "Logs" and back[-1].active
    assert len(back) == len(default_name_filters())  # one removed, one added
    assert back[0].label != "Backups"


def test_dialog_refuses_a_bad_regex_and_empty_names(qtbot, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: shown.append(a[1]))
    d = PreferencesDialog()
    qtbot.addWidget(d)
    d.text_filters.add_row("Broken", True, "(")
    d.accept()
    assert shown == ["Invalid filter"] and d.result() == 0
    assert not prefs.settings().value("folders/filters_saved", False, type=bool)
    d.text_filters.table.removeRow(d.text_filters.table.rowCount() - 1)
    d.name_filters.add_row("", True, "x")  # no name
    d.accept()
    assert len(shown) == 2 and d.tabs.currentIndex() == 2


def test_reset_restores_defaults(qtbot):
    d = PreferencesDialog()
    qtbot.addWidget(d)
    d.name_filters.table.setRowCount(0)
    d.name_filters.reset()
    assert d.name_filters.table.rowCount() == len(default_name_filters())


def test_window_applies_preferences_everywhere(qtbot, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for p, t in ((a, "1"), (b, "2")):
        p.mkdir()
        (p / "f.txt").write_text(t)
        (p / "x.log").write_text(t)
    dv = DirView([str(a), str(b)])
    win = CompareWindow(dv)
    qtbot.addWidget(win)
    dv.scan_now()
    fv = win.open_files([str(a / "f.txt"), str(b / "f.txt")], origin=dv)

    prefs.save_editor_prefs(prefs.EditorPrefs("", 20, 4))
    prefs.save_filters("name", [FilterEntry.new_from_gsetting(("Logs", True, "*.log"), FilterEntry.SHELL)])
    prefs.settings().setValue("folders/filters_saved", True)
    win.apply_preferences()
    assert fv.editors[0].font().pointSize() == 20
    dv.scan_now()
    names = [n.basename for n in dv.comparison.rows()]
    assert "x.log" not in names and "f.txt" in names
    # Tabs opened later get the new settings too.
    fv2 = win.open_files([str(a / "x.log"), str(b / "x.log")])
    assert fv2.editors[0].font().pointSize() == 20


def test_preferences_action_is_in_the_file_menu(qtbot):
    win = CompareWindow(FileDiffView(["a", "b"]))
    qtbot.addWidget(win)
    assert win.preferences_action in win.file_menu.actions()
    keys = [k.toString() for a in win.actions() for k in a.shortcuts()] + [
        k.toString() for k in win.preferences_action.shortcuts()
    ]
    assert "Ctrl+," in keys
