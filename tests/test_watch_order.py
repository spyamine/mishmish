"""Checks that overlap, messages that came too late, and which due times a line of history speaks of."""

import datetime as dt
import itertools
import multiprocessing
import sqlite3
import time
from contextlib import closing

import pytest

from mishmish import notices, schedule, watch_view
from mishmish.runtime import run_watch
from mishmish.watches import HEARTBEAT, Watches, not_made_text
from mishmish.workspace import Workspace

from test_heartbeat import FakeAgent, phone  # noqa: F401
from test_missions import asking
from test_scheduler import clock, dead  # noqa: F401
from test_watch_times import MINUTELY, beating, shown
from test_watches import BACKUP, SITE, approved as watched, write

H, F, U = "healthy", "unhealthy", "unknown"
PARIS = schedule.zone("Europe/Paris")
LATER = 61  # the first retry comes after a minute


def begin(ws, watch, now=None):
    plan = None if watch == HEARTBEAT else watch_view.checks.schedule_of(ws, Watches(ws).get(watch)["definition"])
    return Watches(ws).begin(watch, plan, now or time.time())[0]


def finish(ws, run, outcome, after=1, now=None, **more):
    return Watches(ws).finish(run, outcome, f"{outcome} {run}", now or time.time(), title="Site", after=after, **more)


def messages(ws):
    with Watches(ws)._db() as db:
        return [(row["key"].rpartition(":")[2], row["person"], row["state"], row["error"])
                for row in db.execute("SELECT * FROM work_messages ORDER BY rowid")]


# ----------------------------------------------------------------------------- 1: results in the order the checks started
def test_an_older_failure_changes_nothing_after_a_newer_success(ws):
    watch = watched(ws, BACKUP)
    old, new = begin(ws, watch), begin(ws, watch)
    finish(ws, new, H)
    before = Watches(ws).state(watch)
    assert finish(ws, old, F) == "" and Watches(ws).state(watch) == before
    assert [(row["id"], row["outcome"], row["evidence"]) for row in Watches(ws).runs(watch)] == [(new, H, f"healthy {new}"), (old, F, f"unhealthy {old}")]


def test_an_older_success_is_no_recovery_from_a_newer_failure(ws, phone):  # noqa: F811
    watch = watched(ws, BACKUP)
    old, new = begin(ws, watch), begin(ws, watch)
    assert finish(ws, new, F)
    before = Watches(ws).state(watch)
    assert finish(ws, old, H) == "" and Watches(ws).state(watch) == before
    assert finish(ws, begin(ws, watch), H)  # this one is


@pytest.mark.parametrize("after", [1, 2, 3])
def test_whatever_the_order_the_count_and_the_verdict_are_those_of_the_start(ws, phone, after):  # noqa: F811
    for results in itertools.product((H, F, U), repeat=3):
        for order in itertools.permutations(range(3)):
            watch = watched(ws, BACKUP)
            runs = [begin(ws, watch) for _ in results]
            told = [finish(ws, runs[n], results[n], after) for n in order]
            state = Watches(ws).state(watch)
            failures = next((n for n, outcome in enumerate(reversed(results)) if outcome == H), 3)
            assert (state["outcome"], state["failures"]) == (results[-1], failures), (results, order)
            assert (state["reason"] or state["evidence"]) == f"{results[-1]} {runs[-1]}"
            if failures == 3:  # never well: you know once there were enough, however they came in
                assert state["told"] in (F, U) and any(told), (results, order)
            if results[-1] == H:
                assert state["told"] == "", (results, order)


def test_an_older_answer_still_counts_when_the_newer_one_found_nothing_out(ws, phone):  # noqa: F811
    watch, now = watched(ws, BACKUP), time.time()
    with Watches(ws)._db() as db:
        db.execute("UPDATE watch_state SET unmet = ?", (now - 60,))
    old, new = begin(ws, watch, now), begin(ws, watch, now + 1)
    finish(ws, new, U, after=5, now=now + 2)
    finish(ws, old, H, after=5, now=now + 3)
    state = Watches(ws).state(watch)
    assert (state["outcome"], state["last_success"], state["last_confirmed"], state["unmet"], state["failures"]) == (U, now + 3, now + 3, None, 1)


