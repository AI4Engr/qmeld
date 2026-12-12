"""HTML reports: file and folder comparisons, and the --html command line."""
import random
import re
from html.parser import HTMLParser

import pytest

from qmeld import cli, report
from qmeld.model import CompareOptions


class Cells(HTMLParser):
    """Per column pane, the texts of the line cells (class not n/gap)."""

    def __init__(self):
        super().__init__()
        self.stack = []
        self.rows = []
        self.row = None
        self.cell = None
        self.errors = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.stack.append(tag)
        if tag == "tr":
            self.row = []
        elif tag == "td" and self.row is not None:
            self.cell = {"class": a.get("class", ""), "text": ""}
        if tag in ("script", "link", "img", "iframe"):
            self.errors.append(tag)

    def handle_endtag(self, tag):
        if self.stack and self.stack[-1] == tag:
            self.stack.pop()
        if tag == "td" and self.cell is not None:
            self.row.append(self.cell)
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell["text"] += data


def columns(html, panes):
    """For each pane the list of its lines in the report (gaps left out)."""
    p = Cells()
    p.feed(html)
    assert not p.errors
    out = [[] for _ in range(panes)]
    for row in p.rows:
        if len(row) != 2 * panes:
            continue
        for k in range(panes):
            number, text = row[2 * k], row[2 * k + 1]
            if "gap" not in number["class"]:
                out[k].append(text["text"])
    return out


def lines(text):
    """What a column should show: the lines, without the empty one after a final newline."""
    return text.split("\n")[:-1] if text.endswith("\n") else text.split("\n")


def same(column, expected):
    """Equal, ignoring an empty last entry (an empty file has no line to show)."""
    strip = lambda xs: xs[:-1] if xs and xs[-1] == "" else xs
    return strip(column) == strip(expected)


def test_two_way_report_has_every_line_of_both_files_in_order():
    a, b = "one\ntwo\nthree\nfour\n", "one\n2\nthree\nfour\nfive\n"
    html = report.file_report([a, b], ["a.txt", "b.txt"])
    left, right = columns(html, 2)
    assert same(left, lines(a)) and same(right, lines(b))
    assert "2 changes" in html


def test_identical_files():
    html = report.file_report(["x\ny\n", "x\ny\n"], ["a", "b"])
    assert "Identical" in html and 'class="insert"' not in html and 'class="replace"' not in html


def test_change_kinds_are_coloured():
    html = report.file_report(["a\nold\nc\n", "a\nnew\nc\nd\n"], ["a", "b"])
    assert 'class="replace"' in html and 'class="insert"' in html


def test_character_differences_are_marked():
    html = report.file_report(["the brown fox\n", "the red fox\n"], ["a", "b"])
    assert "<mark>brown</mark>" in html and "<mark>red</mark>" in html


def test_three_way_has_the_conflict_colour_and_a_summary():
    html = report.file_report(["a\nL\nc\n", "a\nb\nc\n", "a\nR\nc\n"], ["l", "m", "r"], roles=["Local", "Result", "Remote"])
    assert 'class="conflict"' in html
    assert "1 conflict" in html and "Local: l" in html and "Remote: r" in html


def test_random_three_way_reports_keep_every_line_once_in_order():
    rng = random.Random(11)
    for _ in range(150):
        base = [f"l{i}" for i in range(rng.randint(2, 10))]

        def edit(lines_):
            out = list(lines_)
            for _ in range(rng.randint(0, 3)):
                i = rng.randrange(len(out) + 1)
                op = rng.choice("ird")
                if op == "i":
                    out[i:i] = [f"n{rng.randint(0, 9)}" for _ in range(rng.randint(1, 3))]
                elif out and op == "r":
                    out[min(i, len(out) - 1)] = f"c{rng.randint(0, 9)}"
                elif out:
                    del out[min(i, len(out) - 1)]
            return out

        texts = ["".join(x + "\n" for x in edit(base)), "".join(x + "\n" for x in base), "".join(x + "\n" for x in edit(base))]
        html = report.file_report(texts, ["l", "m", "r"])
        cols = columns(html, 3)
        for k in range(3):
            assert same(cols[k], lines(texts[k])), (texts, k)


