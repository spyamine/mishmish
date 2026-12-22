"""When a check is due, whatever happens to Mishmish meanwhile: approval, limits, changes, crashes, and what wasn't made."""

import datetime as dt
import json
import sqlite3
import threading
import time
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor

import pytest

from mishmish import budgets, chat_settings, schedule, watch_view, watches, work_schema
from mishmish.cli import main
from mishmish.missions import Missions
from mishmish.runtime import open_missions, run_watch
from mishmish.watches import HEARTBEAT, KEPT_RUNS, Watches, due_at, heartbeat_schedule, overdue
from mishmish.workspace import Workspace

from test_delegation import world  # noqa: F401
from test_heartbeat import FakeAgent, add_checks, phone  # noqa: F401
from test_missions import asking
from test_mission_runs import DIAMOND, Crew, approved, crash, fails, repo, run, task  # noqa: F401
from test_scheduler import MissionRunnerAt, background, clock, cut_off, dead, missions_told, outcomes, owner_phone, refused, state  # noqa: F401
from test_watches import BACKUP, SITE, approved as watched, write

PARIS = schedule.zone("Europe/Paris")
MINUTELY = {**BACKUP, "schedule": {"every": 1}}


def shown(ws, watch, clock):  # noqa: F811
    return watch_view.one(ws, asking(ws), watch, now=clock.now)


def beating(ws, clock, **settings):  # noqa: F811
    add_checks(ws, "x")
    ws.save_config({"heartbeat": {"enabled": True, "timezone": "UTC", "active_hours": "", "every_minutes": 60, "notify": False, **settings}})
    return clock.runtime(ws, FakeAgent(ws))


# ----------------------------------------------------------------------------- 1: kept from the moment you approve it
@pytest.mark.parametrize("again", [False, True])
def test_a_check_approved_with_nothing_running_is_made_up_for(ws, clock, again):  # noqa: F811
    watch, store = watched(ws, BACKUP), Watches(ws)
    if again:
        for operation in ("pause", "resume", "off", "approve"):
            store.change(asking(ws), watch, operation, clock.now)
    assert store.state(watch)["next_due"] == pytest.approx(clock.now + 3600, abs=60)
    clock.sleeps(5 * 3600 + 60)
    assert shown(ws, watch, clock)["overdue"]
    clock.runtime(Workspace(ws.root)).pulse(wait=True)
    row = store.runs(watch)[0]
    assert (row["outcome"], row["missed"]) == ("unhealthy", 4)


def test_a_check_that_is_off_has_no_due_time_and_approving_twice_moves_nothing(ws, clock):  # noqa: F811
    watch, store = watched(ws, BACKUP), Watches(ws)
    kept = store.state(watch)
    store.change(asking(ws), watch, "approve", clock.now + 1800)
    assert store.state(watch) == kept
    store.change(asking(ws), watch, "pause")
    assert store.state(watch)["next_due"] is None


def test_an_approval_from_before_it_was_written_down_counts_from_then(ws, clock):  # noqa: F811
    watch, store = watched(ws, BACKUP), Watches(ws)
    with store._db() as db:
        db.execute("UPDATE watch_state SET next_due = NULL, schedule = ''")
    clock.sleeps(3 * 3600 + 60)
    clock.runtime(ws).pulse(wait=True)
    assert [(row["outcome"], row["missed"]) for row in store.runs(watch)] == [("unhealthy", 2)]


def test_every_way_to_switch_the_check_ins_on_writes_it_down(ws, monkeypatch):
    monkeypatch.setenv("MISHMISH_HOME", str(ws.root))
    ways = [lambda: main(["heartbeat", "--on"]), lambda: main(["config", "heartbeat.enabled", "true"]),
            lambda: watch_view.change(Workspace(ws.root), asking(ws), HEARTBEAT, "approve"),
            lambda: chat_settings._apply(Workspace(ws.root), "heartbeat.enabled", True)]
    for switch_on in ways:
        switch_on()
        assert Watches(ws).state(HEARTBEAT)["next_due"] > time.time()
        Workspace(ws.root).save_config({"heartbeat": {"enabled": False}})
        assert Watches(ws).state(HEARTBEAT)["next_due"] is None


