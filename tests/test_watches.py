"""Scheduled checks: what they may look at, who may approve one, one message per change, and no brain where none is needed."""

import json
import os
import sqlite3
import time
from contextlib import closing

import pytest

from mishmish import checks, notices, tasks, tools, watch_view
from mishmish.cli import main
from mishmish.runtime import run_watch
from mishmish.watches import Watches
from mishmish.work_service import WorkRefused, WorkRequest, WrongProject
from mishmish.workspace import Workspace

from conftest import as_owner, link
from test_dashboard_parity import app, wait_for  # noqa: F401
from test_heartbeat import FakeAgent, phone  # noqa: F401
from test_missions import asking, without_watches

BACKUP = {"title": "Nightly backup", "check": {"kind": "file", "path": "backup.db", "hours": 24}, "schedule": {"every": 60}}
SUITE = {"title": "Test report", "check": {"kind": "tests", "path": "out/tests.xml"}, "schedule": {"at": "09:00"}}
SITE = {"title": "Status page", "check": {"kind": "ask", "question": "Is our host down?"}, "schedule": {"every": 60}, "per_day": 2}
GREEN = '<testsuites><testsuite><testcase name="a"/><testcase name="b"/></testsuite></testsuites>'
RED = '<testsuite><testcase name="cart"><failure>boom</failure></testcase><testcase name="b"/></testsuite>'


def approved(ws, definition):
    store = Watches(ws)
    watch = store.define(asking(ws), definition)
    store.change(asking(ws), watch, "approve")
    return watch


def write(ws, name, text="x", hours=0.0):
    path = ws.project_root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.utime(path, (time.time() - hours * 3600,) * 2)
    return path


# ----------------------------------------------------------------------------- looking
@pytest.mark.parametrize("hours,outcome", [(1, "healthy"), (30, "unhealthy"), (-2, "unknown"), (None, "unhealthy")])
def test_a_file_that_must_be_fresh(ws, hours, outcome):
    if hours is not None:
        write(ws, "backup.db", hours=hours)
    assert checks.look(ws, BACKUP["check"])[0] == outcome


@pytest.mark.parametrize("report,outcome,said", [
    (GREEN, "healthy", "2 tests passed"), (RED, "unhealthy", "1 of 2 tests failed: cart"), (GREEN[:-20], "unknown", "complete"),
    ("<testsuite/>", "unknown", "no test"), ('<testsuite><testcase><skipped/></testcase></testsuite>', "unknown", "no test"),
    ('<!DOCTYPE x [<!ENTITY a "aaa">]><testsuite/>', "unknown", "plain"), (None, "unknown", "isn't there")])
def test_a_test_report(ws, report, outcome, said):
    if report is not None:
        write(ws, "out/tests.xml", report)
    found, text = checks.look(ws, {**SUITE["check"], "hours": None})
    assert found == outcome and said in text


def test_an_old_report_says_nothing_about_now(ws):
    write(ws, "out/tests.xml", GREEN, hours=50)
    assert checks.look(ws, {**SUITE["check"], "hours": 24})[0] == "unknown"


def test_a_check_never_reads_outside_the_project(ws, tmp_path_factory):
    outside = tmp_path_factory.mktemp("elsewhere") / "tests.xml"
    outside.write_text(RED, encoding="utf-8")
    try:
        (ws.project_root / "link.xml").symlink_to(outside)
    except OSError:
        pytest.skip("no links here")
    for name in ("link.xml", ".mishmish/config.json"):
        outcome, text = checks.look(ws, {"kind": "tests", "path": name, "hours": None})
        assert outcome == "unknown" and "outside" in text


@pytest.mark.parametrize("change", [
    {"check": {"kind": "shell", "command": "rm -rf ."}}, {"check": {"kind": "file", "path": "../secrets", "hours": 1}},
    {"check": {"kind": "file", "path": "/etc/passwd", "hours": 1}}, {"check": {"kind": "file", "path": "C:\\x", "hours": 1}},
    {"check": {"kind": "file", "path": "a"}}, {"schedule": {}}, {"schedule": {"every": 60, "at": "09:00"}}, {"schedule": {"every": 0}},
    {"schedule": {"at": "9 am"}}, {"schedule": {"at": "09:00", "days": ["someday"]}}, {"schedule": {"every": 5, "hours": "noon"}},
    {"timezone": "Mars/Olympus"}, {"tell": "everyone"}, {"after": 0}, {"after": True}, {"title": "a\u202eb"}, {"per_day": 3}, {"colour": "red"}])
