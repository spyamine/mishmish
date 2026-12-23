"""Running an approved mission: order, results passed on, failures, pausing, stopping and restarts. Fake workers only."""

import os
import subprocess
import sys

import pytest

from mishmish import budgets, missions, tasks, work_view
from mishmish.mission_runner import MissionRunner
from mishmish.missions import MissionError, Missions
from mishmish.work_service import WorkRefused, WorkRequest, WorkService

from test_delegation import Helper, _committed_project, world  # noqa: F401
from test_missions import asking, without_budgets


def task(name, *after, strategy="worktree", **fields):
    program = {} if strategy == "decision" else {"program": "codex"}
    return {"id": name, "goal": f"Do <{name}>", "strategy": strategy, "after": list(after), **program, **fields}


DIAMOND = (task("top"), task("left", "top"), task("right", "top"), task("join", "left", "right"))


class Crew:
    """One fake worker per attempt. Each writes a file named after its task, unless the test says otherwise."""

    def __init__(self, **acts):
        self.acts, self.ran, self.seen, self.prompts = acts, [], {}, {}

    def __call__(self, ws, spec, stop_check):
        crew = self

        class Worker(Helper):
            def run_turn(self, prompt, state, channel, emit):
                name = prompt.split("Do <", 1)[1].split(">", 1)[0]
                crew.ran.append(name)
                crew.prompts[name] = prompt
                crew.seen[name] = sorted(path.name for path in self.cwd.iterdir() if not path.name.startswith("."))
                act = crew.acts.get(name)
                if act:
                    return act(self.cwd, stop_check) or "Done."
                (self.cwd / f"{name}.txt").write_text(name, encoding="utf-8")
                return f"Finished {name}."

        return Worker()


@pytest.fixture
def repo(world, ws):  # noqa: F811
    _committed_project(ws)
    return ws


def approved(ws, *steps, **fields):
    plan = {"objective": "Ship it", "criteria": ["It works"], "tasks": list(steps), "actions": ["read", "change", "check"],
            "budget": {"attempts": 20, "minutes": 60}, **fields}
    store = Missions(ws)
    mission = store.define(asking(ws), plan)
    store.approve(asking(ws), mission, store.preview(asking(ws), mission)["token"])
    return mission


def run(ws, mission, crew, request=None):
    return MissionRunner(ws, helper_factory=crew).run(request or asking(ws), mission)


def states(found):
    return {step["id"]: step["state"] for step in found["steps"]}


def reason(found, name):
    return next(step["reason"] for step in found["steps"] if step["id"] == name)


def fails(folder, stop_check):
    (folder / "partial.txt").write_text("half", encoding="utf-8")
    raise RuntimeError("the worker broke")


def crash(ws, mission, name):
    """Leave the records as a killed process would: still running, and owned by a process that is gone."""
    gone = subprocess.Popen([sys.executable, "-c", ""])
    gone.wait()
    store = Missions(ws).store
    with store._db() as db:
        linked = db.execute("SELECT task FROM mission_steps WHERE mission = ? AND step = ?", (mission, name)).fetchone()["task"]
        db.execute("UPDATE missions SET state = 'running', runner = ? WHERE id = ?", (gone.pid, mission))
        db.execute("UPDATE runs SET state = 'running', owner = ? WHERE task = ?", (gone.pid, linked))
        db.execute("UPDATE tasks SET state = 'running' WHERE id = ?", (linked,))
    return linked


# ----------------------------------------------------------------------------- order and results
def test_a_diamond_runs_each_task_once_and_the_last_waits_for_both(repo):
    crew = Crew()
    mission = approved(repo, *reversed(DIAMOND))  # the order written down is not the order of the dependencies
    found = run(repo, mission, crew)

    assert crew.ran == ["top", "right", "left", "join"]  # ready tasks go in the order of the plan
    assert found["state"] == "completed" and set(states(found).values()) == {"completed"}
    assert crew.seen["left"] == ["top.txt", "tracked.txt"]
    assert crew.seen["join"] == ["left.txt", "right.txt", "top.txt", "tracked.txt"]
    assert sorted(path.name for path in repo.project_root.iterdir() if not path.name.startswith(".")) == ["tracked.txt"]
    assert run(repo, mission, crew)["state"] == "completed" and len(crew.ran) == 4


