"""Durable work checks using fake providers and temporary project stores."""

import json
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from conftest import link
from mishmish import legume, registry, tasks, work_journal, work_view
from mishmish.deferred import Deferred
from mishmish.work_service import WorkRefused, WorkRequest, WorkService

from test_delegation import Helper, _committed_project, world  # noqa: F401


@pytest.mark.parametrize("phase", ["before", "during", "after", "drift"])
def test_file_handoff_reconciles_receipts(world, ws, monkeypatch, phase):
    from mishmish import safety, tools
    from mishmish.failures import BrainFailure

    _committed_project(ws)
    monkeypatch.setattr(safety, "check", lambda *a: None)  # approval races have their own tests below
    service = WorkService(ws)
    goal = "Append the marker to tracked.txt"
    secret = "sk-" + "a" * 30
    args = {"path": "tracked.txt", "content": secret + "\n", "append": True}
    box = tools.ToolBox(ws)
    seen = []
    received = work_journal.Journal.received

    def lose_file_receipt(journal, action, receipt="confirmed"):
        if phase == "during" and receipt not in ("confirmed", "missing"):
            raise OSError("process stopped before recording the receipt")
        received(journal, action, receipt)

    monkeypatch.setattr(work_journal.Journal, "received", lose_file_receipt)

    class Worker(Helper):
        def run_turn(self, prompt, state, channel, emit):
            seen.append((prompt, state.copy()))
            if len(seen) == 1:
                if phase != "before":
                    result = box.run("write_file", args)
                    assert result.is_error == (phase == "during")
                emit("session", {"id": "codex-thread"})
                raise BrainFailure("limit", "quota " + secret)
            assert not box.run("write_file", args).is_error
            return "Finished the edit."

    job = service.accept(WorkRequest("start", ws.root, "cli", "cli", True, goal=goal, program="codex"))
    reply = service.dispatch(job, helper_factory=lambda *_: Worker())
    if phase == "during":
        assert "paused" in reply
    folder = service.store.worktree(job.task_id)
    if phase == "drift":
        with (folder / "tracked.txt").open("a") as handle:
            handle.write("Owner edit\n")
    request = WorkRequest("resume", ws.root, "cli", "cli", True, task_id=job.task_id, program="claude_code")
    service = WorkService(ws)  # a different process reads the same durable rows
    if phase in ("during", "drift"):
        with pytest.raises(WorkRefused, match="Review the unresolved actions"):
            service.accept(request)
        attempt = work_view.details(service.store, job.task_id)["run"]
        with pytest.raises(WorkRefused, match="out of date"):
            service.accept(replace(request, attempt=attempt + 1))
        request = replace(request, attempt=attempt)
    assert "completed" in service.submit(request, helper_factory=lambda *_: Worker()).text()
    assert seen[-1][1] == {}  # a different provider never gets the old provider's thread
    assert secret not in seen[-1][0]
    assert (folder / "tracked.txt").read_text().count(secret) == 1
    with service.store._db() as db:
        assert secret not in repr(list(db.iterdump()))


def test_process_exit_before_provider_receipt_requires_review(world, ws):
    service = WorkService(ws)
    job = service.accept(WorkRequest("review", ws.root, "cli", "cli", True, goal="Read", program="codex"))
    script = """
import os
import sys
from pathlib import Path
from mishmish.work_journal import Journal
from mishmish.tasks import Tasks
from mishmish.workspace import Workspace

ws = Workspace(Path(sys.argv[1]))
task = sys.argv[2]
number, _, _ = Tasks(ws).claim(task, 'codex', 'default', None, 'strict')
Journal(ws, task, number).begin('provider run')
os._exit(9)
"""
    result = subprocess.run([sys.executable, "-c", script, str(ws.root), job.task_id], timeout=10)
    assert result.returncode == 9
    status = work_view.details(service.store, job.task_id)
    assert status["state"] == "interrupted" and status["recovery"] == "provider run"
    request = WorkRequest("resume", ws.root, "cli", "cli", True, task_id=job.task_id)
    with pytest.raises(WorkRefused, match="Review the unresolved actions"):
        service.accept(request)
    request = replace(request, attempt=status["run"])
    assert "completed" in service.submit(request, helper_factory=lambda *_: Helper()).text()


def test_review_without_agent_and_duplicate_delivery(world, ws):
    agent, _, helper, built = world
    service = WorkService(ws)
    request = WorkRequest("review", ws.root, "cli", "scheduled-review", True, goal="Review this folder",
                          program="claude_code", delivery="same-delivery")
    assert "completed" in service.submit(request, helper_factory=agent.helper_factory).text()
    assert "completed" in service.submit(request, helper_factory=agent.helper_factory).text()
    assert len(built) == 1 and helper.cwd == ws.project_root and helper.task_safety == "strict"
    [task] = service.store.summaries()
    assert [event["state"] for event in service.store.events(task["id"])] == [
        "queued", "running", "verifying", "completed"]


