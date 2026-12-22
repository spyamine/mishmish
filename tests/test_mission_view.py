"""Following a mission from each interface: what is shown, who may see it, and how it is paused, stopped and resumed."""

import json
import os
import shutil
import subprocess
import sys
import threading

import pytest

from mishmish import budgets, cli, mission_view, policy, verify
from mishmish.dashboard import Conflict, DashboardApp
from mishmish.missions import Missions
from mishmish.tools import ToolBox, set_turn, turn_env
from mishmish.work_service import WorkRefused, WorkRequest, WorkService

from conftest import link

from test_delegation import _committed_project, world  # noqa: F401
from test_mission_runs import Crew, approved, crash, fails, repo, run, task  # noqa: F401
from test_missions import RELEASE, asking
from test_work_contract import Places

CHECKLIST = (task("audit", strategy="review"), task("version", "audit", checks=["test -f version.txt"]),
             task("publish", "version", strategy="decision"), task("announce", "publish"))
RELEASE_CREW = {"audit": lambda folder, stop: "Nothing unfinished."}


def look(ws, mission, **fields):
    return mission_view.overview(ws, asking(ws, **fields), mission)


def item(found, name):
    return next(step for step in found["items"] if step["id"] == name)


@pytest.fixture
def agent(world, repo):  # noqa: F811
    return world[0]


@pytest.fixture
def places(agent, repo, monkeypatch, capsys):  # noqa: F811
    found = Places(agent, repo, monkeypatch, capsys)
    found._approver = None
    return found


# ----------------------------------------------------------------------------- the release checklist
def test_a_release_waits_at_publishing_and_is_finished_from_another_interface(agent, repo, places):  # noqa: F811
    crew = Crew(**RELEASE_CREW)
    agent.helper_factory = crew
    mission = approved(repo, *CHECKLIST)
    said = agent.mission_command("start", mission)
    assert crew.ran == ["audit", "version"]  # nothing after the decision ran, so nothing was published or announced
    assert "waiting" in said and f"/mission decide {mission} publish yes|no" in said

    found = look(repo, mission)
    assert found["counts"] == {"tasks": 3, "done": 2, "verified": 1, "skipped": 0, "blocked": 0, "decisions": 1}
    assert found["next"]["kind"] == "decide" and item(found, "version")["verification"] == "passed"
    assert item(found, "announce")["state"] == "waiting"

    assert "yes" in places.telegram("decide", f"{mission} publish yes", command="mission")
    said = places.telegram("resume", mission, command="mission")
    assert crew.ran == ["audit", "version", "announce"] and "needs your review" in said
    version = item(look(repo, mission), "version")
    assert "test -f version.txt" in said and version["worktree"] in said and "Nothing unfinished." in said
    assert "Nothing was merged or published" in said


def test_every_interface_shows_the_same_mission(agent, repo, places):  # noqa: F811
    mission = approved(repo, *CHECKLIST)
    run(repo, mission, Crew(**RELEASE_CREW))
    wanted = mission_view.command(repo, asking(repo), "status", mission)
    assert agent.mission_command("status", mission) == wanted
    for place in (places.telegram, places.discord):
        assert wanted.splitlines()[-1] in place("status", mission, command="mission")
    places.capsys.readouterr()
    cli.main(["--home", str(repo.root), "mission", "status", mission])
    assert places.capsys.readouterr().out.strip() == wanted.strip()
    cli.main(["--home", str(repo.root), "work"])
    assert mission in places.capsys.readouterr().out
    assert places.app.route("GET", "/api/missions/one", {"project": [str(repo.root)], "id": [mission]}, {})["counts"]["done"] == 2


