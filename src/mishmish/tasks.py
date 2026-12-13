"""Private, persistent delegate tasks. Each task has one worktree and one active attempt."""

from __future__ import annotations

import os
import re
import sqlite3
import subprocess
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from .safety import printable
from .workspace import Workspace

COMMANDS = ("list", "status", "resume")
HELP = "/delegate list · /delegate status ID · /delegate resume ID [codex|claude_code]"


class TaskError(ValueError):
    pass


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


def _git(cwd: Path, *args: str) -> str:
    env = {key: value for key, value in os.environ.items()
           if key not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE")}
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
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def create(self, goal: str, request: str | None = None) -> tuple[str, bool]:
        if not goal.strip():
            raise TaskError("Tell the delegate what to do.")
        try:
            base = _git(self.ws.project_root, "rev-parse", "--verify", "HEAD^{commit}").strip()
        except TaskError as error:
            raise TaskError("Tracked delegation needs a Git project with a first commit. For a one-off job, use /delegate once.") from error
        self.ws.ensure_private_patterns()
        self.root.mkdir(mode=0o700, exist_ok=True)
        task_id = uuid4().hex[:12]
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, goal TEXT, base TEXT, request TEXT UNIQUE);
                CREATE TABLE IF NOT EXISTS runs (
                    number INTEGER PRIMARY KEY, task TEXT, program TEXT, account TEXT, model TEXT, mode TEXT,
                    state TEXT, owner INTEGER, child INTEGER, thread TEXT, report TEXT, request TEXT UNIQUE
                );
                CREATE INDEX IF NOT EXISTS runs_by_task ON runs (task, number);
            """)
            created = db.execute("INSERT INTO tasks VALUES (?, ?, ?, ?) ON CONFLICT(request) DO NOTHING",
                                 (task_id, goal, base, request)).rowcount
            if not created:
                task_id = db.execute("SELECT id FROM tasks WHERE request = ?", (request,)).fetchone()["id"]
        return task_id, bool(created)

    def _get(self, db, task_id: str):
        row = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise TaskError(f"No task {task_id} in this project.")
        return row

    def _latest(self, db, task_id: str):
        return db.execute("SELECT * FROM runs WHERE task = ? ORDER BY number DESC LIMIT 1", (task_id,)).fetchone()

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

    def list(self) -> str:
        if not self.path.is_file():
            return "No delegate tasks in this project."
        with self._db() as db:
            rows = db.execute("SELECT id, goal FROM tasks ORDER BY rowid DESC LIMIT 20").fetchall()
            return "\n".join(f"{row['id']} · {self._state(self._latest(db, row['id']))} · {' '.join(printable(row['goal']).split())[:72]}"
                             for row in rows) or "No delegate tasks in this project."

    def claim(self, task_id: str, program: str, account: str, model: str | None, mode: str, request: str | None = None):
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = self._latest(db, task_id)
            if request and db.execute("SELECT 1 FROM runs WHERE request = ?", (request,)).fetchone():
                return None, previous, mode
            state = self._state(previous)
            if state == "running":
                raise TaskError(f"Task {task_id} is already running.")
            if state == "completed":
                raise TaskError(f"Task {task_id} is complete. Use /delegate status {task_id} to review it.")
            if state == "interrupted":
                db.execute("UPDATE runs SET state = 'interrupted' WHERE number = ?", (previous["number"],))
            if previous and previous["mode"] == "strict":
                mode = "strict"
            row = db.execute("""INSERT INTO runs (task, program, account, model, mode, state, owner, request)
                                VALUES (?, ?, ?, ?, ?, 'running', ?, ?)""",
                             (task_id, program, account, model, mode, os.getpid(), request))
            return row.lastrowid, previous, mode

    def child_started(self, number: int, pid: int) -> None:
        with self._db() as db:
            db.execute("UPDATE runs SET child = ? WHERE number = ?", (pid, number))

    def thread_started(self, number: int, thread: str) -> None:
        with self._db() as db:
            db.execute("UPDATE runs SET thread = ? WHERE number = ?", (thread, number))

    def finish(self, number: int, state: str, report: str) -> None:
        with self._db() as db:
            run = db.execute("SELECT child FROM runs WHERE number = ?", (number,)).fetchone()
            child = run["child"] if run and _alive(run["child"]) else None
            db.execute("UPDATE runs SET state = ?, report = ?, child = ? WHERE number = ?",
                       (state, printable(report)[:4000], child, number))

    def worktree(self, task_id: str) -> Path:
        return self.root / task_id

    def prepare(self, task) -> Path:
        worktree = self.worktree(task["id"])
        if not worktree.exists():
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

    def status(self, task_id: str) -> str:
        task, run = self.get(task_id)
        state = self._state(run)
        lines = [f"Task {task_id} · {state}", printable(task["goal"])[:400]]
        if run:
            lines.append(f"Run {run['number']} · {run['program']} · {run['account']}")
            if run["report"]:
                lines.append(("Worker report:\n" if state == "completed" else "") + run["report"])
        lines.extend((f"Base: {task['base'][:12]}", f"Worktree: {self.worktree(task_id)}", self.changes(task)))
        return "\n".join(lines)
