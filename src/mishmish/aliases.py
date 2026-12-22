"""Other names for mishmish, made on this computer.

A computer alias is just another name: `mm chat` is `mishmish chat`, and finds the project from the folder you're in.
A project alias opens one project from anywhere: `naima chat` is `mishmish --home <naima's .mishmish> chat`.

Each alias is a launcher next to the `mishmish` command (a copy of mishmish.exe on Windows, a symlink elsewhere), so it
works in every shell, in scripts and in scheduled tasks. Every alias runs the same code: at start, mishmish reads the name
it was started by, and a project alias brings its project. This computer's list is kept with its other state
(homestore), never in a project: a project can't give itself a command on your PATH, only you can.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

from . import homestore
from .compat import getenv

MAIN = "mishmish"
BUILT_IN = (MAIN, "mish", "minion")  # installed with mishmish itself (minion is its old name)
KEY = "aliases"
NAME = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))}
# Every command, so a hint like "mishmish update" can name the command you typed. A test keeps this in step with the CLI.
SUBCOMMANDS = ("init", "git", "auth", "chat", "setup", "serve", "telegram", "discord", "ask", "status", "config", "help",
               "brain", "delegate", "mission", "work", "knowledge", "heartbeat", "watch", "owner", "privacy", "permissions", "doctor", "safety", "rules", "skills", "experience", "dashboard", "launcher",
               "whatsnew", "update", "mcp", "reset", "alias", "voice", "garden", "share")
_HINT = re.compile(r"(?<![\w./\\-])mishmish(?=(?:\s+(?:%s)\b|\s+--|`))" % "|".join(SUBCOMMANDS))

_current = MAIN


class AliasError(Exception):
    pass


# ----------------------------------------------------------------------------- the name you typed
def invoked(argv0: str | None = None) -> str:
    """`naima` when started as naima(.exe). `python -m mishmish` and anything odd count as mishmish."""
    raw = argv0 if argv0 is not None else (sys.argv[0] if sys.argv else "")
    name = re.split(r"[\\/]", raw)[-1].lower()  # both slash styles, whatever system this runs on
    for suffix in (".exe", "-script.pyw", "-script.py"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    return name if NAME.match(name) else MAIN


def use(name: str) -> None:
    global _current
    _current = name if NAME.match(name or "") else MAIN


def command() -> str:
    return _current


def as_typed(text: str) -> str:
    """A hint names the command you typed: "run `naima update`" when you started it as naima. Prose about mishmish stays."""
    if _current == MAIN or "mishmish" not in text:
        return text
    return _HINT.sub(_current, text)


# ----------------------------------------------------------------------------- where launchers go
def _launcher_name(name: str) -> str:
    return f"{name}.exe" if sys.platform == "win32" else name


def bin_dir() -> Path | None:
    """The folder of the `mishmish` command you type, which is on your PATH. Aliases go next to it.

    Started by that command, it's the command's own folder. Started with `python -m mishmish` (the Desktop icon does),
    it's the first folder on PATH whose `mishmish` is this very install, never another one's.
    """
    override = getenv("ALIAS_DIR")
    if override:
        return Path(override).expanduser()
    launcher = _launcher_name(MAIN)
    started = sys.argv[0] if sys.argv and sys.argv[0] and not sys.argv[0].endswith(".py") else None
    if started and (Path(started).parent / launcher).is_file():
        return Path(started).parent.resolve()
    own = Path(sys.executable).parent / launcher
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        folder = Path(entry.strip('"')) if entry else None
        if folder is None or not folder.is_absolute():
            continue  # never the current folder: a project could plant its own mishmish there
        try:
            if (folder / launcher).is_file() and _ours(folder / launcher, own):
                return folder.resolve()
        except OSError:
            continue
    return None


def _ours(found: Path, own: Path) -> bool:
    """The same launcher as this install's: the same file (a symlink to it), or a copy of it (uv copies on Windows)."""
    if _same(found, own):
        return True
    try:
        return own.is_file() and found.stat().st_size == own.stat().st_size and found.read_bytes() == own.read_bytes()
    except OSError:
        return False


