"""The web dashboard: token and host checks, files, skills, lessons, sessions, chat with approvals."""

import http.client
import json
import sys
import threading
import time
from pathlib import Path

import pytest

from mishmish import experience as xp
from mishmish.agent import Agent
from mishmish.failures import BrainFailure
from mishmish.dashboard import DashboardApp, render_session, serve
from mishmish.providers.base import Provider, Step, ToolCall
from mishmish.workspace import Workspace

from test_delegation import _committed_project, world  # noqa: F401  (world is a fixture)


@pytest.fixture(autouse=True)
def hive(tmp_path, monkeypatch):
    monkeypatch.setenv("MISHMISH_HIVE", str(tmp_path / "hive"))


class ScriptedProvider(Provider):
    """Claude-style history; runs a shell command (which may need approval), then answers."""

    name = "anthropic"

    def __init__(self, command="echo hi"):
        self.command, self.calls = command, 0

    def add_user_message(self, messages, text):
        messages.append({"role": "user", "content": text})

    def step(self, system, messages, tools):
        self.calls += 1
        if self.calls % 2:
            block = {"type": "tool_use", "id": f"t{self.calls}", "name": "bash", "input": {"command": self.command}}
            messages.append({"role": "assistant", "content": [{"type": "text", "text": "On it."}, block]})
            return Step("On it.", [ToolCall(block["id"], "bash", block["input"])], done=False)
        messages.append({"role": "assistant", "content": [{"type": "text", "text": "All done!"}]})
        return Step("All done!", done=True)

    def add_tool_results(self, messages, results):
        messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": c.id, "content": r.content} for c, r in results]})

    def pending_tool_calls(self, messages):
        return []