def test_a_review_after_a_change_reads_that_change_and_the_next_worker_gets_the_report(repo):
    crew = Crew(look=lambda folder, stop: "The version is missing in setup.")
    mission = approved(repo, task("change"), task("look", "change", strategy="review"), task("fix", "look"))
    text = missions.preview_text(Missions(repo).preview(asking(repo), mission))
    assert "reads a copy with the changes made before it" in text and "starts with the changes made before it" in text

    assert run(repo, mission, crew)["state"] == "completed"
    assert crew.seen["look"] == crew.seen["fix"] == ["change.txt", "tracked.txt"]
    assert "The version is missing in setup." in crew.prompts["fix"] and "Ship it" in crew.prompts["fix"]


def test_reviews_run_without_git(world, ws):  # noqa: F811
    (ws.project_root / "notes.md").write_text("hello", encoding="utf-8")
    crew = Crew(first=lambda folder, stop: "Read it.", second=lambda folder, stop: "Read it too.")
    mission = approved(ws, task("first", strategy="review"), task("second", "first", strategy="review"))
    assert run(ws, mission, crew)["state"] == "completed" and "notes.md" in crew.seen["second"]


def test_results_that_do_not_fit_together_block_the_task_that_needs_both(repo):
    def writes(text):
        return lambda folder, stop: (folder / "tracked.txt").write_text(text, encoding="utf-8") and None

    crew = Crew(left=writes("left\n"), right=writes("right\n"))
    mission = approved(repo, *DIAMOND)
    found = run(repo, mission, crew)
    assert found["state"] == "blocked" and "join" not in crew.ran
    assert "tracked.txt" in reason(found, "join")

    store = Missions(repo).store
    right = next(step["task"] for step in found["steps"] if step["id"] == "right")
    (store.worktree(right) / "tracked.txt").write_text("left\n", encoding="utf-8")  # the owner settles it by hand
    assert run(repo, mission, crew)["state"] == "completed" and crew.ran.count("join") == 1
    assert [path.name for path in store.root.iterdir() if path.name.startswith("merge")] == []


def test_files_changed_since_their_check_are_not_passed_on(repo):
    check = f'"{sys.executable}" -c "import pathlib; pathlib.Path(\'first.txt\').read_text()"'
    crew = Crew(second=fails)
    mission = approved(repo, task("first", checks=[check]), task("pause", "first", strategy="decision"),
                       task("second", "pause"))
    found = run(repo, mission, crew)
    assert found["state"] == "waiting"
    first = found["steps"][0]["task"]
    (Missions(repo).store.worktree(first) / "first.txt").write_text("edited", encoding="utf-8")
    Missions(repo).decide(asking(repo), mission, "pause", True)
    found = run(repo, mission, crew)
    assert found["state"] == "blocked" and f"/delegate check {first}" in reason(found, "second") and crew.ran == ["first"]


# ----------------------------------------------------------------------------- failures
def test_a_failure_blocks_what_depends_on_it_with_the_reason_and_the_rest_goes_on(repo):
    crew = Crew(left=fails)
    mission = approved(repo, *DIAMOND, task("after", "join"))
    found = run(repo, mission, crew)

    assert crew.ran == ["top", "left", "right"]  # no retry by itself
    assert states(found) == {"top": "completed", "left": "failed", "right": "completed", "join": "blocked", "after": "blocked"}
    assert found["state"] == "blocked" and "left" in found["reason"]
    assert "left" in reason(found, "join") and "the worker broke" in reason(found, "after")

    left = next(step["task"] for step in found["steps"] if step["id"] == "left")
    assert (Missions(repo).store.worktree(left) / "partial.txt").is_file()
    del crew.acts["left"]
    assert run(repo, mission, crew)["state"] == "completed"  # the owner starting it again is the retry
    assert crew.ran == ["top", "left", "right", "left", "join", "after"]


def test_a_mission_set_to_stop_at_a_failure_starts_nothing_more(repo):
    crew = Crew(left=fails)
    found = run(repo, approved(repo, *DIAMOND, stop_when=["task failed"]), crew)
    assert crew.ran == ["top", "left"] and found["state"] == "blocked" and "left" in found["reason"]