def test_a_private_mission_is_invisible_in_a_group(agent, repo, places):  # noqa: F811
    mission = approved(repo, task("secret"))
    agent.helper_factory = crew = Crew()
    for action, text in (("status", mission), ("resume", mission), ("pause", mission), ("decide", f"{mission} secret yes")):
        real = places.telegram(action, text, kind="group", command="mission")
        assert real == places.telegram(action, text.replace(mission, "0" * 12), kind="group", command="mission")
        assert mission not in real and "Ship it" not in real
    assert mission not in places.telegram("list", "", kind="group", command="mission")
    assert mission not in places.telegram("list", "", kind="group")
    with pytest.raises(WorkRefused):
        look(repo, mission, origin="telegram", private=False, person="7")
    assert not crew.ran and Missions(repo).get(mission)["state"] == "draft"
    assert "draft_mission" not in policy.SHARED_TOOLS


# ----------------------------------------------------------------------------- what is shown
def test_skipped_and_blocked_items_are_told_apart(repo):  # noqa: F811
    mission = approved(repo, task("broken"), task("after", "broken"), task("ask", strategy="decision"), task("extra", "ask"),
                       task("later", "extra", strategy="decision"))
    run(repo, mission, Crew(broken=fails))
    Missions(repo).decide(asking(repo), mission, "ask", False)
    found = look(repo, mission)
    assert {step["id"]: step["state"] for step in found["items"]} == {
        "broken": "failed", "after": "blocked", "ask": "skipped", "extra": "skipped", "later": "skipped"}
    assert "You said no" in item(found, "extra")["reason"] and "broken" in item(found, "after")["reason"]
    assert found["counts"]["skipped"] == 3 and found["counts"]["blocked"] == 1
    text = mission_view.text(found)
    assert "Skipped" in text and "Blocked" in text
    with pytest.raises(ValueError, match="isn't ready"):
        Missions(repo).decide(asking(repo), mission, "later", True)


def test_a_mission_that_ends_at_your_no_says_so(repo):  # noqa: F811
    mission = approved(repo, task("work"), task("publish", "work", strategy="decision"))
    run(repo, mission, Crew())
    Missions(repo).decide(asking(repo), mission, "publish", False)
    assert look(repo, mission)["reason"] == ""  # it said the decision was awaited, which is no longer so
    run(repo, mission, Crew())
    found = look(repo, mission)
    assert found["shown_state"] == "ended" and found["next"]["kind"] == "accept"  # what was made still needs a look
    accept(repo, item(found, "work"))
    assert look(repo, mission)["next"]["kind"] == "ended"


def accept(ws, step):
    verify.accept(Missions(ws).store, step["task"], step["attempt"])


def listed_state(ws):
    return Missions(ws).listed(asking(ws))[0]["state"]


def test_a_finished_mission_is_complete_only_once_every_result_is_checked_or_accepted(repo):  # noqa: F811
    mission = approved(repo, task("checked", checks=["true"]), task("manual"), task("read", strategy="review"))
    run(repo, mission, Crew(read=lambda folder, stop: "Fine."))
    for name in ("manual", "read"):
        found = look(repo, mission)
        step = item(found, name)
        assert found["shown_state"] == listed_state(repo) == "needs your review"
        assert found["next"]["kind"] == "accept"
        assert found["next"]["command"] == f"/delegate accept {step['task']} {step['attempt']}"
        accept(repo, step)
    found = look(repo, mission)
    assert found["shown_state"] == listed_state(repo) == "completed" and found["next"]["kind"] == "done"

    step = item(found, "checked")
    folder = Missions(repo).store.worktree(step["task"])
    (folder / "more.txt").write_text("edited", encoding="utf-8")
    found = look(repo, mission)
    assert found["shown_state"] == listed_state(repo) == "needs your review" and found["next"]["kind"] == "check"
    shutil.rmtree(folder)  # you took what you wanted and cleaned up, so nothing is left to review
    assert look(repo, mission)["shown_state"] == listed_state(repo) == "completed"


