"""What runs by itself: one process at a time, one run per due time, sleep and restarts, and missions that go on. Fake clocks,
fake brains and fake workers only."""

import subprocess
import sys
import threading
import time

import pytest

from mishmish import brains, budgets, notices, runtime, tasks, watch_view
from mishmish.missions import Missions
from mishmish.runtime import Runtime
from mishmish.watches import CHECKS, HEARTBEAT, MISSIONS, Watches
from mishmish.work_service import WorkRequest
from mishmish.workspace import Workspace

from conftest import link
from test_delegation import world  # noqa: F401
from test_heartbeat import FakeAgent, add_checks, phone  # noqa: F401
from test_missions import asking
from test_mission_runs import DIAMOND, Crew, approved, crash, fails, repo, run, states, task  # noqa: F401
from test_watches import BACKUP, SITE, approved as watched, write


class Clock:
    """The time of day and the steady clock. A sleeping computer moves only the first."""

    def __init__(self):
        self.now, self.up = time.time(), 0.0

    def runs(self, seconds):
        self.now, self.up = self.now + seconds, self.up + seconds

    def sleeps(self, seconds):
        self.now += seconds

    def runtime(self, ws, agent=None, place="terminal", jobs=(CHECKS,), **more):
        return Runtime(ws, agent, place, jobs, clock=lambda: self.now, steady=lambda: self.up, **more)


@pytest.fixture
def clock():
    return Clock()


def outcomes(ws, watch):
    return [row["outcome"] for row in reversed(Watches(ws).runs(watch, 50))]


@pytest.fixture
def dead():
    """The number of a process that has ended."""
    child = subprocess.Popen([sys.executable, "-c", ""])
    child.wait()
    return child.pid


# ----------------------------------------------------------------------------- due times
def test_a_check_is_made_when_it_is_due_and_not_before(ws, clock):
    write(ws, "backup.db")
    watch, one = watched(ws, BACKUP), clock.runtime(ws)
    one.pulse(wait=True)
    clock.runs(59 * 60)
    one.pulse(wait=True)
    assert outcomes(ws, watch) == []
    clock.runs(61)
    for _ in range(3):
        one.pulse(wait=True)
    assert outcomes(ws, watch) == ["healthy"]
    clock.runs(3600)
    one.pulse(wait=True)
    assert outcomes(ws, watch) == ["healthy", "healthy"]


def test_closing_mishmish_does_not_start_the_wait_again(ws, clock):
    watch, first = watched(ws, BACKUP), clock.runtime(ws)
    first.pulse(wait=True)
    clock.runs(40 * 60)
    first.stop()
    clock.sleeps(25 * 60)
    clock.runtime(ws).pulse(wait=True)
    assert outcomes(ws, watch) == ["unhealthy"]


def test_two_windows_make_one_check_and_ask_once(ws, clock):
    agent = FakeAgent(ws)
    watch = watched(ws, SITE)
    chat, page = clock.runtime(ws, agent), clock.runtime(ws, agent, "dashboard")
    for _ in range(2):
        chat.pulse(wait=True)
        page.pulse(wait=True)
        clock.runs(3601)
    assert outcomes(ws, watch) == ["healthy"] and len(agent.runs) == 1
    assert Watches(ws).lease(CHECKS)["place"] == "terminal"


def test_a_late_holder_cannot_claim_and_one_due_time_is_one_run(ws, clock):
    watch, chat, page = watched(ws, BACKUP), clock.runtime(ws), clock.runtime(ws, place="dashboard")
    chat.pulse(wait=True)
    clock.runs(3590)
    chat.pulse(wait=True)
    page.pulse(wait=True)
    clock.runs(11)
    page.pulse(wait=True)
    assert outcomes(ws, watch) == []  # the chat may only be slow
    clock.runs(runtime.LOST)
    page.pulse(wait=True)
    assert outcomes(ws, watch) == ["unhealthy"] and Watches(ws).lease(CHECKS)["place"] == "dashboard"
    chat._checks()  # it wakes up in the middle of its work, sure that it still has the job
    clock.runs(3601)
    chat._checks()
    assert outcomes(ws, watch) == ["unhealthy"]


