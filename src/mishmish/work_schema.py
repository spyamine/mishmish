"""The store of tracked work (tasks.py), version by version: every table, and how an older store becomes this one.

What an earlier version ran is never edited, only added to: stores out there were made by exactly these statements.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from .execution import DEFERRED, OWNER_REF, WORKTREE
from .work_states import TaskError

SCHEMA = 14  # 0 is the store from before it had a version
BASE_TABLES = (
    "CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, goal TEXT, base TEXT, request TEXT UNIQUE)",
    """CREATE TABLE IF NOT EXISTS runs (
        number INTEGER PRIMARY KEY, task TEXT, program TEXT, account TEXT, model TEXT, mode TEXT,
        state TEXT, owner INTEGER, child INTEGER, thread TEXT, report TEXT, request TEXT UNIQUE)""",
    "CREATE INDEX IF NOT EXISTS runs_by_task ON runs (task, number)",
)
# What version 1 adds. Old tasks were all isolated Git changes, and nobody wrote down when or from where they were asked.
# `owner` in runs is the process that runs the attempt. In tasks it is whose work it is, whatever conversation it came from.
ADDED = {
    "tasks": (("kind", "TEXT NOT NULL DEFAULT 'coding'"), ("strategy", f"TEXT NOT NULL DEFAULT '{WORKTREE}'"),
              ("owner", f"TEXT NOT NULL DEFAULT '{OWNER_REF}'"), ("created_at", "REAL"), ("origin", "TEXT"), ("session", "TEXT"),
              ("requirements", "TEXT NOT NULL DEFAULT '[]'"),
              ("state", "TEXT NOT NULL DEFAULT 'queued'"), ("reason", "TEXT NOT NULL DEFAULT ''"),
              ("ceiling", "TEXT NOT NULL DEFAULT 'careful'")),
    "runs": (("origin", "TEXT"), ("started_at", "REAL"), ("ended_at", "REAL")),
}

WORK_TABLES = (
    """CREATE TABLE IF NOT EXISTS work_events (
        sequence INTEGER PRIMARY KEY, task TEXT NOT NULL, attempt INTEGER, state TEXT NOT NULL,
        reason TEXT NOT NULL, at REAL NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS events_by_task ON work_events (task, sequence)",
    """CREATE TABLE IF NOT EXISTS work_controls (
        id TEXT PRIMARY KEY, task TEXT NOT NULL, attempt INTEGER NOT NULL, operation TEXT NOT NULL,
        body TEXT NOT NULL, state TEXT NOT NULL, delivery TEXT UNIQUE)""",
    "CREATE INDEX IF NOT EXISTS controls_by_attempt ON work_controls (task, attempt, operation, state)",
    """CREATE TABLE IF NOT EXISTS work_approvals (
        id TEXT PRIMARY KEY, project TEXT NOT NULL, task TEXT NOT NULL, attempt INTEGER NOT NULL,
        action TEXT NOT NULL, scope TEXT NOT NULL, summary TEXT NOT NULL, expires REAL NOT NULL,
        state TEXT NOT NULL, origin TEXT, person TEXT, delivery TEXT UNIQUE)""",
    "CREATE INDEX IF NOT EXISTS approvals_by_attempt ON work_approvals (task, attempt, state)",
    """CREATE TABLE IF NOT EXISTS deferred (
        position INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, payload TEXT NOT NULL,
        retired INTEGER NOT NULL DEFAULT 0)""",
    "CREATE TABLE IF NOT EXISTS work_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
)
CHECKPOINT_TABLES = (
    """CREATE TABLE work_checkpoints (
        attempt INTEGER PRIMARY KEY, paths TEXT NOT NULL, last_check TEXT NOT NULL, next_step TEXT NOT NULL)""",
    """CREATE TABLE work_actions (
        id INTEGER PRIMARY KEY, scope TEXT NOT NULL, attempt INTEGER, kind TEXT NOT NULL,
        path TEXT, before TEXT, receipt TEXT, fingerprint TEXT,
        state TEXT NOT NULL DEFAULT 'pending', at REAL NOT NULL)""",
    "CREATE INDEX actions_by_scope ON work_actions (scope, id)",
)
VERIFY_STATEMENTS = (
    """CREATE TABLE work_checks (
        id INTEGER PRIMARY KEY, task TEXT NOT NULL, attempt INTEGER NOT NULL, command TEXT NOT NULL,
        outcome TEXT NOT NULL, revision TEXT NOT NULL, evidence TEXT NOT NULL, at REAL NOT NULL)""",
    "CREATE INDEX checks_by_attempt ON work_checks (task, attempt, id)",
    "ALTER TABLE tasks ADD COLUMN accepted_revision TEXT",  # what the owner accepted, apart from what any check found
    "ALTER TABLE tasks ADD COLUMN accepted_at REAL",
)
NOTICE_STATEMENTS = (
    "ALTER TABLE tasks ADD COLUMN payload TEXT",  # a request saved for later: what was asked, from where, with what rights
    """CREATE TABLE work_notices (
        approval TEXT NOT NULL, channel TEXT NOT NULL, person TEXT NOT NULL, at REAL NOT NULL,
        PRIMARY KEY (approval, channel, person))""",
)
MISSION_TABLES = (
    """CREATE TABLE missions (
        id TEXT PRIMARY KEY, owner TEXT NOT NULL, origin TEXT, session TEXT, request TEXT UNIQUE, created_at REAL NOT NULL)""",
    # Plans are only added, never changed, so an approval always points at exactly what was approved.
    """CREATE TABLE mission_plans (
        mission TEXT NOT NULL, revision INTEGER NOT NULL, plan TEXT NOT NULL, at REAL NOT NULL,
        PRIMARY KEY (mission, revision))""",
    """CREATE TABLE mission_approvals (
        mission TEXT NOT NULL, revision INTEGER NOT NULL, ceiling TEXT NOT NULL, origin TEXT, at REAL NOT NULL,
        PRIMARY KEY (mission, revision))""",
)
MISSION_RUN_STATEMENTS = (
    "ALTER TABLE missions ADD COLUMN state TEXT NOT NULL DEFAULT 'draft'",
    "ALTER TABLE missions ADD COLUMN reason TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE missions ADD COLUMN base TEXT",  # the commit its changes start from, chosen once
    "ALTER TABLE missions ADD COLUMN runner INTEGER",  # the process carrying it out
    "ALTER TABLE missions ADD COLUMN wanted TEXT NOT NULL DEFAULT ''",  # the owner's pause or stop, until the runner obeys
    # What became of each task of the plan: the tracked task that does it, or the owner's answer to a decision.
    """CREATE TABLE mission_steps (
        mission TEXT NOT NULL, step TEXT NOT NULL, task TEXT, answer TEXT, reason TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (mission, step))""",
    "ALTER TABLE tasks ADD COLUMN background TEXT NOT NULL DEFAULT ''",  # what a worker is told besides the goal
)
EXTENSIONS_TABLE = """CREATE TABLE mission_extensions (
    id INTEGER PRIMARY KEY, mission TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, minutes INTEGER NOT NULL DEFAULT 0,
    usage INTEGER NOT NULL DEFAULT 0, deadline TEXT, seen INTEGER NOT NULL, origin TEXT, request TEXT UNIQUE, at REAL NOT NULL)"""
