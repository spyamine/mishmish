"""What in this mishmish is about you, whether git has it, and moving it off git when you want.

New mishmishes keep USER.md, PREFERENCES.md and the daily notes on this computer. Older ones may have them in git. For those
this module only looks, until you choose, one step at a time:

1. `report`   says what is where. It changes nothing.
2. `copy`     copies what you name into private/, which git ignores, with a backup. The old file stays in use.
3. `use`      after you looked at the copy: from now on the private one is read and written.
4. `restore`  goes back to the old file.

The old file is never changed or deleted, and nothing here runs a git command that changes anything: what git already has
stays in its history, and only you can stop tracking it (the report says how).

None of that has to happen first for new text to stay here. Everything the mishmish writes about you goes where `place` says:
the usual file if git ignores it and doesn't have it, else a second part in private/added/, read together with the old one.
If neither is private, nothing is written. `Watch` does the same for what a brain writes with tools of its own.
"""

from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import json
import os
import shutil
import subprocess
import threading
import uuid
from pathlib import Path

from . import gitsetup
from .workspace import ADDED_DIR, MOVED_FILE, PERSONAL_PATTERNS, PRIVATE_DIR, Workspace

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


class NotPrivate(ValueError):
    """There is no place for this that stays on this computer, so it wasn't written."""


# ----------------------------------------------------------------------------- where new text goes
def _ask_git(root: Path, *args: str, ok: tuple[int, ...] = (0,)) -> str:
    """What git says, or an OSError when it can't: no answer is never taken for a good one."""
    try:
        proc = gitsetup._git(root, *args)
    except subprocess.SubprocessError as e:
        raise OSError(str(e)) from None
    if proc.returncode not in ok:
        raise OSError(proc.stderr.strip()[:200] or f"git stopped with {proc.returncode}")
    return proc.stdout


def travels(ws: Workspace, *names: str) -> dict[str, str]:
    """Which of these (relative to the workspace) git has or would take, and why. Without git, the rules it will find in
    .mishmish/.gitignore one day are what counts."""
    found = {}
    for name in names:
        path = ws.root / name
        if any(p.is_symlink() for p in (path, *path.parents) if p != ws.root and p.is_relative_to(ws.root)):
            found[name] = "it is a link to somewhere else"
    asked = [name for name in names if name not in found]
    if not asked:
        return found
    root = gitsetup.git_root(ws.root)
    if root is None:
        if shutil.which("git") and any((folder / ".git").is_file() or (folder / ".git" / "HEAD").exists()
                                         for folder in (ws.root, *ws.root.parents)):
            return {**found, **{name: "git can't say whether it has it" for name in asked}}
        try:
            rules = {line.strip() for line in (ws.root / ".gitignore").read_text(encoding="utf-8").splitlines()}
        except OSError:
            rules = set()
        covered = lambda name: any(name == rule or (rule.endswith("/") and name.startswith(rule)) for rule in rules)  # noqa: E731
        return {**found, **{name: "git would take it" for name in asked if not covered(name)}}
    rel = {(ws.root / name).relative_to(root).as_posix(): name for name in asked}
    try:
        has = set(_ask_git(root, "--literal-pathspecs", "ls-files", "-z", "--", *rel).split("\0"))
        ignored = set(_ask_git(root, "-c", "core.quotePath=false", "check-ignore", "--no-index", "--", *rel, ok=(0, 1)).splitlines())
    except OSError as e:
        return {**found, **{name: f"git can't say whether it has it ({e})" for name in asked}}
    for path, name in rel.items():
        if path in has:
            found[name] = "git has it"
        elif path not in ignored:
            found[name] = "git would take it"
    return found


def place(ws: Workspace, name: str) -> Path:
    """The file new text for this personal one goes to, checked with git each time. Raises NotPrivate rather than guess."""
    usual, added = ws.personal_path(name), ws.added_path(name)
    if not added.is_file() and not travels(ws, usual.relative_to(ws.root).as_posix()):  # once there is a second part, it's the one
        usual.parent.mkdir(parents=True, exist_ok=True)
        return usual
    ws.ensure_private_patterns()
    why = travels(ws, f"{ADDED_DIR}/{name}").get(f"{ADDED_DIR}/{name}")
    if why:
        raise NotPrivate(f"{name} has no private place to be written in, so nothing was written: .mishmish/{ADDED_DIR}/{name} can't be "
                         f"used, because {why}. See: mishmish privacy")
    added.parent.mkdir(parents=True, exist_ok=True)
    return added


