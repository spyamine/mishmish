"""What a mission may use, and what it has used.

The attempts themselves are the account: nothing else is counted, so changing the brain, restarting Mishmish or resuming a
task by hand can't start the count again. Tasks.claim asks `refusal` in the transaction that starts an attempt, and the worker
is ended when `overrun` answers. Only the owner moves a limit, with Missions.extend, and the approved plan stays as it was.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Callable

AMOUNTS = ("attempts", "minutes", "usage")  # `usage`: percentage points of each account's longest limit, added up
TABLE = """CREATE TABLE mission_extensions (
    id INTEGER PRIMARY KEY, mission TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, minutes INTEGER NOT NULL DEFAULT 0,
    usage INTEGER NOT NULL DEFAULT 0, deadline TEXT, seen INTEGER NOT NULL, origin TEXT, request TEXT UNIQUE, at REAL NOT NULL)"""


def now() -> float:
    return time.time()


def passed(deadline: str | None) -> bool:
    return bool(deadline) and datetime.fromisoformat(deadline).timestamp() <= now()


def tasks_of(mission: str) -> str:
    """Matches the request key of every task the mission ever made, also one that was done again since as another task."""
    return f"mission:{mission}:%"


def mission_of(db, task: str) -> str | None:
    row = db.execute("""SELECT m.id FROM tasks t JOIN missions m ON t.request LIKE 'mission:' || m.id || ':%'
                        WHERE t.id = ?""", (task,)).fetchone()
    return row["id"] if row else None


def limits(db, mission: str) -> dict:
    """The plan's limits with what the owner added since. A limit that was never set is None."""
    plan = json.loads(db.execute("SELECT plan FROM mission_plans WHERE mission = ? ORDER BY revision DESC LIMIT 1",
                                 (mission,)).fetchone()["plan"])
    found = {name: plan["budget"].get(name) for name in AMOUNTS} | {"deadline": plan["deadline"]}
    for row in db.execute("SELECT * FROM mission_extensions WHERE mission = ? ORDER BY id", (mission,)):
        for name in AMOUNTS:
            if found[name] is not None:
                found[name] += row[name]
        found["deadline"] = row["deadline"] or found["deadline"]
    return found


def spent(db, mission: str) -> dict:
    """`unknown` lists the attempts whose usage couldn't be measured, so `usage` is the least it can have been."""
    rows = db.execute("""SELECT number, state, seconds, clock, charged, used FROM runs
                         WHERE task IN (SELECT id FROM tasks WHERE request LIKE ?) ORDER BY number""", (tasks_of(mission),)).fetchall()
    return {"attempts": sum(row["charged"] for row in rows),
            "seconds": sum(row["seconds"] + (max(0, now() - row["clock"]) if row["clock"] is not None else 0) for row in rows),
            "usage": sum(row["used"] or 0 for row in rows), "unknown": [row["number"] for row in rows if row["used"] is None]}


def _time_reached(limit: dict, used: dict) -> str:
    if passed(limit["deadline"]):
        return "The deadline has passed."
    if used["seconds"] >= limit["minutes"] * 60:
        return f"The {limit['minutes']} minutes of work this mission may take are used."
    return ""


def refusal(db, mission: str, measurable: Callable[[], bool] | None = None) -> str:
    """Why no attempt may start now, or "". `measurable` tells whether the account it would use reports its usage."""
    limit, used = limits(db, mission), spent(db, mission)
    reason = _time_reached(limit, used)
    if not reason and used["attempts"] >= limit["attempts"]:
        reason = f"The {limit['attempts']} attempts this mission may make are used."
    if not reason and limit["usage"] is not None:
        looked = db.execute("SELECT MAX(seen) FROM mission_extensions WHERE mission = ? AND usage > 0", (mission,)).fetchone()[0] or 0
        unknown = [str(number) for number in used["unknown"] if number > looked]
        if used["usage"] >= limit["usage"]:
            reason = f"The {limit['usage']} points of subscription limits this mission may use are used."
        elif unknown:
            reason = f"What attempt {', '.join(unknown)} used is unknown, so the usage limit can't be kept."
        elif measurable and not measurable():
            return ("This account hasn't reported its usage, so the usage limit can't be kept. Run /brain refresh, then resume.")
    return f"{reason} Extend the mission to go on." if reason else ""


def overrun(db, task: str) -> str:
    """Why a running attempt must end now, or "". Usage isn't here: it is only known once the attempt is over."""
    mission = mission_of(db, task)
    return _time_reached(limits(db, mission), spent(db, mission)) if mission else ""