def test_a_process_that_ended_is_replaced_at_once_and_its_check_is_unknown(ws, clock, dead):
    watch, chat = watched(ws, SITE), clock.runtime(ws)
    chat.pulse(wait=True)
    clock.runs(3601)
    watches, schedule = Watches(ws), runtime.checks.schedule_of(ws, Watches(ws).get(watch)["definition"])
    assert watches.begin(watch, schedule, clock.now, holder=chat.holder)[0]
    with watches._db() as db:
        db.execute("UPDATE watch_runs SET runner = ?", (dead,))
        db.execute("UPDATE work_leases SET pid = ?", (dead,))
    agent = FakeAgent(ws)
    page = clock.runtime(ws, agent, "dashboard")
    page.pulse(wait=True)
    assert outcomes(ws, watch) == ["unknown"] and agent.runs == []  # nobody knows how far it got, so it isn't made twice
    clock.runs(3601)
    page.pulse(wait=True)
    assert outcomes(ws, watch) == ["unknown", "healthy"]


def test_after_a_sleep_the_process_that_had_the_job_keeps_it(ws, clock):
    watched(ws, BACKUP)
    chat, page = clock.runtime(ws), clock.runtime(ws, place="dashboard")
    chat.pulse(wait=True)
    page.pulse(wait=True)
    clock.sleeps(8 * 3600)
    page.pulse(wait=True)  # it wakes first, and the other looks eight hours late
    assert Watches(ws).lease(CHECKS)["place"] == "terminal"


# ----------------------------------------------------------------------------- what was missed
def test_a_night_asleep_is_made_up_for_once_and_says_what_was_missed(ws, clock, phone):  # noqa: F811
    ws.save_config({"telegram": {"notify_chat_ids": [42]}})
    ws.save_credentials(discord_webhook_url="")
    watch, one = watched(ws, BACKUP), clock.runtime(ws)
    one.pulse(wait=True)
    clock.sleeps(8 * 3600 + 60)
    late = watch_view.one(ws, asking(ws), watch, now=clock.now)
    assert late["overdue"] and late["runs"] == []
    for _ in range(3):
        one.pulse(wait=True)
    found = Watches(ws).runs(watch)
    assert [(row["outcome"], row["missed"]) for row in found] == [("unhealthy", 7)] and found[0]["missed_from"] < clock.now - 7 * 3600
    assert len([1 for _, text in phone.sent if "backup.db" in text]) == 1


def test_a_daily_check_missed_long_ago_is_noted_and_not_made(ws, clock):
    zone = runtime.checks.schedule_of(ws, BACKUP | {"timezone": "UTC"}).zone
    soon = zone.at(clock.now + 3600).strftime("%H:%M")  # approving uses the real time, so a fixed hour could already be over
    watch, one = watched(ws, {**BACKUP, "schedule": {"at": soon}, "timezone": "UTC"}), clock.runtime(ws)
    one.pulse(wait=True)
    clock.sleeps(14 * 3600)  # 13 hours after it was due
    one.pulse(wait=True)
    row = Watches(ws).runs(watch)[0]
    assert (row["outcome"], row["missed"]) == ("skipped", 1) and "Missed" in row["reason"]
    clock.sleeps(12 * 3600)  # an hour after the next one
    one.pulse(wait=True)
    assert outcomes(ws, watch) == ["skipped", "unhealthy"]


def test_months_away_do_not_count_forever(ws, clock):
    watch, one = watched(ws, {**BACKUP, "schedule": {"every": 1}}), clock.runtime(ws)
    one.pulse(wait=True)
    clock.sleeps(200 * 86400)
    one.pulse(wait=True)
    assert outcomes(ws, watch) == ["unhealthy"] and Watches(ws).state(watch)["next_due"] > clock.now


def test_a_new_timezone_moves_the_next_check(ws, clock):
    ws.save_config({"heartbeat": {"enabled": True, "timezone": "UTC", "active_hours": "00:00-23:59", "every_minutes": 600}})
    one = clock.runtime(ws)
    one.pulse(wait=True)
    before = Watches(ws).state(HEARTBEAT)["next_due"]
    ws.save_config({"heartbeat": {"timezone": "Asia/Tokyo", "every_minutes": 60}})
    one.pulse(wait=True)
    after = Watches(ws).state(HEARTBEAT)
    assert after["next_due"] < before and "Asia/Tokyo" in after["schedule"]


