"""Three-way merge checked against `git merge-file`, an independent implementation.

Meld's engine is the authority for what qmeld does, but where git and Meld
must agree (a merge git finds clean) they have to, and Meld may merge more
(it joins changes that merely touch) but must never call a conflict where git
does not.
"""
import random
import shutil
import subprocess

import pytest
from PySide6.QtCore import QCoreApplication, QEvent

from qmeld.filediff import FileDiffView
from qmeld.model import ComparisonModel

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def random_edit(lines, rng):
    lines = list(lines)
    for _ in range(rng.randint(0, 3)):
        op = rng.choice("ird")
        i = rng.randrange(0, len(lines) + 1)
        if op == "i":
            lines[i:i] = [f"new{rng.randint(0, 99)}" for _ in range(rng.randint(1, 2))]
        elif op == "r" and lines:
            lines[min(i, len(lines) - 1)] = f"chg{rng.randint(0, 99)}"
        elif op == "d" and lines:
            del lines[min(i, len(lines) - 1)]
    return lines


def cases(seed, count):
    rng = random.Random(seed)
    for _ in range(count):
        base = [f"l{i}" for i in range(rng.randint(3, 12))]
        yield random_edit(base, rng), base, random_edit(base, rng)


def as_text(lines):
    return "".join(x + "\n" for x in lines)


def git_merge(tmp_path, local, base, remote):
    paths = []
    for name, lines in (("local", local), ("base", base), ("remote", remote)):
        p = tmp_path / name
        p.write_bytes(as_text(lines).encode())
        paths.append(str(p))
    r = subprocess.run(["git", "merge-file", "-p", *paths], capture_output=True)
    return r.returncode, r.stdout.decode()


def test_clean_git_merges_are_reproduced_exactly(tmp_path):
    clean = 0
    for local, base, remote in cases(7, 250):
        code, expected = git_merge(tmp_path, local, base, remote)
        if code != 0:
            continue
        clean += 1
        m = ComparisonModel([as_text(local), as_text(base), as_text(remote)])
        assert not m.differ.conflicts, (local, base, remote)  # never stricter than git
        assert m.merge_all() == expected, (local, base, remote)
    assert clean > 100  # the generator really produced merges worth checking


def test_automerge_of_a_clean_merge_has_no_markers(tmp_path):
    for local, base, remote in cases(3, 150):
        code, expected = git_merge(tmp_path, local, base, remote)
        if code != 0:
            continue
        m = ComparisonModel([as_text(local), as_text(base), as_text(remote)], auto_merge=True)
        m.auto_merge_middle()
        assert not any(line.startswith("(??)") for line in m.lines[1])
        assert m.texts[1] == expected


def test_conflicts_are_only_flagged_where_git_agrees(tmp_path):
    seen = 0
    for local, base, remote in cases(5, 300):
        m = ComparisonModel([as_text(local), as_text(base), as_text(remote)])
        if not m.differ.conflicts:
            continue
        seen += 1
        code, _ = git_merge(tmp_path, local, base, remote)
        assert code != 0  # Meld never invents a conflict git does not see
    assert seen > 20


def apply_every_change_by_hand(view):
    """What a user does with the arrows: take each lone change from the side that made it.

    The changes are read once and applied bottom-up, so the line numbers of
    those still to do stay valid.
    """
    differ = view.model.differ
    plan = []
    for i in range(differ.diff_count()):
        if i in differ.conflicts:
            continue
        left, right = differ.get_chunk(i, 0, 1), differ.get_chunk(i, 2, 1)
        if left is not None:
            plan.append((0, left))
        elif right is not None:
            plan.append((2, right))
    for src, chunk in sorted(plan, key=lambda p: p[1].start_b, reverse=True):
        view.replace_chunk(src, 1, chunk)
    view.flush()


def test_clicking_through_every_change_gives_the_same_result_as_merge_all(qtbot, tmp_path):
    checked = 0
    for local, base, remote in cases(13, 120):
        code, expected = git_merge(tmp_path, local, base, remote)
        if code != 0:
            continue
        view = FileDiffView([as_text(local), as_text(base), as_text(remote)])
        try:
            apply_every_change_by_hand(view)
            assert view.editors[1].text() == expected, (local, base, remote)
        finally:
            # each view hooks the application's events: don't leave 100 of them behind
            view.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        checked += 1
    assert checked > 40


def test_each_arrow_is_one_undo_step(qtbot):
    view = FileDiffView(["a\nx\ny\nz\nc\n", "a\nb\nc\n", "a\nb\nc\n"])
    qtbot.addWidget(view)
    chunk = view.model.differ.get_chunk(0, 0, 1)
    ed = view.editors[1]
    view.replace_chunk(0, 1, chunk)
    assert ed.text() == "a\nx\ny\nz\nc\n"
    ed.undo()
    assert ed.text() == "a\nb\nc\n" and not ed.document().isUndoAvailable()
    ed.redo()
    assert ed.text() == "a\nx\ny\nz\nc\n"


def test_identical_files_merge_to_themselves(qtbot):
    view = FileDiffView(["a\nb\n", "a\nb\n", "a\nb\n"])
    qtbot.addWidget(view)
    assert view.model.differ.diff_count() == 0
    assert view.model.merge_all() == "a\nb\n"
    assert view.progress_text() == "No changes"


