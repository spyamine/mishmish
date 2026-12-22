"""What you see of the scheduled checks and the commands that steer them, the same from every interface.

`overview` gives facts, `text` puts one check in words. Who may see or change what is decided in watches.py, before anything is
looked up. A brain can only draft a check: making, silencing or approving one is the owner's.
"""

from __future__ import annotations

import threading
import time

from . import checks, notices, tasks
from .heartbeat import checklist
from .mission_view import from_a_brain, json_file
from .runtime import run_watch
from .safety import printable
from .schedule import DAYS
from .tools import Tool, _schema
from .watches import CHANGES, CHECKS, DRAFT, HEARTBEAT, MISSIONS, OFF, ON, Watches, authorize, delivery_text, heartbeat_schedule, missed_text, overdue, working
from .work_service import WorkRefused, WorkRequest
from .workspace import Workspace

ACTIONS = ("list", "status", "new", *CHANGES, "run")
HELP = ("/watch list · /watch status ID · /watch approve ID · /watch run ID\n"
        "/watch pause ID · /watch resume ID · /watch off ID\n"
        "On this computer: /watch new FILE. Or tell me what to keep an eye on, and I draft it.")


# ----------------------------------------------------------------------------- facts
def _tells(ws: Workspace, tell: str) -> str:
    if tell == "nobody":
        return "nobody. You see it here"
    found = [channel if channel != "webhook" else "Discord channel" for channel, _ in notices.recipients(ws, checks.TELLS[tell])]
    where = "your alert chats" if tell == "alerts" else "your own private chats"
    return where + (f" ({', '.join(dict.fromkeys(found))})" if found else ". None is set up, so you only see it here")


def _item(ws: Workspace, watches: Watches, identity: str, now: float) -> dict:
    """One check, whether it is yours or the check-in that works through HEARTBEAT.md."""
    if identity == HEARTBEAT:
        cfg, schedule = ws.config["heartbeat"], heartbeat_schedule(ws)
        count = len(checklist(ws).splitlines())
        found = {"title": "Check-ins", "state": ON if cfg.get("enabled") else OFF, "kind": HEARTBEAT, "definition": None,
                 "looks_at": f"your brain works through the {count} checks in HEARTBEAT.md" if count else "HEARTBEAT.md has no checks yet",
                 "tells": _tells(ws, "alerts" if cfg.get("notify", True) else "nobody"), "limits": f"at most {cfg.get('max_minutes')} minutes each"}
    else:
        row = watches.get(identity)
        definition = row["definition"]
        schedule, after = checks.schedule_of(ws, definition), definition["after"]
        found = {"title": definition["title"], "state": row["state"], "kind": definition["check"]["kind"], "definition": definition,
                 "looks_at": checks.looks_at(definition["check"]),
                 "tells": _tells(ws, definition["tell"]) + ("" if after == 1 else f", after {after} failures in a row"),
                 "limits": f"at most {definition['per_day']} answers in 24 hours, {definition['minutes']} minutes each"
                           if "per_day" in definition else ""}
    state = watches.state(identity)
    on = found["state"] == ON
    since = max((state["last_attempt"] or 0, state["since"])) if state else now
    known = {name: state[name] if state else None for name in ("outcome", "last_attempt", "last_success", "last_confirmed", "skipped_at")}
    due = (state and state["next_due"] or schedule.next(since)) if on else None
    clock = schedule.zone
    return {"id": identity, **found, **known, "when": schedule.text(), "timezone": clock.name,
            "reason": state["reason"] if state else "", "evidence": state["evidence"] if state else "",
            "skipped": state["skipped"] if state else "", "next_due": due,
            "overdue": on and overdue(schedule, state, now), "delivery": delivery_text(state["delivery"]) if state else "",
            "times": {name: clock.text(value) for name, value in (("last_attempt", known["last_attempt"]), ("last_success", known["last_success"]),
                                                                  ("next_due", due))}}


def shown_state(item: dict) -> str:
    """In a word or two. What isn't known is never shown as fine."""
    if item["state"] != ON:
        return "not approved" if item["state"] == DRAFT else item["state"]
    return f"{item['outcome'] or 'not checked yet'}{' · overdue' if item['overdue'] else ''}"


