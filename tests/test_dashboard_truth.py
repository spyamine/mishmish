"""The dashboard must show what is really there: every conversation, every file, and honest states."""

import json
import os

import pytest

from mishmish import handoff
from mishmish.agent import Agent, SessionStore
from mishmish.dashboard import Approvals, DashboardApp, render_session
from mishmish.router import one_shot_request
from mishmish.safety import ALLOW, ALWAYS


@pytest.fixture(autouse=True)
def hive(tmp_path, monkeypatch):
    monkeypatch.setenv("MISHMISH_HIVE", str(tmp_path / "hive"))


@pytest.fixture
def app(ws):
    return DashboardApp(ws, agent=object(), token="secret")


# ----------------------------------------------------------------------------- conversations
def test_a_codex_conversation_is_shown_from_its_log(app, ws):
    """Codex and Claude Code keep their history themselves. Our own log has the words, so nothing may look empty."""
    SessionStore(ws).save_state("terminal", "claude_code", {"thread": "abc"})
    handoff.append(ws, "terminal", "user", "hello there", status="pending")
    handoff.append(ws, "terminal", "assistant", "hi!", "claude_code", ["bash"])

    shown = app.session("terminal")

    assert [(m["role"], m["text"]) for m in shown["messages"]] == [("user", "hello there"), ("assistant", "hi!")]
    assert shown["messages"][1]["tools"] == ["bash"] and shown["messages"][1]["brain"] == "Claude Code"
    assert "note" not in shown


def test_a_conversation_across_brains_shows_every_turn(app, ws):
    store = SessionStore(ws)
    store.save("terminal", "anthropic", [{"role": "user", "content": "first"},
                                         {"role": "assistant", "content": [{"type": "text", "text": "one"}]}])
    store.save_state("terminal", "codex", {"thread": "abc"})
    for role, text, brain in (("user", "first", ""), ("assistant", "one", "anthropic"),
                              ("user", "second", ""), ("assistant", "two", "codex")):
        handoff.append(ws, "terminal", role, text, brain)

    assert [m["text"] for m in app.session("terminal")["messages"]] == ["first", "one", "second", "two"]


def test_a_detailed_history_is_used_when_it_covers_everything(app, ws):
    SessionStore(ws).save("terminal", "anthropic", [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": [{"type": "text", "text": "looking"}, {"type": "tool_use", "name": "bash"}]},
        {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "done"}]}])
    handoff.append(ws, "terminal", "user", "first", status="pending")
    handoff.append(ws, "terminal", "assistant", "done", "anthropic", ["bash"])

    assert [m["text"] for m in app.session("terminal")["messages"]] == ["first", "looking", "done"]


def test_a_conversation_with_only_a_log_is_listed(app, ws):
    handoff.append(ws, "telegram-42", "user", "only a log so far", status="pending")
    listed = app.sessions()
    assert [s["id"] for s in listed] == ["telegram-42"]
    assert listed[0]["label"] == "Telegram" and listed[0]["turns"] == 1 and "only a log" in listed[0]["preview"]
    assert app.session("telegram-42")["messages"][0]["text"] == "only a log so far"


def test_a_damaged_history_file_doesnt_hide_the_conversation(app, ws):
    (ws.sessions_dir / "terminal.json").write_text("{not json", encoding="utf-8")
    handoff.append(ws, "terminal", "user", "still here", status="pending")
    assert [s["id"] for s in app.sessions()] == ["terminal"]
    assert app.session("terminal")["messages"][0]["text"] == "still here"


def test_an_old_conversation_without_any_record_says_who_has_it(app, ws):
    SessionStore(ws).save_state("terminal", "claude_code", {"thread": "abc"})
    shown = app.session("terminal")
    assert shown["messages"] == [] and "Claude Code" in shown["note"] and "Codex" not in shown["note"]


