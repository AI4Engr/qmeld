"""Guessing a legacy encoding, switching it from the status strip, line endings."""
import pytest
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QMessageBox

from qmeld import fileio
from qmeld.filediff import FileDiffView
from qmeld.fileio import FileInfo, decode, decode_as, encode


@pytest.fixture
def western(monkeypatch):
    """A machine whose own encoding says nothing about East Asian text."""
    monkeypatch.setattr(fileio, "_fallback_encodings", lambda: [])


SAMPLES = {
    "gb18030": "中文内容测试，这是一个文件。\n第二行也是中文。\n",
    "big5": "這是一個測試檔案，繁體中文內容。\n我們會說這個。\n",
    "shift_jis": "これは日本語のテストです。\nカタカナもあります。\n",
    "cp949": "안녕하세요 한국어 파일입니다\n두번째 줄입니다\n",
}


@pytest.mark.parametrize("codec", SAMPLES)
def test_east_asian_files_are_guessed_without_a_matching_system_encoding(western, codec):
    raw = SAMPLES[codec].encode(codec)
    text, info = decode(raw)
    assert text == SAMPLES[codec]
    assert info.encoding == codec and info.guessed
    assert encode(text, info) == raw  # saving gives back the same bytes


@pytest.mark.parametrize(
    "text",
    [
        "Zürich über Äpfel und Öl, schön\n",
        "Ärger Äpfel Änderung\n",
        "été français résumé café naïve\n",
        "Año nuevo, niño, mañana, señor\n",
    ],
)
def test_western_text_is_never_taken_for_chinese_japanese_or_korean(western, text):
    raw = text.encode("cp1252")
    out, info = decode(raw)
    assert info.encoding == "latin-1" and not info.guessed
    assert encode(out, info) == raw


def test_western_text_is_not_taken_for_the_chinese_system_encoding_either(monkeypatch):
    monkeypatch.setattr(fileio, "_fallback_encodings", lambda: ["cp936"])
    raw = "Zürich über Äpfel und Öl, schön\n".encode("cp1252")
    assert decode(raw)[1].encoding == "latin-1"


def test_the_system_encoding_still_wins_for_chinese_text(monkeypatch):
    monkeypatch.setattr(fileio, "_fallback_encodings", lambda: ["cp936"])
    raw = SAMPLES["gb18030"].encode("gbk")
    text, info = decode(raw)
    assert text == SAMPLES["gb18030"] and info.encoding == "cp936" and not info.guessed


def test_utf8_bom_and_utf16_are_never_guesses(western):
    for raw in ("中文 ü\n".encode("utf-8"), "ab\n".encode("utf-16"), b"\xef\xbb\xbfhi\n"):
        assert not decode(raw)[1].guessed


def test_decode_as_reads_with_the_chosen_encoding_or_fails():
    raw = SAMPLES["big5"].encode("big5")
    text, info = decode_as(raw, "big5")
    assert text == SAMPLES["big5"] and info.encoding == "big5" and not info.guessed
    with pytest.raises(UnicodeDecodeError):
        decode_as(raw, "utf-8")
    with pytest.raises(LookupError):
        decode_as(raw, "no-such-codec")


# -- the status strip ------------------------------------------------------------


def open_view(qtbot, tmp_path, raw_left, raw_right, three=False):
    from qmeld.fileio import load_file

    paths = []
    for name, raw in (("a.txt", raw_left), ("b.txt", raw_right)):
        p = tmp_path / name
        p.write_bytes(raw)
        paths.append(str(p))
    loaded = [load_file(p) for p in paths]
    v = FileDiffView([t for t, _ in loaded], paths=paths, infos=[i for _, i in loaded])
    qtbot.addWidget(v)
    return v, paths


def test_a_wrong_guess_is_shown_as_such_and_can_be_corrected(qtbot, tmp_path, western):
    raw = SAMPLES["big5"].encode("big5")
    v, paths = open_view(qtbot, tmp_path, raw, raw)
    status = v.statuses[0]
    assert "(guessed)" in status.encoding.text() and "guess" in status.encoding.toolTip()
    assert v.reload_with_encoding(0, "gb18030")  # the user knows better
    assert v.editors[0].text() != SAMPLES["big5"]
    assert "(guessed)" not in status.encoding.text() and "GB18030" in status.encoding.text()
    assert not v.is_modified(0) and not v.editors[0].document().isUndoAvailable()
    assert v.reload_with_encoding(0, "big5")
    assert v.editors[0].text() == SAMPLES["big5"]


