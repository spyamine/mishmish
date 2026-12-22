"""One work model, checked transitions, scheduled origin, notices, uncertain actions and exact acceptance."""

import json
import sqlite3
from contextlib import closing

import pytest

from conftest import link
from mishmish.failures import BrainFailure
from mishmish import legume, notices, policy, safety, tasks, tools, verify, work_schema, work_view
from mishmish.deferred import Deferred
from mishmish.work_service import WorkRefused, WorkRequest, WorkService

from test_brain_survival import FakeBackend
from test_delegation import Helper, _committed_project, world  # noqa: F401
from test_verification import CHECK, Writes, act, repo, request, start  # noqa: F401


def test_the_old_queue_table_becomes_tasks_in_order_and_nothing_starts(ws):
    store = tasks.Tasks(ws)
    store.root.mkdir(parents=True)
    with closing(sqlite3.connect(store.path)) as db, db:
        for statement in (*work_schema.BASE_TABLES,
                          *(f"ALTER TABLE {table} ADD COLUMN {name} {kind}"
                            for table, columns in work_schema.ADDED.items() for name, kind in columns),
                          *work_schema.WORK_TABLES, *work_schema.CHECKPOINT_TABLES, *work_schema.VERIFY_STATEMENTS):
            db.execute(statement)
        for identity, extra, retired in (("b" * 32, {}, 0), ("a" * 32, {"interrupted": True}, 0), ("c" * 32, {}, 1)):
            db.execute("INSERT INTO deferred (id, payload, retired) VALUES (?, ?, ?)",
                       (identity, json.dumps({"queue_id": identity, "request": identity[0], **extra}), retired))
        db.execute("PRAGMA user_version = 4")

    assert [item["request"] for item in Deferred(ws).list()] == ["b", "a"]
    with store._db() as db:
        states = dict(db.execute("SELECT id, state FROM tasks").fetchall())
        assert db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'deferred'").fetchone()
    assert states == {"b" * 32: "queued", "a" * 32: "interrupted", "c" * 32: "stopped"}
    assert store.summaries() == []  # saved requests stay in the queue's own views
    assert (store.root / "tasks.sqlite3.v4.bak").is_file()


def test_a_saved_request_goes_through_the_shared_lifecycle(ws):
    legume.add_to_queue(ws, "do it", "terminal", "terminal")
    first = legume.claim(ws, legume.queued(ws))
    legume.release(ws, first)
    second = legume.claim(ws, legume.queued(ws))
    assert second[0]["attempt"] > first[0]["attempt"]
    legume.settle(ws, second)

    store = tasks.Tasks(ws)
    assert [e["state"] for e in store.events(second[0]["queue_id"])] == [
        "queued", "running", "queued", "running", "verifying", "completed"]
    assert legume.queued(ws) == []


def test_invalid_transitions_and_stale_attempts_change_nothing(ws):
    store = tasks.Tasks(ws)
    task, _ = store.create("Read", strategy="review")
    with pytest.raises(tasks.TaskError, match="cannot go"), store._db() as db:
        store._transition(db, task, None, "completed", "")
    old, _, _ = store.claim(task, "codex", "default", None, "strict")
    store.finish(old, "failed", "no")
    new, _, _ = store.claim(task, "codex", "default", None, "strict")
    for late in (lambda: store.record_checks(task, old, []), lambda: store.verifying(task, old)):
        with pytest.raises(tasks.TaskError):
            late()
    with pytest.raises(tasks.TaskError, match="out of date"), store._db() as db:
        store._transition(db, task, old, "failed", "")
    store.finish(old, "completed", "late")
    assert work_view.details(store, task)["state"] == "running" and work_view.details(store, task)["run"] == new