def test_the_log_keeps_long_replies_whole(ws):
    long = "word " * 3000
    handoff.append(ws, "terminal", "assistant", long, "codex")
    assert handoff.entries(ws, "terminal")[0]["text"] == long
    note = handoff.build_note(handoff.entries(ws, "terminal"), 0, "claude_code")
    assert 0 < len(note) <= handoff.NOTE_CHARS + 500  # what goes to the next brain stays small


def test_old_log_entries_cut_at_the_old_limit_say_so(app, ws):
    entry = {"ts": 1, "role": "assistant", "text": "x" * handoff.ENTRY_CHARS, "brain": "codex", "tools": [], "status": "ok"}
    handoff.log_path(ws, "terminal").write_text(json.dumps(entry) + "\n", encoding="utf-8")
    assert app.session("terminal")["messages"][0]["truncated"] is True


def test_prompt_wrappers_are_not_shown_as_your_words():
    note = "<handoff>\nYou are picking up\n</handoff>\n\nreal question"
    assert render_session([{"role": "user", "content": note}])[0]["text"] == "real question"
    housekeeping = [{"role": "user", "content": handoff.LAST_WORDS_PROMPT},
                    {"role": "assistant", "content": [{"type": "text", "text": "my note"}]},
                    {"role": "user", "content": "next"}]
    assert [m["text"] for m in render_session(housekeeping)] == ["next"]


def test_clearing_one_conversation(app, ws):
    handoff.append(ws, "terminal", "user", "bye", status="pending")
    assert app.route("POST", "/api/session/clear", {}, {"id": "terminal"}) == {"ok": True}
    assert app.sessions() == []


# ----------------------------------------------------------------------------- files
def _names(app):
    return {f["name"]: f for f in app.files()}


def test_every_file_in_the_workspace_is_listed(app, ws):
    """Whatever lands in the workspace shows up, unless it's on the short list of what is deliberately not here."""
    (ws.root / "TODO.md").write_text("- a thing\n", encoding="utf-8")
    (ws.root / "brain-state.json").write_text("{}", encoding="utf-8")
    for rel in ("inbox/photo.jpg", "experience/2026-11-02-a-lesson.md", "memory/ideas.md", "skills/x/SKILL.md", "skills/x/run.py"):
        (ws.root / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws.root / rel).write_bytes(b"data")
    (ws.root / "credentials.json").write_text('{"telegram_bot_token": "s3cret"}', encoding="utf-8")
    (ws.sessions_dir / "terminal.json").write_text("{}", encoding="utf-8")

    names = _names(app)
    on_disk = {p.relative_to(ws.root).as_posix() for p in ws.root.rglob("*") if p.is_file()}
    deliberately_out = {n for n in on_disk if n == "credentials.json" or n.startswith("sessions/")}
    assert on_disk - deliberately_out <= set(names)
    assert "credentials.json" not in names and "sessions/terminal.json" not in names


def test_task_checkouts_are_on_the_work_page_not_among_the_files(app, ws):
    (ws.root / "tasks" / "abc").mkdir(parents=True)
    (ws.root / "tasks" / "abc" / "main.py").write_text("x", encoding="utf-8")
    assert not [name for name in _names(app) if name.startswith("tasks/")]


def test_everything_listed_can_be_opened(app, ws):
    (ws.root / "TODO.md").write_text("- a thing\n", encoding="utf-8")
    (ws.root / "memory").mkdir(exist_ok=True)
    (ws.root / "memory" / "ideas.md").write_text("idea\n", encoding="utf-8")  # was listed, then refused when you clicked on it
    (ws.root / "brain-state.json").write_text("{}", encoding="utf-8")
    for name, row in _names(app).items():
        assert app.read_file(name)["name"] == name, row


def test_a_listed_file_says_whether_it_exists_and_can_be_edited(app, ws):
    (ws.root / "TODO.md").write_text("- a thing\n", encoding="utf-8")
    (ws.root / "USER.md").unlink(missing_ok=True)
    names = _names(app)
    assert names["TODO.md"]["editable"] and names["TODO.md"]["exists"]
    assert names["USER.md"]["exists"] is False
    assert names["config.json"]["editable"] is False


