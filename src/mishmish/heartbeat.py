"""Heartbeat: the mishmish wakes up on its own, reads HEARTBEAT.md, and only speaks up when needed.

Each beat:
1. is skipped outside `heartbeat.active_hours`, or when HEARTBEAT.md has no checks (no model call, no cost);
2. otherwise runs one agent turn in its own session ("heartbeat") with a short instruction;
3. a reply of HEARTBEAT_OK, and only that, means "all quiet": nothing is sent;
4. any other reply is an alert, delivered to the terminal (if open) and to Telegram / Discord;
5. no answer, no brain, a tool it needed but couldn't use, or no time left means unknown: never "all quiet". You hear it once.
"""

from __future__ import annotations

import datetime as dt
import re
import threading
import time
from dataclasses import dataclass
from typing import Callable

from . import garden, handoff, notices
from .schedule import in_active_hours, parse_active_hours, zone_of  # noqa: F401  (the hours are part of this module's public face)
from .tasks import TaskError
from .watches import HEALTHY, HEARTBEAT, SKIPPED, UNHEALTHY, UNKNOWN, Watches
from .workspace import Workspace

OK_TOKEN = "HEARTBEAT_OK"
SESSION = "heartbeat"
MIN_MINUTES = 1
MAX_MINUTES = 30  # for one unattended check, unless heartbeat.max_minutes says otherwise
NO_BRAIN = "no brain available"


@dataclass
class BeatResult:
    outcome: str  # healthy, unhealthy, unknown or skipped (see watches.py)
    message: str = ""
    delivered_to: tuple[str, ...] = ()


