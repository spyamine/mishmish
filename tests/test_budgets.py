"""What a mission may use: attempts, time and subscription limits, whichever brain does the work. Fake clock and workers."""

import sqlite3
import sys
import time
from contextlib import closing

import pytest

from mishmish import budgets, missions, tasks, usage, work_view
from mishmish.mission_runner import MissionRunner
from mishmish.missions import MissionError, Missions
from mishmish.work_service import WorkRefused, WorkRequest, WorkService

from test_delegation import Helper, world  # noqa: F401
from test_mission_runs import Crew, approved, crash, fails, reason, repo, run, states, task  # noqa: F401
from test_missions import asking, without_budgets

MINUTE = 60


class Clock:
    def __init__(self):
        self.value, self.step = time.time(), 0

    def __call__(self):
        self.value += self.step
        return self.value


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(budgets, "now", fake)
    return fake


def limits(**fields):
    return {"budget": {"attempts": 20, "minutes": 60, **fields}}


def extend(ws, mission, **fields):
    return Missions(ws).extend(asking(ws), mission, **fields)


def spent(ws, mission):
    return Missions(ws).progress(asking(ws), mission)["spent"]


def by_hand(ws, task_id, program, crew, **fields):
    return WorkService(ws).submit(WorkRequest("resume", ws.root, "cli", "cli", True, task_id=task_id, program=program, **fields),
                                  helper_factory=crew)


# ----------------------------------------------------------------------------- attempts
def test_switching_brains_does_not_reset_the_attempts_and_an_empty_allowance_blocks_the_next(repo):
    crew, mission = Crew(top=fails), approved(repo, task("top"), **limits(attempts=2))
    top = run(repo, mission, crew)["steps"][0]["task"]
    by_hand(repo, top, "claude_code", crew)
    assert crew.ran == ["top", "top"]

    found = run(repo, mission, crew)
    assert found["state"] == "blocked" and "2 attempts" in found["reason"]
    for program in ("codex", "claude_code"):
        with pytest.raises(tasks.TaskError, match="2 attempts"):
            by_hand(repo, top, program, crew)
    assert crew.ran == ["top", "top"] and spent(repo, mission)["attempts"] == 2

    del crew.acts["top"]
    assert extend(repo, mission, attempts=1)["limits"]["attempts"] == 3
    assert run(repo, mission, crew)["state"] == "completed" and spent(repo, mission)["attempts"] == 3


def test_a_limit_reached_is_not_held_against_the_task_that_could_not_start(repo):
    mission = approved(repo, task("one"), task("two"), **limits(attempts=2))
    first = run(repo, mission, Crew(one=fails, two=fails))["steps"]
    assert [step["state"] for step in first] == ["failed", "failed"]
    found = run(repo, mission, Crew())
    assert "2 attempts" in found["reason"] and "the worker broke" in reason(found, "one")


def test_an_attempt_whose_worker_never_started_is_given_back(repo):
    def killed(folder, stop_check):
        raise KeyboardInterrupt

    crew, mission = Crew(top=killed), approved(repo, task("top"), **limits(attempts=2))
    with pytest.raises(KeyboardInterrupt):
        run(repo, mission, crew)
    top = crash(repo, mission, "top")
    found = run(repo, mission, crew)  # it only says what must be reviewed
    assert "reviewed" in reason(found, "top") and spent(repo, mission)["attempts"] == 1
    del crew.acts["top"]
    by_hand(repo, top, "codex", crew, attempt=work_view.details(Missions(repo).store, top)["run"])
    assert run(repo, mission, crew)["state"] == "completed" and spent(repo, mission)["attempts"] == 2


