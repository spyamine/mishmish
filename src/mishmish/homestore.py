"""What this computer knows about brains. Limits belong to accounts, not projects, so it lives outside any project.

    ~/.mishmish-brains/      (or $MISHMISH_BRAINS_HOME)
    ├── state.json           consent, cooldowns, usage, spend, warnings, aliases (never login tokens)
    ├── projects.json        which project is which, and what they may give each other (see registry.py)
    └── accounts/<kind>/<n>/ vendor config folders, one per signed-in account (see accounts.py)
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from .compat import getenv

DEFAULT_HOME = "~/.mishmish-brains"
_guard = threading.RLock()


def home() -> Path:
    return Path(getenv("BRAINS_HOME") or DEFAULT_HOME).expanduser()


def _state_path() -> Path:
    return home() / "state.json"


def windows_retry(action: Callable[[], Any]) -> Any:
    """Windows refuses to open or replace a file for a moment while another process swaps it. macOS and Linux never do."""
    for _ in range(20 if os.name == "nt" else 0):
        try:
            return action()
        except PermissionError:
            time.sleep(0.05)
    return action()


def swap_in(path: Path, text: str, mode: int | None = None) -> None:
    """Write a whole file at once: whoever reads it meanwhile gets the old text or the new one, never an empty or half one.
    It keeps the file's permissions, unless `mode` says which, and a link to a file elsewhere stays a link."""
    path = Path(os.path.realpath(path))
    if path.exists() and not os.access(path, os.W_OK):
        raise PermissionError(errno.EACCES, "It is read-only", str(path))
    temp = path.with_name(f".{path.name}.{uuid4().hex[:12]}.tmp")
    try:
        with open(os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666 if mode is None else mode), "w", encoding="utf-8") as handle:
            handle.write(text)
        if mode is None and path.exists():
            shutil.copymode(path, temp)
        windows_retry(lambda: os.replace(temp, path))
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def read() -> dict:
    try:
        data = json.loads(windows_retry(lambda: _state_path().read_text(encoding="utf-8")))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return {}


