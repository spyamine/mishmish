"""The web dashboard: token and host checks, files, skills, lessons, sessions, chat with approvals."""

import http.client
import json
import threading
import time

import pytest

from mishmish import experience as xp
from mishmish.agent import Agent
from mishmish.dashboard import DashboardApp, render_session, serve
from mishmish.providers.base import Provider, Step, ToolCall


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
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield app, srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def call(port, method, path, body=None, token="secret", host=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {"X-Mishmish-Token": token, "Host": host or f"127.0.0.1:{port}"}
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
    threading.Thread(target=srv.serve_forever, daemon=True).start()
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
    threading.Thread(target=srv.serve_forever, daemon=True).start()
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