def keep_here(ws: Workspace, path: Path) -> None:
    """For private files with a place of their own, such as lessons: stop if git has this one or would take it."""
    ws.ensure_private_patterns()
    name = path.relative_to(ws.root).as_posix()
    why = travels(ws, name).get(name)
    if why:
        raise NotPrivate(f"{name} must stay private, and {why}, so nothing was written. See: mishmish git")


def _personal_name(ws: Workspace, path: Path) -> str | None:
    """"USER.md", "memory/2026-12-17.md"…, when that is the old place of a personal file."""
    try:
        name = Path(os.path.abspath(path)).relative_to(ws.root).as_posix()
    except ValueError:
        return None
    first = name.split("/")[0]
    return name if any(first == p.rstrip("/") and (p.endswith("/") or name == p) for p in PERSONAL_PATTERNS) else None


def _today(ws: Workspace) -> str:
    return f"memory/{ws.daily_note_path().name}"


def apart(ws: Workspace) -> dict[str, str]:
    """Personal files that get their new text elsewhere, and where. For the instructions a brain gets."""
    names = {name: ws.personal_path(name).relative_to(ws.root).as_posix() for name in (*(p for p in PERSONAL_PATTERNS if not p.endswith("/")), _today(ws))}
    exposed = travels(ws, *names.values())
    return {name: f"{ADDED_DIR}/{name}" for name, usual in names.items() if usual in exposed or ws.added_path(name).is_file()}


def refuse_old_place(ws: Workspace, path: Path) -> None:
    """For the file tools: new text never goes into a personal file that git has or would take."""
    for candidate in dict.fromkeys((path, path.resolve())):
        name = _personal_name(ws, candidate)
        if name and ws.personal_path(name) == ws.root / name and name in travels(ws, name):
            target = place(ws, name).relative_to(ws.root).as_posix()
            raise NotPrivate(f"{name} is about your human and git has it, or would take it, so it is only read now. Nothing was "
                             f"written. Put the new text in {target} ({ws.root / target}): both are read together.")


# ----------------------------------------------------------------------------- what a brain writes with its own tools
_sweeping = threading.Lock()