def overview(ws: Workspace, request: WorkRequest, now: float | None = None) -> dict:
    authorize(ws, request, "status")
    ws, now = Workspace(ws.root), time.time() if now is None else now
    watches = Watches(ws)
    found, problems = [], []
    for identity in (HEARTBEAT, *(row["id"] for row in watches.all())):
        try:
            item = _item(ws, watches, identity, now)
            found.append({**item, "shown": shown_state(item)})
        except ValueError as error:  # a timezone or hours this computer can't read
            problems.append(f"{identity}: {error}")
    return {"checks": found, "problems": problems, "by": working(ws, CHECKS, now), "missions_by": working(ws, MISSIONS, now),
            "approvals": _approvals(watches.store)}


def _approvals(store: tasks.Tasks) -> list[dict]:
    """What a worker waits for. Answering one goes through its task, like always."""
    if not store.path.is_file():
        return []
    with store._db() as db:
        rows = db.execute("SELECT id, task, attempt, summary FROM work_approvals WHERE state = 'pending' AND expires > ? ORDER BY rowid",
                          (time.time(),)).fetchall()
        return [{**dict(row), "summary": printable(row["summary"])[:200]} for row in rows if store.active_attempt(db, row["task"], row["attempt"])]


def one(ws: Workspace, request: WorkRequest, watch: str, now: float | None = None) -> dict:
    authorize(ws, request, "status")
    ws = Workspace(ws.root)
    watches = Watches(ws)
    item = _item(ws, watches, watch, time.time() if now is None else now)
    schedule = checks.schedule_of(ws, item["definition"]) if item["definition"] else heartbeat_schedule(ws)
    runs = [{**run, "at": schedule.zone.text(run["started_at"]), "missed": missed_text(schedule, run)} for run in watches.runs(watch)]
    return {**item, "shown": shown_state(item), "runs": runs, "by": working(ws, CHECKS, now)}


# ----------------------------------------------------------------------------- in words
def text(item: dict) -> str:
    lines = [f"Check {item['id']} · {item['shown']}", item["title"], f"What: {item['looks_at']}", f"When: {item['when']}",
             f"Tells: {item['tells']}"]
    if item["limits"]:
        lines.append(f"Limits: {item['limits']}")
    if item["last_attempt"]:
        lines += [f"Last success: {item['times']['last_success']}", f"Last try: {item['times']['last_attempt']} · {item['outcome']}"]
        if item["reason"] or item["evidence"]:
            lines.append(printable(item["reason"] or item["evidence"])[:500])
    if item["skipped_at"] and item["skipped_at"] > (item["last_attempt"] or 0):
        lines.append(f"Skipped since: {item['skipped']}")
    if item["delivery"]:
        lines.append(f"Last message: {item['delivery']}")
    if item["state"] == ON:
        lines += [f"Next: {item['times']['next_due']}", by_text(item["by"])]
    elif item["state"] == DRAFT:
        lines += ["Not approved. It isn't made before you approve it.", f"/watch approve {item['id']}"]
    elif item["id"] != HEARTBEAT:
        lines.append(f"/watch {'approve' if item['state'] == OFF else 'resume'} {item['id']}")
    if item["runs"]:
        lines += ["Recent:", *(f"  {run['at']} · {run['outcome'] or 'being checked'}" + (f" · {run['missed']}" if run["missed"] else "")
                               for run in item["runs"][:5])]
    return "\n".join(lines)


def by_text(by: str) -> str:
    return f"Checks are made by {by}." if by else "Nothing makes the checks now. Leave `mishmish chat` or `mishmish serve` open."


def list_text(found: dict) -> str:
    waiting = [f"Waits for your approval: {item['summary']} · /delegate status {item['task']}" for item in found["approvals"]]
    if any(item["state"] == ON for item in found["checks"]):
        waiting.insert(0, by_text(found["by"]))
    if found["missions_by"]:
        waiting.append(f"Missions go on by themselves in {found['missions_by']}.")
    return "\n".join([*(f"{item['id']} · {item['shown']} · {item['title']} · {item['when']}" for item in found["checks"]), *found["problems"], *waiting])


# ----------------------------------------------------------------------------- commands
def change(ws: Workspace, request: WorkRequest, watch: str, operation: str) -> None:
    if watch != HEARTBEAT:
        Watches(ws).change(request, watch, operation)
        return
    authorize(ws, request, "stop" if operation in ("pause", "off") else "approve", owner_only=True)
    if CHANGES[operation] == ON and not ws.config["heartbeat"].get("enabled"):
        Watches(ws).restarted(HEARTBEAT)
    ws.save_config({"heartbeat": {"enabled": CHANGES[operation] == ON}})