def test_what_came_due_while_it_was_off_is_not_missed(ws, clock):
    store, watch, one = Watches(ws), watched(ws, BACKUP), clock.runtime(ws)
    one.pulse(wait=True)
    store.change(asking(ws), watch, "pause", clock.now)
    clock.runs(5 * 3600)
    one.pulse(wait=True)
    store.change(asking(ws), watch, "resume", clock.now)
    one.pulse(wait=True)
    assert outcomes(ws, watch) == [] and Watches(ws).state(watch)["next_due"] > clock.now


def test_the_check_ins_run_through_the_same_clock(ws, clock):
    agent, seen = FakeAgent(ws, reply="Alert!"), []
    ws.save_config({"heartbeat": {"enabled": True, "notify": False, "every_minutes": 0, "active_hours": ""}})
    add_checks(ws, "x")
    one = clock.runtime(ws, agent, on_result=seen.append)
    one.pulse(wait=True)
    clock.runs(59)
    one.pulse(wait=True)
    assert seen == []  # never more often than every minute
    clock.runs(2)
    one.pulse(wait=True)
    assert [result.outcome for result in seen] == ["unhealthy"] and outcomes(ws, HEARTBEAT) == ["unhealthy"]
    ws.save_config({"heartbeat": {"enabled": False}})
    clock.runs(3600)
    one.pulse(wait=True)
    assert len(seen) == 1 and Watches(ws).state(HEARTBEAT)["next_due"] is None


def test_nothing_to_do_writes_nothing(ws, clock):
    one = clock.runtime(ws, jobs=(CHECKS, MISSIONS))
    one.pulse(wait=True)
    one.stop()
    assert not tasks.Tasks(ws).path.exists()


def test_a_check_that_hangs_keeps_the_job_and_leaves_missions_free(ws, clock):
    release, agent = threading.Event(), FakeAgent(ws)
    answer = agent.run
    agent.run = lambda *a, **k: (release.wait(20), answer(*a, **k))[1]
    watch, one = watched(ws, SITE), clock.runtime(ws, agent, jobs=(CHECKS, MISSIONS))
    one.pulse(wait=True)
    clock.runs(3601)
    try:
        one.pulse()
        for _ in range(3):
            clock.runs(runtime.LOST)
            one.pulse()
        assert not clock.runtime(ws, agent, "dashboard").hold(Workspace(ws.root), CHECKS)
    finally:
        release.set()
    one.pulse(wait=True)
    assert outcomes(ws, watch) == ["healthy"]


# ----------------------------------------------------------------------------- missions that go on
def background(repo, clock, crew):  # noqa: F811
    agent = FakeAgent(repo)
    agent.helper_factory, agent.router = crew, None
    return clock.runtime(repo, agent, "serve", (CHECKS, MISSIONS))


def cut_off(repo, mission, crew):  # noqa: F811
    """The terminal closes just after the first task, before the next one."""
    with pytest.MonkeyPatch.context() as patched:
        real = Missions.steps

        def closes(self, current):
            found = real(self, current)
            if any(step["state"] == "completed" for step in found):
                raise KeyboardInterrupt
            return found
        patched.setattr(Missions, "steps", closes)
        with pytest.raises(KeyboardInterrupt):
            run(repo, mission, crew)


def state(repo, mission):  # noqa: F811
    return Missions(repo).progress(asking(repo), mission)


def test_a_mission_goes_on_after_its_terminal_closed(repo, clock):  # noqa: F811
    crew, mission = Crew(), approved(repo, *DIAMOND)
    cut_off(repo, mission, crew)
    assert crew.ran == ["top"] and state(repo, mission)["state"] == "interrupted"
    background(repo, clock, crew).pulse(wait=True)
    assert state(repo, mission)["state"] == "completed" and sorted(crew.ran) == ["join", "left", "right", "top"]