def test_random_two_way_reports_keep_every_line_once_in_order():
    rng = random.Random(5)
    for _ in range(100):
        a = [f"x{rng.randint(0, 6)}" for _ in range(rng.randint(0, 9))]
        b = [f"x{rng.randint(0, 6)}" for _ in range(rng.randint(0, 9))]
        texts = ["".join(x + "\n" for x in a), "".join(x + "\n" for x in b)]
        cols = columns(report.file_report(texts, ["a", "b"]), 2)
        assert same(cols[0], lines(texts[0])) and same(cols[1], lines(texts[1])), texts


def test_only_differences_keeps_context_and_counts_what_it_leaves_out():
    text = "".join(f"line{i}\n" for i in range(100))
    changed = text.replace("line50\n", "CHANGED\n")
    html = report.file_report([text, changed], ["a", "b"], only_differences=True, context=3)
    left, right = columns(html, 2)
    assert "line50" in left and "CHANGED" in right
    assert "line47" in left and "line46" not in left and "line53" in left and "line54" not in left
    assert "identical lines" in html
    assert len(html) < 6000


def test_only_differences_of_identical_files_is_small():
    text = "".join(f"line{i}\n" for i in range(500))
    html = report.file_report([text, text], ["a", "b"], only_differences=True)
    assert "line250" not in html and "Identical" in html


def test_everything_in_the_page_is_escaped():
    nasty = '<script>alert(1)</script> & "q" \' <b>'
    html = report.file_report([nasty + "\n", "plain\n"], ['<img src=x onerror=1>.txt', 'b&c.txt'])
    assert "<script" not in html and "<img" not in html and "<b>" not in html
    assert "&lt;script&gt;" in html and "b&amp;c.txt" in html
    p = Cells()
    p.feed(html)
    assert not p.errors


def test_non_ascii_and_tabs_survive():
    html = report.file_report(["中文\t𝄞\n", "中文\t𝄞!\n"], ["a", "b"])
    assert "中文\t𝄞" in html and 'charset="utf-8"' in html


def test_page_has_no_external_resources():
    html = report.file_report(["a\n", "b\n"], ["a", "b"])
    assert "http://" not in html and "https://" not in html and "<script" not in html and "src=" not in html


def test_ignore_options_are_named():
    html = report.file_report(["a \n", "a\n"], ["a", "b"], options=CompareOptions(space="trailing"))
    assert "ignoring trailing space" in html and "Identical" in html


# -- folders ---------------------------------------------------------------------


