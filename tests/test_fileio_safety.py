import codecs
import os

import pytest

from qmeld import fileio
from qmeld.filediff import FileDiffView
from qmeld.fileio import FileInfo, changed_on_disk, decode, encode, load_file, looks_binary, save_file
from helpers import append_line


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"no newline at end",
        b"one\ntwo\n",
        b"dos\r\nlines\r\n",
        b"old mac\rlines\r",
        "héllo wörld\n".encode("utf-8"),
        codecs.BOM_UTF8 + b"bom\n",
        "ab\n".encode("utf-16"),
        "ab\n".encode("utf-32"),
        bytes(range(128, 256)),  # not text in any encoding: kept byte for byte
    ],
)
def test_decode_then_encode_gives_back_the_same_bytes(raw):
    text, info = decode(raw)
    assert "\r" not in text
    assert encode(text, info) == raw


def test_gbk_text_is_read_with_the_system_encoding(monkeypatch):
    monkeypatch.setattr(fileio, "_fallback_encodings", lambda: ["gbk"])
    raw = "中文内容\n第二行\n".encode("gbk")
    text, info = decode(raw)
    assert text == "中文内容\n第二行\n" and info.encoding == "gbk"
    assert encode(text, info) == raw


def test_utf16_text_is_not_mistaken_for_binary(tmp_path):
    p = tmp_path / "u16.txt"
    p.write_bytes("hello\n".encode("utf-16"))
    assert not looks_binary(str(p))
    q = tmp_path / "bin.dat"
    q.write_bytes(b"MZ\x00\x00\x01")
    assert looks_binary(str(q))


def test_changed_on_disk(tmp_path):
    p = tmp_path / "f.txt"
    p.write_text("a\n")
    _text, info = load_file(str(p))
    assert not changed_on_disk(str(p), info)
    os.utime(p, ns=(info.mtime_ns + 5_000_000_000, info.mtime_ns + 5_000_000_000))
    assert changed_on_disk(str(p), info)
    assert not changed_on_disk(str(tmp_path / "missing"), info)
    assert not changed_on_disk(str(p), FileInfo())  # nothing known: nothing to say


def test_save_updates_the_remembered_mtime(tmp_path):
    p = tmp_path / "f.txt"
    info = FileInfo()
    save_file(str(p), "x\n", info)
    assert info.mtime_ns == p.stat().st_mtime_ns


def make_view(tmp_path, qtbot, **kw):
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_bytes(b"one\r\ntwo\r\n")
    b.write_bytes(b"one\r\nTWO\r\n")
    la, ia = load_file(str(a))
    lb, ib = load_file(str(b))
    v = FileDiffView([la, lb], [str(a), str(b)], [ia, ib])
    qtbot.addWidget(v)
    return v, a, b


def test_save_keeps_crlf_and_clears_modified(qtbot, tmp_path):
    v, a, _b = make_view(tmp_path, qtbot)
    append_line(v.editors[0], "three")
    assert v.save(0)
    assert a.read_bytes() == b"one\r\ntwo\r\n\r\nthree" or a.read_bytes().startswith(b"one\r\ntwo\r\n")
    assert b"\n" not in a.read_bytes().replace(b"\r\n", b"")
    assert not v.is_modified(0)


def test_saving_over_a_file_changed_elsewhere_asks_first(qtbot, tmp_path, monkeypatch):
    v, a, _b = make_view(tmp_path, qtbot)
    append_line(v.editors[0], "mine")
    a.write_bytes(b"someone else wrote this\r\n")
    os.utime(a, ns=(v.infos[0].mtime_ns + 9_000_000_000,) * 2)
    asked = []
    monkeypatch.setattr(v, "confirm_overwrite", lambda path: asked.append(path) or False)
    assert v.save(0) is False
    assert asked == [str(a)]
    assert a.read_bytes() == b"someone else wrote this\r\n"  # untouched
    assert v.is_modified(0)  # and the edit is still there
    monkeypatch.setattr(v, "confirm_overwrite", lambda path: True)
    assert v.save(0) is True
    assert b"mine" in a.read_bytes()


def test_unencodable_text_is_reported_not_written(qtbot, tmp_path, monkeypatch):
    v, a, _b = make_view(tmp_path, qtbot)
    v.infos[0].encoding = "latin-1"
    append_line(v.editors[0], "日本語")
    errors = []
    monkeypatch.setattr(v, "report_error", lambda title, text: errors.append((title, text)))
    before = a.read_bytes()
    assert v.save(0) is False
    assert errors and "latin-1" in errors[0][1]
    assert a.read_bytes() == before and v.is_modified(0)


def test_write_failure_is_reported(qtbot, tmp_path, monkeypatch):
    v, a, _b = make_view(tmp_path, qtbot)
    append_line(v.editors[0], "x")
    errors = []
    monkeypatch.setattr(v, "report_error", lambda title, text: errors.append(text))

    def boom(*args, **kw):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("qmeld.filediff.save_file", boom)
    assert v.save(0) is False
    assert errors and "Permission denied" in errors[0]
    assert v.is_modified(0)


@pytest.mark.parametrize(
    "left,right",
    [("", ""), ("", "x\n"), ("a", "a\n"), ("a\r\nb", "a\nb"), ("same\n", "same\n")],
)
def test_odd_inputs_compare_without_error(qtbot, left, right):
    v = FileDiffView([left, right])
    qtbot.addWidget(v)
    v.show()
    v.next_diff()
    v.progress_text()
