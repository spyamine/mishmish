"""Check what a tracked worker left behind.

A worker saying it finished is a report, not proof. A check is a command the owner attached when they asked for the work.
It runs in the task's checkout, and its result is tied to a fingerprint of the files it ran against, so a later edit makes
it stale. The check runs the worker's code with your computer's rights, which is why only the owner can attach one.
"""

from __future__ import annotations

import hashlib
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable

from . import handoff, policy, tasks, work_journal
from .workspace import CREDENTIAL_ENV, Workspace

PASSED, FAILED, NOT_RUN = "passed", "failed", "not run"
MIN_TIMEOUT = 600  # test suites take longer than the commands a chat runs
EVIDENCE_CHARS = 1500


def fingerprint(store: tasks.Tasks, task) -> str | None:
    """What the task's checkout holds now: its base, every change to tracked files and every new file that isn't ignored.
    None when it can't be read, which never matches a saved result."""
    if not task["base"]:
        return ""  # a read-only review has no checkout of its own
    folder = store.worktree(task["id"])
    if not (folder / ".git").is_file():
        return None
    try:
        digest = hashlib.sha256(task["base"].encode())
        digest.update(tasks._git(folder, "diff", "--binary", "--no-ext-diff", "--no-textconv", task["base"], "--").encode())
        for name in sorted(tasks._git(folder, "ls-files", "--others", "--exclude-standard", "-z").split("\0")):
            if not name:
                continue
            path = folder / name
            receipt = f"link {os.readlink(path)}" if path.is_symlink() else work_journal.file_receipt(path)
            digest.update(f"\0{name}\0{receipt}".encode("utf-8", "surrogateescape"))
    except (tasks.TaskError, OSError, ValueError):
        return None
    return digest.hexdigest()


def run(ws: Workspace, command: str, folder: Path, channel: str, stop_check: Callable[[], bool] = lambda: False,
        on_spawn: Callable[[int], None] | None = None) -> tuple[str, str]:
    """(outcome, evidence) for one check. Asking for it was the yes; what you forbid in /permissions still is."""
    decision = policy.tool(ws, "bash", {"command": command}, channel)
    if decision.effect == policy.DENY:
        return NOT_RUN, decision.reason
    secret = set(CREDENTIAL_ENV.values())
    env = {key: value for key, value in os.environ.items() if key not in secret}
    timeout = max(MIN_TIMEOUT, int(ws.config["shell"]["timeout"]))
    protected = ws.protected_settings()
    try:
        # A file, not a pipe: something the check leaves running can't hold us here.
        with tempfile.TemporaryFile() as output:
            proc = subprocess.Popen(command, shell=True, cwd=folder, stdout=output, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, env={**env, "MISHMISH_TURN": "1"},
                                    start_new_session=(os.name == "posix"))
            ended = ""
            try:
                if on_spawn:
                    on_spawn(proc.pid)
                deadline = time.time() + timeout
                while proc.poll() is None and not ended:
                    if stop_check():
                        ended = "Stopped before the check finished."
                    elif time.time() > deadline:
                        ended = f"The check didn't finish within {timeout}s."
                    else:
                        time.sleep(0.05)
            finally:
                _kill(proc)
            output.seek(max(0, output.seek(0, os.SEEK_END) - 4 * EVIDENCE_CHARS))
            tail = output.read().decode("utf-8", "replace")
    except OSError as error:
        return NOT_RUN, f"The check couldn't start: {error}"
    finally:
        undone = ws.restore_protected_settings(protected)
    evidence = handoff.redacted(ws, tail.strip(), 4 * EVIDENCE_CHARS)[-EVIDENCE_CHARS:]
    if undone:
        return FAILED, f"The check tried to change protected settings ({', '.join(undone)}), which were put back.\n{evidence}"
    if ended:
        return (NOT_RUN if stop_check() else FAILED), f"{ended}\n{evidence}"
    return (PASSED if proc.returncode == 0 else FAILED), f"{evidence}\n[exit code {proc.returncode}]".lstrip()


def _kill(proc: subprocess.Popen) -> None:
    """The check and whatever it started."""
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        elif proc.poll() is None:
            proc.kill()
    except (ProcessLookupError, PermissionError):
        pass
    proc.wait()