def test_a_chat_or_the_page_never_goes_on_with_a_mission(repo, clock):  # noqa: F811
    crew, mission = Crew(), approved(repo, *DIAMOND)
    cut_off(repo, mission, crew)
    agent = FakeAgent(repo)
    agent.helper_factory, agent.router = crew, None
    clock.runtime(repo, agent).pulse(wait=True)
    assert crew.ran == ["top"]


def test_what_was_not_started_stays_that_way(repo, clock):  # noqa: F811
    crew, waiting = Crew(), approved(repo, *DIAMOND)
    stopped, paused = approved(repo, *DIAMOND), approved(repo, *DIAMOND)
    for mission, operation in ((stopped, "stop"), (paused, "pause")):
        cut_off(repo, mission, crew)
        Missions(repo).control(asking(repo), mission, operation)
    before = list(crew.ran)
    background(repo, clock, crew).pulse(wait=True)
    assert crew.ran == before
    assert [state(repo, name)["state"] for name in (waiting, stopped, paused)] == ["draft", "stopped", "paused"]


def test_an_attempt_that_was_cut_off_is_never_made_again(repo, clock):  # noqa: F811
    def killed(folder, stop_check):
        raise KeyboardInterrupt

    crew, mission = Crew(left=killed), approved(repo, *DIAMOND)
    with pytest.raises(KeyboardInterrupt):
        run(repo, mission, crew)
    crash(repo, mission, "left")
    del crew.acts["left"]
    one = background(repo, clock, crew)
    for _ in range(4):
        one.pulse(wait=True)
        clock.runs(86400)
    assert crew.ran.count("left") == 1 and "right" in crew.ran and state(repo, mission)["state"] == "blocked"


def refused(repo, mission, name, clock):  # noqa: F811
    """As if the worker's account had refused every attempt so far."""
    store = Missions(repo).store
    task_id = next(step["task"] for step in state(repo, mission)["steps"] if step["id"] == name)
    with store._db() as db:
        db.execute("UPDATE runs SET state = 'waiting for quota', ended_at = ? WHERE task = ?", (clock.now, task_id))
        db.execute("UPDATE tasks SET state = 'waiting for quota', reason = 'limit' WHERE id = ?", (task_id,))
    return task_id


def test_a_quota_that_is_back_lets_it_go_on_after_a_growing_wait(repo, clock, monkeypatch):  # noqa: F811
    crew, mission = Crew(top=fails), approved(repo, *DIAMOND)
    assert run(repo, mission, crew)["state"] == "blocked"
    refused(repo, mission, "top", clock)
    del crew.acts["top"]
    one = background(repo, clock, crew)
    monkeypatch.setattr("mishmish.runtime.MissionRunner", lambda ws, **k: MissionRunnerAt(ws, clock, **k))
    clock.runs(14 * 60)
    one.pulse(wait=True)
    assert crew.ran == ["top"]
    health = brains.health
    monkeypatch.setattr(brains, "health", lambda *a, **k: brains.Health("cooling", "5h limit reached"))
    clock.runs(2 * 60)
    one.pulse(wait=True)
    assert crew.ran == ["top"]  # still out
    monkeypatch.setattr(brains, "health", health)
    one.pulse(wait=True)
    assert state(repo, mission)["state"] == "completed" and state(repo, mission)["spent"]["attempts"] == 5


def MissionRunnerAt(ws, clock, **more):
    from mishmish.mission_runner import MissionRunner
    return MissionRunner(ws, clock=lambda: clock.now, **more)


@pytest.mark.parametrize("limits, other", [({"stop_when": ["task failed"]}, None), ({"budget": {"attempts": 1, "minutes": 60}}, None),
                                           ({"stop_when": ["approval needed"]}, "other"), ({}, "failed")])
def test_a_quota_never_overrides_your_limits_or_rules(repo, clock, monkeypatch, limits, other):  # noqa: F811
    steps = (task("top"),) if other is None else (task("top"), task("other"))
    crew, mission = Crew(top=fails, other=fails), approved(repo, *steps, **limits)
    run(repo, mission, crew)
    refused(repo, mission, "top", clock)
    if other == "failed":  # the failed one waits for you, and is left alone
        del crew.acts["top"]
    clock.runs(86400)
    before = list(crew.ran)
    monkeypatch.setattr("mishmish.runtime.MissionRunner", lambda ws, **k: MissionRunnerAt(ws, clock, **k))
    background(repo, clock, crew).pulse(wait=True)
    assert crew.ran == before + (["top"] if other == "failed" else [])


