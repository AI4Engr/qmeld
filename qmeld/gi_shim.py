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


class _GError(Exception):
    """Stands in for GLib.Error (only what Meld's file-listing code looks at)."""

    domain = "g-io-error-quark"

    def __init__(self, message="", code=0, domain="g-io-error-quark"):
        super().__init__(message)
        self.code = code
        self.domain = domain

    def matches(self, domain, code):
        return self.domain == domain and self.code == code


class GLib:
    Error = _GError

    @staticmethod
    def idle_add(func, *args):
        QTimer.singleShot(0, lambda: func(*args))
        return 0


# -- Gio: just enough file listing for meld/vc/_vc.py -------------------------

import os  # noqa: E402
import stat as _stat  # noqa: E402

_IO_DOMAIN = "g-io-error-quark"


class _FileType:
    UNKNOWN, REGULAR, DIRECTORY, SYMBOLIC_LINK = 0, 1, 2, 3


class _IOErrorEnum:
    NOT_FOUND = 1
    PERMISSION_DENIED = 14
    FAILED = 0


class _QueryFlags:
    NONE = 0
    NOFOLLOW_SYMLINKS = 1


class _FileInfo:
    def __init__(self, name: str, mode: int):
        self._name = name
        self._mode = mode

    def get_name(self):
        return self._name

    get_display_name = get_name

    def get_file_type(self):
        if _stat.S_ISDIR(self._mode):
            return _FileType.DIRECTORY
        if _stat.S_ISLNK(self._mode):
            return _FileType.SYMBOLIC_LINK
        if _stat.S_ISREG(self._mode):
            return _FileType.REGULAR
        return _FileType.UNKNOWN


def _io_error(err: OSError) -> _GError:
    code = {2: _IOErrorEnum.NOT_FOUND, 13: _IOErrorEnum.PERMISSION_DENIED}.get(
        err.errno, _IOErrorEnum.FAILED
    )
    return _GError(str(err), code, _IO_DOMAIN)


class _File:
    def __init__(self, path: str):
        self._path = path

    def get_path(self):
        return self._path

    def query_info(self, _attributes, _flags, _cancellable=None):
        try:
            st = os.lstat(self._path)
        except OSError as err:
            raise _io_error(err) from err
        return _FileInfo(os.path.basename(self._path), st.st_mode)

    def enumerate_children(self, _attributes, _flags, _cancellable=None):
        try:
            names = os.listdir(self._path)
        except OSError as err:
            raise _io_error(err) from err
        return _Enumerator(self._path, names)


class _Enumerator:
    def __init__(self, parent: str, names: list[str]):
        self._parent = parent
        self._names = names

    def __iter__(self):
        for name in self._names:
            try:
                st = os.lstat(os.path.join(self._parent, name))
            except OSError:
                continue  # vanished while listing
            yield _FileInfo(name, st.st_mode)

    def get_child(self, info: _FileInfo) -> _File:
        return _File(os.path.join(self._parent, info.get_name()))


class Gio:
    FileType = _FileType
    IOErrorEnum = _IOErrorEnum
    FileQueryInfoFlags = _QueryFlags

    class File:
        @staticmethod
        def new_for_path(path: str) -> _File:
            return _File(path)

    @staticmethod
    def io_error_quark() -> str:
        return _IO_DOMAIN
