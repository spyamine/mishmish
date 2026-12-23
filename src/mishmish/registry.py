"""Which project is which, on this computer.

A folder's path says where a project was last seen, not who it is. So each project has an identity: a random name that only
this computer's own list gives (`projects.json`, see homestore.py). A folder has it when its private mark, `private/here.json`,
is the very file that was made for it, in the very folder it was made in. A copy has neither, so it gets nothing.

A folder is one of these:

- **known**: it is where it was, and it is the same folder.
- **new**: nothing in it speaks of another project. It gets an identity the first time you work in it.
- **unsettled**: it was moved, copied or restored from a backup. It has no identity, so nothing that was asked, approved or
  linked elsewhere counts in it, until you say which one it is: `settle`.

What a project's files say about their identity is never believed. It only shows that there is something to ask you.
"""

from __future__ import annotations

import ctypes
import json
import os
import sqlite3
import struct
import sys
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from . import homestore
from .workspace import CONFIG_FILE, LOCAL_CONFIG_FILE, PRIVATE_DIR, Workspace, WorkspaceError, ensure_private_patterns

MARK = f"{PRIVATE_DIR}/here.json"
KNOWN, NEW, UNSETTLED = "known", "new", "unsettled"
MOVED, SEPARATE = "moved", "separate"  # what you can say about an unsettled one
UNLISTED = ("Which project this is can't be told or written down, so nothing may count on it. Look at this computer's list of projects, "
            "projects.json in {home}, and at the private folder in this one.")
ASK = ("This folder was moved, copied or restored, so what was approved or linked before doesn't count here yet. Say which it is, on "
       "this computer: mishmish garden moved (the same project, in a new place) or mishmish garden separate (a project of its own).")


class RegistryError(ValueError):
    pass


@dataclass(frozen=True)
class Place:
    state: str
    id: str = ""  # only when it is known
    was: tuple[str, ...] = ()  # when unsettled: whose files these may be, the most likely first


# ----------------------------------------------------------------------------- what a folder shows
def _print(root: Path) -> list | None:
    """What a copy of a project can't have too: the mark's number on this disk, when it was made there, and the number of the
    folder itself, since a copy can be made of hard links to the same files, but never to a folder. A Linux that doesn't tell when
    a file was made gives its last change instead. That is also when someone made such a copy, and then we ask."""
    try:
        mark, folder = (root / MARK).lstat(), root.stat()
    except OSError:
        return None
    born = (mark.st_birthtime if sys.platform == "darwin" else mark.st_ctime if os.name == "nt"
            else _born_on_linux(root / MARK) or mark.st_ctime_ns)
    return [mark.st_ino, born, folder.st_ino]


def _born_on_linux(path: Path) -> int:
    """When a file was made, in nanoseconds, or 0 when this system doesn't say. Python has no name for it on Linux, so this asks the
    C library's statx."""
    if sys.platform != "linux":
        return 0
    here, dont_follow, birth = -100, 0x100, 0x800  # AT_FDCWD, AT_SYMLINK_NOFOLLOW, STATX_BTIME
    answer = ctypes.create_string_buffer(256)
    try:
        if ctypes.CDLL(None).statx(here, os.fsencode(path), dont_follow, birth, answer):
            return 0
    except (OSError, AttributeError):  # an older C library
        return 0
    seconds, nanoseconds = struct.unpack_from("=qI", answer, 80)
    return seconds * 10**9 + nanoseconds if struct.unpack_from("=I", answer)[0] & birth else 0


def _same_folder(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _said(root: Path, name: str, *keys: str) -> str:
    try:
        found = json.loads((root / name).read_text(encoding="utf-8"))
        for key in keys:
            found = found[key]
        return found if isinstance(found, str) else ""
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def _store_says(root: Path) -> str:
    """Whose tasks these are. Read without changing or upgrading anything."""
    path = root / "tasks" / "tasks.sqlite3"
    if not path.is_file():
        return ""
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=10)) as db:
            row = db.execute("SELECT value FROM work_metadata WHERE key = 'project'").fetchone()
        return str(row[0]) if row else ""
    except sqlite3.Error:
        return ""  # no such table in an old one. One that can't be read can't be worked with either


