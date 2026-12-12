"""Version control view model: a repository folder as a tree of states.

A port of ``_search_recursively_iter`` and ``run_diff`` in Meld's ``vcview.py``
without GTK. Listing the files and their states is Meld's own ``vc`` code
(``qmeld/_vendor/meld/vc``), which runs the version control program.
"""
from __future__ import annotations

import os
import stat
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from qmeld._vendor.meld.vc import _vc
from qmeld._vendor.meld.vc import git as git_vc
from qmeld.dirtree import Entry, Node, State

#: Version control systems qmeld knows, in the order they are tried.
VC_CLASSES = (git_vc.Vc,)

#: The status filters of Meld's version control view and what each one lets
#: through. ``flatten`` is not a filter but a layout: no folders, all files
#: listed directly under the root.
STATE_FILTERS: dict[str, Callable | None] = {
    "flatten": None,
    "modified": _vc.Entry.is_modified,
    "normal": _vc.Entry.is_normal,
    "unknown": _vc.Entry.is_nonvc,
    "ignored": _vc.Entry.is_ignored,
}

DEFAULT_FILTERS = frozenset({"flatten", "modified"})


def find_vcs(path: str) -> list[type[_vc.Vc]]:
    """The version control systems whose repository contains ``path``."""
    found = []
    for cls in VC_CLASSES:
        root, _location = cls.is_in_repo(path)
        if root is not None and cls.is_installed():
            found.append(cls)
    return found


def _entry(path: str, state: int, is_dir: bool, meta: str = "") -> Entry:
    return Entry(path, State(state), is_dir, meta=meta)


class VcComparison:
    def __init__(self, vc: _vc.Vc, filters=DEFAULT_FILTERS):
        self.vc = vc
        self.filters = frozenset(filters)
        self.location = os.path.abspath(vc.location)
        self.root = Node(Node.ITEM, [_entry(self.location, _vc.STATE_NORMAL, True)])

    @property
    def flattened(self) -> bool:
        return "flatten" in self.filters

    def _make(self, parent: Node, e: _vc.Entry) -> Node:
        entry = _entry(e.path, e.state, e.isdir, e.options or "")
        node = Node(Node.ITEM, [entry], parent)
        node.state = entry.state
        parent.children.append(node)
        return node

    def scan(self, refresh: bool = True) -> Iterator[str]:
        """Fill the tree; a generator so a UI can run it in slices."""
        yield "Scanning repository"
        if refresh:
            # Meld's Vc keeps the "Staged" notes across refreshes; a view
            # that starts again from scratch must not.
            self.vc._tree_meta_cache.clear()
            self.vc.refresh_vc_state()
        self.root.children.clear()
        prefix = len(self.location) + 1
        followed: set[tuple[int, int]] = set()
        active = [STATE_FILTERS[k] for k in self.filters if STATE_FILTERS.get(k)]
        todo: list[tuple[Node, str]] = [(self.root, self.location)]
        while todo:
            node, path = todo.pop()
            yield f"Scanning {path[prefix:]}"
            entries = [e for e in self.vc.get_entries(path) if any(f(e) for f in active)]
            entries.sort(key=lambda e: e.name)
            entries.sort(key=lambda e: not e.isdir)
            subfolders: list[tuple[Node, str]] = []
            for e in entries:
                if e.isdir and e.is_present():
                    try:
                        st = os.lstat(e.path)
                    except OSError as err:
                        self._add_error(node, f"{e.path!r}: {err.strerror}")
                        continue
                    if stat.S_ISLNK(st.st_mode):
                        key = (st.st_dev, st.st_ino)
                        if key in followed:
                            continue
                        followed.add(key)
                    if self.flattened:
                        if e.state != _vc.STATE_IGNORED:
                            # A changed folder is listed itself, then its contents.
                            if e.state != _vc.STATE_NORMAL:
                                self._make(self.root, e)
                            subfolders.append((self.root, e.path))
                        continue
                child = self._make(node, e)
                if e.isdir and e.state != _vc.STATE_IGNORED:
                    subfolders.append((child, e.path))
            if not self.flattened:
                if not entries:
                    marker = Node(Node.EMPTY, [Entry(path, State.EMPTY)], node)
                    marker.state = State.EMPTY
                    marker.message = "(Empty)"
                    node.children.append(marker)
                elif any(e.state != _vc.STATE_NORMAL for e in entries):
                    node.expand = True
            todo.extend(reversed(subfolders))

    def _add_error(self, node: Node, message: str) -> None:
        err = Node(Node.ERROR, [Entry(node.entries[0].path, State.ERROR)], node)
        err.state = State.ERROR
        err.message = message
        node.children.append(err)

    def rows(self) -> Iterator[Node]:
        it = self.root.walk()
        next(it)
        yield from it

    def find(self, path: str) -> Node | None:
        for n in self.rows():
            if n.kind == Node.ITEM and os.path.normcase(n.entries[0].path) == os.path.normcase(path):
                return n
        return None


@dataclass
class DiffPlan:
    """What to open for "compare" on one file."""

    paths: list[str]
    labels: list[str | None]
    title: str
    #: Temporary files made for the comparison (to delete afterwards).
    temps: list[str] = field(default_factory=list)
    #: For a conflict, where the merge result (middle pane) is saved.
    merge_output: str | None = None
    #: The working file this plan was made for (set by whoever opens it).
    source: str = ""


def prepare_diff(
    vc: _vc.Vc,
    path: str,
    merge_order: str = "local-merge-remote",
    left_is_local: bool = True,
) -> DiffPlan:
    """Port of the file branch of ``VcView.run_diff``."""
    basename = os.path.basename(path)
    entry = vc.get_entry(path)
    if entry and entry.state == _vc.STATE_CONFLICT and hasattr(vc, "get_path_for_conflict"):
        if merge_order == "local-merge-remote":
            conflicts = (_vc.CONFLICT_THIS, _vc.CONFLICT_MERGED, _vc.CONFLICT_OTHER)
            labels = [f"{basename} — local", None, f"{basename} — remote"]
            title = f"{basename} (local, merge, remote)"
        else:
            conflicts = (_vc.CONFLICT_OTHER, _vc.CONFLICT_MERGED, _vc.CONFLICT_THIS)
            labels = [f"{basename} — remote", None, f"{basename} — local"]
            title = f"{basename} (remote, merge, local)"
        got = [vc.get_path_for_conflict(path, conflict=c) for c in conflicts]
        paths = [p for p, _is_temp in got]
        temps = [p for p, is_temp in got if is_temp]
        # The middle pane starts from a temporary re-merge (the base shows
        # where the sides conflict) but saves into the working file.
        return DiffPlan(paths, labels, title, temps, merge_output=path)
    repo_label = f"{basename} — repository"
    repo_copy = vc.get_path_for_repo_file(path)
    if left_is_local:
        return DiffPlan([path, repo_copy], [None, repo_label], f"{basename} (working, repository)", [repo_copy])
    return DiffPlan([repo_copy, path], [repo_label, None], f"{basename} (repository, working)", [repo_copy])