# ----------------------------------------------------------------------------- checklist
def checklist(ws: Workspace) -> str:
    """The actionable part of HEARTBEAT.md: comments, headings and blank lines removed."""
    path = ws.root / "HEARTBEAT.md"
    if not path.is_file():
        return ""
    text = re.sub(r"<!--.*?-->", "", path.read_text(encoding="utf-8"), flags=re.S)
    lines = [ln.rstrip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")).strip()


def build_prompt(now: dt.datetime, zone: str = "") -> str:
    return (
        f"[Heartbeat · {f'{now:%A %Y-%m-%d %H:%M} {zone}'.strip()}] This is your scheduled check-in, not a message from "
        "your human. Read HEARTBEAT.md (already in your context) and do the checks it lists that are due now, "
        "using your tools.\n"
        "- Look at today's daily note first: don't repeat an alert you already sent, and log what you check.\n"
        f"- If nothing needs your human's attention, reply with exactly {OK_TOKEN} and nothing else.\n"
        "- Otherwise reply with the short message for them (1–4 lines, plain text). It is delivered to them "
        "automatically (terminal, Telegram, Discord): don't call notify yourself for it."
    )


def is_ok(reply: str) -> bool:
    """All quiet? Accepts the bare token and light decoration around it. An empty reply says nothing."""
    text = (reply or "").strip().strip("`*_ .!")
    return text == OK_TOKEN or (text.startswith(OK_TOKEN) and len(text) <= len(OK_TOKEN) + 20)


# ----------------------------------------------------------------------------- asking a brain
def ask(agent, prompt: str, session: str, minutes: float, approver=None) -> tuple[str, str]:
    """One unattended turn that ends in (healthy | unhealthy | unknown, why or what). Only an explicit HEARTBEAT_OK is healthy.
    With somebody there to answer questions (`approver`), it may take as long as they do."""
    turns = getattr(agent, "last_turns", {})
    turns.pop(session, None)
    late = threading.Event()

    def expire() -> None:
        late.set()
        getattr(agent, "cancel", lambda session: None)(session)

    timer = threading.Timer(minutes * 60, expire)
    timer.daemon = True
    if approver is None:
        timer.start()
    try:
        reply = (agent.run(prompt, session_id=session, channel="heartbeat", approver=approver) or "").strip()
    except Exception as error:
        return UNKNOWN, f"{type(error).__name__}: {error}"
    finally:
        timer.cancel()
    info = turns.get(session) or {}
    if late.is_set():
        return UNKNOWN, f"It took longer than {minutes:g} minutes, so it was ended."
    if info.get("floor"):
        return UNKNOWN, NO_BRAIN
    if info.get("stopped") or info.get("failed") or info.get("started") is False:
        return UNKNOWN, "It ended before the check was done."
    if not reply:
        return UNKNOWN, "The brain gave no answer."
    if info.get("legume"):  # what it couldn't check isn't passing
        if is_ok(reply) and info.get("blocked"):
            return UNKNOWN, "SKIPPED in legume mode, needs a real brain: " + ", ".join(sorted(set(info["blocked"])))
        if all(line.lstrip("-*• ").startswith("SKIPPED") for line in reply.splitlines() if line.strip()):
            return UNKNOWN, reply
    return (HEALTHY, OK_TOKEN) if is_ok(reply) else (UNHEALTHY, reply)


# ----------------------------------------------------------------------------- one beat
def beat(agent, now: dt.datetime | None = None, force: bool = False, approver=None) -> BeatResult:
    """Run one heartbeat. `force` ignores enabled/active hours (but still needs a checklist).

    Scheduled beats have nobody to ask, so in careful/strict mode risky steps are skipped and the mishmish
    mentions them in its alert. A manual beat (`/heartbeat`) can pass the terminal's approver.
    """
    ws = agent.ws
    ws.reload()
    cfg = ws.config["heartbeat"]
    if not force and not cfg.get("enabled"):
        return BeatResult(SKIPPED, "heartbeat is off")
    try:
        zone = zone_of(ws)
        wall = now or zone.at(time.time())
        moment = wall.timestamp() if wall.tzinfo else zone.instant(wall)
        watches = Watches(ws)
        skipped = ("outside active hours" if not force and not in_active_hours(cfg.get("active_hours"), wall) else
                   "HEARTBEAT.md has no checks yet" if not checklist(ws) else "")
        if skipped:
            if cfg.get("enabled"):
                watches.skip(HEARTBEAT, skipped, moment)
            return BeatResult(SKIPPED, skipped)
        run = watches.start(HEARTBEAT, moment)
    except (ValueError, TaskError) as error:  # a schedule it can't read, or a store it can't open
        return BeatResult(UNKNOWN, str(error))
    outcome, text = UNKNOWN, "It ended before the check was done."
    began, key = time.monotonic(), ""
    try:
        if cfg.get("fresh_session", True):
            agent.reset(SESSION)
        outcome, text = ask(agent, build_prompt(wall, zone.name), SESSION, float(cfg.get("max_minutes") or MAX_MINUTES), approver)
    finally:
        # The switch message already said that no brain is left, and why.
        key = watches.finish(run, outcome, text, moment + time.monotonic() - began, every_time=True, quiet=text == NO_BRAIN,
                             audience=notices.ALERTS if cfg.get("notify", True) else None)
    if outcome == HEALTHY:
        text = garden.pun("idle")
    elif outcome == UNKNOWN:
        text = handoff.redacted(ws, text, 500)
    return BeatResult(outcome, text, notices.flush(ws, key) if key else ())


# ----------------------------------------------------------------------------- the scheduler
class Heartbeat:
    """Background thread that beats every `heartbeat.every_minutes` while the mishmish runs."""

    def __init__(self, agent, on_result: Callable[[BeatResult], None] | None = None,
                 clock: Callable[[], dt.datetime | None] = lambda: None):
        self.agent = agent
        self.on_result = on_result or (lambda r: None)
        self.clock = clock
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last: BeatResult | None = None

    def interval_seconds(self) -> float:
        value = self.agent.ws.config["heartbeat"].get("every_minutes")
        minutes = 30.0 if value is None else float(value)
        return max(minutes, MIN_MINUTES) * 60

    def start(self) -> "Heartbeat":
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True, name="mishmish-heartbeat")
            self._thread.start()
        return self

    def _run(self) -> None:
        while not self._stop.wait(self.interval_seconds()):
            self.tick()

    def tick(self) -> BeatResult:
        try:
            result = beat(self.agent, now=self.clock())
        except Exception as e:  # never let the scheduler die
            result = BeatResult(UNKNOWN, f"{type(e).__name__}: {e}")
        self.last = result
        notices.flush(self.agent.ws)  # what couldn't be sent earlier
        if result.outcome != SKIPPED:
            self.on_result(result)
        return result

    def stop(self) -> None:
        self._stop.set()


def describe(ws: Workspace) -> str:
    cfg = ws.config["heartbeat"]
    hours = cfg.get("active_hours") or "all day"
    try:
        hours += f" {zone_of(ws).name}" if cfg.get("active_hours") else ""
    except ValueError as error:
        hours += f" ({error})"
    checks = checklist(ws)
    n = len(checks.splitlines()) if checks else 0
    state = "on" if cfg.get("enabled") else "off"
    return f"{state} · every {cfg.get('every_minutes', 30)} min · {hours} · {n} check{'s' if n != 1 else ''} in HEARTBEAT.md"