def make_folders(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        (d / "sub").mkdir(parents=True)
    (a / "same.txt").write_text("x\n")
    (b / "same.txt").write_text("x\n")
    (a / "mod.txt").write_text("one\n")
    (b / "mod.txt").write_text("two two\n")
    (a / "left & 'only'.txt").write_text("l\n")
    (b / "sub" / "right.txt").write_text("r\n")
    return str(a), str(b)


def scan(roots):
    from qmeld.dirtree import DirComparison

    cmp = DirComparison(roots)
    for _ in cmp.scan():
        pass
    return cmp


def test_folder_report_lists_rows_with_status(tmp_path):
    html = report.folder_report(scan(make_folders(tmp_path)))
    assert "mod.txt" in html and "Modified" in html
    assert "Only in left" in html and "Only in right" in html
    assert "Identical" in html and "same.txt" in html
    assert "1 modified" in html and "in one folder only" in html
    assert "left &amp; &#x27;only&#x27;.txt" in html


def test_folder_report_only_differences(tmp_path):
    html = report.folder_report(scan(make_folders(tmp_path)), only_differences=True)
    assert "same.txt" not in html and "mod.txt" in html


def test_folder_report_mentions_the_filters_in_force(tmp_path):
    html = report.folder_report(scan(make_folders(tmp_path)))
    assert "filters on:" in html and "Backups" in html


# -- command line ------------------------------------------------------------------


def test_cli_writes_a_file_report_without_a_window(tmp_path, capsys):
    a, b, out = tmp_path / "a.txt", tmp_path / "b.txt", tmp_path / "r.html"
    a.write_text("x\ny\n")
    b.write_text("x\nz\n")
    assert cli.main([str(a), str(b), "--html", str(out)]) == 0
    html = out.read_text(encoding="utf-8")
    assert "1 change" in html and "a.txt" in html


def test_cli_folder_report_and_only_differences(tmp_path):
    a, b = make_folders(tmp_path)
    out = tmp_path / "r.html"
    assert cli.main([a, b, "--html", str(out), "--html-only-differences"]) == 0
    html = out.read_text(encoding="utf-8")
    assert "mod.txt" in html and "same.txt" not in html


def test_cli_honours_ignore_options(tmp_path):
    a, b, out = tmp_path / "a", tmp_path / "b", tmp_path / "r.html"
    a.write_text("Hello\n")
    b.write_text("hello\n")
    assert cli.main([str(a), str(b), "--html", str(out), "-i"]) == 0
    assert "Identical" in out.read_text(encoding="utf-8")


def test_cli_unreadable_input_and_bad_output_exit_2(tmp_path, capsys):
    ok = tmp_path / "ok"
    ok.write_text("x\n")
    assert cli.main([str(ok), str(tmp_path / "missing"), "--html", str(tmp_path / "r.html")]) == 2
    assert cli.main([str(ok), str(ok), "--html", str(tmp_path / "no" / "dir" / "r.html")]) == 2


@pytest.mark.parametrize(
    "argv",
    [["--html", "x.html"], ["a", "--html", "x.html"], ["a", "b", "c", "--html", "x", "--auto-merge"],
     ["a", "b", "--html-only-differences"]],
)
def test_cli_rejects_wrong_combinations(argv):
    with pytest.raises(SystemExit) as e:
        cli.parse_args(argv)
    assert e.value.code == 2


# -- the window ---------------------------------------------------------------------


def test_export_from_the_window(qtbot, tmp_path):
    from qmeld.filediff import FileDiffView
    from qmeld.window import CompareWindow

    view = FileDiffView(["a\nb\n", "a\nc\n"], paths=["left.txt", "right.txt"])
    win = CompareWindow(view)
    qtbot.addWidget(win)
    win.show()
    out = tmp_path / "out.html"
    assert win.export_html(str(out), only_differences=False)
    html = out.read_text(encoding="utf-8")
    assert "left.txt" in html and "1 change" in html
    assert win.export_html_action in win.file_menu.actions()


def test_export_includes_unsaved_edits(qtbot, tmp_path):
    from PySide6.QtGui import QTextCursor

    from qmeld.filediff import FileDiffView

    view = FileDiffView(["a\nb\n", "a\nb\n"])
    qtbot.addWidget(view)
    cur = QTextCursor(view.editors[1].document())
    cur.movePosition(QTextCursor.MoveOperation.End)
    cur.insertText("added\n")
    assert "added" in view.report_html()


def test_export_failure_is_reported(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from qmeld.filediff import FileDiffView
    from qmeld.window import CompareWindow

    shown = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a: shown.append(a[1]))
    win = CompareWindow(FileDiffView(["a\n", "b\n"]))
    qtbot.addWidget(win)
    assert not win.export_html(str(tmp_path / "no" / "such" / "x.html"), only_differences=False)
    assert shown == ["Cannot export"]


def test_export_of_a_folder_view(qtbot, tmp_path):
    from qmeld.dirview import DirView
    from qmeld.window import CompareWindow

    a, b = make_folders(tmp_path)
    view = DirView([a, b])
    win = CompareWindow(view)
    qtbot.addWidget(win)
    view.scan_now()
    out = tmp_path / "f.html"
    assert win.export_html(str(out), only_differences=True)
    assert "mod.txt" in out.read_text(encoding="utf-8")
