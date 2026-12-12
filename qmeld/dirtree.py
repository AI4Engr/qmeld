"""Folder comparison model: two or three directory trees scanned into one tree.

This is a port of the scanning and state logic in Meld's ``dirdiff.py``
(``_search_recursively_iter``, ``_filter_on_state`` and ``_update_item_state``)
without any GTK. The file comparison itself (``_files_same``) and the name
matching (``CanonicalListing``) are Meld's own code, vendored by
``maint/vendor.py``.
"""
from __future__ import annotations

import enum
import errno
import os
import stat
from collections.abc import Iterator
from dataclasses import dataclass, field

from qmeld._vendor.meld.dircompare import (
    CanonicalListing,
    ComparisonOptions,
    Different,
    DodgySame,
    FileError,
    Same,
    SameFiltered,
    _files_same,
)
from qmeld._vendor.meld.filters import FilterEntry


class State(enum.IntEnum):
    """Row states, with the same values and order as Meld's ``vc._vc``."""

    IGNORED = 0
    NONE = 1
    NORMAL = 2
    NOCHANGE = 3
    ERROR = 4
    EMPTY = 5
    NEW = 6
    MODIFIED = 7
    RENAMED = 8
    CONFLICT = 9
    REMOVED = 10
    MISSING = 11
    NONEXIST = 12
    SPINNER = 13


#: Sentinel mtime for files that do not exist (Meld's MISSING_TIMESTAMP).
MISSING_TIMESTAMP = -2147483648

# Defaults from Meld's gschema (org.gnome.meld, filename-filters / text-filters).
_NAME_FILTERS = [
    ("Backups", True, "#*# .#* ~* *~ *.{orig,bak,swp}"),
    (
        "OS-Specific Metadata",
        True,
        ".DS_Store ._* .Spotlight-V100 .Trashes Thumbs.db Desktop.ini",
    ),
    (
        "Version Control",
        True,
        "_MTN .bzr .svn .svn .hg .fslckout _FOSSIL_ .fos CVS _darcs .git .svn .osc",
    ),
    ("Binaries", True, "*.{pyc,a,obj,o,so,la,lib,dll,exe}"),
    (
        "Media",
        False,
        "*.{jxl,jpg,jpeg,gif,png,avif,webp,heif,heic,bmp,tif,tiff,raw,dng,cr2,wav,"
        "wave,mp3,ogg,oga,vorbis,spx,opus,flac,ac3,aac,aif,aiff,aifc,alac,m4a,3gp,"
        "wma,aup,aup3,avi,mov,mpg,mpeg,mp4,m4v,webm,ogv,flv,xcf,xpm,ora,kra,psd,psp}",
    ),
]
_TEXT_FILTERS = [
    ("CVS/SVN Keywords", False, r"\$\w+(:[^\n$]+)?\$"),
    ("C++ Comment", False, r"//.*"),
    ("C Comment", False, r"/\*.*?\*/"),
    ("All Whitespace", False, r"[ \t\r\f\v]*"),
    ("Leading Whitespace", False, r"^[ \t\r\f\v]*"),
    ("Trailing Whitespace", False, r"[ \t\r\f\v]*$"),
    ("Script Comment", False, r"#.*"),
]


def default_name_filters() -> list[FilterEntry]:
    return [FilterEntry.new_from_gsetting(f, FilterEntry.SHELL) for f in _NAME_FILTERS]


def default_text_filters() -> list[FilterEntry]:
    return [FilterEntry.new_from_gsetting(f, FilterEntry.REGEX) for f in _TEXT_FILTERS]


#: The status filter buttons ("Same", "Modified", "New") and the states each shows.
STATUS_FILTER_STATES = {
    "same": frozenset({State.NORMAL, State.NOCHANGE}),
    "modified": frozenset({State.MODIFIED}),
    "new": frozenset({State.NEW}),
}

DEFAULT_STATE_FILTERS = frozenset().union(*STATUS_FILTER_STATES.values())


_pool = None


def _executor():
    """Threads for comparing file contents: opening and reading files waits on
    the disk (and on antivirus scanning on Windows), so several at once is a
    large gain (about 6x on 2,000 small files)."""
    global _pool
    if _pool is None:
        from concurrent.futures import ThreadPoolExecutor

        _pool = ThreadPoolExecutor(max_workers=min(16, max(4, os.cpu_count() or 4)), thread_name_prefix="qmeld-compare")
    return _pool


def compare_many(options: "ScanOptions", groups: list[list[str]]) -> list[int]:
    """``options.compare`` for each group of files, several at a time, in order."""
    if len(groups) < 3:
        return [options.compare(g) for g in groups]
    return list(_executor().map(options.compare, groups))