def test_scheduled_work_needs_no_conversation_and_gets_no_owner_decisions(repo, world, monkeypatch):  # noqa: F811
    from mishmish import tools

    seen = []

    class Looks(Helper):
        def run_turn(self, prompt, state, channel, emit):
            seen.append(tools.RUNTIME.execution)
            return "Read it."

    service = WorkService(repo)
    asked = WorkRequest.scheduled(repo.root, "review", goal="Look", program="codex", delivery="slot-0001")
    reply = service.submit(asked, helper_factory=lambda *_: Looks()).reply
    assert "completed" in reply
    assert (seen[0].channel, seen[0].conversation, seen[0].owner, seen[0].ceiling) == ("scheduled", "", "local", "strict")
    assert "completed" in service.submit(asked, helper_factory=lambda *_: Looks()).reply and len(seen) == 1

    with pytest.raises(WorkRefused):
        service.control(WorkRequest.scheduled(repo.root, "approve", task_id="a" * 12, attempt=1))
    monkeypatch.setenv("MISHMISH_TURN", "1")
    with pytest.raises(WorkRefused):
        service.accept(asked)


def test_scheduled_work_is_never_looser_than_unattended_work(ws):
    ws.save_config({"safety": {"mode": "free"}})
    assert policy.attempt_mode(ws, "scheduled") == "careful"


def test_a_notice_reaches_only_linked_accounts_once(ws, monkeypatch):
    link(ws)
    ws.save_config({"telegram": {"enabled": True, "allowed_user_ids": [7, 8]}})
    ws.save_credentials(telegram_bot_token="token")
    sent = []
    monkeypatch.setitem(notices.SENDERS, "telegram", lambda token, person, text: sent.append(person))
    tasks.Tasks(ws).create("Read", strategy="review")

    notices.deliver(ws, "abc", "hello")
    notices.deliver(ws, "abc", "hello")
    assert sent == ["7"]  # 8 may chat, and isn't the owner
    notices.deliver(ws, "def", "hello", kind="approval")  # no such request is waiting
    ws.save_config({"owner": {"accounts": {"telegram": {"7": "someone else"}}}})
    notices.deliver(ws, "ghi", "hello")
    assert sent == ["7"]


def test_a_pending_approval_is_announced_with_the_answer_command(ws, monkeypatch):
    link(ws)
    ws.save_config({"telegram": {"enabled": True}})
    ws.save_credentials(telegram_bot_token="token")
    sent = []
    monkeypatch.setitem(notices.SENDERS, "telegram", lambda token, person, text: sent.append(text))
    store = tasks.Tasks(ws)
    task, _ = store.create("Read", strategy="review")
    number, _, _ = store.claim(task, "codex", "default", None, "strict")
    with store._db() as db:
        db.execute("""INSERT INTO work_approvals (id, project, task, attempt, action, scope, summary, expires, state)
                      VALUES ('aaaaaaaaaa', '', ?, ?, '', '', 'Write draft.txt', 9999999999, 'pending')""", (task, number))
    notices.approval_requested(ws, task, number, "aaaaaaaaaa").join(5)
    assert f"/delegate approve {task} {number} aaaaaaaaaa yes|no" in sent[0] and "Write draft.txt" in sent[0]
    store.finish(number, "failed", "over")
    assert notices.approval_requested(ws, task, number, "aaaaaaaaaa") is None


def test_a_successful_reply_does_not_settle_an_unobserved_action(repo):  # noqa: F811
    class Shells(Writes):
        def run_turn(self, prompt, state, channel, emit):
            emit("tool_call", {"name": "shell", "opaque": True})
            return super().run_turn(prompt, state, channel, emit)

    service, task_id, _ = start(repo, Shells("bad"))
    found = work_view.details(service.store, task_id)
    assert found["state"] == "failed" and "opaque provider action" in found["recovery"]
    with pytest.raises(WorkRefused, match="reviewed"):
        service.accept(request(repo, "resume", task_id=task_id, program="codex"))
    assert service.accept(request(repo, "resume", task_id=task_id, attempt=found["run"], program="codex"))


def test_acceptance_is_refused_when_the_files_left_the_checked_revision(repo):  # noqa: F811
    service, task_id, _ = start(repo, Writes("good"))
    number = work_view.details(service.store, task_id)["run"]
    (service.store.worktree(task_id) / "extra.txt").write_text("later", encoding="utf-8")
    with pytest.raises(tasks.TaskError, match="changed since the check"):
        verify.accept(service.store, task_id, number)
    assert work_view.details(service.store, task_id)["accepted"] == "no"