def check_task(store: tasks.Tasks, task, number: int, folder: Path, channel: str,
               stop_check: Callable[[], bool] = lambda: False) -> tuple[str, str]:
    """Run the task's checks and record each one. Returns the state the task earned and why."""
    commands = store.requirements(task)
    if not commands:
        return "completed", ""
    store.verifying(task["id"], number)
    # Every result must be about the same files. A round that changed them (a first run can leave new files behind) is
    # run once more; a check still rewriting them then can't vouch for anything.
    for last_round in (False, True):
        results, changers = [], set()
        revision = fingerprint(store, task)
        for command in commands:
            outcome, evidence = run(store.ws, command, folder, channel, stop_check,
                                    lambda pid: store.child_started(number, pid))
            after = fingerprint(store, task)
            if after != revision:
                changers.add(len(results))
                revision = after
            results.append((command, outcome, evidence))
        if not changers or stop_check() or any(outcome != PASSED for _, outcome, _ in results):
            break
    if last_round and changers:
        results = [(command, FAILED, f"This check changed the files it was checking.\n{evidence}") if index in changers
                   else (command, outcome, evidence) for index, (command, outcome, evidence) in enumerate(results)]
    # After a round that changed files, an earlier pass is about older ones: it is recorded without a revision, so it's stale.
    final = max(changers, default=0)
    store.record_checks(task["id"], number, [(command, outcome, evidence, (revision or "") if index >= final else "")
                                             for index, (command, outcome, evidence) in enumerate(results)])
    if stop_check():
        return "stopped", "Stopped while checking the work."
    for wanted, state, label in ((FAILED, "failed", "Check failed"), (NOT_RUN, "blocked", "Check not run")):
        for command, outcome, _ in results:
            if outcome == wanted:
                return state, f"{label}: {command}"
    if revision is None:  # nothing says which files passed, so nothing is verified
        return "blocked", (f"Unverified: the checks passed, but the task's files couldn't be read to record which ones. "
                           f"Repair the worktree, then run /delegate check {task['id']} {number}")
    return "completed", ""


def standing(store: tasks.Tasks, task, run, checks: list[dict]) -> tuple[str, str]:
    """(verification, accepted) as they are now, not as they were when recorded."""
    now = fingerprint(store, task)
    wanted = store.requirements(task)
    if not wanted:
        verification = "manual"
    elif run is None or len(checks) < len(wanted):
        verification = NOT_RUN
    elif any(check["outcome"] == FAILED for check in checks):
        verification = FAILED
    elif any(check["outcome"] == NOT_RUN for check in checks):
        verification = NOT_RUN
    else:
        verification = PASSED if now is not None and all(check["revision"] == now for check in checks) else "stale"
    accepted = task["accepted_revision"]
    return verification, "no" if accepted is None else "yes" if accepted == now else "earlier version"


def accept(store: tasks.Tasks, task_id: str, number: int) -> None:
    """Bind the owner's yes to exactly what the checks saw. With no check, to what is there now."""
    with store._db() as db:
        db.execute("BEGIN IMMEDIATE")
        run = store._latest(db, task_id)
        if run is None or run["number"] != number:
            raise tasks.TaskError("That attempt is out of date. Open the current task status.")
        task = store._get(db, task_id)
        if task["state"] != "completed":
            raise tasks.TaskError(f"Task {task_id} is not completed, so there is nothing to accept.")
        revision = fingerprint(store, task)
        if revision is None:
            raise tasks.TaskError("The task's files couldn't be read, so nothing was accepted.")
        wanted, checks = store.requirements(task), store._checks(db, task_id, number)
        if wanted and (len(checks) < len(wanted) or any(
                check["outcome"] != PASSED or check["revision"] != revision for check in checks)):
            raise tasks.TaskError(f"It changed since the check. See /delegate status {task_id}.")
        db.execute("UPDATE tasks SET accepted_revision = ?, accepted_at = ? WHERE id = ?", (revision, time.time(), task_id))
        store._event(db, task_id, number, "accepted", "The owner accepted the result.")