def test_one_cut_off_long_ago_does_not_hide_what_was_found_since(ws, clock, dead):  # noqa: F811
    watch, store = watched(ws, BACKUP), Watches(ws)
    old = begin(ws, watch)
    with store._db() as db:
        db.execute("UPDATE watch_runs SET runner = ? WHERE id = ?", (dead, old))
    finish(ws, begin(ws, watch), H)
    before = store.state(watch)
    clock.runtime(Workspace(ws.root)).pulse(wait=True)
    assert store.state(watch) == before and store.runs(watch)[1]["outcome"] == U


def _finish_in_a_process(root, run, outcome, gate):
    gate.wait(20)
    finish(Workspace(root), run, outcome, now=time.time())


def test_processes_that_finish_at_once_agree(ws):
    watch = watched(ws, BACKUP)
    kinds = [F, U, H, F, U, F]
    runs, context = [begin(ws, watch) for _ in kinds], multiprocessing.get_context("spawn")
    gate = context.Event()
    all_ = [context.Process(target=_finish_in_a_process, args=(ws.root, run, kind, gate)) for run, kind in zip(runs, kinds)]
    [one.start() for one in all_]
    gate.set()
    [one.join(60) for one in all_]
    state = Watches(ws).state(watch)
    assert (state["outcome"], state["failures"], state["evidence"]) == (F, 3, f"unhealthy {runs[-1]}")
    assert all(row["outcome"] for row in Watches(ws).runs(watch))


def test_both_answers_count_against_the_limit(ws):
    watch, agent = watched(ws, SITE), FakeAgent(ws)
    real = agent.run

    def slow(*args, **more):  # a second one is made and done while the first still thinks
        agent.run = real
        assert run_watch(ws, watch, agent).outcome == H
        return "It is down."
    agent.run = slow
    assert run_watch(ws, watch, agent).outcome == F
    assert Watches(ws).state(watch)["outcome"] == H and run_watch(ws, watch, agent).outcome == "skipped"


def test_what_an_older_check_in_has_to_say_is_still_said(ws, phone):  # noqa: F811
    old, new = begin(ws, HEARTBEAT), begin(ws, HEARTBEAT)
    finish(ws, new, H, every_time=True)
    key = finish(ws, old, F, every_time=True)
    notices.flush(ws)
    assert key and len(phone.sent) == 3 and Watches(ws).state(HEARTBEAT)["outcome"] == H


# ----------------------------------------------------------------------------- 2: messages that no longer hold
def flush(ws, seconds):
    return notices.flush(Workspace(ws.root), now=time.time() + seconds)  # as another process would


def test_an_alert_that_failed_is_not_sent_after_the_recovery(ws, phone):  # noqa: F811
    watch = watched(ws, BACKUP)
    phone.down = {"42"}
    run_watch(ws, watch)
    write(ws, "backup.db")
    run_watch(ws, watch)
    phone.down = set()
    flush(ws, LATER)
    flush(ws, 2 * LATER)
    assert [text.rpartition(": ")[2] for who, text in phone.sent if who == "42"] == ["fine again."]
    assert [text.rpartition(": ")[2] for who, text in phone.sent if who == "43"] == ["backup.db isn't there.", "fine again."]
    dropped = [row for row in messages(ws) if row[2] == "dropped"]
    assert len(dropped) == 1 and dropped[0][1] == "42" and dropped[0][3]


def test_a_recovery_that_failed_does_not_hide_the_next_failure(ws, phone):  # noqa: F811
    watch = watched(ws, BACKUP)
    run_watch(ws, watch)
    phone.down = {"42", "43", ws.name}
    write(ws, "backup.db")
    run_watch(ws, watch)
    (ws.project_root / "backup.db").unlink()
    run_watch(ws, watch)
    phone.sent.clear()
    phone.down = set()
    for n in range(1, 4):
        flush(ws, n * LATER)
    assert sorted(who for who, _ in phone.sent) == sorted(["42", "43", ws.name])
    assert all("isn't there" in text for _, text in phone.sent)
    assert [row[2] for row in messages(ws)] == ["sent"] * 3 + ["dropped"] * 3 + ["sent"] * 3


def test_a_failure_says_more_than_the_doubt_before_it(ws, phone):  # noqa: F811
    watch = watched(ws, BACKUP)
    phone.down = {"42", "43", ws.name}
    for outcome in (U, F, U):
        finish(ws, begin(ws, watch), outcome)
        flush(ws, 0)
    phone.down = set()
    flush(ws, LATER)
    assert len(phone.sent) == 3 and all("unhealthy" in text for _, text in phone.sent)


