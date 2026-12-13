"""Meld's header bar and buttons, drawn with the colours of GTK's Adwaita theme
(measured from Meld 3.24 on Windows) so qmeld's top row looks like Meld's.

The light or dark set is picked from the window colour; an inactive window
gets the flatter "backdrop" set, as in GTK.
"""
from __future__ import annotations

LIGHT = dict(
    fg="#2e3436", fg_off="#929595",
    # header bar: 1px shine at the top, a gradient, a 1px line at the bottom
    bar_shine="#fbfbfb", bar_top="#edeae8", bar_bottom="#dfdcd8", bar_foot="#d9d5d1", bar_line="#bfb8b1",
    # buttons: outline (darker at the bottom), 1px shine inside the top edge, a gradient
    border="#cdc7c2", border_bottom="#bfb8b1", shine="#ffffff", top="#f6f5f4", bottom="#edebe9",
    hover_top="#f8f8f7", hover_bottom="#f6f5f4", pressed="#dad6d2", off="#faf9f8",
)
LIGHT_BACKDROP = {**LIGHT, **dict(
    bar_shine="#f6f5f4", bar_top="#f6f5f4", bar_bottom="#f6f5f4", bar_foot="#f6f5f4", bar_line="#d5d0cc",
    border="#d5d0cc", border_bottom="#d5d0cc", shine="#f6f5f4", top="#f6f5f4", bottom="#f6f5f4",
    off="#f6f5f4",
)}
DARK = dict(
    fg="#eeeeec", fg_off="#919190",
    bar_shine="#353535", bar_top="#2d2d2d", bar_bottom="#262626", bar_foot="#232323", bar_line="#070707",
    border="#1b1b1b", border_bottom="#070707", shine="#3d3d3d", top="#3a3a3a", bottom="#373737",
    hover_top="#444444", hover_bottom="#3c3c3c", pressed="#1e1e1e", off="#323232",
)
DARK_BACKDROP = {**DARK, **dict(
    bar_shine="#353535", bar_top="#353535", bar_bottom="#353535", bar_foot="#353535", bar_line="#202020",
    border="#202020", border_bottom="#202020", shine="#353535", top="#353535", bottom="#353535",
    off="#353535",
)}

BUTTON_HEIGHT = 34
RADIUS = 5


def colors(palette, active: bool = True) -> dict[str, str]:
    dark = palette.window().color().lightness() < 128
    if dark:
        return DARK if active else DARK_BACKDROP
    return LIGHT if active else LIGHT_BACKDROP


def _fill(top: str, bottom: str, shine: str) -> str:
    """A vertical gradient with a 1px shine under the top edge (GTK's inset shadow)."""
    return (
        f"qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {shine}, stop:0.045 {shine}, "
        f"stop:0.05 {top}, stop:1 {bottom})"
    )


def button_rules(c: dict[str, str], sel: str = "QToolButton") -> str:
    """An Adwaita button: outline, gradient, flat when pressed or disabled."""
    return f"""
        {sel} {{ color: {c['fg']}; border: 1px solid {c['border']}; border-bottom-color: {c['border_bottom']};
                 border-radius: {RADIUS}px; background: {_fill(c['top'], c['bottom'], c['shine'])}; }}
        {sel}:hover {{ background: {_fill(c['hover_top'], c['hover_bottom'], c['shine'])}; }}
        {sel}:pressed, {sel}:checked {{ background: {c['pressed']}; }}
        {sel}:disabled {{ color: {c['fg_off']}; background: {c['off']}; border-bottom-color: {c['border']}; }}
    """


def toolbar_style(c: dict[str, str]) -> str:
    """The toolbar in the header bar: the buttons of a group are joined into one
    box (``group`` is set on each button by the window), groups 6px apart."""
    return (
        "QToolBar { border: 0; background: transparent; spacing: 0px; padding: 0px; margin: 0px; }"
        "QToolBar::separator { width: 6px; background: transparent; }"
        "QLabel { background: transparent; }"
        + button_rules(c)
        + f"""
        QToolButton {{ padding: 0px 9px; border-radius: 0px; }}
        QToolButton[group="single"] {{ border-radius: {RADIUS}px; }}
        QToolButton[group="first"] {{ border-top-left-radius: {RADIUS}px; border-bottom-left-radius: {RADIUS}px; }}
        QToolButton[group="middle"] {{ border-left: none; }}
        QToolButton[group="last"] {{ border-left: none; border-top-right-radius: {RADIUS}px;
                                   border-bottom-right-radius: {RADIUS}px; }}
        """
    )


def title_button_style(c: dict[str, str]) -> str:
    """Minimise / maximise / close: a bare glyph, a button only under the mouse."""
    return f"""
        QToolButton {{ border: 1px solid transparent; border-radius: {RADIUS}px; background: transparent; }}
        QToolButton:hover {{ border-color: {c['border']}; border-bottom-color: {c['border_bottom']};
                             background: {_fill(c['hover_top'], c['hover_bottom'], c['shine'])}; }}
        QToolButton:pressed {{ border-color: {c['border']}; background: {c['pressed']}; }}
    """


#: Column headers of the folder and repository trees: the window colour, a fine
#: line under the row and between columns instead of Qt's raised cells. The
#: ``palette()`` references follow a change of scheme by themselves.
HEADER_STYLE = """
    QHeaderView::section {
        background: palette(window); color: palette(window-text);
        border: none; border-right: 1px solid palette(midlight); border-bottom: 1px solid palette(mid);
        padding: 3px 8px; font-weight: 600;
    }
    QHeaderView::section:last { border-right: none; }
"""


def style_header(header) -> None:
    header.setStyleSheet(HEADER_STYLE)
