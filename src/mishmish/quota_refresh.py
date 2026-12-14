"""Explicit subscription quota checks, shared by the dashboard and chat."""

from __future__ import annotations

import datetime as dt
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from . import accounts, brains, homestore, usage
from .providers import claude_quota, codex_backend
from .workspace import Workspace

_REFRESHING = threading.Lock()
_SUBJECT = (r"(?:(?:my|the|current|brain|subscription|account) )*(?:usage(?: stats| statistics)?|quota(?: stats)?|rate limits)"
            r"(?: for (?:each |all |all my |my )?(?:accounts|account|brains|brain))?")
_REQUEST = re.compile(rf"(?:(?:can|could|would) you |please )*(refresh|update|check|show|what is|what's) "
                      rf"(?:me )?{_SUBJECT}(?: please)?[?.!]*", re.I)
_REMAINING = re.compile(r"how much (?:usage|quota) (?:is left|do i have left)[?.!]*", re.I)


def chat_request(text: str) -> str | None:
    normalized = " ".join(text.lower().split())
    if normalized in ("/brain usage", "!brain usage") or _REMAINING.fullmatch(normalized):
        return "show"
    if normalized in ("/brain refresh", "!brain refresh", "/brain usage refresh", "!brain usage refresh"):
        return "refresh"
    match = _REQUEST.fullmatch(normalized)
    if match:
        return "refresh" if match[1] in ("refresh", "update", "check") else "show"
    return None


def _timestamp(seconds: float) -> str:
    return dt.datetime.fromtimestamp(seconds).astimezone().strftime("%d %b %Y, %H:%M %Z")


def _line(kind: str, account: str, now: float, outcome: str = "") -> str:
    label = brains.key_label(f"{kind}@{account}", show_default=True)
    reading = homestore.usage(f"{kind}:{account}") or {}
    parts = usage.quota_parts(reading, now) or ["usage unknown"]
    if reading.get("checked_at"):
        parts.append(f"checked {_timestamp(reading['checked_at'])}")
    if outcome:
        parts.append(outcome)
    return f"{label} — " + " · ".join(parts)


def _refresh_account(kind: str, command: str, account: str) -> bool:
    probe = codex_backend.refresh_quota if kind == "codex" else claude_quota.refresh_quota
    try:
        reading = probe(command, accounts.env_for(kind, account))
    except (OSError, subprocess.SubprocessError):
        return False
    if not reading:
        return False
    homestore.save_usage(f"{kind}:{account}", reading, keep_unexpired_windows=kind == "claude_code")
    return True


def refresh(ws: Workspace, say: Callable[[str], None]) -> bool:
    if not _REFRESHING.acquire(blocking=False):
        say("A usage refresh is already running.")
        return False
    try:
        targets = [(kind, command, account) for kind in brains.PROGRAMS
                   if (command := brains.program_path(ws, kind)) for account in accounts.all_accounts(kind)]
        if not targets:
            say("Install Codex or Claude Code to refresh subscription usage.")
            return False
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda target: _refresh_account(*target), targets))
        now = time.time()
        homestore.update(lambda data: data.__setitem__("usage_refresh_at", now))
        say(f"Refreshed {sum(results)} of {len(targets)} accounts at {_timestamp(now)}.")
        for (kind, _, account), ok in zip(targets, results):
            say(_line(kind, account, now, "" if ok else "refresh unavailable"))
        return all(results)
    finally:
        _REFRESHING.release()


def chat_reply(ws: Workspace, action: str) -> str:
    lines: list[str] = []
    if action == "refresh":
        refresh(ws, lines.append)
    else:
        now = time.time()
        last_attempt = homestore.read().get("usage_refresh_at")
        if last_attempt:
            lines.append(f"Last refresh attempt at {_timestamp(last_attempt)}.")
        for kind in brains.PROGRAMS:
            for account in accounts.all_accounts(kind):
                if kind == "codex":
                    home = usage.codex_home(accounts.env_for(kind, account) or None)
                    usage.codex_account_reading(account, home)
                lines.append(_line(kind, account, now))
    return "\n".join(lines)