def test_notes_are_not_cut_off_after_thirty(app, ws):
    (ws.root / "memory").mkdir(exist_ok=True)
    for day in range(1, 36):
        (ws.root / "memory" / f"2026-01-{day:02d}.md").write_text("x", encoding="utf-8")
    assert sum(n.startswith("memory/") for n in _names(app)) == 35


def test_images_and_binaries_are_shown_honestly(app, ws):
    (ws.root / "inbox").mkdir(exist_ok=True)
    (ws.root / "inbox" / "photo.jpg").write_bytes(b"\xff\xd8\xff")
    (ws.root / "inbox" / "blob.bin").write_bytes(b"\x00\xff\xfe")
    photo = app.read_file("inbox/photo.jpg")
    assert photo["kind"] == "image" and photo["data"].startswith("data:image/jpeg;base64,")
    blob = app.read_file("inbox/blob.bin")
    assert blob["kind"] == "binary" and blob["size"] == 3 and "content" not in blob


@pytest.mark.parametrize("name", ["credentials.json", "CREDENTIALS.JSON", "./credentials.json", "memory/../credentials.json",
                                  "../outside.md", "/etc/passwd", "sessions/terminal.json", ".git/config", ".env", "deploy.pem", ""])
def test_secrets_and_outside_paths_are_refused(app, ws, name):
    (ws.root / "credentials.json").write_text("{}", encoding="utf-8")
    (ws.root / ".env").write_text("A=b", encoding="utf-8")
    (ws.root / "deploy.pem").write_text("k", encoding="utf-8")
    with pytest.raises(PermissionError):
        app.read_file(name)
    with pytest.raises(PermissionError):
        app.save_file(name, "x")


