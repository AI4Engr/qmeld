"""Minimal stand-ins for the GObject/GLib bits Meld's engine touches.

The vendored engine needs only:
  * ``GObject.GObject`` with ``__gsignals__``, ``connect`` and ``emit``
  * ``GLib.idle_add`` to defer a callable to the event loop

Both are implemented on top of Qt so callbacks run on the GUI thread.
"""
from PySide6.QtCore import QTimer


class _SignalFlags:
    RUN_FIRST = 1


class _GObjectModule:
    SignalFlags = _SignalFlags


class _GObjectBase:
    __gsignals__: dict = {}

    def __init__(self):
        self._handlers: dict[str, list] = {}

    def connect(self, name, callback, *args):
        if name not in self.__gsignals__:
            raise TypeError(f"unknown signal {name!r}")
        self._handlers.setdefault(name, []).append((callback, args))
        return (name, callback)

    def disconnect(self, handle):
        name, callback = handle
        self._handlers[name] = [
            h for h in self._handlers.get(name, []) if h[0] is not callback
        ]

    def emit(self, name, *emit_args):
        for callback, args in list(self._handlers.get(name, [])):
            callback(self, *emit_args, *args)


GObject = _GObjectModule
GObject.GObject = _GObjectBase


class GLib:
    @staticmethod
    def idle_add(func, *args):
        QTimer.singleShot(0, lambda: func(*args))
        return 0