def test_the_second_refusal_in_a_row_waits_longer(repo, clock):  # noqa: F811
    crew, mission = Crew(top=fails), approved(repo, task("top"))
    run(repo, mission, crew)
    run(repo, mission, crew)
    refused(repo, mission, "top", clock)
    runner = MissionRunnerAt(repo, clock)
    clock.runs(16 * 60)
    assert not runner.may_continue(mission)
    clock.runs(15 * 60)
    assert runner.may_continue(mission)


def test_a_worker_that_still_runs_is_left_alone(repo, clock):  # noqa: F811
    def killed(folder, stop_check):
        raise KeyboardInterrupt

    crew, mission = Crew(top=killed), approved(repo, *DIAMOND, task("other"))
    with pytest.raises(KeyboardInterrupt):
        run(repo, mission, crew)
    top = crash(repo, mission, "top")
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        with Missions(repo).store._db() as db:
            db.execute("UPDATE runs SET child = ? WHERE task = ?", (child.pid, top))
        background(repo, clock, crew).pulse(wait=True)
        assert crew.ran == ["top"] and state(repo, mission)["state"] == "interrupted"
    finally:
        child.kill()
        child.wait()


def test_a_deadline_that_passed_overnight_is_kept(repo, clock, monkeypatch):  # noqa: F811
    crew, mission = Crew(), approved(repo, *DIAMOND, deadline="2099-01-01T00:00:00+00:00")
    cut_off(repo, mission, crew)
    monkeypatch.setattr(budgets, "now", lambda: 4102444800.0)
    background(repo, clock, crew).pulse(wait=True)
    assert crew.ran == ["top"] and state(repo, mission)["state"] == "blocked"


# ----------------------------------------------------------------------------- what you are told and shown
@pytest.fixture
def owner_phone(repo, phone):  # noqa: F811
    link(repo, person=7)
    repo.save_config({"telegram": {"enabled": True, "notify_chat_ids": []}})
    repo.save_credentials(discord_webhook_url="")
    return phone


def settled():
    for thread in threading.enumerate():
        if thread.name in ("mishmish-notice", "mishmish-messages"):
            thread.join(5)


def missions_told(phone):  # noqa: F811
    settled()
    return [text for _, text in phone.sent if "mission" in text]


@pytest.mark.parametrize("steps, acts, said", [
    ((task("top", checks=["exit 0"]),), {}, "is done"), ((task("top"),), {}, "needs your review"), ((task("top"),), {"top": fails}, "is blocked"),
    ((task("top"), task("ship", "top", strategy="decision")), {}, "needs your decision")])
def test_the_owner_hears_once_how_a_mission_ended(repo, owner_phone, steps, acts, said):  # noqa: F811
    actions = ["read", "change", "check"]
    mission = approved(repo, *steps, actions=actions)
    run(repo, mission, Crew(**acts))
    told = missions_told(owner_phone)
    assert len(told) == 1 and said in told[0] and f"/mission status {mission}" in told[0] and owner_phone.sent[0][0] == "7"


def test_a_pause_a_stop_and_a_chat_that_gets_the_answer_need_no_message(repo, owner_phone):  # noqa: F811
    mission = approved(repo, *DIAMOND)
    run(repo, mission, Crew(top=lambda folder, stop: Missions(repo).control(asking(repo), mission, "stop") and None))
    chat = WorkRequest("resume", repo.root, "telegram", "telegram-7", True, person="7")
    run(repo, approved(repo, task("one")), Crew(), chat)
    assert missions_told(owner_phone) == []


def test_a_message_about_a_mission_that_moved_on_is_not_sent(repo, owner_phone):  # noqa: F811
    owner_phone.down = {"7"}
    crew, mission = Crew(top=fails), approved(repo, task("top"))
    run(repo, mission, crew)
    settled()
    Missions(repo).control(asking(repo), mission, "stop")
    owner_phone.down = set()
    notices.flush(Workspace(repo.root), now=time.time() + 61)
    assert missions_told(owner_phone) == []


