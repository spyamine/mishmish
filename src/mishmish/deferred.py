"""The legume queue lives in the project work store, with a one-time import of the old queue."""

from __future__ import annotations

import hashlib
import json
import time
from contextlib import contextmanager
from uuid import uuid4

from . import homestore
from .execution import DEFERRED
from .tasks import Tasks
from .work_schema import add_deferred
from .work_states import RETIRED


@contextmanager
def acting_for(item: dict):
    """The conversation strategy's execution context: turns started inside belong to this request's claimed attempt, so
    a yes is good for that attempt only. It gives no rights (see policy.at_most for those)."""
    from .tools import RUNTIME

    before = getattr(RUNTIME, "saved", None)
    RUNTIME.saved = item["queue_id"], str(item["attempt"])
    try:
        yield
    finally:
        RUNTIME.saved = before


class Deferred:
    def __init__(self, ws):
        self.store = Tasks(ws)
        self.legacy = ws.root / "queue.jsonl"

    @contextmanager
    def transaction(self, *, create=False):
        if not (create or self.legacy.is_file() or self.store.path.is_file()):
            yield None
            return
        self.store.root.mkdir(mode=0o700, exist_ok=True)
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            self._import(db)
            yield db

    def _import(self, db):
        if not self.legacy.is_file() or db.execute(
            "SELECT 1 FROM work_metadata WHERE key = 'legume-import'"
        ).fetchone():
            return
        valid, unreadable = 0, 0
        with homestore.alone():
            lines = self.legacy.read_bytes().splitlines() if self.legacy.is_file() else []
        for position, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except (UnicodeError, ValueError):
                item = None
            if not isinstance(item, dict) or not isinstance(item.get("request"), str) or not item["request"]:
                unreadable += 1
                continue
            identity = hashlib.sha256(str(position).encode() + b"\0" + line).hexdigest()
            item = {**item, "queue_id": identity, "imported": True}
            add_deferred(db, identity, item)
            valid += 1
        db.execute("INSERT INTO work_metadata (key, value) VALUES ('legume-import', ?)",
                   (json.dumps({"imported": valid, "unreadable": unreadable}),))

    def add(self, item):
        identity = uuid4().hex
        with self.transaction(create=True) as db:
            add_deferred(db, identity, {**item, "queue_id": identity})
            self.store._event(db, identity, None, "queued", "Request saved while the real worker was unavailable.")

    @staticmethod
    def rows(db):
        if db is None:
            return []
        return [json.loads(row["payload"]) for row in db.execute(
            "SELECT payload FROM tasks WHERE payload IS NOT NULL AND state NOT IN (?, ?) ORDER BY rowid", RETIRED)]

    def list(self):
        with self.transaction() as db:
            return self.rows(db)

    def change(self, transform, *, consent=None):
        with self.transaction() as db:
            for before in self.rows(db):
                after = transform(before)
                if after is None:
                    self._retire(db, before)
                elif after != before:
                    self._update(db, before, after, consent)

    def _retire(self, db, item):
        task = item["queue_id"]
        if item.get("run"):
            self.store.end_attempt(db, task, item["attempt"], "completed", "Deferred request finished.")
        else:
            self.store._transition(db, task, None, "stopped", "Deferred request discarded.")

    def _update(self, db, before, after, consent):
        """`after` is updated in place with its attempt number, which the caller then holds."""
        store, task = self.store, before["queue_id"]
        claimed = after.get("run") and after.get("run") != before.get("run")
        if claimed:
            if store._get(db, task)["state"] == "running":  # a program that is gone had started it
                store.end_attempt(db, task, before["attempt"], "interrupted", "The request may be partly complete.")
            after["attempt"] = db.execute(
                """INSERT INTO runs (task, program, account, mode, state, owner, origin, started_at)
                   VALUES (?, ?, '', '', 'running', ?, ?, ?)""",
                (task, DEFERRED, after["run"].get("pid"), after.get("channel"), time.time())).lastrowid
            store._transition(db, task, after["attempt"], "running", "Worker claimed the deferred request.")
            if consent:
                self._record_consent(db, after, consent)
        elif not after.get("run"):
            state, reason = (("interrupted", "The request may be partly complete.") if after.get("interrupted")
                             else ("queued", "The request is waiting for a worker."))
            if before.get("run"):
                store.end_attempt(db, task, before["attempt"], state, reason)
            elif store._get(db, task)["state"] != state:
                store._transition(db, task, None, state, reason)
        db.execute("UPDATE tasks SET payload = ? WHERE id = ?", (json.dumps(after), task))

    def _record_consent(self, db, item, consent):
        question, grant, scope = consent
        identity, number = item["queue_id"], item["attempt"]
        approval = hashlib.sha256(f"{question}:{identity}:{number}".encode()).hexdigest()[:10]
        db.execute("""INSERT INTO work_approvals (id, project, task, attempt, action, scope, summary, expires, state)
                      VALUES (?, ?, ?, ?, ?, ?, 'Finish this deferred request', ?, 'consumed')""",
                   (approval, grant.project, identity, number, grant.action, scope, grant.expires_at))
        self.store._event(db, identity, number, "approval", f"{approval} consumed")
