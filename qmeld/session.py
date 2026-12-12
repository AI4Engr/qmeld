"""Saved comparison sessions: what was open, to open again later.

A session is a small JSON file (``.qmeld``) that lists the comparisons (files,
folders, repositories) and what counted as a difference. It holds paths and
options only, never the contents of any file, so it can sit in a repository.
Paths are written relative to the session file where that is possible, so a
checkout moved to another place or computer still finds them.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from qmeld.model import SPACE_MODES, CompareOptions

VERSION = 1
SUFFIX = ".qmeld"
KINDS = ("file", "folder", "repository")
#: The folder options a session records (the filter lists stay a personal setting).
FOLDER_FLAGS = ("ignore_case", "ignore_symlinks", "shallow_comparison", "ignore_blank_lines")
STATUS_KINDS = ("same", "modified", "new")


class SessionError(ValueError):
    """The file is not a usable session."""


@dataclass
class Item:
    kind: str
    paths: list[str]
    #: Folder comparisons: the flags above and the status filters shown.
    folder: dict = field(default_factory=dict)


@dataclass
class Session:
    items: list[Item] = field(default_factory=list)
    options: CompareOptions = field(default_factory=CompareOptions)


def _relative(path: str, base: str) -> str:
    try:
        return os.path.relpath(path, base).replace(os.sep, "/")
    except ValueError:  # another drive: no relative form
        return path.replace(os.sep, "/")


def save_session(path: str, session: Session) -> None:
    base = os.path.dirname(os.path.abspath(path))
    data = {
        "version": VERSION,
        "options": {
            "ignore_space": session.options.space,
            "ignore_case": session.options.ignore_case,
            "ignore_blank_lines": session.options.ignore_blank_lines,
        },
        "comparisons": [
            {
                "kind": item.kind,
                "paths": [_relative(os.path.abspath(p), base) for p in item.paths],
                **({"folder": item.folder} if item.folder else {}),
            }
            for item in session.items
        ],
    }
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def load_session(path: str) -> Session:
    """Read a session. Raises OSError if unreadable, SessionError if not valid."""
    with open(path, "rb") as f:
        raw = f.read()
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError) as err:
        raise SessionError(f"not a qmeld session file ({err})") from err
    if not isinstance(data, dict) or not isinstance(data.get("comparisons"), list):
        raise SessionError("not a qmeld session file")
    version = data.get("version", 1)
    if not isinstance(version, int) or version > VERSION:
        raise SessionError(f"made by a newer qmeld (session version {version})")
    base = os.path.dirname(os.path.abspath(path))
    opts = data.get("options") if isinstance(data.get("options"), dict) else {}
    space = opts.get("ignore_space", "none")
    session = Session(
        options=CompareOptions(
            space if space in SPACE_MODES else "none",
            bool(opts.get("ignore_case", False)),
            bool(opts.get("ignore_blank_lines", False)),
        )
    )
    for entry in data["comparisons"]:
        if not isinstance(entry, dict):
            raise SessionError("a comparison entry is not an object")
        kind, paths = entry.get("kind"), entry.get("paths")
        count = {"file": (2, 3), "folder": (2, 3), "repository": (1, 1)}.get(kind)
        if (
            count is None
            or not isinstance(paths, list)
            or not all(isinstance(p, str) and p for p in paths)
            or not count[0] <= len(paths) <= count[1]
        ):
            raise SessionError(f"bad comparison entry: {entry!r}"[:200])
        folder = entry.get("folder") if isinstance(entry.get("folder"), dict) else {}
        clean = {k: bool(folder[k]) for k in FOLDER_FLAGS if k in folder}
        if isinstance(folder.get("status"), list):
            clean["status"] = [k for k in folder["status"] if k in STATUS_KINDS]
        resolved = [os.path.normpath(os.path.join(base, p)) for p in paths]
        session.items.append(Item(kind, resolved, clean))
    return session