def test_a_link_cant_reach_outside_or_into_secrets(app, ws, tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("private", encoding="utf-8")
    (ws.root / "credentials.json").write_text("{}", encoding="utf-8")
    os.symlink(outside, ws.root / "escape.md")
    os.symlink(ws.root / "credentials.json", ws.root / "innocent.md")
    for name in ("escape.md", "innocent.md"):
        with pytest.raises(PermissionError):
            app.read_file(name)
        with pytest.raises(PermissionError):
            app.save_file(name, "overwritten")
    assert outside.read_text(encoding="utf-8") == "private"


def test_only_notes_can_be_edited(app, ws):
    (ws.root / "inbox").mkdir(exist_ok=True)
    (ws.root / "inbox" / "x.md").write_text("x", encoding="utf-8")
    for name in ("config.json", "config.local.json", "inbox/x.md", "skills/a/SKILL.md", "experience/a.md", "new-file.md"):
        with pytest.raises(PermissionError):
            app.save_file(name, "x")
    app.save_file("memory/2026-11-03.md", "a new daily note")
    (ws.root / "TODO.md").write_text("old", encoding="utf-8")
    app.save_file("TODO.md", "new")
    assert (ws.root / "TODO.md").read_text(encoding="utf-8") == "new"


def test_saving_doesnt_overwrite_what_changed_meanwhile(app, ws):
    from mishmish.dashboard import Conflict

    (ws.root / "TODO.md").write_text("first", encoding="utf-8")
    opened = app.read_file("TODO.md")
    (ws.root / "TODO.md").write_text("your mishmish wrote this meanwhile", encoding="utf-8")
    with pytest.raises(Conflict):
        app.save_file("TODO.md", "mine", opened["version"])
    assert (ws.root / "TODO.md").read_text(encoding="utf-8") == "your mishmish wrote this meanwhile"
    fresh = app.read_file("TODO.md")
    assert app.save_file("TODO.md", "mine", fresh["version"])["version"] != fresh["version"]
    assert (ws.root / "TODO.md").read_text(encoding="utf-8") == "mine"


# ----------------------------------------------------------------------------- approvals
def _waiting(ws, request):
    import threading

    approvals = Approvals(ws)
    answers = []
    thread = threading.Thread(target=lambda: answers.append(approvals.approver(request)), daemon=True)
    thread.start()
    while not approvals.pending():
        pass
    return approvals, answers, thread


def test_a_one_time_decision_offers_no_always(ws):
    request = one_shot_request("switching to Codex", "Switch?", "you are out")
    approvals, answers, thread = _waiting(ws, request)
    assert approvals.pending()[0]["always"] is None
    assert approvals.answer(request.id, ALWAYS) is False
    assert approvals.answer(request.id, ALLOW) is True
    thread.join(2)
    assert answers == [ALLOW]


def test_a_choice_can_be_answered(ws):
    request = one_shot_request("changing account", "Which one?", "only you change accounts")
    request.choices = [("work", "work: 5-hour 40%"), ("home", "home: usage unknown")]
    approvals, answers, thread = _waiting(ws, request)
    assert approvals.pending()[0]["choices"] == [{"value": "work", "label": "work: 5-hour 40%"},
                                                 {"value": "home", "label": "home: usage unknown"}]
    assert approvals.answer(request.id, "elsewhere") is False
    assert approvals.answer(request.id, "home") is True
    thread.join(2)
    assert answers == ["home"]


# ----------------------------------------------------------------------------- honest states
def test_channels_say_whether_they_are_really_running(app, ws):
    ws.save_config({"telegram": {"enabled": True, "allowed_user_ids": [1]}})
    state = app.overview()["channels"]["telegram"]
    assert state["enabled"] and state["paired_user_ids"] == [1] and state["running"] is False
    assert app.overview()["heartbeat_running"] is False


def test_changes_made_elsewhere_show_up(app, ws):
    (ws.root / "config.local.json").write_text(json.dumps({"safety": {"mode": "strict"}}), encoding="utf-8")
    assert app.route("GET", "/api/overview", {}, {})["safety_default"] == "strict"
    assert any(r["key"] == "safety.mode" and r["value"] == "strict" for r in app.route("GET", "/api/config", {}, {})["settings"])


def test_a_real_agent_is_retried_after_a_failure(ws, monkeypatch):
    import mishmish.agent as agent_module

    real = agent_module.Agent
    monkeypatch.setattr(agent_module, "Agent", lambda ws: (_ for _ in ()).throw(RuntimeError("no key yet")))
    app = DashboardApp(ws, token="secret")
    assert app.agent is None and "no key yet" in app._agent_error
    monkeypatch.setattr(agent_module, "Agent", real)
    assert isinstance(app.agent, Agent) and app._agent_error is None


# ----------------------------------------------------------------------------- the owner's list, level and chat changes
def test_the_page_shows_the_list_level_and_changes_that_are_on_disk(app, ws, monkeypatch):
    from mishmish import brain_cli, brains, chat_settings

    monkeypatch.setattr(brains, "program_path", lambda w, p: f"/fake/{p}")
    monkeypatch.setattr(brain_cli, "login_ok", lambda w, spec: True)
    monkeypatch.setattr(brain_cli, "identity", lambda w, kind, account, now=None: {})
    brain_cli.set_chain(ws, ["codex"])
    brain_cli.set_level(ws, "strong")
    chat_settings.change(ws, "brains.mode", "off")
    view = app.route("GET", "/api/brains", {}, {})
    assert view["chain_list"] == ["codex"] and view["level"] == "strong" and view["levels"] == ["everyday", "strong"]
    assert view["changes"][0]["setting"] == "brains.mode" and view["change_settings"] is True


def test_undo_on_the_page_is_the_same_undo(app, ws):
    from mishmish import brains, chat_settings

    chat_settings.change(ws, "brains.mode", "off")
    app.route("POST", "/api/brains/settings-undo", {}, {"id": chat_settings.recent(ws)[0]["id"]})
    assert brains.mode(ws) == "ask"
