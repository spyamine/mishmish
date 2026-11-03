"""Accounts: one signed-in identity of a kind, kept in its own vendor config folder.

mishmish never reads, copies or stores vendor login tokens. It only points the vendor's own program at a folder, with
CODEX_HOME or CLAUDE_CONFIG_DIR, and lets the vendor's own login command fill it.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from . import homestore
from .workspace import Workspace

DEFAULT = "default"
ENV_VAR = {"codex": "CODEX_HOME", "claude_code": "CLAUDE_CONFIG_DIR"}


def current(ws: Workspace, kind: str) -> str:
    """This project's default account, else this computer's current one, else the vendor's normal login."""
    cfg = ws.config.get("brains")
    chosen = ((cfg.get("accounts") or {}).get(kind)) if isinstance(cfg, dict) else None
    if chosen:
        return str(chosen)
    entry = (homestore.read().get("accounts") or {}).get(kind) or {}
    return str(entry.get("current") or DEFAULT)


def folder(kind: str, account: str) -> Path:
    return homestore.home() / "accounts" / kind / account


def env_for(kind: str, account: str) -> dict:
    """Extra environment for a child process. The default account keeps the vendor's normal folder."""
    if account == DEFAULT or kind not in ENV_VAR:
        return {}
    return {ENV_VAR[kind]: str(folder(kind, account))}


def all_accounts(kind: str) -> list[str]:
    names = [DEFAULT]
    root = homestore.home() / "accounts" / kind
    if root.is_dir():
        names += sorted(p.name for p in root.iterdir() if p.is_dir())
    return names


def valid_name(name: str) -> bool:
    return bool(name) and name != DEFAULT and name.replace("-", "").replace("_", "").isalnum() and len(name) <= 40


def add(kind: str, account: str) -> Path:
    if kind not in ENV_VAR:
        raise ValueError("Only Codex and Claude Code can hold several accounts.")
    if not valid_name(account):
        raise ValueError("Account names use letters, numbers, - and _.")
    path = folder(kind, account)
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)  # the vendor's login tokens will live here
    return path


def set_current(kind: str, account: str) -> None:
    homestore.update(lambda d: d.setdefault("accounts", {}).setdefault(kind, {}).__setitem__("current", account))


def remove(ws: Workspace, kind: str, account: str) -> None:
    """Deletes that account's folder, including the vendor's login inside it. Never the vendor's normal login."""
    if account == DEFAULT:
        raise ValueError("The default account is the vendor's normal login, so mishmish won't delete it.")
    if account not in all_accounts(kind):
        raise ValueError(f"No account called {account}.")
    if current(ws, kind) == account:
        raise ValueError(f"{account} is in use. Choose another first: mishmish brain use {kind} --account NAME")
    shutil.rmtree(folder(kind, account))


def summary(kind: str, account: str, now: float | None = None) -> str:
    """"work: 5-hour 40%", or "usage unknown". What it knows, with no calls."""
    from . import usage

    windows = usage.live_windows(homestore.usage(f"{kind}:{account}"), now)
    if not windows:
        return f"{account}: usage unknown"
    return f"{account}: " + ", ".join(f"{usage.window_label(w)} {w['used_percent']:.0f}%" for w in windows)
