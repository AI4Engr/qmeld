"""Persistent settings."""
from __future__ import annotations

from PySide6.QtCore import QSettings

from qmeld.dirtree import STATUS_FILTER_STATES, ScanOptions

_FLAGS = ("ignore_case", "ignore_symlinks", "shallow_comparison", "ignore_blank_lines")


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
        if isinstance(kinds, str):
            kinds = [kinds] if kinds else []
        opts.state_filters = frozenset().union(
            frozenset(), *(STATUS_FILTER_STATES[k] for k in kinds if k in STATUS_FILTER_STATES)
        )
    for group, entries in (("name_filters", opts.name_filters), ("text_filters", opts.text_filters)):
        active = s.value(f"folders/{group}", None)
        if active is None:
            continue
        if isinstance(active, str):
            active = [active] if active else []
        for entry in entries:
            if entry.filter is not None:
                entry.active = entry.label in active
    return opts


def save_scan_options(opts: ScanOptions, s: QSettings | None = None) -> None:
    s = s or settings()
    for name in _FLAGS:
        s.setValue(f"folders/{name}", getattr(opts, name))
    s.setValue(
        "folders/status",
        [k for k, states in STATUS_FILTER_STATES.items() if states & set(opts.state_filters)],
    )
    s.setValue("folders/name_filters", [f.label for f in opts.name_filters if f.active])
    s.setValue("folders/text_filters", [f.label for f in opts.text_filters if f.active])