@dataclass
class ScanOptions:
    ignore_case: bool = False
    normalize_encoding: bool = False
    ignore_symlinks: bool = False
    #: Compare size and mtime only, never contents.
    shallow_comparison: bool = False
    #: Minimum mtime difference (ns) that counts; -1 ignores timestamps.
    time_resolution_ns: int = 100
    ignore_blank_lines: bool = False
    apply_text_filters: bool = True
    #: Files above this size are compared without text filters (0: no limit).
    text_filter_max_bytes: int = 64 * 1024 * 1024
    name_filters: list[FilterEntry] = field(default_factory=default_name_filters)
    text_filters: list[FilterEntry] = field(default_factory=default_text_filters)
    #: Which kinds of rows are shown (Meld's status filters).
    state_filters: frozenset[State] = DEFAULT_STATE_FILTERS

    def compare(self, files: list[str]) -> int:
        """Meld's ``_files_same`` with these options."""
        regexes = [f.byte_filter for f in self.text_filters if f.active]
        apply_filters = self.apply_text_filters
        if apply_filters and self.text_filter_max_bytes:
            # Filtering reads whole files into memory: leave very large ones out
            # of it and compare them as they are.
            try:
                if any(os.path.getsize(f) > self.text_filter_max_bytes for f in files):
                    apply_filters = False
            except OSError:
                pass
        args = {
            "shallow-comparison": self.shallow_comparison,
            "time-resolution": self.time_resolution_ns,
            "ignore_blank_lines": self.ignore_blank_lines,
            "apply-text-filters": apply_filters,
        }
        try:
            return _files_same(files, regexes, args)
        except OSError:  # a file vanished between listing and comparing
            return FileError


@dataclass
class Entry:
    """One pane's side of a row."""

    path: str
    state: State = State.NONEXIST
    is_dir: bool = False
    size: int = -1
    mtime: float = MISSING_TIMESTAMP
    mode: int = -1
    #: Shown instead of the file name, e.g. ``link ⟶ target`` for symlinks.
    text: str | None = None
    #: Extra detail shown in the version control view (e.g. "Staged").
    meta: str = ""

    @property
    def exists(self) -> bool:
        return self.state != State.NONEXIST

    @property
    def name(self) -> str:
        return self.text if self.text is not None else os.path.basename(self.path)


class Node:
    """A row: a file or folder across all panes, or an error / empty marker."""

    __slots__ = ("kind", "entries", "parent", "children", "message", "pane", "state", "expand")

    ITEM, EMPTY, ERROR = "item", "empty", "error"

    def __init__(self, kind: str, entries: list[Entry], parent: Node | None = None):
        self.kind = kind
        self.entries = entries
        self.parent = parent
        self.children: list[Node] = []
        self.message = ""
        self.pane = 0
        #: Overall comparison state of the row (NORMAL, MODIFIED, ...).
        self.state = State.NORMAL
        #: Whether the folder contains differences and should start expanded.
        self.expand = False

    @property
    def is_dir(self) -> bool:
        return any(e.is_dir for e in self.entries)

    @property
    def name(self) -> str:
        for e in self.entries:
            if e.exists:
                return e.name
        return self.entries[0].name

    @property
    def basename(self) -> str:
        """The file name in the first pane that has it (never a link label)."""
        for e in self.entries:
            if e.exists:
                return os.path.basename(e.path)
        return os.path.basename(self.entries[0].path)

    def relative_path(self) -> str:
        """``/``-separated path below the roots, as accepted by ``find``."""
        parts, node = [], self
        while node.parent is not None:
            parts.append(node.basename)
            node = node.parent
        return "/".join(reversed(parts))

    def depth(self) -> int:
        d, n = 0, self.parent
        while n is not None:
            d, n = d + 1, n.parent
        return d

    def walk(self) -> Iterator[Node]:
        """This node and all descendants, depth first."""
        stack = [self]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(node.children))

    def __repr__(self) -> str:
        return f"<Node {self.kind} {self.name!r} {self.state.name}>"


@dataclass
class Problem:
    """Something wrong with names in the compared trees (shown to the user)."""

    kind: str  # "invalid-name" | "shadowed" | "whitespace" | "duplicate-folder"
    pane: int
    folder: str
    name: str = ""
    other: str = ""


def _different(state: State) -> bool:
    return state not in (State.NORMAL, State.NOCHANGE)


