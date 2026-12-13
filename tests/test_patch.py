"""Reading and applying unified diffs."""
import difflib
import random

import pytest

from qmeld import patch

GIT = """diff --git a/src/a.txt b/src/a.txt
index 1111111..2222222 100644
--- a/src/a.txt
+++ b/src/a.txt
@@ -1,4 +1,4 @@ def f():
 one
-two
+TWO
 three
 four
diff --git a/new.txt b/new.txt
new file mode 100644
index 0000000..3333333
--- /dev/null
+++ b/new.txt
@@ -0,0 +1,2 @@
+hello
+world
diff --git a/gone.txt b/gone.txt
deleted file mode 100644
index 4444444..0000000
--- a/gone.txt
+++ /dev/null
@@ -1 +0,0 @@
-bye
"""


def unified(old, new, name="f.txt"):
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), f"a/{name}", f"b/{name}"))


def test_parse_a_git_patch():
    files = patch.parse(GIT)
    assert [f.display_name for f in files] == ["b/src/a.txt", "b/new.txt", "a/gone.txt"]
    assert files[1].is_new and files[2].is_delete and not files[0].is_new
    assert files[0].git and (files[0].added, files[0].removed) == (1, 1)
    assert patch.strip_path("b/src/a.txt", 1) == "src/a.txt"


def test_apply_exact_and_with_offset():
    old = "one\ntwo\nthree\nfour\n"
    fp = patch.parse(GIT)[0]
    assert patch.apply(old, fp).text == "one\nTWO\nthree\nfour\n"
    shifted = "x\ny\nz\n" + old
    res = patch.apply(shifted, fp)
    assert res.clean and res.offsets == [3] and res.text == "x\ny\nz\none\nTWO\nthree\nfour\n"


def test_a_hunk_that_does_not_fit_is_left_out():
    fp = patch.parse(GIT)[0]
    res = patch.apply("one\nchanged\nthree\nfour\n", fp)
    assert res.failed == [0] and res.text == "one\nchanged\nthree\nfour\n"


def test_trailing_space_difference_still_applies_and_is_reported():
    fp = patch.parse(GIT)[0]
    res = patch.apply("one  \ntwo\nthree\nfour\n", fp)
    assert res.clean and res.loose == [0]


def test_already_applied_and_reverse():
    fp = patch.parse(GIT)[0]
    done = "one\nTWO\nthree\nfour\n"
    assert patch.already_applied(done, fp)
    assert not patch.already_applied("one\ntwo\nthree\nfour\n", fp)
    assert patch.apply(done, fp, reverse=True).text == "one\ntwo\nthree\nfour\n"


def test_no_newline_at_end_of_file_marker():
    text = "--- a/f\n+++ b/f\n@@ -1,2 +1,2 @@\n a\n-b\n\\ No newline at end of file\n+c\n"
    fp = patch.parse(text)[0]
    assert patch.apply("a\nb", fp).text == "a\nc\n"
    text = "--- a/f\n+++ b/f\n@@ -1,2 +1,2 @@\n a\n-b\n+c\n\\ No newline at end of file\n"
    assert patch.apply("a\nb\n", patch.parse(text)[0]).text == "a\nc"


def test_plain_diff_with_timestamps_and_default_counts():
    text = "--- old.txt\t2020-01-01 10:00:00\n+++ new.txt\t2020-01-02 10:00:00\n@@ -1 +1 @@\n-a\n+b\n"
    fp = patch.parse(text)[0]
    assert (fp.old_path, fp.new_path) == ("old.txt", "new.txt")
    assert patch.apply("a\n", fp).text == "b\n"


def test_not_a_patch():
    with pytest.raises(patch.PatchError):
        patch.parse("just some text\n")


