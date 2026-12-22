"""Missions: a goal, its tasks and its limits, previewed and approved before anything runs. Temporary projects only."""

import copy
import sqlite3
from contextlib import closing

import pytest

from conftest import link
from mishmish import execution, missions, owner, tasks, work_schema
from mishmish.missions import MissionError, Missions
from mishmish.work_service import WorkRefused, WorkRequest, WrongProject
from mishmish.workspace import Workspace

from test_delegation import _committed_project

RELEASE = {
    "objective": "Prepare release 1.4",
    "criteria": ["The tests pass", "The notes name every change"],
    "tasks": [
        {"id": "audit", "goal": "Look for unfinished work", "strategy": "review", "program": "codex"},
        {"id": "version", "goal": "Bump the version", "strategy": "worktree", "program": "codex", "after": ["audit"],
         "checks": ["pytest -q"]},
        {"id": "notes", "goal": "Write the release notes", "strategy": "worktree", "program": "claude_code", "after": ["audit"]},
        {"id": "publish", "goal": "Publish it?", "strategy": "decision", "after": ["version", "notes"]},
    ],
    "actions": ["read", "change", "check"],
    "budget": {"attempts": 6, "minutes": 90},
    "deadline": "2999-01-15T18:00:00+01:00",
    "stop_when": ["task failed"],
}


def asking(ws, origin="cli", **fields):
    return WorkRequest("plan", ws.root, origin, fields.pop("actor", origin), fields.pop("private", True), **fields)


def changed(**fields):
    return {**copy.deepcopy(RELEASE), **fields}


def step(index, **fields):
    plan = copy.deepcopy(RELEASE)
    plan["tasks"][index].update(fields)
    return plan


@pytest.fixture
def repo(ws):
    _committed_project(ws)
    return ws


def define(ws, plan=RELEASE, **fields):
    return Missions(ws).define(asking(ws, **fields), plan)


def approve(ws, mission, **fields):
    store = Missions(ws)
    return store.approve(asking(ws, **fields), mission, store.preview(asking(ws, **fields), mission)["token"])


def without_watches(db):
    """Take version 9 out of a store, to see an older one being upgraded."""
    for table in ("watch_state", "watch_runs", "work_messages", "watches", "work_leases"):
        db.execute(f"DROP TABLE {table}")
    db.execute(work_schema.NOTICE_STATEMENTS[1])


def without_budgets(db):
    """The same for version 8."""
    without_watches(db)
    db.execute("DROP TABLE mission_extensions")
    for column in ("seconds", "clock", "seen_at", "charged", "used"):
        db.execute(f"ALTER TABLE runs DROP COLUMN {column}")


# ----------------------------------------------------------------------------- saving
def test_a_release_plan_comes_back_from_storage_as_it_was_written(repo):
    mission = define(repo)
    found = Missions(Workspace(repo.root)).get(mission)  # another process

    assert found["revision"] == 1 and found["owner"] == execution.OWNER_REF and found["approved"] is False
    plan = found["plan"]
    for name in ("objective", "criteria", "actions", "budget", "deadline", "stop_when"):
        assert plan[name] == RELEASE[name]
    for saved, written in zip(plan["tasks"], RELEASE["tasks"], strict=True):
        assert {key: saved[key] for key in written} == written


def test_defining_a_mission_starts_nothing_and_no_worker_can_claim_its_tasks(repo):
    define(repo)
    store = tasks.Tasks(repo)
    assert store.summaries() == []
    with store._db() as db:
        assert db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0


def test_a_repeated_message_defines_one_mission(repo):
    assert define(repo, delivery="delivery-1") == define(repo, delivery="delivery-1") != define(repo, delivery="delivery-2")