def test_what_does_not_hold_together_is_refused(ws, change):
    with pytest.raises(checks.CheckError):
        Watches(ws).define(asking(ws), {**BACKUP, **change})
    assert Watches(ws).all() == []


# ----------------------------------------------------------------------------- one message per change
def test_a_healthy_check_uses_no_brain_and_says_nothing(ws, phone):  # noqa: F811
    write(ws, "backup.db")
    watch, agent = approved(ws, BACKUP), FakeAgent(ws)
    for _ in range(5):
        assert run_watch(ws, watch, agent).outcome == "healthy"
    assert agent.runs == [] and phone.sent == []


def test_a_failure_is_told_once_after_enough_of_them_and_so_is_the_recovery(ws, phone):  # noqa: F811
    ws.save_config({"telegram": {"notify_chat_ids": [42]}})
    ws.save_credentials(discord_webhook_url="")
    watch = approved(ws, {**BACKUP, "after": 2})
    said = lambda: [text for _, text in phone.sent]  # noqa: E731
    run_watch(ws, watch)
    assert said() == []  # one is not enough
    for _ in range(3):
        run_watch(ws, watch)
    assert said() == [f"🌿 {ws.name}: Nightly backup: backup.db isn't there."]
    write(ws, "backup.db")
    for _ in range(3):
        run_watch(ws, watch)
    assert said()[1:] == [f"🌿 {ws.name}: Nightly backup: fine again."]


def test_going_back_and_forth_between_failing_and_unknown_is_not_news(ws, phone):  # noqa: F811
    ws.save_config({"telegram": {"notify_chat_ids": [42]}})
    ws.save_credentials(discord_webhook_url="")
    watch = approved(ws, SUITE)
    for report in ("<broken", RED, "<broken", RED, "<broken"):
        write(ws, "out/tests.xml", report)
        run_watch(ws, watch)
    assert ["don't know" in text for _, text in phone.sent] == [True, False]


def test_a_message_that_fails_is_sent_again_without_making_the_check_again(ws, phone):  # noqa: F811
    watch, agent = approved(ws, SITE), FakeAgent(ws, "It is down.")
    phone.down = {"42"}
    assert run_watch(ws, watch, agent).outcome == "unhealthy"
    phone.down = set()
    notices.flush(Workspace(ws.root), now=time.time() + 61)
    assert sorted(who for who, _ in phone.sent) == sorted(["42", "43", ws.name]) and len(agent.runs) == 1


def test_an_answer_from_the_brain_is_limited_and_only_an_explicit_ok_is_healthy(ws):
    watch, agent = approved(ws, SITE), FakeAgent(ws)
    assert run_watch(ws, watch, agent).outcome == "healthy"
    assert agent.runs[0][1:] == (f"watch-{watch}", "heartbeat") and "Is our host down?" in agent.runs[0][0]
    agent.reply = ""
    assert run_watch(ws, watch, agent).outcome == "unknown"
    result = run_watch(ws, watch, agent)
    assert result.outcome == "skipped" and "2 times" in result.message and len(agent.runs) == 2
    assert run_watch(ws, watch, agent, now=time.time() + 90000).outcome == "unknown"  # the next day


def test_only_the_owner_hears_what_is_only_for_them(ws, phone):  # noqa: F811
    link(ws, person=7)
    ws.save_config({"telegram": {"enabled": True, "notify_chat_ids": [42]}})
    run_watch(ws, approved(ws, {**BACKUP, "tell": "owner"}))
    run_watch(ws, approved(ws, {**BACKUP, "tell": "nobody"}))
    assert [who for who, _ in phone.sent] == ["7"]


# ----------------------------------------------------------------------------- who decides
def test_nothing_is_checked_before_you_approve_it(ws):
    watch = Watches(ws).define(asking(ws), BACKUP)
    with pytest.raises(tasks.TaskError, match="Approve"):
        run_watch(ws, watch)
    assert "Not approved" in watch_view.text(watch_view.one(ws, asking(ws), watch))


