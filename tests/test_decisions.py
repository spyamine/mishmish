"""What waits for your answer in any project: listed in one place, answered in its own project, once."""

import json
import threading
import time

import pytest
from test_garden_page import Slow, post, two, until, app  # noqa: F401  (fixtures)
from test_project_isolation import approval, waiting

from mishmish import garden_view, registry, safety, tasks
from mishmish.dashboard import Approvals, Conflict
from mishmish.workspace import Workspace

ID = "a1b2c3d4e5"


def body(ws, task, attempt, key="0123456789abcdef0123456789abcdef", **more):
    return {"project": str(ws.root), "id": task, "attempt": attempt, "approval": ID, "goal": "yes", "delivery": key, **more}


def test_every_project_s_questions_are_listed_without_what_they_say(app, two):  # noqa: F811
    a, b = two
    task, attempt = waiting(b)
    app._agent = slow = Slow(a, asks=True)
    post(app, "/api/chat", text="MARKER-GOAL")
    until(lambda: app.approvals.pending())
    found = app.route("GET", "/api/garden", {}, {})["decisions"]
    by = {row["title"]: row for row in found}
    assert by["b"]["kind"] == "job" and by["b"]["where"] == f"work/{task}" and by["b"]["state"] == "waiting" and by["b"]["expires"] > time.time()
    assert by["a"]["kind"] == "chat" and by["a"]["where"] == "chat"
    assert "write one file" not in json.dumps(found) and "MARKER" not in json.dumps(found)
    app.approvals.answer(app.approvals.pending()[0]["id"], "deny")
    slow.release.set()


def test_a_plan_and_a_check_that_wait_for_your_yes_are_listed(two):  # noqa: F811
    store = tasks.Tasks(two[0])
    store.create("x", strategy="review")
    with store._db() as db:
        db.execute("INSERT INTO missions (id, owner, created_at) VALUES ('m1', 'x', ?)", (time.time(),))
        db.execute("INSERT INTO watches (id, definition, state, created_at) VALUES ('w1', 'MARKER', 'draft', 1)")
    found = garden_view.overview()["decisions"]
    assert {(row["kind"], row["where"]) for row in found} == {("mission", "work/mission-m1"), ("check", "work/check-w1")}
    assert "MARKER" not in json.dumps(found)


def test_a_question_whose_program_is_gone_says_so_and_can_t_be_answered(app, two):  # noqa: F811
    a = two[0]
    task, attempt = waiting(a)
    with tasks.Tasks(a)._db() as db:
        db.execute("UPDATE runs SET owner = 999999")
    row = garden_view.overview()["decisions"][0]
    assert row["state"] == "stopped" and "resume" in row["about"]
    assert "stopping or over" in post(app, "/api/work/approve", **body(a, task, attempt))["reply"]
    assert approval(a) != "approved"


def test_an_expired_question_is_not_listed_and_authorizes_nothing(app, two):  # noqa: F811
    task, attempt = waiting(two[0], seconds=-1)
    assert garden_view.overview()["decisions"] == []
    assert "expired" in post(app, "/api/work/approve", **body(two[0], task, attempt))["reply"]


def test_a_yes_sent_to_another_project_or_from_a_stale_tab_counts_nowhere(app, two):  # noqa: F811
    a, b = two
    task, attempt = waiting(b)
    with pytest.raises(Conflict):
        post(app, "/api/work/approve", **body(b, task, attempt))  # the page shows A
    with pytest.raises(tasks.TaskError):
        post(app, "/api/work/approve", **body(a, task, attempt))  # A has no such job
    assert approval(b) == "pending"
    with pytest.raises(Conflict), app.at(registry.identity(b)):  # a tab whose project isn't open here any more
        pass
    app.open_project(lambda: b)
    old = post(app, "/api/work/approve", **body(b, task, attempt + 1))["reply"]
    assert "approved" not in old and approval(b) == "pending"


def test_two_clicks_reach_one_waiting_attempt_once(app, two):  # noqa: F811
    b = two[1]
    app.open_project(lambda: b)
    waiting(two[0])  # with the very same approval ID
    task, attempt = waiting(b)
    replies, gate = [], threading.Barrier(2)

    def click(key):
        with app.at(registry.identity(b)):
            gate.wait(5)
            replies.append(post(app, "/api/work/approve", **body(b, task, attempt, key * 32))["reply"])

    clicks = [threading.Thread(target=click, args=(key,)) for key in "ab"]
    [each.start() for each in clicks], [each.join() for each in clicks]
    assert sum(f"{ID} approved." in reply for reply in replies) == 1 and approval(b) == "approved" and approval(two[0]) == "pending"
    with tasks.Tasks(b)._db() as db:
        assert db.execute("SELECT COUNT(*) FROM work_approvals WHERE delivery IS NOT NULL").fetchone()[0] == 1


def test_the_first_click_in_the_chat_decides(ws):
    waits = Approvals(ws)
    request = safety.build_request(ws, "bash", {"command": "echo hi"}, "shell command")
    waiter = waits._pending[request.id] = {"request": request, "event": threading.Event(), "answer": None, "since": 0}
    assert waits.answer(request.id, "deny") is True  # the thread that asked hasn't woken up yet
    assert waits.answer(request.id, "allow") is False and waits.pending() == [] and waiter["answer"] == "deny"


def test_a_yes_that_comes_as_time_runs_out_is_not_called_received(ws):
    ws.save_config({"safety": {"timeout_seconds": 1}})
    waits, heard = Approvals(Workspace(ws.root)), []
    request = safety.build_request(ws, "bash", {"command": "echo hi"}, "shell command")
    asker = threading.Thread(target=lambda: heard.append(waits.approver(request)))
    asker.start()
    asker.join(5)
    assert waits.answer(request.id, "allow") is False and heard == ["no answer in time"]


def test_only_the_owner_at_this_computer_sees_the_list(two, monkeypatch):  # noqa: F811
    waiting(two[0])
    monkeypatch.setenv("MISHMISH_TURN", "1")
    with pytest.raises(PermissionError):
        garden_view.overview()


def test_the_terminal_names_the_project_that_asks(two):  # noqa: F811
    waiting(two[1])
    shown = garden_view.text()
    assert "Waiting for your answer (1)" in shown and str(two[1].project_root) in shown and "write one file" not in shown