def test_a_new_schedule_is_kept_at_once_with_its_zone_and_hours(ws):
    ws.save_config({"heartbeat": {"enabled": True, "timezone": "UTC", "active_hours": "", "every_minutes": 600}})
    ws.save_config({"heartbeat": {"timezone": "Asia/Tokyo", "active_hours": "09:00-10:00", "every_minutes": 45}})
    found = Watches(ws).state(HEARTBEAT)
    wall = schedule.zone("Asia/Tokyo").at(found["next_due"])
    assert found["schedule"] == heartbeat_schedule(ws).stamp and wall.hour == 9
    ws.save_config({"heartbeat": {"notify": False}})
    assert Watches(ws).state(HEARTBEAT) == found


# ----------------------------------------------------------------------------- 2: the limit holds, whoever asks
def test_checks_started_at_once_never_go_past_the_limit(ws, clock):  # noqa: F811
    watch, agent = watched(ws, {**SITE, "per_day": 3}), FakeAgent(ws)
    clock.runs(3601)
    served = clock.runtime(ws, agent)
    assert served.hold(ws, watches.CHECKS)
    together = threading.Barrier(9)

    def by_hand():
        together.wait(20)
        return run_watch(ws, watch, agent, clock.now).outcome

    with ThreadPoolExecutor(9) as pool:
        asked = [pool.submit(by_hand) for _ in range(8)]
        scheduled = pool.submit(lambda: (together.wait(20), served._checks()))
        found = [item.result(60) for item in asked]
        scheduled.result(60)
    assert len(agent.runs) == 3 and found.count("skipped") >= 5
    rows = [row for row in Watches(ws).runs(watch, 50) if row["outcome"] != "skipped"]
    assert len(rows) == 3 and len([row for row in rows if row["occurrence"]]) <= 1


def test_an_answer_cut_off_by_a_crash_still_counts(ws, clock, dead):  # noqa: F811
    watch, store = watched(ws, {**SITE, "per_day": 1}), Watches(ws)
    plan = watch_view.checks.schedule_of(ws, store.get(watch)["definition"])
    run_, _ = store.begin(watch, plan, clock.now, per_day=1)
    with store._db() as db:
        db.execute("UPDATE watch_runs SET runner = ?", (dead,))
    store.cut_off(clock.now)
    assert run_ and store.begin(watch, plan, clock.now, per_day=1)[0] is None


def test_the_limit_is_still_known_after_many_later_entries(ws, clock):  # noqa: F811
    store, watch, agent = Watches(ws), watched(ws, {**SITE, "schedule": {"every": 1}, "per_day": 2}), FakeAgent(ws)
    for _ in range(2):
        run_watch(ws, watch, agent, clock.now)
    with store._db() as db:
        for _ in range(3 * KEPT_RUNS):
            db.execute("INSERT INTO watch_runs (watch, started_at, ended_at, outcome) VALUES (?, ?, ?, 'skipped')", (watch, clock.now, clock.now))
        store._prune(db, watch, clock.now)
    assert run_watch(ws, watch, agent, clock.now + 3600).outcome == "skipped" and len(agent.runs) == 2


# ----------------------------------------------------------------------------- 3: only a plain OK
def test_an_ok_with_more_words_moves_no_success_and_is_passed_on(ws):
    watch = watched(ws, {**SITE, "per_day": 9})
    run_watch(ws, watch, FakeAgent(ws))
    before = Watches(ws).state(watch)["last_success"]
    result = run_watch(ws, watch, FakeAgent(ws, "HEARTBEAT_OK but disk full"), now=time.time() + 60)
    assert result.outcome == "unhealthy" and "disk full" in result.message and Watches(ws).state(watch)["last_success"] == before


# ----------------------------------------------------------------------------- 4: one answer to "when", for all
def test_what_is_shown_is_what_the_scheduler_does(ws, clock):  # noqa: F811
    one = beating(ws, clock, every_minutes=600)
    with Watches(ws)._db() as db:  # last found out five hours ago, which is late for the new schedule and not for the old one
        db.execute("UPDATE watch_state SET since = since - 18000, last_confirmed = since - 18000")
    ws.save_config({"heartbeat": {"every_minutes": 60}})
    config = json.loads((ws.root / "config.json").read_text(encoding="utf-8"))
    for minutes in (None, 90):  # and changed by hand in the file
        if minutes:
            config["heartbeat"]["every_minutes"] = minutes
            (ws.root / "config.json").write_text(json.dumps(config), encoding="utf-8")
        found = shown(ws, HEARTBEAT, clock)
        one.pulse(wait=True)
        assert Watches(ws).state(HEARTBEAT)["next_due"] == pytest.approx(found["next_due"], abs=1)
        assert found["next_due"] == pytest.approx(clock.now + (minutes or 60) * 60, abs=60) and not found["overdue"]


