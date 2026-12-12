"""Loading and saving text files while remembering encoding and newlines.

In memory text always uses LF. The original newline style and encoding are
kept so that saving writes the file back the way it was found.
"""
from __future__ import annotations

import codecs
import os
from dataclasses import dataclass


@dataclass
class FileInfo:
    encoding: str = "utf-8"
    eol: str = "\n"


def _detect_eol(text: str) -> str:
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    if crlf and crlf >= lf and crlf >= cr:
        return "\r\n"
    if cr > lf:
        return "\r"
    return "\n"


def decode(data: bytes) -> tuple[str, FileInfo]:
    if data.startswith(codecs.BOM_UTF8):
        encoding, text = "utf-8-sig", data.decode("utf-8-sig")
    else:
        try:
            encoding, text = "utf-8", data.decode("utf-8")
        except UnicodeDecodeError:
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
        return decode(f.read())


def looks_binary(path: str) -> bool:
    """Whether the start of the file has a NUL byte (like Meld's check)."""
    try:
        with open(path, "rb") as f:
            return b"\x00" in f.read(8000)
    except OSError:
        return False


def save_file(path: str, text: str, info: FileInfo) -> None:
    data = encode(text, info)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)  # a file new to this side of a folder compare
    with open(path, "wb") as f:
        f.write(data)