def _need_bin_dir() -> Path:
    folder = bin_dir()
    if folder is None or not (folder / _launcher_name(MAIN)).is_file():
        raise AliasError("I can't find the `mishmish` command next to this program, so I don't know where to put a new "
                         "name. Run this from the installed `mishmish` command (not `python -m mishmish`).")
    return folder


# ----------------------------------------------------------------------------- the list
def _read() -> dict[str, dict]:
    value = homestore.read().get(KEY)
    return {k: v for k, v in value.items() if isinstance(v, dict)} if isinstance(value, dict) else {}


def follow(before: Path, now: Path) -> None:
    """The project moved, so the names that open it do too."""
    def change(data: dict) -> None:
        for entry in (data.get(KEY) or {}).values():
            if isinstance(entry, dict) and entry.get("project") == str(before):
                entry["project"] = str(now)

    homestore.update(change)


def _project_ok(path: str | None) -> bool:
    return not path or (Path(path) / "config.json").is_file()


def listing() -> list[dict]:
    """Every alias made here: what it opens, and whether it still works."""
    rows = []
    for name, entry in sorted(_read().items()):
        project = entry.get("project") or None
        launcher = Path(str(entry.get("path") or ""))
        problem = None
        if not launcher.is_file() and not launcher.is_symlink():
            problem = "its launcher is gone: add it again"
        elif not _project_ok(project):
            problem = "its project isn't there any more"
        rows.append({"name": name, "project": project, "folder": str(Path(project).parent) if project else None,
                     "path": str(launcher), "ok": problem is None, "problem": problem})
    return rows


def project_of(name: str) -> str | None:
    """The workspace a project alias opens, or None for mishmish's own names and computer aliases."""
    entry = _read().get(name) or {}
    return str(entry["project"]) if entry.get("project") else None


def missing_project(name: str) -> str | None:
    """Why a project alias can't open its project, or None when it can (or isn't one)."""
    project = project_of(name)
    if project and not _project_ok(project):
        return (f"`{name}` opens the project in {Path(project).parent}, but there's no mishmish there any more. "
                f"Move it back, or point the name elsewhere: `mishmish alias add {name} --project FOLDER` "
                f"(or `mishmish alias remove {name}`).")
    return None


# ----------------------------------------------------------------------------- making and removing
def check_name(name: str) -> str:
    name = (name or "").strip().lower()
    if not NAME.match(name):
        raise AliasError("A name is letters, numbers and -, starts with a letter, and is at most 32 long (like mm or naima).")
    if name in BUILT_IN:
        raise AliasError(f"`{name}` is already one of mishmish's own names.")
    if name in WINDOWS_RESERVED:
        raise AliasError(f"Windows doesn't allow a program called `{name}`. Choose another name.")
    if name in SUBCOMMANDS:
        raise AliasError(f"`{name}` is a mishmish command (`mishmish {name}`), so it would be confusing. Choose another name.")
    return name


def _clash(name: str, folder: Path) -> str | None:
    """Another program that already answers to this name. A new name must never hide one."""
    mine = folder / _launcher_name(name)
    if name not in _read() and (mine.exists() or mine.is_symlink()):
        return str(mine)
    found = shutil.which(name)
    if found and not _same(Path(found), mine):
        return found
    return None


def _same(a: Path, b: Path) -> bool:
    try:
        return a.samefile(b)
    except OSError:
        return False


def suggestion(project_folder: Path) -> str | None:
    """A name for a project alias, from its folder (naima-ai → naima-ai), if that name is free."""
    name = re.sub(r"[^a-z0-9-]+", "-", Path(project_folder).name.lower()).strip("-")[:32].strip("-")
    name = re.sub(r"^[^a-z]+", "", name)
    try:
        name = check_name(name)
        folder = bin_dir()
        if folder is None or name in _read() or _clash(name, folder):
            return None
    except AliasError:
        return None
    return name


