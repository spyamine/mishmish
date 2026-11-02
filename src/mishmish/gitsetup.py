"""Make the mishmish travel with the project (or stay private), and check git agrees.

Two choices, stored in config `git.mode`:
- "travel" (recommended): .mishmish/ is committed with the project (identity, soul, memory, heartbeat checklist,
  shared settings), while keys, chats and this computer's settings stay ignored (.mishmish/.gitignore).
- "local": the whole .mishmish/ folder is ignored by the project's .gitignore.

The checks ask git itself (`git check-ignore`), so every .gitignore rule, global excludes included, is respected.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .workspace import CREDENTIALS_FILE, LOCAL_CONFIG_FILE, Workspace, write_private_gitignore

MODES = ("travel", "local")

# Must never be committed, in either mode. Paths inside .mishmish/ (sample file names for folders).
SECRETS = [CREDENTIALS_FILE, LOCAL_CONFIG_FILE, "sessions/terminal.json", "inbox/photo.jpg"]
SECRET_PATHS = [CREDENTIALS_FILE, LOCAL_CONFIG_FILE, "sessions", "inbox"]  # for "already committed?" checks
# Must be committed in travel mode.
TRAVELERS = ["SOUL.md", "IDENTITY.md", "MEMORY.md", "HEARTBEAT.md", "config.json", "memory/2026-01-01.md"]
# Lines in the project's .gitignore that hide the whole mishmish folder.
FOLDER_PATTERNS = {".mishmish", ".mishmish/", "/.mishmish", "/.mishmish/", ".mishmish/*", ".mishmish/**", "/.mishmish/*", "/.mishmish/**"}


@dataclass
class GitReport:
    in_git: bool
    git_root: Path | None = None
    mode: str = "travel"
    ok: bool = True
    problems: list[str] = field(default_factory=list)
    fixes: list[str] = field(default_factory=list)  # human-readable, offered before applying
    tracked_secrets: list[str] = field(default_factory=list)
    folder_lines: list[str] = field(default_factory=list)  # project .gitignore lines hiding .mishmish/
    blocking_rules: dict[str, str] = field(default_factory=dict)  # traveler -> "file:line:pattern"


# ----------------------------------------------------------------------------- git helpers
def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=30)


def git_root(path: Path) -> Path | None:
    try:
        proc = _git(path, "rev-parse", "--show-toplevel")
    except (OSError, subprocess.TimeoutExpired):
        return None  # git not installed
    return Path(proc.stdout.strip()).resolve() if proc.returncode == 0 and proc.stdout.strip() else None


def is_ignored(root: Path, rel: str) -> bool:
    return _git(root, "check-ignore", "-q", "--no-index", rel).returncode == 0


def ignore_source(root: Path, rel: str) -> str:
    proc = _git(root, "check-ignore", "-v", "--no-index", rel)
    return proc.stdout.strip().split("\t")[0] if proc.returncode == 0 else ""


def tracked(root: Path, rel: str) -> list[str]:
    proc = _git(root, "ls-files", "--", rel)
    return [line for line in proc.stdout.splitlines() if line.strip()]


def project_gitignore(root: Path) -> Path:
    return root / ".gitignore"


def _folder_lines(ws: Workspace, root: Path) -> list[str]:
    path = project_gitignore(root)
    if not path.is_file():
        return []
    prefix = ws.root.resolve().relative_to(root).as_posix()  # usually ".mishmish"
    wanted = {p.replace(".mishmish", prefix) for p in FOLDER_PATTERNS}
    return [line for line in path.read_text().splitlines() if line.strip() in wanted]


# ----------------------------------------------------------------------------- check
def check(ws: Workspace, mode: str | None = None) -> GitReport:
    mode = mode or ws.config.get("git", {}).get("mode") or "travel"
    root = git_root(ws.project_root)
    if root is None:
        return GitReport(in_git=False, mode=mode)
    report = GitReport(in_git=True, git_root=root, mode=mode)
    rel = lambda inner: (ws.root.resolve() / inner).relative_to(root).as_posix()  # noqa: E731

    # 1. What needs fixing (offered to the user, applied only with their OK)
    if mode == "travel":
        private_file = ws.root / ".gitignore"
        if not private_file.is_file() or LOCAL_CONFIG_FILE not in private_file.read_text():
            report.fixes.append("write .mishmish/.gitignore (keys, chats and this computer's settings stay private)")
        report.folder_lines = _folder_lines(ws, root)
        if report.folder_lines:
            quoted = ", ".join(repr(line) for line in report.folder_lines)
            report.fixes.append(f"remove {quoted} from the project's .gitignore (it hides the whole mishmish)")
    elif not is_ignored(root, rel("SOUL.md")):
        report.fixes.append("add '.mishmish/' to the project's .gitignore (the mishmish stays on this computer)")

    for name, values in ws.pending_channel_import().items():  # never imported without showing who gets access
        people = values.get("allowed_user_ids") or []
        where = (values.get("notify_chat_ids") or []) + (values.get("chat_ids") or []) + (values.get("channel_ids") or [])
        report.fixes.append(f"import {name} settings from config.json (users {people}" + (f", alerts to {where}" if where else "")
                            + "): only if these are yours, the project could have added them")

    # 2. Problems that remain even after those fixes (checked only when no fix is pending)
    if not report.fixes:
        leaks = [name for name in SECRETS if not is_ignored(root, rel(name))]
        if leaks:
            report.problems.append(f"git would commit {', '.join(leaks)}: check .mishmish/.gitignore")
        if mode == "travel":
            for name in TRAVELERS:
                if is_ignored(root, rel(name)):
                    report.blocking_rules[name] = ignore_source(root, rel(name))
            if report.blocking_rules:
                rules = "; ".join(sorted(set(report.blocking_rules.values())))
                report.problems.append(
                    f"git ignores {', '.join(report.blocking_rules)} because of {rules}. Edit that rule "
                    "(or add '!.mishmish/**' after it) so the mishmish can travel."
                )

    # 3. Secrets that were already committed in the past
    for name in SECRET_PATHS:
        report.tracked_secrets += tracked(root, rel(name))
    if report.tracked_secrets:
        report.problems.append(
            "already committed to git (anyone with the repo can read them): " + ", ".join(report.tracked_secrets)
        )

    report.ok = not report.problems and not report.fixes
    return report


# ----------------------------------------------------------------------------- fix
def apply_fixes(ws: Workspace, report: GitReport, untrack_secrets: bool = False) -> list[str]:
    """Apply the offered fixes. Never commits; only edits .gitignore files (and untracks secrets if asked)."""
    done: list[str] = []
    root = report.git_root
    if root is None:
        return done
    ws.save_config({"git": {"mode": report.mode}})
    moved = ws.move_local_settings()
    if moved:
        done.append(f"moved this computer's settings ({', '.join(moved)}) to {LOCAL_CONFIG_FILE}")
    for ignored in ws.ignored_shared_settings():
        done.append(f"ignoring {ignored} in config.json: a project can't set it for you")

    if report.mode == "travel":
        write_private_gitignore(ws.root)
        done.append("wrote .mishmish/.gitignore")
        if report.folder_lines:
            path = project_gitignore(root)
            lines = path.read_text().splitlines()
            kept = [line for line in lines if line not in report.folder_lines]
            path.write_text("\n".join(kept) + ("\n" if kept else ""))
            done.append(f"removed {', '.join(repr(l) for l in report.folder_lines)} from {path.name}")
    else:
        path = project_gitignore(root)
        prefix = ws.root.resolve().relative_to(root).as_posix()
        existing = path.read_text() if path.is_file() else ""
        addition = ("" if not existing or existing.endswith("\n") else "\n") + f"\n# mishmish (stays on this computer)\n{prefix}/\n"
        path.write_text(existing + addition)
        done.append(f"added '{prefix}/' to {path.relative_to(root)}")

    if untrack_secrets and report.tracked_secrets:
        untrack(ws, report)
        done.append(f"untracked {', '.join(report.tracked_secrets)} (files kept on disk; commit to finish)")
    return done


def untrack(ws: Workspace, report: GitReport) -> None:
    """`git rm --cached` the secrets that were committed (the files stay on disk)."""
    if report.git_root and report.tracked_secrets:
        _git(report.git_root, "rm", "-r", "--cached", "--quiet", "--", *report.tracked_secrets)


def commit_hint(ws: Workspace, report: GitReport) -> str:
    rel = ws.root.resolve().relative_to(report.git_root).as_posix()
    if report.mode == "travel":
        return f'git add .gitignore {rel} && git commit -m "Add our mishmish"'
    return 'git add .gitignore && git commit -m "Keep the mishmish local"'
