"""Completion is verified: the worker's report, the check and the owner's acceptance are three separate facts."""

import sys
import threading

import pytest

from conftest import link
from mishmish import tasks, work_view
from mishmish.work_service import WorkRefused, WorkRequest, WorkService, read_command

from test_delegation import Helper, _committed_project, world  # noqa: F401

# Passes only when the worktree's tracked.txt says "good".
CHECK = (f'"{sys.executable}" -c "import pathlib, sys; text = pathlib.Path(\'tracked.txt\').read_text().strip(); '
         'print(text); sys.exit(0 if text == \'good\' else 1)"')


class Writes(Helper):
    def __init__(self, *contents):
        super().__init__()
        self.contents, self.prompts = list(contents), []

    def run_turn(self, prompt, state, channel, emit):
        self.prompts.append(prompt)
        (self.cwd / "tracked.txt").write_text(self.contents.pop(0) + "\n", encoding="utf-8")
        return "I finished it and everything works."


@pytest.fixture
def repo(world, ws):  # noqa: F811
    _committed_project(ws)
    return ws


def request(ws, operation, **fields):
    return WorkRequest(operation, ws.root, "cli", "cli", True, **fields)


def start(ws, worker, checks=(CHECK,)):
    service = WorkService(ws)
    job = service.accept(request(ws, "start", goal="Make it good", program="codex", checks=checks))
    reply = service.dispatch(job, helper_factory=lambda *_: worker)
    return service, job.task_id, reply


def act(service, ws, operation, task_id):
    attempt = work_view.details(service.store, task_id)["run"]
    return service.handle(request(ws, operation, task_id=task_id, attempt=attempt), lock=threading.Lock(),
                          tracked=None, once=None).text()


def test_a_successful_reply_with_a_failing_check_does_not_complete_the_task(repo):
    service, task_id, reply = start(repo, Writes("bad"))
    found = work_view.details(service.store, task_id)

    assert found["state"] == "failed" and found["verification"] == "failed"
    assert found["report"] == "I finished it and everything works."  # kept, apart from what the check found
    assert found["checks"][0]["outcome"] == "failed" and "bad" in found["checks"][0]["evidence"]
    assert "Check failed" in reply
    with pytest.raises(tasks.TaskError, match="not completed"):
        act(service, repo, "accept", task_id)


def test_the_next_attempt_is_told_what_failed_and_can_finish_the_same_task(repo):
    worker = Writes("bad", "good")
    service, task_id, _ = start(repo, worker)

    service.submit(request(repo, "resume", task_id=task_id, program="claude_code"), helper_factory=lambda *_: worker)
    found = work_view.details(service.store, task_id)

    assert found["state"] == "completed" and found["verification"] == "passed"
    assert "Check failed" in worker.prompts[1] and "bad" in worker.prompts[1]
    proof = found["checks"][0]
    assert proof["revision"] and proof["at"] and proof["outcome"] == "passed"
    assert "Check passed" in work_view.status(service.store, task_id)


def test_changing_a_verified_file_makes_the_evidence_stale_until_checked_again(repo):
    service, task_id, _ = start(repo, Writes("good"))
    act(service, repo, "accept", task_id)
    assert work_view.details(service.store, task_id)["accepted"] == "yes"

    (service.store.worktree(task_id) / "tracked.txt").write_text("broken\n", encoding="utf-8")
    found = work_view.details(service.store, task_id)
    assert found["verification"] == "stale" and found["accepted"] == "earlier version"
    with pytest.raises(tasks.TaskError, match="changed since"):
        act(service, repo, "accept", task_id)

    act(service, repo, "check", task_id)
    assert work_view.details(service.store, task_id)["state"] == "failed"
    (service.store.worktree(task_id) / "tracked.txt").write_text("good\n", encoding="utf-8")
    act(service, repo, "check", task_id)
    found = work_view.details(service.store, task_id)
    assert found["state"] == "completed" and found["verification"] == "passed"
    assert found["report"] == "I finished it and everything works."


def test_without_a_check_the_owner_reviews_it_by_hand(repo):
    service, task_id, _ = start(repo, Writes("anything"), checks=())
    found = work_view.details(service.store, task_id)

    assert (found["state"], found["verification"], found["accepted"]) == ("completed", "manual", "no")
    act(service, repo, "accept", task_id)
    assert work_view.details(service.store, task_id)["accepted"] == "yes"
    assert (repo.project_root / "tracked.txt").read_text(encoding="utf-8") == "original\n"  # nothing is merged for you