BUDGET_STATEMENTS = (
    EXTENSIONS_TABLE,
    "ALTER TABLE runs ADD COLUMN seconds REAL NOT NULL DEFAULT 0",  # how long it worked, once that is settled
    "ALTER TABLE runs ADD COLUMN clock REAL",  # since when it has been working, until it is settled
    "ALTER TABLE runs ADD COLUMN seen_at REAL",  # its last sign of life, for one that never reported its end
    "ALTER TABLE runs ADD COLUMN charged INTEGER NOT NULL DEFAULT 1",  # 0: no worker was started after all
    "ALTER TABLE runs ADD COLUMN used REAL",  # points of its account's longest limit, or NULL when nothing said so
    "UPDATE runs SET seconds = MAX(0, ended_at - started_at) WHERE started_at IS NOT NULL AND ended_at IS NOT NULL",
)
MESSAGES_TABLE = """CREATE TABLE work_messages (
    key TEXT NOT NULL, channel TEXT NOT NULL, person TEXT NOT NULL, audience TEXT NOT NULL, kind TEXT NOT NULL,
    text TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'waiting', part INTEGER NOT NULL DEFAULT 0, tries INTEGER NOT NULL DEFAULT 0,
    next_at REAL NOT NULL, error TEXT NOT NULL DEFAULT '', holder INTEGER, held_at REAL, created_at REAL NOT NULL, sent_at REAL,
    PRIMARY KEY (key, channel, person))"""