def test_a_stop_at_a_failure_survives_a_crash_until_the_owner_resumes(repo, monkeypatch):
    mission = approved(repo, task("one"), task("two"), stop_when=["task failed"])
    steps = Missions.steps

    def dies(self, current):
        found = steps(self, current)
        if any(step["state"] == "failed" for step in found):
            raise KeyboardInterrupt  # Mishmish ends before it can act on the failure
        return found

    with monkeypatch.context() as patched:
        patched.setattr(Missions, "steps", dies)
        with pytest.raises(KeyboardInterrupt):
            run(repo, mission, Crew(one=fails))
    crew = Crew()
    found = run(repo, mission, crew, WorkRequest.scheduled(repo.root, "resume"))
    assert crew.ran == [] and found["state"] == "blocked" and "stops there" in found["reason"]
    assert run(repo, mission, crew)["state"] == "completed" and crew.ran == ["one", "two"]


def test_a_failing_check_keeps_the_next_task_from_starting(repo):
    crew = Crew()
    found = run(repo, approved(repo, task("first", checks=["exit 3"]), task("second", "first")), crew)
    assert crew.ran == ["first"] and states(found) == {"first": "failed", "second": "blocked"}


def test_a_worker_that_is_no_longer_allowed_blocks_its_task_and_says_why(repo):
    mission, crew = approved(repo, *DIAMOND), Crew()
    repo.save_config({"brains": {"blocked": ["codex"]}})
    found = run(repo, mission, crew)
    assert found["state"] == "blocked" and crew.ran == [] and "blocked in this project" in reason(found, "top")


# ----------------------------------------------------------------------------- pausing, stopping, limits
def test_stopping_ends_the_worker_and_starts_nothing_until_the_owner_resumes(repo):
    mission = approved(repo, *DIAMOND)

    def stopped_meanwhile(folder, stop_check):
        (folder / "partial.txt").write_text("half", encoding="utf-8")
        Missions(repo).control(asking(repo), mission, "stop")
        assert stop_check()

    crew = Crew(left=stopped_meanwhile)
    found = run(repo, mission, crew)
    assert crew.ran == ["top", "left"] and found["state"] == "stopped"
    left = next(step["task"] for step in found["steps"] if step["id"] == "left")
    assert work_view.details(Missions(repo).store, left)["state"] == "stopped"

    with pytest.raises(MissionError, match="resume"):
        run(repo, mission, crew, WorkRequest.scheduled(repo.root, "resume"))
    del crew.acts["left"]
    assert run(repo, mission, crew)["state"] == "completed"
    assert "partial.txt" in crew.seen["join"] and crew.ran.count("top") == 1


def test_pausing_lets_the_current_task_finish(repo):
    mission = approved(repo, *DIAMOND)

    def paused_meanwhile(folder, stop_check):
        Missions(repo).control(asking(repo), mission, "pause")
        assert not stop_check()

    crew = Crew(left=paused_meanwhile)
    found = run(repo, mission, crew)
    assert found["state"] == "paused" and states(found)["left"] == "completed" and crew.ran == ["top", "left"]
    assert run(repo, mission, crew)["state"] == "completed" and crew.ran == ["top", "left", "right", "join"]


def test_a_stop_that_arrives_just_before_a_claim_wins(repo, monkeypatch):
    mission, accept = approved(repo, *DIAMOND), WorkService.accept

    def late(self, request):
        accepted = accept(self, request)
        Missions(repo).control(asking(repo), mission, "stop")
        return accepted

    monkeypatch.setattr(WorkService, "accept", late)
    crew = Crew()
    assert run(repo, mission, crew)["state"] == "stopped" and crew.ran == []
    with Missions(repo).store._db() as db:
        assert db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0


def test_a_passed_deadline_starts_nothing_more(repo, monkeypatch):
    mission = approved(repo, *DIAMOND, deadline="2999-01-01T00:00:00Z")

    def late(folder, stop_check):
        monkeypatch.setattr(budgets, "now", lambda: 1e12)

    crew = Crew(top=late)
    found = run(repo, mission, crew)
    assert crew.ran == ["top"] and found["state"] == "blocked" and "deadline" in found["reason"]


