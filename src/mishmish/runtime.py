"""Making the checks: one of them now."""

from __future__ import annotations

import time

from . import checks, notices
from .heartbeat import OK_TOKEN, BeatResult, ask
from .safety import printable
from .watches import ON, PAUSED, SKIPPED, UNKNOWN, Watches
from .tasks import TaskError
from .workspace import Workspace

NOT_DONE = "It ended before the check was done."


def _question(definition: dict, shown: str) -> str:
    return (f"[Scheduled check · {shown}] This is one check your human set up and approved, not a message from them. Only make this "
            "one, not the ones in HEARTBEAT.md. Look, and change nothing.\n\n"
            f"{definition['check']['question']}\n\n"
            f"- If all is well, reply with exactly {OK_TOKEN} and nothing else.\n"
            "- If something is wrong, reply with a short message for them (1–4 lines, plain text). It is delivered automatically.\n"
            "- If you couldn't find out, say so. Never report as fine what you didn't check.")


def run_watch(ws: Workspace, watch: str, agent=None, now: float | None = None) -> BeatResult:
    """Make one check and record it. Only `ask` needs a brain: the others read a file."""
    watches, now = Watches(ws), time.time() if now is None else now
    found = watches.get(watch)
    definition = found["definition"]
    if found["state"] not in (ON, PAUSED):
        raise TaskError("Approve this check first. Nothing was done.")
    asking = definition["check"]["kind"] == "ask"
    if asking and watches.answers_today(watch, now) >= definition["per_day"]:
        reason = f"it already asked your brain {definition['per_day']} times in 24 hours"
        watches.skip(watch, reason, now)
        return BeatResult(SKIPPED, reason)
    run, began, outcome, text = watches.start(watch, now), time.monotonic(), UNKNOWN, NOT_DONE
    try:
        if not asking:
            outcome, text = checks.look(ws, definition["check"], now)
        elif agent is None:
            text = "No brain is set up here."
        else:
            session = f"watch-{watch}"
            agent.reset(session)
            shown = checks.schedule_of(ws, definition).zone.text(now)
            outcome, text = ask(agent, _question(definition, shown), session, definition["minutes"])
    finally:
        key = watches.finish(run, outcome, text, now + time.monotonic() - began, title=definition["title"],
                             after=definition["after"], audience=checks.TELLS[definition["tell"]])
    return BeatResult(outcome, printable(text), notices.flush(ws, key) if key else ())
