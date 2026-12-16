"""Which projects have a mishmish, for the page that opens or creates one. This computer's list, kept with its other state."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable

from . import accounts, auth, brains, gitsetup, homestore
from .compat import LEGACY_DIRNAME
from .workspace import CONFIG_FILE, WORKSPACE_DIRNAME, Workspace, WorkspaceError

KEY = "projects"
KEPT = 20
DEFAULT_FOLDER = "Mishmish"
PICK_TIMEOUT = 600
Runner = Callable[..., subprocess.CompletedProcess]


def default_folder() -> Path:
    return Path.home() / DEFAULT_FOLDER


def find_in(folder: Path) -> Path | None:
    """The mishmish in exactly this folder. Unlike `find_workspace` it doesn't look upward: you chose this very folder."""
    folder = Path(folder).expanduser()
    if folder.name in (WORKSPACE_DIRNAME, LEGACY_DIRNAME) and (folder / CONFIG_FILE).is_file():
        return folder.resolve()
    for name in (WORKSPACE_DIRNAME, LEGACY_DIRNAME):
        if (folder / name / CONFIG_FILE).is_file():
            return (folder / name).resolve()
    return None


def remember(ws: Workspace) -> None:
    path = str(ws.root)

    def change(data: dict) -> None:
        known = [p for p in data.get(KEY) or [] if p != path]
        data[KEY] = [path, *known][:KEPT]

    homestore.update(change)


def recent() -> list[dict]:
    """What's still there: a project moved or deleted is simply not offered."""
    out = []
    for path in homestore.read().get(KEY) or []:
        try:
            ws = Workspace(Path(path))
        except (WorkspaceError, OSError, ValueError):
            continue
        out.append({"path": path, "folder": str(ws.project_root), "name": ws.name, "emoji": ws.emoji})
    return out


def last() -> Workspace | None:
    for item in recent():
        return Workspace(Path(item["path"]))
    return None


def inspect(path: str) -> dict:
    """What choosing this folder would mean, so the page can say so first."""
    folder = Path(path or default_folder()).expanduser()
    root = gitsetup.git_root(folder) if folder.is_dir() else None
    return {"path": str(folder), "exists": folder.exists(), "has_mishmish": find_in(folder) is not None, "in_git": root is not None,
            "too_broad": _too_broad(folder)}


def _too_broad(folder: Path) -> bool:
    """Every folder below would find this mishmish, and it would work in everything you own."""
    real = folder.resolve()
    return real == Path.home().resolve() or real == Path(real.anchor)


def best_brain() -> str:
    """A subscription you're already signed in to needs no key and costs nothing extra, so it comes first."""
    if shutil.which("claude") and auth.claude_logged_in("claude", accounts.env_for("claude_code", accounts.computer_choice("claude_code"))):
        return "claude_code"
    if shutil.which("codex") and auth.codex_logged_in("codex", accounts.env_for("codex", accounts.computer_choice("codex"))):
        return "codex"
    return "anthropic"


def create(path: str, provider: str | None = None, model: str | None = None, git_mode: str | None = None,
           trust_project: bool | None = None) -> Workspace:
    """`mishmish init` for the page: same workspace and same git choice, minus the questions. It asks those on the page."""
    folder = Path(path or default_folder()).expanduser()
    if _too_broad(folder):
        raise ValueError("That folder is too broad: your mishmish could reach everything in it. Choose or make a smaller one.")
    found = find_in(folder)
    if found:
        return Workspace(found)
    if provider is not None and provider not in brains.KINDS:
        raise ValueError(f"Choose one of: {', '.join(brains.KINDS)}.")
    try:
        ws = Workspace.create(folder / WORKSPACE_DIRNAME, provider=provider or best_brain(), model=model or None)
    except OSError as e:
        raise ValueError(f"I can't create a mishmish in {folder}: {e}") from None
    if trust_project is not None:
        from .permissions import set_profile

        set_profile(ws, "developer" if trust_project is True else "assistant")
    ws.save_config({"git": {"mode": git_mode if git_mode in ("travel", "local") else "travel"}})
    return ws


def open_folder(path: str) -> Workspace:
    found = find_in(Path(path or ""))
    if not found:
        raise ValueError(f"There's no mishmish in {path}.")
    return Workspace(found)


# ----------------------------------------------------------------------------- the computer's own folder chooser
def _chooser(platform: str) -> list[str] | None:
    if platform == "darwin":
        return ["osascript", "-e", "activate", "-e", 'POSIX path of (choose folder with prompt "Where should your mishmish live?")']
    if platform == "win32":
        return ["powershell", "-NoProfile", "-STA", "-Command",
                "Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms.FolderBrowserDialog; "
                "$d.Description = 'Where should your mishmish live?'; "
                "if ($d.ShowDialog() -eq 'OK') { $d.SelectedPath } else { exit 1 }"]
    if shutil.which("zenity"):
        return ["zenity", "--file-selection", "--directory", "--title=Where should your mishmish live?"]
    return None


def can_choose(platform: str = sys.platform) -> bool:
    return _chooser(platform) is not None


def choose_folder(platform: str = sys.platform, run: Runner = subprocess.run) -> str | None:
    """None when you cancelled. The browser can't tell a page a folder's real path, but this program can ask the computer."""
    command = _chooser(platform)
    if command is None:
        return None
    try:
        out = run(command, capture_output=True, text=True, timeout=PICK_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    path = (out.stdout or "").strip()
    return path if out.returncode == 0 and path else None
