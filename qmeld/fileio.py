"""Loading and saving text files while remembering encoding and newlines.

In memory text always uses LF. The original newline style and encoding are
kept so that saving writes the file back the way it was found.
"""
from __future__ import annotations

import codecs
import locale
import os
from dataclasses import dataclass


@dataclass
class FileInfo:
    encoding: str = "utf-8"
    eol: str = "\n"
    #: Modification time (ns) of the file when it was read or last written,
    #: to notice that something else changed it meanwhile. None: unknown.
    mtime_ns: int | None = None


#: Byte order marks, longest first (UTF-32 LE starts like UTF-16 LE).
BOMS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def _detect_eol(text: str) -> str:
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    if crlf and crlf >= lf and crlf >= cr:
        return "\r\n"
    if cr > lf:
        return "\r"
    return "\n"


def _fallback_encodings() -> list[str]:
    """Encodings to try for text that is not UTF-8: the system's own (GBK on
    a Chinese Windows, for instance); after those only latin-1 is left."""
    try:
        name = locale.getpreferredencoding(False)
        canonical = codecs.lookup(name).name
    except (locale.Error, ValueError, LookupError):
        return []
    return [] if canonical in ("utf-8", "ascii") else [name]


def decode(data: bytes) -> tuple[str, FileInfo]:
    """Text and how to write it back. Only an encoding that reproduces the
    original bytes exactly is chosen, so saving never alters an untouched file."""
    encoding = text = None
    for bom, name in BOMS:
        if data.startswith(bom):
            try:
                text = data.decode(name)
                encoding = name
            except UnicodeDecodeError:
                pass
            break
    if encoding is None:
        for name in ("utf-8", *_fallback_encodings()):
            try:
                text = data.decode(name)
            except (UnicodeDecodeError, LookupError):
                continue
            if text.encode(name) == data:
                encoding = name
                break
    if encoding is None:
        encoding, text = "latin-1", data.decode("latin-1")
    eol = _detect_eol(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text, FileInfo(encoding, eol)


def encode(text: str, info: FileInfo) -> bytes:
    if info.eol != "\n":
        text = text.replace("\n", info.eol)
    return text.encode(info.encoding)


def load_file(path: str) -> tuple[str, FileInfo]:
    with open(path, "rb") as f:
        data = f.read()
        mtime = os.fstat(f.fileno()).st_mtime_ns
    text, info = decode(data)
    info.mtime_ns = mtime
    return text, info


def looks_binary(path: str) -> bool:
    """Whether the start of the file has a NUL byte (like Meld's check).

    UTF-16 and UTF-32 text is full of NUL bytes; a byte order mark says it is text.
    """
    try:
        with open(path, "rb") as f:
            head = f.read(8000)
    except OSError:
        return False
    if any(head.startswith(bom) for bom, name in BOMS if name != "utf-8-sig"):
        return False
    return b"\x00" in head


def changed_on_disk(path: str, info: FileInfo) -> bool:
    """Whether ``path`` was modified since ``info`` was taken."""
    if info.mtime_ns is None:
        return False
    try:
        return os.stat(path).st_mtime_ns != info.mtime_ns
    except FileNotFoundError:
        return False  # saving simply creates it again
    except OSError:
        return True


def save_file(path: str, text: str, info: FileInfo) -> None:
    data = encode(text, info)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)  # a file new to this side of a folder compare
    with open(path, "wb") as f:
        f.write(data)
    info.mtime_ns = os.stat(path).st_mtime_ns