def test_concurrent_claims_start_one_attempt(world, ws):
    service = WorkService(ws)
    request = WorkRequest("review", ws.root, "cli", "scheduler", True, goal="Read", program="claude_code",
                          delivery="same-delivery")
    accepted = service.accept(request)
    barrier = threading.Barrier(2)

    def claim():
        barrier.wait(timeout=5)
        return tasks.Tasks(ws).claim(accepted.task_id, "claude_code", "default", None, "strict", request.key)

    with ThreadPoolExecutor(2) as pool:
        assert sum(number is not None for number, _, _ in pool.map(lambda _: claim(), range(2))) == 1


def test_stop_and_steer_from_another_process_then_resume(world, ws):
    link(ws)
    service = WorkService(ws)
    ready, stopped = threading.Event(), threading.Event()
    seen = []

    class Review(Helper):
        def run_turn(self, prompt, state, channel, emit):
            seen.append(prompt)
            if len(seen) == 1:
                ready.set()
                assert stopped.wait(8)
                assert self.stop_check()
            return "Done."

    def factory(_, __, stop_check):
        worker = Review()
        worker.stop_check = stop_check
        return worker

    job = service.accept(WorkRequest("review", ws.root, "terminal", "terminal", True, goal="Read", program="claude_code"))
    with ThreadPoolExecutor(1) as pool:
        run = pool.submit(service.dispatch, job, helper_factory=factory)
        try:
            assert ready.wait(5)
            number = work_view.details(service.store, job.task_id)["run"]
            command = """
import sys
from pathlib import Path
from mishmish.workspace import Workspace
from mishmish.work_service import WorkRequest, WorkService

ws = Workspace(Path(sys.argv[1]))
task, number = sys.argv[2:]
for operation, goal in (("steer", "Read the updated checklist"), ("stop", "")):
    request = WorkRequest(operation, ws.root, "telegram", "telegram-7", True, task_id=task, goal=goal,
                          person="7", delivery=operation, attempt=int(number))
    print(WorkService(ws).control(request).text())
"""
            controls = subprocess.check_output([sys.executable, "-c", command, str(ws.root), job.task_id, str(number)],
                                               text=True, timeout=6)
            assert "note saved" in controls and "stop requested" in controls
        finally:
            stopped.set()
        assert "stop confirmed" in run.result(timeout=8)
    resumed = WorkRequest("resume", ws.root, "cli", "cli", True, task_id=job.task_id)
    assert "completed" in service.submit(resumed, helper_factory=factory).text()
    assert "Read the updated checklist" in seen[-1]
    old = WorkRequest("stop", ws.root, "telegram", "telegram-7", True, task_id=job.task_id, person="7", attempt=number)
    assert "stop confirmed" in service.control(old).text()
    assert work_view.details(service.store, job.task_id)["state"] == "completed"


def test_import_keeps_identical_lines_separate_and_rolls_back(ws, monkeypatch):
    legacy = ws.root / "queue.jsonl"
    entry = json.dumps({"ts": 1.0, "request": "same request", "channel": "terminal"})
    legacy.write_text(f"{entry}\nmalformed\n{entry}\n", encoding="utf-8")
    deferred = Deferred(ws)
    original = deferred._import

    def fail(db):
        original(db)
        raise RuntimeError("power cut")

    with monkeypatch.context() as patch:
        patch.setattr(deferred, "_import", fail)
        with pytest.raises(RuntimeError, match="power cut"):
            deferred.list()
    left, right = legume.queued(ws)
    assert legume.request_id(left) != legume.request_id(right)
    assert legume.held(ws, left)
    assert len(legume.claim(ws, [left])) == 1
    assert [legume.request_id(item) for item in legume.queued(ws)] == [legume.request_id(right)]
    with deferred.store._db() as db:
        counts = db.execute("SELECT value FROM work_metadata WHERE key = 'legume-import'").fetchone()[0]
    assert json.loads(counts) == {"imported": 2, "unreadable": 1}
    assert legacy.read_text(encoding="utf-8") == f"{entry}\nmalformed\n{entry}\n"


