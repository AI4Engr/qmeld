"""Syntax highlighting with Pygments.

Pygments lexers work on whole texts, Qt highlighters line by line. The text is
lexed in one go (a moment after the last edit) and the result is cached per
line; a line that has been edited since is lexed on its own until the next full
pass catches up, so typing never shows unstyled text.
"""
from __future__ import annotations

import os
from bisect import bisect_right
from functools import lru_cache

from PySide6.QtCore import QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QSyntaxHighlighter,
    QTextBlock,
    QTextBlockUserData,
    QTextCharFormat,
    QTextDocument,
)

from qmeld.inline import utf16_col

try:
    from pygments.lexers import get_lexer_for_filename
    from pygments.lexers.special import TextLexer
    from pygments.styles import get_style_by_name
    from pygments.util import ClassNotFound
except ImportError:  # Pygments is optional: no highlighting without it
    get_lexer_for_filename = None

#: Texts above this many characters are shown without highlighting.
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


def lex_lines(lexer, lines: list[str]) -> list[list[tuple[int, int, object]]]:
    """Per line, ``(start, length, token)`` in UTF-16 columns for each token."""
    text = "\n".join(lines)
    starts = [0]
    for line in lines[:-1]:
        starts.append(starts[-1] + len(line) + 1)
    out: list[list[tuple[int, int, object]]] = [[] for _ in lines]
    for index, token, value in lexer.get_tokens_unprocessed(text):
        pos = index
        for piece in value.split("\n"):
            if piece:
                n = bisect_right(starts, pos) - 1
                if n < len(lines):
                    col = pos - starts[n]
                    lo = utf16_col(lines[n], col)
                    hi = utf16_col(lines[n], col + len(piece))
                    out[n].append((lo, hi - lo, token))
            pos += len(piece) + 1
    return out


class _Applied(QTextBlockUserData):
    """What a block was last highlighted with. Qt moves it along with the block."""

    def __init__(self, key):
        super().__init__()
        self.key = key


class SyntaxHighlighter(QSyntaxHighlighter):
    def __init__(self, document: QTextDocument, lexer, dark: bool = False):
        super().__init__(document)
        self.lexer = lexer
        from qmeld import theme

        try:
            self._style = get_style_by_name(theme.syntax_style(dark, LIGHT_STYLE, DARK_STYLE))
        except ClassNotFound:  # a theme names a style this Pygments does not have
            self._style = get_style_by_name(DARK_STYLE if dark else LIGHT_STYLE)
        self._formats: dict[object, QTextCharFormat | None] = {}
        #: block number -> (line text when lexed, spans)
        self._cache: dict[int, tuple[str, list]] = {}
        self._too_big = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.relex)
        document.contentsChanged.connect(lambda: self._timer.start(250))
        #: Nothing is styled until the first full pass, which runs as soon as
        #: the event loop is free so the window can appear first.
        self._ready = False
        self._timer.start(0)

    def _format(self, token) -> QTextCharFormat | None:
        if token not in self._formats:
            style = self._style.style_for_token(token)
            fmt = None
            if style["color"] or style["bold"] or style["italic"]:
                fmt = QTextCharFormat()
                if style["color"]:
                    fmt.setForeground(QColor("#" + style["color"]))
                if style["bold"]:
                    fmt.setFontWeight(QFont.Weight.Bold)
                if style["italic"]:
                    fmt.setFontItalic(True)
            self._formats[token] = fmt
        return self._formats[token]

    def _lex(self) -> list[QTextBlock]:
        doc = self.document()
        self._cache = {}
        was_too_big = self._too_big
        self._too_big = doc is None or doc.characterCount() > MAX_CHARS
        if self._too_big:
            if not was_too_big and self._ready:
                self.rehighlight()  # clears the styles now out of date
            return []
        blocks, lines = [], []
        block = doc.begin()
        while block.isValid():
            blocks.append(block)
            lines.append(block.text())
            block = block.next()
        spans = lex_lines(self.lexer, lines)
        self._cache = {i: (line, s) for i, (line, s) in enumerate(zip(lines, spans))}
        return blocks

    def relex(self) -> None:
        """Lex the whole document again and restyle the lines that changed."""
        self._timer.stop()
        blocks = self._lex()
        if not self._ready:
            self._ready = True
            self.rehighlight()
            return
        for i, block in enumerate(blocks):
            applied = block.userData()
            key = self._cache[i]
            if applied is None or applied.key != key:
                self.rehighlightBlock(block)

    def highlightBlock(self, text: str) -> None:
        if not self._ready or self._too_big:
            return
        if len(text) > 5000:  # minified lines: not worth it
            # Leave it unstyled, but record it as done so a later pass skips it.
            self.setCurrentBlockUserData(_Applied(self._cache.get(self.currentBlock().blockNumber())))
            return
        entry = self._cache.get(self.currentBlock().blockNumber())
        if entry is not None and entry[0] == text:
            spans = entry[1]
        else:
            spans = lex_lines(self.lexer, [text])[0]
            entry = (text, spans)
        self.setCurrentBlockUserData(_Applied(entry))
        for start, length, token in spans:
            fmt = self._format(token)
            if fmt is not None:
                self.setFormat(start, length, fmt)
