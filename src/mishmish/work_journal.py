"""What tracked work was about to do and what is known to have happened, so whoever takes over repeats nothing blindly."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

from .handoff import redacted
from .tasks import Tasks
from .work_states import TaskError
from .workspace import Workspace

REVIEW_REQUIRED = "Recovery paused. Review unresolved actions and check the actual files or delivery history before continuing."
READ_EVENTS = {"read", "read_file", "list_dir", "glob", "grep", "web_search", "web_fetch", "webfetch", "websearch"}
CHECKED_TOOLS = {"write_file", "edit_file", "delete_file", "notify", "bash"}


class ReviewRequired(ValueError):
    pass


def file_receipt(path: Path) -> str:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise OSError("Cannot verify this file.")
    if not path.exists():
        return "missing"
    with path.open("rb") as handle:
        digest = hashlib.sha256()
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
        return digest.hexdigest()


class Journal:
    """Keep action metadata only. Arguments, provider output and file contents are never journaled."""

    def __init__(self, ws: Workspace, scope: str, attempt: int | None = None):
        self.ws, self.scope, self.attempt = ws, scope, attempt
        self.store = Tasks(ws)

    def begin(self, kind: str, path: str | None = None, before: str | None = None,
              fingerprint: str | None = None, *, retry=False, observation=False) -> int | None:
        if not self.store.root.is_dir():
            self.ws.ensure_private_patterns()
            self.store.root.mkdir(mode=0o700, exist_ok=True)
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if self.attempt is not None and not observation and not self.store.active_attempt(db, self.scope, self.attempt):
                raise TaskError("The attempt ended before this action could start.")
            if not observation and kind in ("file change", "notification") and db.execute(
                """SELECT 1 FROM work_actions WHERE scope = ? AND kind = ? AND path IS ? AND state = 'pending'""",
                (self.scope, kind, path),
            ).fetchone():
                raise TaskError("A prior action still needs a receipt. Check the outcome before trying again.")
            if retry and db.execute("""SELECT 1 FROM work_actions WHERE scope = ? AND kind = ?
                        AND fingerprint IS ? AND state IN ('received', 'accepted', 'reviewed')
                        AND (attempt IS NULL OR attempt < ?) LIMIT 1""",
                        (self.scope, kind, fingerprint, self.attempt)).fetchone():
                return None
            return db.execute("""INSERT INTO work_actions (scope, attempt, kind, path, before, fingerprint, at)
                                 VALUES (?, ?, ?, ?, ?, ?, ?)""",
                              (self.scope, self.attempt, kind, path, before, fingerprint, time.time())).lastrowid

    def received(self, action: int, receipt: str = "confirmed") -> None:
        with self.store._db() as db:
            db.execute("""UPDATE work_actions SET state = 'received', receipt = ?
                          WHERE id = ? AND scope = ? AND state = 'pending'""", (receipt, action, self.scope))

    def actions(self):
        if not self.store.path.is_file():
            return []
        with self.store._db() as db:
            return db.execute("SELECT * FROM work_actions WHERE scope = ? ORDER BY id", (self.scope,)).fetchall()

    def evidence(self, folder: Path, *, reconcile_files: bool = True, retry: bool = True) -> tuple[str, str]:
        """(confirmed, unresolved). A worker saying it succeeded doesn't settle what couldn't be observed, so before anything
        is repeated (`retry`) such actions still count as unresolved."""
        actions = self.actions()
        files = {row["path"]: row for row in actions if row["kind"] == "file change" and row["path"] is not None
                 and row["state"] != "reviewed"} if reconcile_files else {}
        unresolved = [row["kind"] + (f" ({row['path']})" if row["path"] else "")
                      for row in actions if row["state"] == "pending"
                      or retry and row["state"] == "reported" and row["kind"] == "opaque provider action"]
        for path, row in files.items():
            if row["state"] != "received":
                continue
            candidate = folder / path
            try:
                matches = candidate.resolve().is_relative_to(folder) and file_receipt(candidate) == row["receipt"]
            except (OSError, RuntimeError, ValueError):
                matches = False
            if not matches:
                unresolved.append(f"file changed since its receipt ({path})")
        confirmed = [row["kind"] + (f" ({row['path']})" if row["path"] else "")
                     for row in actions if row["state"] in ("received", "accepted") and row["kind"] != "provider run"]
        return "; ".join(dict.fromkeys(confirmed))[:600], "; ".join(dict.fromkeys(unresolved))[:600]

    def observed(self, event: dict, folder: Path | None = None) -> None:
        paths = event.get("file_receipts")
        if folder is not None and isinstance(paths, list) and 0 < len(paths) <= 50:
            if all(isinstance(path, str) and self._observed_file(folder, path) for path in paths):
                return
        name = str(event.get("name") or "").lower()
        managed = event.get("managed") and name.removeprefix("mcp__mishmish__") in READ_EVENTS | CHECKED_TOOLS
        if event.get("opaque") or (not managed and name not in READ_EVENTS):
            self.begin("opaque provider action", observation=True)

    def _observed_file(self, folder: Path, path: str) -> bool:
        try:
            candidate = folder / path
            if candidate.is_symlink() or not candidate.resolve().is_relative_to(folder):
                return False
            relative = candidate.resolve().relative_to(folder).as_posix()
            if redacted(self.ws, relative, 400) != relative:
                return False
            action = self.begin("file change", relative, observation=True)
            self.received(action, file_receipt(candidate))
            return True
        except (OSError, RuntimeError, ValueError):
            return False

    def observed_return(self) -> None:
        if self.store.path.is_file():
            with self.store._db() as db:
                db.execute("""UPDATE work_actions SET state = 'reported' WHERE scope = ? AND attempt IS ?
                              AND kind = 'opaque provider action' AND state = 'pending'""", (self.scope, self.attempt))

    def save(self, paths: str, next_step: str, last_check: str = "") -> None:
        with self.store._db() as db:
            db.execute("INSERT OR REPLACE INTO work_checkpoints VALUES (?, ?, ?, ?)",
                       (self.attempt, redacted(self.ws, paths, 1200), redacted(self.ws, last_check, 500), next_step))

    def checked(self, last_check: str) -> None:
        with self.store._db() as db:
            db.execute("UPDATE work_checkpoints SET last_check = ? WHERE attempt = ?", (last_check, self.attempt))
