"""What `mishmish serve` prints: the model, and what each turn is doing, without getting in its way."""

import io
import json
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from test_more_brains import claude  # noqa: F401 (a fixture: a fake Claude Code program)
from test_steering import Scripted

from mishmish import brain_cli, cli, statusline, tools
from mishmish.activity import LONG_BLOB, LONG_PREVIEW_CHARS, MAX_SCAN_CHARS, ActivityLog, StatusScreen, preview, serving_bar, session_label, short_command, showing_status
from mishmish.agent import Agent, Event
from mishmish.brains import BrainSpec
from mishmish.channels import manager as mgr
from mishmish.failures import BrainFailure
from mishmish.router import one_shot_request


class Log:
    def __init__(self):
        self.lines, self.now = [], 100.0
        self.activity = ActivityLog(self.lines.append, clock=lambda: self.now)

    def text(self):
        return "\n".join(self.lines)


@pytest.fixture
def log():
    return Log()


# ----------------------------------------------------------------------------- a whole turn
def test_a_turn_shows_message_model_tools_and_how_it_ended(ws, log):
    agent = Agent(ws, provider=Scripted(tool_rounds=2))
    agent.watcher = log.activity
    reply = agent.run("[Telegram, private chat] Sam (id 42): fix the login", "telegram-123456789", "telegram")
    assert reply == "done"
    message, model, *steps, end = log.lines
    used = [line for line in steps if "digging in the soil · Running a command" in line]
    assert "telegram-6789" in message and "message from Sam" in message and "id 42" not in message
    assert "fix the login" not in log.text()
    assert "Claude API · default model" in model
    assert len(used) == 2 and not any("bash" in line for line in used)
    assert "done in 0s · 2 tools" in end


def test_nothing_is_watched_unless_serve_asks(ws):
    assert Agent(ws, provider=Scripted(tool_rounds=0)).watcher is None


def test_the_providers_real_model_is_named(ws, log):
    provider = Scripted(tool_rounds=0)
    provider.model = "claude-sonnet-5-5"
    agent = Agent(ws, provider=provider)
    agent.watcher = log.activity
    agent.run("hi", "s", "telegram")
    assert "claude-sonnet-5-5" in log.text()


def test_a_broken_watcher_never_stops_a_turn(ws):
    agent = Agent(ws, provider=Scripted(tool_rounds=1))

    def broken(session_id, event):
        raise OSError("the pipe is gone")

    agent.watcher = broken
    assert agent.run("hi", "s", "telegram") == "done"


def test_a_turn_that_raises_says_so_and_still_raises(ws, log):
    provider = Scripted(tool_rounds=0)
    provider.step = lambda *a: (_ for _ in ()).throw(ValueError("boom"))
    agent = Agent(ws, provider=provider)
    agent.watcher = log.activity
    with pytest.raises(ValueError):
        agent.run("hi", "s", "telegram")
    assert "stopped after 0s: ValueError: boom" in log.lines[-1]


def test_waiting_for_an_answer_is_shown(ws, log):
    provider = Scripted(tool_rounds=0)
    original = provider.step
    answers = []

    def step(*args):
        answers.append(tools.RUNTIME.approver(one_shot_request("deleting a file", "rm x", "it can't be undone")))
        return original(*args)

    provider.step = step
    agent = Agent(ws, provider=provider)
    agent.watcher = log.activity
    agent.run("hi", "s", "telegram", approver=lambda request: "allow")
    assert answers == ["allow"]
    assert "asks before deleting a file" in log.text() and "waiting for your answer" in log.text()
    assert "your answer: allow" in log.text()


def test_nobody_to_ask_stays_nobody_to_ask(ws, log):
    agent = Agent(ws, provider=Scripted(tool_rounds=0))
    agent.watcher = log.activity
    seen = []
    provider = agent._fixed
    original = provider.step
    provider.step = lambda *a: (seen.append(tools.RUNTIME.approver), original(*a))[1]
    agent.run("hi", "s", "telegram", approver=None)
    assert seen == [None]  # a wrapper here would turn "ask nobody" into a question nobody can answer