def test_a_mission_can_stop_when_a_worker_needs_an_approval(repo):
    mission = approved(repo, *DIAMOND, stop_when=["approval needed"])

    def asks(folder, stop_check):
        store = Missions(repo).store
        with store._db() as db:
            number = db.execute("SELECT MAX(number) FROM runs").fetchone()[0]
            name = db.execute("SELECT task FROM runs WHERE number = ?", (number,)).fetchone()[0]
            db.execute("""INSERT INTO work_approvals (id, project, task, attempt, action, scope, summary, expires, state)
                          VALUES ('aaaaaaaaaa', '', ?, ?, '', '', 'Write', 9999999999, 'pending')""", (name, number))
        assert stop_check()

    found = run(repo, mission, Crew(top=asks))
    assert found["state"] == "blocked" and "approval" in found["reason"] and states(found)["top"] == "failed"


# ----------------------------------------------------------------------------- decisions
def test_a_decision_waits_for_its_turn_and_for_the_owner(repo, monkeypatch):
    mission, crew = approved(repo, task("work"), task("publish", "work", strategy="decision"), task("thanks", "publish")), Crew()
    store = Missions(repo)
    with pytest.raises(MissionError, match="work"):
        store.decide(asking(repo), mission, "publish", True)
    found = run(repo, mission, crew)
    assert found["state"] == "waiting" and states(found)["publish"] == "needs you" and crew.ran == ["work"]

    with pytest.raises(WorkRefused):
        store.decide(WorkRequest.scheduled(repo.root, "accept"), mission, "publish", True)
    monkeypatch.setenv("MISHMISH_TURN", "1")
    with pytest.raises(WorkRefused):
        store.decide(asking(repo), mission, "publish", True)
    monkeypatch.delenv("MISHMISH_TURN")

    store.decide(asking(repo), mission, "publish", False)
    found = run(repo, mission, crew)
    assert found["state"] == "blocked" and "You said no" in reason(found, "thanks")
    store.decide(asking(repo), mission, "publish", True)
    with pytest.raises(MissionError, match="already"):
        store.decide(asking(repo), mission, "publish", False)
    assert run(repo, mission, crew)["state"] == "completed" and crew.ran == ["work", "thanks"]


def failed_later(ws, mission, name):
    """Its files are edited once the mission is over, and then its check is run again."""
    store = Missions(ws).store
    with store._db() as db:
        linked = db.execute("SELECT task FROM mission_steps WHERE mission = ? AND step = ?", (mission, name)).fetchone()["task"]
    (store.worktree(linked) / f"{name}.txt").write_text("broken", encoding="utf-8")
    WorkService(ws).decide(WorkRequest("check", ws.root, "cli", "cli", True, task_id=linked, attempt=store.get(linked)[1]["number"]))
    return linked


ONE = task("one", checks=[f'"{sys.executable}" -c "assert open(\'one.txt\').read() != \'broken\'"'])


@pytest.mark.parametrize("by_hand", [False, True])
def test_redoing_a_task_also_redoes_what_used_its_earlier_result(repo, by_hand):
    mission = approved(repo, ONE, task("other"), task("ask", "one", strategy="decision"), task("two", "ask"), task("three", "two"))
    run(repo, mission, Crew())
    store = Missions(repo)
    store.decide(asking(repo), mission, "ask", True)
    found = run(repo, mission, Crew())
    assert found["state"] == "completed" and found["spent"]["attempts"] == 4
    before = {step["id"]: step["task"] for step in found["steps"]}

    one = failed_later(repo, mission, "one")
    found = store.progress(asking(repo), mission)
    assert found["state"] == "blocked" and "ask, two, three" in found["reason"] and "other" not in found["reason"]

    def again(folder, stop_check):
        (folder / "one.txt").write_text("second", encoding="utf-8")

    crew = Crew(one=again)
    if by_hand:
        service = WorkService(repo)
        service.dispatch(service.accept(WorkRequest("resume", repo.root, "cli", "cli", True, task_id=one)), helper_factory=crew)
        found = store.progress(asking(repo), mission)
        assert found["state"] == "blocked" and "ask, two, three" in found["reason"]
    found = run(repo, mission, crew)
    assert crew.ran == ["one"] and found["state"] == "waiting" and states(found)["ask"] == "needs you"  # your yes was for the old result

    store.decide(asking(repo), mission, "ask", True)
    found = run(repo, mission, crew)
    assert found["state"] == "completed" and crew.ran == ["one", "two", "three"]
    now = {step["id"]: step["task"] for step in found["steps"]}
    assert (now["one"], now["other"]) == (before["one"], before["other"]) and now["two"] != before["two"]
    assert (store.store.worktree(now["three"]) / "one.txt").read_text(encoding="utf-8") == "second"
    assert store.store.worktree(before["two"]).is_dir()  # the earlier result stays
    assert found["spent"]["attempts"] == 7  # and what it cost still counts


