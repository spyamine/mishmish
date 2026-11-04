"""Accounts: one signed-in identity of a kind, kept in its own vendor config folder.

mishmish never reads, copies or stores vendor login tokens. It only points the vendor's own program at a folder, with
CODEX_HOME or CLAUDE_CONFIG_DIR, and lets the vendor's own login command fill it.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from . import auth, homestore
from .workspace import Workspace

DEFAULT = "default"
ENV_VAR = {"codex": "CODEX_HOME", "claude_code": "CLAUDE_CONFIG_DIR"}


def _project_choice(ws: Workspace, kind: str) -> str | None:
    """A committed project setting is not trusted to be a real account name: it must never choose a folder elsewhere."""
    cfg = ws.config.get("brains")
    chosen = ((cfg.get("accounts") or {}).get(kind)) if isinstance(cfg, dict) else None
    return str(chosen) if chosen and (chosen == DEFAULT or valid_name(str(chosen))) else None


def computer_choice(kind: str) -> str:
    entry = (homestore.read().get("accounts") or {}).get(kind) or {}
    chosen = str(entry.get("current") or DEFAULT)
    return chosen if chosen == DEFAULT or valid_name(chosen) else DEFAULT


def current(ws: Workspace, kind: str) -> str:
    """This project's default account, else this computer's current one, else the vendor's normal login."""
    return _project_choice(ws, kind) or computer_choice(kind)


def folder(kind: str, account: str) -> Path:
    """The only place an account's path is built, so a bad name can't reach outside the accounts folder."""
    if kind not in ENV_VAR or not valid_name(account):
        raise ValueError(f"{kind} has no account called {account}.")
    return homestore.home() / "accounts" / kind / account


def env_for(kind: str, account: str) -> dict:
    """Extra environment for a child process. The default account keeps the vendor's normal folder."""
    if account == DEFAULT or kind not in ENV_VAR:
        return {}
    return {ENV_VAR[kind]: str(folder(kind, account))}


def current_env(ws: Workspace, kind: str) -> dict:
    """The environment that points a vendor's program at the account this project really uses."""
    return env_for(kind, current(ws, kind))


def all_accounts(kind: str) -> list[str]:
    names = [DEFAULT]
    if kind not in ENV_VAR:
        return names
    root = homestore.home() / "accounts" / kind
    if root.is_dir():
        names += sorted(p.name for p in root.iterdir() if p.is_dir() and valid_name(p.name))
    return names


def valid_name(name: str) -> bool:
    return bool(name) and name != DEFAULT and name.replace("-", "").replace("_", "").isalnum() and len(name) <= 40


def require(kind: str, account: str) -> None:
    """Signing in to a name that isn't an account is a typo, or worse. It must not quietly create a folder."""
    if kind in ENV_VAR and account != DEFAULT and account not in all_accounts(kind):
        raise ValueError(f"No {kind} account called {account}. Add it: mishmish brain add {kind} --account NAME")


def login_command(name: str, account: str = DEFAULT) -> str:
    """The exact command to sign in again. Leaving out --account would replace the normal login instead."""
    return f"mishmish brain login {name}" + (f" --account {account}" if account != DEFAULT else "")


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


def remove(ws: Workspace, kind: str, account: str) -> str:
    """Signs the account out with the vendor's own command, then deletes its folder. Returns what to tell the owner.

    Signing out comes first because a login isn't always in the folder: on macOS, Claude Code keeps it in the Keychain.
    Never touches the vendor's normal login. A project elsewhere that chose this account will read as signed out.
    """
    from . import brains

    if kind not in ENV_VAR:
        raise ValueError("Only Codex and Claude Code can hold several accounts.")
    if account == DEFAULT:
        raise ValueError("The default account is the vendor's normal login, so mishmish won't delete it.")
    if account not in all_accounts(kind):
        raise ValueError(f"No account called {account}.")
    if _project_choice(ws, kind) == account:
        raise ValueError(f"{account} is in use in this project. Choose another first: mishmish brain use {kind} --account NAME --project")
    if computer_choice(kind) == account:
        raise ValueError(f"{account} is in use on this computer. Choose another first: mishmish brain use {kind} --account NAME")
    exe = brains.program_path(ws, kind)
    signed_out = auth.sign_out(kind, exe, env_for(kind, account)) if exe else None
    if signed_out is False:
        raise ValueError(f"{account} is still signed in, so its login would be left behind. Nothing was deleted.")
    shutil.rmtree(folder(kind, account))
    if signed_out is None:
        return (f"Deleted account {account}, but mishmish couldn't run the sign-out, "
                "so its login may still be saved on this computer (on macOS, in the Keychain).")
    return f"Deleted account {account} and signed it out."


def summary(kind: str, account: str, now: float | None = None) -> str:
    """"work: 5-hour 40%", or "usage unknown". What it knows, with no calls."""
    from . import usage

    windows = usage.live_windows(homestore.usage(f"{kind}:{account}"), now)
    if not windows:
        return f"{account}: usage unknown"
    return f"{account}: " + ", ".join(f"{usage.window_label(w)} {w['used_percent']:.0f}%" for w in windows)