def add(name: str, project: Path | str | None = None) -> dict:
    """Make `name` a command. With `project` (a .mishmish folder) it opens that project from anywhere."""
    name = check_name(name)
    folder = _need_bin_dir()
    other = _clash(name, folder)
    if other:
        raise AliasError(f"There is already a `{name}` on this computer ({other}). A new name must not hide it: choose another.")
    if project is not None:
        project = Path(project).resolve()
        if not (project / "config.json").is_file():
            raise AliasError(f"There's no mishmish in {project}.")
    target = folder / _launcher_name(name)
    _write_launcher(folder / _launcher_name(MAIN), target)
    entry = {"path": str(target), "project": str(project) if project else None}
    homestore.update(lambda d: d.setdefault(KEY, {}).__setitem__(name, entry))
    return {"name": name, **entry}


def _write_launcher(source: Path, target: Path) -> None:
    try:
        if target.exists() or target.is_symlink():
            target.unlink()
        if sys.platform == "win32":
            shutil.copy2(source, target)  # the launcher finds its Python by itself, and passes its own name on
        else:
            os.symlink(source.name, target)  # relative, so it follows mishmish through every update
    except PermissionError:
        raise AliasError(f"I can't write {target}: is that name running right now? Close it and try again.") from None
    except OSError as e:
        raise AliasError(f"I can't make {target}: {e}") from None


def remove(name: str) -> str:
    name = (name or "").strip().lower()
    entry = _read().get(name)
    if entry is None:
        raise AliasError(f"There's no alias called `{name}`." + (" It's one of mishmish's own names." if name in BUILT_IN else ""))
    launcher = Path(str(entry.get("path") or ""))
    try:
        if launcher.name and (launcher.is_file() or launcher.is_symlink()):
            launcher.unlink()
    except PermissionError:
        raise AliasError(f"I can't remove {launcher}: `{name}` is probably running. Close it and try again.") from None
    except OSError as e:
        raise AliasError(f"I can't remove {launcher}: {e}") from None
    homestore.update(lambda d: (d.get(KEY) or {}).pop(name, None))
    return name


def remove_all() -> list[str]:
    return [remove(row["name"]) for row in listing()]


# ----------------------------------------------------------------------------- /alias in the chat
CHAT_USAGE = """  /alias                       the names you can type instead of mishmish
  /alias add mm                another name for mishmish (it finds the project from the folder you're in)
  /alias add naima project     a name that opens THIS project from any folder: `naima chat`
  /alias remove NAME           (or /alias remove all)"""


def chat_command(ws, text: str) -> str:
    """`/alias …` in the chat at your keyboard: the same as `mishmish alias …` in a terminal."""
    words = text.split()[1:]
    action = words[0].lower() if words else "list"
    try:
        if action in ("list", "ls"):
            return chat_listing(ws)
        if action in ("add", "new") and len(words) >= 2:
            for_project = any(w.lower() in ("project", "--project", "here", "this") for w in words[2:])
            made = add(words[1], ws.root if for_project else None)
            what = "opens this project from any folder" if made["project"] else "is another name for mishmish"
            return (f"  ✓ `{made['name']}` {what}. Try `{made['name']} status` in a terminal "
                    f"(one that was already open may need restarting).")
        if action in ("remove", "rm", "delete") and len(words) >= 2:
            if words[1].lower() in ("all", "--all"):
                removed = remove_all()
                return f"  ✓ Removed: {', '.join(removed)}" if removed else "  There are no names to remove."
            return f"  ✓ `{remove(words[1])}` is gone."
    except AliasError as e:
        return f"  ✗ {e}"
    return CHAT_USAGE


def chat_listing(ws) -> str:
    lines = [f"  Built in: {', '.join(BUILT_IN)}"]
    for row in listing():
        what = ("opens this project" if row["project"] == str(ws.root) else f"opens {row['folder']}") if row["project"] \
            else "another name for mishmish"
        lines.append(f"  {'✓' if row['ok'] else '⚠'} {row['name']:<14} {what}" + (f"  ({row['problem']})" if row["problem"] else ""))
    if len(lines) == 1:
        name = suggestion(ws.project_root)
        lines.append("  No other names yet. " + (f"/alias add {name} project  makes `{name}` open this project from anywhere."
                                                  if name else "/alias add mm  makes one."))
    return "\n".join(lines)