# ----------------------------------------------------------------------------- the model
def test_claude_code_names_the_model_it_really_uses(ws, claude, monkeypatch, log):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE_SCRIPT", json.dumps([
        {"type": "system", "subtype": "init", "session_id": "s", "model": "claude-opus-5-5"},
        {"type": "result", "subtype": "success", "is_error": False, "result": "fine"}]))
    agent = Agent(ws)
    agent.watcher = log.activity
    events = []
    assert agent.run("hello", "telegram-1", "telegram", events.append) == "fine"
    assert "Claude Code · claude-opus-5-5" in log.text() and "default model" not in log.text()
    assert not [e for e in events if e.kind == "model"]  # channels never see it


@pytest.mark.parametrize("config, expected", [
    ('model = "gpt-6.1-sol"\nmodel_reasoning_effort = "low"\n', "gpt-6.1-sol"),
    ('[profiles.fast]\nmodel = "not-this-one"\n', "default model"),
    ('effort = "low"\n', "default model"),
])
def test_codex_names_the_model_in_its_config(ws, tmp_path, monkeypatch, config, expected):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path / "config.toml").write_text(config, encoding="utf-8")
    assert brain_cli.model_text(ws, BrainSpec("codex", "codex")) == expected


def test_a_chosen_model_beats_codex_config(ws, tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path / "config.toml").write_text('model = "from-config"\n', encoding="utf-8")
    assert brain_cli.model_text(ws, BrainSpec("codex", "codex", model="chosen")) == "chosen"


def test_without_a_codex_config_it_says_default(ws):
    assert brain_cli.model_text(ws, BrainSpec("codex", "codex")) == "default model"


