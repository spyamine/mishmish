"""What in this mishmish is about you, whether git has it, and moving it off git when you want.

New mishmishes keep USER.md, PREFERENCES.md and the daily notes on this computer. Older ones may have them in git. For those
this module only looks, until you choose, one step at a time:

1. `report`   says what is where. It changes nothing.
2. `copy`     copies what you name into private/, which git ignores, with a backup. The old file stays in use.
3. `use`      after you looked at the copy: from now on the private one is read and written.
4. `restore`  goes back to the old file.

The old file is never changed or deleted, and nothing here runs a git command that changes anything: what git already has
stays in its history, and only you can stop tracking it (the report says how).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import uuid
from pathlib import Path

from . import gitsetup
from .workspace import MOVED_FILE, PERSONAL_PATTERNS, PRIVATE_DIR, Workspace

NAMES = tuple(pattern.rstrip("/") for pattern in PERSONAL_PATTERNS)
BACKUPS = f"{PRIVATE_DIR}/backups"
COPIED, IN_USE = "copied", "in use"
ABOUT = {  # everything a mishmish keeps, and whom it is about
    "USER.md": "you", "PREFERENCES.md": "you", "memory": "you and the project",
    "MEMORY.md": "the project", "TOOLS.md": "the project", "experience": "the project",
    "sessions": "this computer", "inbox": "this computer", "tasks": "this computer", "experience/private": "you",
}


class Conflict(ValueError):
    """Going on would lose or hide something newer."""


# ----------------------------------------------------------------------------- looking
def _files(path: Path) -> dict[str, str]:
    """Every file under `path` and what's in it, by relative name ("" for a file itself). Links are never followed."""
    if path.is_symlink():
        raise Conflict(f"{path.name} is a link to somewhere else, so it is left alone.")
    if path.is_file():
        return {"": hashlib.sha256(path.read_bytes()).hexdigest()}
    found = {}
    for item in sorted(path.rglob("*")) if path.is_dir() else ():
        if item.is_symlink():
            raise Conflict(f"{path.name}/{item.relative_to(path).as_posix()} is a link to somewhere else, so nothing was copied.")
        if item.is_file():
            found[item.relative_to(path).as_posix()] = hashlib.sha256(item.read_bytes()).hexdigest()
    return found


def _name(name: object) -> str:
    name = str(name or "").strip().rstrip("/")
    if name not in NAMES:
        raise ValueError(f"Choose one of: {', '.join(NAMES)}.")
    return name


def _git_state(ws: Workspace, root: Path | None, name: str, names: list[str]) -> tuple[str, int]:
    """How git sees it, and how many of its files git already has."""
    if root is None:
        return "no git", 0
    rel = (ws.root.resolve() / name).relative_to(root).as_posix()
    has = len(gitsetup.tracked(root, rel))
    if has:
        return ("tracked" if has >= len(names) else "mixed"), has
    sample = f"{rel}/{names[0]}" if names and names[0] else rel
    return ("ignored" if gitsetup.is_ignored(root, sample) else "not committed yet"), 0


def report(ws: Workspace) -> list[dict]:
    """One row for each kind of thing a mishmish keeps. Changes nothing."""
    root, moved, rows = gitsetup.git_root(ws.project_root), ws.moved(), []
    for name, about in ABOUT.items():
        path, problem = ws.root / name, None
        try:
            files = _files(path)
        except Conflict as e:
            files, problem = {}, str(e)
        if name == "experience":
            files = {key: value for key, value in files.items() if not key.startswith("private/")}
        if not files and not problem and name not in moved:
            continue
        git, tracked = _git_state(ws, root, name, list(files))
        entry = moved.get(name) if isinstance(moved.get(name), dict) else {}
        state = entry.get("state")
        if state == IN_USE and files and files != entry.get("source"):
            problem = f"{name} changed after you moved it. The private copy is the one in use: check the old file for anything new."
        rows.append({"name": name, "about": about, "git": git, "files": len(files), "tracked": tracked, "state": state,
                     "movable": name in NAMES, "problem": problem})
    return rows


