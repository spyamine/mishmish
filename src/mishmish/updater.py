"""`mishmish update`: notice new commits on GitHub and reinstall.

How it knows what's installed: pip and uv record where a package came from in `direct_url.json`
(PEP 610). For a git install that includes the exact commit, so checking for an update is one
`git ls-remote` away: no clone, no download.

Access: the repository may be private, so git runs without prompts and borrows the GitHub CLI's
sign-in when `gh` is installed (through GIT_CONFIG_* environment variables: your git config is never changed).

Safety: mishmish runs inside projects you may not trust, and this check starts on its own with `mishmish chat`.
So programs are looked up without the current folder (Windows would otherwise run a project's own git.exe),
and git runs from the home folder without GIT_DIR, so a project's .git/config can't run commands (uv too, as a precaution).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse
from urllib.request import url2pathname

from .compat import getenv

PACKAGE = "mishmish"
LEGACY_PACKAGE = "minion-monster"  # what versions before 0.2.0 were installed as; `mishmish update` moves them over
REPO = "spyamine/mishmish"
REPO_URL = f"https://github.com/{REPO}.git"
DEFAULT_REF = "main"
CHECK_EVERY = 24 * 3600  # seconds between automatic background checks
SHA = re.compile(r"^[0-9a-f]{40}$")

Runner = Callable[..., subprocess.CompletedProcess]


@dataclass
class Install:
    """Where the running mishmish was installed from."""

    kind: str  # "git" | "editable" | "archive" | "local" | "unknown"
    url: str | None = None
    ref: str | None = None
    commit: str | None = None
    package: str = PACKAGE  # the name it was installed under (LEGACY_PACKAGE for installs before 0.2.0)

    @property
    def source_dir(self) -> Path | None:
        if self.url and self.url.startswith("file://"):
            return Path(url2pathname(urlparse(self.url).path))
        return None


@dataclass
class Status:
    install: Install
    latest: str | None = None  # newest commit on GitHub for the installed branch
    error: str | None = None

    @property
    def available(self) -> bool:
        return bool(self.latest and self.install.commit and self.latest != self.install.commit)


def short(sha: str | None) -> str:
    return (sha or "?")[:7]


def find_program(name: str) -> str | None:
    """Like shutil.which, but never from the current folder (on Windows, which() looks there first)."""
    extensions = [""]
    if os.name == "nt":
        extensions = [e for e in os.environ.get("PATHEXT", ".EXE;.CMD;.BAT").split(os.pathsep) if e]
    here = Path.cwd().resolve()
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        if not os.path.isabs(folder) or Path(folder).resolve() == here:
            continue
        for extension in extensions:
            candidate = Path(folder) / f"{name}{extension}"
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    return None


def safe_cwd() -> str:
    """Where to run git and uv: not the project, because git obeys the .git/config it finds there."""
    return str(Path.home())


# ----------------------------------------------------------------------------- what's installed
def installed(read: Callable[[str], str | None] | None = None) -> Install:
    package = PACKAGE
    if read is None:
        for package in (PACKAGE, LEGACY_PACKAGE):  # an install from before the rename is still found
            try:
                read = metadata.distribution(package).read_text
                break
            except metadata.PackageNotFoundError:
                continue
        else:
            return Install("unknown")
    raw = read("direct_url.json")
    if not raw:
        return Install("unknown", package=package)  # installed from a package index, not from GitHub
    data = json.loads(raw)
    url = data.get("url")
    if data.get("dir_info", {}).get("editable"):
        return Install("editable", url, package=package)
    if "vcs_info" in data:
        vcs = data["vcs_info"]
        return Install("git", url, vcs.get("requested_revision"), vcs.get("commit_id"), package)
    if "archive_info" in data:
        return Install("archive", url, package=package)
    return Install("local", url, package=package)


# ----------------------------------------------------------------------------- talking to GitHub
def git_env(base: dict | None = None, which: Callable[[str], str | None] = find_program) -> dict:
    """Environment for git: never prompt, and use the GitHub CLI's sign-in when there is one."""
    env = dict(os.environ if base is None else base)
    for variable in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR"):  # these would point git back at a project
        env.pop(variable, None)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    gh = which("gh")
    if gh:
        n = int(env.get("GIT_CONFIG_COUNT") or 0)
        env[f"GIT_CONFIG_KEY_{n}"] = "credential.https://github.com.helper"
        env[f"GIT_CONFIG_VALUE_{n}"] = f'!"{Path(gh).as_posix()}" auth git-credential'
        env["GIT_CONFIG_COUNT"] = str(n + 1)
    return env


