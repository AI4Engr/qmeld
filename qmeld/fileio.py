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
    #: The encoding was a guess (not a byte order mark, UTF-8 or the system's own).
    guessed: bool = False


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


def _is_cjk(c: str) -> bool:
    o = ord(c)
    return 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF


def _is_kana(c: str) -> bool:
    return 0x3040 <= ord(c) <= 0x30FF


def _is_hangul(c: str) -> bool:
    return 0xAC00 <= ord(c) <= 0xD7AF


def _punctuation(c: str) -> bool:
    o = ord(c)
    return 0x3000 <= o <= 0x303F or 0xFF00 <= o <= 0xFFEF or 0x2010 <= o <= 0x2046


def _encodes_as(c: str, codec: str, lead: tuple[int, int]) -> bool:
    try:
        b = c.encode(codec)
    except UnicodeEncodeError:
        return False
    return len(b) == 2 and lead[0] <= b[0] <= lead[1]


# Letters that only Traditional Chinese uses, and their Simplified forms: whichever
# set a text has more of says whether it is Big5 or GB.
_TRADITIONAL = set("們這說為時個會對過發國學經開動長見現實從門馬車書電東網讓還沒應後點關與華進體間業")
_SIMPLIFIED = set("们这说为时个会对过发国学经开动长见现实从门马车书电东网让还没应后点关与华进体间业")


_CODEC_FAMILY = {
    "gb18030": "gb18030", "gbk": "gb18030", "cp936": "gb18030", "gb2312": "gb18030",
    "big5": "big5", "cp950": "big5", "big5hkscs": "big5",
    "shift_jis": "shift_jis", "cp932": "shift_jis", "shift_jis_2004": "shift_jis",
    "cp949": "cp949", "euc_kr": "cp949",
}


def _plausible(name: str, text: str, share: float = 0.97) -> bool:
    """Whether ``text`` looks like real writing in the language ``name`` is made
    for. Western text in Windows-1252 also decodes as GBK or Big5 when an accented
    letter is followed by an ordinary one, so a decoding alone proves nothing."""
    family = _CODEC_FAMILY.get(codecs.lookup(name).name.replace("-", "_"), _CODEC_FAMILY.get(name))
    if family is None:
        return True  # not an East Asian multibyte encoding: nothing to check
    high = [c for c in text if ord(c) > 127]
    n = len(high)
    if n < 2:
        return False
    if family == "gb18030":
        return sum(_encodes_as(c, "gb2312", (0xA1, 0xF7)) or _punctuation(c) for c in high) >= share * n
    if family == "big5":
        return n >= 4 and sum(_encodes_as(c, "big5", (0xA4, 0xC6)) or _punctuation(c) for c in high) >= share * n
    if family == "shift_jis":
        return any(_is_kana(c) for c in high) and sum(
            _is_kana(c) or _is_cjk(c) or _punctuation(c) for c in high
        ) >= min(0.9, share) * n
    # Korean: the 2,350 syllables of KS X 1001 (EUC-KR); the rarer ones of cp949's
    # extension are what Western accented letters turn into
    return sum(_encodes_as(c, "euc_kr", (0xB0, 0xC8)) or _punctuation(c) for c in high) >= share * n


def _guess(data: bytes) -> tuple[str, str] | None:
    """Best guess at a legacy East Asian encoding of ``data``, or None.

    Only bytes that decode strictly, encode back to exactly the same bytes and
    read as plausible writing count (see ``_plausible``). It stays a guess, and
    the status strip says so; the user can pick another encoding.
    """
    found: dict[str, str] = {}
    for name in ("shift_jis", "cp949", "gb18030", "big5"):
        try:
            text = data.decode(name)
        except UnicodeDecodeError:
            continue
        if text.encode(name) == data and _plausible(name, text):
            found[name] = text
    if "gb18030" in found and "big5" in found:
        trad = sum(c in _TRADITIONAL for c in found["big5"])
        simp = sum(c in _SIMPLIFIED for c in found["gb18030"])
        del found["gb18030" if trad > simp else "big5"]
    for name in ("shift_jis", "cp949", "gb18030", "big5"):  # kana and Hangul are the surest signs
        if name in found:
            return name, found[name]
    return None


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
            if text.encode(name) == data and _plausible(name, text, share=0.6):
                encoding = name
                break
    guessed = False
    if encoding is None:
        guess = _guess(data)
        if guess is not None:
            (encoding, text), guessed = guess, True
    if encoding is None:
        encoding, text = "latin-1", data.decode("latin-1")
    eol = _detect_eol(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text, FileInfo(encoding, eol, guessed=guessed)


def decode_as(data: bytes, encoding: str) -> tuple[str, FileInfo]:
    """``data`` read as ``encoding`` (the user's choice). Raises UnicodeDecodeError
    or LookupError when it does not fit."""
    text = data.decode(encoding)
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


def disk_mtime(path: str) -> int | None:
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


def save_file(path: str, text: str, info: FileInfo) -> None:
    data = encode(text, info)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)  # a file new to this side of a folder compare
    with open(path, "wb") as f:
        f.write(data)
    info.mtime_ns = os.stat(path).st_mtime_ns


def load_for_compare(path: str | None) -> tuple[str, FileInfo | None]:
    """Text and format of a side of a comparison; a missing file is empty."""
    if path is None or not os.path.exists(path):
        return "", None
    return load_file(path)
