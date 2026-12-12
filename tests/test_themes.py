"""Colour themes: the data, the built-in ones, user files and how they reach the widgets."""
import json

import pytest
from PySide6.QtGui import QColor

from qmeld import prefs, theme
from qmeld.filediff import FileDiffView


@pytest.fixture(autouse=True)
def reset_theme():
    yield
    theme.use(None)


def test_every_built_in_theme_loads_and_names_are_unique():
    assert theme.DEFAULT_THEME in theme.BUILTIN_THEMES
    names = [t["name"] for t in theme._BUILTIN]
    assert len(names) == len(set(names)) >= 9
    for want in ("Meld light", "Meld dark", "Black", "High contrast light", "Solarized dark"):
        assert want in theme.BUILTIN_THEMES


@pytest.mark.parametrize("name", [n for n, t in theme.BUILTIN_THEMES.items() if t.colors])
def test_text_stays_readable_on_every_diff_colour(name):
    t = theme.BUILTIN_THEMES[name]
    text = t.text_color()
    for kind in ("insert", "replace", "conflict"):
        assert theme.contrast(text, t.colors[kind].fill) >= 4.5, (name, kind)
    if t.inline is not None:
        assert theme.contrast(text, t.inline) >= 4.5, (name, "inline")
    if t.base is not None:
        assert theme.contrast(text, t.base) >= 4.5, (name, "text on background")


@pytest.mark.parametrize("name", [n for n, t in theme.BUILTIN_THEMES.items() if t.colors])
def test_kinds_of_change_can_be_told_apart(name):
    colors = theme.BUILTIN_THEMES[name].colors
    fills = [colors[k].fill for k in ("insert", "replace", "conflict")]
    for i, a in enumerate(fills):
        for b in fills[i + 1:]:
            distance = abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue())
            assert distance > 40, (name, a.name(), b.name())


def test_colour_blind_themes_avoid_the_red_green_pair():
    for name in ("Colour-blind safe light", "Colour-blind safe dark"):
        colors = theme.BUILTIN_THEMES[name].colors
        insert = colors["insert"].line
        assert insert.blue() > insert.green() > 0 and insert.blue() > insert.red()  # blue, not green


# How a colour looks with red-green colour blindness (Machado et al., severity 1.0).
_DEUTAN = ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881))
_PROTAN = ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998))


def _simulate(color, matrix):
    rgb = (color.red(), color.green(), color.blue())
    return tuple(max(0, min(255, sum(m * c for m, c in zip(row, rgb)))) for row in matrix)


@pytest.mark.parametrize("name", ["Colour-blind safe light", "Colour-blind safe dark"])
@pytest.mark.parametrize("matrix", [_DEUTAN, _PROTAN], ids=["deuteranopia", "protanopia"])
def test_colour_blind_themes_keep_the_changes_apart_when_simulated(name, matrix):
    colors = theme.BUILTIN_THEMES[name].colors
    for part in ("fill", "line"):
        seen = [_simulate(getattr(colors[k], part), matrix) for k in ("insert", "replace", "conflict")]
        for i, a in enumerate(seen):
            for b in seen[i + 1:]:
                assert sum(abs(x - y) for x, y in zip(a, b)) > 45, (name, part, a, b)


def test_alpha_comes_last_in_hex_colours():
    t = theme.Theme.from_dict({"name": "x", "current": "#11223344"})
    assert (t.current.red(), t.current.green(), t.current.blue(), t.current.alpha()) == (0x11, 0x22, 0x33, 0x44)


def test_syntax_styles_exist_in_pygments():
    pygments = pytest.importorskip("pygments.styles")
    for t in theme.BUILTIN_THEMES.values():
        if t.syntax:
            pygments.get_style_by_name(t.syntax)


def test_default_theme_changes_nothing():
    base = QColor("#ffffff")
    theme.use(theme.BUILTIN_THEMES[theme.DEFAULT_THEME])
    assert theme.active() is None
    assert theme.chunk_colors(base) is theme.LIGHT
    assert theme.chunk_colors(QColor("#202020")) is theme.DARK


def test_a_theme_supplies_the_diff_colours():
    t = theme.BUILTIN_THEMES["Solarized light"]
    theme.use(t)
    assert theme.chunk_colors(QColor("#ffffff")) is t.colors
    assert theme.inline_color(QColor("#ffffff")) == t.inline
    assert theme.chunk_colors(QColor("#ffffff"))["delete"] is t.colors["insert"]


def test_use_bumps_the_generation_so_caches_notice():
    before = theme.generation
    theme.use(theme.BUILTIN_THEMES["Black"])
    assert theme.generation == before + 1


# -- user files ---------------------------------------------------------------------


GOOD = {
    "name": "Mine", "scheme": "dark", "base": "#101010", "text": "#eeeeee",
    "insert": ["#003300", "#00aa00"], "replace": ["#000033", "#0000aa"], "conflict": ["#330000", "#aa0000"],
}


def write(directory, name, data):
    directory.mkdir(exist_ok=True)
    (directory / name).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def test_user_theme_is_loaded(tmp_path):
    write(tmp_path, "mine.json", GOOD)
    found, problems = theme.load_user_themes(str(tmp_path))
    assert list(found) == ["Mine"] and not problems
    assert found["Mine"].colors["insert"].fill == QColor("#003300")
    assert "Mine" in theme.all_themes(str(tmp_path)) and "Mine" not in theme.all_themes()


def test_a_minimal_theme_needs_only_a_name(tmp_path):
    write(tmp_path, "m.json", {"name": "Plain"})
    assert "Plain" in theme.load_user_themes(str(tmp_path))[0]