def latest_commit(url: str, ref: str | None, run: Runner = subprocess.run) -> str:
    """Newest commit of `ref` (branch or tag) at `url`. Raises RuntimeError with a friendly reason."""
    ref = ref or "HEAD"
    if SHA.match(ref):
        return ref  # pinned to one commit: there is nothing newer to follow
    git = find_program("git")
    if not git:
        raise RuntimeError("git isn't installed, so I can't look for updates")
    try:
        proc = run([git, "ls-remote", url, ref], capture_output=True, text=True, timeout=20, env=git_env(),
                   cwd=safe_cwd())
    except subprocess.TimeoutExpired:
        raise RuntimeError("GitHub didn't answer in time") from None
    if proc.returncode != 0:
        raise RuntimeError(f"can't reach {url} (offline, or not signed in to GitHub? try `gh auth login`)")
    wanted = {ref, f"refs/heads/{ref}", f"refs/tags/{ref}^{{}}", f"refs/tags/{ref}"}
    found: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        sha, _, name = line.partition("\t")
        if name in wanted:
            found[name] = sha
    for name in (ref, f"refs/heads/{ref}", f"refs/tags/{ref}^{{}}", f"refs/tags/{ref}"):  # peeled tags win
        if name in found:
            return found[name]
    raise RuntimeError(f"'{ref}' doesn't exist on {url}")