# ----------------------------------------------------------------------------- time
def test_time_is_added_up_across_brains_and_ends_the_attempt_that_reaches_the_limit(repo, clock):
    def slow(folder, stop_check):
        clock.value += 40 * MINUTE
        if not stop_check():
            raise RuntimeError("the worker broke")
        (folder / "partial.txt").write_text("half", encoding="utf-8")

    crew, mission = Crew(top=slow), approved(repo, task("top"), task("other"))
    top = run(repo, mission, crew)["steps"][0]["task"]
    assert spent(repo, mission)["seconds"] == 40 * MINUTE

    by_hand(repo, top, "claude_code", crew)
    found = run(repo, mission, crew)
    assert states(found)["top"] == "failed" and "60 minutes" in reason(found, "top")
    assert found["state"] == "blocked" and "60 minutes" in found["reason"]
    assert work_view.details(Missions(repo).store, top)["state"] == "paused"
    assert (Missions(repo).store.worktree(top) / "partial.txt").is_file()
    assert crew.ran == ["top", "other", "top"]

    del crew.acts["top"]
    extend(repo, mission, minutes=30)
    assert run(repo, mission, crew)["state"] == "completed"


def test_a_timeout_records_what_may_have_happened_for_review(repo, clock):
    def worker(ws, spec, stop_check):
        class Cut(Helper):
            def run_turn(self, prompt, state, channel, emit):
                emit("tool_call", {"name": "Bash", "opaque": True})
                clock.value += 61 * MINUTE
                assert stop_check()
                return ""

        return Cut()

    mission = approved(repo, task("top"))
    found = run(repo, mission, worker)
    number = work_view.details(Missions(repo).store, found["steps"][0]["task"])["run"]
    assert "60 minutes" in reason(found, "top") and "Review unresolved actions" in reason(found, "top")
    extend(repo, mission, minutes=60)
    crew = Crew()
    assert f"reviewed {number}" in str(run(repo, mission, crew)) and crew.ran == []


def test_a_check_is_ended_by_the_limit_too(repo, clock):
    def then_slow(folder, stop_check):
        clock.step = MINUTE

    mission = approved(repo, task("top", checks=[f'"{sys.executable}" -c "import time; time.sleep(30)"']))
    began = time.time()
    found = run(repo, mission, Crew(top=then_slow))
    assert time.time() - began < 25
    assert "60 minutes" in reason(found, "top")
    assert work_view.details(Missions(repo).store, found["steps"][0]["task"])["state"] == "paused"


def test_the_deadline_ends_an_attempt_and_can_be_moved(repo, clock):
    from datetime import datetime, timezone

    def at(seconds):
        return datetime.fromtimestamp(clock.value + seconds, timezone.utc).isoformat()

    def late(folder, stop_check):
        assert not stop_check()
        clock.value += 600
        assert stop_check()

    crew, mission = Crew(top=late), approved(repo, task("top"), deadline=at(300))
    found = run(repo, mission, crew)
    assert "deadline" in reason(found, "top")
    with pytest.raises(tasks.TaskError, match="deadline"):
        by_hand(repo, found["steps"][0]["task"], "claude_code", crew)
    with pytest.raises(MissionError, match="later"):
        extend(repo, mission, deadline=at(-10))
    extend(repo, mission, deadline=at(3600))
    del crew.acts["top"]
    assert run(repo, mission, crew)["state"] == "completed"


def test_a_crash_is_charged_until_its_last_sign_of_life_not_until_someone_looked(repo, clock):
    def killed(folder, stop_check):
        clock.value += 5 * MINUTE
        stop_check()
        raise KeyboardInterrupt

    crew, mission = Crew(top=killed), approved(repo, task("top"))
    finish = tasks.Tasks.finish
    tasks.Tasks.finish = lambda *args, **fields: None  # the process died before it could write anything
    try:
        with pytest.raises(KeyboardInterrupt):
            run(repo, mission, crew)
    finally:
        tasks.Tasks.finish = finish
    crash(repo, mission, "top")
    clock.value += 3 * 24 * 60 * MINUTE
    found = run(repo, mission, crew)
    assert found["spent"]["seconds"] == 5 * MINUTE and found["spent"]["attempts"] == 1


def test_checking_a_result_again_uses_nothing(repo, clock):
    mission = approved(repo, task("top", checks=["exit 0"]))
    top = run(repo, mission, Crew())["steps"][0]["task"]
    before = spent(repo, mission)
    clock.value += 600 * MINUTE
    number = work_view.details(Missions(repo).store, top)["run"]
    WorkService(repo).decide(WorkRequest("check", repo.root, "cli", "cli", True, task_id=top, attempt=number))
    assert spent(repo, mission) == before and work_view.details(Missions(repo).store, top)["state"] == "completed"


