"""What became of each check: when it was tried, what it found, and whether somebody was told.

A check ends healthy, unhealthy or unknown. Unknown means it couldn't find out: that is never a pass, so the last success stays
where it was and the check becomes overdue. A check that wasn't due (quiet hours, switched off) is skipped, which says nothing
about its health. All of this is in the private task store. HEARTBEAT.md stays a list you edit, and never holds results.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Callable
from uuid import uuid4

from . import checks, handoff, notices, policy
from .checks import HEALTHY, SKIPPED, UNHEALTHY, UNKNOWN  # noqa: F401
from .safety import printable
from .schedule import Schedule, in_active_hours, zone_of
from .tasks import TaskError, Tasks, _alive
from .workspace import Workspace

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
# A definition is never changed, so an ID always stands for exactly what you approved.
DEFINED = (
    """CREATE TABLE watches (
        id TEXT PRIMARY KEY, definition TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'draft', origin TEXT,
        request TEXT UNIQUE, created_at REAL NOT NULL, approved_at REAL)""",
)
# `next_due` is kept, so closing Mishmish doesn't start the wait again. `occurrence` is that moment, and has one run at most.
SCHEDULED = (
    "ALTER TABLE watch_state ADD COLUMN next_due REAL",
    "ALTER TABLE watch_state ADD COLUMN schedule TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE watch_runs ADD COLUMN occurrence REAL",
    "ALTER TABLE watch_runs ADD COLUMN missed INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE watch_runs ADD COLUMN missed_from REAL",
    "CREATE UNIQUE INDEX one_run_per_occurrence ON watch_runs (watch, occurrence)",
    """CREATE TABLE work_leases (
        job TEXT PRIMARY KEY, holder TEXT NOT NULL, pid INTEGER NOT NULL, place TEXT NOT NULL, started_at REAL NOT NULL,
        renewed_at REAL NOT NULL)""",
)
CHECKS, MISSIONS = "checks", "missions"  # what one process at a time does for a project
LOST = 45  # seconds without a sign of life before another process takes the job over
LATE = 12 * 3600  # a check missed longer ago than this isn't made up for, only noted
MOST_MISSED = 1000  # counted one by one up to here
MISSED = "Missed: nothing was running to make it in time."
CUT_OFF = "Mishmish closed before it was done."
DRAFT, ON, PAUSED, OFF = "draft", "on", "paused", "off"
CHANGES = {"approve": ON, "resume": ON, "pause": PAUSED, "off": OFF}  # what the owner can do to one


def heartbeat_schedule(ws: Workspace) -> Schedule:
    cfg = ws.config["heartbeat"]
    every = cfg.get("every_minutes")
    return Schedule(zone_of(ws), max(1.0, 30.0 if every is None else float(every)), str(cfg.get("active_hours") or ""))


def authorize(ws: Workspace, request, operation: str, *, owner_only: bool = False) -> None:
    from .work_service import WorkRefused, authorized

    authorized(ws, request, operation)
    if owner_only and policy.from_a_turn():
        raise WorkRefused(policy.OWNER_DECIDES)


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
               every_time: bool = False, quiet: bool = False, title: str = "", tell: bool = True) -> str:
        """Record how it went and, in the same transaction, write down the message it calls for. Returns that message's key, or "".

        You are told once when it goes wrong, after `after` failures in a row, and once when it is well again. `every_time`: a
        check-in whose words are the message itself is passed on each time. `quiet`: you already heard why it is unknown.
        `tell` is False when it says nothing about the check, like closing Mishmish in the middle of it."""
        noted = handoff.redacted(self.ws, text, TEXT)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT watch FROM watch_runs WHERE id = ? AND outcome IS NULL", (run,)).fetchone()
            if row is None:
                return ""  # it was given up as cut off: a late answer changes nothing
            watch = row["watch"]
            state = db.execute("SELECT * FROM watch_state WHERE watch = ?", (watch,)).fetchone()
            if outcome == SKIPPED:
                db.execute("UPDATE watch_runs SET ended_at = ?, outcome = ?, reason = ? WHERE id = ?", (now, outcome, noted, run))
                db.execute("UPDATE watch_state SET skipped_at = ?, skipped = ? WHERE watch = ?", (now, noted, watch))
                return ""
            reason, evidence = ("", noted) if outcome in CONFIRMED else (noted, "")
            db.execute("UPDATE watch_runs SET ended_at = ?, outcome = ?, reason = ?, evidence = ? WHERE id = ?",
                       (now, outcome, reason, evidence, run))
            failures = 0 if outcome == HEALTHY else state["failures"] + 1
            told, say = self._to_say(state["told"], outcome, failures >= after, every_time, quiet)
            if not tell:
                told, say = state["told"], ""
            key = f"watch:{watch}:{run}" if say and audience else ""
            db.execute("""UPDATE watch_state SET outcome = ?, reason = ?, evidence = ?, failures = ?, told = ?,
                              last_confirmed = CASE WHEN ? THEN ? ELSE last_confirmed END,
                              last_success = CASE WHEN ? THEN ? ELSE last_success END,
                              message = COALESCE(?, message) WHERE watch = ?""",
                       (outcome, reason, evidence, failures, told, outcome in CONFIRMED, now, outcome == HEALTHY, now, key or None, watch))
            if key:
                notices.enqueue(db, self.ws, key, self._message(title, outcome, text if outcome == UNHEALTHY else noted, say), audience)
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

    def _message(self, title: str, outcome: str, text: str, say: str) -> str:
        head, name = f"🌿 {self.ws.name}: ", f"{title}: " if title else ""
        if say == "recovered":
            return head + (f"{name}fine again." if title else "check-ins work again.")
        if outcome == UNHEALTHY:
            return head + name + text
        return f"{head}{name}I couldn't {'check this' if title else 'do my check-in'}, so I don't know if all is well. {text}"

    # ------------------------------------------------------------------------- the checks you set up
    def define(self, request, value: object) -> str:
        """Save a check as a draft and return its ID. It isn't made before the owner approves it."""
        authorize(self.ws, request, "plan")
        definition, identity = checks.validated(self.ws, value), uuid4().hex[:12]
        with self._db() as db:
            made = db.execute("""INSERT INTO watches (id, definition, origin, request, created_at) VALUES (?, ?, ?, ?, ?)
                                 ON CONFLICT(request) DO NOTHING""",
                              (identity, json.dumps(definition), request.origin, request.key, time.time())).rowcount
            return identity if made else db.execute("SELECT id FROM watches WHERE request = ?", (request.key,)).fetchone()["id"]

    def get(self, watch: str) -> dict:
        if re.fullmatch(r"[a-f0-9]{12}", str(watch)) and self.store.path.is_file():
            with self.store._db() as db:
                row = db.execute("SELECT * FROM watches WHERE id = ?", (watch,)).fetchone()
            if row:
                return {**dict(row), "definition": json.loads(row["definition"])}
        raise TaskError(f"No check {printable(str(watch))[:40]} in this project.")

    def all(self) -> list[dict]:
        """Every check that wasn't switched off for good comes first, the newest first."""
        if not self.store.path.is_file():
            return []
        with self.store._db() as db:
            return [{**dict(row), "definition": json.loads(row["definition"])}
                    for row in db.execute("SELECT * FROM watches ORDER BY state = 'off', created_at DESC, rowid DESC")]

    def change(self, request, watch: str, operation: str) -> dict:
        """Approve, pause, resume or switch off. Only the owner does: a check that a brain could silence would prove nothing."""
        authorize(self.ws, request, "stop" if operation in ("pause", "off") else "approve", owner_only=True)
        found = self.get(watch)
        wanted = CHANGES[operation]
        allowed = {"approve": (DRAFT, OFF), "resume": (PAUSED,), "pause": (ON,), "off": (DRAFT, ON, PAUSED)}[operation]
        if found["state"] != wanted and found["state"] not in allowed:
            raise TaskError(f"This check is {found['state']}, so there is nothing to {'switch off' if operation == 'off' else operation}.")
        now = time.time()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("""UPDATE watches SET state = ?, approved_at = CASE WHEN ? = 'approve' THEN ? ELSE approved_at END
                             WHERE id = ? AND state = ?""", (wanted, operation, now, watch, found["state"])).rowcount and wanted == ON:
                self._seen(db, watch, now)
                self._restarted(db, watch, now)
        return self.get(watch)

    @staticmethod
    def _restarted(db, watch: str, now: float) -> None:
        """It counts from now: what came due while it was off was neither missed nor is it overdue."""
        db.execute("UPDATE watch_state SET since = ?, next_due = NULL WHERE watch = ?", (now, watch))

    def restarted(self, watch: str) -> None:
        if self.store.path.is_file():
            with self.store._db() as db:
                self._restarted(db, watch, time.time())

    # ------------------------------------------------------------------------- one process at a time
    def lease(self, job: str) -> dict | None:
        if not self.store.path.is_file():
            return None
        with self.store._db() as db:
            row = db.execute("SELECT * FROM work_leases WHERE job = ?", (job,)).fetchone()
            return dict(row) if row else None

    def hold(self, job: str, holder: str, place: str, now: float, gone: Callable[[dict], bool]) -> bool:
        """Keep or take the job. `gone` says whether whoever has it can be taken for lost."""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM work_leases WHERE job = ?", (job,)).fetchone()
            if row and row["holder"] == holder:
                db.execute("UPDATE work_leases SET renewed_at = ? WHERE job = ?", (now, job))
                return True
            if row and not gone(dict(row)):
                return False
            if row and job == CHECKS:  # what it was doing can no longer be told apart from work that hangs
                db.execute("UPDATE watch_runs SET runner = NULL WHERE outcome IS NULL AND occurrence IS NOT NULL AND runner = ?", (row["pid"],))
            db.execute("INSERT OR REPLACE INTO work_leases VALUES (?, ?, ?, ?, ?, ?)", (job, holder, os.getpid(), place, now, now))
            return True

    def let_go(self, holder: str) -> None:
        if self.store.path.is_file():
            with self.store._db() as db:
                db.execute("DELETE FROM work_leases WHERE holder = ?", (holder,))

    def cut_off(self, now: float) -> None:
        """Close the checks whose process is gone. One isn't made again before its next time: nobody knows how far it got."""
        if not self.store.path.is_file():
            return
        with self.store._db() as db:
            found = [row for row in db.execute("SELECT * FROM watch_runs WHERE outcome IS NULL").fetchall() if not _alive(row["runner"])]
        for row in found:
            self.finish(row["id"], UNKNOWN, CUT_OFF, now, tell=False)

    def claim(self, watch: str, schedule: Schedule, now: float, holder: str) -> int | None:
        """The run to make now, or None. What came due while nothing ran is made up for once, by the latest one. The others, and
        one that is too old or falls outside the active hours by now, are noted as missed."""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            lease = db.execute("SELECT holder FROM work_leases WHERE job = ?", (CHECKS,)).fetchone()
            if lease is None or lease["holder"] != holder:
                return None
            self._seen(db, watch, now)
            state = db.execute("SELECT * FROM watch_state WHERE watch = ?", (watch,)).fetchone()
            first = state["next_due"]
            if first is None or first > now and state["schedule"] != schedule.stamp:  # new, or changed. What is due already stays due.
                first = schedule.next(now)
                db.execute("UPDATE watch_state SET next_due = ?, schedule = ? WHERE watch = ?", (first, schedule.stamp, watch))
            if first > now:
                return None
            due, missed, following = first, 0, schedule.next(first)
            while following <= now and missed < MOST_MISSED:
                due, missed, following = following, missed + 1, schedule.next(following)
            if following <= now:
                due, following = now, schedule.next(now)
            open_now = in_active_hours(schedule.hours, schedule.zone.at(now))
            run_it = open_now and now - due < LATE
            if not open_now:
                following = schedule.next(now)
            db.execute("UPDATE watch_state SET next_due = ?, schedule = ? WHERE watch = ?", (following, schedule.stamp, watch))
            made = db.execute("""INSERT OR IGNORE INTO watch_runs (watch, started_at, runner, occurrence, missed, missed_from, ended_at, outcome, reason)
                                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                              (watch, now, os.getpid(), due, missed + (not run_it), first if missed or not run_it else None,
                               *((None, None, "") if run_it else (now, SKIPPED, MISSED))))
            if not made.rowcount or not run_it:
                return None
            db.execute("UPDATE watch_state SET last_attempt = ? WHERE watch = ?", (now, watch))
            return made.lastrowid

    def answers_today(self, watch: str, now: float, besides: int | None = None) -> int:
        """How often the brain was asked in the last 24 hours, not counting the run about to ask."""
        with self._db() as db:
            return db.execute("""SELECT COUNT(*) FROM watch_runs WHERE watch = ? AND started_at > ?
                                 AND COALESCE(outcome, '') != 'skipped' AND id != ?""", (watch, now - 86400, besides or 0)).fetchone()[0]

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


PLACES = {"terminal": "an open chat", "dashboard": "an open dashboard", "serve": "mishmish serve"}


def working(ws: Workspace, job: str, now: float | None = None) -> str:
    """Which open Mishmish does that job at the moment, or "". Only one that gave a sign of life lately counts."""
    lease = Watches(ws).lease(job)
    alive = lease and _alive(lease["pid"]) and (time.time() if now is None else now) - lease["renewed_at"] < 2 * LOST
    return PLACES.get(lease["place"], lease["place"]) if alive else ""


def missed_text(schedule: Schedule, run: dict) -> str:
    return f"{run['missed']} missed since {schedule.zone.text(run['missed_from'])}" if run["missed"] else ""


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