class DirComparison:
    def __init__(self, roots: list[str], options: ScanOptions | None = None):
        assert 2 <= len(roots) <= 3
        self.roots = list(roots)
        self.options = options or ScanOptions()
        self.problems: list[Problem] = []
        #: Files looked at so far by ``scan`` (for the progress text).
        self.files_seen = 0
        self.root = self._make_node(None, self.roots)
        self.update_state(self.root)

    @property
    def num_panes(self) -> int:
        return len(self.roots)

    # -- building rows ------------------------------------------------------

    def _make_node(self, parent: Node | None, paths: list[str]) -> Node:
        node = Node(Node.ITEM, [Entry(p) for p in paths], parent)
        if parent is not None:
            parent.children.append(node)
        return node

    def update_state(self, node: Node) -> bool:
        """Fill in a row's per-pane details and overall state.

        Returns whether the row counts as a difference. This is the only
        place row details change, as in Meld's ``_update_item_state``.
        """
        opts = self.options
        files = [e.path for e in node.entries]

        def stat_or_none(fn, path):
            try:
                return fn(path)
            except OSError:
                return None

        stats = [stat_or_none(os.stat, f) for f in files]
        lstats = [stat_or_none(os.lstat, f) for f in files]
        symlinks = {i for i, s in enumerate(lstats) if s and stat.S_ISLNK(s.st_mode)}

        if all(stats):
            all_same = opts.compare(files)
            all_present_same = all_same
        else:
            present = [f for f, s in zip(files, stats) if s]
            all_same = Different
            all_present_same = opts.compare(present)

        if all_same in (Same, DodgySame):
            state = State.NORMAL
        elif all_same == SameFiltered:
            state = State.NOCHANGE
        elif all_present_same in (Same, SameFiltered, DodgySame):
            state = State.NEW
        elif FileError in (all_same, all_present_same):
            state = State.ERROR
        else:
            state = State.MODIFIED
        node.state = state

        any_dir = any(os.path.isdir(f) for f in files)
        for i, (entry, st) in enumerate(zip(node.entries, stats)):
            entry.is_dir = os.path.isdir(entry.path)
            if st is None:
                entry.state = State.NONEXIST
                entry.is_dir = any_dir
                entry.size, entry.mtime, entry.mode = -1, MISSING_TIMESTAMP, -1
                continue
            entry.state = state
            entry.size, entry.mtime, entry.mode = st.st_size, st.st_mtime, st.st_mode
            entry.text = None
            if i in symlinks:
                try:
                    entry.text = f"{os.path.basename(entry.path)} ⟶ {os.readlink(entry.path)}"
                except OSError:
                    pass
        return _different(state)

    # -- scanning -----------------------------------------------------------

    def _filter_on_state(self, roots: list[str], names: list[tuple[str, ...]]):
        """Keep only the rows whose state the status filters ask for.

        Port of ``DirDiff._filter_on_state``: folders are always kept (they
        are pruned later if they end up empty).
        """
        opts = self.options
        keep = []
        # Compare the contents of all the files of this folder together.
        listed = []
        for row in names:
            paths = [os.path.join(r, n) for r, n in zip(roots, row)]
            present = [os.path.exists(p) for p in paths]
            listed.append((row, paths, present))
        groups = [
            paths if all(present) else [p for p, ok in zip(paths, present) if ok]
            for _row, paths, present in listed
            if all(present) or present.count(True) > 1
        ]
        results = iter(compare_many(opts, groups))
        for row, paths, present in listed:
            if all(present):
                result = next(results)
                if result in (Same, DodgySame):
                    states = {State.NORMAL}
                elif result == SameFiltered:
                    states = {State.NOCHANGE}
                else:
                    states = {State.MODIFIED}
            elif present.count(True) > 1:
                # In a three-way comparison two panes can differ from each
                # other while the third has no file: both modified (1 -> 2)
                # and new (2 -> 3).
                result = next(results)
                if result in (Same, DodgySame, SameFiltered):
                    states = {State.NEW}
                else:
                    states = {State.NEW, State.MODIFIED}
            else:
                states = {State.NEW}
            all_folders = all(os.path.isdir(p) for p in paths)
            if states & set(opts.state_filters) or all_folders:
                keep.append(row)
        return keep

    def scan(self, node: Node | None = None) -> Iterator[str]:
        """Populate ``node`` (default: the root) and everything below it.

        A generator so a UI can run it in slices; each step yields a progress
        message. Folders are visited depth first, in sorted order.
        """
        opts = self.options
        start = node or self.root
        yield "Scanning"
        followed_symlinks: set[tuple[int, int]] = set()
        comparison_options = ComparisonOptions(
            ignore_case=opts.ignore_case, normalize_encoding=opts.normalize_encoding
        )
        todo = [start]
        prefix = len(self.roots[0]) + 1
        while todo:
            node = todo.pop()  # a stack: children are pushed in reverse order
            roots = [e.path for e in node.entries]
            if not any(os.path.isdir(r) for r in roots):
                continue
            yield f"Scanning {roots[0][prefix:] or '.'} · {self.files_seen:,} files"
            differences = False
            invalid: list[tuple[int, str]] = []

            dirs = CanonicalListing(self.num_panes, comparison_options)
            files = CanonicalListing(self.num_panes, comparison_options)

            for pane, root in enumerate(roots):
                if not os.path.isdir(root):
                    continue
                try:
                    names = os.listdir(root)
                except OSError as err:
                    self._add_error(node, err.strerror or str(err), pane)
                    differences = True
                    continue
                for f in opts.name_filters:
                    if f.active and f.filter is not None:
                        names = [n for n in names if f.filter.match(n) is None]

                for name in names:
                    try:
                        name.encode("utf8")
                    except UnicodeEncodeError:
                        bad = name.encode("utf8", "surrogatepass")
                        invalid.append((pane, bad.decode("utf8", "backslashreplace")))
                        continue
                    full = os.path.join(root, name)
                    try:
                        st = os.lstat(full)
                    except OSError as err:
                        self._add_error(node, f"{name}: {err.strerror or err}", pane)
                        continue
                    if stat.S_ISLNK(st.st_mode):
                        if opts.ignore_symlinks:
                            continue
                        key = (st.st_dev, st.st_ino)
                        if key in followed_symlinks:
                            continue
                        followed_symlinks.add(key)
                        try:
                            st = os.stat(full)
                            if stat.S_ISREG(st.st_mode):
                                files.add(pane, name)
                            elif stat.S_ISDIR(st.st_mode):
                                dirs.add(pane, name)
                        except OSError as err:
                            if err.errno == errno.ENOENT:
                                msg = name + ": Dangling symlink"
                            else:
                                msg = f"{name}: {err.strerror or err}"
                            self._add_error(node, msg, pane)
                            differences = True
                    elif stat.S_ISREG(st.st_mode):
                        files.add(pane, name)
                    elif stat.S_ISDIR(st.st_mode):
                        dirs.add(pane, name)

            for pane, name in invalid:
                self.problems.append(Problem("invalid-name", pane, roots[pane], name))
            for pane, f1, f2 in dirs.errors + files.errors:
                self.problems.append(Problem("shadowed", pane, roots[pane], f1, f2))
            for pane, name in dirs.whitespace + files.whitespace:
                self.problems.append(Problem("whitespace", pane, roots[pane], name))

            all_dirs = self._filter_on_state(roots, dirs.get())
            all_files = self._filter_on_state(roots, files.get())
            self.files_seen += len(all_files)

            if all_dirs or all_files:
                new_dirs = []
                for row in all_dirs:
                    child = self._make_node(node, [os.path.join(r, n) for r, n in zip(roots, row)])
                    differences |= self.update_state(child)
                    new_dirs.append(child)
                for row in all_files:
                    child = self._make_node(node, [os.path.join(r, n) for r, n in zip(roots, row)])
                    differences |= self.update_state(child)
                todo.extend(reversed(new_dirs))
            elif State.NORMAL in opts.state_filters or not all(os.path.isdir(r) for r in roots):
                self._add_empty(node)
            else:
                self._prune_empty(node)
            if differences:
                node.expand = True

        if start is self.root:
            self.update_state(self.root)
            dupes = {r for r in self.roots if self.roots.count(r) > 1}
            if dupes:
                self.problems.append(Problem("duplicate-folder", 0, sorted(dupes)[0]))

    def _add_empty(self, node: Node) -> None:
        marker = Node(Node.EMPTY, [Entry(e.path, State.EMPTY) for e in node.entries], node)
        marker.state = State.EMPTY
        marker.message = "empty folder"
        node.children.append(marker)

    def _add_error(self, node: Node, message: str, pane: int) -> None:
        entries = [Entry(e.path, State.NONEXIST) for e in node.entries]
        entries[pane].state = State.ERROR
        err = Node(Node.ERROR, entries, node)
        err.state = State.ERROR
        err.message = message
        err.pane = pane
        node.children.append(err)

    def _prune_empty(self, node: Node) -> None:
        """Drop a folder with nothing to show, and any ancestor left empty."""
        while not node.children:
            parent = node.parent
            if parent is None:
                self._add_empty(node)  # an empty tree: keep the root
                return
            parent.children.remove(node)
            node = parent

    # -- queries ------------------------------------------------------------

    def rows(self) -> Iterator[Node]:
        """All rows below the root, depth first (the root itself excluded)."""
        it = self.root.walk()
        next(it)
        yield from it

    def find(self, relative: str) -> Node | None:
        """The row for a ``/``-separated path relative to the roots."""
        node = self.root
        for part in [p for p in relative.split("/") if p]:
            node = next((c for c in node.children if c.kind == Node.ITEM and c.basename == part), None)
            if node is None:
                return None
        return node

    def identical(self) -> bool:
        """True if there is nothing different anywhere in the compared trees."""
        return not any(
            r.kind == Node.ERROR or (r.kind == Node.ITEM and _different(r.state))
            for r in self.rows()
        )