def exposed(ws: Workspace) -> list[dict]:
    """What is about you and in git, or would be at the next commit."""
    return [row for row in report(ws) if row["movable"] and
            (row["git"] in ("tracked", "mixed") or (row["git"] == "not committed yet" and row["state"] != IN_USE))]


def untrack_hint(ws: Workspace, name: str) -> str:
    root = gitsetup.git_root(ws.project_root)
    rel = (ws.root.resolve() / name).relative_to(root).as_posix() if root else name
    return (f"Git still has the old {name}, and anyone with the repository can read it. To stop tracking it, yourself: "
            f"git rm -r --cached {rel}  and commit. Older commits keep it.")


def text(ws: Workspace) -> str:
    lines = []
    for row in report(ws):
        tracked = f" ({row['tracked']} of {row['files']} in git)" if row["git"] == "mixed" else ""
        state = {COPIED: " · copied to private/, not in use yet", IN_USE: " · private copy in use"}.get(row["state"], "")
        lines.append(f"  {row['name']} · about {row['about']} · {row['git']}{tracked}{state}")
        if row["problem"]:
            lines.append(f"    ⚠ {row['problem']}")
        elif row["state"] == IN_USE and row["tracked"]:
            lines.append(f"    ⚠ {untrack_hint(ws, row['name'])}")
    return "\n".join(lines) or "  Nothing yet."