# ----------------------------------------------------------------------------- subscription limits
class Meter:
    """What each account has reported. A worker moves its own."""

    def __init__(self, **percent):
        self.percent, self.silent = percent, False

    def __call__(self, spec):
        if spec.kind not in self.percent:
            return None
        return {"windows": [{"name": "seven_day", "used_percent": self.percent[spec.kind], "window_minutes": 10080,
                             "resets_at": 9999999999}], "checked_at": 1 if self.silent else time.time() + 1}

    def uses(self, kind, points, then=None):
        def act(folder, stop_check):
            self.percent[kind] += points
            return then(folder, stop_check) if then else None
        return act


def metered(ws, mission, crew, meter):
    return MissionRunner(ws, helper_factory=crew, read_usage=meter).run(asking(ws), mission)


def test_usage_is_added_up_across_brains(repo):
    meter = Meter(codex=50, claude_code=5)
    crew = Crew(one=meter.uses("codex", 6), two=meter.uses("claude_code", 6))
    mission = approved(repo, task("one"), task("two", program="claude_code"), task("three"), **limits(usage=10))
    found = metered(repo, mission, crew, meter)
    assert crew.ran == ["one", "two"] and found["spent"]["usage"] == 12
    assert found["state"] == "blocked" and "10" in found["reason"] and "limit" in found["reason"]
    extend(repo, mission, usage=10)
    assert metered(repo, mission, crew, meter)["state"] == "completed"


def test_with_a_usage_limit_nothing_starts_on_an_account_that_says_nothing(repo):
    crew, mission = Crew(), approved(repo, task("one"), **limits(usage=10))
    found = metered(repo, mission, crew, Meter())
    assert found["state"] == "blocked" and "/brain refresh" in found["reason"] and crew.ran == []
    assert metered(repo, mission, crew, Meter(codex=1))["state"] == "completed"


def test_usage_that_could_not_be_measured_pauses_a_strict_mission_until_the_owner_extends_it(repo):
    meter = Meter(codex=10)

    def unmeasured(folder, stop_check):
        meter.silent = True

    crew = Crew(one=unmeasured)
    mission = approved(repo, task("one"), task("two"), **limits(usage=10))
    found = metered(repo, mission, crew, meter)
    number = work_view.details(Missions(repo).store, found["steps"][0]["task"])["run"]
    assert crew.ran == ["one"] and found["spent"]["unknown"] == [number] and "unknown" in found["reason"]
    meter.silent = False
    assert metered(repo, mission, crew, meter)["state"] == "blocked"
    extend(repo, mission, usage=1)
    assert metered(repo, mission, crew, meter)["state"] == "completed"


def test_extending_does_not_accept_the_usage_of_an_attempt_that_is_still_running(repo):
    meter = Meter(codex=10)

    def unmeasured(folder, stop_check):
        tasks.Tasks(repo).create("Unrelated")
        with tasks.Tasks(repo)._db() as db:
            db.execute("INSERT INTO runs (task, state) VALUES ('other', 'completed')")  # a newer attempt, of something else
        extend(repo, mission, usage=1)
        meter.silent = True

    crew = Crew(one=unmeasured)
    mission = approved(repo, task("one"), task("two"), **limits(usage=10))
    found = metered(repo, mission, crew, meter)
    assert crew.ran == ["one"] and "unknown" in found["reason"]


def test_without_a_usage_limit_unknown_usage_is_reported_and_stops_nothing(repo):
    crew, mission = Crew(), approved(repo, task("one"), task("two"))
    found = metered(repo, mission, crew, Meter())
    assert found["state"] == "completed" and len(found["spent"]["unknown"]) == 2


def reading(percent, at=100, resets=1000, name="seven_day", minutes=10080):
    return {"checked_at": at, "windows": [{"name": name, "used_percent": percent, "window_minutes": minutes, "resets_at": resets}]}