def changes(old: str, new: str, run: Runner = subprocess.run, limit: int = 10) -> list[str]:
    """First line of each new commit message, best effort (needs the GitHub CLI; empty list otherwise)."""
    gh = find_program("gh")
    if not gh:
        return []
    try:
        proc = run([gh, "api", f"repos/{REPO}/compare/{old}...{new}",
                    "--jq", '.commits[].commit.message | split("\\n")[0]'],
                   capture_output=True, text=True, timeout=15, cwd=safe_cwd())
    except (OSError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0:
        return []
    titles = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    return list(reversed(titles))[:limit]  # GitHub lists oldest first; show newest first


def check(install: Install | None = None, run: Runner = subprocess.run) -> Status:
    install = install or installed()
    if install.kind != "git":
        return Status(install)
    try:
        status = Status(install, latest_commit(install.url or REPO_URL, install.ref, run=run))
    except RuntimeError as e:
        return Status(install, error=str(e))
    save_cache(status)
    return status


# ----------------------------------------------------------------------------- reinstalling
def spec_for(install: Install) -> str:
    """What to reinstall from: the same place, following the same branch."""
    if install.kind == "git" and install.url:
        ref = install.ref if install.ref and not SHA.match(install.ref) else None
        return f"git+{install.url}" + (f"@{ref}" if ref else "")
    return f"git+{REPO_URL}@{DEFAULT_REF}"


def _uv(which: Callable[[str], str | None] = find_program) -> str | None:
    found = which("uv")
    if found:
        return found
    for candidate in (Path.home() / ".local" / "bin" / "uv", Path.home() / ".cargo" / "bin" / "uv"):
        for path in (candidate, candidate.with_suffix(".exe")):
            if path.exists():
                return str(path)
    return None


def _uv_tool_dir(uv: str, run: Runner) -> Path | None:
    try:
        proc = run([uv, "tool", "dir"], capture_output=True, text=True, timeout=10, cwd=safe_cwd())
    except (OSError, subprocess.TimeoutExpired):
        return None
    return Path(proc.stdout.strip()).resolve() if proc.returncode == 0 and proc.stdout.strip() else None


class Command(list):
    """An upgrade command, plus what an install from before the rename needs around it.

    `before` runs first (remove the old package from a virtualenv); `cleanup` is the old uv tool folder to delete after
    the new tool is in place. We delete the folder instead of running `uv tool uninstall minion-monster`, because that
    would also remove the `mishmish` command the new tool now owns.
    """

    before: list[str] | None = None
    cleanup: Path | None = None


def upgrade_command(install: Install, run: Runner = subprocess.run, prefix: str | None = None,
                    which: Callable[[str], str | None] = find_program) -> Command | None:
    """The command that reinstalls mishmish the same way it was installed (uv tool, or pip in a virtualenv)."""
    spec = spec_for(install)
    python = f"{sys.version_info.major}.{sys.version_info.minor}"  # keep the Python it runs on now
    prefix_path = Path(prefix or sys.prefix).resolve()
    legacy = install.package == LEGACY_PACKAGE
    uv = _uv(which)
    if uv:
        tool_dir = _uv_tool_dir(uv, run)
        if tool_dir and prefix_path.is_relative_to(tool_dir):
            if legacy:  # a new tool called mishmish takes over the commands, then the old folder goes
                cmd = Command([uv, "tool", "install", "--force", "--python", python, spec])
                cmd.cleanup = tool_dir / LEGACY_PACKAGE
                return cmd
            return Command([uv, "tool", "install", "--reinstall-package", PACKAGE, "--python", python, spec])
    if (prefix_path / "pyvenv.cfg").exists() or sys.prefix != sys.base_prefix:
        if uv:  # works in any virtual environment, even without pip
            cmd = Command([uv, "pip", "install", "--python", sys.executable, "--reinstall-package", PACKAGE, spec])
            if legacy:
                cmd.before = [uv, "pip", "uninstall", "--python", sys.executable, LEGACY_PACKAGE]
            return cmd
        cmd = Command([sys.executable, "-m", "pip", "install", "--upgrade", "--force-reinstall", spec])
        if legacy:
            cmd.before = [sys.executable, "-m", "pip", "uninstall", "-y", LEGACY_PACKAGE]
        return cmd
    return None


def on_windows() -> bool:
    return os.name == "nt"


def reinstall_hint() -> str:
    """The one-line installer for this system. The repository is private, so it signs in with the GitHub CLI."""
    raw = f"https://raw.githubusercontent.com/{REPO}/{DEFAULT_REF}"
    if on_windows():
        return f'irm -Headers @{{ Authorization = "token $(gh auth token)" }} {raw}/install.ps1 | iex'
    return f'curl -fsSL -H "Authorization: token $(gh auth token)" {raw}/install.sh | sh'


def run_upgrade(cmd: list[str], run: Runner = subprocess.run) -> int:
    """Run the upgrade. On Windows the running mishmish.exe is locked, so a new window finishes the job."""
    if os.name == "nt" and "tool" in cmd:
        line = subprocess.list2cmdline(cmd)
        # The exe can stay locked a moment after we exit (antivirus, another mishmish window), so retry twice.
        wait = "timeout /t 3 /nobreak >nul"
        cleanup = getattr(cmd, "cleanup", None)
        after = f' && rmdir /s /q "{cleanup}"' if cleanup else ""  # the old minion-monster tool folder, once the new one works
        script = (f"{wait} & {line} || ({wait} & {line}) || ({wait} & {line}){after} "
                  "& echo. & echo Done. Press any key to close. & pause >nul")
        # One string, not a list: cmd strips the outer quotes and runs the rest as written.
        subprocess.Popen(f'cmd /c "{script}"', env=git_env(), cwd=safe_cwd(),
                         creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        return 0
    before = getattr(cmd, "before", None)
    if before:
        run(before, env=git_env(), cwd=safe_cwd())  # best effort: it may already be gone
    code = run(cmd, env=git_env(), cwd=safe_cwd()).returncode
    cleanup = getattr(cmd, "cleanup", None)
    if code == 0 and cleanup and cleanup.name == LEGACY_PACKAGE:
        shutil.rmtree(cleanup, ignore_errors=True)
    return code


# ----------------------------------------------------------------------------- "a new mishmish is available"
def cache_path() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or (os.environ.get("LOCALAPPDATA") if os.name == "nt" else None)
    return Path(base or Path.home() / ".cache") / "mishmish" / "update-check.json"


def save_cache(status: Status) -> None:
    try:
        path = cache_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"checked": time.time(), "installed": status.install.commit,
                                    "latest": status.latest}))
    except OSError:
        pass


def _read_cache() -> dict:
    try:
        return json.loads(cache_path().read_text())
    except (OSError, ValueError):
        return {}


def notice(install: Install | None = None) -> str | None:
    """A one-line hint when the last check found a newer version. Instant: reads the cache only."""
    if getenv("NO_UPDATE_CHECK"):
        return None
    install = install or installed()
    cached = _read_cache()
    latest = cached.get("latest")
    if install.kind != "git" or not latest or cached.get("installed") != install.commit or latest == install.commit:
        return None
    return f"🌱 A new mishmish is available ({short(install.commit)} → {short(latest)}). Run `mishmish update` to get it."


def refresh_in_background(install: Install | None = None) -> threading.Thread | None:
    """Check GitHub at most once a day, quietly, in a background thread (the result shows next time)."""
    if getenv("NO_UPDATE_CHECK"):
        return None
    install = install or installed()
    if install.kind != "git" or time.time() - _read_cache().get("checked", 0) < CHECK_EVERY:
        return None
    thread = threading.Thread(target=check, args=(install,), daemon=True, name="mishmish-update-check")
    thread.start()
    return thread
