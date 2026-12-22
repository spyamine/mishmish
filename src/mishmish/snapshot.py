"""How a project stands, for a list of many: numbers and words, never what the work is about.

Looking changes nothing. It starts no program, asks no brain, and neither upgrades nor creates anything: what an older or newer
Mishmish left is reported as such. It is what the files say now, and `stale` marks what can't be relied on.
"""

from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from pathlib import Path

from .workspace import Workspace

WAIT = 0.5  # seconds for a store somebody is writing in
LATELY = 7 * 86400  # after that, a job nobody finished is no longer news
MAX_TASKS = 1000  # the newest of them, which hold whatever is still open


NOTHING = {"running": 0, "waiting": 0, "attention": 0, "unfinished": 0, "done": 0, "missions": 0}


def work(ws: Workspace, now: float) -> tuple[dict | None, dict | None, str]:
    """(work, checks, why neither could be read). Both are None when it couldn't."""
    from . import work_schema

    path = ws.root / "tasks" / "tasks.sqlite3"
    if not path.is_file():
        return dict(NOTHING), _checks([], 0, None, now), ""
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=WAIT)) as db:
            db.row_factory = sqlite3.Row
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version != work_schema.SCHEMA:
                return None, None, ("Open it once, so its tasks are brought up to date." if version < work_schema.SCHEMA else
                                    "Its tasks were saved by a newer Mishmish.")
            return _work(db, now), _checks(db.execute("""SELECT w.id, s.outcome, s.next_due, s.unmet FROM watches w
                LEFT JOIN watch_state s ON s.watch = w.id WHERE w.state = 'on'
                UNION ALL SELECT watch, outcome, next_due, unmet FROM watch_state WHERE watch = 'heartbeat' AND ?""",
                (bool(ws.config["heartbeat"].get("enabled")),)).fetchall(),
                db.execute("SELECT COUNT(*) FROM watches WHERE state = 'draft'").fetchone()[0],
                db.execute("SELECT * FROM work_leases WHERE job = 'checks'").fetchone(), now), ""
    except sqlite3.Error:
        return None, None, "Its tasks couldn't be read just now."


def _work(db, now: float) -> dict:
    from .tasks import _alive

    found = dict(NOTHING)
    live = set()
    for row in db.execute("""SELECT t.id, t.state, r.number, r.state AS run, r.owner, r.ended_at FROM tasks t
            LEFT JOIN runs r ON r.number = (SELECT MAX(number) FROM runs WHERE task = t.id)
            WHERE t.payload IS NULL ORDER BY t.rowid DESC LIMIT ?""", (MAX_TASKS,)):
        if row["run"] == "running" and _alive(row["owner"]):
            found["running"] += 1
            live.add((row["id"], row["number"]))
        elif row["state"] == "completed":
            found["done"] += 1
        elif row["state"] not in ("queued", "stopped"):
            found["attention" if (row["ended_at"] or now) > now - LATELY else "unfinished"] += 1  # it stopped before it was done
    found["waiting"] = sum((row["task"], row["attempt"]) in live for row in db.execute(
        "SELECT task, attempt FROM work_approvals WHERE state = 'pending' AND expires > ?", (now,)))
    for row in db.execute("SELECT state, runner FROM missions WHERE state NOT IN ('draft', 'completed', 'stopped')"):
        found["missions"] += 1
        found["attention"] += row["state"] in ("blocked", "interrupted", "failed") or row["state"] == "running" and not _alive(row["runner"])
    return found


def _checks(rows: list, drafts: int, lease, now: float) -> dict:
    from .tasks import _alive
    from .watches import GRACE, LOST, UNHEALTHY

    late = [min(row["unmet"] or row["next_due"], row["next_due"] or row["unmet"]) + GRACE < now for row in rows if row["unmet"] or row["next_due"]]
    return {"on": len(rows), "drafts": drafts, "failing": sum(row["outcome"] == UNHEALTHY for row in rows),
            "unknown": sum(row["outcome"] in (None, "unknown") for row in rows), "overdue": sum(late),
            "running": bool(lease and _alive(lease["pid"]) and now - lease["renewed_at"] < 2 * LOST)}


def brain(ws: Workspace, now: float) -> dict:
    """Whether a brain can answer, from what is remembered. A model on this computer isn't asked, so nobody knows about it."""
    from . import brains

    chain = brains.resolve_chain(ws)
    for spec in chain:
        if not spec.is_local and brains.health(ws, spec, now).ok:
            return {"state": "ready", "label": spec.label}
    if any(spec.is_local for spec in chain):
        return {"state": "unknown", "label": "only a model on this computer, which wasn't asked"}
    from . import presets

    return {"state": "unavailable", "label": "Private is on, and no model on this computer is set up" if presets.private(ws) else "no brain can answer now"}


def of(ws: Workspace, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    done, checks, problem = work(ws, now)
    try:
        able = brain(ws, now)
    except Exception:  # odd settings of one project must not hide the others
        able = {"state": "unknown", "label": "its settings couldn't be read"}
    return {"work": done, "checks": checks, "brain": able, "problem": problem, "stale": bool(problem), "changed": _changed(ws.root)}


def _changed(root: Path) -> float | None:
    """When something was last written in its record of work or its chats."""
    times = []
    for name in ("tasks/tasks.sqlite3", "sessions"):
        try:
            times.append((root / name).stat().st_mtime)
        except OSError:
            pass
    return max(times, default=None)