@pytest.mark.parametrize("before, after, points", [
    (reading(10), reading(14, at=200), 4),
    (reading(10), reading(10, at=200), 0),
    (reading(10), reading(14, at=120), None),  # from before the attempt
    (reading(90), reading(3, at=200, resets=5000), None),  # it started over in between
    (reading(10), reading(8, at=200), None),
    (None, reading(8, at=200), None),
    (reading(10), None, None),
])
def test_what_an_attempt_used_is_measured_or_unknown_never_guessed(before, after, points):
    assert usage.points_used(before, after, since=150) == points


def test_the_longest_limit_is_the_one_measured():
    def both(short, long, at):
        return {"checked_at": at, "windows": [*reading(short, name="five_hour", minutes=300, resets=at + 9)["windows"],
                                              *reading(long)["windows"]]}

    assert usage.points_used(both(80, 10, 100), both(5, 12, 200), since=150) == 2


# ----------------------------------------------------------------------------- extending
def test_only_the_owner_extends_once_per_message_and_only_what_has_started(repo, monkeypatch):
    store, mission = Missions(repo), approved(repo, task("top"), **limits(attempts=1))
    with pytest.raises(MissionError, match="started"):
        store.extend(asking(repo), mission, attempts=1)
    run(repo, mission, Crew(top=fails))

    for fields in ({}, {"attempts": 0}, {"attempts": -1}, {"minutes": True}, {"minutes": 1.5}, {"usage": 5},
                   {"deadline": "2999-01-01T00:00:00Z"}):
        with pytest.raises(MissionError):
            store.extend(asking(repo), mission, **fields)
    with pytest.raises(WorkRefused):
        store.extend(WorkRequest.scheduled(repo.root, "resume"), mission, attempts=1)
    with pytest.raises(WorkRefused):
        store.extend(asking(repo, private=False), mission, attempts=1)
    monkeypatch.setenv("MISHMISH_TURN", "1")
    with pytest.raises(WorkRefused):
        store.extend(asking(repo), mission, attempts=1)
    monkeypatch.delenv("MISHMISH_TURN")
    assert store.get(mission)["limits"]["attempts"] == 1

    for _ in range(2):
        store.extend(asking(repo, delivery="delivery-1"), mission, attempts=2)
    assert store.get(mission)["limits"]["attempts"] == 3 and store.get(mission)["plan"]["budget"]["attempts"] == 1
    assert run(repo, mission, Crew())["state"] == "completed"
    with pytest.raises(MissionError, match="complete"):
        store.extend(asking(repo), mission, attempts=1)


def test_more_time_reaches_the_attempt_that_is_running(repo, clock):
    def extended(folder, stop_check):
        clock.value += 50 * MINUTE
        extend(repo, mission, minutes=60)
        clock.value += 50 * MINUTE
        assert not stop_check()

    mission = approved(repo, task("top"))
    assert run(repo, mission, Crew(top=extended))["state"] == "completed"


# ----------------------------------------------------------------------------- in words, and older stores
def test_the_preview_says_what_a_usage_limit_can_and_cannot_do(repo):
    store = Missions(repo)
    plain = missions.preview_text(store.preview(asking(repo), approved(repo, task("top"))))
    assert "No limit on subscription usage" in plain
    text = missions.preview_text(store.preview(asking(repo), approved(repo, task("top"), **limits(usage=10))))
    assert "10 points" in text and "after each attempt" in text and "not a limit on money" in text


def test_a_store_from_before_budgets_keeps_its_missions_and_their_time(repo):
    mission, store = approved(repo, task("top"), task("ok", "top", strategy="decision")), tasks.Tasks(repo)
    run(repo, mission, Crew())
    with closing(sqlite3.connect(store.path)) as db, db:
        without_budgets(db)
        db.execute("UPDATE runs SET started_at = 1000, ended_at = 1090")
        db.execute("PRAGMA user_version = 7")
    found = spent(repo, mission)
    assert found["attempts"] == 1 and found["seconds"] == 90
    assert (store.root / "tasks.sqlite3.v7.bak").is_file()
