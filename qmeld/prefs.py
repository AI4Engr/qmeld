"""Persistent settings."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QSettings

from qmeld._vendor.meld.filters import FilterEntry
from qmeld.dirtree import STATUS_FILTER_STATES, ScanOptions

_FLAGS = ("ignore_case", "ignore_symlinks", "shallow_comparison", "ignore_blank_lines")


_system_font = None


def apply_ui_font() -> None:
    """The font of menus, toolbars, lists and the rest of the interface: the one
    chosen in the preferences, or the system's own (size 0 / no family)."""
    from PySide6.QtGui import QFont, QGuiApplication
    from PySide6.QtWidgets import QApplication

    global _system_font
    if _system_font is None:
        _system_font = QFont(QGuiApplication.font())
    s = settings()
    family = s.value("ui/font_family", "", type=str)
    size = s.value("ui/font_size", 0, type=int)
    font = QFont(_system_font)
    if family:
        font.setFamily(family)
    if size > 0:
        font.setPointSize(size)
    if font != QGuiApplication.font():
        QApplication.setFont(font)  # (the widgets one: it also reaches windows already open)


def system_ui_font():
    """The interface font the system would use (what "default" means)."""
    from PySide6.QtGui import QFont, QGuiApplication

    return QFont(_system_font or QGuiApplication.font())


def themes_dir() -> str:
    """Where the user's own themes (``*.json``) are looked for."""
    import os

    return os.path.join(os.path.dirname(settings().fileName()), "themes")


def available_themes() -> dict:
    from qmeld import theme

    return theme.all_themes(themes_dir())


def current_theme():
    """The theme chosen in the preferences (the default one if it is gone)."""
    from qmeld import theme

    themes = available_themes()
    return themes.get(settings().value("ui/theme", theme.DEFAULT_THEME, type=str)) or themes[theme.DEFAULT_THEME]


def apply_color_scheme(name: str | None = None) -> None:
    """Pick up the chosen theme, and force the light or dark look (a theme may
    ask for one) or follow the system ("system")."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication

    from qmeld import theme

    chosen = current_theme()
    theme.use(chosen)
    name = chosen.scheme or name or settings().value("ui/color_scheme", "system", type=str)
    scheme = {
        "light": Qt.ColorScheme.Light,
        "dark": Qt.ColorScheme.Dark,
    }.get(name, Qt.ColorScheme.Unknown)
    QGuiApplication.styleHints().setColorScheme(scheme)


def settings() -> QSettings:
    # Explicit INI format: the same on every platform, and tests can redirect
    # it with QSettings.setPath().
    return QSettings(
        QSettings.Format.IniFormat, QSettings.Scope.UserScope, "qmeld", "qmeld"
    )


def load_scan_options(s: QSettings | None = None) -> ScanOptions:
    """Folder comparison options as last saved (Meld's defaults otherwise)."""
    s = s or settings()
    opts = ScanOptions()
    for name in _FLAGS:
        opts_value = s.value(f"folders/{name}", getattr(opts, name), type=bool)
        setattr(opts, name, opts_value)
    kinds = s.value("folders/status", None)
    if kinds is not None:
        if isinstance(kinds, str):  # comma separated; an empty string is "none"
            kinds = kinds.split(",")
        opts.state_filters = frozenset().union(
            frozenset(), *(STATUS_FILTER_STATES[k] for k in kinds if k in STATUS_FILTER_STATES)
        )
    if s.value("folders/filters_saved", False, type=bool):
        opts.name_filters = load_filters("name", s)
        opts.text_filters = load_filters("text", s)
    return opts


def save_scan_options(opts: ScanOptions, s: QSettings | None = None) -> None:
    s = s or settings()
    for name in _FLAGS:
        s.setValue(f"folders/{name}", getattr(opts, name))
    s.setValue(
        "folders/status",
        ",".join(k for k, states in STATUS_FILTER_STATES.items() if states & set(opts.state_filters)),
    )
    save_filters("name", opts.name_filters, s)
    save_filters("text", opts.text_filters, s)
    s.setValue("folders/filters_saved", True)


_FILTER_TYPES = {"name": FilterEntry.SHELL, "text": FilterEntry.REGEX}


def load_filters(kind: str, s: QSettings | None = None) -> list[FilterEntry]:
    """The saved filters of ``kind`` ("name" or "text"), as Meld would load them."""
    s = s or settings()
    group = f"folders/{kind}_filter_list"
    n = s.beginReadArray(group)
    rows = []
    for i in range(n):
        s.setArrayIndex(i)
        rows.append(
            (
                s.value("label", "", type=str),
                s.value("active", False, type=bool),
                s.value("pattern", "", type=str),
            )
        )
    s.endArray()
    return [FilterEntry.new_from_gsetting(r, _FILTER_TYPES[kind]) for r in rows]


def save_filters(kind: str, entries: list[FilterEntry], s: QSettings | None = None) -> None:
    s = s or settings()
    group = f"folders/{kind}_filter_list"
    s.remove(group)
    s.beginWriteArray(group, len(entries))
    for i, f in enumerate(entries):
        s.setArrayIndex(i)
        s.setValue("label", f.label)
        s.setValue("active", f.active)
        s.setValue("pattern", f.filter_string)
    s.endArray()


@dataclass
class EditorPrefs:
    #: Empty means the system's fixed-width font.
    font_family: str = ""
    #: Zero means the font's default size.
    font_size: int = 0
    tab_width: int = 8
    #: Ease mouse wheel scrolling instead of jumping.
    smooth_scroll: bool = True


def load_editor_prefs(s: QSettings | None = None) -> EditorPrefs:
    s = s or settings()
    d = EditorPrefs()
    return EditorPrefs(
        s.value("editor/font_family", d.font_family, type=str),
        s.value("editor/font_size", d.font_size, type=int),
        max(1, min(32, s.value("editor/tab_width", d.tab_width, type=int))),
        s.value("editor/smooth_scroll", d.smooth_scroll, type=bool),
    )


def save_editor_prefs(p: EditorPrefs, s: QSettings | None = None) -> None:
    s = s or settings()
    s.setValue("editor/font_family", p.font_family)
    s.setValue("editor/font_size", p.font_size)
    s.setValue("editor/tab_width", p.tab_width)
    s.setValue("editor/smooth_scroll", p.smooth_scroll)
