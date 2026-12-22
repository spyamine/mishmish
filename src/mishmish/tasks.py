"""Private, persistent delegate tasks. Each task has one way of working (its strategy) and one active attempt.

This is the store: attempts, controls and worktrees. Its tables are in work_schema.py, the states in work_states.py, what a
worker did in work_journal.py, and the words for it all in work_view.py. The last two build on this one, never the other way.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import time
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Callable
from uuid import uuid4

from . import budgets, registry
from .execution import DEFERRED, OWNER_REF, REVIEW, STRATEGIES, WORKTREE
from .mission_steps import redo_later
from .safety import printable
from .work_schema import migrate
from .work_states import RESUMABLE, RETIRED, TRANSITIONS, LimitReached, TaskError
from .workspace import Workspace

CONTROLS = ("stop", "steer", "approve")  # act on a running attempt
DECISIONS = ("accept", "check")  # act on finished work
SEEN_EVERY = 10  # seconds between two signs of life


def _alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        if os.name == "nt":
            # os.kill(pid, 0) terminates processes on Windows. Query the process instead.
            import ctypes

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.restype = ctypes.c_void_p
            handle = kernel.OpenProcess(0x1000, False, pid)
            if not handle:
                return ctypes.get_last_error() == 5  # access denied means it may still be alive
            try:
                code = ctypes.c_ulong()
                return not kernel.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code)) or code.value == 259
            finally:
                kernel.CloseHandle(ctypes.c_void_p(handle))
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _git(cwd: Path, *args: str, extra: dict[str, str] | None = None) -> str:
    env = {key: value for key, value in os.environ.items()
           if key not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE")} | (extra or {})
    try:
        result = subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, *args], cwd=cwd,
                                env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise TaskError("Git could not prepare or inspect the task worktree.") from error
    if result.returncode:
        raise TaskError(printable(result.stderr.strip())[:500] or "Git could not prepare the task worktree.")
    return result.stdout


class Tasks:
    def __init__(self, ws: Workspace):
        self.ws = ws
        self.root = ws.root / "tasks"
        self.path = self.root / "tasks.sqlite3"

    @contextmanager
    def _db(self):
        try:
            migrate(self.path)
        except sqlite3.Error as error:
            raise TaskError(f"The saved tasks couldn't be opened ({error}). Nothing was changed.") from error
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.row_factory = sqlite3.Row
            self._say_whose(db)
            yield db

    def _say_whose(self, db) -> None:
        """Which project these tasks are of, so a copy of them isn't taken for another one's (registry.py)."""
        if db.execute("SELECT 1 FROM work_metadata WHERE key = 'project'").fetchone():
            return
        project = registry.identity(self.ws)
        if project:
            db.execute("INSERT OR IGNORE INTO work_metadata (key, value) VALUES ('project', ?)", (project,))
            db.commit()

    def change_hands(self, project: str, moved_from: Path | None) -> bool:
        """The owner said which project this folder is: the one that was in `moved_from`, or a new one that began as a copy.
        What was approved before is asked again. Returns False when Git couldn't find the separate copies of the tasks again."""
        if not self.path.is_file():
            return True
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            for run in db.execute("SELECT * FROM runs WHERE state = 'running'").fetchall():
                # In a copy, these processes are the original's. After a move, one may still be writing here.
                if moved_from and (_alive(run["child"]) or run["owner"] != os.getpid() and _alive(run["owner"])):
                    raise TaskError(f"Task {run['task']} is still being worked on. Stop that Mishmish first, then try again.")
                db.execute("UPDATE runs SET state = 'interrupted', ended_at = ?, child = NULL WHERE number = ?", (time.time(), run["number"]))
                if run["clock"] is not None:
                    self._settle(db, run, run["seen_at"])
                if self._get(db, run["task"])["state"] in ("running", "waiting for approval", "verifying"):
                    self._transition(db, run["task"], run["number"], "interrupted", "The project's folder was moved or copied.")
            db.execute("UPDATE work_approvals SET state = 'expired' WHERE state IN ('pending', 'approved')")
            db.execute("DELETE FROM mission_approvals")
            db.execute("UPDATE missions SET state = 'interrupted', runner = NULL WHERE state = 'running'")
            db.execute("UPDATE watches SET state = 'draft', approved_at = NULL WHERE state IN ('on', 'paused')")
            db.execute("DELETE FROM work_leases")
            if not moved_from:  # the original says and does these itself
                db.execute("UPDATE work_messages SET state = 'dropped', text = '', error = ? WHERE state IN ('waiting', 'sending')",
                           ("It belongs to the project this was copied from.",))
                for row in db.execute("SELECT id, payload FROM tasks WHERE payload IS NOT NULL AND state NOT IN (?, ?)", RETIRED).fetchall():
                    db.execute("UPDATE tasks SET payload = ? WHERE id = ?", (json.dumps({**json.loads(row["payload"]), "imported": True}), row["id"]))
            db.execute("INSERT OR REPLACE INTO work_metadata (key, value) VALUES ('project', ?)", (project,))
            copies = [str(self.worktree(row["id"])) for row in db.execute("SELECT id FROM tasks") if (self.worktree(row["id"]) / ".git").is_file()]
        # Repairing rewrites every copy Git knows of, so never while another folder may still be using them.
        if not copies or not moved_from or moved_from == self.ws.root or (moved_from.parent / ".git").exists():
            return not copies or moved_from == self.ws.root
        try:
            _git(self.ws.project_root, "worktree", "repair", *copies)
        except TaskError:
            return False
        return True

    def head(self) -> str:
        """The commit a new task would start from."""
        return _git(self.ws.project_root, "rev-parse", "--verify", "HEAD^{commit}").strip()

    def create(self, goal: str, request: str | None = None, *, kind: str = "coding", strategy: str = WORKTREE,
               origin: str | None = None, session: str | None = None, requirements: list | None = None,
               ceiling: str = "careful", base: str | None = None, background: str = "") -> tuple[str, bool]:
        """`kind` is what the task is for, `strategy` how it is carried out, `requirements` what must be checked at the end.
        `base` is the commit to work from, when it isn't the project's latest. A review with one reads a copy of it."""
        if not goal.strip():
            raise TaskError("Tell the delegate what to do.")
        self.check_strategy(strategy)
        if strategy == WORKTREE and base is None:
            try:
                base = self.head()
            except TaskError as error:
                raise TaskError("Tracked delegation needs a Git project with a first commit. To only read this folder, use "
                                "/delegate review. For a one-off job, use /delegate once.") from error
        self.ws.ensure_private_patterns()
        self.root.mkdir(mode=0o700, exist_ok=True)
        task_id = uuid4().hex[:12]
        with self._db() as db:
            created = db.execute("""INSERT INTO tasks (id, goal, base, request, kind, strategy, owner, created_at, origin, session, requirements, ceiling, background)
                                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(request) DO NOTHING""",
                                 (task_id, goal, base, request, kind, strategy, OWNER_REF, time.time(), origin, session,
                                  json.dumps(requirements or []), ceiling, background)).rowcount
            if not created:
                task_id = db.execute("SELECT id FROM tasks WHERE request = ?", (request,)).fetchone()["id"]
            else:
                self._event(db, task_id, None, "queued", "Request accepted.")
        return task_id, bool(created)

    @staticmethod
    def check_strategy(strategy: str) -> None:
        if strategy not in STRATEGIES:
            raise TaskError(f"This Mishmish can't work the way this task needs ({printable(str(strategy))[:40]}), so it wasn't started.")

    def _get(self, db, task_id: str):
        row = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise TaskError(f"No task {task_id} in this project.")
        return row

    def _latest(self, db, task_id: str):
        return db.execute("SELECT * FROM runs WHERE task = ? ORDER BY number DESC LIMIT 1", (task_id,)).fetchone()

    def _transition(self, db, task: str, attempt: int | None, state: str, reason: str) -> None:
        """Change a task's state and record it, both or neither. An older attempt can't change anything."""
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        current = self._get(db, task)["state"]
        if attempt is not None:
            latest = self._latest(db, task)
            if latest is None or latest["number"] != attempt:
                raise TaskError("That attempt is out of date. Open the current task status.")
        if state not in TRANSITIONS.get(current, ()):
            raise TaskError(f"Task {task} cannot go from {current} to {state}.")
        db.execute("UPDATE tasks SET state = ?, reason = ? WHERE id = ?", (state, reason, task))
        self._event(db, task, attempt, state, reason)

    def end_attempt(self, db, task: str, number: int, state: str, reason: str) -> None:
        """Close a saved request's attempt. Its task follows, through the same steps as any other."""
        db.execute("UPDATE runs SET state = ?, ended_at = ? WHERE number = ?",
                   ("released" if state == "queued" else state, time.time(), number))
        if state == "completed":
            self._transition(db, task, number, "verifying", "Worker reply received.")
        self._transition(db, task, number, state, reason)

    @staticmethod
    def _event(db, task: str, attempt: int | None, state: str, reason: str) -> None:
        db.execute("INSERT INTO work_events (task, attempt, state, reason, at) VALUES (?, ?, ?, ?, ?)",
                   (task, attempt, state, reason, time.time()))

    def get(self, task_id: str):
        if not re.fullmatch(r"[a-f0-9]{12}", task_id) or not self.path.is_file():
            raise TaskError("Use a task ID from /delegate list.")
        with self._db() as db:
            return self._get(db, task_id), self._latest(db, task_id)

    @staticmethod
    def _state(run) -> str:
        if run is None:
            return "queued"
        if run["state"] == "running":
            return "running" if _alive(run["owner"]) or _alive(run["child"]) else "interrupted"
        if _alive(run["child"]):
            return "running"
        return run["state"]

    def _status(self, task, run) -> str:
        state = self._state(run)
        if state in ("queued", "running"):
            return task["state"]
        return state

    def _recover(self, db, task, run) -> None:
        if run is not None and run["state"] == "running" and self._state(run) == "interrupted":
            number = run["number"]
            db.execute("UPDATE runs SET state = 'interrupted', ended_at = ? WHERE number = ?", (time.time(), number))
            if run["clock"] is not None:  # nobody knows when it ended, only when it was last seen
                self._settle(db, run, run["seen_at"])
            self._transition(db, task, number, "interrupted", "The worker process exited without recording an outcome.")
            self._close_requests(db, task, number, stopped=False, expired=True)

    @staticmethod
    def _settle(db, run, ended: float) -> None:
        db.execute("UPDATE runs SET seconds = seconds + ?, clock = NULL WHERE number = ?",
                   (max(0, ended - run["clock"]), run["number"]))

    def standing(self, task_id: str):
        """(task, latest attempt, is it being worked on), after recording an attempt whose process is gone."""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            self._recover(db, task_id, self._latest(db, task_id))
            run = self._latest(db, task_id)
            active = self._state(run) == "running"
            if active and run["clock"] is not None:  # also for a worker that outlived the process that would say so
                db.execute("UPDATE runs SET seen_at = ? WHERE number = ?", (budgets.now(), run["number"]))
            return self._get(db, task_id), run, active

    def summaries(self, limit: int = 20) -> list[dict]:
        """The newest tasks, enough of each to recognise it."""
        if not self.path.is_file():
            return []
        with self._db() as db:
            found = []
            for row in db.execute("SELECT * FROM tasks WHERE strategy != ? ORDER BY rowid DESC LIMIT ?",
                                  (DEFERRED, limit)).fetchall():
                run = self._latest(db, row["id"])
                found.append({"id": row["id"], "state": self._status(row, run), "goal": printable(row["goal"]),
                              "program": run["program"] if run else None, "account": run["account"] if run else None})
            return found

    def attempted(self, request: str) -> bool:
        """Has this very message already started an attempt?"""
        with self._db() as db:
            return db.execute("SELECT 1 FROM runs WHERE request = ?", (request,)).fetchone() is not None

    def check_resumable(self, task_id: str) -> None:
        """Say early what `claim` would refuse. Only `claim` decides: another process may get there in between."""
        self._refuse(task_id, self._state(self.get(task_id)[1]))

    @staticmethod
    def _refuse(task_id: str, state: str) -> None:
        if state == "running":
            raise TaskError(f"Task {task_id} is already running.")
        if state == "completed":
            raise TaskError(f"Task {task_id} is complete. Use /delegate status {task_id} to review it.")
        if state not in RESUMABLE:
            raise TaskError(f"Task {task_id} cannot resume while it is {state}.")

    def claim(self, task_id: str, program: str, account: str, model: str | None, mode: str, request: str | None = None,
              origin: str | None = None, *, reviewed: int = 0, guard: Callable | None = None,
              measurable: Callable[[], bool] | None = None):
        """`guard` gets the store while it is locked, and raises when the attempt may no longer start. A mission's limits hold
        here for any of its tasks, whoever resumes it. `measurable`: does the account this would use report its usage?"""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if guard:
                guard(db)
            task = self._get(db, task_id)
            strategy = task["strategy"]
            self.check_strategy(strategy)
            previous = self._latest(db, task_id)
            if request and db.execute("SELECT 1 FROM runs WHERE request = ?", (request,)).fetchone():
                return None, previous, mode
            state = self._state(previous)
            self._refuse(task_id, state)
            if state == "interrupted":
                self._recover(db, task_id, previous)
            mission = budgets.mission_of(db, task_id)
            reason = budgets.refusal(db, mission, measurable) if mission else ""
            if reason:
                raise LimitReached(reason)
            if reviewed:
                if previous is None or previous["number"] != reviewed:
                    raise TaskError("That checkpoint is out of date. Open the current task status.")
                db.execute("""UPDATE work_actions SET state = CASE WHEN state = 'received' THEN 'accepted' ELSE 'reviewed' END
                              WHERE scope = ? AND attempt <= ? AND (state IN ('pending', 'reported') OR
                              (kind = 'file change' AND state = 'received'))""", (task_id, reviewed))
                self._event(db, task_id, reviewed, "reviewed", "Owner reviewed the unresolved handoff checkpoint.")
            if mission and previous:
                redo_later(self, db, mission, task_id)
            if strategy == REVIEW or task["ceiling"] == "strict" or previous and previous["mode"] == "strict":
                mode = "strict"
            row = db.execute("""INSERT INTO runs (task, program, account, model, mode, state, owner, request, origin, started_at, clock, seen_at)
                                VALUES (?, ?, ?, ?, ?, 'running', ?, ?, ?, ?, ?, ?)""",
                             (task_id, program, account, model, mode, os.getpid(), request, origin, time.time(),
                              budgets.now(), budgets.now()))
            number = row.lastrowid
            self._transition(db, task_id, number, "running", "Worker claimed the attempt.")
            return number, previous, mode

    def child_started(self, number: int, pid: int) -> None:
        with self._db() as db:
            db.execute("UPDATE runs SET child = ? WHERE number = ?", (pid, number))

    def thread_started(self, number: int, thread: str) -> None:
        with self._db() as db:
            db.execute("UPDATE runs SET thread = ? WHERE number = ?", (thread, number))

    @staticmethod
    def requirements(task) -> list[str]:
        """The commands that must pass before the task counts as done."""
        return [str(command) for command in json.loads(task["requirements"] or "[]")]

    def verifying(self, task: str, number: int) -> None:
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            run = db.execute("SELECT state FROM runs WHERE number = ?", (number,)).fetchone()
            if run is None or run["state"] != "running":
                raise TaskError("That attempt is over. Open the current task status.")
            self._transition(db, task, number, "verifying", "Checking the work.")

    def record_checks(self, task: str, number: int, results: list) -> None:
        """One set of results per round. Earlier rounds stay as history."""
        now = time.time()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            latest = self._latest(db, task)
            if latest is None or latest["number"] != number:
                raise TaskError("That attempt is out of date. Open the current task status.")
            db.executemany("""INSERT INTO work_checks (task, attempt, command, outcome, revision, evidence, at)
                              VALUES (?, ?, ?, ?, ?, ?, ?)""",
                           [(task, number, command, outcome, revision, evidence, now)
                            for command, outcome, evidence, revision in results])

    @staticmethod
    def _checks(db, task: str, number: int) -> list[dict]:
        """The latest round for this attempt."""
        return [dict(row) for row in db.execute(
            """SELECT command, outcome, revision, evidence, at FROM work_checks WHERE task = ? AND attempt = ?
               AND at = (SELECT MAX(at) FROM work_checks WHERE task = ? AND attempt = ?) ORDER BY id""",
            (task, number, task, number))]

    def checks(self, task: str, number: int) -> list[dict]:
        with self._db() as db:
            return self._checks(db, task, number)

    def reclaim(self, task_id: str, number: int):
        """Take a finished attempt again, only to check it: nothing else may work on the task meanwhile."""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            task, run = self._get(db, task_id), self._latest(db, task_id)
            if run is None or run["number"] != number:
                raise TaskError("That attempt is out of date. Open the current task status.")
            if self._state(run) == "running":
                raise TaskError(f"Task {task_id} is already running.")
            if not self.requirements(task):
                raise TaskError("This task has no automatic check. Review it, then use /delegate accept.")
            if not self._checks(db, task_id, number):
                raise TaskError("The worker never finished this attempt, so there is nothing to check yet. Resume it.")
            db.execute("UPDATE runs SET state = 'running', owner = ?, child = NULL WHERE number = ?", (os.getpid(), number))
            self._transition(db, task_id, number, "verifying", "Checking the work again.")
            return task, run

    def finish(self, number: int, state: str, report: str, reason: str = "", *, launched: bool = True,
               used: float | None = None) -> None:
        """`report` is the worker's own account. `reason` says why the task isn't done when the report doesn't.
        `launched`: did a worker start at all? `used` is what it took of its account's limit, None when nothing said so."""
        if state not in (RESUMABLE - {"queued"}) | {"completed"}:
            raise TaskError(f"Invalid attempt outcome: {state}")
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            run = db.execute("SELECT * FROM runs WHERE number = ?", (number,)).fetchone()
            if run is None or run["state"] != "running":
                return
            if run["clock"] is not None:  # not for an attempt taken again only to check it: that one is settled
                self._settle(db, run, budgets.now())
                db.execute("UPDATE runs SET charged = ?, used = ? WHERE number = ?",
                           (int(launched), used if launched else 0, number))
            task = run["task"]
            if self._latest(db, task)["number"] != number:  # a newer attempt owns the task now
                db.execute("UPDATE runs SET state = 'interrupted', ended_at = ? WHERE number = ?", (time.time(), number))
                self._close_requests(db, task, number, stopped=False, expired=True)
                return
            child = run["child"] if _alive(run["child"]) else None
            if state == "completed" and self._get(db, task)["state"] != "verifying":
                self._transition(db, task, number, "verifying", "Worker report received.")
            cleaned = printable(report)[:4000]
            db.execute("UPDATE runs SET state = ?, report = ?, child = ?, ended_at = ? WHERE number = ?",
                       (state, cleaned, child, time.time(), number))
            self._transition(db, task, number, state, "" if state == "completed" else printable(reason or cleaned)[:500])
            self._close_requests(db, task, number, stopped=state == "stopped")

    def _close_requests(self, db, task: str, number: int, *, stopped: bool, expired: bool = False) -> None:
        db.execute("""UPDATE work_approvals SET state = ?
                   WHERE task = ? AND attempt = ? AND state IN ('pending', 'approved')""",
                   ("expired" if expired else "closed", task, number))
        db.execute("""UPDATE work_controls SET state = ?
                   WHERE task = ? AND attempt = ? AND operation = 'stop' AND state = 'requested'""",
                   ("confirmed" if stopped else "ended first", task, number))

    def active_attempt(self, db, task: str, number: int) -> bool:
        run = self._latest(db, task)
        return (run is not None and run["number"] == number and run["state"] == "running"
                and _alive(run["owner"]) and not self._stop_requested(db, task, number))

    @staticmethod
    def _stop_requested(db, task: str, number: int) -> bool:
        return db.execute("""SELECT 1 FROM work_controls
                           WHERE task = ? AND attempt = ? AND operation = 'stop' AND state = 'requested'""",
                          (task, number)).fetchone() is not None

    def stop_requested(self, task: str, number: int) -> bool:
        with self._db() as db:
            return self._stop_requested(db, task, number)

    def overrun(self, task: str, number: int) -> str:
        """Why this attempt must end now, or "". Asked again and again while it works, so it also notes the sign of life."""
        with self._db() as db:
            moment = budgets.now()
            db.execute("UPDATE runs SET seen_at = ? WHERE number = ? AND clock IS NOT NULL AND seen_at <= ?",
                       (moment, number, moment - SEEN_EVERY))
            return budgets.overrun(db, task)

    def pending_approvals(self, task: str, number: int) -> list[str]:
        with self._db() as db:
            return [row["id"] for row in db.execute("""SELECT id FROM work_approvals WHERE task = ? AND attempt = ?
                                AND state = 'pending' AND expires > ?""", (task, number, time.time()))]

    def control(self, operation: str, task: str, number: int, body: str, delivery: str | None, authorize) -> str:
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            authorize()
            self._get(db, task)
            self._recover(db, task, self._latest(db, task))
            rows = db.execute("""SELECT * FROM work_controls WHERE delivery = ? OR
                              (task = ? AND attempt = ? AND operation = 'stop' AND ? = 'stop' AND (state = 'requested' OR ?))
                              ORDER BY rowid""", (delivery, task, number, operation,
                                                  # an attempt being checked again is active: its earlier stop is spent
                                                  not self.active_attempt(db, task, number))).fetchall()
            if rows:
                row = rows[0]
                if (row["task"], row["attempt"], row["operation"]) != (task, number, operation):
                    raise TaskError("That delivery was already used for another control.")
                return self.control_text(row)
            if not self.active_attempt(db, task, number):
                return "That attempt is no longer active."
            control_id = uuid4().hex[:12]
            state = "requested" if operation == "stop" else "saved for checkpoint"
            db.execute("""INSERT INTO work_controls (id, task, attempt, operation, body, state, delivery)
                          VALUES (?, ?, ?, ?, ?, ?, ?)""", (control_id, task, number, operation, body, state, delivery))
            self._event(db, task, number, operation, state)
            if operation == "stop":
                db.execute("""UPDATE work_approvals SET state = 'closed' WHERE task = ? AND attempt = ?
                              AND state IN ('pending', 'approved')""", (task, number))
            return self.control_text(db.execute("SELECT * FROM work_controls WHERE id = ?", (control_id,)).fetchone())

    @staticmethod
    def control_text(row) -> str:
        target = f"Task {row['task']} · attempt {row['attempt']}"
        if row["operation"] == "stop":
            return f"{target} · stop {row['state']}."
        return f"{target} · note saved for the next resume. This worker does not support live steering."

    def checkpoint_notes(self, task: str, number: int) -> list[str]:
        with self._db() as db:
            return [row["body"] for row in db.execute("""SELECT body FROM work_controls WHERE task = ? AND attempt <= ?
                    AND operation = 'steer' ORDER BY rowid""", (task, number))]

    def events(self, task: str) -> list[dict]:
        with self._db() as db:
            return [dict(row) for row in db.execute("SELECT * FROM work_events WHERE task = ? ORDER BY sequence", (task,))]

    def worktree(self, task_id: str) -> Path:
        return self.root / task_id

    def prepare(self, task, *, create: bool = True) -> Path:
        """The folder the worker works in. Only the task's own strategy: there is no falling back to another."""
        self.check_strategy(task["strategy"])
        if task["strategy"] == REVIEW and not task["base"]:
            folder = self.ws.project_root.resolve()
            if not folder.is_dir():
                raise TaskError("The folder to review is missing.")
            return folder
        if not task["base"]:
            raise TaskError("This task has no verified commit to start from, so nothing was changed.")
        worktree = self.worktree(task["id"])
        if not worktree.exists():
            if not create:
                raise TaskError("The task worktree is missing.")
            _git(self.ws.project_root, "worktree", "add", "--detach", str(worktree), task["base"])
        root = Path(_git(worktree, "rev-parse", "--show-toplevel").strip()).resolve()
        worktree_git = _git(worktree, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
        project_git = _git(self.ws.project_root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
        if root != worktree.resolve() or Path(worktree_git).resolve() != Path(project_git).resolve():
            raise TaskError("The task worktree could not be verified. Review its directory before resuming.")
        project_prefix = _git(self.ws.project_root, "rev-parse", "--show-prefix").rstrip("\n")
        working_dir = (worktree / project_prefix).resolve()
        if not working_dir.is_relative_to(worktree) or not working_dir.is_dir():
            raise TaskError("The project's folder is missing from the task's base commit.")
        return working_dir

    def changes(self, task) -> str:
        if task["strategy"] != WORKTREE:
            return "This task only reads, so it changes nothing."
        worktree = self.worktree(task["id"])
        if not (worktree / ".git").is_file():
            return "No task worktree yet."
        try:
            tracked = _git(worktree, "diff", "--no-ext-diff", "--name-status", task["base"], "--")
            untracked = _git(worktree, "ls-files", "--others", "--exclude-standard")
        except TaskError:
            return "Change list unavailable. Inspect the worktree before resuming."
        changes = [*tracked.splitlines(), *(f"?\t{name}" for name in untracked.splitlines())]
        return printable("\n".join(changes))[:1200] or "No changes recorded."
