"""What became of each check: when it was tried, what it found, and whether somebody was told.

A check ends healthy, unhealthy or unknown. Unknown means it couldn't find out: that is never a pass, so the last success stays
where it was and the check becomes overdue. A check that wasn't due (quiet hours, switched off) is skipped, which says nothing
about its health. All of this is in the private task store. HEARTBEAT.md stays a list you edit, and never holds results.
"""

from __future__ import annotations

import os
import time

from . import handoff, notices
from .schedule import Schedule, zone_of
from .tasks import TaskError, Tasks
from .workspace import Workspace

HEALTHY, UNHEALTHY, UNKNOWN, SKIPPED = "healthy", "unhealthy", "unknown", "skipped"
CONFIRMED = (HEALTHY, UNHEALTHY)  # it found out, one way or the other
HEARTBEAT = "heartbeat"  # the check-in that works through HEARTBEAT.md
GRACE = 600  # seconds after its time before a check counts as overdue
KEPT_RUNS = 200  # for each check
TEXT = 1000
STATEMENTS = (
    """CREATE TABLE watch_state (
        watch TEXT PRIMARY KEY, since REAL NOT NULL, last_attempt REAL, last_confirmed REAL, last_success REAL,
        outcome TEXT, reason TEXT NOT NULL DEFAULT '', evidence TEXT NOT NULL DEFAULT '',
        skipped_at REAL, skipped TEXT NOT NULL DEFAULT '',
        failures INTEGER NOT NULL DEFAULT 0, told TEXT NOT NULL DEFAULT '', message TEXT)""",
    """CREATE TABLE watch_runs (
        id INTEGER PRIMARY KEY, watch TEXT NOT NULL, started_at REAL NOT NULL, ended_at REAL, outcome TEXT,
        reason TEXT NOT NULL DEFAULT '', evidence TEXT NOT NULL DEFAULT '', runner INTEGER)""",
    "CREATE INDEX runs_by_watch ON watch_runs (watch, id)",
    notices.TABLE,
    """INSERT INTO work_messages (key, channel, person, audience, kind, text, state, next_at, created_at, sent_at)
       SELECT approval, channel, person, 'owner', 'approval', '', 'sent', at, at, at FROM work_notices""",
    "DROP TABLE work_notices",
)


def heartbeat_schedule(ws: Workspace) -> Schedule:
    cfg = ws.config["heartbeat"]
    every = cfg.get("every_minutes")
    return Schedule(zone_of(ws), max(1.0, 30.0 if every is None else float(every)), str(cfg.get("active_hours") or ""))