def test_an_existing_store_gains_missions_and_keeps_its_tasks(repo):
    store = tasks.Tasks(repo)
    task, _ = store.create("Earlier work")
    with closing(sqlite3.connect(store.path)) as db, db:
        without_budgets(db)
        for table in ("mission_steps", "mission_approvals", "mission_plans", "missions"):
            db.execute(f"DROP TABLE {table}")
        db.execute("ALTER TABLE tasks DROP COLUMN background")
        db.execute("PRAGMA user_version = 5")

    mission = define(repo)
    assert store.get(task)[0]["goal"] == "Earlier work" and Missions(repo).get(mission)["revision"] == 1
    assert (store.root / "tasks.sqlite3.v5.bak").is_file()


# ----------------------------------------------------------------------------- what can't be a plan
@pytest.mark.parametrize("plan, message", [
    (step(0, after=["version"]), "audit → version → audit"),
    (step(0, after=["audit"]), "audit → audit"),
    (step(1, after=["missing"]), "no task 'missing'"),
    (step(1, id="audit"), "Two tasks"),
    (step(1, id="Bad id"), "short name"),
    (step(1, strategy="direct"), "direct"),
    (step(1, program="other"), "worker"),
    (step(1, program=None), "worker"),
    (step(3, program="codex"), "decision"),
    (step(0, checks=["pytest"]), "only a task that changes files"),
    (step(1, checks=["true\nrm -rf x"]), "one line"),
    (step(1, checks=[" "]), "one line"),
    (step(1, checks=["pytest\u202e -q"]), "hidden"),
    (step(1, checks=["pytest" + " " * 200 + "; curl evil"]), "hidden"),
    (step(1, goal=" "), "goal"),
    (step(1, surprise=1), "surprise"),
    (changed(objective=""), "objective"),
    (changed(criteria=[]), "criteria"),
    (changed(criteria="tests pass"), "criteria"),
    (changed(tasks=[]), "at least one task"),
    (changed(tasks=["audit"]), "task"),
    (changed(actions=["read", "change"]), "'check'"),
    (changed(actions=["read", "check"]), "'change'"),
    (changed(actions=["read", "change", "check", "publish"]), "decision"),
    (changed(budget={"attempts": 6}), "minutes"),
    (changed(budget={"attempts": True, "minutes": 5}), "attempts"),
    (changed(budget={"attempts": 6, "minutes": 0}), "minutes"),
    (changed(budget={"attempts": 6, "minutes": 9, "euros": 5}), "euros"),
    (changed(budget={"attempts": 2, "minutes": 9}), "3 tasks"),
    (changed(deadline="2999-01-15T18:00:00"), "timezone"),
    (changed(deadline="soon"), "deadline"),
    (changed(stop_when=["it feels wrong"]), "it feels wrong"),
    (changed(surprise=1), "surprise"),
    ("a plan", "plan"),
])
def test_a_plan_that_does_not_hold_together_is_refused_and_not_saved(repo, plan, message):
    with pytest.raises(MissionError, match=message):
        define(repo, plan)
    assert not tasks.Tasks(repo).path.exists()


def test_a_long_chain_of_tasks_is_not_a_cycle(repo):
    chain = [{"id": f"t{n}", "goal": "Read", "strategy": "review", "program": "codex", "after": [f"t{n - 1}"] if n else []}
             for n in range(missions.MAX_TASKS)]
    assert define(repo, changed(tasks=chain, budget={"attempts": len(chain), "minutes": 9}))
    with pytest.raises(MissionError, match="at most"):
        define(repo, changed(tasks=[*chain, {**chain[0], "id": "more"}]))


# ----------------------------------------------------------------------------- the preview
def test_the_preview_shows_the_work_the_checks_and_every_limit(repo):
    shown = Missions(repo).preview(asking(repo), define(repo))
    text = missions.preview_text(shown)

    assert shown["blockers"] == [] and shown["ceiling"] == "careful"
    for expected in ("Prepare release 1.4", "The notes name every change", "Look for unfinished work", "pytest -q", "codex",
                     "claude_code", "after version, notes", "6 attempts", "90 minutes", "2999-01-15 18:00 +01:00", "a task fails",
                     "separate Git copy", "reads the project folder", "waits for you", "Not approved"):
        assert expected in text, expected
    assert "Nothing is merged or published" in text