def test_one_made_by_hand_answers_what_is_due_and_keeps_the_rhythm(ws, clock):  # noqa: F811
    write(ws, "backup.db")
    watch, store = watched(ws, BACKUP), Watches(ws)
    first = store.state(watch)["next_due"]
    run_watch(ws, watch, now=clock.now + 1800)
    assert store.state(watch)["next_due"] == first and store.runs(watch)[0]["occurrence"] is None
    clock.sleeps(3600 + 1200)
    assert shown(ws, watch, clock)["overdue"]  # it was well before it was due, which says nothing about now
    run_watch(ws, watch, now=clock.now)
    found = shown(ws, watch, clock)
    assert not found["overdue"] and found["next_due"] == first + 3600 and found["last_success"] == found["last_confirmed"]
    clock.runtime(ws).pulse(wait=True)
    assert outcomes(ws, watch) == ["healthy", "healthy"]  # the scheduler doesn't make it a second time


def test_trying_is_not_finding_out(ws, clock):  # noqa: F811
    watch, agent = watched(ws, {**SITE, "per_day": 9}), FakeAgent(ws, "")
    clock.runs(3601)
    clock.runtime(ws, agent).pulse(wait=True)
    clock.runs(watches.GRACE + 1)
    found = shown(ws, watch, clock)
    assert found["overdue"] and found["next_due"] > clock.now and found["last_attempt"] and found["last_confirmed"] is None
    agent.reply = "HEARTBEAT_OK"
    run_watch(ws, watch, agent, clock.now)
    assert not shown(ws, watch, clock)["overdue"]


def test_one_cut_off_halfway_stays_overdue(ws, clock, dead):  # noqa: F811
    watch, store, one = watched(ws, SITE), Watches(ws), clock.runtime(ws)
    one.pulse(wait=True)
    clock.runs(3601)
    assert store.begin(watch, watch_view.checks.schedule_of(ws, store.get(watch)["definition"]), clock.now, holder=one.holder)[0]
    with store._db() as db:
        db.execute("UPDATE watch_runs SET runner = ?", (dead,))
    clock.runs(watches.GRACE + 1)
    one.pulse(wait=True)
    assert outcomes(ws, watch) == ["unknown"] and shown(ws, watch, clock)["overdue"]


def test_an_empty_list_is_not_overdue_and_is_one_line(ws, clock):  # noqa: F811
    one = beating(ws, clock, every_minutes=1)
    (ws.root / "HEARTBEAT.md").write_text("# Nothing\n", encoding="utf-8")
    for _ in range(30):
        clock.runs(61)
        one.pulse(wait=True)
    rows = Watches(ws).runs(HEARTBEAT, 99)
    assert [(row["outcome"], row["ignored"]) for row in rows] == [("skipped", 30)] and one.agent.runs == []
    clock.runs(30)
    found = shown(ws, HEARTBEAT, clock)
    assert not found["overdue"] and found["last_attempt"] is None and "30 left out" in found["not_made"][0]


# ----------------------------------------------------------------------------- 5: missions whose limits ran out meanwhile
def test_a_mission_cut_off_and_then_out_of_time_is_settled_and_told_once(repo, clock, owner_phone, monkeypatch):  # noqa: F811
    crew, mission = Crew(), approved(repo, *DIAMOND, deadline="2099-01-01T00:00:00+00:00")
    cut_off(repo, mission, crew)
    monkeypatch.setattr(budgets, "now", lambda: 4102444800.0)
    for _ in range(3):  # each time as a new process
        background(Workspace(repo.root), clock, crew).pulse(wait=True)
    with Missions(repo).store._db() as db:
        row = db.execute("SELECT state, reason, runner FROM missions WHERE id = ?", (mission,)).fetchone()
    assert (row["state"], row["runner"]) == ("blocked", None) and "deadline" in row["reason"] and crew.ran == ["top"]
    told = missions_told(owner_phone)
    assert len(told) == 1 and "is blocked" in told[0] and "deadline" in told[0] and open_missions(repo) == []


