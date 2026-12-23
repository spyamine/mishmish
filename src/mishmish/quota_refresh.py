"""Explicit subscription quota checks, shared by the dashboard and chat."""

from __future__ import annotations

import datetime as dt
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from . import accounts, brains, homestore, presets, usage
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


STALE_AFTER = 600  # seconds: older readings are re-checked, and never more often than this


def is_stale(ws: Workspace, now: float | None = None) -> bool:
    """True when some account's reading is missing or old, and no refresh was attempted in the last STALE_AFTER seconds."""
    now = now or time.time()
    if presets.private(ws):
        return False  # nothing asks an account by itself. You still can
    if now - (homestore.read().get("usage_refresh_at") or 0) < STALE_AFTER:
        return False
    return any(now - ((homestore.usage(f"{kind}:{account}") or {}).get("checked_at") or 0) > STALE_AFTER
               for kind in brains.PROGRAMS if brains.program_path(ws, kind) for account in accounts.all_accounts(kind))


EXHAUSTED_LEFT = 5  # percent left in the tightest window at or under which the home brain counts as out
BETTER_BY = 10      # a candidate must have at least this many more points left, so a near tie never causes a switch


def _left(kind: str, account: str, now: float) -> int | None:
    """Percent left in the tightest live window, or None when nothing is known (never jump to a guess)."""
    windows = usage.live_windows(homestore.usage(f"{kind}:{account}"), now)
    return min((usage.percent_left(w["used_percent"]) for w in windows), default=None)


def rehome_if_exhausted(ws: Workspace) -> str | None:
    """At launch: if the home brain is out, refresh readings and move to the account with the most allowance left.

    Returns a line to show, or None when nothing changed. It never raises.
    """
    from . import brain_cli

    try:
        refresh_now = is_stale(ws)
        if refresh_now:
            refresh(ws, lambda _line: None)
        chain = brains.resolve_chain(ws)
        home = chain[0] if chain else None
        if not home or home.kind not in brains.PROGRAMS:
            return None
        now = time.time()
        home_left = _left(home.kind, home.account, now)
        if now - ((homestore.usage(home.key) or {}).get("checked_at") or 0) > STALE_AFTER:
            return None
        if home_left is None or home_left > EXHAUSTED_LEFT:
            return None
        eligible = []
        for spec in brains.project_inventory(ws):
            if spec.kind not in brains.PROGRAMS or spec.key == home.key or brains.project_disabled(ws, spec):
                continue
            if spec.kind != home.kind and homestore.consent(spec.kind) is not True:
                continue
            if now - ((homestore.usage(spec.key) or {}).get("checked_at") or 0) > STALE_AFTER:
                continue
            left = _left(spec.kind, spec.account, now)
            if left is not None and left >= home_left + BETTER_BY and brains.health(ws, spec, now).ok:
                eligible.append((left, spec))
        for left, spec in sorted(eligible, key=lambda item: -item[0]):
            if brain_cli.login_ok(ws, spec) is not True:
                continue
            selected = brain_cli.select_project_account(ws, spec.project_entry, verify_login=False)
            kind, account = selected.kind, selected.account
            break
        else:
            return f"{home.label} is out of allowance and no eligible account has enough quota to switch."
        return (f"{home.label} is out of allowance ({home_left}% left). Switched to "
                f"{brains.key_label(f'{kind}@{account}', show_default=True)} ({left}% left).")
    except Exception:
        return None  # checking usage must never stop mishmish from starting


AFTER_TURN_MIN_GAP = 45  # seconds: a quota read is free, but a burst of quick turns should not spawn one each


def refresh_account_after_turn(ws: Workspace, spec) -> bool:
    """Re-read the quota of the account that just worked, so the status line follows the work.

    Claude only reports its limits now and then, so without this the number stays where it was. Never raises.
    """
    try:
        if spec is None or spec.kind not in brains.PROGRAMS or spec.is_local:
            return False
        key = f"{spec.kind}:{spec.account}"
        if time.time() - ((homestore.usage(key) or {}).get("checked_at") or 0) < AFTER_TURN_MIN_GAP:
            return False
        command = brains.program_path(ws, spec.kind)
        return bool(command) and _refresh_account(spec.kind, command, spec.account)
    except Exception:  # noqa: BLE001  (a failed quota read must never disturb a chat)
        return False


def refreshing() -> bool:
    return _REFRESHING.locked()


def refresh_if_stale(ws: Workspace) -> bool:
    """Start a silent background refresh when readings are stale. Returns whether one is running."""
    if _REFRESHING.locked():
        return True
    if not is_stale(ws):
        return False
    threading.Thread(target=refresh, args=(ws, lambda _line: None), daemon=True, name="usage-auto-refresh").start()
    return True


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