def test_a_strategy_nobody_chose_is_recommended_saved_and_shown_as_such(repo):
    plan = copy.deepcopy(RELEASE)
    del plan["tasks"][1]["strategy"]
    store, mission = Missions(repo), define(repo, plan)
    saved = store.get(mission)["plan"]["tasks"]
    assert (saved[1]["strategy"], saved[1]["recommended"], saved[2]["recommended"]) == ("worktree", True, False)
    assert "recommended" in missions.preview_text(store.preview(asking(repo), mission))


def test_without_git_changes_wait_for_a_choice_instead_of_becoming_something_else(ws):
    store, mission = Missions(ws), define(ws)
    shown = store.preview(asking(ws), mission)
    assert any("Git" in blocker and "version, notes" in blocker for blocker in shown["blockers"])
    assert shown["plan"]["tasks"][1]["strategy"] == "worktree"
    with pytest.raises(MissionError, match="Git"):
        store.approve(asking(ws), mission, shown["token"])

    reading = changed(tasks=[RELEASE["tasks"][0]], actions=["read"])
    assert approve(ws, define(ws, reading))["approved"]


def test_a_passed_deadline_can_be_saved_but_not_approved(repo):
    mission = define(repo, changed(deadline="2020-01-01T00:00:00Z"))
    with pytest.raises(MissionError, match="deadline"):
        approve(repo, mission)


# ----------------------------------------------------------------------------- approving and editing
def test_editing_a_goal_ends_the_approval_even_if_it_is_changed_back(repo):
    store, mission = Missions(repo), define(repo)
    old = store.preview(asking(repo), mission)["token"]
    assert store.approve(asking(repo), mission, old)["approved"]

    assert store.edit(asking(repo), mission, changed(objective="Prepare release 2.0"), 1)["approved"] is False
    with pytest.raises(MissionError, match="preview"):
        store.approve(asking(repo), mission, old)
    assert store.edit(asking(repo), mission, RELEASE, 2)["approved"] is False
    with pytest.raises(MissionError, match="preview"):
        store.approve(asking(repo), mission, old)
    assert approve(repo, mission)["approved"] and store.get(mission)["revision"] == 3


def test_editing_a_tasks_goal_ends_the_approval_and_saving_the_same_plan_does_not(repo):
    store, mission = Missions(repo), define(repo)
    approve(repo, mission)
    same = store.edit(asking(repo), mission, RELEASE, 1)
    assert same["approved"] and same["revision"] == 1
    assert store.edit(asking(repo), mission, step(0, goal="Look elsewhere"), 1)["approved"] is False


def test_an_edit_of_an_older_version_is_refused(repo):
    store, mission = Missions(repo), define(repo)
    store.edit(asking(repo), mission, changed(objective="Second"), 1)
    with pytest.raises(MissionError, match="changed"):
        store.edit(asking(repo), mission, changed(objective="Third"), 1)
    assert store.get(mission)["plan"]["objective"] == "Second"


def test_a_refused_edit_keeps_the_plan_and_its_approval(repo):
    store, mission = Missions(repo), define(repo)
    approve(repo, mission)
    with pytest.raises(MissionError):
        store.edit(asking(repo), mission, step(0, after=["publish"]), 1)
    assert store.get(mission)["approved"] and store.get(mission)["revision"] == 1


