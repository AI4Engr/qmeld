# qmeld

**Meld's diff and merge engine with a Qt interface.**

qmeld compares and merges files and folders with the comparison engine of
[Meld](https://meldmerge.org/), vendored from the upstream project, and a
PySide6 (Qt) interface in place of Meld's GTK one. It adds no diff algorithm
of its own: the diffs, chunks and three-way merges come from Meld's code.

It opens files about 8 times faster than Meld with the same diff results: a
10 MB pair in 0.7 s against 6 s, 100 MB in 7 s against 56 s, 500 MB in 31 s against
4 minutes (same machine, plain-text test files; see [Performance](#performance)).

![Three-way merge in qmeld](docs/images/three-way.png)

*A three-way merge: local, the merge result (middle) and remote, with the
change summary in the toolbar.*

## Features

### File comparison and merge
- Two-way and three-way comparison
- Character-level highlighting inside changed lines
- Push, pull, copy above/below and delete for each change; merge all
  non-conflicting changes
- Automatic merge that marks conflicting lines with `(??)`
- Take Left, Take Right, and both in either order for the change under the
  cursor (Ctrl+1, Ctrl+3, Ctrl+2; also in the right-click menu), whichever pane
  has the cursor
- Restore Base (Ctrl+4) puts back what the result held at a change when the
  comparison opened; Changes > Take Left / Right for All Unresolved Conflicts
  settles every open conflict in one undo step
- In a three-way merge, changes you have already taken from a side or edited
  fade, so what is left to decide keeps its colour
- Next/previous change and conflict, find and replace (match case, whole word,
  regular expressions with group references; Replace All is one undo step), go to line
- Overview map beside each pane: every change at its place in the whole file,
  the visible part, the current change outlined, open conflicts in a stronger
  colour. Click a mark to go to that change, drag between marks to scroll;
  hover for its line range.
- Encodings: UTF-8, byte order marks, the system's own encoding, and a careful
  guess for GBK/GB18030, Big5, Shift-JIS and Korean files (marked "guessed" in
  the status strip). Click the encoding in a pane's status strip to read the
  file again as another encoding, save it with another one, or change its
  line endings. When two files differ only in line endings, the toolbar says so.
- When another program changes a file that is open, qmeld notices at once: a pane
  you have not edited reloads by itself and the comparison updates; in a pane with
  unsaved edits a notice offers to reload or leave it. Saving over a changed file
  asks first
- A folder comparison scans again by itself when files are added, removed or
  changed in the folders that are open (the open ones are watched, not the whole
  tree); open folders and the selection stay as they were
- Patches: File > Open Patch (or `qmeld change.patch`, or drop a `.patch` / `.diff`
  on the window) lists the files of a unified diff or `git diff`, with whether each
  applies cleanly, at another line, partly, not at all, or already did. Preview
  opens the file against its patched version; Apply Selected / Apply All write the
  files that fit and leave the others alone. Strip level and folder are guessed and
  can be changed; Reverse patch takes a patch out. A file where only some hunks fit
  gets those, and the others are written to `<file>.rej`. Context diffs (`diff -c`)
  are read as well as unified ones, and `git diff | qmeld -` reads the patch from
  standard input
- File > Save as Patch writes the comparison of two files, or of two folders, as a
  unified (or context) diff from the left side to the right (edits included; binary
  files are named and left out). `git apply` and `patch` take it
- Large files (together over 32 MB) open in the background: the tab shows what is
  being read and compared, with a Cancel button, and the window stays usable
  meanwhile. Before it starts qmeld compares the memory the files will need (about
  8 times their size) with what is free and asks if it will not fit. Measured with
  two 650 MB files of 10 million lines (140,000 changes): ready after about 30 s using
  8 GB (the comparison itself takes most of that), then scrolling is instant and a
  jump to a far-away change takes about a second
- Detail pane (View > Show Detail Pane): the change under the cursor in full, one
  pane above the next, long lines wrapped inside the strip, character-level
  differences coloured
- Ignore white space (trailing, changes in amount, all), case and blank lines
- Syntax highlighting (Pygments, chosen by file name), line numbers, visible
  white space
- The text panes are Scintilla editors: millions of lines open at once and scroll
  without lag

### Folder comparison
- Two-way and three-way
- Name, status and text filters; case-insensitive comparison
- Copy to the neighbouring folder; delete to the trash
- Open a file comparison in a tab (Enter)
- Summary line: files shown, modified, and present in one folder only
- File contents are compared several at a time; the status line counts the
  files while scanning, and Stop (Esc) shows what was compared so far
- Filter and comparison options are remembered

### Sessions
- File > Save Session… writes the comparisons that are open (files, folders,
  repositories) and the ignore options to a small `.qmeld` file; File > Open
  Session… or `qmeld work.qmeld` opens them again, each in its own tab.
- Only paths and options are stored, never file contents or unsaved edits, and
  paths are relative to the session file, so it can be kept in a repository.
  Folder comparisons also keep their flags and which kinds of rows are shown
  (the name and text filter lists stay your personal setting).

### HTML reports
- File > Export as HTML… writes the current file or folder comparison (unsaved
  edits included) as one self-contained page: light colours that also print,
  line numbers, character-level changes marked, the summary on top. Choose
  everything, or only the differences with three lines of context around them.
- A folder report is a table: status, size and date on each side, the filters
  that were on, and the counts.
- No scripts and nothing loaded from elsewhere; file names and text are escaped.
- From the command line, without a window:

      qmeld a.txt b.txt --html report.html
      qmeld dirA dirB --html report.html --html-only-differences

### Git
- Repository view of changed files
- Compare a working file with HEAD, or open a conflict as a three-way merge
- Add, unstage, commit, revert, remove, resolve, pull and push, with the
  command output in a console
- Use as `git difftool` and `git mergetool` (see below)

### Interface
- One header bar with the toolbar, title and window buttons; the menus are
  behind the button at its right end. `QMELD_NATIVE_TITLEBAR=1` switches to
  the system title bar and a menu bar (macOS always uses the system one).
- A New comparison page (File > New Comparison, Ctrl+N; also what opens when
  qmeld is started without arguments): choose files, folders or a repository,
  open a blank comparison, or go back to a recent one
- File > Compare Files… / Compare Folders…, or drop files or folders on the
  window
- Toolbar that follows the current tab; per-pane path and status strip
  (encoding, language, cursor position); light, dark or system colour scheme
- The window's size, position and maximised state are remembered; a position
  on a monitor that is gone falls back to the main screen
- The interface font (menus, toolbar, lists) and its size can be chosen in
  Preferences > Appearance, separately from the editor font
- Preferences for editor font, tab width, colour scheme and the
  folder comparison filters

## Installation

Requires Python 3.11 or later; PySide6 (6.12), the Scintilla text widget
(`pyside6-scintilla`) and Pygments are installed as dependencies. Until the first release is published, install it from a checkout of
the repository. A tagged release (see `maint/RELEASING.md`) builds the PyPI
package (`pip install qmeld`) and a Windows portable zip that needs no Python.

    pip install .

For development, install it editable with the test dependencies:

    pip install -e ".[test]"

To build a wheel: `pip wheel . --no-deps -w dist`.

Start it with the `qmeld` command, or, without the launcher executable that
pip creates, with Python:

    python -m qmeld a.txt b.txt

## Usage

    qmeld a.txt b.txt                    # two-way file comparison
    qmeld local.txt base.txt remote.txt  # three-way; the middle pane is the merge result
    qmeld local base remote -o merged    # the middle pane saves to `merged`
    qmeld --auto-merge local base remote -o merged   # pre-merged; conflicts marked (??)
    qmeld dirA dirB [dirC]               # folder comparison; Enter opens a file in a tab
    qmeld dir file                       # the file against its namesake in dir
    qmeld path/to/repo                   # changes in a git repository (or a folder in one)
    qmeld                                # the New comparison page

In a three-way comparison the left and right panes are the two changed
versions and the **middle pane is the merge result**. It starts as the common
ancestor, or as the automatic merge with `--auto-merge`. `-o` names the file
the middle pane saves to; without it the middle pane saves over the second file
(with `--auto-merge` and no `-o` it has no file name, and the save button above
the pane asks for one).

Options that set what counts as a difference for this run (View > Ignore
Differences sets and remembers them):

    --ignore-space {trailing,change,all}    -i, --ignore-case    --ignore-blank-lines

## Git integration

### As the merge tool

    git config merge.tool qmeld
    git config mergetool.qmeld.trustExitCode true
    git config mergetool.qmeld.cmd 'qmeld "$LOCAL" "$BASE" "$REMOTE" -o "$MERGED"'

Then run `git mergetool`. The window shows `$LOCAL` on the left, the result in
the middle (starting from `$BASE`) and `$REMOTE` on the right.

The exit status is 0 if the result pane was saved, to the `-o` file, at least
once, and 1 if it never was (Save As to another file does not count); Git,
with `trustExitCode`, then treats the merge as failed. Saving does not by itself
mean the conflicts are settled, so when you close the window after saving a
result that still has unresolved conflicts (conflicts whose text in the saved
result is still the base text, or lines marked `(??)`), qmeld asks: *Keep
Editing*, *Mark as Merged* (exit status 0) or *Leave Unresolved* (exit status
1). The question is about the file as last saved, not about edits you discarded.
The toolbar summary shows the count ("1 unresolved conflict"). Exit status 2
means a file could not be read. A save that fails (permissions, encoding) shows
an error and does not count as saved.

Meld joins changes that merely touch, such as an insertion next to a deletion,
where `git merge-file` reports a conflict; it never does the reverse. For the
changes Git itself merges cleanly, qmeld's Merge All gives the identical text
(checked against `git merge-file` in the test suite).

### As the diff tool

    git config diff.tool qmeld
    git config difftool.prompt false
    git config difftool.qmeld.cmd 'qmeld "$LOCAL" "$REMOTE"'

Then run `git difftool`; Git starts qmeld once per changed file. To browse a
repository's changes in one window instead, run `qmeld .` (see Usage).

### Without the `qmeld` executable

Where programs such as `qmeld.exe` may not be run, use `python -m qmeld` (or
`py -m qmeld`) in place of `qmeld` in the commands above, for example:

    git config mergetool.qmeld.cmd 'python -m qmeld "$LOCAL" "$BASE" "$REMOTE" -o "$MERGED"'

## Keyboard shortcuts

### File comparison

| Keys | Action |
| --- | --- |
| Alt+Down or Ctrl+D, Alt+Up or Ctrl+E | Next, previous change |
| Ctrl+K, Ctrl+J | Next, previous conflict |
| Alt+Left, Alt+Right | Push the change to the left, right |
| Alt+Shift+Right, Alt+Shift+Left | Pull the change from the left, right |
| Alt+[ , Alt+] | Copy the change above the line, to the left, right |
| Alt+; , Alt+' | Copy the change below the line, to the left, right |
| Alt+Delete | Delete the change |
| Ctrl+1, Ctrl+3, Ctrl+2 | Three-way: take the left, the right, or both (left then right) into the result |
| Ctrl+4 | Three-way: restore the base for the change under the cursor |
| Alt+PgDown, Alt+PgUp | Next, previous pane |
| Ctrl+S, Ctrl+Shift+L | Save, save all |
| Ctrl+F, Ctrl+G or F3, Ctrl+Shift+G or Shift+F3 | Find, find next, find previous (Esc closes the bar) |
| Ctrl+H | Find and replace (in the focused pane) |
| Ctrl+I | Go to line |

On the buttons between the panes, hold Shift to delete instead of replace, or
Ctrl to copy above/below.

### Folder and repository views

| Keys | Action |
| --- | --- |
| Enter | Compare (open) the selected file |
| Alt+Down, Alt+Up | Next, previous difference |
| Alt+Left, Alt+Right | Copy to the left, right (folder comparison) |
| Delete | Delete the selected item, to the trash (folder comparison) |
| F5 | Refresh |

### Window

| Keys | Action |
| --- | --- |
| Ctrl+O | Compare files… (File menu: folders too) |
| Ctrl+, | Preferences |
| Ctrl+W | Close tab |
| Ctrl+Q | Quit |

## Themes

File > Preferences > Appearance > Theme picks the colours of the editors, the
diff highlighting and the syntax highlighting, with a preview. Built in: Meld
(the default: follows the system, light or dark), Meld light, Meld dark, Black,
High contrast light / dark, Colour-blind safe light / dark (blue, orange and
reddish purple instead of green and red; checked for red-green colour
blindness) and Solarized light / dark. Text stays readable on every diff colour
(the test suite checks the contrast of each built-in theme).

Your own theme is a small JSON file in the `themes` folder next to the settings
file (`%APPDATA%/qmeld/themes` on Windows, `~/.config/qmeld/themes` on Linux),
so a team can share one. Everything but the name is optional:

    {"name": "My theme", "scheme": "dark",
     "base": "#000000", "text": "#dddddd",
     "insert":   ["#fill", "#line"],
     "replace":  ["#fill", "#line"],
     "conflict": ["#fill", "#line"],
     "inline": "#1f5f9f", "current": "#ffffff1f", "syntax": "monokai"}

`scheme` (light or dark) is the Qt colour scheme to force; `insert`, `replace`
and `conflict` go together; colours are `#rrggbb` or `#rrggbbaa`; `syntax` is
any Pygments style name. A file that cannot be used is named in the Preferences.

## Preferences

File > Preferences (Ctrl+,) sets the editor font and size, tab width, the
colour scheme (system, light, dark) and the folder
comparison filters. The View menu holds line numbers, visible white space,
syntax highlighting, the toolbar and the ignore options. All of these are
remembered, in `qmeld/qmeld.ini` under the user's configuration directory
(`%APPDATA%` on Windows, `~/.config` on Linux).

## Performance

Opening the same two files, a change every 75 lines (and, for the last rows, every
3,000 lines), measured two or three times each; the runs agreed within a few percent.
"Done" is when the process had been idle for 1.5 s. It was measured with
`maint/bench_vs_meld_linux.py`.

Measured on Linux (Ubuntu 22.04 in WSL2, WSLg display), both programs on the same
machine: Meld 3.20.4 from apt on the system's Python 3.10, qmeld with PySide6 6.12 on
Python 3.12 (its Scintilla binding needs 3.11 or later). The time until a window is
visible is left out: it could not be read for Meld on this setup, and qmeld's was
0.3-0.7 s.

| Lines | Tool | Done | CPU time | Peak memory |
| ---: | --- | ---: | ---: | ---: |
| 21,000 (1.2 MB) | Meld | 1.5 s | 1.4 s | 99 MB |
| 21,000 (1.2 MB) | qmeld | 0.4 s | 0.3 s | 106 MB |
| 100,000 (5.9 MB) | Meld | 3.8-3.9 s | 4.0 s | 172 MB |
| 100,000 (5.9 MB) | qmeld | 0.6 s | 0.5 s | 184 MB |
| 165,000 (9.8 MB) | Meld | 5.7-6.1 s | 6.0 s | 226 MB |
| 165,000 (9.8 MB) | qmeld | 0.7-0.8 s | 0.7 s | 271 MB |
| 165,000 (9.8 MB), 55 changes | Meld | 5.6-5.8 s | 5.9 s | 233 MB |
| 165,000 (9.8 MB), 55 changes | qmeld | 0.6-0.7 s | 0.6 s | 265 MB |

What the numbers say, and do not say:

- qmeld is ready sooner on files of any size, by about 8x at 10 MB (0.7 s against
  5.7-6.1 s). The same 10 MB pair took 1.3 s with Qt's text widget before the switch
  to Scintilla.
- Memory is about the same, qmeld's a little higher. An earlier measurement of Meld
  (with a different script and apparently a different way of counting memory) gave 193,
  266 and 322 MB for the 20,000, 100,000 and 165,000 line files, against 99, 172 and
  226 MB here; the cause of the difference was not found. Both runs gave the same CPU
  time, so the times can be trusted more than the memory figures.
- Meld's time is the same with 55 changes as with 2,200, so it is spent on the file as
  a whole, not on the changes. The diff algorithm is Meld's own code in both, and the
  line diff itself is quick: about 0.1 s for the 10 MB pair (timed on Windows, with
  Meld's installed engine and qmeld's copy of it on different Python versions, so
  only roughly comparable).
- What qmeld does differently: it marks the changed characters only in the part of
  the file on screen, re-diffs only around an edit, and hands the text to the
  editor (Scintilla) once, which paints only the visible lines. Where Meld's seconds
  go was not profiled; that they grow with the size of the file, not with the number of
  changes, says it is work done on every line.
- One kind of synthetic file (plain text lines) on one machine. Three-way
  comparisons, very long lines and folder comparisons were not compared.
  `maint/bench_vs_meld.py` is a Windows-only script for repeating this kind of
  measurement there.

### Very large files

The same kind of pair, 100 MB and 500 MB(1.7 and 8.2 million lines, a
change every 75 lines), once each, with `maint/bench_vs_meld_linux.py`. Meld ran on
the system's Python 3.10, qmeld on 3.12 (its Scintilla binding needs 3.11 or later),
in WSL2 with 15 GB of memory; a run was stopped when the program passed 11 GB.
"Done" is when the process had been idle for 1.5 s.

| Size | Tool | Done | CPU time | Peak memory |
| ---: | --- | ---: | ---: | ---: |
| 100 MB | Meld | 56 s | 58 s | 1.4 GB |
| 100 MB | qmeld | 6.6 s | 6.7 s | 1.5 GB |
| 500 MB | Meld | 258 s | 269 s | 6.8 GB |
| 500 MB | qmeld | 31 s | 32 s | 7.0 GB |

- qmeld is about 8 times quicker on both sizes that finished, with the same peak
  memory. Both programs hold every line of both files as Python strings for the
  diff, which is most of the memory: about 14 times the size of one file.
- At 1 GB neither fits in this machine's memory; with more than 15 GB the
  comparison would complete in both. qmeld asks before it starts if it expects the
  files not to fit (the benchmark turns that question off).
- Scrolling and jumping between changes are quick afterwards (a 650 MB pair with
  140,000 changes, measured on Windows: 35 ms per scroll step).
- One synthetic file kind on one machine, one run each.

## Architecture

- `qmeld/_vendor/meld/` holds the engine taken from Meld: the diff matchers,
  filters, the folder comparison logic and the git support. Most files are
  copied with only mechanical import rewrites; a few modules that mix GTK code
  with plain logic have just their plain definitions extracted. The upstream
  commit is recorded in `qmeld/_vendor/UPSTREAM`, and `maint/vendor.py` repeats
  the import:

      python maint/vendor.py /path/to/meld-checkout

- `qmeld/gi_shim.py` stands in for the few GLib and Gio calls the engine makes.
- `qmeld/model.py` wraps Meld's `Differ` for one comparison, including the
  ignore options. `filediff.py`, `dirview.py` and `vcview.py` are the file,
  folder and repository views; `window.py` is the tabbed window with its header
  bar and menus. Everything outside `_vendor` is qmeld's own Qt code.

## Development and testing

    pip install -e ".[test]"
    QT_QPA_PLATFORM=offscreen python -m pytest

(In PowerShell, set `$env:QT_QPA_PLATFORM = "offscreen"` first.) The tests use
a temporary settings directory and never touch your own settings.

## License and acknowledgments

GPL-2.0-or-later, the same as Meld; see `LICENSE`. qmeld builds on the work of
the [Meld](https://meldmerge.org/) authors: the engine in `qmeld/_vendor/meld/`
is theirs, taken from the upstream repository at the commit recorded in
`qmeld/_vendor/UPSTREAM`.