def test_guess_strip(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.txt").write_text("x")
    files = patch.parse(GIT)
    assert patch.guess_strip(files, str(tmp_path)) == 1
    assert patch.guess_strip(files, str(tmp_path / "nowhere")) == 1  # git patch: -p1


def test_round_trip_of_random_edits():
    rng = random.Random(7)
    for _ in range(200):
        old = [f"line {rng.randrange(30)}\n" for _ in range(rng.randrange(0, 40))]
        new = list(old)
        for _ in range(rng.randrange(1, 6)):
            op = rng.choice("dir")
            at = rng.randrange(0, len(new) + 1)
            if op == "d" and new:
                del new[min(at, len(new) - 1)]
            elif op == "i":
                new.insert(at, f"new {rng.randrange(99)}\n")
            elif new:
                new[min(at, len(new) - 1)] = "replaced\n"
        old_t, new_t = "".join(old), "".join(new)
        diff = unified(old_t, new_t)
        if not diff:
            continue
        fp = patch.parse(diff)[0]
        res = patch.apply(old_t, fp)
        assert res.clean and res.text == new_t
        assert patch.apply(new_t, fp, reverse=True).text == old_t


def test_unified_makes_a_patch_that_applies():
    old, new = "a\nb\nc\n", "a\nB\nc\nd"
    text = patch.unified(old, new, "f.txt", "f.txt")
    assert text.startswith("--- a/f.txt\n+++ b/f.txt\n") and "\\ No newline at end of file" in text
    fp = patch.parse(text)[0]
    assert patch.apply(old, fp).text == new


def test_unified_for_new_and_deleted_files_and_nothing_to_say():
    new = patch.unified("", "x\n", None, "n.txt", git=True)
    assert "new file mode" in new and "--- /dev/null" in new
    assert patch.parse(new)[0].is_new
    gone = patch.unified("x\n", "", "g.txt", None, git=True)
    assert patch.parse(gone)[0].is_delete
    assert patch.unified("same\n", "same\n", "f", "f") == ""


def test_form_feed_does_not_split_a_line():
    old, new = "a\x0cb\nc\n", "a\x0cb\nC\n"
    fp = patch.parse(patch.unified(old, new, "f", "f"))[0]
    assert patch.apply(old, fp).text == new


CONTEXT = """*** old.txt\t2020-01-01
--- new.txt\t2020-01-02
***************
*** 1,5 ****
  a
! b
  c
  d
  e
--- 1,5 ----
  a
! B
  c
  d
  e
***************
*** 9 ****
--- 10,11 ----
  i
+ added
"""


def test_context_diff_is_read_like_a_unified_one():
    fp = patch.parse(CONTEXT)[0]
    assert (fp.old_path, fp.new_path) == ("old.txt", "new.txt")
    assert len(fp.hunks) == 2 and (fp.added, fp.removed) == (2, 1)
    old = "a\nb\nc\nd\ne\nf\ng\nh\ni\n"
    assert patch.apply(old, fp).text == "a\nB\nc\nd\ne\nf\ng\nh\ni\nadded\n"


def test_context_diff_with_a_deleted_block():
    text = (
        "*** f\n--- g\n***************\n*** 1,4 ****\n  a\n- b\n- c\n  d\n--- 1,2 ----\n  a\n  d\n"
    )
    fp = patch.parse(text)[0]
    assert patch.apply("a\nb\nc\nd\n", fp).text == "a\nd\n"


def test_context_diff_made_by_difflib_round_trips():
    import difflib

    old = [f"line {i}\n" for i in range(30)]
    new = list(old)
    new[4] = "five\n"
    del new[12]
    new.insert(20, "inserted\n")
    text = "".join(difflib.context_diff(old, new, "a.txt", "b.txt"))
    fp = patch.parse(text)[0]
    assert patch.apply("".join(old), fp).text == "".join(new)


def test_format_hunks_reads_back():
    fp = patch.parse(GIT)[0]
    again = patch.parse(patch.format_hunks(fp, [0]))[0]
    assert again.hunks[0].lines == fp.hunks[0].lines