# -- what `git mergetool` sees: the exit status of cli.main ------------------


@pytest.fixture
def mergetool(qtbot, tmp_path, monkeypatch):
    """Run ``cli.main`` in-process; ``act(win, view)`` stands in for the user."""
    from PySide6.QtWidgets import QApplication, QMessageBox

    from qmeld import cli
    from qmeld.window import CompareWindow

    def run(local, base, remote, act, extra=()):
        paths = []
        for name, text in (("local", local), ("base", base), ("remote", remote)):
            p = tmp_path / name
            p.write_bytes(text.encode())
            paths.append(str(p))
        merged = tmp_path / "merged"
        merged.write_bytes(base.encode())
        holder = {}

        def fake_exec(app):
            win = next(
                w for w in QApplication.topLevelWidgets() if isinstance(w, CompareWindow) and w.isVisible()
            )
            view = win.views()[0]
            holder["view"] = view
            act(win, view)
            win.close()
            return 0

        monkeypatch.setattr(QApplication, "exec", fake_exec)
        monkeypatch.setattr(QMessageBox, "exec", lambda box: 0)
        monkeypatch.setattr(
            QMessageBox,
            "clickedButton",
            lambda box: next(b for b in box.buttons() if "Merged" in b.text()),
        )
        code = cli.main([*paths, "-o", str(merged), *extra])
        return code, merged, holder["view"]

    return run


CONFLICT = ("a\nL\nc\n", "a\nb\nc\n", "a\nR\nc\n")


def test_exit_1_when_nothing_was_saved(mergetool):
    code, merged, _ = mergetool(*CONFLICT, act=lambda win, view: None)
    assert code == 1
    assert merged.read_text() == "a\nb\nc\n"  # untouched


def test_exit_0_when_the_resolved_result_was_saved(mergetool):
    def resolve(win, view):
        view.editors[1].setPlainText("a\nL\nc\n")
        view.flush()
        assert view.save(1)

    code, merged, view = mergetool(*CONFLICT, act=resolve)
    assert code == 0
    assert merged.read_text() == "a\nL\nc\n"
    assert view.unresolved_count() == 0


def test_exit_1_when_the_unsaved_edit_is_discarded_and_nothing_was_saved(mergetool, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    def edit(win, view):
        view.editors[1].setPlainText("a\nL\nc\n")
        monkeypatch.setattr(QMessageBox, "exec", lambda box: QMessageBox.StandardButton.Discard)

    code, merged, _ = mergetool(*CONFLICT, act=edit)
    assert code == 1
    assert merged.read_text() == "a\nb\nc\n"


def test_save_as_elsewhere_does_not_satisfy_the_merge_tool(mergetool, tmp_path):
    def elsewhere(win, view):
        assert view.save(1, str(tmp_path / "copy"))

    code, merged, _ = mergetool(*CONFLICT, act=elsewhere)
    assert code == 1
    assert merged.read_text() == "a\nb\nc\n"


def test_unresolved_result_is_judged_by_what_was_saved(mergetool, monkeypatch):
    """Saved with the conflict open, then resolved in the editor but not saved,
    and the edit thrown away: the file on disk still has the conflict."""
    from PySide6.QtWidgets import QMessageBox

    asked = []

    def act(win, view):
        assert view.save(1)  # base text kept: conflict still open
        view.editors[1].setPlainText("a\nL\nc\n")
        view.flush()
        assert view.unresolved_count() == 0  # the editor looks settled
        monkeypatch.setattr(QMessageBox, "exec", lambda box: asked.append(box.text()) or QMessageBox.StandardButton.Discard)
        monkeypatch.setattr(
            QMessageBox, "clickedButton", lambda box: next(b for b in box.buttons() if "Leave" in b.text())
        )

    code, merged, view = mergetool(*CONFLICT, act=act)
    assert merged.read_text() == "a\nb\nc\n"
    assert view.saved_unresolved == 1
    assert any("unresolved" in t for t in asked)
    assert code == 1


def test_auto_merge_writes_markers_and_is_not_clean(mergetool):
    def save(win, view):
        assert view.unresolved_count() >= 1
        assert view.save(1)

    code, merged, view = mergetool(*CONFLICT, act=save, extra=("--auto-merge",))
    assert "(??)" in merged.read_text()
    assert view.saved_unresolved >= 1
    assert code == 0  # "Mark as Merged" was chosen in the prompt


def test_failed_save_leaves_exit_status_1(mergetool, monkeypatch):
    from qmeld.filediff import FileDiffView

    errors = []
    monkeypatch.setattr(FileDiffView, "report_error", lambda self, title, text: errors.append(title))

    def failing(win, view):
        def boom(*a, **k):
            raise PermissionError(13, "Permission denied")

        monkeypatch.setattr("qmeld.filediff.save_file", boom)
        assert view.save(1) is False

    code, merged, _ = mergetool(*CONFLICT, act=failing)
    assert errors == ["Cannot save"]
    assert code == 1


def test_unreadable_input_exits_2_in_process(tmp_path, capsys):
    from qmeld import cli

    ok = tmp_path / "ok"
    ok.write_text("x\n")
    assert cli.main([str(ok), str(tmp_path / "missing"), str(ok)]) == 2
    assert "cannot read" in capsys.readouterr().err