def test_a_check_the_project_forbids_does_not_run_and_nothing_completes(repo, monkeypatch):
    from mishmish import permissions

    real = permissions.review
    monkeypatch.setattr(permissions, "review", lambda ws, channel, name, args: "deny" if name == "bash" else real(ws, channel, name, args))
    service, task_id, _ = start(repo, Writes("good"))
    found = work_view.details(service.store, task_id)

    assert found["state"] == "blocked" and found["verification"] == "not run"
    assert found["checks"][0]["outcome"] == "not run"


def test_the_check_does_not_see_provider_keys(repo, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-" + "b" * 30)
    shows = f'"{sys.executable}" -c "import os; print(os.environ.get(\'ANTHROPIC_API_KEY\', \'no key\'))"'
    service, task_id, _ = start(repo, Writes("good"), checks=(shows,))

    assert "no key" in work_view.details(service.store, task_id)["checks"][0]["evidence"]


def test_done_when_is_read_from_the_command_and_refused_where_nothing_is_tracked(repo):
    parsed = read_command(request(repo, "start"), "codex", "add a --check flag --done-when pytest -q --done-when ruff check")
    assert parsed.goal == "add a --check flag" and parsed.checks == ("pytest -q", "ruff check")

    for operation, action, text in (("once", "once", "codex x --done-when true"), ("review", "review", "codex x --done-when true")):
        with pytest.raises(WorkRefused, match="tracked"):
            read_command(request(repo, operation), action, text)


def test_the_chat_commands_attach_check_and_accept(repo, world):  # noqa: F811
    agent, _, helper, _ = world

    def write(prompt, state, channel, emit):
        (helper.cwd / "tracked.txt").write_text("bad\n", encoding="utf-8")
        return "All good."

    helper.run_turn = write
    assert "Check failed" in agent.delegate_command("codex", f"Make it good --done-when {CHECK}")
    task_id = WorkService(repo).store.summaries()[0]["id"]
    store = WorkService(repo).store

    (store.worktree(task_id) / "tracked.txt").write_text("good\n", encoding="utf-8")
    assert "Verification: passed" in agent.delegate_command("check", f"{task_id} 1")
    assert "Accepted by you" in agent.delegate_command("accept", f"{task_id} 1")
    assert "out of date" in agent.delegate_command("check", f"{task_id} 7")


def test_a_running_check_can_be_stopped(repo):
    import time

    from mishmish import verify

    began = time.time()
    seen = []
    service, task_id, _ = start(repo, Writes("good"), checks=())
    outcome, evidence = verify.run(repo, f'"{sys.executable}" -c "import time; time.sleep(30)"', repo.project_root, "cli",
                                   stop_check=lambda: time.time() > began + 0.3, on_spawn=seen.append)

    assert outcome == "not run" and "Stopped" in evidence and seen and time.time() - began < 10


def test_a_group_cannot_attach_a_check_or_accept(repo):
    with pytest.raises(WorkRefused, match="private"):
        read_command(WorkRequest("start", repo.root, "telegram", "telegram-1", False), "codex", "x --done-when true")
    for operation in ("accept", "check"):
        with pytest.raises(WorkRefused):
            WorkService(repo).decide(WorkRequest(operation, repo.root, "telegram", "telegram-1", False,
                                                 task_id="0" * 12, attempt=1, person="9"))


def test_a_check_that_breaks_never_counts_as_a_pass(repo, monkeypatch):
    from mishmish import verify

    def breaks(*args, **kwargs):
        raise RuntimeError("the checker broke")

    monkeypatch.setattr(verify, "run", breaks)
    with pytest.raises(RuntimeError):
        start(repo, Writes("good"))

    assert WorkService(repo).store.summaries()[0]["state"] == "interrupted"


def test_the_owner_can_check_again_from_a_linked_private_chat(repo, world):  # noqa: F811
    agent, _, helper, _ = world
    link(repo)

    def write(prompt, state, channel, emit):
        (helper.cwd / "tracked.txt").write_text("good\n", encoding="utf-8")
        return "Done."

    helper.run_turn = write
    asking = {"private": True, "person": 7}
    said = agent.delegate_command("codex", f"Make it good --done-when {CHECK}", "telegram-7", "telegram", **asking)
    assert "Verification: passed" in said
    task_id = WorkService(repo).store.summaries()[0]["id"]
    assert "Verification: passed" in agent.delegate_command("check", f"{task_id} 1", "telegram-7", "telegram", **asking)


def test_after_a_quota_handoff_the_same_task_finishes_with_proof(repo):
    from mishmish.failures import BrainFailure

    class RunsOut(Helper):
        def run_turn(self, prompt, state, channel, emit):
            raise BrainFailure("limit", "out of quota")

    service, task_id, _ = start(repo, RunsOut())
    before = work_view.details(service.store, task_id)
    assert (before["state"], before["checks"]) == ("waiting for quota", [])  # nothing is checked until a worker returns

    service.submit(request(repo, "resume", task_id=task_id, program="claude_code"), helper_factory=lambda *_: Writes("good"))
    found = work_view.details(service.store, task_id)

    assert (found["state"], found["program"], found["verification"]) == ("completed", "claude_code", "passed")
    assert [task["id"] for task in service.store.summaries()] == [task_id]


@pytest.mark.parametrize("marker", ["MISHMISH_TURN", "MISHMISH_HELPER"])
def test_a_brain_cannot_attach_a_check_or_make_the_owners_decision(repo, monkeypatch, marker):
    service, task_id, _ = start(repo, Writes("good"))
    monkeypatch.setenv(marker, "1")

    for operation in ("accept", "check"):
        with pytest.raises(WorkRefused):
            act(service, repo, operation, task_id)
    with pytest.raises(WorkRefused):
        service.accept(request(repo, "start", goal="x", program="codex", checks=("true",)))
    assert work_view.details(service.store, task_id)["accepted"] == "no"


def test_a_check_being_run_again_can_be_stopped_after_an_earlier_stop(repo):
    service, task_id, _ = start(repo, Writes("good"))
    said = []
    for _ in range(2):
        task, run = service.store.reclaim(task_id, 1)
        said.append(service.store.control("stop", task_id, 1, "", None, lambda: None))
        assert service.store.stop_requested(task_id, 1)
        service.store.finish(1, "stopped", run["report"])
    assert all("stop requested" in reply for reply in said)


def test_a_check_that_rewrites_the_files_does_not_vouch_for_them(repo):
    rewrites = (f'"{sys.executable}" -c "import pathlib, uuid; '
                'pathlib.Path(\'tracked.txt\').write_text(uuid.uuid4().hex)"')
    service, task_id, _ = start(repo, Writes("good"), checks=(CHECK, rewrites))
    found = work_view.details(service.store, task_id)

    assert found["state"] == "failed"
    assert "changed the files" in found["checks"][1]["evidence"]


def test_new_files_a_check_leaves_behind_get_a_second_round_instead_of_failing(repo):
    leaves = f'"{sys.executable}" -c "import pathlib; pathlib.Path(\'cache.tmp\').write_text(\'same\')"'
    service, task_id, _ = start(repo, Writes("good"), checks=(CHECK, leaves))
    found = work_view.details(service.store, task_id)

    assert (found["state"], found["verification"]) == ("completed", "passed")


def test_an_account_unlinked_during_a_check_is_not_shown_the_result(repo, world, monkeypatch):  # noqa: F811
    from mishmish import owner, policy, verify

    agent, _, helper, _ = world
    link(repo)

    def write(prompt, state, channel, emit):
        (helper.cwd / "tracked.txt").write_text("good\n", encoding="utf-8")
        return "SECRET REPORT"

    helper.run_turn = write
    asking = {"private": True, "person": 7}
    agent.delegate_command("codex", f"Make it good --done-when {CHECK}", "telegram-7", "telegram", **asking)
    task_id = WorkService(repo).store.summaries()[0]["id"]
    real = verify.run

    def unlinks(*args, **kwargs):
        result = real(*args, **kwargs)
        owner.unlink(repo, "telegram", 7)
        return result

    monkeypatch.setattr(verify, "run", unlinks)
    said = agent.delegate_command("check", f"{task_id} 1", "telegram-7", "telegram", **asking)

    assert "SECRET REPORT" not in said


@pytest.mark.parametrize("marker", ["MISHMISH_TURN", "MISHMISH_HELPER"])
def test_a_brain_cannot_answer_steer_or_clear_a_review_as_the_owner(repo, monkeypatch, marker):
    service, task_id, _ = start(repo, Writes("good"))
    monkeypatch.setenv(marker, "1")

    for operation, fields in (("approve", {"approval_id": "a" * 10, "goal": "yes"}), ("steer", {"goal": "do this instead"})):
        with pytest.raises(WorkRefused):
            service.control(request(repo, operation, task_id=task_id, attempt=1, **fields))
    with pytest.raises(WorkRefused):
        service.accept(request(repo, "resume", task_id=task_id, attempt=1, program="codex"))
    if marker == "MISHMISH_TURN":  # stopping only takes away, so it stays open (a helper never could)
        assert service.control(request(repo, "stop", task_id=task_id, attempt=1))