def test_a_mission_that_was_done_on_its_last_attempt_is_done(repo, clock, owner_phone):  # noqa: F811
    crew, mission = Crew(), approved(repo, task("top"), budget={"attempts": 1, "minutes": 60})
    cut_off(repo, mission, crew)
    background(repo, clock, crew).pulse(wait=True)
    assert crew.ran == ["top"] and state(repo, mission)["state"] == "completed" and len(missions_told(owner_phone)) == 1


def test_an_attempt_cut_off_is_not_made_again_when_the_limit_ran_out(repo, clock, owner_phone, monkeypatch):  # noqa: F811
    def killed(folder, stop_check):
        raise KeyboardInterrupt

    crew, mission = Crew(top=killed), approved(repo, *DIAMOND, deadline="2099-01-01T00:00:00+00:00")
    with pytest.raises(KeyboardInterrupt):
        run(repo, mission, crew)
    crash(repo, mission, "top")
    monkeypatch.setattr(budgets, "now", lambda: 4102444800.0)
    one = background(repo, clock, crew)
    one.pulse(wait=True)
    one.pulse(wait=True)
    assert crew.ran == ["top"] and state(repo, mission)["state"] == "blocked" and len(missions_told(owner_phone)) == 1


@pytest.mark.parametrize("operation, said", [("pause", "paused"), ("stop", "stopped")])
def test_your_pause_or_stop_stands_when_the_limit_runs_out(repo, clock, owner_phone, monkeypatch, operation, said):  # noqa: F811
    crew, mission = Crew(), approved(repo, *DIAMOND, deadline="2099-01-01T00:00:00+00:00")
    cut_off(repo, mission, crew)
    Missions(repo).control(asking(repo), mission, operation)
    monkeypatch.setattr(budgets, "now", lambda: 4102444800.0)
    background(repo, clock, crew).pulse(wait=True)
    assert state(repo, mission)["state"] == said and missions_told(owner_phone) == []


def test_waiting_for_a_quota_ends_when_the_limit_does(repo, clock, owner_phone, monkeypatch):  # noqa: F811
    crew, mission = Crew(top=fails), approved(repo, *DIAMOND, deadline="2099-01-01T00:00:00+00:00")
    run(repo, mission, crew)
    refused(repo, mission, "top", clock)
    missions_told(owner_phone)
    owner_phone.sent.clear()
    monkeypatch.setattr(budgets, "now", lambda: 4102444800.0)
    one = background(repo, clock, crew)
    for _ in range(3):
        one.pulse(wait=True)
    told = missions_told(owner_phone)
    assert crew.ran == ["top"] and "deadline" in state(repo, mission)["reason"] and open_missions(repo) == []
    assert len(told) == 1 and "deadline" in told[0] and "subscription limit" not in told[0]


# ----------------------------------------------------------------------------- 6: what wasn't made
@pytest.mark.parametrize("plan", [
    schedule.Schedule(PARIS, 7, "08:00-22:00"), schedule.Schedule(PARIS, 45, "22:00-06:00"), schedule.Schedule(PARIS, 13),
    schedule.Schedule(PARIS, 5, "02:00-02:30"), schedule.Schedule(PARIS, 2000, "09:00-12:00"), schedule.Schedule(PARIS, 30, "09:00-12:00"),
    schedule.Schedule(PARIS, at="02:30"), schedule.Schedule(PARIS, at="16:00", days=("mon", "fri"))])
@pytest.mark.parametrize("start", [dt.datetime(2026, 3, 27, 1, 3), dt.datetime(2026, 10, 23, 23, 59)])
def test_counting_by_the_day_is_the_same_as_one_by_one(plan, start):
    first = plan.next(PARIS.instant(start))
    for hours in (0, 0.5, 30, 24 * 5, 24 * 9):
        now, count, due, before = first + hours * 3600, 1, first, None
        while plan.next(due) <= now:
            count, due, before = count + 1, plan.next(due), due
        assert plan.passed(first, now) == (count, pytest.approx(due), pytest.approx(plan.next(due)), before and pytest.approx(before))
    assert schedule.Schedule.of(plan.stamp) == plan


