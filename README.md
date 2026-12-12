# qmeld

[Meld](https://meldmerge.org/) ported to Qt (PySide6). The diff and merge
engine is Meld's own, vendored unchanged (see `qmeld/_vendor/UPSTREAM` for the
pinned commit); only the interface is new. GPL-2.0-or-later, like Meld.

Status: two- and three-way file comparison and merge, with character-level
highlighting inside changed lines, find, go to line and optional line
numbers and syntax highlighting (Pygments, chosen by file name; View >
Syntax Highlighting turns it off). Two- and three-way folder comparison (with Meld's name filters and
status filters, ignore case, text filters) opens files in tabs and can copy
to the neighbouring folder (Alt+Left / Alt+Right) or delete (Delete, to the
trash). Alt+Up / Alt+Down jump between differing rows; the filter and
comparison options are remembered between runs. File > Preferences (Ctrl+,)
sets the editor font and tab width, the colour scheme, and edits the folder
comparison filters. A version control view (git only) lists a repository's changes, opens a file
against HEAD or a conflict as a three-way merge, and runs add, unstage,
commit, revert, remove, resolve, pull and push with the output in a console.
Text panes scroll by pixels, and mouse wheel scrolling is eased (the easing can
be switched off in Preferences); touchpads follow the fingers exactly.
Like Meld, the window has a header bar instead of a title bar and menu bar:
the toolbar, the title and the window buttons share one row, and the menus are
behind the button at its right end (set `QMELD_NATIVE_TITLEBAR=1` for the
system title bar and a menu bar). The toolbar (View > Show Toolbar) follows
the current tab. Each text pane has
its full path above it and a status strip below: a Display menu (line
numbers, whitespace, syntax highlighting), encoding, language and cursor
position.
View > Ignore Differences makes file comparisons ignore trailing white space,
changes in the amount of white space, all white space, case, or blank lines
(the text in the panes is never altered); the choice is remembered, the
toolbar summary says what is being ignored, and `--ignore-space`,
`--ignore-case` and `--ignore-blank-lines` set it from the command line.

## Install and run

    pip install -e .
    qmeld a.txt b.txt                  # two-way
    qmeld local.txt base.txt remote.txt # three-way, middle pane is the result
    qmeld local base remote -o merged   # middle pane saves to `merged`
    qmeld --auto-merge local base remote -o merged  # pre-merged; conflicts marked (??)
    qmeld dirA dirB [dirC]              # folder comparison; Enter opens a file in a tab
    qmeld dir file                      # compares the file with its namesake in dir
    qmeld repo                          # changes in a git repository

Needs Python 3.10+, PySide6 and Pygments.

## Keys

Same as Meld: Alt+Left/Right push the change under the cursor, Alt+Shift+
Left/Right pull it, Alt+Delete deletes it, Alt+[ ] ; ' copy it up/down,
Alt+Up/Down (or Ctrl+E/D) previous/next change, Ctrl+J/K previous/next
conflict, Ctrl+S save. Ctrl+F finds in the focused pane (F3 / Shift+F3 for
next / previous, Esc closes the bar), Ctrl+I goes to a line. View > Show Line
Numbers is remembered between runs. On the buttons between the panes, hold Shift to delete
instead of replace, or Ctrl to copy up/down.

## Use as a git mergetool

The exit status is 0 only if the merge result (middle pane) was saved, so git
can trust it:

    git config merge.tool qmeld
    git config mergetool.qmeld.trustExitCode true
    git config mergetool.qmeld.cmd 'qmeld "$LOCAL" "$BASE" "$REMOTE" -o "$MERGED"'

If `qmeld.exe` is not allowed, run the package with Python instead: replace
`qmeld` by `python -m qmeld` (or `py -m qmeld`) everywhere above, for example
`git config mergetool.qmeld.cmd 'python -m qmeld "$LOCAL" "$BASE" "$REMOTE" -o "$MERGED"'`.

### As the diff tool

    git config diff.tool qmeld
    git config difftool.prompt false
    git config difftool.qmeld.cmd 'qmeld "$LOCAL" "$REMOTE"'

then `git difftool` (Git calls qmeld once per changed file). To browse the changes of the repository you are in,
run `qmeld .` (or `qmeld path/to/repo`): the version control view lists them,
and a double click opens a file against HEAD.

## Tests

    pip install -e .[test]
    QT_QPA_PLATFORM=offscreen python -m pytest

## Updating the vendored engine

    python maint/vendor.py /path/to/meld-checkout
