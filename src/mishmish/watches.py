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
KEPT_RUNS = 200  # for each check, and as many that tell of due times it wasn't made
KEPT_FOR = 2 * 86400  # seconds in which none is thrown away: the limit on answers a day is counted from them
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
# `unmet` is the first due time that no confirmed result has answered yet. In a run, `missed` counts the due times nothing was
# there for, and `ignored` those left out on purpose, for its `reason`.
ACCOUNTED = (
    "ALTER TABLE watch_state ADD COLUMN unmet REAL",
    "ALTER TABLE watch_runs ADD COLUMN ignored INTEGER NOT NULL DEFAULT 0",
    """UPDATE watch_state SET unmet = (SELECT MIN(r.occurrence) FROM watch_runs r WHERE r.watch = watch_state.watch
           AND r.occurrence > MAX(watch_state.since, COALESCE(watch_state.last_confirmed, 0))
           AND (COALESCE(r.outcome, '') != 'skipped' OR r.missed > 0))""",
)
# The due times a line of history speaks of, apart from when it was written. Empty in older ones, where nobody noted them.
SPANNED = (
    "ALTER TABLE watch_runs ADD COLUMN missed_to REAL",
    "ALTER TABLE watch_runs ADD COLUMN ignored_from REAL",
)
CHECKS, MISSIONS = "checks", "missions"  # what one process at a time does for a project
LOST = 45  # seconds without a sign of life before another process takes the job over
LATE = 12 * 3600  # a check missed longer ago than this isn't made up for, only noted
MISSED = "Missed: nothing was running to make it in time."
CUT_OFF = "Mishmish closed before it was done."
NOT_APPROVED = "Approve this check first. Nothing was done."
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

    def finish(self, run: int, outcome: str, text: str, now: float, *, audience: str | None = notices.ALERTS, after: int = 1,
               every_time: bool = False, quiet: bool = False, title: str = "", tell: bool = True) -> str:
        """Record how it went and, in the same transaction, write down the message it calls for. Returns that message's key, or "".

        You are told once when it goes wrong, after `after` failures in a row, and once when it is well again. `every_time`: a
        check-in whose words are the message itself is passed on each time. `quiet`: you already heard why it is unknown.
        `tell` is False when it says nothing about the check, like closing Mishmish in the middle of it.

        Checks can overlap, and count in the order they started, which is that of their numbers. One that ends after a newer one
        keeps its place in the history, and changes only what the newer ones left open: see `_late`."""
        noted = handoff.redacted(self.ws, text, TEXT)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT watch, started_at FROM watch_runs WHERE id = ? AND outcome IS NULL", (run,)).fetchone()
            if row is None:
                return ""  # it was given up as cut off: a late answer changes nothing
            watch = row["watch"]
            state = db.execute("SELECT * FROM watch_state WHERE watch = ?", (watch,)).fetchone()
            reason, evidence = ("", noted) if outcome in CONFIRMED else (noted, "")
            db.execute("UPDATE watch_runs SET ended_at = ?, outcome = ?, reason = ?, evidence = ? WHERE id = ?",
                       (now, outcome, reason, evidence, run))
            newer = [found["outcome"] for found in db.execute(
                "SELECT outcome FROM watch_runs WHERE watch = ? AND id > ? AND outcome IN (?, ?, ?)", (watch, run, HEALTHY, UNHEALTHY, UNKNOWN))]
            confirms = outcome in CONFIRMED and not any(found in CONFIRMED for found in newer)
            about, words = outcome, text if outcome == UNHEALTHY else noted
            if newer:
                failures, told, say = self._late(state, outcome, newer, confirms, after, every_time)
                if outcome != UNHEALTHY or not (confirms or every_time):  # then it only adds to the count of what is wrong now
                    about, words = state["outcome"], state["reason"] or state["evidence"]
                reason, evidence = state["reason"], state["evidence"]
            else:
                failures = 0 if outcome == HEALTHY else state["failures"] + 1
                told, say = self._to_say(state["told"], outcome, failures >= after, every_time, quiet)
            if not tell:
                told, say = state["told"], ""
            key = f"watch:{watch}:{run}" if say and audience else ""
            # `message` is the one that says how things stand, so any other about this check is out of date (notices._check_stands).
            message = key or None if told != state["told"] or key and not newer else state["message"]
            db.execute("""UPDATE watch_state SET outcome = ?, reason = ?, evidence = ?, failures = ?, told = ?,
                              last_confirmed = CASE WHEN ? THEN ? ELSE last_confirmed END,
                              last_success = CASE WHEN ? THEN ? ELSE last_success END,
                              unmet = CASE WHEN ? AND unmet <= ? THEN NULL ELSE unmet END,
                              message = ? WHERE watch = ?""",
                       (state["outcome"] if newer else outcome, reason, evidence, failures, told, confirms, now,
                        confirms and outcome == HEALTHY, now, confirms, row["started_at"], message, watch))
            if key:
                notices.enqueue(db, self.ws, key, self._message(title, about, words, say), audience)
            self._prune(db, watch, now)
            return key

    def _late(self, state, outcome: str, newer: list[str], confirms: bool, after: int, every_time: bool) -> tuple[int, str, str]:
        """(failures in a row, what you now know, what to say) for a check that started before `newer` ones that are done."""
        if outcome == UNHEALTHY and every_time:  # its words are the message, and nobody has read them yet
            return state["failures"] + (HEALTHY not in newer), state["told"], "alert"
        if HEALTHY in newer:
            return state["failures"], state["told"], ""
        if outcome == HEALTHY:  # the newer ones that failed still did: that isn't a recovery
            return len(newer), state["told"], ""
        failures = state["failures"] + 1
        return failures, *self._to_say(state["told"], outcome if confirms else state["outcome"], failures >= after, False, False)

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

    def change(self, request, watch: str, operation: str, now: float | None = None) -> dict:
        """Approve, pause, resume or switch off. Only the owner does: a check that a brain could silence would prove nothing."""
        authorize(self.ws, request, "stop" if operation in ("pause", "off") else "approve", owner_only=True)
        found = self.get(watch)
        wanted = CHANGES[operation]
        allowed = {"approve": (DRAFT, OFF), "resume": (PAUSED,), "pause": (ON,), "off": (DRAFT, ON, PAUSED)}[operation]
        if found["state"] != wanted and found["state"] not in allowed:
            raise TaskError(f"This check is {found['state']}, so there is nothing to {'switch off' if operation == 'off' else operation}.")
        if found["state"] == wanted:
            return found  # asked twice: when it is due next, and what is overdue, stay as they are
        schedule, now = checks.schedule_of(self.ws, found["definition"]) if wanted == ON else None, time.time() if now is None else now
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("""UPDATE watches SET state = ?, approved_at = CASE WHEN ? = 'approve' THEN ? ELSE approved_at END
                             WHERE id = ? AND state = ?""", (wanted, operation, now, watch, found["state"])).rowcount:
                self._restarted(db, watch, schedule, now)
        return self.get(watch)

    def _restarted(self, db, watch: str, schedule: Schedule | None, now: float) -> None:
        """It counts from now, and its next time is written down at once, so it is made up for even if nothing runs until then.
        Without a schedule it is off: what would have come due meanwhile was neither missed nor is it overdue."""
        self._seen(db, watch, now)
        db.execute("UPDATE watch_state SET since = ?, next_due = ?, schedule = ?, unmet = NULL WHERE watch = ?",
                   (now, schedule.next(now) if schedule else None, schedule.stamp if schedule else "", watch))

    def heartbeat_changed(self) -> None:
        """Bring the kept times of the check-ins in line with the settings, after any change to them. Nothing new: nothing written."""
        on, now, state = bool(self.ws.config["heartbeat"].get("enabled")), time.time(), self.state(HEARTBEAT)
        schedule = heartbeat_schedule(self.ws) if on else None
        kept = state and state["next_due"]
        if not on and not kept or on and kept and state["schedule"] == schedule.stamp:
            return
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not (on and kept):
                self._restarted(db, HEARTBEAT, schedule, now)
            else:  # the new times count from now. One that is due already stays due, and is counted when it is made.
                db.execute("UPDATE watch_state SET next_due = ?, schedule = ? WHERE watch = ? AND next_due > ?",
                           (schedule.next(now), schedule.stamp, HEARTBEAT, now))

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

    # ------------------------------------------------------------------------- the one way a check starts
    def _plan(self, db, watch: str, schedule: Schedule, now: float) -> tuple[float | None, int, float, float | None]:
        """(the due time to make now or None, how many before it were missed, the first of all, the last one missed). Moves the
        next time on, so each due time is taken once. Times are counted by the schedule they were due under, also if it changed since."""
        state = db.execute("SELECT * FROM watch_state WHERE watch = ?", (watch,)).fetchone()
        first = due_at(schedule, state, now)
        if first > now:
            if (first, schedule.stamp) != (state["next_due"], state["schedule"]):
                db.execute("UPDATE watch_state SET next_due = ?, schedule = ? WHERE watch = ?", (first, schedule.stamp, watch))
            return None, 0, first, None
        rule = schedule if state["schedule"] in ("", schedule.stamp) else Schedule.of(state["schedule"]) or schedule
        count, due, following, before = rule.passed(first, now)
        if rule is not schedule or not in_active_hours(schedule.hours, schedule.zone.at(now)):
            following = schedule.next(now)
        db.execute("UPDATE watch_state SET next_due = ?, schedule = ?, unmet = COALESCE(unmet, ?) WHERE watch = ?",
                   (following, schedule.stamp, first, watch))
        return due, count - 1, first, before

    def begin(self, watch: str, schedule: Schedule | None, now: float, *, holder: str | None = None, per_day: int | None = None,
              nothing: str = "") -> tuple[int | None, str]:
        """(the run to make now, why not). One transaction looks at the approval, the due time and the limit, and writes the run
        down, so two that start at once can't both take the last answer of the day or the same due time.

        `holder`: the scheduler asks, so it must still have the job, and only what is due is made. By hand (without it) a check
        can always be made, and also answers what is due. What came due while nothing ran is made up for once, by the latest
        one; one that is too old or falls outside the active hours by now is only noted. `schedule` is None for check-ins that
        are off. `nothing`: there is nothing to look at."""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if holder:
                lease = db.execute("SELECT holder FROM work_leases WHERE job = ?", (CHECKS,)).fetchone()
                if lease is None or lease["holder"] != holder:
                    return None, ""
            if watch != HEARTBEAT:
                state = db.execute("SELECT state FROM watches WHERE id = ?", (watch,)).fetchone()["state"]
                if holder and state != ON:
                    return None, ""  # paused while the ones before it were made
                if state not in (ON, PAUSED):
                    raise TaskError(NOT_APPROVED)
                schedule = schedule if state == ON else None
            self._seen(db, watch, now)
            due, missed, first, last = self._plan(db, watch, schedule, now) if schedule else (None, 0, now, None)
            if due is not None and db.execute("SELECT 1 FROM watch_runs WHERE watch = ? AND occurrence = ?", (watch, due)).fetchone():
                due = None  # the clock was set back: this one was made already
            if holder and due is None:
                return None, ""
            since = first if missed else None
            if holder and (now - due >= LATE or not in_active_hours(schedule.hours, schedule.zone.at(now))):
                self._not_made(db, watch, MISSED, now, due, missed=missed + 1, since=first, until=due)
                return None, MISSED
            why = nothing
            if not why and per_day is not None and self._answers(db, watch, now) >= per_day:
                why = f"it already asked your brain {per_day} times in 24 hours"
            if why:
                db.execute("UPDATE watch_state SET skipped_at = ?, skipped = ?, unmet = CASE WHEN ? THEN NULL ELSE unmet END WHERE watch = ?",
                           (now, why, bool(nothing) and due is not None, watch))
                if due is not None:
                    self._not_made(db, watch, why, now, due, missed=missed, since=since, until=last, ignored=1)
                return None, why
            db.execute("UPDATE watch_state SET last_attempt = ? WHERE watch = ?", (now, watch))
            return db.execute("""INSERT INTO watch_runs (watch, started_at, runner, occurrence, missed, missed_from, missed_to)
                                 VALUES (?, ?, ?, ?, ?, ?, ?)""", (watch, now, os.getpid(), due, missed, since, last)).lastrowid, ""

    @staticmethod
    def _answers(db, watch: str, now: float) -> int:
        """How often the brain was asked in the last 24 hours, one that is being asked included."""
        return db.execute("""SELECT COUNT(*) FROM watch_runs WHERE watch = ? AND started_at > ?
                             AND COALESCE(outcome, '') != 'skipped'""", (watch, now - 86400)).fetchone()[0]

    def _not_made(self, db, watch: str, why: str, now: float, due: float, *, missed: int = 0, since: float | None = None,
                  until: float | None = None, ignored: int = 0) -> None:
        """Note due times that had no run. Those left out one after the other for the same reason are one line that grows."""
        last = db.execute("SELECT * FROM watch_runs WHERE watch = ? ORDER BY id DESC LIMIT 1", (watch,)).fetchone()
        if last and ignored and not missed and last["outcome"] == SKIPPED and last["ignored"] and last["reason"] == why and due > last["occurrence"]:
            db.execute("""UPDATE watch_runs SET ignored_from = CASE WHEN ignored = 1 THEN occurrence ELSE ignored_from END,
                              ignored = ignored + ?, occurrence = ?, ended_at = ? WHERE id = ?""", (ignored, due, now, last["id"]))
            return
        db.execute("""INSERT INTO watch_runs (watch, started_at, ended_at, outcome, reason, runner, occurrence, missed, missed_from, missed_to, ignored, ignored_from)
                      VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                   (watch, now, now, SKIPPED, why, os.getpid(), due, missed, since, until, ignored, due if ignored else None))
        self._prune(db, watch, now)

    @staticmethod
    def _prune(db, watch: str, now: float) -> None:
        db.execute("""DELETE FROM watch_runs WHERE watch = :watch AND outcome IS NOT NULL AND started_at < :old
                      AND id NOT IN (SELECT id FROM watch_runs WHERE watch = :watch ORDER BY id DESC LIMIT :kept)
                      AND id NOT IN (SELECT id FROM watch_runs WHERE watch = :watch AND missed + ignored > 0 ORDER BY id DESC LIMIT :kept)""",
                   {"watch": watch, "old": now - KEPT_FOR, "kept": KEPT_RUNS})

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

    def not_made(self, watch: str, limit: int = 5) -> list[dict]:
        """The latest runs and notes that tell of due times without a run of their own, however many runs came after."""
        if not self.store.path.is_file():
            return []
        with self.store._db() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM watch_runs WHERE watch = ? AND missed + ignored > 0 ORDER BY id DESC LIMIT ?", (watch, limit))]


def due_at(schedule: Schedule, state, now: float) -> float:
    """When it is due next, or since when it is. The scheduler and everything you see go by this one answer."""
    if state is None or state["next_due"] is None:  # a check approved by a Mishmish that didn't write it down counts from then
        return schedule.next(state["since"] if state is not None and state["watch"] != HEARTBEAT else now)
    if state["next_due"] > now and state["schedule"] != schedule.stamp:
        return schedule.next(now)  # changed. What is due already stays due.
    return state["next_due"]


def overdue(schedule: Schedule, state, now: float) -> bool:
    """Its time passed, and it hasn't found out since. Trying isn't enough."""
    return state is not None and now > (state["unmet"] or due_at(schedule, state, now)) + GRACE


PLACES = {"terminal": "an open chat", "dashboard": "an open dashboard", "serve": "mishmish serve"}


def working(ws: Workspace, job: str, now: float | None = None) -> str:
    """Which open Mishmish does that job at the moment, or "". Only one that gave a sign of life lately counts."""
    lease = Watches(ws).lease(job)
    alive = lease and _alive(lease["pid"]) and (time.time() if now is None else now) - lease["renewed_at"] < 2 * LOST
    return PLACES.get(lease["place"], lease["place"]) if alive else ""


def missed_text(schedule: Schedule, run: dict) -> str:
    return f"{run['missed']} missed since {schedule.zone.text(run['missed_from'])}" if run["missed"] else ""


def not_made_text(schedule: Schedule, run: dict) -> str:
    """What became of the due times this run or note stands for. The ranges are due times; when it was made is said apart.
    What an older Mishmish didn't note is said that way, not guessed."""
    at, said, due = schedule.zone.text, [], run["occurrence"]
    if run["missed"]:
        first, last = run["missed_from"], run["missed_to"]
        if last is None and run["reason"] == MISSED:
            last = due  # it was missed as well
        when = f"at {at(first)}" if run["missed"] == 1 else f"from {at(first)} to {at(last)}" if last else f"from {at(first)}, before the one due at {at(due)}"
        said.append(f"{run['missed']} missed {when}. Mishmish was closed, asleep or busy"
                    + ("" if run["outcome"] == SKIPPED else f". One check at {at(run['started_at'])} made up for them, the one due at {at(due)}"))
    if run["ignored"]:
        first = run["ignored_from"]
        when = f" at {at(due)}" if run["ignored"] == 1 else f" from {at(first)} to {at(due)}" if first else f", the last at {at(due)}"
        said.append(f"{run['ignored']} left out{when}: {run['reason']}")
    return " · ".join(said)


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
