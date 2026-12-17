"""Starting a new chat keeps the old one in History, and the agent writes down what must outlive it."""

import pytest

from mishmish import chats, handoff
from mishmish.agent import Agent
from mishmish.providers.base import Provider, Step, ToolCall


class Script(Provider):
    """Says the first thing in `plan` each turn: a tool call (dict) or plain words."""

    name = "anthropic"

    def __init__(self, plan):
        self.plan, self.calls = list(plan), 0

    def add_user_message(self, messages, text):
        messages.append({"role": "user", "content": text})

    def step(self, system, messages, tools):
        item = self.plan[0] if self.plan else "ok"
        if isinstance(item, dict):
            self.plan.pop(0)
            block = {"type": "tool_use", "id": f"t{len(self.plan)}", "name": item["name"], "input": item["input"]}
            messages.append({"role": "assistant", "content": [block]})
            return Step("", [ToolCall(block["id"], block["name"], block["input"])], done=False)
        if self.plan:
            self.plan.pop(0)
        messages.append({"role": "assistant", "content": [{"type": "text", "text": item}]})
        return Step(item, done=True)

    def add_tool_results(self, messages, results):
        messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": c.id, "content": r.content} for c, r in results]})

    def pending_tool_calls(self, messages):
        return []


NEW_CHAT = {"name": "new_chat", "input": {
    "title": "Fixing the login bug", "summary": "We traced the login bug to an expired cookie and fixed it.",
    "next_steps": ["add a regression test"], "memory": ["the app uses cookie sessions"],
    "about_human": ["prefers short answers"],
    "lessons": [{"title": "Check cookie expiry first", "lesson": "Login bugs are often expired cookies.", "kind": "tip"}]}}


def agent_for(ws, *plan):
    return Agent(ws, provider=Script(plan))


def test_new_chat_keeps_the_old_one_in_history(ws):
    agent = agent_for(ws, "Hi!")
    agent.run("help me with the login", session_id="terminal")
    saved = agent.new_chat("terminal")
    assert saved and not agent.sessions.exists("terminal") and handoff.entries(ws, "terminal") == []
    [entry] = chats.history(ws)
    assert entry["turns"] == 1 and "login" in entry["title"]
    shown = chats.view(ws, entry["id"])
    assert [m["role"] for m in shown["messages"]][0] == "user"


def test_an_empty_chat_leaves_nothing_in_history(ws):
    agent = agent_for(ws)
    assert agent.new_chat("terminal") is None and chats.history(ws) == []


def test_the_agent_can_start_a_new_chat_and_what_it_wrote_survives(ws):
    agent = agent_for(ws, NEW_CHAT, "Bye for now!")
    events = []
    reply = agent.run("let's wrap up", session_id="terminal", on_event=events.append)
    assert reply == "Bye for now!"
    assert not agent.sessions.exists("terminal")  # fresh chat
    [entry] = chats.history(ws)
    assert entry["title"] == "Fixing the login bug" and "expired cookie" in entry["summary"]
    assert any("History" in e.data.get("text", "") for e in events if e.kind == "brain")
    note = ws.daily_note_path().read_text(encoding="utf-8")
    assert "expired cookie" in note and "add a regression test" in note
    about = (ws.root / "USER.md").read_text(encoding="utf-8")
    assert "cookie sessions" in about and "short answers" in about
    assert "cookie sessions" not in (ws.root / "MEMORY.md").read_text(encoding="utf-8")  # that one travels: you decide what goes in
    from mishmish import experience
    assert any(l.title == "Check cookie expiry first" for l in experience.all_lessons(ws))
    assert "expired cookie" in ws.system_prompt("terminal")  # the next chat reads it from today's note