@pytest.fixture
def server(ws):
    app = DashboardApp(ws, agent=Agent(ws, provider=ScriptedProvider("touch made-by-mishmish")), token="secret")
    srv = serve(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    yield app, srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def call(port, method, path, body=None, token="secret", host=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {"X-Mishmish-Token": token, "Host": host or f"127.0.0.1:{port}", **(headers or {})}
    payload = json.dumps(body).encode() if body is not None else None
    if payload:
        headers["Content-Type"] = "application/json"
    conn.request(method, path, payload, headers)
    res = conn.getresponse()
    raw = res.read()
    conn.close()
    try:
        return res.status, json.loads(raw)
    except json.JSONDecodeError:
        return res.status, raw.decode()


def test_page_and_api_need_the_token(server):
    _, port = server
    assert call(port, "GET", "/")[0] == 403
    status, page = call(port, "GET", "/?t=secret")
    assert status == 200 and "Mishmish Dashboard" in page
    assert call(port, "GET", "/api/overview", token="wrong")[0] == 401
    assert call(port, "GET", "/api/overview", host="evil.example:80")[0] == 403  # DNS rebinding


def test_overview_and_settings(server, ws):
    _, port = server
    status, o = call(port, "GET", "/api/overview")
    assert status == 200 and o["growth"]["level"] == "Seed" and o["provider"] == "anthropic"
    _, o = call(port, "POST", "/api/settings", {"safety": "strict", "heartbeat": True, "auto_recall": False})
    assert o["safety_default"] == "strict" and o["heartbeat_enabled"] and not o["auto_recall"]
    assert ws.config["safety"]["mode"] == "strict"


def test_files_are_limited_to_the_mishmishes_mind(server, ws):
    _, port = server
    names = [f["name"] for f in call(port, "GET", "/api/files")[1]]
    assert "MEMORY.md" in names and "credentials.json" not in names
    assert call(port, "POST", "/api/file", {"name": "MEMORY.md", "content": "- likes tea\n"})[0] == 200
    assert (ws.root / "MEMORY.md").read_text(encoding="utf-8") == "- likes tea\n"
    assert call(port, "GET", "/api/file?name=credentials.json")[0] == 403
    assert call(port, "POST", "/api/file", {"name": "../evil.md", "content": "x"})[0] == 403
    assert call(port, "POST", "/api/file", {"name": "memory/2026-11-01.md", "content": "note"})[0] == 200


def test_skills_and_lessons(server, ws):
    _, port = server
    assert call(port, "POST", "/api/skills", {"name": "release", "description": "Cut a release"})[1] == {"name": "release"}
    assert call(port, "POST", "/api/skill", {"name": "release", "content": "---\nname: release\ndescription: d\n---\nsteps"})[0] == 200
    assert call(port, "GET", "/api/skill?name=release")[1]["content"].endswith("steps")
    assert call(port, "POST", "/api/skills/share", {"name": "release"})[0] == 200

    status, lesson = call(port, "POST", "/api/lessons", {"title": "Cache pip in CI", "lesson": "Saves 2 minutes.",
                                                          "kind": "tip", "tags": ["ci"]})
    assert status == 200
    assert call(port, "POST", "/api/lessons", {"title": "x", "lesson": "password=hunter2hunter2"})[0] == 400
    assert [l["title"] for l in call(port, "GET", "/api/lessons?q=pip%20ci")[1]] == ["Cache pip in CI"]
    assert call(port, "POST", "/api/lessons/share", {})[1]["shared"] == [lesson["id"]]
    assert call(port, "POST", "/api/lessons/forget", {"id": lesson["id"]})[0] == 200
    assert xp.own_lessons(ws) == []
    assert call(port, "POST", "/api/skills/remove", {"name": "release"})[0] == 200


def _wait(port, job, until):
    for _ in range(100):
        state = call(port, "GET", f"/api/chat/{job}")[1]
        if until(state):
            return state
        time.sleep(0.05)
    raise AssertionError("timed out")


def test_chat_with_approval(server, ws):
    app, port = server
    ws.save_config({"safety": {"mode": "careful"}})
    job = call(port, "POST", "/api/chat", {"text": "make a file"})[1]["job"]
    state = _wait(port, job, lambda s: s["approvals"])
    request = state["approvals"][0]
    assert "touch made-by-mishmish" in request["detail"]
    assert call(port, "POST", f"/api/approvals/{request['id']}", {"answer": "allow"})[1] == {"ok": True}
    state = _wait(port, job, lambda s: s["done"])
    assert state["reply"] == "All done!" and not state["error"]
    assert (ws.root / "made-by-mishmish").exists()

    bubbles = call(port, "GET", "/api/session?id=dashboard")[1]["messages"]
    assert bubbles[0] == {"role": "user", "text": "[dashboard] make a file", "tools": []}
    assert bubbles[1]["tools"] == ["bash"] and bubbles[-1]["text"] == "All done!"
    assert call(port, "GET", "/api/session?id=../../x")[0] == 403


def test_the_page_is_told_what_is_happening_and_not_the_command(ws):
    ws.save_config({"safety": {"mode": "free"}})
    app = DashboardApp(ws, agent=Agent(ws, provider=ScriptedProvider("make --version hunter2 >/dev/null 2>&1 || true")), token="secret")
    srv = serve(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    try:
        port = srv.server_address[1]
        job = call(port, "POST", "/api/chat", {"text": "build it"})[1]["job"]
        state = _wait(port, job, lambda s: s["done"])
    finally:
        srv.shutdown()
        srv.server_close()
    used = [event["data"] for event in state["events"] if event["kind"] == "tool_call"]
    assert [(data["verb"], data["doing"]) for data in used] == [("digging in the soil", "Building the project")]
    assert "hunter2" not in json.dumps(state["events"])


def test_the_page_is_given_the_command_when_you_asked_to_see_them(ws):
    ws.save_config({"safety": {"mode": "free"}, "chat": {"show_commands": True}})
    app = DashboardApp(ws, agent=Agent(ws, provider=ScriptedProvider("make --version hunter2 >/dev/null 2>&1 || true")), token="secret")
    srv = serve(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    try:
        port = srv.server_address[1]
        job = call(port, "POST", "/api/chat", {"text": "build it"})[1]["job"]
        state = _wait(port, job, lambda s: s["done"])
    finally:
        srv.shutdown()
        srv.server_close()
    used = [event["data"] for event in state["events"] if event["kind"] == "tool_call"]
    assert used[0]["doing"] == "Building the project" and "make --version hunter2" in used[0]["command"]


def test_chat_denied(server, ws):
    _, port = server
    ws.save_config({"safety": {"mode": "careful"}})
    job = call(port, "POST", "/api/chat", {"text": "make a file"})[1]["job"]
    request = _wait(port, job, lambda s: s["approvals"])["approvals"][0]
    call(port, "POST", f"/api/approvals/{request['id']}", {"answer": "deny"})
    _wait(port, job, lambda s: s["done"])
    assert not (ws.root / "made-by-mishmish").exists()


def test_render_session_handles_both_formats():
    claude = [
        {"role": "user", "content": "hi\n\n<experience>\n- [tip] x\n</experience>"},
        {"role": "assistant", "content": [{"type": "thinking", "thinking": "…"}, {"type": "text", "text": "Hello"},
                                          {"type": "tool_use", "name": "bash", "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]},
    ]
    assert render_session(claude) == [{"role": "user", "text": "hi", "tools": []},
                                      {"role": "assistant", "text": "Hello", "tools": ["bash"]}]
    openai = [{"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "read_file"}}]},
              {"role": "tool", "content": "x"}]
    assert render_session(openai) == [{"role": "assistant", "text": "", "tools": ["read_file"]}]


# ----------------------------------------------------------------------------- handing a job over, the one-off way
@pytest.fixture
def helpers(world, ws):
    """A dashboard whose agent hands jobs to a fake helper."""
    agent, main, helper, built = world
    app = DashboardApp(ws, agent=agent, token="secret")
    srv = serve(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    yield app, srv.server_address[1], helper, main
    srv.shutdown()
    srv.server_close()


def test_delegate_keeps_its_envelope_and_stays_one_off(helpers, ws):
    _, port, helper, main = helpers
    _committed_project(ws)
    status, answer = call(port, "POST", "/api/delegate", {"program": "claude_code", "task": " fix it "})
    assert status == 200 and list(answer) == ["job"]
    state = _wait(port, answer["job"], lambda s: s["done"])
    assert set(state) == {"events", "next", "done", "reply", "error", "approvals"}
    assert state["reply"] == "reported back" and state["error"] is None and state["next"] == len(state["events"])
    assert "fix it" in helper.prompts[0] and "Its report follows" in main.prompts[-1]
    assert not hasattr(helper, "cwd")  # it was never pointed at a worktree: it works in the open checkout
    assert not (ws.root / "tasks").exists()


def test_delegate_refuses_what_it_cannot_run(helpers):
    _, port, helper, _ = helpers
    assert call(port, "POST", "/api/delegate", {"program": "legume", "task": "x"})[0] == 400
    assert call(port, "POST", "/api/delegate", {"program": "codex", "task": "  "})[1] == {"error": "Say what you want done."}
    assert helper.prompts == []


# ----------------------------------------------------------------------------- tracked work, chosen on purpose
class Worker:
    """Writes half of its work, says so, and waits until it is let go or stopped."""

    def __init__(self, error=None):
        self.error, self.started, self.release, self.runs = error, threading.Event(), threading.Event(), 0

    def __call__(self, ws, spec, stop_check):
        self.stop_check = stop_check
        return self

    def run_turn(self, prompt, state, channel, emit):
        self.runs += 1
        self.cwd.joinpath("half.txt").write_text("half", encoding="utf-8")
        self.started.set()
        while not self.release.is_set() and not self.stop_check():
            time.sleep(0.01)
        if self.error:
            raise self.error
        return "All of it."


def _open(ws, agent, worker):
    """A dashboard, as if this computer had just started it."""
    agent.helper_factory = worker
    app = DashboardApp(ws, agent=agent, token="secret")
    srv = serve(app, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()
    return app, srv


@pytest.fixture
def tracked(world, ws):
    _committed_project(ws)
    worker = Worker()
    app, srv = _open(ws, world[0], worker)
    yield app, srv.server_address[1], worker
    worker.release.set()
    srv.shutdown()
    srv.server_close()


def _begin(port, ws, delivery="delivery-1", **changes):
    return call(port, "POST", "/api/work", {"project": str(ws.root), "program": "claude_code", "goal": "fix it",
                                            "delivery": delivery, **changes})


def _look(port, ws, task=None):
    address = f"/api/work/task?project={ws.root}&id={task}" if task else f"/api/work?project={ws.root}"
    return call(port, "GET", address)[1]


def test_tracked_work_can_be_followed_from_the_page_and_the_terminal(tracked, ws):
    app, port, worker = tracked
    status, begun = _begin(port, ws)
    assert status == 200 and begun["job"] != begun["task"]
    assert worker.started.wait(5)
    # a page that was just reloaded knows nothing but the project
    assert [(t["id"], t["state"], t["goal"]) for t in _look(port, ws)["tasks"]] == [(begun["task"], "running", "fix it")]
    assert "half.txt" in _look(port, ws, begun["task"])["changes"]
    terminal = Agent(Workspace.load(ws.root))
    assert f"Task {begun['task']} · running" in terminal.delegate_command("status", begun["task"])
    assert "already running" in terminal.delegate_command("resume", begun["task"])
    live = call(port, "GET", "/api/live")[1]
    assert (live["job"], live["task"], live["project"]) == (begun["job"], begun["task"], str(ws.root))
    worker.release.set()
    assert "completed" in _wait(port, begun["job"], lambda s: s["done"])["reply"]
    assert _look(port, ws, begun["task"])["report"] == "All of it."
    assert not (ws.project_root / "half.txt").exists()  # nothing is merged by itself


def test_sending_the_same_work_twice_starts_it_once(tracked, ws, world):
    app, port, worker = tracked
    answers = []
    both = [threading.Thread(target=lambda: answers.append(_begin(port, ws)[1])) for _ in range(2)]
    [t.start() for t in both]
    [t.join(10) for t in both]
    assert answers[0]["task"] == answers[1]["task"] and answers[0]["job"] == answers[1]["job"]
    worker.release.set()
    _wait(port, answers[0]["job"], lambda s: s["done"])
    app.jobs.clear()  # the dashboard was restarted: only the record on disk is left
    assert _begin(port, ws)[1] == {"job": None, "task": answers[0]["task"], "duplicate": True}
    assert worker.runs == 1 and len(_look(port, ws)["tasks"]) == 1


def test_stop_restart_and_resume_the_same_work(tracked, ws, world):
    app, port, worker = tracked
    begun = _begin(port, ws)[1]
    assert worker.started.wait(5)
    assert call(port, "POST", "/api/chat/stop", {})[1]["reply"].endswith("stop requested.")
    assert "stop confirmed." in _wait(port, begun["job"], lambda s: s["done"])["reply"]

    second = Worker()
    second.release.set()
    agent = Agent(Workspace.load(ws.root), router=world[0].router)
    other, srv = _open(agent.ws, agent, second)
    try:
        port = srv.server_address[1]
        (task,) = _look(port, ws)["tasks"]
        assert (task["id"], task["state"]) == (begun["task"], "stopped")
        body = {"project": str(ws.root), "id": task["id"], "delivery": "delivery-2"}
        resumed = call(port, "POST", "/api/work/resume", body)[1]
        assert resumed["task"] == begun["task"]
        assert "All of it." in _wait(port, resumed["job"], lambda s: s["done"])["reply"]
        assert call(port, "POST", "/api/work/resume", body)[1]["job"] == resumed["job"] and second.runs == 1
        status, refused = call(port, "POST", "/api/work/resume", {**body, "delivery": "delivery-3"})
        assert status == 400 and "is complete" in refused["error"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_page_left_open_on_another_project_cannot_touch_this_one(tracked, ws, tmp_path):
    _, port, worker = tracked
    for project in (str(tmp_path / "other" / ".mishmish"), "", None):
        assert _begin(port, ws, project=project)[0] == 409
    task = {"id": "0" * 12, "delivery": "delivery-1", "project": str(tmp_path)}
    assert call(port, "POST", "/api/work/resume", task)[0] == 409
    assert call(port, "GET", f"/api/work?project={tmp_path}")[0] == 409
    assert call(port, "GET", "/api/work")[0] == 409
    assert call(port, "GET", f"/api/work/task?project={tmp_path}&id={'0' * 12}")[0] == 409
    assert worker.runs == 0 and _look(port, ws)["tasks"] == []


def test_running_work_stays_with_its_project_when_you_open_another(tracked, ws, tmp_path):
    app, port, worker = tracked
    begun = _begin(port, ws)[1]
    assert worker.started.wait(5)
    other = Workspace.create(tmp_path / "other" / ".mishmish")
    assert call(port, "POST", "/api/home/open", {"path": str(other.project_root)})[0] == 200
    assert _look(port, other)["tasks"] == [] and call(port, "GET", f"/api/chat/{begun['job']}")[0] == 404
    assert call(port, "GET", f"/api/work?project={ws.root}")[0] == 409
    worker.release.set()
    assert call(port, "POST", "/api/home/open", {"path": str(ws.project_root)})[0] == 200
    assert _wait(port, begun["job"], lambda s: s["done"])["reply"]
    assert [task["id"] for task in _look(port, ws)["tasks"]] == [begun["task"]]


def test_a_folder_without_a_commit_offers_one_off_and_never_switches(helpers, ws):
    _, port, helper, main = helpers
    assert _look(port, ws)["can_track"] is False
    status, answer = _begin(port, ws)
    assert status == 400 and "first commit" in answer["error"] and "one-off" in answer["error"]
    assert helper.prompts == [] and main.prompts == []
    _committed_project(ws)
    assert _look(port, ws)["can_track"] is True


def test_only_one_thing_runs_at_a_time(tracked, ws):
    _, port, worker = tracked
    begun = _begin(port, ws)[1]
    status, busy = _begin(port, ws, delivery="delivery-2", goal="something else")
    assert status == 400 and "busy" in busy["error"] and len(_look(port, ws)["tasks"]) == 1
    assert begun["task"] in call(port, "POST", "/api/chat", {"text": "hello?"})[1]["reply"]  # it can't read notes
    worker.release.set()
    _wait(port, begun["job"], lambda s: s["done"])


def test_work_that_fails_says_why_and_can_be_resumed(tracked, ws):
    _, port, worker = tracked
    worker.error = BrainFailure("limit", "daily limit")
    worker.release.set()
    begun = _begin(port, ws)[1]
    state = _wait(port, begun["job"], lambda s: s["done"])
    assert state["error"] is None and "waiting for quota" in state["reply"]
    task = _look(port, ws, begun["task"])
    assert task["state"] == "waiting for quota" and "daily limit" in task["report"]


def test_the_assistant_profile_can_look_at_work_but_not_start_it(tracked, ws):
    _, port, worker = tracked
    ws.save_config({"safety": {"profile": "assistant"}})
    assert _begin(port, ws)[0] == 403 and worker.runs == 0
    assert _look(port, ws)["tasks"] == []


@pytest.mark.parametrize("delivery", ["", None, "short", "x" * 65, "has space in it"])
def test_work_needs_a_delivery_id(tracked, ws, delivery):
    _, port, worker = tracked
    assert _begin(port, ws, delivery=delivery)[0] == 400 and worker.runs == 0


def test_dashboard_chores_and_work_are_different_things(tracked, ws):
    _, port, worker = tracked
    worker.release.set()
    begun = _begin(port, ws)[1]
    _wait(port, begun["job"], lambda s: s["done"])
    assert call(port, "GET", f"/api/tasks/{begun['task']}")[0] == 404
    assert call(port, "GET", f"/api/work/task?project={ws.root}&id={begun['job']}")[0] == 400


def test_work_can_be_looked_at_while_no_brain_can_think(tracked, ws, monkeypatch):
    app, port, worker = tracked
    worker.release.set()
    begun = _begin(port, ws)[1]
    _wait(port, begun["job"], lambda s: s["done"])
    monkeypatch.setattr(DashboardApp, "agent", None)
    assert _look(port, ws, begun["task"])["state"] == "completed"


def test_a_check_and_acceptance_work_from_the_page(tracked, ws):
    app, port, worker = tracked
    passes = f'"{sys.executable}" -c "import pathlib, sys; sys.exit(0 if pathlib.Path(\'good.txt\').exists() else 1)"'
    worker.release.set()
    begun = _begin(port, ws, check=passes)[1]
    _wait(port, begun["job"], lambda s: s["done"])
    seen = _look(port, ws, begun["task"])
    assert (seen["state"], seen["verification"], seen["checks"][0]["outcome"]) == ("failed", "failed", "failed")
    body = {"project": str(ws.root), "id": begun["task"], "attempt": seen["run"]}
    assert call(port, "POST", "/api/work/accept", body)[0] == 400

    (Path(seen["worktree"]) / "good.txt").write_text("", encoding="utf-8")
    status, again = call(port, "POST", "/api/work/check", body)
    assert status == 200
    _wait(port, again["job"], lambda s: s["done"])
    assert _look(port, ws, begun["task"])["verification"] == "passed"
    assert call(port, "POST", "/api/work/accept", body)[0] == 200
    assert _look(port, ws, begun["task"])["accepted"] == "yes"
    assert call(port, "POST", "/api/work/check", {**body, "project": "/elsewhere"})[0] == 409