def test_a_change_nobody_was_told_of_also_ends_the_message_before_it(ws, phone):  # noqa: F811
    watch = watched(ws, BACKUP)
    phone.down = {"42", "43", ws.name}
    finish(ws, begin(ws, watch), F)
    flush(ws, 0)
    finish(ws, begin(ws, watch), H, audience=None)
    phone.down = set()
    flush(ws, LATER)
    assert phone.sent == [] and {row[2] for row in messages(ws)} == {"dropped"}


def test_an_alert_that_still_holds_is_sent_and_only_to_those_who_may_get_it(ws, phone):  # noqa: F811
    watch = watched(ws, BACKUP)
    phone.down = {"42", "43"}
    for _ in range(3):
        run_watch(ws, watch)
    phone.down = set()
    ws.save_config({"telegram": {"notify_chat_ids": [43]}})
    flush(ws, LATER)
    assert [who for who, _ in phone.sent] == [ws.name, "43"]


def test_what_a_check_in_said_is_sent_whatever_came_after_but_its_doubts_are_not(ws, phone):  # noqa: F811
    phone.down = {"42", "43", ws.name}
    for outcome in (F, F, U, H):
        finish(ws, begin(ws, HEARTBEAT), outcome, every_time=True)
        flush(ws, 0)
    phone.down = set()
    flush(ws, LATER)
    said = [text for who, text in phone.sent if who == "42"]
    assert len(said) == 3 and "unhealthy" in said[0] and "unhealthy" in said[1] and "fine again" in said[2]


def test_a_recovery_waits_for_an_alert_that_is_just_leaving(ws, phone, monkeypatch):  # noqa: F811
    ws.save_config({"telegram": {"notify_chat_ids": [42]}})
    ws.save_credentials(discord_webhook_url="")
    watch, order, real = watched(ws, BACKUP), [], notices.SENDERS["telegram"]
    key = finish(ws, begin(ws, watch), F)

    def slow(secret, person, text):
        monkeypatch.setitem(notices.SENDERS, "telegram", real)
        finish(ws, begin(ws, watch), H)
        flush(ws, 0)  # another process, while this message is on its way
        order.append(len(phone.sent))
        real(secret, person, text)
    monkeypatch.setitem(notices.SENDERS, "telegram", slow)
    notices.flush(ws, key)
    flush(ws, 1)
    assert order == [0] and ["fine again" in text for _, text in phone.sent] == [False, True]


# ----------------------------------------------------------------------------- 3: the due times it speaks of
def at(ws, watch, moment):
    return watch_view.checks.schedule_of(ws, Watches(ws).get(watch)["definition"]).zone.text(moment)


def test_missed_times_end_at_the_last_one_missed(ws, clock):  # noqa: F811
    watch = watched(ws, BACKUP)
    first = Watches(ws).state(watch)["next_due"]
    clock.sleeps(5 * 3600 + 1800)
    clock.runtime(ws).pulse(wait=True)
    said = shown(ws, watch, clock)["not_made"][0]
    assert f"4 missed from {at(ws, watch, first)} to {at(ws, watch, first + 3 * 3600)}" in said
    assert f"One check at {at(ws, watch, clock.now)}" in said and f"due at {at(ws, watch, first + 4 * 3600)}" in said


def test_one_alone_is_a_time_and_not_a_range(ws, clock):  # noqa: F811
    one = beating(ws, clock)
    (ws.root / "HEARTBEAT.md").write_text("# Nothing\n", encoding="utf-8")
    due = Watches(ws).state(HEARTBEAT)["next_due"]
    clock.sleeps(3600 + 1200)
    one.pulse(wait=True)
    utc = schedule.zone("UTC")
    said = shown(ws, HEARTBEAT, clock)["not_made"][0]
    assert said.startswith(f"1 left out at {utc.text(due)}") and " to " not in said
    clock.runs(3600)
    one.pulse(wait=True)
    last = Watches(ws).runs(HEARTBEAT)[0]["occurrence"]
    assert shown(ws, HEARTBEAT, clock)["not_made"][0].startswith(f"2 left out from {utc.text(due)} to {utc.text(last)}")