@contextlib.contextmanager
def _file_lock():
    """Several mishmishes on one computer share this file. Without fcntl (Windows) only this process is covered."""
    root = home()
    root.mkdir(parents=True, exist_ok=True)
    try:
        import fcntl
    except ImportError:
        yield
        return
    with open(root / ".lock", "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


@contextlib.contextmanager
def alone():
    """One mishmish at a time on this computer, for a few quick file operations. Don't nest it, nor call `update` inside."""
    with _guard, _file_lock():
        yield


def _write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    windows_retry(lambda: os.replace(tmp, path))


def update(change: Callable[[dict], Any]) -> Any:
    with alone():
        data = read()
        result = change(data)
        _write(_state_path(), data)
        return result


# ----------------------------------------------------------------------------- the projects (see registry.py)
def projects_book() -> dict:
    """Unlike `read`, this raises when the file is there and can't be read: every project would look like a new one, and the
    next change would forget them all."""
    try:
        data = json.loads(windows_retry(lambda: (home() / "projects.json").read_text(encoding="utf-8")))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("projects.json isn't readable.")
    return data


def update_projects(change: Callable[[dict], Any]) -> Any:
    with alone():
        data = projects_book()
        result = change(data)
        _write(home() / "projects.json", data)
        return result


# ----------------------------------------------------------------------------- consent for backups
def consent(program: str) -> bool | None:
    """True / False once answered, None while unanswered (an unanswered program is never used as a backup)."""
    value = (read().get("consent") or {}).get(program)
    return value if isinstance(value, bool) else None


def set_consent(program: str, allowed: bool) -> None:
    update(lambda d: d.setdefault("consent", {}).__setitem__(program, bool(allowed)))


def computer_brains() -> dict:
    """Brain settings for every project on this computer. A project's own settings win over them."""
    value = read().get("brains")
    return value if isinstance(value, dict) else {}


def set_computer_brains(settings: dict) -> None:
    update(lambda d: d.__setitem__("brains", settings))


def answered(question: str) -> bool:
    """A one-time question this computer has already answered, in the terminal or on the dashboard."""
    return bool((read().get("answered") or {}).get(question))


def set_answered(question: str) -> None:
    update(lambda d: d.setdefault("answered", {}).__setitem__(question, True))


# ----------------------------------------------------------------------------- cooldowns
def cooldown(key: str, now: float | None = None) -> dict | None:
    entry = (read().get("cooldowns") or {}).get(key)
    if not isinstance(entry, dict):
        return None
    now = time.time() if now is None else now
    return entry if float(entry.get("until") or 0) > now else None


def set_cooldown(key: str, until: float, kind: str, message: str = "") -> None:
    update(lambda d: d.setdefault("cooldowns", {}).__setitem__(
        key, {"until": until, "kind": kind, "message": message[:300]}))


def clear_cooldown(key: str) -> None:
    update(lambda d: (d.get("cooldowns") or {}).pop(key, None))


# ----------------------------------------------------------------------------- usage
HISTORY_LIMIT = 40


def save_usage(key: str, reading: dict, *, keep_unexpired_windows: bool = False) -> None:
    def change(data: dict) -> None:
        usage = data.setdefault("usage", {})
        entry = usage.get(key) if isinstance(usage.get(key), dict) else {}
        if (reading.get("checked_at") or 0) < (entry.get("checked_at") or 0):
            return
        history = entry.get("history") if isinstance(entry.get("history"), dict) else {}
        for window in reading.get("windows") or []:
            samples = history.setdefault(window["name"], [])
            point = [reading.get("checked_at") or time.time(), window["used_percent"], window.get("resets_at")]
            if not samples or samples[-1][0] != point[0]:
                samples.append(point)
            del samples[:-HISTORY_LIMIT]
        windows = reading.get("windows") or []
        if keep_unexpired_windows:
            current = {window["name"] for window in windows}
            checked_at = reading.get("checked_at") or time.time()
            previous = [window for window in entry.get("windows") or []
                        if window["name"] not in current and (window.get("resets_at") or 0) > checked_at]
            windows = [*previous, *windows]
        usage[key] = {**reading, "windows": windows, "history": history}

    update(change)


def usage(key: str) -> dict | None:
    entry = (read().get("usage") or {}).get(key)
    return entry if isinstance(entry, dict) else None


# ----------------------------------------------------------------------------- context size
def save_context(key: str, used: int, window: int | None) -> None:
    """How full a brain's context was at its last reply. `window` is None when the brain didn't say how big it is."""
    entry = {"used": int(used), "window": int(window) if window else None, "checked_at": time.time()}
    update(lambda d: d.setdefault("context", {}).__setitem__(key, entry))


def context(key: str) -> dict | None:
    entry = (read().get("context") or {}).get(key)
    return entry if isinstance(entry, dict) else None


# ----------------------------------------------------------------------------- statusline commands you approved
def _command_id(command: str) -> str:
    import hashlib

    return hashlib.sha256(command.strip().encode()).hexdigest()[:24]


def approve_command(command: str) -> None:
    """Only a command you said yes to (here, on this computer) may run in the status line, whatever a config file says."""
    update(lambda d: d.setdefault("approved_commands", []).append(_command_id(command))
           if _command_id(command) not in d.setdefault("approved_commands", []) else None)


def revoke_command(command: str) -> None:
    update(lambda d: d.__setitem__("approved_commands", [c for c in d.get("approved_commands") or [] if c != _command_id(command)]))


def command_approved(command: str) -> bool:
    return _command_id(command) in (read().get("approved_commands") or [])


def once(group: str, key: str) -> bool:
    """True the first time this exact (group, key) is seen, so a warning goes out once per limit window."""

    def change(data: dict) -> bool:
        seen = data.setdefault("seen", {}).setdefault(group, [])
        if key in seen:
            return False
        seen.append(key)
        del seen[:-200]
        return True

    return update(change)


# ----------------------------------------------------------------------------- spending (estimates)
def month(now: float | None = None) -> str:
    return time.strftime("%Y-%m", time.localtime(time.time() if now is None else now))


def add_spend(key: str, dollars: float, now: float | None = None) -> None:
    def change(data: dict) -> None:
        months = data.setdefault("spend", {}).setdefault(key, {})
        current = month(now)
        months[current] = float(months.get(current, 0)) + dollars

    update(change)


def spend(key: str, now: float | None = None) -> float:
    return float(((read().get("spend") or {}).get(key) or {}).get(month(now), 0))


# ----------------------------------------------------------------------------- free login checks
def login_sweep(now: float | None = None) -> float:
    return float(read().get("login_sweep") or 0)


def set_login_sweep(when: float) -> None:
    update(lambda d: d.__setitem__("login_sweep", when))


def login_state(key: str) -> bool | None:
    value = (read().get("logins") or {}).get(key)
    return value if isinstance(value, bool) else None


def set_login_state(key: str, ok: bool) -> None:
    update(lambda d: d.setdefault("logins", {}).__setitem__(key, ok))
