"""Colours taken from Meld's style schemes (data/styles/meld-*.style-scheme)."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor


@dataclass(frozen=True)
class ChunkColors:
    fill: QColor
    line: QColor  # border drawn at chunk top/bottom


def _c(fill: str, line: str) -> ChunkColors:
    return ChunkColors(QColor(fill), QColor(line))


LIGHT = {
    "insert": _c("#d0ffa3", "#a5ff4c"),
    "replace": _c("#bdddff", "#65b2ff"),
    "conflict": _c("#ffa5a3", "#ff4f4c"),
    # Meld paints delete chunks with the insert colours in the source pane.
}
LIGHT["delete"] = LIGHT["insert"]

DARK = {
    "insert": _c("#123806", "#245515"),
    "replace": _c("#003266", "#0053a6"),
    "conflict": _c("#7a2a28", "#ac3b39"),
}
DARK["delete"] = DARK["insert"]

INLINE_LIGHT = QColor("#8ac2ff")
INLINE_DARK = QColor("#24527e")


# meld:current-chunk-highlight in the light and dark schemes
CURRENT_CHUNK_LIGHT = QColor(255, 255, 255, 128)
CURRENT_CHUNK_DARK = QColor(255, 255, 255, 15)


def current_chunk_highlight(base: QColor) -> QColor:
    if _active is not None and _active.current is not None:
        return _active.current
    return CURRENT_CHUNK_DARK if is_dark(base) else CURRENT_CHUNK_LIGHT


def inline_color(base: QColor) -> QColor:
    if _active is not None and _active.inline is not None:
        return _active.inline
    return INLINE_DARK if is_dark(base) else INLINE_LIGHT


def is_dark(base: QColor) -> bool:
    return base.lightness() < 128


def chunk_colors(base: QColor) -> dict[str, ChunkColors]:
    if _active is not None and _active.colors is not None:
        return _active.colors
    return DARK if is_dark(base) else LIGHT


def dimmed(color: QColor, base: QColor, keep: float = 0.3) -> QColor:
    """``color`` faded towards the background, so a settled change recedes and
    only the changes still to decide keep their colour."""
    r = lambda a, b: int(round(a * keep + b * (1 - keep)))
    return QColor(
        r(color.red(), base.red()),
        r(color.green(), base.green()),
        r(color.blue(), base.blue()),
        color.alpha(),
    )


# -- named themes ---------------------------------------------------------------
#
# A theme is a handful of colours. It can be a small JSON file, so a team can
# share one (see the README); the built-in ones are written the same way.
#
#   {"name": "My theme", "scheme": "dark",
#    "base": "#000000", "text": "#dddddd",
#    "insert": ["#fill", "#line"], "replace": [...], "conflict": [...],
#    "inline": "#rrggbb", "current": "#rrggbbaa", "syntax": "monokai"}
#
# Everything except the name is optional. ``scheme`` ("light" or "dark") is the
# Qt colour scheme to force; without it the user's own choice stands. Without
# diff colours the Meld ones for the light or dark scheme are used.

DEFAULT_THEME = "Meld"


def _color(value, field: str) -> QColor:
    """A colour from ``#rrggbb`` or ``#rrggbbaa`` (alpha last, as in CSS) or a name."""
    import re

    color = QColor()
    if isinstance(value, str):
        m = re.fullmatch(r"#([0-9a-fA-F]{6})([0-9a-fA-F]{2})", value)
        color = QColor(f"#{m.group(2)}{m.group(1)}") if m else QColor(value)  # Qt wants alpha first
    if not color.isValid():
        raise ValueError(f"{field}: {value!r} is not a colour")
    return color


