import json
import subprocess
import time

import pytest

from conftest import as_owner
from mishmish import (accounts, approval_bridge, brain_cli, brains, cli, homestore,
                      permissions, quota_refresh, safety, tools)
from mishmish.agent import Agent
from mishmish.dashboard import DashboardApp
from mishmish.mcp_server import MCPServer
from mishmish.providers.claude_code import ClaudeCodeBackend
from mishmish.providers.codex_backend import CodexBackend
from mishmish.router import Router
from test_brain_survival import FakeBackend

pytestmark = pytest.mark.real_defaults


def test_profiles_are_local_and_reversible(ws, capsys):
    (ws.root / "config.json").write_text(json.dumps({"safety": {"profile": "autonomous"}}))
    ws.reload()
    assert permissions.selected(ws) == "legacy"
    assert cli.main(["--home", str(ws.root), "permissions", "developer"]) == 0
    ws.reload()
    assert permissions.selected(ws) == "developer"
    assert json.loads((ws.root / "config.local.json").read_text())["safety"]["profile"] == "developer"
    assert cli.main(["--home", str(ws.root), "doctor"]) == 0
    assert "Project writes verified" in capsys.readouterr().out
    assert not list(ws.project_root.glob(".mish-check-*"))
    for channel in ("heartbeat", "telegram", "discord"):
        assert permissions.profile(ws, channel) == "legacy"
        assert "idle local" in permissions.command(ws, "/permissions autonomous", channel)
    assert "idle local" in permissions.command(ws, "/permissions autonomous", busy=True)
    assert "developer" in permissions.command(ws, "/permissions")
    assert "legacy" in permissions.command(ws, "/permissions legacy")


def test_dashboard_switch_is_a_command_not_a_model_turn(ws):
    app = DashboardApp(ws, agent=object(), token="test")
    assert "developer" in app.chat("/permissions developer")["reply"]
    assert permissions.selected(ws) == "developer"
    assert "Assistant folder" in app.chat("/doctor")["reply"]
    app.settings({"profile": "assistant"})
    assert permissions.selected(ws) == "assistant"
    with pytest.raises(ValueError):
        app.settings({"profile": "everything"})


def test_project_toolbox_and_provider_controls(ws, monkeypatch):
    tools.RUNTIME.channel = "terminal"
    box = tools.ToolBox(ws)
    permissions.command(ws, "/permissions developer")
    assert not box.run("write_file", {"path": "src/example", "content": "hello"}).is_error
    assert (ws.project_root / "src/example").read_text() == "hello"
    assert box.run("delete_file", {"path": "src/example"}).is_error
    assert box.run("write_file", {"path": ".mishmish/config.local.json", "content": "{}"}).is_error
    args = CodexBackend(ws).build_command("p", "terminal", None)
    assert args[args.index("-C") + 1] == str(ws.project_root)
    assert "read-only" in args
    assert "Read,Glob,Grep" in ClaudeCodeBackend(ws).build_command("p", "terminal", {})
    as_owner(ws)
    monkeypatch.setenv("MISHMISH_PERSON", "7")
    monkeypatch.setenv("MISHMISH_PRIVATE", "1")
    assert "write_file" not in MCPServer(ws, "telegram").toolbox.tools
    tools.set_turn("terminal")
    permissions.command(ws, "/permissions assistant")
    tools.RUNTIME.approver = lambda r: safety.ALLOW
    assert not box.run("read_file", {"path": "src/example"}).is_error
    assert box.run("write_file", {"path": "src/example", "content": "oops"}).is_error
    assert box.run("bash", {"command": "git status"}).is_error
    assert "bash" not in MCPServer(ws, "terminal").toolbox.tools
    assert "disabled" in Agent(ws).delegate_command("codex", "edit it")


def test_profile_cannot_override_strictness(ws):
    permissions.set_profile(ws, "autonomous")
    ws.save_config({"safety": {"mode": "strict"}})
    assert permissions.profile(ws, "terminal") == "assistant"
    ws.save_config({"safety": {"mode": "free"}, "codex": {"sandbox": "read-only"}})
    assert permissions.profile(ws, "terminal") == "assistant"


@pytest.mark.parametrize("command", ["git push", "git reset --hard", "rm -r .", "npm test; git push",
                                     "git add ../foo", "git commit -m $(id)", "git commit -m x && ls"])
def test_risky_commands_always_need_one_time_consent(ws, command):
    permissions.set_profile(ws, "autonomous")
    calls = []
    args = {"command": command}
    assert safety.check(ws, "bash", args, "terminal", lambda r: calls.append(r) or safety.ALWAYS)
    assert calls and not calls[0].offer_always
    assert safety.check(ws, "bash", args, "terminal", lambda r: safety.ALLOW) is None


def test_install_and_build_policy(ws):
    for level in ("developer", "autonomous"):
        permissions.set_profile(ws, level)
        assert safety.check(ws, "bash", {"command": "npm run build"}, "cli", None) is None
        assert bool(safety.check(ws, "bash", {"command": "npm ci"}, "cli", None)) == (level == "developer")


