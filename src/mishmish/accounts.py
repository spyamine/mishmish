"""Accounts: one signed-in identity of a kind, kept in its own vendor config folder.

mishmish never reads, copies or stores vendor login tokens. It only points the vendor's own program at a folder, with
CODEX_HOME or CLAUDE_CONFIG_DIR, and lets the vendor's own login command fill it.
"""

from __future__ import annotations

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
