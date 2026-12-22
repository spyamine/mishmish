"""One-time decisions for a tracked attempt, shared by local and chat adapters."""

from __future__ import annotations

import json
import time
from dataclasses import asdict

from . import notices, policy, registry
from .safety import printable
from .tasks import TaskError, Tasks
from .workspace import Workspace


def _scope(decision) -> str:
    return json.dumps(asdict(decision.scope), sort_keys=True)


def _expire(db, task, number):
    db.execute("""UPDATE work_approvals SET state = 'expired' WHERE task = ? AND attempt = ?
                  AND state IN ('pending', 'approved') AND expires <= ?""", (task, number, time.time()))


def listed(db, task, number) -> list[dict]:
    _expire(db, task, number)
    return [dict(row) for row in db.execute("""SELECT id, attempt, summary, expires, state FROM work_approvals
                                              WHERE task = ? AND attempt = ? ORDER BY rowid""", (task, number))]


def _decision(ws, origin, person, private):
    return policy.work(ws, "approve", project=ws.root, origin=origin, person=person, private=private)


def answer(store: Tasks, request) -> str:
    task, number = request.task_id, request.attempt
    label = f"Task {task} · attempt {number} · approval {request.approval_id}"
    with store._db() as db:
        db.execute("BEGIN IMMEDIATE")
        allowed = _decision(Workspace(store.ws.root), request.origin, request.person, request.private)
        if not allowed.allowed:
            raise TaskError(allowed.reason)
        store._recover(db, task, store._latest(db, task))
        row = db.execute("SELECT * FROM work_approvals WHERE id = ? AND task = ? AND attempt = ?",
                         (request.approval_id, task, number)).fetchone()
        if row is None:
            return f"{label} was not found."
        if row["project"] != registry.identity(store.ws):
            return f"{label} was asked for another project."
        if not store.active_attempt(db, task, number):
            return f"{label} belongs to an attempt that is stopping or over."
        _expire(db, task, number)
        row = db.execute("SELECT state FROM work_approvals WHERE id = ?", (request.approval_id,)).fetchone()
        if row["state"] != "pending":
            return f"{label} is {row['state']}."
        if request.key and db.execute("SELECT 1 FROM work_approvals WHERE delivery = ?", (request.key,)).fetchone():
            return f"{label} was not answered. That delivery was already used."
        state = "approved" if request.goal == "yes" else "denied"
        db.execute("UPDATE work_approvals SET state = ?, origin = ?, person = ?, delivery = ? WHERE id = ?",
                   (state, request.origin, request.person, request.key, request.approval_id))
        store._event(db, task, number, "approval", f"{request.approval_id} {state}")
        return f"{label} {state}."


def wait(ws, request, decision, decide, wanted, notify=None) -> str | None:
    """Publish the exact action, then consume one decision while the attempt is live."""
    store = Tasks(ws)
    grant = request.grant
    task, number = grant.task, int(grant.attempt)
    scope = _scope(decision)
    with store._db() as db:
        db.execute("BEGIN IMMEDIATE")
        if not store.active_attempt(db, task, number):
            return "The attempt is stopping or over."
        db.execute("""INSERT INTO work_approvals (id, project, task, attempt, action, scope, summary, expires, state)
                      VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending')""",
                   (request.id, grant.project, task, number, grant.action, scope,
                    printable(f"{request.reason}\n{request.detail}")[:4000], grant.expires_at))
        store._transition(db, task, number, "waiting for approval", f"Approval {request.id} requested.")
    notices.approval_requested(ws, task, number, request.id)
    if notify:
        notify(request)
    while True:
        with store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            _expire(db, task, number)
            row = db.execute("SELECT * FROM work_approvals WHERE id = ?", (request.id,)).fetchone()
            active = store.active_attempt(db, task, number)
            if not active:
                return "The attempt is stopping or over."
            state = row["state"]
            if state != "pending":
                reason = f"Approval {request.id} is {state}."
                if state == "approved":
                    fresh = Workspace(ws.root)
                    allowed = _decision(fresh, row["origin"], row["person"], True)
                    current = decide(fresh)
                    stale = (policy.stale(grant, decision, current, wanted())
                             or (_scope(current) != scope and "Permissions changed while the approval was waiting.")
                             or policy.stopped(fresh, decision.scope.channel))
                    matches = (row["project"], row["task"], row["attempt"], row["action"], row["scope"], row["expires"]) == (
                        grant.project, task, number, grant.action, scope, grant.expires_at)
                    reason = (allowed.reason if not allowed.allowed else stale if matches else "The requested action changed.")
                    state = "refused" if reason else "consumed"
                    db.execute("UPDATE work_approvals SET state = ? WHERE id = ? AND state = 'approved'", (state, request.id))
                    store._event(db, task, number, "approval", f"{request.id} {state}")
                pending = db.execute("""SELECT 1 FROM work_approvals WHERE task = ? AND attempt = ?
                                       AND state IN ('pending', 'approved')""", (task, number)).fetchone()
                if not pending:
                    store._transition(db, task, number, "running", "Worker received the approval decision.")
                return reason
        time.sleep(min(0.25, max(0.01, grant.expires_at - time.time())))