def test_external_symlink_is_not_project_access(ws, tmp_path_factory):
    external = tmp_path_factory.mktemp("outside")
    (ws.project_root / "escape").symlink_to(external, target_is_directory=True)
    tools.RUNTIME.channel = "terminal"
    permissions.set_profile(ws, "developer")
    assert tools.ToolBox(ws).run("write_file", {"path": "escape/test", "content": "bad"}).is_error
    assert not (external / "test").exists()


def test_real_mcp_edit_and_git_commit_in_fixture(ws, monkeypatch):
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(key, raising=False)
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ws.project_root, text=True)
    git("init", "-q")
    git("config", "user.email", "test@example.org")
    git("config", "user.name", "Test")
    git("config", "commit.gpgsign", "false")
    permissions.set_profile(ws, "developer")
    server = MCPServer(ws, "terminal")
    def call(name, **args):
        return server._dispatch("tools/call", {"name": name, "arguments": args})
    assert not call("write_file", path="file.txt", content="hello")["isError"]
    assert not call("bash", command="git add -- file.txt")["isError"]
    assert not call("bash", command='git commit -m "test edit"')["isError"]
    assert git("show", "HEAD:file.txt") == "hello"
    permissions.set_profile(ws, "assistant")
    assert call("write_file", path="file.txt", content="bad")["isError"]


@pytest.mark.skipif(not approval_bridge.available(), reason="requires local socket")
def test_mcp_approval_returns_to_chat(ws, monkeypatch):
    permissions.set_profile(ws, "developer")
    seen = []
    with approval_bridge.Bridge(ws, "terminal", lambda r: seen.append(r.detail) or safety.DENY) as bridge:
        for key, value in bridge.env.items():
            monkeypatch.setenv(key, value)
        result = MCPServer(ws, "terminal")._dispatch("tools/call", {"name": "bash", "arguments": {"command": "git push"}})
        assert result["isError"]
        assert "git push" in seen[0]


def test_best_account_starts_requested_work_with_context(ws, monkeypatch):
    ws.save_config({"provider": "codex", "brains": {"mode": "auto"}})
    monkeypatch.setattr(brains, "program_path", lambda w, p: "/fake/" + p)
    monkeypatch.setattr(accounts, "all_accounts", lambda kind: ["default", "berry", "blocked"])
    monkeypatch.setattr(brain_cli, "login_ok", lambda *a: True)
    monkeypatch.setattr(quota_refresh, "is_stale", lambda w: False)
    ws.save_config({"brains": {"blocked": ["claude_code@blocked"]}})
    for name, used in (("default", 97), ("berry", 25), ("blocked", 1)):
        homestore.save_usage("claude_code:" + name, {"checked_at": time.time(),
                             "windows": [{"name": "five_hour", "used_percent": used}]})
    backends = {}
    router = Router(ws, factory=lambda w, s: backends.setdefault(s.key, FakeBackend(s.name)))
    agent = Agent(ws, router=router)
    assert agent.run("first task") == "ok"
    assert agent.run("work on section 3 using claude code that have the most usage") == "ok"
    assert agent.last_turns["terminal"]["brain"] == "claude_code@berry"
    prompt = backends["claude_code:berry"].prompts[-1]
    assert "first task" in prompt and "work on section 3" in prompt
    assert brains.resolve_chain(ws)[0].account == "berry"
    assert "No task started" in agent.run("/brain best codex build something")


def test_chat_switches_profiles_without_sending_a_prompt(ws, monkeypatch):
    from mishmish.channels.terminal import _chat

    backend = FakeBackend("codex")
    lines = iter(["/permissions developer", "/permissions autonomous", "/permissions assistant", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(lines))
    _chat(Agent(ws, provider=backend), None)
    assert not backend.prompts
    assert permissions.selected(ws) == "assistant"


def test_profile_switch_starts_fresh_thread_with_conversation(ws, monkeypatch):
    ws.save_config({"provider": "codex"})
    monkeypatch.setattr(brains, "program_path", lambda w, k: "/fake/" + k)
    backend = FakeBackend("codex")
    agent = Agent(ws, router=Router(ws, factory=lambda w, s: backend))
    assert agent.run("remember my test plan") == "ok"
    permissions.set_profile(ws, "developer")
    original = backend.run_turn
    def run(prompt, state, channel, emit):
        assert "thread_id" not in state
        return original(prompt, state, channel, emit)
    backend.run_turn = run
    assert agent.run("continue") == "ok"
    assert "remember my test plan" in backend.prompts[-1]


def test_dashboard_trust_only_applies_to_new_projects(tmp_path):
    from mishmish import projects

    fresh = projects.create(str(tmp_path), provider="codex", trust_project=True)
    assert permissions.selected(fresh) == "developer"
    permissions.set_profile(fresh, "assistant")
    assert permissions.selected(projects.create(str(tmp_path), trust_project=True)) == "assistant"
