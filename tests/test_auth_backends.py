"""Browser sign-in paths: Claude OAuth profile and ChatGPT via the Codex CLI (fake binary, no network)."""

import json
import os
import subprocess
import sys
import textwrap

import pytest

from mishmish import cli
from mishmish.agent import Agent
from mishmish.providers import make_provider
from mishmish.providers.codex_backend import CodexBackend
from mishmish.workspace import WorkspaceError

FAKE_CODEX = textwrap.dedent('''\
    #!{python}
    import json, os, sys
    args = sys.argv[1:]
    log = os.environ["FAKE_CODEX_LOG"]
    if args[:2] == ["login", "status"]:
        sys.exit(0 if os.environ.get("FAKE_CODEX_LOGGED_IN") else 1)
    prompt = sys.stdin.read()
    with open(log, "a") as f:
        f.write(json.dumps({{"args": args, "prompt": prompt}}) + "\\n")
    if "resume" not in args:
        print(json.dumps({{"type": "thread.started", "thread_id": "thread-123"}}))
    print(json.dumps({{"type": "turn.started"}}))
    print(json.dumps({{"type": "item.started", "item": {{"id": "i1", "type": "command_execution", "command": "bash -lc ls", "status": "in_progress"}}}}))
    print(json.dumps({{"type": "item.completed", "item": {{"id": "i2", "type": "agent_message", "text": "echo: " + prompt.strip()}}}}))
    print(json.dumps({{"type": "turn.completed", "usage": {{"input_tokens": 1, "output_tokens": 1}}}}))
''')


@pytest.fixture
def fake_codex(tmp_path, monkeypatch):
    path = tmp_path / "bin" / "codex"
    path.parent.mkdir()
    path.write_text(FAKE_CODEX.format(python=sys.executable), encoding="utf-8")
    path.chmod(0o755)
    log = tmp_path / "codex.log"
    monkeypatch.setenv("FAKE_CODEX_LOG", str(log))
    monkeypatch.setenv("PATH", f"{path.parent}{os.pathsep}{os.environ['PATH']}")
    return log


def _calls(log):
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def test_codex_backend_threads_and_resume(ws, fake_codex):
    ws.save_config({"provider": "codex", "model": None})
    agent = Agent(ws)
    assert isinstance(agent.provider, CodexBackend)
    events = []
    assert agent.run("hello", on_event=events.append) == "echo: hello"
    assert agent.run("again") == "echo: again"

    first, second = _calls(fake_codex)
    assert first["args"][:2] == ["exec", "--json"] and "resume" not in first["args"]
    assert "--dangerously-bypass-approvals-and-sandbox" in first["args"]
    assert first["args"][-1] == "-" and first["prompt"] == "hello"
    overrides = [first["args"][i + 1] for i, a in enumerate(first["args"]) if a == "-c"]
    dev = next(o for o in overrides if o.startswith("developer_instructions="))
    assert "SOUL.md" in json.loads(dev.split("=", 1)[1])  # valid string with the mishmish's files
    assert any(o.startswith("mcp_servers.mishmish.args=") and '"mcp"' in o for o in overrides)
    assert 'MISHMISH_CHANNEL = "terminal"' in " ".join(overrides)
    assert second["args"][-3:] == ["resume", "thread-123", "-"]
    assert [e.kind for e in events][:2] == ["tool_call", "text"]


def test_codex_failure_is_reported(ws, tmp_path, monkeypatch):
    bad = tmp_path / "codex-bad"
    bad.write_text(f"#!{sys.executable}\nimport sys\nsys.stdin.read()\nprint('Not logged in. Run codex login', file=sys.stderr)\nsys.exit(1)\n", encoding="utf-8")
    bad.chmod(0o755)
    ws.save_config({"provider": "codex", "codex": {"command": str(bad)}})
    reply = Agent(ws).run("hi")  # the mishmish stays up and says what's wrong
    assert "signed in" in reply or "sign-in" in reply


def test_codex_missing_binary(ws, monkeypatch):
    ws.save_config({"provider": "codex", "codex": {"command": "definitely-not-codex"}})
    with pytest.raises(WorkspaceError, match="npm install -g @openai/codex"):
        make_provider(ws)


def test_anthropic_oauth_uses_profile(ws, tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path / "anthropic"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-be-used")
    ws.save_config({"anthropic": {"auth": "oauth", "profile": "mishmish"}})
    with pytest.raises(WorkspaceError, match="Not signed in"):
        make_provider(ws)

    created = {}

    class FakeAnthropic:
        def __init__(self, **kwargs):
            created.update(kwargs)

    (tmp_path / "anthropic" / "credentials").mkdir(parents=True)
    (tmp_path / "anthropic" / "credentials" / "mishmish.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr("anthropic.Anthropic", FakeAnthropic)
    provider = make_provider(ws)
    assert created == {"profile": "mishmish"}
    assert isinstance(provider.client, FakeAnthropic)


def test_auth_menu_codex(ws, fake_codex, monkeypatch):
    monkeypatch.setenv("FAKE_CODEX_LOGGED_IN", "1")
    answers = iter(["3", "", ""])  # ChatGPT, reuse existing login, default model
    monkeypatch.setattr("builtins.input", lambda p="": next(answers))
    assert cli._auth_flow(ws) is True
    assert ws.config["provider"] == "codex" and ws.config["model"] is None


def test_auth_menu_claude_oauth_without_ant(ws, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_CONFIG_DIR", str(tmp_path / "anthropic"))
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setattr("builtins.input", lambda p="": "1")
    assert cli._auth_flow(ws) is False
    assert "brew install anthropics/tap/ant" in capsys.readouterr().out
    assert ws.config["anthropic"]["auth"] == "api_key"  # unchanged


def test_mcp_server_over_stdio(ws):
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "channel_status", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 4, "method": "nope"},
    ]
    env = {**os.environ, "PYTHONPATH": os.path.join(os.path.dirname(__file__), "..", "src")}
    proc = subprocess.run(
        [sys.executable, "-m", "mishmish", "--home", str(ws.root), "mcp"],
        input="\n".join(json.dumps(m) for m in msgs) + "\n", capture_output=True, text=True, env=env, timeout=30,
    )
    replies = [json.loads(line) for line in proc.stdout.splitlines()]
    assert [r["id"] for r in replies] == [1, 2, 3, 4]
    assert replies[0]["result"]["serverInfo"]["name"] == "mishmish"
    assert {t["name"] for t in replies[1]["result"]["tools"]} == {
        "notify", "setup_channel", "channel_status", "use_skill", "create_skill", "record_lesson", "recall_lessons", "lesson_applied",
        "share_experience", "propose_delegation", "draft_mission", "draft_watch", "whats_new", "set_statusline", "new_chat", "recall_chats",
        "transcribe_audio", "manage_voice",
        "change_settings", "show_settings", "undo_settings_change", "approve"}  # approve: Claude Code's permission prompt
    assert '"telegram"' in replies[2]["result"]["content"][0]["text"]
    assert replies[3]["error"]["code"] == -32601
