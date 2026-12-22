"""What waits for your answer, in every project of this computer.

Only that something waits: in which project, for which job, until when. What it is about, and the answer, belong to that project:
the page opens it there, where who you are, the job, the action, the time left and today's permissions are looked at again, and
one yes is used once (see work_approval.py and safety.py). So this list can't approve anything, and nothing here is a permission.
"""

from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from pathlib import Path

from . import projects, snapshot

JOB, CHAT, MISSION, CHECK = "job", "chat", "mission", "check"
WAITING, STOPPED = "waiting", "stopped"
SHOWN = 100
ABOUT = {
    JOB: "A job asks before it does something",
    CHAT: "The chat asks before it does something",
    MISSION: "A mission's plan waits for you to approve it",
    CHECK: "A scheduled check waits for you to approve it",
}
GONE = "A job asked something, but what ran it is gone, so an answer would reach nobody. Open it and resume the job: it asks again."


def _of_the_store(path: Path, now: float) -> list[dict]:
    from .tasks import _alive
    from .work_schema import SCHEMA

    if not path.is_file():
        return []
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=snapshot.WAIT)) as db:
            db.row_factory = sqlite3.Row
            if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA:
                return []  # its row in the Garden says so
            found = []
            for row in db.execute("""SELECT a.task, a.attempt, a.expires, r.state, r.owner FROM work_approvals a
                    JOIN runs r ON r.task = a.task AND r.number = a.attempt
                    WHERE a.state = 'pending' AND a.expires > ? AND a.attempt = (SELECT MAX(number) FROM runs WHERE task = a.task)
                    ORDER BY a.expires LIMIT ?""", (now, SHOWN)):
                live = row["state"] == "running" and _alive(row["owner"]) and not db.execute(
                    "SELECT 1 FROM work_controls WHERE task = ? AND attempt = ? AND operation = 'stop' AND state = 'requested'",
                    (row["task"], row["attempt"])).fetchone()
                found.append({"kind": JOB, "id": row["task"], "attempt": row["attempt"], "expires": row["expires"], "where": f"work/{row['task']}",
                              "state": WAITING if live else STOPPED, "about": ABOUT[JOB] if live else GONE})
            for kind, table in ((MISSION, "missions"), (CHECK, "watches")):
                found += [{"kind": kind, "id": row["id"], "attempt": None, "expires": None, "where": f"work/{kind}-{row['id']}", "state": WAITING,
                           "about": ABOUT[kind]} for row in db.execute(f"SELECT id FROM {table} WHERE state = 'draft' ORDER BY rowid LIMIT ?", (SHOWN,))]
            return found
    except sqlite3.Error:
        return []


def waiting(rows: list[dict], rooms: dict[str, dict], now: float | None = None) -> list[dict]:
    """`rows` are the Garden's. Only settled projects are asked: in the others no answer would count."""
    now, found = time.time() if now is None else now, []
    for row in rows:
        if row["state"] != projects.OK:
            continue
        here = _of_the_store(Path(row["path"]) / "tasks" / "tasks.sqlite3", now)
        here += [{"kind": CHAT, "id": "", "attempt": None, "expires": None, "where": "chat", "state": WAITING, "about": ABOUT[CHAT]}
                 for _ in range((rooms.get(row["key"]) or {}).get("questions", 0))]
        found += [{"project": row["id"], "title": row["title"], "folder": row["folder"], "path": row["path"], **each} for each in here]
    # what runs out first comes first, then what can wait, then what nobody listens to any more
    return sorted(found, key=lambda each: (each["state"] == STOPPED, each["expires"] or float("inf")))[:SHOWN]