def test_a_task_is_not_redone_while_another_works_from_its_result(repo):
    mission = approved(repo, ONE, task("two", "one"))
    run(repo, mission, Crew())
    failed_later(repo, mission, "one")
    store = Missions(repo).store
    with store._db() as db:
        two = db.execute("SELECT task FROM mission_steps WHERE mission = ? AND step = 'two'", (mission,)).fetchone()["task"]
        db.execute("UPDATE runs SET state = 'running', owner = ? WHERE task = ?", (os.getpid(), two))
    one = next(step["task"] for step in Missions(repo).progress(asking(repo), mission)["steps"] if step["id"] == "one")
    with pytest.raises(tasks.TaskError, match="'two'"):
        store.claim(one, "codex", "default", None, "careful")


# ----------------------------------------------------------------------------- restarts
def test_a_restart_keeps_what_was_done_and_never_repeats_uncertain_work(repo):
    def killed(folder, stop_check):
        (folder / "partial.txt").write_text("half", encoding="utf-8")
        raise KeyboardInterrupt

    crew, mission = Crew(left=killed), approved(repo, *DIAMOND)
    with pytest.raises(KeyboardInterrupt):
        run(repo, mission, crew)
    left = crash(repo, mission, "left")
    assert Missions(repo).progress(asking(repo), mission)["state"] == "interrupted"

    del crew.acts["left"]
    found = run(repo, mission, crew, WorkRequest.scheduled(repo.root, "resume"))
    assert crew.ran == ["top", "left", "right"] and states(found)["top"] == "completed"
    number = work_view.details(Missions(repo).store, left)["run"]
    assert found["state"] == "blocked" and f"reviewed {number}" in reason(found, "left")  # the same rule as any other task

    WorkService(repo).submit(WorkRequest("resume", repo.root, "cli", "cli", True, task_id=left, attempt=number, program="codex"),
                             helper_factory=crew)
    assert run(repo, mission, crew)["state"] == "completed"
    assert "partial.txt" in crew.seen["join"] and (crew.ran.count("top"), crew.ran.count("join")) == (1, 1)


@pytest.mark.parametrize("operation, state", [("stop", "stopped"), ("pause", "paused")])
def test_a_stop_survives_a_crash_that_came_before_it_was_obeyed(repo, operation, state):
    def killed(folder, stop_check):
        raise KeyboardInterrupt

    crew, mission = Crew(top=killed), approved(repo, *DIAMOND, task("other"))
    with pytest.raises(KeyboardInterrupt):
        run(repo, mission, crew)
    crash(repo, mission, "top")
    with Missions(repo).store._db() as db:
        db.execute("UPDATE missions SET wanted = ? WHERE id = ?", (operation, mission))

    assert Missions(repo).progress(asking(repo), mission)["state"] == state
    with pytest.raises(MissionError, match="Only the owner"):
        run(repo, mission, crew, WorkRequest.scheduled(repo.root, "resume"))
    assert crew.ran == ["top"]
    run(repo, mission, crew)  # the owner resuming is what takes it back
    assert crew.ran == ["top", "other"]


def test_a_worker_that_outlived_its_mishmish_holds_the_mission(repo):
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
        found = run(repo, mission, crew)
        assert crew.ran == ["top"] and found["state"] == "blocked" and states(found)["top"] == "running"
    finally:
        child.kill()
        child.wait()


