"""Heartbeat: the mishmish wakes up on its own, reads HEARTBEAT.md, and only speaks up when needed.

Each beat:
1. is skipped outside `heartbeat.active_hours`, or when HEARTBEAT.md has no checks (no model call, no cost);
2. otherwise runs one agent turn in its own session ("heartbeat") with a short instruction;
3. a reply of HEARTBEAT_OK means "all quiet": nothing is sent;
4. any other reply is an alert, delivered to the terminal (if open) and to Telegram / Discord.
"""

from __future__ import annotations

import datetime as dt
import re
import threading
from dataclasses import dataclass
from typing import Callable

from . import garden
from .workspace import Workspace

OK_TOKEN = "HEARTBEAT_OK"
SESSION = "heartbeat"
MIN_MINUTES = 1


@dataclass
class BeatResult:
    status: str  # "ok" | "alert" | "skipped" | "error"
    message: str = ""
    delivered_to: tuple[str, ...] = ()


# ----------------------------------------------------------------------------- checklist & schedule
def checklist(ws: Workspace) -> str:
    """The actionable part of HEARTBEAT.md: comments, headings and blank lines removed."""
    path = ws.root / "HEARTBEAT.md"
    if not path.is_file():
        return ""
    text = re.sub(r"<!--.*?-->", "", path.read_text(encoding="utf-8"), flags=re.S)
    lines = [ln.rstrip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")).strip()


def parse_active_hours(spec: str | None) -> tuple[dt.time, dt.time] | None:
    """"08:00-22:00" -> (08:00, 22:00). Empty/None means always active. Overnight ranges wrap."""
    if not spec or not str(spec).strip():
        return None
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*", str(spec))
    if not m:
        raise ValueError(f"active_hours must look like 08:00-22:00, got {spec!r}")
    h1, m1, h2, m2 = map(int, m.groups())
    return dt.time(h1 % 24, m1), dt.time(h2 % 24, m2)


def in_active_hours(spec: str | None, now: dt.datetime) -> bool:
    window = parse_active_hours(spec)
    if window is None:
        return True
    start, end = window
    t = now.time()
    if start <= end:
        return start <= t < end
    return t >= start or t < end  # overnight, e.g. 22:00-06:00


def build_prompt(now: dt.datetime) -> str:
    return (
        f"[Heartbeat · {now.strftime('%A %Y-%m-%d %H:%M')}] This is your scheduled check-in, not a message from "
        "your human. Read HEARTBEAT.md (already in your context) and do the checks it lists that are due now, "
        "using your tools.\n"
        "- Look at today's daily note first: don't repeat an alert you already sent, and log what you check.\n"
        f"- If nothing needs your human's attention, reply with exactly {OK_TOKEN} and nothing else.\n"
        "- Otherwise reply with the short message for them (1–4 lines, plain text). It is delivered to them "
        "automatically (terminal, Telegram, Discord): don't call notify yourself for it."
    )


def is_ok(reply: str) -> bool:
    """All quiet? Accepts the bare token, light decoration around it, or an empty reply."""
    text = (reply or "").strip().strip("`*_ .!")
    if not text:
        return True
    return text == OK_TOKEN or (text.startswith(OK_TOKEN) and len(text) <= len(OK_TOKEN) + 20)


# ----------------------------------------------------------------------------- one beat
def deliver(ws: Workspace, message: str) -> tuple[str, ...]:
    """Send an alert to the paired Telegram chat and/or the Discord webhook, if set up."""
    from .tools import send_notification

    ws.reload()
    try:
        sent, _ = send_notification(ws, f"🌿 {ws.name}: {message}")
    except Exception:
        return ()
    return tuple(sent)


def beat(agent, now: dt.datetime | None = None, force: bool = False,
         send: Callable[[Workspace, str], tuple[str, ...]] = deliver, approver=None) -> BeatResult:
    """Run one heartbeat. `force` ignores enabled/active hours (but still needs a checklist).

    Scheduled beats have nobody to ask, so in careful/strict mode risky steps are skipped and the mishmish
    mentions them in its alert. A manual beat (`/heartbeat`) can pass the terminal's approver.
    """
    ws = agent.ws
    ws.reload()
    cfg = ws.config["heartbeat"]
    now = now or dt.datetime.now()
    if not force and not cfg.get("enabled"):
        return BeatResult("skipped", "heartbeat is off")
    if not force and not in_active_hours(cfg.get("active_hours"), now):
        return BeatResult("skipped", "outside active hours")
    if not checklist(ws):
        return BeatResult("skipped", "HEARTBEAT.md has no checks yet")
    if cfg.get("fresh_session", True):
        agent.reset(SESSION)
    try:
        reply = agent.run(build_prompt(now), session_id=SESSION, channel="heartbeat", approver=approver)
    except Exception as e:
        return BeatResult("error", f"{type(e).__name__}: {e}")
    info = getattr(agent, "last_turns", {}).get(SESSION) or {}
    if info.get("floor"):  # no brain at all: say why once through the switch message, not on every beat
        return BeatResult("skipped", "no brain available")
    if info.get("legume") and is_ok(reply) and info.get("blocked"):  # it couldn't check, so that isn't passing
        reply = "SKIPPED in legume mode, needs a real brain: " + ", ".join(sorted(set(info["blocked"])))
    if is_ok(reply):
        return BeatResult("ok", garden.pun("idle"))
    reply = reply.strip()
    return BeatResult("alert", reply, send(ws, reply) if cfg.get("notify", True) else ())


# ----------------------------------------------------------------------------- the scheduler
class Heartbeat:
    """Background thread that beats every `heartbeat.every_minutes` while the mishmish runs."""

    def __init__(self, agent, on_result: Callable[[BeatResult], None] | None = None,
                 clock: Callable[[], dt.datetime] = dt.datetime.now):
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
            result = BeatResult("error", f"{type(e).__name__}: {e}")
        self.last = result
        if result.status != "skipped":
            self.on_result(result)
        return result

    def stop(self) -> None:
        self._stop.set()


def describe(ws: Workspace) -> str:
    cfg = ws.config["heartbeat"]
    hours = cfg.get("active_hours") or "all day"
    checks = checklist(ws)
    n = len(checks.splitlines()) if checks else 0
    state = "on" if cfg.get("enabled") else "off"
    return f"{state} · every {cfg.get('every_minutes', 30)} min · {hours} · {n} check{'s' if n != 1 else ''} in HEARTBEAT.md"