def test_only_codex_reads_codex_config(ws, tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    (tmp_path / "config.toml").write_text('model = "gpt-6.1-sol"\n', encoding="utf-8")
    assert brain_cli.model_text(ws, BrainSpec("claude_code", "claude_code")) == "default model"


# ----------------------------------------------------------------------------- one line for each thing
def _feed(log, *events, session="telegram-1", channel="telegram"):
    log.activity(session, Event("turn_start", {"channel": channel, "text": "hi"}))
    for kind, data in events:
        log.activity(session, Event(kind, data))


def test_a_retry_on_the_same_model_is_one_line_but_after_a_failure_it_is_named_again(log):
    same = ("model", {"brain": "Codex", "model": "gpt"})
    _feed(log, same, same)
    assert len([ln for ln in log.lines if "Codex · gpt" in ln]) == 1
    _feed(log, same, ("failure", {"brain": "Codex", "failure": "overloaded", "text": "503"}), same)
    assert "Codex failed (overloaded): 503" in log.text()
    assert len([ln for ln in log.lines if "Codex · gpt" in ln]) == 3


def test_steps_along_the_way_are_shown_but_a_final_reply_only_once(log):
    _feed(log, ("text", {"text": "looking at the tests", "final": False}), ("turn_end", {"reply": "looking at the tests"}))
    assert sum("looking at the tests" in ln for ln in log.lines) == 1
    log.lines.clear()
    _feed(log, ("text", {"text": "all fixed", "final": True}), ("turn_end", {"reply": "all fixed"}))
    assert sum("all fixed" in ln for ln in log.lines) == 1


def test_a_failed_tool_is_shown_and_a_good_one_stays_quiet(log):
    _feed(log, ("tool_result", {"name": "shell", "content": "fine", "is_error": False}),
          ("tool_result", {"name": "shell", "content": "exit code 2", "is_error": True}))
    assert "shell failed: exit code 2" in log.text() and "fine" not in log.text()


def test_a_check_in_has_a_plain_name_and_leaves_its_result_to_the_heartbeat_line(log):
    log.activity("heartbeat", Event("turn_start", {"channel": "heartbeat", "text": "[Heartbeat · Tue] long instructions"}))
    log.activity("heartbeat", Event("turn_end", {"reply": "HEARTBEAT_OK"}))
    assert "scheduled check-in" in log.lines[0] and "long instructions" not in log.text()
    assert "HEARTBEAT_OK" not in log.text()


def test_how_long_it_took(log):
    log.activity("s", Event("turn_start", {"text": "hi"}))
    log.now += 185
    log.activity("s", Event("turn_end", {"reply": ""}))
    assert "done in 3m 05s" in log.lines[-1]


def test_unknown_kinds_are_ignored(log):
    log.activity("s", Event("something_new", {"x": 1}))
    assert log.lines == []


def test_claude_codes_tool_names_are_said_in_plain_words_too(log):
    _feed(log, ("tool_call", {"name": "Bash", "args": {"command": "ls"}}))
    assert "digging in the soil · Looking at the files in this folder" in log.text() and "Bash" not in log.text()


def test_a_tools_other_arguments_stay_out_of_the_log(log):
    _feed(log, ("tool_call", {"name": "mcp_thing", "args": {"note": "my private value"}}),
          ("tool_call", {"name": "edit", "args": {"files": ["a.py", "b.py"]}}))
    assert "private" not in log.text() and "Editing a.py and b.py" in log.text()


@pytest.mark.parametrize("session, expected", [
    ("telegram-123456789", "telegram-6789"), ("telegram--1001234567", "telegram-4567"), ("heartbeat", "heartbeat"),
    ("discord-12", "discord-12"), ("terminal", "terminal"),
])
def test_session_labels(session, expected):
    assert session_label(session) == expected


# ----------------------------------------------------------------------------- what you wrote stays out of it
@pytest.mark.parametrize("text, shown", [
    ("[Telegram, private chat] Sam (id 42): my private words", "message from Sam"),
    ("[Discord, #general] Sam (id 42): my private words", "message from Sam"),
    ("my private words", "message"),
    ("[Telegram, private chat]  (id 42): my private words", "message"),
    ("my private words (id 42): more private words", "message"),
])
def test_only_the_sender_of_a_message_is_shown(log, text, shown):
    log.activity("s", Event("turn_start", {"channel": "telegram", "text": text}))
    assert log.lines[0].endswith(f"› {shown}") and "private" not in log.text()


def test_a_note_sent_mid_turn_shows_only_its_sender(log):
    _feed(log, ("steer", {"text": "[Telegram, private chat] Sam (id 42): my private words"}))
    assert "read a new message from Sam" in log.text() and "private" not in log.text()


def test_a_delegated_job_is_named_without_its_task(ws, log, monkeypatch):
    agent = Agent(ws, provider=Scripted(tool_rounds=0))
    agent.watcher = log.activity
    monkeypatch.setattr(agent, "_run_helper_then_report", lambda *a: "finished")
    assert agent.delegate("codex", "my private task", "s", "telegram") == "finished"
    assert "handing a job to codex" in log.text() and "private" not in log.text()


def test_a_word_typed_after_delegate_never_reaches_the_screen(ws, log, monkeypatch):
    agent = Agent(ws, provider=Scripted(tool_rounds=0))
    agent.watcher = log.activity
    monkeypatch.setattr(agent, "_run_helper_then_report", lambda *a: "finished")
    agent.delegate("\x1b[2Jmy-private-word", "a task", "s", "telegram")
    assert "\x1b" not in log.text() and "private" not in log.text() and "handing a job" in log.text()


def test_whatever_a_turn_says_it_is_doing_is_made_safe(log):
    log.activity("s", Event("turn_start", {"channel": "telegram", "doing": "work\x1b[2J\nmore"}))
    assert "\x1b" not in log.text() and "\n" not in log.text()


# ----------------------------------------------------------------------------- the status line
def _bar(ws, activity=None):
    if not ws.config["telegram"].get("enabled") and not ws.config["discord"].get("enabled"):
        ws.save_config({"telegram": {"enabled": True}})  # serve always has something running
    bar = serving_bar(ws, activity or ActivityLog(lambda line: None))
    bar.refresh()
    return bar


def _texts(bar):
    return [text for text, _ in bar.parts()]


def test_the_status_line_names_the_model_and_the_rest(ws):
    ws.save_config({"provider": "codex", "model": "gpt-6.1-sol"})
    text = " · ".join(_texts(_bar(ws)))
    assert "Codex · gpt-6.1-sol" in text and "ctx" in text and "usage" in text and "♥" in text and "safety" in text


def test_the_status_line_learns_the_real_model(ws, log):
    ws.save_config({"provider": "claude_code", "model": None})
    assert "Claude Code · default model" in _texts(_bar(ws, log.activity))
    log.activity("s", Event("model", {"brain": "Claude Code", "model": "claude-opus-5-5"}))
    assert "Claude Code · claude-opus-5-5" in _texts(_bar(ws, log.activity))


def test_a_model_you_chose_is_not_replaced(ws, log):
    ws.save_config({"provider": "claude_code", "model": "chosen"})
    log.activity("s", Event("model", {"brain": "Claude Code", "model": "something-else"}))
    assert "Claude Code · chosen" in _texts(_bar(ws, log.activity))


def test_safety_shows_each_channels_mode_not_the_terminals(ws):
    ws.save_config({"telegram": {"enabled": True}, "discord": {"enabled": True},
                    "safety": {"mode": "free", "channels": {"telegram": "careful", "discord": "strict"}}})
    assert "safety: telegram careful, discord strict" in _texts(_bar(ws))
    ws.save_config({"safety": {"mode": "free", "channels": {"telegram": "careful", "discord": "careful"}}})
    assert "safety: careful" in _texts(_bar(ws))


def test_a_custom_element_shows_up_and_the_chats_own_bar_is_unchanged(ws):
    statusline.propose(ws, "todo", "echo 3")
    statusline.set_items(ws, ["brain", "todo"])
    assert any(text.startswith("todo") for text in _texts(_bar(ws)))
    chat = statusline.StatusBar(ws)
    chat.refresh()
    assert len(chat.parts()) == 2


def test_rows_wrap_so_nothing_falls_off(ws):
    bar = _bar(ws)
    wanted = _texts(bar)
    rows = bar.rows(30, color=False)
    assert len(rows) > 1 and all(len(row) <= 30 for row in rows)
    assert all(text[:20] in " ".join(rows) for text in wanted)  # a very long one is shortened, never dropped


def test_turned_off_means_off(ws):
    statusline.save(ws, enabled=False)
    assert _bar(ws).rows(80, color=False) == []


class FakeTerminal(io.StringIO):
    encoding = "utf-8"

    def isatty(self):
        return True


def test_printing_lands_above_the_status_line_from_any_print():
    out = FakeTerminal()
    screen = StatusScreen(out, lambda width: ["  the bar"])
    screen.redraw()
    screen.write("[telegram] online")
    assert out.getvalue() == "  the bar"  # not a whole line yet
    screen.write("\n")
    assert out.getvalue() == "  the bar\r\033[K[telegram] online\n  the bar"


def test_a_two_row_bar_is_erased_completely():
    out = FakeTerminal()
    screen = StatusScreen(out, lambda width: ["one", "two"])
    screen.redraw()
    out.truncate(0), out.seek(0)
    screen.close()
    assert out.getvalue() == "\r\033[K\033[1A\033[K"


def test_a_console_without_flowers_does_not_break_the_screen():
    class Ascii(FakeTerminal):
        encoding = "ascii"

        def write(self, text):
            text.encode("ascii")
            return super().write(text)

    out = Ascii()
    StatusScreen(out, lambda width: ["✿ bar"]).write("🧠 model\n")
    assert "? model" in out.getvalue() and "? bar" in out.getvalue()


def test_in_a_terminal_it_stays_at_the_bottom_and_stdout_comes_back(ws, monkeypatch):
    monkeypatch.setenv("TERM", "xterm-256color")  # the fake terminal supports cursor movement even on headless CI
    terminal = FakeTerminal()
    monkeypatch.setattr(sys, "stdout", terminal)
    activity = ActivityLog()
    with showing_status(_bar(ws), activity):
        assert isinstance(sys.stdout, StatusScreen)
        activity.say("telegram-1", "hello")
    assert sys.stdout is terminal
    assert "hello" in terminal.getvalue() and "safety" in terminal.getvalue()
    assert activity.after_turn is None


def test_going_to_a_file_it_prints_a_status_line_after_each_turn(ws, monkeypatch):
    plain = io.StringIO()
    monkeypatch.setattr(sys, "stdout", plain)
    lines = []
    activity = ActivityLog(lines.append)
    with showing_status(_bar(ws), activity):
        assert sys.stdout is plain
        activity("s", Event("turn_start", {"channel": "telegram", "text": ""}))
        activity("s", Event("turn_end", {"reply": "ok"}))
        for thread in threading.enumerate():
            if thread.name == "mishmish-status":
                thread.join(5)
    assert any("status" in line and "safety" in line for line in lines)
    assert "\033[" not in plain.getvalue()


def test_a_turned_off_status_line_prints_nothing_to_a_file_either(ws, monkeypatch):
    statusline.save(ws, enabled=False)
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    lines = []
    activity = ActivityLog(lines.append)
    with showing_status(_bar(ws), activity):
        activity("s", Event("turn_end", {"reply": ""}))
        for thread in threading.enumerate():
            if thread.name == "mishmish-status":
                thread.join(5)
    assert not any(line.split()[1] == "status" for line in lines)


# ----------------------------------------------------------------------------- output that may be kept
@pytest.mark.parametrize("command, shown", [
    ("mysql -phunter2 mydb", "mysql"), ("sshpass -p hunter2 ssh host", "sshpass"), ("somecmd hunter", "somecmd"),
    ("git push origin main", "git push"), ("git -c user.password=hunter2 push", "git"), ("npm test", "npm test"),
    ("git hunter2", "git"), ("/usr/local/bin/pytest tests/x.py", "pytest"), ("TOKEN=hunter2 deploy prod", "deploy"),
    ('A="hunter2 more" B=2 git status', "git status"), ("/bin/zsh -lc 'git status --short'", "git status"),
    ("bash -c 'PASSWORD=hunter2 mysql -phunter2'", "mysql"), ("zsh script.sh", "zsh"), (["git", "log", "-p"], "git log"),
    ('mysql "-phunter2', "a command"), ("", "a command"), ("$(cat hunter2)", "a command"), ("TOKEN=hunter2", "a command"),
])
def test_a_short_command_shows_what_ran_and_no_arguments(command, shown):
    assert short_command(command) == shown


def test_the_log_says_what_a_command_does_and_never_its_arguments(log):
    log.activity("s", Event("tool_call", {"name": "bash", "args": {"command": "mysql -phunter2 mydb"}}))
    assert "digging in the soil · Running mysql" in log.text() and "hunter2" not in log.text() and "mydb" not in log.text()


def test_the_log_shows_the_command_when_it_was_asked_to():
    shown = Log()
    shown.activity = ActivityLog(shown.lines.append, show_commands=lambda: True)
    shown.activity("s", Event("tool_call", {"name": "bash", "args": {"command": "git push origin main"}}))
    assert "Uploading the changes" in shown.text() and "git push origin main" in shown.text()


def test_serve_shows_commands_only_if_you_asked_and_only_on_a_live_terminal(ws, monkeypatch):
    made = []
    monkeypatch.setattr(mgr.MANAGER, "attach", made.append)
    monkeypatch.setattr(cli, "_load", lambda args: ws)
    monkeypatch.setattr(cli, "_start_login_checks", lambda agent: None)
    monkeypatch.setattr(cli, "_whatsnew_message", lambda ws: None)
    monkeypatch.setattr(mgr.MANAGER, "start_enabled", lambda: ["telegram"])
    monkeypatch.setattr(mgr.MANAGER, "is_running", lambda name: False)
    monkeypatch.delenv("TERM", raising=False)
    ws.save_config({"chat": {"show_commands": True}})
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    cli.cmd_serve(SimpleNamespace())
    assert made[-1].watcher.show_commands() is False  # it may be kept in a file: never there
    monkeypatch.setattr(sys, "stdout", FakeTerminal())
    cli.cmd_serve(SimpleNamespace())
    assert made[-1].watcher.show_commands() is True
    ws.save_config({"chat": {"show_commands": False}})
    assert made[-1].watcher.show_commands() is False


# ----------------------------------------------------------------------------- what's safe to print
@pytest.mark.parametrize("text", [
    "curl -H 'Authorization: Bearer abc123def' x", "export API_KEY=abc123def", "deploy --token abc123def",
    '{"password": "abc123def"}', "use sk-ant-abc123defabc123defabc", "ghp_abc123defabc123defabc123", "12345678:abc123defabc123defabc123defabc123",
    'mysql --password "abc123def"', "mysql --password 'abc123def'", 'tool --token "abc123def and more"', 'tool --token "abc123def',
    "tool -token abc123def", 'API_KEY="abc123def and more"', "git clone https://sam:abc123def@github.com/x/y",
    "curl -u sam:abc123def x", 'curl -u "sam:abc123def" x', "curl --user sam:abc123def x", "curl -H 'Authorization: Basic abc123def' x",
    "github_pat_abc123defabc123defabc123", "glpat-abc123defabc123def",
    "redis://:abc123def@host", "https://u:abc@123def@host", "https://abc123def@github.com/x", 'curl -u "sam:x abc123def" y',
    'tool --token "x\\"abc123def"', 'tool --token x"abc123def"', "tool --user sam:x'abc123def'", "curl -usam:abc123def y",
    "curl -H 'Authorization: abc123def' x", "Authorization: Digest user=a, response=abc123def", '{"Authorization": "abc123def"}',
    "curl -H 'Cookie: session=abc123def' x", "https://u:x?abc123def@host", "https://u:x#abc123def@host", "https://u:x'abc123def@host",
    'https://x"abc123def@host', "'https://u:x?abc123def@host/path'",
])
def test_things_that_look_like_secrets_are_hidden(text):
    shown = preview(text)
    assert "abc123def" not in shown and "[hidden]" in shown


def test_an_aws_key_is_hidden():
    assert preview("AKIAABCDEFGHIJKLMNOP") == "[hidden]"


@pytest.mark.parametrize("text", ["the token check is broken", "my password was wrong", "git commit -m 'fix secret handling'",
                                  "rotate the auth-token today", "see https://github.com/x/y", "a basic setup", "ls -u sam"])
def test_talking_about_secrets_stays_readable(text):
    assert preview(text) == text


def test_a_message_cannot_rewrite_the_screen():
    shown = preview("hello\x1b[2J\x1b[Hgone\nnext line")
    assert "\x1b" not in shown and "\n" not in shown and "next line" in shown


def test_a_url_without_a_password_keeps_its_address():
    assert preview("npm i https://registry.example/@scope/pkg?by=a@b.c") == "npm i https://registry.example/@scope/pkg?by=a@b.c"


@pytest.mark.parametrize("text", ["a-" * 500_000, "-" * 1_000_000, "token" * 200_000, '"' * 1_000_000, "x=" * 500_000])
def test_a_huge_text_cannot_hold_up_the_turn(text):
    start = time.monotonic()
    assert len(preview(text)) <= 100
    assert time.monotonic() - start < 2  # the watcher runs inside the turn; this took minutes before the limit


def test_a_secret_straddling_the_search_limit_is_never_shown():
    assert "abc123def" not in preview("x " * 480 + "--token abc123def" * 5, limit=LONG_PREVIEW_CHARS)
    shown = preview("--token " + "abc123def" * 200, limit=LONG_PREVIEW_CHARS)
    assert "abc123def" not in shown


def test_half_a_key_at_the_search_limit_is_never_shown():
    head = "--token " + "x" * 800 + " "  # shrinks when hidden, which brings what comes after it into view
    pad = "y" * (MAX_SCAN_CHARS - len(head) - 9) + " "
    assert "sk-hunt" not in preview(head + pad + "sk-hunter2hunter2hunter2hunter2", LONG_PREVIEW_CHARS)


def test_half_a_key_is_dropped_even_with_no_spaces():
    head = "sk-" + "a" * 800 + ","
    text = head + "y" * (MAX_SCAN_CHARS - len(head) - 9) + ",sk-hunter2hunter2hunter2"
    assert "sk-hunt" not in preview(text, LONG_PREVIEW_CHARS)


@pytest.mark.parametrize("tail", ["https://u:pa%73s.abc123def", "https://u:pa,ss.abc123def", "sk-abc123defabc123def", "x=abc.123%def"])
def test_nothing_of_a_long_text_with_no_spaces_is_shown(tail):
    head = "sk-" + "a" * 800 + ","
    text = head + "y" * (MAX_SCAN_CHARS - len(head) - len(tail) + 6) + "," + tail
    shown = preview(text, LONG_PREVIEW_CHARS)
    assert shown == LONG_BLOB


def test_long_text_with_spaces_still_shows_cut_at_a_word():
    shown = preview("word " * 400, LONG_PREVIEW_CHARS)
    assert shown.startswith("word word") and len(shown) <= LONG_PREVIEW_CHARS


def test_short_text_with_no_spaces_still_shows():
    assert preview("修" * 90) == "修" * 90


def test_long_text_is_cut_after_hiding_secrets():
    shown = preview("x" * 90 + " sk-" + "a" * 40)
    assert len(shown) <= 100 and "aaaa" not in shown


# ----------------------------------------------------------------------------- `mishmish serve`
def test_serve_shows_the_model_and_watches_the_agent(ws, monkeypatch, capsys):
    ws.save_config({"provider": "codex", "model": "gpt-6.1-sol"})
    agents = []
    monkeypatch.setattr(cli, "_load", lambda args: ws)
    monkeypatch.setattr(cli, "_start_login_checks", lambda agent: None)
    monkeypatch.setattr(cli, "_whatsnew_message", lambda ws: None)
    monkeypatch.setattr(mgr.MANAGER, "attach", agents.append)
    monkeypatch.setattr(mgr.MANAGER, "start_enabled", lambda: ["telegram"])
    monkeypatch.setattr(mgr.MANAGER, "is_running", lambda name: False)
    assert cli.cmd_serve(SimpleNamespace()) == 1
    out = capsys.readouterr().out
    assert "is serving: telegram" in out and "Codex · gpt-6.1-sol" in out
    assert isinstance(agents[0].watcher, ActivityLog)


@pytest.mark.parametrize("command", [cli.cmd_chat, cli.cmd_serve, cli.cmd_telegram, cli.cmd_discord])
def test_starting_up_asks_which_account_is_you_until_you_say(ws, monkeypatch, capsys, command):
    from mishmish import owner
    from mishmish.channels import discord_bot, telegram_bot, terminal

    monkeypatch.setattr(cli, "_load", lambda args: ws)
    for name in ("_consent_flow", "_start_login_checks", "_start_comeback", "_whatsnew_notice", "_whatsnew_message"):
        monkeypatch.setattr(cli, name, lambda *args: None)
    monkeypatch.setattr(cli, "_update_notice", lambda: None)
    monkeypatch.setattr(terminal, "run_terminal", lambda agent: None)
    monkeypatch.setattr(telegram_bot, "run_telegram", lambda agent, token: None)
    monkeypatch.setattr(discord_bot, "run_discord", lambda agent, token: None)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test")
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "test")
    monkeypatch.setattr(mgr.MANAGER, "attach", lambda agent: None)
    monkeypatch.setattr(mgr.MANAGER, "start_enabled", lambda: ["telegram"])
    monkeypatch.setattr(mgr.MANAGER, "is_running", lambda name: False)
    ws.save_config({"telegram": {"allowed_user_ids": [7]}})
    for _ in range(2):  # not only the first time
        command(SimpleNamespace())
        out = capsys.readouterr().out
        assert "Is this you? telegram 7" in out and "mishmish owner" in out
    owner.link(ws, "telegram", 7)
    command(SimpleNamespace())
    assert "Is this you?" not in capsys.readouterr().out


def test_serve_starts_even_if_the_summary_fails(ws, monkeypatch, capsys):
    monkeypatch.setattr(brain_cli, "status_lines", lambda ws: (_ for _ in ()).throw(BrainFailure("unknown", "no")))
    cli._print_brain_summary(ws)
    assert capsys.readouterr().out == ""