class Watch:
    """Claude Code, Codex and the shell write files without asking us. Made before a turn, `finish` looks afterwards: new text
    in a personal file that git has, or would take, moves to private/added/ and the file is as before, with a backup of what
    was there. What git itself put there (a pull, a checkout) is left alone, and so are lines that were only removed."""

    def __init__(self, ws: Workspace):
        self.ws = ws
        self.before = {name: (ws.root / name).read_bytes() for name in self._exposed()}
        self.committed = self._committed(*self.before)
        self.moves = len(self._head_moves())

    def _exposed(self) -> list[str]:
        root, names = self.ws.root, []
        for pattern in PERSONAL_PATTERNS:
            path = root / pattern.rstrip("/")
            files = sorted(path.rglob("*")) if path.is_dir() and not path.is_symlink() else [path]
            names += [p.relative_to(root).as_posix() for p in files if p.is_file() and not p.is_symlink()]
        found = travels(self.ws, *names) if names else {}
        return [name for name in names if name in found]

    def _git(self, *args: str, names: tuple[str, ...]) -> str:
        """About these files, or "" where there is no git, or no commit yet."""
        root = gitsetup.git_root(self.ws.root)
        if root is None or not names:
            return ""
        try:
            return _ask_git(root, "--literal-pathspecs", *args, "--", *((self.ws.root / name).relative_to(root).as_posix() for name in names))
        except OSError:
            return ""

    def _changed(self, *against: str, name: str) -> str:
        """Like `_git("diff")`, but no answer is an OSError: it must never pass for "nothing changed"."""
        root = gitsetup.git_root(self.ws.root)
        rel = (self.ws.root / name).relative_to(root).as_posix() if root else ""
        return _ask_git(root, "--literal-pathspecs", "diff", "--name-only", *against, "--", rel) if root else ""

    def _head_moves(self) -> list[tuple[str, str]]:
        """Every move of HEAD, newest first: (commit, what moved it)."""
        root = gitsetup.git_root(self.ws.root)
        if root is None:
            return []
        try:
            return [tuple(line.split(" ", 1)) for line in _ask_git(root, "reflog", "--format=%H %gs").splitlines() if " " in line]
        except OSError:
            return []  # no commit yet

    def _committed_here(self, name: str) -> bool:
        """Did a commit made on this computer during the turn take it? A pull moves HEAD too, and brings what others wrote."""
        root, moves = gitsetup.git_root(self.ws.root), self._head_moves()
        made = [commit for commit, how in moves[:len(moves) - self.moves] if how.startswith("commit")]
        rel = (self.ws.root / name).relative_to(root).as_posix() if made else ""
        return any(_ask_git(root, "--literal-pathspecs", "diff-tree", "--root", "--no-commit-id", "--name-only", "-r", commit, "--", rel)
                   for commit in made)

    def _committed(self, *names: str) -> dict[str, str]:
        """The committed version of each, so that a file git changed can be told from one a brain wrote in. What is only
        staged doesn't count: a brain can do that too."""
        found = {}
        for name in names:
            row = self._git("ls-tree", "-z", "HEAD", names=(name,)).split("\0")[0]
            if "\t" in row:
                found[name] = row.split("\t")[0].split()[2]
        return found

    def _earlier(self, name: str) -> bytes | None:
        """What the file goes back to: how it was, or the committed version if that changed meanwhile."""
        now = self._committed(name).get(name)
        if now is None or now == self.committed.get(name):
            return self.before.get(name)
        return subprocess.run(["git", "-C", str(self.ws.root), "cat-file", "blob", now], capture_output=True, timeout=30, check=True).stdout

    def finish(self) -> list[str]:
        """Plain lines saying what was moved."""
        said, gone = [], []
        with _sweeping:
            for name in self._exposed():
                path = self.ws.root / name
                now = path.read_bytes()
                if now == self.before.get(name):
                    continue
                if self._committed(name) and not self._changed("HEAD", name=name):
                    if self._committed_here(name):
                        gone.append(name)
                    continue  # else a pull or a checkout: it is as committed
                earlier = self._earlier(name)
                new = _new_lines(as_text(earlier), as_text(now))
                if not new.strip():
                    continue
                target = place(self.ws, name)
                _keep(self.ws, path, name, _files(path))
                append(target, new)
                if earlier is None:
                    path.unlink()
                else:
                    path.write_bytes(earlier)
                staged = self._changed(name=name)  # what is staged isn't what the file says any more
                said.append(f"{name} → {target.relative_to(self.ws.root).as_posix()}" + (
                    f" (it was staged too. To take it out of the next commit: git restore --staged {staged.strip()})" if staged else ""))
        if gone:
            raise NotPrivate(f"a commit made just now has what is new about you in {', '.join(gone)}. Take it out before you push."
                             + (f" Kept on this computer: {', '.join(said)}." if said else ""))
        return said


def as_text(data: bytes | None) -> str:
    """Bytes of a file as text, with the line endings every reader gets. Windows would double its own when this is written again."""
    return (data or b"").decode("utf-8", "replace").replace("\r\n", "\n")


def _new_lines(before: str, now: str) -> str:
    old, new = before.splitlines(), now.splitlines()
    changes = difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
    return "\n".join(line for tag, _, _, start, end in changes if tag in ("insert", "replace") for line in new[start:end])


def append(path: Path, text: str) -> None:
    """After what is there, with an empty line between."""
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    sep = "" if not existing or existing.endswith("\n\n") else ("\n" if existing.endswith("\n") else "\n\n")
    path.write_text(existing + sep + text.strip("\n").rstrip() + "\n", encoding="utf-8")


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


def added(ws: Workspace) -> list[str]:
    """Personal files whose newer text is kept apart, in private/added/."""
    folder = ws.root / ADDED_DIR
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file() and not p.name.endswith(".tmp")) if folder.is_dir() else []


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
    newer = added(ws)
    if newer:
        lines.append(f"  New text stays here, in .mishmish/{ADDED_DIR}/, and is read with the old: {', '.join(newer)}")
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