WATCH_STATEMENTS = (
    """CREATE TABLE watch_state (
        watch TEXT PRIMARY KEY, since REAL NOT NULL, last_attempt REAL, last_confirmed REAL, last_success REAL,
        outcome TEXT, reason TEXT NOT NULL DEFAULT '', evidence TEXT NOT NULL DEFAULT '',
        skipped_at REAL, skipped TEXT NOT NULL DEFAULT '',
        failures INTEGER NOT NULL DEFAULT 0, told TEXT NOT NULL DEFAULT '', message TEXT)""",
    """CREATE TABLE watch_runs (
        id INTEGER PRIMARY KEY, watch TEXT NOT NULL, started_at REAL NOT NULL, ended_at REAL, outcome TEXT,
        reason TEXT NOT NULL DEFAULT '', evidence TEXT NOT NULL DEFAULT '', runner INTEGER)""",
    "CREATE INDEX runs_by_watch ON watch_runs (watch, id)",
    MESSAGES_TABLE,
    """INSERT INTO work_messages (key, channel, person, audience, kind, text, state, next_at, created_at, sent_at)
       SELECT approval, channel, person, 'owner', 'approval', '', 'sent', at, at, at FROM work_notices""",
    "DROP TABLE work_notices",
)
# A definition is never changed, so an ID always stands for exactly what you approved.
WATCH_DEFINITIONS = (
    """CREATE TABLE watches (
        id TEXT PRIMARY KEY, definition TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'draft', origin TEXT,
        request TEXT UNIQUE, created_at REAL NOT NULL, approved_at REAL)""",
)
# `next_due` is kept, so closing Mishmish doesn't start the wait again. `occurrence` is that moment, and has one run at most.
WATCH_SCHEDULE = (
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
WATCH_ACCOUNTS = (
    "ALTER TABLE watch_state ADD COLUMN unmet REAL",
    "ALTER TABLE watch_runs ADD COLUMN ignored INTEGER NOT NULL DEFAULT 0",
    """UPDATE watch_state SET unmet = (SELECT MIN(r.occurrence) FROM watch_runs r WHERE r.watch = watch_state.watch
           AND r.occurrence > MAX(watch_state.since, COALESCE(watch_state.last_confirmed, 0))
           AND (COALESCE(r.outcome, '') != 'skipped' OR r.missed > 0))""",
)
# The due times a line of history speaks of, apart from when it was written. Empty in older ones, where nobody noted them.
WATCH_SPANS = (
    "ALTER TABLE watch_runs ADD COLUMN missed_to REAL",
    "ALTER TABLE watch_runs ADD COLUMN ignored_from REAL",
)
EVIDENCE_STATEMENTS = (
    # `how` is empty while the lesson was only given to a worker. `work` stands for what was asked, so asking again isn't new work.
    """CREATE TABLE IF NOT EXISTS lesson_uses (
        id TEXT PRIMARY KEY, item TEXT NOT NULL, version TEXT NOT NULL, task TEXT, attempt TEXT NOT NULL, work TEXT NOT NULL,
        how TEXT, at REAL NOT NULL, UNIQUE (item, version, attempt))""",
    "CREATE INDEX IF NOT EXISTS lesson_uses_by_task ON lesson_uses (task)",
    """CREATE TABLE IF NOT EXISTS lesson_verdicts (
        number INTEGER PRIMARY KEY, use_id TEXT NOT NULL, item TEXT NOT NULL, version TEXT NOT NULL, verdict TEXT NOT NULL,
        whole INTEGER NOT NULL, note TEXT NOT NULL, at REAL NOT NULL)""",  # whole: about the lesson, not about that one use
)


def _version(db) -> int:
    return db.execute("PRAGMA user_version").fetchone()[0]


def _columns(db, table: str) -> set[str]:
    return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}