@dataclass(frozen=True, eq=False)
class Theme:
    name: str
    scheme: str | None = None
    base: QColor | None = None
    text: QColor | None = None
    #: ``{"insert": ChunkColors, "replace": ..., "conflict": ..., "delete": ...}``
    colors: dict[str, ChunkColors] | None = None
    inline: QColor | None = None
    current: QColor | None = None
    syntax: str | None = None
    builtin: bool = False

    @classmethod
    def from_dict(cls, data: dict, builtin: bool = False) -> "Theme":
        """Raises ValueError for anything that is not a usable theme."""
        if not isinstance(data, dict) or not isinstance(data.get("name"), str) or not data["name"].strip():
            raise ValueError("a theme needs a name")
        scheme = data.get("scheme")
        if scheme not in (None, "light", "dark"):
            raise ValueError(f"scheme: {scheme!r} is not light or dark")
        kinds = [k for k in ("insert", "replace", "conflict") if k in data]
        colors = None
        if kinds:
            if len(kinds) != 3:
                raise ValueError("insert, replace and conflict must be given together")
            colors = {}
            for kind in kinds:
                pair = data[kind]
                if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                    raise ValueError(f"{kind}: expected [fill, line]")
                colors[kind] = ChunkColors(_color(pair[0], kind), _color(pair[1], kind))
            colors["delete"] = colors["insert"]
        for name in ("base", "text", "inline", "current"):
            if name in data:
                _color(data[name], name)
        if "syntax" in data and not isinstance(data["syntax"], str):
            raise ValueError("syntax: expected a Pygments style name")
        return cls(
            name=data["name"].strip(),
            scheme=scheme,
            base=_color(data["base"], "base") if "base" in data else None,
            text=_color(data["text"], "text") if "text" in data else None,
            colors=colors,
            inline=_color(data["inline"], "inline") if "inline" in data else None,
            current=_color(data["current"], "current") if "current" in data else None,
            syntax=data.get("syntax"),
            builtin=builtin,
        )

    def is_dark_theme(self) -> bool | None:
        """Whether the theme is dark, if it says (by scheme or background)."""
        if self.base is not None:
            return is_dark(self.base)
        return None if self.scheme is None else self.scheme == "dark"

    def text_color(self) -> QColor:
        if self.text is not None:
            return self.text
        return QColor("#ffffff") if self.is_dark_theme() else QColor("#000000")

    def background(self) -> QColor:
        if self.base is not None:
            return self.base
        return QColor("#1e1e1e") if self.is_dark_theme() else QColor("#ffffff")


_BUILTIN = [
    {"name": DEFAULT_THEME},
    {"name": "Meld light", "scheme": "light"},
    {"name": "Meld dark", "scheme": "dark"},
    {
        "name": "Black", "scheme": "dark",
        "base": "#000000", "text": "#e6e6e6",
        "insert": ["#0b3a0b", "#1f7a1f"], "replace": ["#00264d", "#1a5fb4"], "conflict": ["#5c1a1a", "#b03a3a"],
        "inline": "#1f5f9f", "current": "#ffffff1f", "syntax": "monokai",
    },
    {
        "name": "High contrast light", "scheme": "light",
        "base": "#ffffff", "text": "#000000",
        "insert": ["#a6f3a6", "#006400"], "replace": ["#9ec9ff", "#00408f"], "conflict": ["#ff9c9a", "#8f0000"],
        "inline": "#4d94ff", "current": "#00000026", "syntax": "default",
    },
    {
        "name": "High contrast dark", "scheme": "dark",
        "base": "#000000", "text": "#ffffff",
        "insert": ["#005a00", "#66ff66"], "replace": ["#003a8c", "#66b2ff"], "conflict": ["#8c0000", "#ff6666"],
        "inline": "#1f5fd0", "current": "#ffffff33", "syntax": "monokai",
    },
    {
        # Blue for added, orange for changed, reddish purple for conflicts (Wong's
        # palette): no red/green pair, and the three stay apart for every kind of colour blindness.
        "name": "Colour-blind safe light", "scheme": "light",
        "base": "#ffffff", "text": "#000000",
        "insert": ["#a9d3f0", "#0072b2"], "replace": ["#f5cc66", "#e69f00"], "conflict": ["#dd9bc0", "#cc79a7"],
        "inline": "#e0a800", "syntax": "default",
    },
    {
        "name": "Colour-blind safe dark", "scheme": "dark",
        "base": "#1e1e1e", "text": "#f0f0f0",
        "insert": ["#0a4d80", "#56b4e9"], "replace": ["#705400", "#e69f00"], "conflict": ["#80305f", "#cc79a7"],
        "inline": "#876400", "syntax": "monokai",
    },
    {
        "name": "Solarized light", "scheme": "light",
        "base": "#fdf6e3", "text": "#4b6169",
        "insert": ["#e8efcf", "#859900"], "replace": ["#dde9f1", "#268bd2"], "conflict": ["#f6d3cb", "#dc322f"],
        "inline": "#c4dcec", "current": "#00000014", "syntax": "solarized-light",
    },
    {
        "name": "Solarized dark", "scheme": "dark",
        "base": "#002b36", "text": "#c0cccc",
        "insert": ["#12382a", "#859900"], "replace": ["#0a3f58", "#268bd2"], "conflict": ["#4d2428", "#dc322f"],
        "inline": "#135470", "current": "#ffffff14", "syntax": "solarized-dark",
    },
]