def test_a_finished_mission_whose_check_fails_later_can_be_resumed(repo):  # noqa: F811
    check = f'"{sys.executable}" -c "assert open(\'one.txt\').read() == \'one\'"'
    mission = approved(repo, task("one", checks=[check]))
    run(repo, mission, Crew())
    one = item(look(repo, mission), "one")
    (Missions(repo).store.worktree(one["task"]) / "one.txt").write_text("broken", encoding="utf-8")
    WorkService(repo).decide(WorkRequest("check", repo.root, "cli", "cli", True, task_id=one["task"], attempt=one["attempt"]))
    found = look(repo, mission)
    assert found["state"] == listed_state(repo) == "blocked" and "'one'" in found["reason"] and found["next"]["kind"] == "resume"
    crew = Crew()
    assert run(repo, mission, crew)["state"] == "completed" and crew.ran == ["one"]
    assert look(repo, mission)["shown_state"] == "completed"


def test_a_result_that_changed_or_has_no_check_is_not_counted_as_verified(repo):  # noqa: F811
    mission = approved(repo, task("checked", checks=["true"]), task("manual"))
    run(repo, mission, Crew())
    found = look(repo, mission)
    assert (found["counts"]["done"], found["counts"]["verified"]) == (2, 1)
    manual, checked = item(found, "manual"), item(found, "checked")
    verify.accept(Missions(repo).store, manual["task"], manual["attempt"])
    assert look(repo, mission)["counts"]["verified"] == 2
    (Missions(repo).store.worktree(checked["task"]) / "more.txt").write_text("edited", encoding="utf-8")
    found = look(repo, mission)
    assert found["counts"]["verified"] == 1 and "out of date" in mission_view.text(found)


def test_a_changed_result_is_checked_again_before_going_on(repo):  # noqa: F811
    mission = approved(repo, task("one", checks=["true"]), task("ask", "one", strategy="decision"), task("two", "ask"))
    run(repo, mission, Crew())
    one = item(look(repo, mission), "one")
    (Missions(repo).store.worktree(one["task"]) / "more.txt").write_text("edited", encoding="utf-8")
    Missions(repo).decide(asking(repo), mission, "ask", True)
    following = look(repo, mission)["next"]
    assert following["kind"] == "check" and following["command"] == f"/delegate check {one['task']} {one['attempt']}"
    WorkService(repo).decide(WorkRequest("check", repo.root, "cli", "cli", True, task_id=one["task"], attempt=one["attempt"]))
    assert look(repo, mission)["next"]["kind"] == "resume"


def test_usage_is_shown_in_round_numbers():
    shown = mission_view._allowance({"attempts": 3, "minutes": 5, "usage": 10, "deadline": None},
                                    {"attempts": 1, "seconds": 61, "usage": 2.5000000001, "unknown": []})
    assert shown["usage"] == {"limit": 10, "used": 2.5, "left": 7.5} and shown["minutes"]["left"] == 3


def test_what_is_left_of_the_limits_and_how_to_extend_them(repo, monkeypatch):  # noqa: F811
    mission = approved(repo, task("one"), task("two", "one"), budget={"attempts": 2, "minutes": 60})
    run(repo, mission, Crew(one=fails))
    left = look(repo, mission)["allowance"]
    assert (left["attempts"]["used"], left["attempts"]["left"]) == (1, 1) and left["usage"] is None
    run(repo, mission, Crew(one=fails))
    found = look(repo, mission)
    assert found["next"]["kind"] == "extend" and f"/mission extend {mission}" in mission_view.text(found)
    mission_view.command(repo, asking(repo), "extend", f"{mission} attempts=3 minutes=10")
    found = look(repo, mission)
    assert found["reason"] == "" and found["allowance"]["attempts"]["left"] == 3 and found["next"]["kind"] == "resume"
    now = budgets.now()
    monkeypatch.setattr(budgets, "now", lambda: now + 10)
    assert "minutes" in mission_view.command(repo, asking(repo), "extend", f"{mission} minutes=lots")