def run_now(ws: Workspace, request: WorkRequest, watch: str, agent=None) -> str:
    """Make a check now, also a paused one."""
    authorize(ws, request, "approve", owner_only=True)
    if watch == HEARTBEAT:
        from .heartbeat import beat

        result = beat(agent, force=True)
    else:
        result = run_watch(ws, watch, agent)
    return f"{result.outcome}: {result.message}"


def needs_brain(ws: Workspace, watch: str) -> bool:
    return watch == HEARTBEAT or Watches(ws).get(watch)["definition"]["check"]["kind"] == "ask"


def command(ws: Workspace, request: WorkRequest, action: str, text_: str = "", agent=None) -> str:
    """Every `/watch` command, answered in words. What can't be done is said, not raised."""
    try:
        return _command(ws, request, action, text_.strip(), agent)
    except (WorkRefused, tasks.TaskError, ValueError) as error:
        return str(error)


def _command(ws: Workspace, request: WorkRequest, action: str, words: str, agent) -> str:
    authorize(ws, request, "status")  # who may ask comes before what they asked
    if action == "list" and not words:
        return list_text(overview(ws, request))
    if action == "new" and words:
        return text(one(ws, request, Watches(ws).define(request, json_file(ws, request, words, "check"))))
    if action not in ("status", "run", *CHANGES) or len(words.split()) != 1:
        raise WorkRefused(HELP)
    if action in CHANGES:
        change(ws, request, words, action)
    elif action == "run":
        authorize(ws, request, "approve", owner_only=True)
        if needs_brain(ws, words) and request.origin != "cli":  # an answer can take minutes, and this chat stays free
            threading.Thread(target=run_now, args=(ws, request, words, agent), daemon=True, name="mishmish-check").start()
            return f"Checking. /watch status {words} shows what it found."
        run_now(ws, request, words, agent)
    return text(one(ws, request, words))


# ----------------------------------------------------------------------------- a brain's draft
def _draft(ws: Workspace, args: dict) -> str:
    request = from_a_brain(ws, "a scheduled check")
    watch = Watches(ws).define(request, args)
    return (f"{text(one(ws, request, watch))}\n\nSaved as a draft. It isn't made before your human approves it, and you can't. Sum it "
            f"up for them, and say they can approve it with /watch approve {watch} or on the Work page.")


def tool_list() -> list[Tool]:
    text_, number = {"type": "string"}, {"type": "integer", "minimum": 1}
    look = _schema({"kind": {**text_, "enum": list(checks.KINDS), "description": "; ".join(f"{name}: {what}" for name, what in checks.KINDS.items())},
                    "path": {**text_, "description": "for file and tests: inside the project"},
                    "hours": {**number, "description": "for file: how old it may be. For tests: optional, the same"},
                    "question": {**text_, "description": "for ask: what to find out, and what counts as wrong"}}, ["kind"])
    when = _schema({"every": {**number, "description": "minutes"}, "hours": {**text_, "description": "with every: only then, like 08:00-22:00"},
                    "at": {**text_, "description": "or a time of day, like 09:00"},
                    "days": {"type": "array", "items": {**text_, "enum": list(DAYS)}, "description": "with at"}}, [])
    return [Tool("draft_watch",
                 "Draft a scheduled check when your human wants something watched. Prefer `file` or `tests`, which use no brain and cost "
                 "nothing; use `ask` only for what needs judgement. It is only a draft, which they read and approve. Reminders and loose "
                 "notes belong in HEARTBEAT.md instead.",
                 _schema({"title": text_, "check": look, "schedule": when, "timezone": {**text_, "description": "like Europe/Paris; left out, this computer's"},
                          "tell": {**text_, "enum": list(checks.TELLS), "description": "alerts: their alert chats (default); owner: only their own private chats"},
                          "after": {**number, "description": "failures in a row before they are told"},
                          "minutes": {**number, "description": "for ask: how long one answer may take"},
                          "per_day": {**number, "description": "for ask: answers in 24 hours at most"}}, ["title", "check", "schedule"]), _draft)]