BUILTIN_THEMES = {t["name"]: Theme.from_dict(t, builtin=True) for t in _BUILTIN}

_active: Theme | None = None
#: Changes whenever the theme does, so caches of drawn colours know to start over.
generation = 0


def use(theme: Theme | None) -> None:
    """Make ``theme`` the one the diff colours come from (None: Meld's own)."""
    global _active, generation
    plain = theme is None or all(
        getattr(theme, f) is None for f in ("base", "text", "colors", "inline", "current", "syntax")
    )
    _active = None if plain else theme
    generation += 1


def active() -> Theme | None:
    return _active


def apply_to(widget) -> None:
    """Give a text or list widget the theme's background and text colours, or
    take them away again when the theme has none (it then follows the system)."""
    from PySide6.QtGui import QPalette

    t = _active
    if t is None or (t.base is None and t.text is None):
        widget.setPalette(QPalette())
        return
    pal = QPalette(widget.palette())
    if t.base is not None:
        pal.setColor(QPalette.ColorRole.Base, t.base)
        pal.setColor(QPalette.ColorRole.AlternateBase, t.base.lighter(108) if is_dark(t.base) else t.base.darker(103))
    if t.text is not None:
        pal.setColor(QPalette.ColorRole.Text, t.text)
        pal.setColor(QPalette.ColorRole.WindowText, t.text)
    widget.setPalette(pal)


def recolor_items(model, state_role, colors_for, base: QColor) -> None:
    """Paint the cells of a ``QStandardItemModel`` again after the colours changed.
    ``state_role`` holds what ``colors_for(state, base)`` needs for each cell."""
    from PySide6.QtGui import QBrush

    def walk(parent):
        for row in range(parent.rowCount()):
            for col in range(parent.columnCount()):
                item = parent.child(row, col)
                if item is None:
                    continue
                state = item.data(state_role)
                if state is not None:
                    bg, fg = colors_for(state, base)
                    item.setBackground(QBrush(bg) if bg is not None else QBrush())
                    item.setForeground(QBrush(fg) if fg is not None else QBrush())
            first = parent.child(row, 0)
            if first is not None and first.hasChildren():
                walk(first)

    walk(model.invisibleRootItem())


def syntax_style(dark: bool, light_default: str, dark_default: str) -> str:
    if _active is not None and _active.syntax:
        return _active.syntax
    return dark_default if dark else light_default


def load_user_themes(directory: str) -> tuple[dict[str, Theme], list[str]]:
    """The ``*.json`` themes in ``directory`` and a message for each that is unusable."""
    import json
    import os

    found: dict[str, Theme] = {}
    problems: list[str] = []
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return found, problems
    for fname in names:
        if not fname.lower().endswith(".json"):
            continue
        path = os.path.join(directory, fname)
        try:
            with open(path, "rb") as f:
                theme = Theme.from_dict(json.loads(f.read().decode("utf-8-sig")))
        except (OSError, ValueError) as err:  # JSON errors are ValueErrors too
            problems.append(f"{fname}: {err}")
            continue
        if theme.name in BUILTIN_THEMES:
            problems.append(f"{fname}: {theme.name!r} is the name of a built-in theme")
        else:
            found[theme.name] = theme
    return found, problems


def all_themes(directory: str | None = None) -> dict[str, Theme]:
    themes = dict(BUILTIN_THEMES)
    if directory:
        themes.update(load_user_themes(directory)[0])
    return themes


def contrast(a: QColor, b: QColor) -> float:
    """WCAG contrast ratio of two colours (1 to 21)."""

    def lum(c: QColor) -> float:
        def ch(v: float) -> float:
            return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

        return 0.2126 * ch(c.redF()) + 0.7152 * ch(c.greenF()) + 0.0722 * ch(c.blueF())

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)