def test_reading_as_an_encoding_that_does_not_fit_changes_nothing(qtbot, tmp_path, western, monkeypatch):
    errors = []
    monkeypatch.setattr(FileDiffView, "report_error", lambda self, t, m: errors.append(m))
    raw = SAMPLES["big5"].encode("big5")
    v, _ = open_view(qtbot, tmp_path, raw, raw)
    before = v.editors[0].text()
    assert not v.reload_with_encoding(0, "utf-8")
    assert v.editors[0].text() == before and errors and "UTF-8" in errors[0]


def test_reload_asks_before_throwing_away_edits(qtbot, tmp_path, western, monkeypatch):
    v, _ = open_view(qtbot, tmp_path, b"abc\n", b"abc\n")
    v.editors[0].moveCursor(QTextCursor.MoveOperation.End)
    v.editors[0].textCursor().insertText("typed\n")
    assert v.is_modified(0)
    monkeypatch.setattr(FileDiffView, "confirm_discard_edits", lambda self, pane: False)
    assert not v.reload_with_encoding(0, "utf-8")
    assert v.editors[0].text() == "abc\ntyped\n"
    monkeypatch.setattr(FileDiffView, "confirm_discard_edits", lambda self, pane: True)
    assert v.reload_with_encoding(0, "utf-8")
    assert v.editors[0].text() == "abc\n"


def test_saving_with_another_encoding_converts_the_file(qtbot, tmp_path):
    v, paths = open_view(qtbot, tmp_path, "中文\n".encode("utf-8"), b"x\n")
    assert v.set_save_encoding(0, "gb18030")
    assert v.is_modified(0)
    assert v.save(0)
    assert open(paths[0], "rb").read() == "中文\n".encode("gb18030")


def test_an_encoding_that_cannot_store_the_text_is_refused(qtbot, tmp_path, monkeypatch):
    errors = []
    monkeypatch.setattr(FileDiffView, "report_error", lambda self, t, m: errors.append(m))
    v, _ = open_view(qtbot, tmp_path, "中文\n".encode("utf-8"), b"x\n")
    assert not v.set_save_encoding(0, "latin-1")
    assert errors and "中" in errors[0]
    assert v.infos[0].encoding == "utf-8" and not v.is_modified(0)


def test_changing_line_endings_is_written_on_save(qtbot, tmp_path):
    v, paths = open_view(qtbot, tmp_path, b"a\nb\n", b"a\nb\n")
    v.set_eol(0, "\r\n")
    assert v.is_modified(0)
    v.save(0)
    assert open(paths[0], "rb").read() == b"a\r\nb\r\n"


def test_files_that_differ_only_in_line_endings_say_so(qtbot, tmp_path):
    v, paths = open_view(qtbot, tmp_path, b"a\r\nb\r\n", b"a\nb\n")
    assert v.model.differ.diff_count() == 0
    assert "No changes" in v.progress_text() and "line endings differ" in v.progress_text()
    v.set_eol(0, "\n")
    assert "line endings" not in v.progress_text()


def test_menu_lists_reload_save_and_line_endings(qtbot, tmp_path):
    v, _ = open_view(qtbot, tmp_path, b"a\n", b"a\n")
    status = v.statuses[0]
    status._fill_encoding_menu()
    titles = [a.text().replace("&", "") for a in status.encoding_menu.actions()]
    assert titles == ["Reload with Encoding", "Save with Encoding", "Line Endings"]
    reload_menu = status.encoding_menu.actions()[0].menu()
    assert reload_menu.isEnabled()
    checked = [a.text() for a in reload_menu.actions() if a.isChecked()]
    assert checked == ["Unicode (UTF-8)"]
    unnamed = FileDiffView(["a\n", "a\n"])
    qtbot.addWidget(unnamed)
    unnamed.statuses[0]._fill_encoding_menu()
    assert not unnamed.statuses[0].encoding_menu.actions()[0].menu().isEnabled()  # nothing to read again


def test_reloading_a_pane_of_a_merge_keeps_the_conflict_bookkeeping(qtbot, tmp_path, western):
    paths = []
    for name, text in (("l", "a\nL\nc\n"), ("b", "a\nb\nc\n"), ("r", "a\nR\nc\n")):
        p = tmp_path / name
        p.write_bytes(text.encode())
        paths.append(str(p))
    from qmeld.fileio import load_file

    loaded = [load_file(p) for p in paths]
    v = FileDiffView([t for t, _ in loaded], paths=paths, infos=[i for _, i in loaded])
    qtbot.addWidget(v)
    assert v.unresolved_count() == 1
    assert v.reload_with_encoding(0, "utf-8")
    assert v.unresolved_count() == 1 and v.model.differ.diff_count() == 1