def test_missed_and_left_out_each_have_their_own_times(ws, clock):  # noqa: F811
    watch, agent = watched(ws, {**SITE, "per_day": 1}), FakeAgent(ws)
    first = Watches(ws).state(watch)["next_due"]
    run_watch(ws, watch, agent, clock.now)
    clock.sleeps(3 * 3600 + 60)
    one = clock.runtime(ws, agent)
    one.pulse(wait=True)
    clock.runs(3600)
    one.pulse(wait=True)
    said = shown(ws, watch, clock)["not_made"][0]
    assert f"2 missed from {at(ws, watch, first)} to {at(ws, watch, first + 3600)}" in said
    assert f"2 left out from {at(ws, watch, first + 7200)} to " in said


def test_a_clock_set_back_never_turns_a_range_around(ws, clock):  # noqa: F811
    one = beating(ws, clock, every_minutes=1)
    (ws.root / "HEARTBEAT.md").write_text("# Nothing\n", encoding="utf-8")
    for step in (61, 61, -86400):
        clock.sleeps(step)
        one.pulse(wait=True)
    Watches(ws).heartbeat_changed()
    with Watches(ws)._db() as db:
        db.execute("UPDATE watch_state SET next_due = ?", (clock.now + 30,))
    clock.sleeps(61)
    one.pulse(wait=True)
    rows = Watches(ws).runs(HEARTBEAT)
    assert len(rows) == 2 and all(row["ignored_from"] <= row["occurrence"] for row in rows)


def test_the_hour_that_comes_twice_says_which_one(ws):
    first = dt.datetime(2026, 10, 25, 0, 45, tzinfo=dt.timezone.utc).timestamp()  # 02:45, and 02:15 half an hour later
    assert PARIS.text(first) == "2026-10-25 02:45 Europe/Paris (UTC+02:00)"
    assert PARIS.text(first + 1800) == "2026-10-25 02:15 Europe/Paris (UTC+01:00)"
    assert PARIS.text(first + 5400) == "2026-10-25 03:15 Europe/Paris"
    assert PARIS.text(dt.datetime(2026, 3, 29, 1, 15, tzinfo=dt.timezone.utc).timestamp()) == "2026-03-29 03:15 Europe/Paris"


def test_the_page_and_the_command_say_the_same(ws, clock):  # noqa: F811
    watch = watched(ws, MINUTELY)
    clock.sleeps(600)
    clock.runtime(ws).pulse(wait=True)
    found = shown(ws, watch, clock)
    assert found["not_made"] and all(said in watch_view.text(found) for said in found["not_made"])
    assert watch_view.one(ws, asking(ws), watch, now=clock.now)["not_made"] == found["not_made"]


def test_a_store_of_version_12_says_only_what_it_knows(ws, clock):  # noqa: F811
    watch, store = watched(ws, BACKUP), Watches(ws)
    with closing(sqlite3.connect(store.store.path)) as db, db:
        for due, reason, outcome, missed, since, ignored in ((9000, "", H, 5, 1000, 0), (19000, "why", "skipped", 0, None, 3),
                                                             (29000, "why", "skipped", 0, None, 1), (39000, "", H, 1, 31000, 0)):
            db.execute("""INSERT INTO watch_runs (watch, started_at, ended_at, outcome, reason, occurrence, missed, missed_from, ignored)
                          VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""", (watch, due + 500, due + 500, outcome, reason, due, missed, since, ignored))
        db.execute("ALTER TABLE watch_runs DROP COLUMN missed_to")
        db.execute("ALTER TABLE watch_runs DROP COLUMN ignored_from")
        db.execute("PRAGMA user_version = 12")
    plan = schedule.Schedule(schedule.zone("UTC"), 60)
    one_missed, one_left, many_left, many_missed = [not_made_text(plan, row) for row in store.runs(watch)]
    text = plan.zone.text
    assert f"1 missed at {text(31000)}" in one_missed and one_left.startswith(f"1 left out at {text(29000)}")
    assert many_left.startswith(f"3 left out, the last at {text(19000)}") and text(19500) not in many_left
    assert f"5 missed from {text(1000)}, before the one due at {text(9000)}" in many_missed
    assert (store.store.root / "tasks.sqlite3.v12.bak").is_file()