# ----------------------------------------------------------------------------- changing, only when you say so
def _save(ws: Workspace, name: str, entry: dict | None) -> None:
    moved = ws.moved()
    moved.pop(name, None)
    if entry is not None:
        moved[name] = entry
    path = ws.root / MOVED_FILE
    temp = path.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
    temp.write_text(json.dumps(moved, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)


def _private(ws: Workspace) -> Path:
    folder = ws.root / PRIVATE_DIR
    if folder.is_symlink():
        raise Conflict("private/ is a link to somewhere else, so nothing is copied there.")
    ws.ensure_private_patterns()
    folder.mkdir(exist_ok=True)
    root = gitsetup.git_root(ws.project_root)
    if root and not gitsetup.is_ignored(root, (folder.resolve() / "x").relative_to(root).as_posix()):
        raise Conflict("Git doesn't ignore .mishmish/private/ (another rule brings it back), so nothing was copied there. See: "
                       "git check-ignore -v .mishmish/private/x")
    return folder


def _copy(source: Path, target: Path, expected: dict) -> None:
    """All of it, checked, or nothing at all."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.parent / f".{target.name}.{uuid.uuid4().hex[:8]}.part"
    try:
        shutil.copytree(source, part) if source.is_dir() else shutil.copy2(source, part)
        if _files(part) != expected:
            raise Conflict(f"{source.name} changed while it was being copied. Nothing was changed: try again.")
        if target.exists():
            raise Conflict(f"{target.name} is already there.")
        os.replace(part, target)
    finally:
        if part.is_dir():
            shutil.rmtree(part, ignore_errors=True)
        else:
            part.unlink(missing_ok=True)


def _keep(ws: Workspace, path: Path, name: str, expected: dict) -> str:
    """A backup of `path` as it is now. Backups are never replaced or cleaned up."""
    stamp = f"{dt.datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
    _copy(path, ws.root / BACKUPS / stamp / name, expected)
    return f"{BACKUPS}/{stamp}/{name}"


def _entry(ws: Workspace, name: str) -> dict:
    entry = ws.moved().get(name)
    return entry if isinstance(entry, dict) and isinstance(entry.get("source"), dict) else {}


def copy(ws: Workspace, name: object) -> str:
    """Step one. The old file stays in use, and stays as it is."""
    name = _name(name)
    entry, source = _entry(ws, name), ws.root / name
    if entry.get("state") == IN_USE:
        return f"{name} was moved already, and the private copy is in use."
    now = _files(source)
    if not now:
        raise ValueError(f"There is no {name} to copy yet.")
    target = _private(ws) / name
    there = _files(target)
    if there and there != now:
        if there != entry.get("source"):
            raise Conflict(f"private/{name} has text of its own that isn't in {name}. Nothing was changed. "
                           "Put what you want to keep in one of them, and remove the other yourself.")
        shutil.move(str(target), str(_shelf(ws, name)))  # our own earlier copy, untouched since: kept as a backup
        there = {}
    if not there:
        backup = _keep(ws, source, name, now)
        _copy(source, target, now)
    elif entry:
        return f"{name} is already copied to private/, and nothing changed since. Look at it, then: mishmish privacy use {name}"
    else:
        backup = _keep(ws, source, name, now)
    _save(ws, name, {"state": COPIED, "source": now, "backup": backup})
    return f"Copied {name} to private/{name}. The old one is still in use. Look at the copy, then: mishmish privacy use {name}"


def _shelf(ws: Workspace, name: str) -> Path:
    shelf = ws.root / BACKUPS / f"{dt.datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}" / name
    shelf.parent.mkdir(parents=True, exist_ok=True)
    return shelf


def use(ws: Workspace, name: object) -> str:
    """Step two, after you looked: the private copy is read and written from now on."""
    name = _name(name)
    entry = _entry(ws, name)
    if not entry:
        raise ValueError(f"Copy it first: mishmish privacy copy {name}")
    if entry["state"] != IN_USE:
        there = _files(_private(ws) / name)
        if not there:
            raise Conflict(f"private/{name} is gone. Copy it again: mishmish privacy copy {name}")
        if _files(ws.root / name) != entry["source"]:
            raise Conflict(f"{name} changed since you copied it. Copy it again: mishmish privacy copy {name}")
        _ignore(ws, name)
        _save(ws, name, {**entry, "state": IN_USE, "copy": there})
    said = f"private/{name} is in use now. It stays on this computer."
    root = gitsetup.git_root(ws.project_root)
    if root and gitsetup.tracked(root, (ws.root.resolve() / name).relative_to(root).as_posix()):
        said += "\n" + untrack_hint(ws, name)
    return said


def _ignore(ws: Workspace, name: str) -> None:
    """The old place too, so git doesn't pick it up if it never had it."""
    pattern = next(p for p in PERSONAL_PATTERNS if p.rstrip("/") == name)
    path = ws.root / ".gitignore"
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    if pattern not in {line.strip() for line in existing.splitlines()}:
        path.write_text(existing.rstrip("\n") + ("\n" if existing else "") + pattern + "\n", encoding="utf-8")


def restore(ws: Workspace, name: object, *, set_aside_newer: bool = False) -> str:
    """Back to the old file. What you wrote in the private copy since then is never dropped without a word."""
    name = _name(name)
    entry = _entry(ws, name)
    if not entry:
        raise ValueError(f"{name} was never moved.")
    target, source, backup = ws.root / PRIVATE_DIR / name, ws.root / name, ws.root / str(entry.get("backup") or "")
    there, old = _files(target), _files(source)
    if there and there != entry.get("copy", entry["source"]) and not set_aside_newer:
        raise Conflict(f"private/{name} has newer text than the old file. Copy what you need out of it first, or set it aside as a "
                       f"backup: mishmish privacy restore {name} --set-aside")
    if old and old != entry["source"] and not set_aside_newer:
        raise Conflict(f"The old {name} changed since you moved it, so check that it is the one you want. Then: "
                       f"mishmish privacy restore {name} --set-aside")
    if not old:
        kept = ws.root / BACKUPS
        if not backup.resolve().is_relative_to(kept.resolve()) or _files(backup) != entry["source"]:
            raise Conflict(f"The backup of {name} is missing or was changed, so nothing was restored.")
        _copy(backup, source, entry["source"])
    _save(ws, name, None)
    if not there:
        return f"{name} is back in its usual place."
    shelf = _shelf(ws, name)
    shutil.move(str(target), str(shelf))
    return f"{name} is back in its usual place. The private copy is kept in {shelf.relative_to(ws.root).as_posix()}."
