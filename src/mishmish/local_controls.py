"""Interpret direct owner requests before steering, handoff, or a provider call."""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import accounts, brain_cli, brains, permissions, quota_refresh


@dataclass(frozen=True)
class Switch:
    target: str
    task: str = ""
    best: bool = False


_PROVIDER = r"claude(?:[ _-]code)?|codex"
_TARGET = rf"(?:(?:{_PROVIDER})(?:@[\w-]+)?|[\w-]+)"
_TASK = r"(?:work on|continue|implement|build|fix|run|finish|start|review|test|write|update)"
BUSY = "A task is running. Wait for it to finish or use /stop before switching brains."


def _target(raw: str) -> str:
    kind, sep, name = raw.partition("@")
    if kind.lower() == "codex":
        return "codex" + sep + name
    if re.fullmatch(r"claude(?:[ _-]code)?", kind, re.I):
        return "claude_code" + sep + name
    return raw


def switch_request(text: str) -> Switch | None:
    """Only a complete directive counts. Never interpret snippets inside pasted material."""
    text = text.strip()
    if len(text.splitlines()) != 1 and not text.lower().startswith("/brain "):
        return None
    best = brain_cli.best_request(text)
    if best:
        return Switch(*best, best=True)
    explicit = re.fullmatch(rf"/brain\s+use\s+({_TARGET})(?:\s+(.+))?", text, re.I | re.S)
    if explicit and explicit[1].lower() in (*brains.API_KINDS, "worker", "legume"):
        return None  # other providers retain their setup and monthly cap checks
    if explicit:
        return Switch(_target(explicit[1]), (explicit[2] or "").strip())
    text = re.sub(r"^please\s+", "", text, flags=re.I).rstrip(".!")
    match = re.fullmatch(
        rf"(switch(?: (?:the )?brain)? to|change (?:the )?brain to|use|continue (?:with|using)) "
        rf"(?:account )?({_TARGET})(?: account)?(?:\s*,?\s+and (.+))?", text, re.I)
    if match:
        verb, raw, task = match.groups()
        task = task or ("continue" if verb.lower().startswith("continue") else "")
        explicit_switch = "brain" in verb.lower() or " account " in text.lower() or text.lower().endswith(" account")
    else:
        match = re.fullmatch(rf"({_TASK} .+?) (?:using|with) ({_TARGET})", text, re.I)
        if not match:
            return None
        task, raw = match.groups()
        explicit_switch = False
    target = _target(raw)
    # Leave ordinary tasks like "build the docs with sphinx" alone.
    if not explicit_switch and target.partition("@")[0] not in brains.PROGRAMS and not any(
            target in accounts.all_accounts(kind) for kind in brains.PROGRAMS):
        return None
    return Switch(target, task)


def select(ws, request: Switch, channel: str) -> tuple[str, str]:
    """A specific task is pinned. Standalone switches report any normal failover."""
    if request.task and permissions.profile(ws, channel) in ("developer", "autonomous"):
        problem = permissions.probe(ws)
        if problem:
            raise ValueError(f"Project write check failed: {problem}")
    if request.best:
        spec, left = brain_cli.prefer_best(ws, request.target)
    else:
        spec = brain_cli.select_project_account(ws, request.target)
        left = None
    return spec.project_entry, brain_cli.selection_notice(ws, spec, task=bool(request.task), left=left)


def direct_reply(ws, text: str, channel: str) -> str | None:
    """Local shortcuts also work in dashboard chat and mish ask, without a model."""
    if channel == "cli" and re.match(r"^/permissions\s+\S", text):
        return "Change permissions in terminal chat or with mish permissions PROFILE."
    reply = permissions.command(ws, text, channel)
    if reply is not None:
        return reply
    action = quota_refresh.chat_request(text)
    if action:
        return quota_refresh.chat_reply(ws, action)
    if re.fullmatch(r"(?:what|which) (?:brain|account) (?:is active|am i using|are you using)\??", text, re.I):
        return "\n".join(brain_cli.status_lines(ws))
    if re.match(r"^/brain(?:\s|$)", text, re.I):
        parts = text.split()
        action = parts[1].lower() if len(parts) > 1 else ""
        if (action in ("", "list", "doctor", "mode", "level", "chain", "order", "checkins", "why", "preset", "price", "results")
                or (action == "account" and len(parts) == 2)
                or (action == "use" and len(parts) == 3 and parts[2] in (*brains.API_KINDS, "worker", "legume"))):
            return brain_cli.chat_command(ws, text)
        return "Use /brain use NAME [TASK], /brain best PROVIDER [TASK] or open the Brains page."
    return None