def test_each_saved_request_is_its_own_attempt_and_turn(world, ws):
    agent, main, _, _ = world
    legume.add_to_queue(ws, "first-job", "terminal", "terminal")
    legume.add_to_queue(ws, "second-job", "terminal", "terminal")
    ids = [item["queue_id"] for item in legume.queued(ws)]
    seen = []

    def turn(prompt, state, channel, emit):
        seen.append((tools.RUNTIME.task, tools.RUNTIME.attempt, "first-job" in prompt.rsplit("\n", 1)[-1]))
        return "done"

    main.run_turn = turn
    legume.finish_queue(agent, lambda text: None)
    assert seen == [(ids[0], "1", True), (ids[1], "2", False)]
    assert legume.queued(ws) == []


def test_an_exception_never_makes_a_saved_request_retry_itself(world, ws, monkeypatch):
    agent, _, _, _ = world
    legume.add_to_queue(ws, "first-job", "terminal", "terminal")
    legume.add_to_queue(ws, "second-job", "terminal", "terminal")

    def boom(*args, **kwargs):
        raise RuntimeError("lost the connection")

    monkeypatch.setattr(agent, "run", boom)
    legume.finish_queue(agent, lambda text: None)
    first, second = legume.queued(ws)
    assert first["interrupted"] and legume.held(ws, first)
    assert not second.get("interrupted") and not second.get("attempt")  # never started


def test_one_reply_in_a_turn_completes_only_one_saved_request(world, ws):
    agent, _, _, _ = world
    legume.add_to_queue(ws, "first-job", "terminal", "terminal")
    legume.add_to_queue(ws, "second-job", "terminal", "terminal")
    asked = []
    agent.run("hi", approver=lambda r: asked.append(r.detail) or safety.ALLOW)
    assert "first-job" in asked[0] and "second-job" not in asked[0]
    assert [item["request"] for item in legume.queued(ws)] == ["second-job"]


def test_checks_without_a_fingerprint_do_not_verify_completion(repo, monkeypatch):
    with monkeypatch.context() as patched:  # undo() would also take away the isolated computer
        patched.setattr(verify, "fingerprint", lambda store, task: None)
        service, task_id, reply = start(repo, Writes("good"))
        found = work_view.details(service.store, task_id)
        assert found["state"] == "blocked" and "/delegate check" in found["reason"]
    act(service, repo, "check", task_id)
    assert work_view.details(service.store, task_id)["state"] == "completed"


def test_a_brain_that_takes_over_gets_the_same_saved_request(world, ws, monkeypatch):
    agent = world[0]
    legume.add_to_queue(ws, "first-job", "terminal", "terminal")
    legume.add_to_queue(ws, "second-job", "terminal", "terminal")
    prompts = []

    def turn(self, prompt, *args):
        prompts.append(prompt)
        if len(prompts) == 1:
            raise BrainFailure("limit", "out of usage")
        return "done"

    monkeypatch.setattr(FakeBackend, "run_turn", turn)
    agent.run("hi", approver=lambda r: safety.ALLOW)
    assert len(prompts) > 1 and all("first-job" in said and "second-job" not in said for said in prompts[:2])
    assert [item["request"] for item in legume.queued(ws)] == ["second-job"]


def test_an_unresolved_action_never_completes_a_saved_request(world, ws):
    agent, main, _, _ = world
    legume.add_to_queue(ws, "first-job", "terminal", "terminal")

    def acts_then_runs_out(prompt, state, channel, emit):
        emit("tool_call", {"name": "bash", "input": {"command": "deploy"}})
        raise BrainFailure("limit", "out of usage")

    main.run_turn = acts_then_runs_out
    told = []
    legume.finish_queue(agent, told.append)
    assert agent.last_turns["terminal"]["failed"]  # it returned normally
    [item] = legume.queued(ws)
    assert item["interrupted"] and legume.held(ws, item) and "Finished" not in "".join(told)