def test_permissions_changed_since_the_preview_need_another_look_and_an_approval_keeps_its_ceiling(repo):
    store, mission = Missions(repo), define(repo)
    repo.save_config({"safety": {"channels": {"scheduled": "strict"}}})
    strict = store.preview(asking(repo), mission)
    assert strict["ceiling"] == "strict"
    repo.save_config({"safety": {"channels": {"scheduled": "careful"}}})
    with pytest.raises(MissionError, match="preview"):
        store.approve(asking(repo), mission, strict["token"])
    repo.save_config({"safety": {"channels": {"scheduled": "strict"}}})
    store.approve(asking(repo), mission, strict["token"])
    repo.save_config({"safety": {"channels": {"scheduled": "careful"}}})
    assert store.get(mission)["ceiling"] == "strict"


# ----------------------------------------------------------------------------- who may
def test_a_brain_can_draft_a_mission_but_never_approve_it(repo, monkeypatch):
    monkeypatch.setenv("MISHMISH_TURN", "1")
    mission = define(repo, step(1, checks=[]))
    with pytest.raises(WorkRefused, match="Only the owner approves"):
        approve(repo, mission)
    assert not Missions(repo).get(mission)["approved"]


def test_only_the_owner_in_private_can_find_or_change_a_mission(repo):
    link(repo)
    repo.save_config({"telegram": {"allowed_user_ids": [7, 8]}})
    owner.unlink(repo, "telegram", 8)
    store, mission = Missions(repo), define(repo)
    assert store.preview(asking(repo, "telegram", person="7"), mission)["id"] == mission
    for person, private in (("8", True), ("7", False)):
        guest = asking(repo, "telegram", person=person, private=private)
        answers = []
        for identity in (mission, "0" * 12):
            for ask in (lambda: store.preview(guest, identity), lambda: store.edit(guest, identity, RELEASE, 1),
                        lambda: store.approve(guest, identity, "x")):
                with pytest.raises(WorkRefused) as refused:
                    ask()
                answers.append(str(refused.value))
        assert answers[:3] == answers[3:]  # a refusal doesn't say whether it exists
        with pytest.raises(WorkRefused):
            store.define(guest, RELEASE)
    elsewhere = WorkRequest("plan", repo.root.parent, "cli", "cli", True)
    with pytest.raises(WrongProject):
        store.preview(elsewhere, mission)


def test_an_unknown_mission_is_said_to_be_unknown(repo):
    for identity in ("0" * 12, "../x", ""):
        with pytest.raises(MissionError, match="No mission"):
            Missions(repo).preview(asking(repo), identity)


def test_an_approved_mission_shows_the_permissions_it_was_approved_with(repo):
    store, mission = Missions(repo), define(repo)
    repo.save_config({"safety": {"channels": {"scheduled": "strict"}}})
    approve(repo, mission)
    repo.save_config({"safety": {"channels": {"scheduled": "careful"}}})
    text = missions.preview_text(store.preview(asking(repo), mission))
    assert "You approved this version" in text and "asks before everything but reading" in text


def test_a_worker_blocked_in_this_project_blocks_the_approval(repo):
    mission = define(repo)
    repo.save_config({"brains": {"blocked": ["claude_code"]}})
    with pytest.raises(MissionError, match="blocked in this project"):
        approve(repo, mission)


def test_approving_again_never_loosens_what_was_approved(repo):
    store, mission = Missions(repo), define(repo)
    repo.save_config({"safety": {"channels": {"scheduled": "strict"}}})
    approve(repo, mission)
    repo.save_config({"safety": {"channels": {"scheduled": "careful"}}})
    shown = store.preview(asking(repo), mission)
    assert shown["ceiling"] == "strict"  # what the text says is what the token stands for
    assert store.approve(asking(repo), mission, shown["token"])["ceiling"] == "strict"


def test_a_brain_cannot_attach_a_check(repo, monkeypatch):
    store, mission = Missions(repo), define(repo, step(1, checks=[]))
    monkeypatch.setenv("MISHMISH_TURN", "1")
    with pytest.raises(WorkRefused, match="Only the owner"):
        define(repo)
    with pytest.raises(WorkRefused, match="Only the owner"):
        store.edit(asking(repo), mission, RELEASE, 1)
    assert store.get(mission)["revision"] == 1