class Watches:
    def __init__(self, ws: Workspace):
        self.ws, self.store = ws, Tasks(ws)

    def _db(self):
        self.ws.ensure_private_patterns()
        self.store.root.mkdir(mode=0o700, exist_ok=True)
        return self.store._db()

    @staticmethod
    def _seen(db, watch: str, now: float) -> None:
        db.execute("INSERT OR IGNORE INTO watch_state (watch, since) VALUES (?, ?)", (watch, now))

    def skip(self, watch: str, reason: str, now: float) -> None:
        with self._db() as db:
            self._seen(db, watch, now)
            db.execute("UPDATE watch_state SET skipped_at = ?, skipped = ? WHERE watch = ?", (now, reason, watch))

    def start(self, watch: str, now: float) -> int:
        with self._db() as db:
            self._seen(db, watch, now)
            db.execute("UPDATE watch_state SET last_attempt = ? WHERE watch = ?", (now, watch))
            return db.execute("INSERT INTO watch_runs (watch, started_at, runner) VALUES (?, ?, ?)",
                              (watch, now, os.getpid())).lastrowid

    def finish(self, run: int, outcome: str, text: str, now: float, *, audience: str | None = notices.ALERTS, after: int = 1,
               every_time: bool = False, quiet: bool = False) -> str:
        """Record how it went and, in the same transaction, write down the message it calls for. Returns that message's key, or "".

        You are told once when it goes wrong, after `after` failures in a row, and once when it is well again. `every_time`: a
        check-in whose words are the message itself is passed on each time. `quiet`: you already heard why it is unknown."""
        noted = handoff.redacted(self.ws, text, TEXT)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT watch FROM watch_runs WHERE id = ? AND outcome IS NULL", (run,)).fetchone()
            if row is None:
                return ""  # it was given up as cut off: a late answer changes nothing
            watch = row["watch"]
            state = db.execute("SELECT * FROM watch_state WHERE watch = ?", (watch,)).fetchone()
            reason, evidence = ("", noted) if outcome in CONFIRMED else (noted, "")
            db.execute("UPDATE watch_runs SET ended_at = ?, outcome = ?, reason = ?, evidence = ? WHERE id = ?",
                       (now, outcome, reason, evidence, run))
            failures = 0 if outcome == HEALTHY else state["failures"] + 1
            told, say = self._to_say(state["told"], outcome, failures >= after, every_time, quiet)
            key = f"watch:{watch}:{run}" if say and audience else ""
            db.execute("""UPDATE watch_state SET outcome = ?, reason = ?, evidence = ?, failures = ?, told = ?,
                              last_confirmed = CASE WHEN ? THEN ? ELSE last_confirmed END,
                              last_success = CASE WHEN ? THEN ? ELSE last_success END,
                              message = COALESCE(?, message) WHERE watch = ?""",
                       (outcome, reason, evidence, failures, told, outcome in CONFIRMED, now, outcome == HEALTHY, now, key or None, watch))
            if key:
                notices.enqueue(db, self.ws, key, self._message(watch, outcome, text if outcome == UNHEALTHY else noted, say), audience)
            db.execute("""DELETE FROM watch_runs WHERE watch = ? AND outcome IS NOT NULL AND id <= (SELECT id FROM watch_runs
                          WHERE watch = ? ORDER BY id DESC LIMIT 1 OFFSET ?)""", (watch, watch, KEPT_RUNS))
            return key

    @staticmethod
    def _to_say(told: str, outcome: str, enough: bool, every_time: bool, quiet: bool) -> tuple[str, str]:
        """(what you now know, what to say). Going back and forth between failing and unknown isn't news again."""
        if outcome == HEALTHY:
            return "", "recovered" if told else ""
        if outcome == UNHEALTHY and every_time:
            return "", "alert"  # its next all-quiet needs no message, as before
        if not enough or told in (outcome, UNHEALTHY):
            return told, ""
        return outcome, "" if quiet else "alert"

    def _message(self, watch: str, outcome: str, text: str, say: str) -> str:
        head = f"🌿 {self.ws.name}: "
        if say == "recovered":
            return f"{head}check-ins work again."
        return head + (text if outcome == UNHEALTHY else f"I couldn't do my check-in, so I don't know if all is well. {text}")

    # ------------------------------------------------------------------------- what is known
    def state(self, watch: str) -> dict | None:
        if not self.store.path.is_file():
            return None
        with self.store._db() as db:
            row = db.execute("SELECT * FROM watch_state WHERE watch = ?", (watch,)).fetchone()
            return {**dict(row), "delivery": notices.status(db, row["message"]) if row["message"] else []} if row else None

    def runs(self, watch: str, limit: int = 10) -> list[dict]:
        if not self.store.path.is_file():
            return []
        with self.store._db() as db:
            return [dict(row) for row in db.execute("SELECT * FROM watch_runs WHERE watch = ? ORDER BY id DESC LIMIT ?", (watch, limit))]


def overdue(schedule: Schedule, state: dict | None, now: float) -> bool:
    """Its time passed since it last found out, and it hasn't found out again. Trying isn't enough."""
    return state is not None and now > schedule.next(max(state["last_confirmed"] or 0, state["since"])) + GRACE


DELIVERY = {"sent": "delivered", "waiting": "will be tried again", "sending": "being sent", "failed": "not delivered",
            "dropped": "not sent"}


def delivery_text(found: list[dict]) -> str:
    return ", ".join(f"{'Discord' if item['channel'] == 'webhook' else item['channel']}: {DELIVERY[item['state']]}"
                     + (f" ({item['error']})" if item["error"] else "") for item in found)


def heartbeat_lines(ws: Workspace, now: float | None = None) -> list[str]:
    """What is known about the check-ins, in words. Only looks."""
    now = time.time() if now is None else now
    try:
        state = Watches(ws).state(HEARTBEAT)
        schedule = heartbeat_schedule(ws)
        late = bool(ws.config["heartbeat"].get("enabled")) and overdue(schedule, state, now)
    except (ValueError, TaskError) as error:
        return [str(error)]
    if state is None:
        return []
    clock = schedule.zone
    lines = [f"last success: {clock.text(state['last_success'])} · last try: {clock.text(state['last_attempt'])}"
             + (f" ({state['outcome']})" if state["outcome"] else "")]
    if state["reason"]:
        lines.append(f"couldn't check: {state['reason']}")
    if late:
        lines.append("overdue: a check-in should have been confirmed by now")
    if state["skipped_at"] and state["skipped_at"] > (state["last_attempt"] or 0):
        lines.append(f"skipped at {clock.text(state['skipped_at'])}: {state['skipped']}")
    if state["delivery"]:
        lines.append(f"last message: {delivery_text(state['delivery'])}")
    return lines