def test_a_secret_stops_the_whole_new_chat(ws):
    bad = {"name": "new_chat", "input": {"summary": "key is sk-ant-api03-" + "a" * 40}}
    agent = agent_for(ws, bad, "Still here.")
    agent.run("hi", session_id="terminal")
    assert agent.sessions.exists("terminal") and chats.history(ws) == []
    assert not ws.daily_note_path().is_file()


def test_a_summary_is_required(ws):
    agent = agent_for(ws, {"name": "new_chat", "input": {"title": "x"}}, "Still here.")
    agent.run("hi", session_id="terminal")
    assert agent.sessions.exists("terminal") and chats.history(ws) == []


def test_resume_brings_a_chat_back_and_saves_the_one_being_left(ws):
    agent = agent_for(ws, "first answer", "second answer")
    agent.run("question one", session_id="terminal")
    agent.new_chat("terminal")
    agent.run("question two", session_id="terminal")
    [old] = chats.history(ws)
    meta = agent.resume_chat(old["id"], "terminal")
    assert meta["id"] == old["id"]
    texts = [m["text"] for m in chats.view(ws, chats.history(ws)[0]["id"])["messages"]]  # question two is now in History
    assert any("question two" in t for t in texts)
    live = [m["content"] for m in agent.sessions.load("terminal", "anthropic") if m["role"] == "user"]
    assert live == ["question one"]
    assert len(chats.history(ws)) == 1  # the resumed one left History


def test_recall_chats_searches_and_reads(ws):
    agent = agent_for(ws, "Use a cookie.")
    agent.run("how do I fix the login cookie", session_id="terminal")
    agent.new_chat("terminal")
    [entry] = chats.history(ws)
    found = chats._recall_chats(ws, {"query": "cookie"})
    assert entry["id"] in found
    assert "No saved chats match" in chats._recall_chats(ws, {"query": "zebra"})
    assert "Use a cookie." in chats._recall_chats(ws, {"id": entry["id"]})


def test_bad_ids_are_refused(ws):
    for bad in ("../x", "", "..", "a/b"):
        with pytest.raises(chats.ChatError):
            chats.view(ws, bad)
        with pytest.raises(chats.ChatError):
            chats.delete(ws, bad)


def test_delete_removes_a_saved_chat(ws):
    agent = agent_for(ws, "ok")
    agent.run("hello", session_id="terminal")
    agent.new_chat("terminal")
    chats.delete(ws, chats.history(ws)[0]["id"])
    assert chats.history(ws) == []


def test_the_dashboard_lists_views_resumes_and_deletes(ws):
    from mishmish.dashboard import DashboardApp

    agent = agent_for(ws, "ok", "ok")
    app = DashboardApp(ws, agent=agent, token="t")
    agent.run("[dashboard] plan the trip", session_id="dashboard", channel="dashboard")
    assert app.route("POST", "/api/chat/new", {}, {})["saved"] is True
    [entry] = app.route("GET", "/api/history", {}, {})
    assert "plan the trip" in entry["title"]
    assert app.route("GET", "/api/history/view", {"id": [entry["id"]]}, {})["messages"]
    assert app.route("POST", "/api/history/resume", {}, {"id": entry["id"]})["ok"]
    assert app.route("GET", "/api/history", {}, {}) == []
    app.route("POST", "/api/chat/new", {}, {})
    [again] = app.route("GET", "/api/history", {}, {})
    app.route("POST", "/api/history/delete", {}, {"id": again["id"]})
    assert app.route("GET", "/api/history", {}, {}) == []


def test_a_picked_up_chat_keeps_its_title_and_summary_when_saved_again(ws):
    agent = agent_for(ws, NEW_CHAT, "Bye!", "more")
    agent.run("let's wrap up", session_id="terminal")
    agent.resume_chat(chats.history(ws)[0]["id"], "terminal")
    agent.run("one more thing", session_id="terminal")
    agent.new_chat("terminal")
    [entry] = chats.history(ws)
    assert entry["title"] == "Fixing the login bug" and "expired cookie" in entry["summary"]