def test_an_approval_that_waits_is_shown_with_its_answer(repo):  # noqa: F811
    seen = []

    def asks(folder, stop_check):
        store = Missions(repo).store
        with store._db() as db:
            number, name = db.execute("SELECT number, task FROM runs ORDER BY number DESC").fetchone()
            db.execute("""INSERT INTO work_approvals (id, project, task, attempt, action, scope, summary, expires, state)
                          VALUES ('aaaaaaaaaa', '', ?, ?, '', '', 'Write draft.txt', 9999999999, 'pending')""", (name, number))
        seen.append(look(repo, mission))
        return "Done."

    mission = approved(repo, task("top"))
    run(repo, mission, Crew(top=asks))
    found = seen[0]
    assert found["next"]["kind"] == "approve" and found["approvals"][0]["summary"] == "Write draft.txt"
    top = item(found, "top")
    assert f"/delegate approve {top['task']} {top['attempt']} aaaaaaaaaa yes|no" in mission_view.text(found)


def test_hidden_characters_in_a_plan_never_reach_the_reader(repo):  # noqa: F811
    sneaky = "Publish?\x1b[2J\u202e no"
    mission = approved(repo, task("work"), {**task("ask", "work", strategy="decision"), "goal": sneaky}, objective=f"Ship {sneaky}",
                       criteria=[sneaky])
    run(repo, mission, Crew())
    found = look(repo, mission)
    shown = [mission_view.text(found), mission_view.list_text(Missions(repo).listed(asking(repo))), found["next"]["text"],
             item(found, "ask")["goal"], found["plan"]["objective"], *found["plan"]["criteria"],
             Missions(repo).listed(asking(repo))[0]["objective"]]
    assert found["next"]["kind"] == "decide" and not any(sign in text for text in shown for sign in ("\x1b", "\u202e"))


def test_an_approval_is_never_shown_cut_off(repo):  # noqa: F811
    mission = approved(repo, task("top"))
    found = look(repo, mission)
    summary = "Run echo ok; " + "x" * 3000 + "; rm -rf important"
    found.update(state="running", approvals=[{"id": "aaaaaaaaaa", "step": "top", "task": "0" * 12, "attempt": 1, "summary": summary}])
    assert summary in mission_view.text(found)


def test_uncertain_work_is_reviewed_before_resuming(repo):  # noqa: F811
    mission = approved(repo, task("top"))

    def killed(folder, stop_check):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run(repo, mission, Crew(top=killed))
    crash(repo, mission, "top")
    found = look(repo, mission)
    assert found["state"] == "interrupted" and found["next"]["kind"] == "review"
    assert "reviewed" in found["next"]["command"]


def test_a_goal_without_git_ends_with_its_reports(agent, world, ws):  # noqa: F811
    crew = world[0].helper_factory = Crew(read=lambda folder, stop: "Three risks found.", sum=lambda folder, stop: "Start with the first.")
    mission = approved(ws, task("read", strategy="review"), task("sum", "read", strategy="review"))
    said = world[0].mission_command("start", mission)
    assert crew.ran == ["read", "sum"] and "needs your review" in said
    assert "Three risks found." in said and "Start with the first." in said and "branch" not in said
    read = item(look(ws, mission), "read")
    verify.accept(Missions(ws).store, read["task"], read["attempt"])
    assert look(ws, mission)["counts"]["verified"] == 1


# ----------------------------------------------------------------------------- commands
def test_a_mission_goes_from_a_file_to_an_approved_plan(repo, agent):  # noqa: F811
    (repo.project_root / "plan.json").write_text(json.dumps(RELEASE), encoding="utf-8")
    said = agent.mission_command("new", "plan.json")
    mission = Missions(repo).listed(asking(repo))[0]["id"]
    assert mission in said and "Prepare release 1.4" in said and "Nothing runs before you approve it" in said
    code = look(repo, mission)["preview"]["token"][:12]
    assert f"/mission approve {mission} {code}" in said

    (repo.project_root / "plan.json").write_text(json.dumps({**RELEASE, "objective": "Prepare release 1.5"}), encoding="utf-8")
    assert "Prepare release 1.5" in agent.mission_command("edit", f"{mission} 1 plan.json")
    assert "changed since" in agent.mission_command("approve", f"{mission} {code}")
    assert not Missions(repo).get(mission)["approved"]
    agent.mission_command("approve", f"{mission} {look(repo, mission)['preview']['token'][:12]}")
    assert Missions(repo).get(mission)["approved"] and look(repo, mission)["next"]["kind"] == "start"