def test_only_one_process_runs_a_mission(repo):
    mission = approved(repo, *DIAMOND)

    def again(folder, stop_check):
        with pytest.raises(MissionError, match="already running"):
            run(repo, mission, Crew())

    assert run(repo, mission, Crew(top=again))["state"] == "completed"


# ----------------------------------------------------------------------------- who, and with which permissions
def test_nothing_runs_without_the_owners_approval_of_this_version(repo, monkeypatch):
    store, crew = Missions(repo), Crew()
    plan = {"objective": "Ship", "criteria": ["ok"], "tasks": [task("top")], "actions": ["read", "change"],
            "budget": {"attempts": 1, "minutes": 1}}
    draft = store.define(asking(repo), plan)
    with pytest.raises(MissionError, match="approve"):
        run(repo, draft, crew)
    mission = approved(repo, *DIAMOND)
    store.edit(asking(repo), mission, plan, 1)
    with pytest.raises(MissionError, match="approve"):
        run(repo, mission, crew)

    mission = approved(repo, *DIAMOND)
    monkeypatch.setenv("MISHMISH_TURN", "1")
    for ask in (lambda: run(repo, mission, crew), lambda: run(repo, mission, crew, WorkRequest.scheduled(repo.root, "resume"))):
        with pytest.raises(WorkRefused):
            ask()
    monkeypatch.delenv("MISHMISH_TURN")
    with pytest.raises(WorkRefused):
        run(repo, mission, crew, asking(repo, private=False))
    with pytest.raises(MissionError, match="owner"):
        run(repo, mission, crew, WorkRequest.scheduled(repo.root, "resume"))  # it continues a mission, never starts one
    assert crew.ran == []


def test_a_started_mission_keeps_the_plan_that_was_approved(repo):
    mission = approved(repo, *DIAMOND)
    assert run(repo, mission, Crew(top=fails))["state"] == "blocked"
    other = {"objective": "Else", "criteria": ["ok"], "tasks": [task("top")], "actions": ["read", "change"],
             "budget": {"attempts": 1, "minutes": 1}}
    with pytest.raises(MissionError, match="started"):
        Missions(repo).edit(asking(repo), mission, other, 1)


def test_a_checkout_swapped_for_another_repository_is_not_passed_on(repo, tmp_path):
    mission = approved(repo, task("first"), task("ok", "first", strategy="decision"), task("second", "ok"))
    crew = Crew()
    folder = Missions(repo).store.worktree(run(repo, mission, crew)["steps"][0]["task"])
    other = tmp_path / "other"
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    (folder / ".git").unlink()  # git hides it on Windows, which refuses to write over a hidden file
    (folder / ".git").write_text(f"gitdir: {other / '.git'}\n", encoding="utf-8")
    Missions(repo).decide(asking(repo), mission, "ok", True)
    found = run(repo, mission, crew)
    assert states(found)["second"] == "failed" and crew.ran == ["first"]


def test_the_approved_permissions_hold_after_settings_are_loosened(repo):
    repo.save_config({"safety": {"channels": {"scheduled": "strict"}}})
    mission = approved(repo, task("top"))
    repo.save_config({"safety": {"channels": {"scheduled": "careful"}}})
    found = run(repo, mission, Crew())
    with Missions(repo).store._db() as db:
        row = db.execute("SELECT mode, origin FROM runs WHERE task = ?", (found["steps"][0]["task"],)).fetchone()
    assert tuple(row) == ("strict", "scheduled")


def test_a_store_from_before_missions_ran_keeps_its_missions(repo):
    import sqlite3
    from contextlib import closing

    mission, store = approved(repo, *DIAMOND), tasks.Tasks(repo)
    with closing(sqlite3.connect(store.path)) as db, db:
        without_budgets(db)
        db.execute("DROP TABLE mission_steps")
        for column in ("state", "reason", "base", "runner", "wanted"):
            db.execute(f"ALTER TABLE missions DROP COLUMN {column}")
        db.execute("ALTER TABLE tasks DROP COLUMN background")
        db.execute("PRAGMA user_version = 6")
    assert run(repo, mission, Crew())["state"] == "completed"
    assert (store.root / "tasks.sqlite3.v6.bak").is_file()
