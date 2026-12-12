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
    return CURRENT_CHUNK_DARK if is_dark(base) else CURRENT_CHUNK_LIGHT


def inline_color(base: QColor) -> QColor:
    return INLINE_DARK if is_dark(base) else INLINE_LIGHT


def is_dark(base: QColor) -> bool:
    return base.lightness() < 128


def chunk_colors(base: QColor) -> dict[str, ChunkColors]:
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