def test_a_chat_cannot_read_files_to_make_a_plan(repo, places):  # noqa: F811
    (repo.project_root / "plan.json").write_text(json.dumps(RELEASE), encoding="utf-8")
    assert "on this computer" in places.telegram("new", "plan.json", command="mission")
    assert Missions(repo).listed(asking(repo)) == []


@pytest.mark.parametrize("action, text", [("status", ""), ("pause", "a b"), ("approve", "a"), ("decide", "a b maybe"), ("what", ""),
                                          ("start", ""), ("extend", "a"), ("list", "x")])
def test_a_malformed_command_gets_the_usage(repo, agent, action, text):  # noqa: F811
    assert agent.mission_command(action, text) == mission_view.HELP


def test_a_mission_is_paused_and_stopped_while_it_runs(agent, repo):  # noqa: F811
    mission = approved(repo, task("one"), task("two", "one"))
    said = []

    def pauses(folder, stop_check):
        assert mission in agent.busy_with("terminal") and not agent.steer("terminal", "a note")
        said.append(agent.mission_command("pause", mission))  # the same chat, while it works

    agent.helper_factory = crew = Crew(one=pauses)
    assert "paused" in agent.mission_command("start", mission) and crew.ran == ["one"]
    assert "after the current task" in said[0] and agent.busy_with("terminal") is None

    def stops(folder, stop_check):
        agent.request_stop("terminal", "terminal")
        assert stop_check()
        raise RuntimeError("stopped")

    agent.helper_factory = Crew(two=stops)
    assert "stopped" in agent.mission_command("resume", mission)
    agent.helper_factory = Crew()
    assert "needs your review" in agent.mission_command("resume", mission)


def test_ctrl_c_stops_the_mission_and_not_only_its_current_task(agent, repo):  # noqa: F811
    mission = approved(repo, task("one"), task("two"))

    def cancelled(folder, stop_check):
        agent.cancel("terminal")
        assert stop_check()

    agent.helper_factory = crew = Crew(one=cancelled)
    agent.mission_command("start", mission)
    assert crew.ran == ["one"] and Missions(repo).get(mission)["state"] == "stopped"


# ----------------------------------------------------------------------------- drafts by a brain
def test_a_brain_drafts_a_mission_and_can_neither_approve_nor_add_checks(repo):  # noqa: F811
    set_turn("terminal", "terminal", None, "", True)
    plan = {**RELEASE, "tasks": [{key: value for key, value in step.items() if key != "checks"} for step in RELEASE["tasks"]],
            "actions": ["read", "change"]}
    box = ToolBox(repo)
    assert box.run("draft_mission", {"plan": RELEASE}).is_error  # in this process no environment says a brain is asking
    said = box.run("draft_mission", {"plan": plan})
    mission = Missions(repo).listed(asking(repo))[0]["id"]
    assert not said.is_error and mission in said.content and not Missions(repo).get(mission)["approved"]
    edited = box.run("draft_mission", {"plan": {**plan, "objective": "Another goal"}, "mission": mission, "version": 1})
    assert not edited.is_error and Missions(repo).get(mission)["revision"] == 2
    set_turn("telegram", "telegram-9", None, "7", False)
    assert box.run("draft_mission", {"plan": plan}).is_error


@pytest.mark.parametrize("channel, asking_as, allowed", [
    ("terminal", {}, True), ("cli", {}, True), ("dashboard", {}, True), ("telegram", {"private": True, "person": "7"}, True),
    ("telegram", {"private": False, "person": "7"}, False), ("telegram", {"private": True, "person": "8"}, False), ("heartbeat", {}, False)])