@pytest.mark.parametrize("change", ["none", "revoke", "action", "expire", "restart"])
def test_only_one_approval_is_consumed_and_old_answers_are_stale(ws, monkeypatch, change):
    from mishmish import execution, safety

    link(ws)
    store = tasks.Tasks(ws)
    task, _ = store.create("Read-only fixture", strategy=execution.REVIEW)
    # Exercise the approval transaction separately from the provider's read-only tool list.
    number, _, _ = store.claim(task, "codex", "default", None, "strict")
    attempt = execution.ExecutionContext(registry.identity(ws), "local", "", "terminal", "owner", "terminal", task,
                                         str(number), execution.REVIEW, str(ws.project_root), "strict")
    ready, answered = threading.Event(), threading.Event()
    ids = []
    args = {"path": str(ws.project_root / "draft.txt"), "content": "first version"}

    def ask():
        from mishmish import policy
        from mishmish.work_approval import wait
        from mishmish.workspace import Workspace

        with execution.working_for(attempt):
            place = Workspace(ws.root)

            def decide(w):
                return policy.tool(w, "write_file", args, "terminal", min_mode="strict")

            decision = decide(place)
            question = safety.build_request(ws, "write_file", args, decision.reason)
            expires = time.time() + 8

            def wanted():
                return policy.grant(ws, "write_file", args, expires)

            question.grant = wanted()

            def announce(request):
                ids.append(request.id)
                ready.set()
                assert answered.wait(5)

            return wait(ws, question, decision, decide, wanted, announce)

    with ThreadPoolExecutor(3) as pool:
        waiting = pool.submit(ask)
        assert ready.wait(4)
        approval = ids[0]
        assert work_view.details(tasks.Tasks(ws), task)["approvals"][0]["state"] == "pending"

        def answer(delivery):
            if change == "none" and delivery == "a":
                command = """
import sys
from pathlib import Path
from mishmish.workspace import Workspace
from mishmish.work_service import WorkRequest, WorkService

ws = Workspace(Path(sys.argv[1]))
task, attempt, approval = sys.argv[2:]
print(WorkService(ws).control(WorkRequest("approve", ws.root, "telegram", "telegram-7", True,
    task_id=task, person="7", goal="yes", attempt=int(attempt), approval_id=approval, delivery="a")).text())
"""
                return subprocess.check_output([sys.executable, "-c", command, str(ws.root), task, str(number), approval],
                                               text=True, timeout=5).strip()
            request = WorkRequest("approve", ws.root, "telegram", "telegram-7", True, task_id=task, person="7",
                                  goal="yes", attempt=number, approval_id=approval, delivery=delivery)
            return WorkService(ws).control(request).text()

        try:
            replies = list(pool.map(answer, ["a", "b"]))
            assert sum(reply.endswith(f"approval {approval} approved.") for reply in replies) == 1
            if change == "revoke":
                from mishmish import owner

                owner.unlink(ws, "telegram", "7")
            if change == "action":
                args["content"] = "changed after approval"
            if change == "expire":
                with store._db() as db:
                    db.execute("UPDATE work_approvals SET expires = 0 WHERE id = ?", (approval,))
            if change == "restart":
                monkeypatch.setattr(tasks, "_alive", lambda _: False)
                assert work_view.details(store, task)["state"] == "interrupted"
        finally:
            answered.set()
        decision = waiting.result(timeout=4)
        found = work_view.details(store, task)["approvals"][0]
        if change != "none":
            assert decision
            assert found["state"] == ("expired" if change in ("expire", "restart") else "refused")
            return
        assert decision is None and found["state"] == "consumed"
    store.finish(number, "stopped", "Fixture stopped.")
    store.claim(task, "codex", "default", None, "strict")
    assert "attempt that is stopping or over" in answer("c")


def test_checked_mcp_file_action_waits_for_a_durable_answer(ws, monkeypatch):
    from mishmish import execution
    from mishmish.mcp_server import MCPServer
    from mishmish.workspace import Workspace
    from test_delegation import _committed_project

    _committed_project(ws)
    store = tasks.Tasks(ws)
    task_id, _ = store.create("make a draft")
    number, _, _ = store.claim(task_id, "claude_code", "default", None, "careful", origin="terminal")
    checkout = store.prepare(store.get(task_id)[0])
    context = execution.ExecutionContext(registry.identity(ws), "local", "", "terminal", "owner", "terminal",
                                         task_id, str(number), execution.WORKTREE, str(checkout), "careful")
    monkeypatch.setenv(execution.ENV, context.env()[execution.ENV])
    monkeypatch.setenv("MISHMISH_HELPER", execution.TRACKED_HELPER)

    def write():
        mcp = MCPServer(Workspace(ws.root), "terminal")
        return mcp.handle({"id": 1, "method": "tools/call",
                           "params": {"name": "write_file", "arguments": {"path": "draft.txt", "content": "draft"}}})

    with ThreadPoolExecutor(1) as pool:
        working = pool.submit(write)
        try:
            deadline = time.monotonic() + 5
            while not (pending := store.pending_approvals(task_id, number)) and time.monotonic() < deadline:
                if working.done():
                    pytest.fail(f"tool returned before waiting for approval: {working.result()}")
                time.sleep(0.02)
            assert pending and not (checkout / "draft.txt").exists()
            # The owner adapter runs with its own environment, outside the worker context.
            monkeypatch.delenv("MISHMISH_HELPER")
            monkeypatch.delenv(execution.ENV)
            response = WorkService(ws).control(WorkRequest("approve", ws.root, "dashboard", "dashboard", True,
                task_id=task_id, goal="yes", attempt=number, approval_id=pending[0]))
            assert response.text().endswith(f"approval {pending[0]} approved.")
            result = working.result(timeout=5)["result"]
            assert result["isError"] is False, result
        finally:
            store.finish(number, "stopped", "Fixture ended.")
    assert (checkout / "draft.txt").read_text() == "draft"
    assert not (ws.project_root / "draft.txt").exists()