def migrate(path: Path) -> None:
    """Bring the store to this version: all of it, or nothing. A store with tasks in it is copied first."""
    with closing(sqlite3.connect(path, timeout=30, isolation_level=None)) as db:
        if _version(db) == SCHEMA:
            return
        db.execute("BEGIN IMMEDIATE")  # others wait here, then see that it is done
        try:
            version = _version(db)
            if version > SCHEMA:
                raise TaskError("These tasks were saved by a newer Mishmish. Update this one to use them. Nothing was changed.")
            if version < SCHEMA and _columns(db, "tasks"):
                _backup(path, version)
            if version < 2:
                for statement in BASE_TABLES:
                    db.execute(statement)
                for table, columns in ADDED.items():
                    there = _columns(db, table)
                    for name, kind in columns:
                        if name not in there:
                            db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
                for statement in WORK_TABLES:
                    db.execute(statement)
                db.execute("""UPDATE tasks SET state = COALESCE(
                    (SELECT state FROM runs WHERE task = tasks.id ORDER BY number DESC LIMIT 1), 'queued')""")
            if version < 3:
                for statement in CHECKPOINT_TABLES:
                    db.execute(statement)
            if version < 4:
                for statement in VERIFY_STATEMENTS:
                    db.execute(statement)
            if version < 5:
                for statement in NOTICE_STATEMENTS:
                    db.execute(statement)
                _adopt_deferred(db)
            if version < 6:
                for statement in MISSION_TABLES:
                    db.execute(statement)
            if version < 7:
                for statement in MISSION_RUN_STATEMENTS:
                    db.execute(statement)
            if version < 8:
                for statement in BUDGET_STATEMENTS:
                    db.execute(statement)
            for since, statements in ((9, WATCH_STATEMENTS), (10, WATCH_DEFINITIONS), (11, WATCH_SCHEDULE), (12, WATCH_ACCOUNTS),
                                      (13, WATCH_SPANS), (14, EVIDENCE_STATEMENTS)):
                for statement in statements if version < since else ():
                    db.execute(statement)
            db.execute(f"PRAGMA user_version = {SCHEMA}")
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise


def add_deferred(db, identity: str, item: dict, state: str = "queued") -> None:
    """A saved request is a task like any other. It is carried out by a chat turn, not by a delegate worker."""
    db.execute("""INSERT INTO tasks (id, goal, kind, strategy, owner, created_at, origin, session, state, payload)
                  VALUES (?, ?, 'request', ?, ?, ?, ?, ?, ?, ?)""",
               (identity, str(item.get("request") or ""), DEFERRED, OWNER_REF, item.get("ts"), item.get("channel"),
                item.get("session"), state, json.dumps(item)))


def _adopt_deferred(db) -> None:
    """Version 5: move the separate queue table into tasks, in the same order and under the same ids."""
    for row in db.execute("SELECT id, payload, retired FROM deferred ORDER BY position").fetchall():
        identity, item, retired = row[0], json.loads(row[1]), row[2]
        if retired:
            last = db.execute("SELECT state FROM work_events WHERE task = ? ORDER BY sequence DESC LIMIT 1", (identity,)).fetchone()
            state = "completed" if last and last[0] == "completed" else "stopped"
        elif isinstance(item.get("run"), dict):  # being worked on while the store is upgraded
            state = "running"
            number = db.execute("""INSERT INTO runs (task, program, account, mode, state, owner, started_at)
                                   VALUES (?, ?, '', '', 'running', ?, ?)""",
                                (identity, DEFERRED, item["run"].get("pid"), time.time())).lastrowid
            item = {**item, "attempt": number}
        else:
            state = "interrupted" if item.get("interrupted") else "queued"
        add_deferred(db, identity, item, state)
    db.execute("DROP TABLE deferred")


def _backup(path: Path, version: int) -> None:
    """Called while holding the write lock, so it is the store exactly as it was. Through SQLite, so a journal is included."""
    target = path.with_name(f"{path.name}.v{version}.bak")
    part = target.with_name(f"{target.name}.part")
    part.unlink(missing_ok=True)
    part.touch(mode=0o600)
    with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(part)) as copy:
        source.backup(copy)
    os.replace(part, target)
