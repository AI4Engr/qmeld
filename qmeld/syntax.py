"""Syntax highlighting with Pygments, drawn as Scintilla styles.

Pygments lexers work on whole texts. The text is lexed in one go (a moment
after the last edit) and the result written to the editor as styles; a line
that has been edited since is lexed on its own right away until the next full
pass catches up, so typing never shows unstyled text.
"""
from __future__ import annotations

import os
from functools import lru_cache

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QColor

try:
    from pygments.lexers import get_lexer_for_filename
    from pygments.lexers.special import TextLexer
    from pygments.styles import get_style_by_name
    from pygments.util import ClassNotFound
except ImportError:  # Pygments is optional: no highlighting without it
    get_lexer_for_filename = None

#: Texts above this many bytes are shown without highlighting.
MAX_CHARS = 1_000_000

LIGHT_STYLE = "default"
DARK_STYLE = "monokai"


def available() -> bool:
    return get_lexer_for_filename is not None


def _skip_plugin_scan() -> None:
    """Pygments looks for third-party lexer plugins on every lookup by file name,
    reading the metadata of every installed package (about 40 ms the first time).
    qmeld highlights with the lexers Pygments ships."""
    try:
        # pygments.lexers swaps itself for a lazy module; the functions keep
        # the namespace of the original, which is where the name is looked up.
        from pygments.lexers import find_lexer_class_for_filename

        find_lexer_class_for_filename.__globals__["find_plugin_lexers"] = lambda: iter(())
    except (ImportError, AttributeError, KeyError):
        pass


if available():
    _skip_plugin_scan()


@lru_cache(maxsize=512)
def _lexer_class(name: str):
    """The file name is matched against every lexer's patterns (about 25 ms);
    the status labels ask again on every state change, so remember the answer."""
    try:
        return type(get_lexer_for_filename(name))
    except ClassNotFound:
        return None


def lexer_for(path: str | None):
    """A Pygments lexer for the file name, or None (unknown or plain text)."""
    if not available() or not path:
        return None
    cls = _lexer_class(os.path.basename(path))
    return None if cls is None or issubclass(cls, TextLexer) else cls()


#: Style numbers 0..39 are Scintilla's own (0 is the plain text).
FIRST_STYLE = 40
LAST_STYLE = 255


def lex_runs(lexer, text: str) -> list[tuple[int, int, object]]:
    """``(start, length, token)`` of each token of ``text``, in UTF-8 bytes
    (what Scintilla counts in), joined where neighbours have the same token."""
    ascii_only = text.isascii()
    runs: list[list] = []
    pos = 0  # in bytes
    done = 0  # in characters
    for index, token, value in lexer.get_tokens_unprocessed(text):
        if index > done:  # something the lexer skipped
            gap = text[done:index]
            pos += len(gap) if ascii_only else len(gap.encode())
        n = len(value) if ascii_only else len(value.encode())
        if runs and runs[-1][2] == token and runs[-1][0] + runs[-1][1] == pos:
            runs[-1][1] += n
        else:
            runs.append([pos, n, token])
        pos += n
        done = index + len(value)
    return [(a, b, t) for a, b, t in runs]


class SyntaxHighlighter(QObject):
    """Styles an editor's text from a Pygments lexer. ``release`` takes it away."""

    def __init__(self, editor, lexer, dark: bool = False):
        super().__init__(editor)
        self.editor = editor
        self.lexer = lexer
        from qmeld import theme

        try:
            self._style = get_style_by_name(theme.syntax_style(dark, LIGHT_STYLE, DARK_STYLE))
        except ClassNotFound:  # a theme names a style this Pygments does not have
            self._style = get_style_by_name(DARK_STYLE if dark else LIGHT_STYLE)
        #: token -> style number (0: plain)
        self._ids: dict[object, int] = {}
        self._defined: dict[tuple, int] = {}
        self._too_big = False
        self._ready = False
        self._dirty: set[int] = set()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.relex)
        self._quick = QTimer(self)
        self._quick.setSingleShot(True)
        self._quick.timeout.connect(self._style_dirty_lines)
        editor.lines_edited.connect(self._edited)
        editor.restyled.connect(self._restyled)
        #: Nothing is styled until the first full pass, which runs as soon as
        #: the event loop is free so the window can appear first.
        self._timer.start(0)

    def release(self) -> None:
        """Stop styling and give the text its plain look back."""
        self._timer.stop()
        self._quick.stop()
        for signal, slot in ((self.editor.lines_edited, self._edited), (self.editor.restyled, self._restyled)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self.editor.startStyling(0, 0)
        self.editor.setStyling(self.editor.length(), 0)
        self.deleteLater()

    # -- styles ---------------------------------------------------------------

    def _restyled(self) -> None:
        """The editor cleared its styles (font or colours changed): define ours again."""
        self._defined = {}
        self._ids = {}
        if self._ready:
            self._timer.start(0)

    def _style_id(self, token) -> int:
        sid = self._ids.get(token)
        if sid is not None:
            return sid
        style = self._style.style_for_token(token)
        key = (style["color"] or "", bool(style["bold"]), bool(style["italic"]))
        if key == ("", False, False):
            sid = 0
        else:
            sid = self._defined.get(key)
            if sid is None:
                sid = FIRST_STYLE + len(self._defined)
                if sid > LAST_STYLE:
                    sid = 0
                else:
                    ed = self.editor
                    if key[0]:
                        ed.styleSetFore(sid, QColor("#" + key[0]))
                    ed.styleSetBold(sid, key[1])
                    ed.styleSetItalic(sid, key[2])
                    self._defined[key] = sid
        self._ids[token] = sid
        return sid

    # -- lexing -----------------------------------------------------------------

    def _apply(self, start: int, runs: list[tuple[int, int, object]], length: int) -> None:
        """Style ``length`` bytes from ``start``; ``runs`` are relative to it."""
        ed = self.editor
        ed.startStyling(start, 0)
        at = 0
        for pos, n, token in runs:
            if pos > at:
                ed.setStyling(pos - at, 0)
            ed.setStyling(n, self._style_id(token))
            at = pos + n
        if length > at:
            ed.setStyling(length - at, 0)

    def relex(self) -> None:
        """Lex the whole text again and style it."""
        self._timer.stop()
        self._quick.stop()
        self._dirty.clear()
        ed = self.editor
        length = ed.length()
        was_too_big = self._too_big
        self._too_big = length > MAX_CHARS
        self._ready = True
        if self._too_big:
            if not was_too_big:
                ed.startStyling(0, 0)
                ed.setStyling(length, 0)
            return
        self._apply(0, lex_runs(self.lexer, ed.text()), length)

    def _edited(self, first: int, _old: int, new: int) -> None:
        if not self._ready or self._too_big:
            self._timer.start(250)
            return
        self._dirty.update(range(first, first + new))
        self._quick.start(0)
        self._timer.start(250)

    def _style_dirty_lines(self) -> None:
        """Lex the lines edited since the last pass each on its own: not exact
        for what spans lines, but it keeps typing from flashing plain text."""
        ed = self.editor
        count = ed.line_count()
        for line in sorted(self._dirty):
            if line >= count:
                continue
            start = ed.positionFromLine(line)
            end = ed.positionFromLine(line + 1) if line + 1 < count else ed.length()
            text = ed.line_string(line)
            if len(text) > 5000:  # minified lines: not worth it
                runs: list = []
            else:
                runs = lex_runs(self.lexer, text)
            self._apply(start, runs, end - start)
        self._dirty.clear()
