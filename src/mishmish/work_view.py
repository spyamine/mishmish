"""What you see of tracked work: every fact about one task, and the words for it."""

from __future__ import annotations

import time

from .execution import REVIEW, WORKTREE
from .safety import printable
from .tasks import CONTROLS, DECISIONS, Tasks
from .verify import standing
from .work_approval import listed
from .work_journal import Journal
from .work_states import RESUMABLE, TaskError

COMMANDS = ("list", "status", "resume", "review", *CONTROLS, *DECISIONS)
HELP = ("/delegate review WORKER TASK · /delegate list · /delegate status ID · /delegate resume ID [WORKER]\n"
        "Add --done-when COMMAND to a new task to have the result checked.\n"
        "/delegate check ID ATTEMPT · /delegate accept ID ATTEMPT\n"
        "/delegate stop ID ATTEMPT · /delegate steer ID ATTEMPT NOTE · /delegate approve ID ATTEMPT REQUEST yes|no")


def details(store: Tasks, task_id: str) -> dict:
    """Everything worth showing about one task, as facts. `status_text` turns them into words."""
    store.get(task_id)  # validate the identifier before opening the store for updates
    with store._db() as db:
        db.execute("BEGIN IMMEDIATE")
        run = store._latest(db, task_id)
        store._recover(db, task_id, run)
        task, run = store._get(db, task_id), store._latest(db, task_id)
        state = store._status(task, run)
        checkpoint = db.execute("SELECT * FROM work_checkpoints WHERE attempt = ?",
                                (run["number"],)).fetchone() if run else None
        approvals = listed(db, task_id, run["number"]) if run else []
        checks = store._checks(db, task_id, run["number"]) if run else []
        controls = [store.control_text(row) for row in db.execute(
            "SELECT * FROM work_controls WHERE task = ? AND attempt = ? ORDER BY rowid",
            (task_id, run["number"]))] if run else []
    recovery = ""
    if run and state in RESUMABLE:
        try:
            folder = store.prepare(task, create=False)
        except TaskError:
            folder = store.worktree(task_id)
        _, recovery = Journal(store.ws, task_id).evidence(folder)
    verification, accepted = standing(store, task, run, checks)
    return {"requirements": store.requirements(task), "checks": checks, "verification": verification, "accepted": accepted,
            "id": task_id, "state": state, "reason": task["reason"], "goal": printable(task["goal"]), "base": task["base"],
            "kind": task["kind"], "strategy": task["strategy"], "created_at": task["created_at"],
            "worktree": str(store.worktree(task_id)) if task["strategy"] == WORKTREE else None, "changes": store.changes(task),
            "run": run["number"] if run else None, "program": run["program"] if run else None,
            "account": run["account"] if run else None, "report": (run["report"] if run else None) or "",
            "approvals": approvals, "controls": controls, "recovery": recovery,
            "checkpoint": dict(checkpoint) if checkpoint else None}


def status(store: Tasks, task_id: str) -> str:
    return status_text(details(store, task_id))


def list_text(found: list[dict]) -> str:
    return "\n".join(f"{task['id']} · {task['state']} · {' '.join(task['goal'].split())[:72]}"
                     for task in found) or "No delegate tasks in this project."


def next_step(task: dict, command: str = "mishmish delegate resume") -> str:
    if task.get("recovery"):
        return f"Review the unresolved actions, then use {command} {task['id']} reviewed {task['run']}."
    if any(control.endswith("stop requested.") for control in task.get("controls", [])):
        return "Wait for the worker to confirm the stop."
    if task["state"] == "waiting for approval":
        return "Review the pending approval above."
    if task["state"] == "verifying":
        return "The worker's report is being recorded."
    if task["state"] == "running":
        return "It is still working."
    if task["state"] == "completed":
        if task.get("verification") in ("stale", "not run"):
            return f"It changed since the check. Run /delegate check {task['id']} {task['run']}."
        return "Read the report. Nothing was changed." if task["strategy"] == REVIEW else "Review the changes in the worktree, then bring what you want into your branch."
    return f"Resume it: {command} {task['id']}" + ("" if task["run"] else " codex|claude_code")


VERIFICATION = {"manual": "no automatic check, so review it yourself", "passed": "passed",
                "failed": "failed", "not run": "not run", "stale": "out of date: the files changed since the check"}


def check_lines(task: dict) -> list[str]:
    if not task["run"]:
        return [f"Done when: {command}" for command in task.get("requirements", [])]
    lines = [f"Verification: {VERIFICATION[task['verification']]}"] if task.get("verification") else []
    for check in task.get("checks", []):
        stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(check["at"]))
        lines.append(f"Check {check['outcome']} · {check['command']} · files {check['revision'][:12]} · {stamp}")
        if check["outcome"] != "passed" or task.get("verification") == "passed":
            lines.append(check["evidence"][-400:])
    if task.get("accepted") != "no":
        lines.append("Accepted by you" if task.get("accepted") == "yes" else "You accepted an earlier version of these files")
    return lines


def status_text(task: dict) -> str:
    lines = [f"Task {task['id']} · {task['state']}", task["goal"][:400]]
    if task["run"]:
        lines.append(f"Run {task['run']} · {task['program']} · {task['account']}")
        if task["report"]:
            lines.append(("Worker report:\n" if task["state"] == "completed" else "") + task["report"])
    if task["base"]:
        lines.append(f"Base: {task['base'][:12]}")
    if task["worktree"]:
        lines.append(f"Worktree: {task['worktree']}")
    lines.extend(check_lines(task))
    lines.extend(task.get("controls", []))
    if task.get("recovery"):
        lines.append(f"Unresolved actions: {task['recovery']}")
        lines.append(next_step(task, "/delegate resume"))
    for request in task.get("approvals", []):
        lines.append(f"Approval {request['id']} · attempt {request['attempt']} · {request['state']}\n{request['summary']}")
        if request["state"] == "pending":
            lines.append(f"/delegate approve {task['id']} {request['attempt']} {request['id']} yes|no")
    lines.append(task["changes"])
    if task["state"] == "completed" and task.get("accepted") != "yes" and task.get("verification") != "stale":
        lines.append(f"{next_step(task)} Then /delegate accept {task['id']} {task['run']}.")
    elif task.get("checks") and task["state"] in ("failed", "blocked", "completed") and task.get("verification") != "passed":
        lines.append(f"After fixing it yourself: /delegate check {task['id']} {task['run']}")
    return "\n".join(lines)