def test_a_brain_drafts_and_cannot_approve_silence_or_run(ws, monkeypatch):
    as_owner(ws)
    reply = tools.ToolBox(ws).run("draft_watch", BACKUP)
    assert not reply.is_error and "/watch approve" in reply.content and "Nightly backup" in reply.content
    watch = Watches(ws).all()[0]["id"]
    assert Watches(ws).get(watch)["state"] == "draft"
    Watches(ws).change(asking(ws), watch, "approve")
    monkeypatch.setenv("MISHMISH_TURN", "1")
    for operation in ("pause", "off", "approve", "resume"):
        with pytest.raises(WorkRefused):
            watch_view.change(ws, asking(ws), watch, operation)
        with pytest.raises(WorkRefused):
            watch_view.change(ws, asking(ws), "heartbeat", operation)
    assert "Only the owner" in watch_view.command(ws, asking(ws), "run", watch)
    assert Watches(ws).get(watch)["state"] == "on"


def test_a_group_or_another_project_sees_nothing(ws, tmp_path):
    watch = approved(ws, BACKUP)
    link(ws)
    group = WorkRequest("status", ws.root, "telegram", "telegram-1", False, person="7")
    for action, words in (("list", ""), ("status", watch), ("status", "f" * 12), ("off", watch), ("run", watch)):
        said = watch_view.command(ws, group, action, words)
        assert "private chat" in said and "backup" not in said
    with pytest.raises(WrongProject):
        watch_view.overview(ws, WorkRequest("status", tmp_path / "other", "cli", "cli", True))
    assert Watches(ws).get(watch)["state"] == "on"


def test_the_same_request_twice_makes_one_check(ws):
    again = WorkRequest("plan", ws.root, "telegram", "telegram-7", True, person="7", delivery="55")
    link(ws)
    assert Watches(ws).define(again, BACKUP) == Watches(ws).define(again, BACKUP) and len(Watches(ws).all()) == 1


# ----------------------------------------------------------------------------- interfaces
def test_the_commands(ws, monkeypatch, capsys):
    monkeypatch.setenv("MISHMISH_HOME", str(ws.root))
    write(ws, "check.json", json.dumps({**BACKUP, "timezone": "Europe/Paris"}))
    write(ws, "backup.db")
    assert main(["watch", "new", str(ws.project_root / "check.json")]) == 0
    watch = Watches(ws).all()[0]["id"]
    said = capsys.readouterr().out
    assert "backup.db must have changed in the last 24 hours" in said and "Europe/Paris" not in said.split("When:")[0]
    for action, expected in (("approve", "not checked yet"), ("run", "healthy"), ("pause", "paused"), ("resume", "healthy"), ("off", "off")):
        assert main(["watch", action, watch]) == 0
        assert f"Check {watch} · {expected}" in capsys.readouterr().out
    assert main(["watch"]) == 0
    assert f"{watch} · off · Nightly backup" in capsys.readouterr().out
    assert main(["watch", "resume", watch]) == 0 and "nothing to resume" in capsys.readouterr().out


def test_an_unread_check_is_unknown_and_overdue_never_fine(ws):
    watch = approved(ws, {**SUITE, "schedule": {"every": 60}})
    run_watch(ws, watch)
    found = watch_view.one(ws, asking(ws), watch, now=time.time() + 2 * 3600)
    assert found["shown"] == "unknown · overdue" and found["last_success"] is None and "isn't there" in watch_view.text(found)
    assert [run["outcome"] for run in found["runs"]] == ["unknown"]


def test_an_older_store_gets_checks(ws):
    store = tasks.Tasks(ws)
    store.create("Read", strategy="review")
    with closing(sqlite3.connect(store.path)) as db, db:
        without_watches(db)
        db.execute("PRAGMA user_version = 8")
    assert run_watch(ws, approved(ws, BACKUP)).outcome == "unhealthy"


def test_the_work_page_sets_one_up_approves_and_makes_it(app, ws):
    page = lambda path, **body: app.route("POST", path, {}, {"project": str(ws.root), "delivery": f"delivery-{time.time_ns()}", **body})  # noqa: E731
    write(ws, "backup.db")
    watch = page("/api/watches/save", check=BACKUP)["id"]
    assert page("/api/watches/change", id=watch, operation="approve")["id"] == watch
    assert wait_for(app, page("/api/watches/run", id=watch)["task"])["ok"]
    shown = {check["id"]: check for check in watch_view.overview(ws, asking(ws, "dashboard"))["checks"]}
    assert shown[watch]["shown"] == "healthy" and shown["heartbeat"]["state"] == "off"
    page("/api/watches/change", id="heartbeat", operation="approve")
    assert Workspace(ws.root).config["heartbeat"]["enabled"] is True
    with pytest.raises(ValueError):
        page("/api/watches/change", id=watch, operation="delete")