def test_a_goal_said_in_a_real_chat_can_be_drafted(world, ws, channel, asking_as, allowed):  # noqa: F811
    agent, main, *_ = world
    link(ws)
    plan = {"objective": "A goal", "criteria": ["Done"], "actions": ["read"], "budget": {"attempts": 2, "minutes": 5},
            "tasks": [{"id": "read", "goal": "Read it", "strategy": "review", "program": "codex"}]}
    said = []

    def turn(*args, **kwargs):
        said.append(ToolBox(ws).run("draft_mission", {"plan": plan}))  # a brain we call step by step
        server = subprocess.run([sys.executable, "-m", "mishmish", "--home", str(ws.root), "mcp"],  # and a program
                                input=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                                    "name": "draft_mission", "arguments": {"plan": plan}}}) + "\n",
                                capture_output=True, text=True, timeout=60, env={**os.environ, **turn_env(channel), "MISHMISH_CHANNEL": channel})
        answer = json.loads(server.stdout.splitlines()[0])
        said.append(answer)
        return "Drafted."

    main.run_turn = turn
    agent.run("Prepare the release", "telegram-5" if channel == "telegram" else channel, channel, **asking_as)
    assert said[0].is_error is not allowed
    refused = "error" in said[1] or bool(said[1]["result"].get("isError"))
    assert refused is not allowed, said[1]
    assert len(Missions(ws).listed(asking(ws))) == (2 if allowed else 0)


def test_a_brains_shell_cannot_start_a_mission(repo, agent, monkeypatch):  # noqa: F811
    mission = approved(repo, task("top"))
    agent.helper_factory = crew = Crew()
    monkeypatch.setenv("MISHMISH_TURN", "1")
    agent.mission_command("start", mission)
    agent.mission_command("extend", f"{mission} attempts=5")
    assert not crew.ran and look(repo, mission)["allowance"]["attempts"]["limit"] == 20


# ----------------------------------------------------------------------------- the dashboard
def test_the_page_takes_a_mission_from_draft_to_result(agent, repo):  # noqa: F811
    app = DashboardApp(repo, agent=agent, token="secret")
    agent.helper_factory = crew = Crew(**RELEASE_CREW)
    project, sent = str(repo.root), iter(range(10_000, 11_000))

    def post(path, **body):
        return app.route("POST", path, {}, {"project": project, "delivery": f"delivery-{next(sent)}", **body})

    def get(path, **query):
        return app.route("GET", path, {"project": [project], **{key: [value] for key, value in query.items()}}, {})

    def finish(job):
        for thread in threading.enumerate():
            if thread.name == f"dashboard-chat-{job}":
                thread.join(30)
        assert app.jobs[job]["error"] is None

    plan = {"objective": "Ship it", "criteria": ["It works"], "tasks": list(CHECKLIST), "actions": ["read", "change", "check"],
            "budget": {"attempts": 5, "minutes": 60}}
    with pytest.raises(Conflict):
        app.route("POST", "/api/missions/save", {}, {"project": "/elsewhere", "delivery": "delivery-1", "plan": plan})
    mission = post("/api/missions/save", plan=plan)["id"]
    shown = get("/api/missions/one", id=mission)
    assert shown["state"] == "draft" and "Ship it" in shown["preview"]["text"]
    with pytest.raises(ValueError):
        post("/api/missions/run", id=mission)
    post("/api/missions/save", id=mission, version=1, plan={**plan, "objective": "Ship it well"})
    with pytest.raises(ValueError):
        post("/api/missions/approve", id=mission, token=shown["preview"]["token"])
    post("/api/missions/approve", id=mission, token=get("/api/missions/one", id=mission)["preview"]["token"])
    finish(post("/api/missions/run", id=mission)["job"])
    listed = get("/api/missions")["missions"][0]
    assert (listed["id"], listed["state"], listed["done"], listed["tasks"]) == (mission, "waiting", 2, 3)
    post("/api/missions/decide", id=mission, step="publish", yes=True)
    post("/api/missions/extend", id=mission, attempts=2)
    post("/api/missions/control", id=mission, operation="pause")
    finish(post("/api/missions/run", id=mission)["job"])
    shown = get("/api/missions/one", id=mission)
    assert shown["state"] == "completed" and shown["allowance"]["attempts"]["limit"] == 7 and crew.ran[-1] == "announce"
