"""The legume queue lives in the project work store, with a one-time import of the old queue."""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from uuid import uuid4

from . import homestore
from .tasks import Tasks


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
            db.execute("INSERT INTO deferred (id, payload) VALUES (?, ?)", (identity, json.dumps(item)))
            valid += 1
        db.execute("INSERT INTO work_metadata (key, value) VALUES ('legume-import', ?)",
                   (json.dumps({"imported": valid, "unreadable": unreadable}),))

    def add(self, item):
        identity = uuid4().hex
        with self.transaction(create=True) as db:
            db.execute("INSERT INTO deferred (id, payload) VALUES (?, ?)",
                       (identity, json.dumps({**item, "queue_id": identity})))
            self.store._event(db, identity, None, "queued", "Request saved while the real worker was unavailable.")

    @staticmethod
    def rows(db):
        if db is None:
            return []
        return [json.loads(row["payload"]) for row in db.execute(
            "SELECT payload FROM deferred WHERE retired = 0 ORDER BY position")]

    def list(self):
        with self.transaction() as db:
            return self.rows(db)

    def change(self, transform, *, consent=None):
        with self.transaction() as db:
            for before in self.rows(db):
                after = transform(before)
                if after is None:
                    db.execute("UPDATE deferred SET retired = 1 WHERE id = ?", (before["queue_id"],))
                    self.store._event(db, before["queue_id"], before.get("attempt"),
                                      "completed" if before.get("run") else "stopped",
                                      "Deferred request retired.")
                elif after != before:
                    db.execute("UPDATE deferred SET payload = ? WHERE id = ?",
                               (json.dumps(after), before["queue_id"]))
                    if after.get("run"):
                        state, reason = "running", "Worker claimed the deferred request."
                        if consent:
                            self._record_consent(db, after, consent)
                    elif after.get("interrupted"):
                        state, reason = "interrupted", "The request may be partly complete."
                    else:
                        state, reason = "queued", "The request is waiting for a worker."
                    self.store._event(db, before["queue_id"], after.get("attempt"), state, reason)

    def _record_consent(self, db, item, consent):
        question, grant, scope = consent
        identity, number = item["queue_id"], item["attempt"]
        approval = hashlib.sha256(f"{question}:{identity}:{number}".encode()).hexdigest()[:10]
        db.execute("""INSERT INTO work_approvals (id, project, task, attempt, action, scope, summary, expires, state)
                      VALUES (?, ?, ?, ?, ?, ?, 'Finish this deferred request', ?, 'consumed')""",
                   (approval, grant.project, identity, number, grant.action, scope, grant.expires_at))
        self.store._event(db, identity, number, "approval", f"{approval} consumed")