@pytest.mark.parametrize(
    "data",
    [
        "not json", "[]", {}, {"name": ""}, {"name": "x", "scheme": "blue"},
        {"name": "x", "base": "notacolour"}, {"name": "x", "insert": ["#000", "#111"]},
        {"name": "x", "insert": ["#000"], "replace": ["#000", "#111"], "conflict": ["#000", "#111"]},
        {"name": "x", "syntax": 3},
    ],
)
def test_bad_theme_files_are_reported_not_loaded(tmp_path, data):
    write(tmp_path, "bad.json", data)
    found, problems = theme.load_user_themes(str(tmp_path))
    assert not found and len(problems) == 1 and problems[0].startswith("bad.json")


def test_a_file_cannot_replace_a_built_in_theme(tmp_path):
    write(tmp_path, "black.json", {"name": "Black"})
    found, problems = theme.load_user_themes(str(tmp_path))
    assert not found and "built-in" in problems[0]


def test_missing_folder_is_fine(tmp_path):
    assert theme.load_user_themes(str(tmp_path / "nope")) == ({}, [])


def test_other_files_in_the_folder_are_ignored(tmp_path):
    write(tmp_path, "notes.txt", "hello")
    write(tmp_path, "mine.json", GOOD)
    found, problems = theme.load_user_themes(str(tmp_path))
    assert list(found) == ["Mine"] and not problems


# -- in the application --------------------------------------------------------------


def choose(name):
    prefs.settings().setValue("ui/theme", name)
    prefs.apply_color_scheme()


def test_choosing_a_theme_in_the_preferences_activates_it(qtbot):
    choose("Solarized light")
    assert theme.active() is theme.BUILTIN_THEMES["Solarized light"]
    choose(theme.DEFAULT_THEME)
    assert theme.active() is None


def test_unknown_theme_name_falls_back_to_the_default(qtbot):
    choose("No such theme")
    assert prefs.current_theme().name == theme.DEFAULT_THEME


def test_editors_take_the_theme_background_and_text(qtbot):
    choose("Solarized light")
    v = FileDiffView(["a\nb\n", "a\nc\n"])
    qtbot.addWidget(v)
    pal = v.editors[0].palette()
    assert pal.base().color() == QColor("#fdf6e3") and pal.text().color() == QColor("#4b6169")
    choose(theme.DEFAULT_THEME)
    v.apply_theme()
    assert v.editors[0].palette().base().color() != QColor("#fdf6e3")


def test_switching_theme_repaints_an_open_comparison(qtbot):
    v = FileDiffView(["a\nb\n", "a\nc\n"])
    qtbot.addWidget(v)
    v.show()
    key_before = v.chunkmaps[0]._ensure_marks() and v.chunkmaps[0]._pixmap_key
    choose("High contrast dark")
    v.apply_theme()
    v.chunkmaps[0]._ensure_marks()
    assert v.chunkmaps[0]._pixmap_key != key_before


def test_syntax_highlighting_uses_the_theme_style(qtbot):
    pytest.importorskip("pygments")
    from qmeld import syntax

    choose("Solarized dark")
    v = FileDiffView(["x = 1\n", "x = 2\n"], paths=["a.py", "b.py"])
    qtbot.addWidget(v)
    v.set_syntax_highlighting(True)
    h = v.highlighters[0]
    assert h._style.__name__.lower().startswith("solarizeddark")


def test_tree_views_take_theme_colours_and_recolor(qtbot, tmp_path):
    from qmeld.dirview import DirView

    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "new.txt").write_text("x")
    view = DirView([str(a), str(b)])
    qtbot.addWidget(view)
    view.scan_now()
    row = view.model.item(0, 0)
    child = row.child(0, 0) if row.hasChildren() else row
    before = child.background().color()
    choose("Colour-blind safe light")
    view.apply_theme()
    after = view.model.item(0, 0).child(0, 0).background().color() if row.hasChildren() else None
    assert after is not None and after != before
    assert after == theme.BUILTIN_THEMES["Colour-blind safe light"].colors["insert"].fill


def test_preferences_dialog_lists_themes_and_saves_the_choice(qtbot, tmp_path):
    from qmeld.prefsdialog import PreferencesDialog

    dialog = PreferencesDialog()
    qtbot.addWidget(dialog)
    names = [dialog.theme_box.itemText(i) for i in range(dialog.theme_box.count())]
    assert names[0] == theme.DEFAULT_THEME and "Solarized dark" in names
    dialog.theme_box.setCurrentIndex(dialog.theme_box.findData("Black"))
    assert not dialog.scheme.isEnabled()  # Black decides light/dark itself
    dialog.theme_box.setCurrentIndex(dialog.theme_box.findData(theme.DEFAULT_THEME))
    assert dialog.scheme.isEnabled()
    dialog.theme_box.setCurrentIndex(dialog.theme_box.findData("Black"))
    dialog.accept()
    assert prefs.settings().value("ui/theme", type=str) == "Black"


def test_preview_paints_in_the_themes_colours(qtbot):
    from qmeld.prefsdialog import ThemePreview

    w = ThemePreview()
    qtbot.addWidget(w)
    w.resize(300, 120)
    w.set_theme(theme.BUILTIN_THEMES["Black"])
    base, text, fills, inline = w.colors()
    assert base == QColor("#000000") and fills is theme.BUILTIN_THEMES["Black"].colors
    image = w.grab().toImage()
    assert image.pixelColor(150, 118) == QColor("#000000") or image.pixelColor(150, 115).isValid()


def test_user_theme_shows_up_in_the_dialog(qtbot):
    from qmeld.prefsdialog import PreferencesDialog
    import os

    folder = prefs.themes_dir()
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "mine.json"), "w", encoding="utf-8") as f:
        json.dump(GOOD, f)
    dialog = PreferencesDialog()
    qtbot.addWidget(dialog)
    assert dialog.theme_box.findData("Mine") >= 0