def test_months_away_are_counted_exactly_and_made_up_for_once(ws, clock):  # noqa: F811
    watch, one = watched(ws, MINUTELY), clock.runtime(ws)
    one.pulse(wait=True)
    clock.sleeps(200 * 86400)
    before = time.process_time()
    for _ in range(3):
        one.pulse(wait=True)
    assert time.process_time() - before < 5
    rows = Watches(ws).runs(watch)
    assert len(rows) == 1 and rows[0]["missed"] == pytest.approx(200 * 1440 - 1, abs=2)


def test_what_was_missed_is_still_told_after_many_later_runs(ws, clock):  # noqa: F811
    watch, one, store = watched(ws, MINUTELY), clock.runtime(ws), Watches(ws)
    clock.sleeps(8 * 3600)
    one.pulse(wait=True)
    with store._db() as db:
        for n in range(3 * KEPT_RUNS):
            db.execute("INSERT INTO watch_runs (watch, started_at, ended_at, outcome) VALUES (?, ?, ?, 'healthy')", (watch, clock.now + n * 60, clock.now))
        store._prune(db, watch, clock.now + 5 * 86400)
    found = shown(ws, watch, clock)
    assert len(store.runs(watch, 9999)) == KEPT_RUNS + 1 and "missed from" in found["not_made"][0]
    assert "Not made:" in watch_view.text(found)


def test_missed_and_left_out_are_told_apart(ws, clock):  # noqa: F811
    watch, agent = watched(ws, {**SITE, "per_day": 1}), FakeAgent(ws)
    run_watch(ws, watch, agent, clock.now)
    clock.sleeps(3 * 3600 + 60)
    one = clock.runtime(ws, agent)
    one.pulse(wait=True)
    for _ in range(2):
        clock.runs(3600)
        one.pulse(wait=True)
    assert [(row["missed"], row["ignored"]) for row in Watches(ws).runs(watch) if row["outcome"] == "skipped"] == [(2, 3)]
    said = " / ".join(shown(ws, watch, clock)["not_made"])
    assert "2 missed from" in said and "already asked your brain 1 times" in said and len(agent.runs) == 1


def test_a_schedule_changed_while_away_counts_the_old_times(ws, clock):  # noqa: F811
    one = beating(ws, clock, every_minutes=600)
    clock.sleeps(31 * 3600)
    config = json.loads((ws.root / "config.json").read_text(encoding="utf-8"))
    config["heartbeat"]["every_minutes"] = 1
    (ws.root / "config.json").write_text(json.dumps(config), encoding="utf-8")
    one.pulse(wait=True)
    assert Watches(ws).runs(HEARTBEAT)[0]["missed"] == 2 and Watches(ws).state(HEARTBEAT)["next_due"] == pytest.approx(clock.now + 60, abs=2)


# ----------------------------------------------------------------------------- the upgrade
def test_a_store_of_version_11_keeps_its_history_and_what_is_owed(ws, clock):  # noqa: F811
    watch, store = watched(ws, BACKUP), Watches(ws)
    due = store.state(watch)["next_due"]
    with closing(sqlite3.connect(store.store.path)) as db, db:
        db.execute("INSERT INTO watch_runs (watch, started_at, ended_at, outcome, occurrence, missed, missed_from) VALUES (?, ?, ?, 'unknown', ?, 7, 5)",
                   (watch, due, due, due))
        db.execute("UPDATE watch_state SET next_due = ?, last_attempt = ?", (due + 3600, due))
        db.execute("ALTER TABLE watch_state DROP COLUMN unmet")
        for column in ("ignored", "ignored_from", "missed_to"):
            db.execute(f"ALTER TABLE watch_runs DROP COLUMN {column}")
        db.execute("PRAGMA user_version = 11")
    found, plan = store.state(watch), watch_view.checks.schedule_of(ws, store.get(watch)["definition"])
    assert found["unmet"] == due and due_at(plan, found, due + 700) == due + 3600 and overdue(plan, found, due + 700)
    assert store.runs(watch)[0]["missed"] == 7 and (store.store.root / "tasks.sqlite3.v11.bak").is_file()
    with closing(sqlite3.connect(store.store.path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == work_schema.SCHEMA