def look(root: Path, book: dict | None = None) -> Place:
    """What this folder is. It changes nothing."""
    root = Path(root).resolve()
    known = (homestore.projects_book() if book is None else book).get("known") or {}
    mark, tasks_of = _print(root), _store_says(root)
    same = next((name for name, entry in known.items() if mark and entry.get("print") == mark), "")
    marked = _said(root, MARK, "project")
    if same and tasks_of in ("", same) and marked in ("", same) and (known[same]["path"] == str(root) or _same_folder(Path(known[same]["path"]), root)):
        return Place(KNOWN, same)  # the second: one folder that is reached by two names
    says = [same, marked or ("?" if mark else ""), tasks_of, _said(root, LOCAL_CONFIG_FILE, "owner", "project")]
    was = tuple(dict.fromkeys(name for name in says if name))
    return Place(UNSETTLED, was=was) if was else Place(NEW)


# ----------------------------------------------------------------------------- the identity
def _enter(book: dict, root: Path, project: str) -> str:
    """Write the mark and the entry. Called with the list locked."""
    ensure_private_patterns(root)
    path = root / MARK
    if path.parent.is_symlink():
        raise RegistryError("The private folder is a link to another place, so the mark can't be kept in it.")
    path.parent.mkdir(exist_ok=True)
    if path.is_symlink() or path.exists():
        path.unlink()  # never through a link, and always a new file, which no copy made before this is
    with open(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf-8") as handle:
        json.dump({"about": "Which project this is, for this computer only. A copy of this file means nothing.", "project": project}, handle)
    entries, now = book.setdefault("known", {}), time.time()
    entries[project] = {"since": now, **entries.get(project, {}), "path": str(root), "print": _print(root), "seen": now, "hidden": False}
    return project


def _set_aside_turns(root: Path, to: Path | None = None) -> None:
    """What an unfinished turn left is kept by path (knowledge_catalog.turns_dir). It must not be put into another project."""
    from .knowledge_catalog import turns_of

    before = turns_of(root)
    if before.is_dir():
        after = turns_of(to) if to else before.with_name(f"{before.name}-old-{uuid4().hex[:8]}")
        if not after.exists():
            os.replace(before, after)


def identity(ws: Workspace | Path) -> str:
    """The project's identity, or "" while nobody said which project this is. A new project gets one here."""
    root = (ws.root if isinstance(ws, Workspace) else Path(ws)).resolve()
    try:
        place = look(root)
        if place.state == UNSETTLED:  # or another process is writing it down right now
            with homestore.alone():
                place = look(root)
        if place.state != NEW or not (root / CONFIG_FILE).is_file():
            return place.id

        def change(book: dict) -> str:
            again = look(root, book)  # another process may have been first
            if again.state != NEW:
                return again.id
            if any(entry.get("path") == str(root) for entry in (book.get("known") or {}).values()):
                _set_aside_turns(root)  # another project was here
            return _enter(book, root, uuid4().hex)

        found = homestore.update_projects(change)
        from . import owner

        owner.bind(Workspace(root), found, only_new=True)  # accounts that were linked before projects had an identity
        return found
    except (OSError, ValueError, WorkspaceError):
        return ""  # it can't be told or written down, so nothing may count on it


def unsettled_name(root: Path | str) -> str:
    """What to call a folder nobody said the project of. It is no identity: nothing that lasts may be kept under it."""
    return f"unsettled:{root}"


def name(ws: Workspace) -> str:
    return identity(ws) or unsettled_name(ws.root)


def refusal(ws: Workspace) -> str:
    """Why nothing may be started or approved in this folder yet, or ""."""
    if identity(ws):
        return ""
    try:
        if look(ws.root).state == UNSETTLED:
            return ASK
    except (OSError, ValueError):
        pass
    return UNLISTED.format(home=homestore.home())


def seen(ws: Workspace) -> None:
    """You opened it just now. Its name is kept, to show it when its folder isn't there."""
    project = identity(ws)
    if not project:
        return
    name, emoji = ws.name, ws.emoji

    def change(book: dict) -> None:
        entry = book["known"][project]
        entry.update(seen=time.time(), name=name, emoji=emoji, hidden=False)

    homestore.update_projects(change)


def entries() -> dict[str, dict]:
    """Every project this computer knows, the last opened first."""
    known = homestore.projects_book().get("known") or {}
    return dict(sorted(known.items(), key=lambda pair: -float(pair[1].get("seen") or 0)))


def hide(project: str, hidden: bool = True) -> None:
    """Leave it out of the Garden. It stays the same project, and comes back when you open it."""
    def change(book: dict) -> None:
        if project not in (book.get("known") or {}):
            raise RegistryError("This computer doesn't know that project.")
        book["known"][project]["hidden"] = hidden

    homestore.update_projects(change)


# ----------------------------------------------------------------------------- your word about a folder that moved
def question(ws: Workspace) -> dict | None:
    """What there is to decide about this folder, or None. `can_move` is the project it may be."""
    place = look(ws.root)
    if place.state != UNSETTLED:
        return None
    known = entries()
    found = next((name for name in place.was if name in known), "")
    if not found:
        return {"can_move": None, "why": "This computer has no record of the project these files come from."}
    entry = known[found]
    there = look(Path(entry["path"]))
    about = {"id": found, "name": entry.get("name") or "", "folder": str(Path(entry["path"]).parent), "seen": entry.get("seen")}
    if there.id == found and Path(entry["path"]) != ws.root:
        return {"can_move": None, "copy_of": about, "why": f"{about['folder']} still has that project, so this is a copy of it."}
    return {"can_move": about, "why": f"It looks like the project that was in {about['folder']}."}


def settle(ws: Workspace, choice: str) -> str:
    """Your answer. Either way, what was approved before is asked again. Only the owner at this computer gets here."""
    from . import aliases, owner, policy
    from .tasks import Tasks

    if policy.from_a_turn():
        raise PermissionError("Only the owner says which project a folder is, never a brain or anything it starts.")
    asked = question(ws)
    if asked is None:
        raise RegistryError("This folder is settled: there is nothing to decide.")
    if choice not in (MOVED, SEPARATE):
        raise RegistryError(f"Choose {MOVED} or {SEPARATE}.")
    if choice == MOVED and not asked["can_move"]:
        raise RegistryError(f"{asked['why']} Keep it as a project of its own: mishmish garden {SEPARATE}")
    project = asked["can_move"]["id"] if choice == MOVED else uuid4().hex
    before = Path(entries()[project]["path"]) if choice == MOVED else None
    repaired = Tasks(ws).change_hands(project, before)  # first: if it can't be done, the folder stays unsettled
    if choice == SEPARATE:
        owner.forget_links(ws)
        ws.save_config({"safety": {"rules": []}})
    else:
        owner.bind(ws, project)

    def change(book: dict) -> bool:
        """Is what this computer keeps under the old path still this project's? Not when another one lives there by now."""
        others = [entry for name, entry in (book.get("known") or {}).items() if name != project and entry.get("path") == str(before)]
        its_own = before is not None and before != ws.root and not others and not (before / CONFIG_FILE).is_file()
        _set_aside_turns(ws.root)
        if its_own:
            _set_aside_turns(before, ws.root)
        _enter(book, ws.root, project)
        return its_own

    if homestore.update_projects(change):
        aliases.follow(before, ws.root)
    seen(ws)
    again = "Checks and missions you had approved wait for your approval again."
    if choice == SEPARATE:
        return f"This is a project of its own now. Chat accounts linked to you, and what was always allowed, start empty. {again}"
    return f"It is the same project, in its new place. {again}" + ("" if repaired else (
        " Git couldn't reconnect the separate copies of its tasks: see `git worktree repair`."))