def test_a_night_with_a_closed_window_a_quota_and_a_sleep(repo, clock, owner_phone, monkeypatch):  # noqa: F811
    """The whole section at once: what ran, what was missed, and one message for each thing worth knowing."""
    monkeypatch.setattr("mishmish.runtime.MissionRunner", lambda ws, **k: MissionRunnerAt(ws, clock, **k))
    write(repo, "backup.db")
    watch = watched(repo, {**BACKUP, "tell": "owner"})
    crew, mission = Crew(right=fails), approved(repo, *DIAMOND)
    cut_off(repo, mission, crew)
    served = background(repo, clock, crew)
    served.pulse(wait=True)
    refused(repo, mission, "right", clock)
    owner_phone.sent.clear()
    limited = brains.Health("cooling", "5h limit reached")
    healthy = brains.health
    monkeypatch.setattr(brains, "health", lambda *a, **k: limited)
    clock.runs(3601)
    served.pulse(wait=True)
    assert crew.ran == ["top", "left", "right"] and outcomes(repo, watch) == ["healthy"]

    clock.sleeps(6 * 3600)
    (repo.project_root / "backup.db").unlink()
    monkeypatch.setattr(brains, "health", healthy)
    del crew.acts["right"]
    for _ in range(3):
        served.pulse(wait=True)
    assert state(repo, mission)["state"] == "completed" and [crew.ran.count(name) for name in ("top", "left", "right", "join")] == [1, 1, 2, 1]
    found = watch_view.one(repo, asking(repo), watch, now=clock.now)
    assert [run["outcome"] for run in found["runs"]] == ["unhealthy", "healthy"] and "5 missed since" in found["runs"][0]["missed"]
    assert "5 missed since" in watch_view.text(found) and "mishmish serve" in watch_view.text(found)
    assert len(missions_told(owner_phone)) == 1 and len([1 for _, text in owner_phone.sent if "backup.db" in text]) == 1


def test_waiting_for_a_quota_is_told_once(repo, clock, owner_phone):  # noqa: F811
    mission = approved(repo, task("top"))
    runner = MissionRunnerAt(repo, clock, helper_factory=Crew(top=fails))
    runner.run(asking(repo), mission)
    refused(repo, mission, "top", clock)
    first = runner._news(mission, "blocked", "limit, back at 10:00")
    runner.run(asking(repo), mission)
    refused(repo, mission, "top", clock)
    again = runner._news(mission, "blocked", "limit, back at 15:00")
    assert first[0] == again[0] and "subscription limit" in first[1]


def test_what_makes_the_checks_is_shown_and_nothing_is_said_so(ws, clock):
    watch = watched(ws, BACKUP)
    assert "Nothing makes the checks now" in watch_view.command(ws, asking(ws), "list")
    one = clock.runtime(ws, place="dashboard")
    one.pulse(wait=True)
    assert "by an open dashboard" in watch_view.command(ws, asking(ws), "status", watch)
    one.stop()
    assert watch_view.overview(ws, asking(ws))["by"] == ""
    assert "unhealthy" in watch_view.command(ws, asking(ws), "run", watch)  # by hand it works without any of that


def test_a_waiting_approval_is_shown_and_not_granted(repo):  # noqa: F811
    store = tasks.Tasks(repo)
    made, _ = store.create("Change it")
    number = store.claim(made, "codex", "default", None, "careful")[0]
    with store._db() as db:
        db.execute("""INSERT INTO work_approvals (id, project, task, attempt, action, scope, summary, expires, state)
                      VALUES ('aaaaaaaaaa', ?, ?, ?, '', '', 'run make release', ?, 'pending')""",
                   (str(repo.root), made, number, time.time() + 600))
    assert "run make release" in watch_view.command(repo, asking(repo), "list")
    assert [item["task"] for item in watch_view.overview(repo, asking(repo))["approvals"]] == [made]
    assert store.pending_approvals(made, number) == ["aaaaaaaaaa"]
