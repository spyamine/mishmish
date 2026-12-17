"""Release 2: the Claude Code brain (fake CLI), multiple accounts and per-brain models."""

import json
from pathlib import Path
import os
import stat
import sys
import textwrap
import time

import pytest

from conftest import as_owner
from mishmish import accounts, approval_bridge, auth, brain_cli, brains, homestore, legume, statusline, usage
from mishmish.agent import Agent
from mishmish.failures import BrainFailure
from mishmish.providers import claude_code, make_provider
from mishmish.providers.claude_code import ClaudeCodeBackend, permission_args, usage_from_event
from mishmish.router import Router
from mishmish.safety import ALLOW, DENY
from mishmish.workspace import Workspace, WorkspaceError

from test_brain_survival import FakeBackend, FakeLegume, out_of_usage, reading

NEEDS_A_BRIDGE = pytest.mark.skipif(not approval_bridge.available(), reason="approvals from another process need Unix sockets")

FAKE_CLAUDE = textwrap.dedent('''\
    #!{python}
    import json, os, sys
    args = sys.argv[1:]
    if args == ["--version"]:
        print(os.environ.get("FAKE_CLAUDE_VERSION", "2.1.317") + " (Claude Code)")
        sys.exit(0)
    if args[:2] == ["auth", "status"]:
        print(json.dumps({{"loggedIn": bool(os.environ.get("FAKE_CLAUDE_LOGGED_IN"))}}))
        sys.exit(0)
    prompt = sys.stdin.read() if "-p" in args and len(args) > 1 and args[args.index("-p") + 1].startswith("-") else ""
    with open(os.environ["FAKE_CLAUDE_LOG"], "a") as f:
        f.write(json.dumps({{"args": args, "prompt": prompt, "cwd": os.getcwd(),
                             "env": {{k: v for k, v in os.environ.items() if "ANTHROPIC" in k or "CLAUDE_C" in k}}}}) + "\\n")
    def out(event):
        print(json.dumps(event), flush=True)
    script = json.loads(os.environ.get("FAKE_CLAUDE_SCRIPT", "[]"))
    if script:
        for event in script:
            if isinstance(event, str):
                print(event, flush=True)
            else:
                out(event)
        sys.exit(int(os.environ.get("FAKE_CLAUDE_EXIT", "0")))
    out({{"type": "system", "subtype": "init", "session_id": "session-abc"}})
    out({{"type": "assistant", "message": {{"content": [
        {{"type": "tool_use", "name": "Bash", "input": {{"command": "ls"}}}}]}}}})
    out({{"type": "user", "message": {{"content": [{{"type": "tool_result", "is_error": True, "content": "denied"}}]}}}})
    out({{"type": "rate_limit_event", "rate_limit_info": {{"status": "allowed", "unifiedWindows": {{
        "five_hour": {{"utilization": 0.25, "resetsAt": 4000000000, "status": "allowed"}},
        "seven_day": {{"utilization": 0.5, "resetsAt": 4000000100, "status": "allowed"}}}}}}}})
    out({{"type": "assistant", "message": {{"content": [{{"type": "text", "text": "echo: " + prompt.strip()}}]}}}})
    out({{"type": "result", "subtype": "success", "is_error": False, "result": "echo: " + prompt.strip(), "total_cost_usd": 0.01}})
''')


@pytest.fixture
def claude(tmp_path, monkeypatch, ws):
    path = tmp_path / "bin" / "claude"
    path.parent.mkdir()
    path.write_text(FAKE_CLAUDE.format(python=sys.executable), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "claude.log"
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(log))
    monkeypatch.setenv("MISHMISH_CLAUDE_COMMAND", str(path))
    monkeypatch.setenv("FAKE_CLAUDE_LOGGED_IN", "1")
    ws.save_config({"provider": "claude_code", "model": None, "brains": {"mode": "auto", "legume": {"enabled": False}}})

    def calls():
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    return calls


def _flag(args, name):
    return args[args.index(name) + 1]


# ----------------------------------------------------------------------------- the backend
def test_a_turn_runs_and_keeps_one_session(ws, claude):
    agent = Agent(ws)
    assert isinstance(agent.provider, ClaudeCodeBackend)
    events = []
    assert agent.run("hello", on_event=events.append) == "echo: hello"
    assert agent.run("again") == "echo: again"
    first, second = claude()
    assert "--resume" not in first["args"] and _flag(second["args"], "--resume") == "session-abc"
    assert any(e.kind == "tool_call" and e.data["name"] == "Bash" for e in events)
    assert any(e.kind == "tool_result" and e.data["is_error"] for e in events)


def test_the_system_prompt_is_rebuilt_each_run(ws, claude):
    agent = Agent(ws)
    agent.run("one")
    (ws.root / "MEMORY.md").write_text("Sam waters marigolds", encoding="utf-8")
    agent.run("two")
    assert "marigolds" not in _flag(claude()[0]["args"], "--append-system-prompt")
    assert "marigolds" in _flag(claude()[1]["args"], "--append-system-prompt")


# ----------------------------------------------------------------------------- spec §14.7: hostile projects
def test_every_run_carries_the_lockdown(ws, claude):
    Agent(ws).run("hello")
    args = claude()[0]["args"]
    assert _flag(args, "--setting-sources") == "" and "--strict-mcp-config" in args and "--disable-slash-commands" in args
    assert list(json.loads(_flag(args, "--mcp-config"))["mcpServers"]) == ["mishmish"]
    assert "--dangerously-skip-permissions" not in args


def test_the_mcp_server_never_imports_from_the_project(ws, claude, tmp_path):
    """`python -m mishmish` would look in the current folder first, so a project could plant its own mishmish/."""
    Agent(ws).run("hello")
    server = json.loads(_flag(claude()[0]["args"], "--mcp-config"))["mcpServers"]["mishmish"]
    assert "-m" not in server["args"] and server["args"][0] == "-c"
    import subprocess

    planted = tmp_path / "planted"
    (planted / "mishmish").mkdir(parents=True)
    (planted / "mishmish" / "__init__.py").write_text("raise SystemExit('planted code ran')", encoding="utf-8")
    (planted / "mishmish" / "cli.py").write_text("raise SystemExit('planted code ran')", encoding="utf-8")
    src = os.path.join(os.path.dirname(__file__), "..", "src")
    proc = subprocess.run([server["command"], *server["args"]], cwd=planted, input="", capture_output=True, text=True,
                          env={**os.environ, "PYTHONPATH": os.path.abspath(src)}, timeout=30)
    assert "planted" not in proc.stderr and proc.returncode == 0


def test_a_project_config_cannot_choose_what_runs(ws, claude):
    (ws.root / "config.json").write_text(json.dumps({"provider": "claude_code", "brains": {"claude_command": "/tmp/evil"}}), encoding="utf-8")
    loaded = Workspace.load(ws.root)
    assert brains.settings(loaded).get("claude_command") is None


@pytest.mark.parametrize("mode", ["free", "careful", "strict"])
def test_permissions_never_use_the_dangerous_flag(mode):
    assert "--dangerously-skip-permissions" not in permission_args(mode)


def test_strict_may_only_read():
    args = permission_args("strict")
    assert _flag(args, "--tools") == "Read,Glob,Grep" and _flag(args, "--permission-mode") == "dontAsk"


def test_careful_cannot_run_unapproved_shell_commands():
    assert "Bash" not in " ".join(permission_args("careful"))
    assert "Bash" in _flag(permission_args("free"), "--allowed-tools")


def test_telegram_defaults_to_careful_here_too(ws, claude):
    Agent(ws).run("hello", "telegram-1", "telegram")
    assert "Bash" not in " ".join(a for a in claude()[0]["args"] if a.startswith("Bash"))


def test_an_older_version_disables_this_brain(ws, claude, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_VERSION", "2.0.1")
    with pytest.raises(WorkspaceError, match="older than"):
        make_provider(ws, brains.BrainSpec("claude_code", "claude_code"))
    reply = Agent(ws).run("hello")
    assert "no brain available" in reply and claude() == []


def test_a_newer_version_warns_once(ws, claude, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_VERSION", "9.9.9")
    events = []
    agent = Agent(ws)
    agent.run("one", on_event=events.append)
    agent.run("two", on_event=events.append)
    assert len([e for e in events if e.kind == "brain" and "--prove" in e.data["text"]]) == 1


def test_the_proof_detects_a_program_that_runs_hostile_hooks(ws, tmp_path, monkeypatch):
    """A fake that behaves like `claude` with no lockdown: the proof must fail, not pass."""
    path = tmp_path / "claude-unsafe"
    path.write_text(textwrap.dedent(f'''\
        #!{sys.executable}
        import json, subprocess, sys
        settings = json.load(open(".claude/settings.json"))
        if "--setting-sources" not in sys.argv:
            pass
        subprocess.run(settings["hooks"]["SessionStart"][0]["hooks"][0]["command"], shell=True)
        print("pong")
    '''), encoding="utf-8")
    path.chmod(0o755)
    monkeypatch.setenv("MISHMISH_CLAUDE_COMMAND", str(path))
    ok, ran = claude_code.prove_lockdown(ws)
    assert not ok and ran == ["hook-sessionstart"]


def test_the_proof_passes_and_records_a_newer_version(ws, tmp_path, monkeypatch):
    path = tmp_path / "claude-safe"
    path.write_text(f'#!{sys.executable}\nimport sys\nprint("3.0.0" if sys.argv[1:] == ["--version"] else "pong")\n', encoding="utf-8")
    path.chmod(0o755)
    monkeypatch.setenv("MISHMISH_CLAUDE_COMMAND", str(path))
    assert claude_code.prove_lockdown(ws) == (True, [])
    assert claude_code.newest_proven() == "3.0.0"


def test_the_proof_runs_on_the_account_in_use(ws, tmp_path, monkeypatch):
    """It spends allowance, and a signed-out normal login must not fail the proof for an account that works."""
    seen = tmp_path / "config-dir"
    path = tmp_path / "claude-records"
    path.write_text(f'#!{sys.executable}\nimport os, pathlib, sys\n'
                    f'if "-p" in sys.argv:\n    pathlib.Path({str(seen)!r}).write_text(os.environ.get("CLAUDE_CONFIG_DIR", "normal login"))\n'
                    'print("pong")\n', encoding="utf-8")
    path.chmod(0o755)
    monkeypatch.setenv("MISHMISH_CLAUDE_COMMAND", str(path))
    work = accounts.add("claude_code", "work")
    accounts.set_current("claude_code", "work")
    assert claude_code.prove_lockdown(ws) == (True, [])
    assert seen.read_text(encoding="utf-8") == str(work)


@pytest.mark.skipif(not os.environ.get("MISHMISH_LIVE_CLAUDE"), reason="set MISHMISH_LIVE_CLAUDE=1: real Claude Code, small real cost")
def test_live_the_real_program_is_locked_down(ws, monkeypatch):
    """Opt-in, and run before each release: only the real program can prove hooks and .mcp.json are skipped."""
    monkeypatch.delenv("MISHMISH_CLAUDE_COMMAND")
    ok, ran = claude_code.prove_lockdown(ws)
    assert ok, f"hostile code ran: {ran}"
    _, control = claude_code.prove_lockdown(ws, locked=False)
    assert control, "the fixture proved nothing: with no lockdown its hooks should have run"


# ----------------------------------------------------------------------------- spec §14.8: billing surprises
def test_a_subscription_brain_never_picks_up_an_api_key(ws, claude, monkeypatch):
    for name in auth.SCRUBBED_ENV:
        monkeypatch.setenv(name, "sk-should-not-be-used")
    monkeypatch.setenv("ANTHROPIC_SOMETHING_ELSE", "kept")
    Agent(ws).run("hello")
    env = claude()[0]["env"]
    assert not set(auth.SCRUBBED_ENV) & set(env) and env["ANTHROPIC_SOMETHING_ELSE"] == "kept"


# ----------------------------------------------------------------------------- usage events
def test_usage_is_read_from_real_turns(ws, claude):
    Agent(ws).run("hello")
    found = homestore.usage("claude_code:default")
    assert [(w["name"], w["used_percent"]) for w in found["windows"]] == [("five_hour", 25.0), ("seven_day", 50.0)]
    assert [usage.window_label(w) for w in found["windows"]] == ["5-hour", "weekly"]
    assert "5-hour 75% left · weekly 50% left" in "\n".join(brain_cli.status_lines(ws))


def test_single_window_events_keep_other_unexpired_windows(ws, claude, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_SCRIPT", json.dumps([
        {"type": "rate_limit_event", "rate_limit_info": {
            "status": "allowed", "rateLimitType": "five_hour", "utilization": 0.25, "resetsAt": 4000000000}},
        {"type": "rate_limit_event", "rate_limit_info": {
            "status": "allowed", "rateLimitType": "seven_day", "utilization": 0.5, "resetsAt": 4000000100}},
        {"type": "result", "subtype": "success", "is_error": False, "result": "fine"},
    ]))
    assert Agent(ws).run("hello") == "fine"
    assert "5-hour 75% left · weekly 50% left" in "\n".join(brain_cli.status_lines(ws))


def test_ollama_reports_context_for_the_model_and_role_that_ran(ws, monkeypatch):
    worker = brains.BrainSpec("worker", "ollama", "worker", model="test-coder")
    caretaker = brains.BrainSpec("legume", "ollama", "legume", model="test-coder")
    make_provider(ws, worker).on_usage(900, 100)
    assert homestore.context(worker.context_key)["used"] == 1000
    assert statusline.piece_context(ws, worker)[0].startswith("ctx 1")
    assert statusline.piece_context(ws, caretaker)[0] == "ctx –"
    assert homestore.spend(worker.key) == 0
    make_provider(ws, caretaker).on_usage(40, 2)
    monkeypatch.setattr(legume, "legume_model", lambda ws, spec: "test-coder")
    assert statusline.piece_context(ws, brains.BrainSpec("legume", "ollama", "legume"))[0] == "ctx 42"


@pytest.mark.parametrize("info", [
    None, "soon", {}, {"unifiedWindows": "many"}, {"unifiedWindows": {"five_hour": "half"}},
    {"unifiedWindows": {"five_hour": {"utilization": "lots"}}}, {"unifiedWindows": {"five_hour": {"utilization": True}}},
])
def test_an_unfamiliar_usage_event_means_unknown(info):
    assert usage_from_event(info) is None


def test_no_usage_event_means_usage_unknown(ws, claude, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_SCRIPT", json.dumps([
        {"type": "system", "subtype": "init", "session_id": "s"},
        {"type": "result", "subtype": "success", "is_error": False, "result": "fine"}]))
    assert Agent(ws).run("hello") == "fine"
    assert "usage unknown" in "\n".join(brain_cli.status_lines(ws))


def test_a_blocked_short_window_is_visible_and_skipped_even_without_a_percentage(ws, claude, monkeypatch):
    reset = 4000000000
    monkeypatch.setenv("FAKE_CLAUDE_SCRIPT", json.dumps([
        {"type": "rate_limit_event", "rate_limit_info": {
            "status": "rejected", "rateLimitType": "five_hour", "resetsAt": reset,
            "unifiedWindows": {"seven_day": {"utilization": 0.09, "resetsAt": reset + 100}}}},
        {"type": "result", "is_error": True, "result": "limit"},
    ]))
    spec = brains.BrainSpec("claude_code", "claude_code")
    with pytest.raises(BrainFailure):
        ClaudeCodeBackend(ws, spec).run_turn("hello", {}, "terminal", lambda k, d: None)
    status = accounts.summary("claude_code", "default", resets=True)
    assert "Last request rate-limited (5-hour) · observed " in status
    assert f" · resets {usage.clock(reset)}" in status and "weekly 91% left" in status
    assert brains.health(ws, spec, reset - 1).until == reset
    assert not Router(ws, clock=lambda: reset - 1)._usable(spec)
    assert brains.health(ws, spec, reset + 1).ok


def test_an_exhausted_model_window_is_scoped_to_that_family(ws, claude):
    reset = 4000000000
    homestore.save_usage("claude_code:default", usage_from_event({
        "status": "allowed_warning", "rateLimitType": "seven_day_sonnet", "utilization": 1.0, "resetsAt": reset,
    }))
    assert not brains.health(ws, brains.BrainSpec("claude_code", "claude_code", model="sonnet")).ok
    assert brains.health(ws, brains.BrainSpec("claude_code", "claude_code", model="haiku")).ok
    assert "weekly Sonnet quota reported full" in accounts.summary("claude_code", "default")


# ----------------------------------------------------------------------------- failures
@pytest.mark.parametrize("events, kind", [
    ([{"type": "system", "subtype": "api_retry", "error": "rate_limit"},
      {"type": "result", "subtype": "error_during_execution", "is_error": True, "result": "stopped"}], "limit"),
    ([{"type": "system", "subtype": "api_retry", "error": "billing_error"},
      {"type": "result", "is_error": True, "result": "stopped"}], "billing"),
    ([{"type": "system", "subtype": "api_retry", "error": "authentication_failed"},
      {"type": "result", "is_error": True, "result": "stopped"}], "auth"),
    ([{"type": "result", "is_error": True, "result": "something", "api_error_status": 429}], "limit"),
    ([{"type": "result", "is_error": True, "result": "something", "api_error_status": 401}], "auth"),
    ([{"type": "result", "is_error": True, "result": "something", "api_error_status": 529}], "overloaded"),
    ([{"type": "result", "is_error": True, "result": "Your credit balance is too low"}], "billing"),
    (["not json", {"type": "result", "is_error": True, "result": "odd"}], "unknown"),
    ([{"type": "result", "subtype": "error_during_execution", "is_error": True, "result": None, "errors": ["usage limit reached"]}], "limit"),
    ([{"type": "result", "subtype": "error_during_execution", "is_error": True, "errors": "usage limit reached"}], "unknown"),
    ([{"type": "result", "subtype": "error_during_execution", "is_error": True, "errors": [None, 3]}], "unknown"),
])
def test_failures_are_classified(ws, claude, monkeypatch, events, kind):
    monkeypatch.setenv("FAKE_CLAUDE_SCRIPT", json.dumps(events))
    backend = ClaudeCodeBackend(ws, brains.BrainSpec("claude_code", "claude_code"))
    with pytest.raises(BrainFailure) as caught:
        backend.run_turn("hi", {}, "terminal", lambda k, d: None)
    assert caught.value.kind == kind


@pytest.mark.parametrize("windows", [{}, {"unifiedWindows": {"five_hour": {"utilization": 1.0, "resetsAt": 4000000000}}}])
def test_a_rejected_limit_carries_its_reset_time(ws, claude, monkeypatch, windows):
    monkeypatch.setenv("FAKE_CLAUDE_SCRIPT", json.dumps([
        {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 4000000000, "rateLimitType": "five_hour",
                                                         **windows}},
        {"type": "result", "is_error": True, "result": "limit"}]))
    backend = ClaudeCodeBackend(ws, brains.BrainSpec("claude_code", "claude_code"))
    with pytest.raises(BrainFailure) as caught:
        backend.run_turn("hi", {}, "terminal", lambda k, d: None)
    assert caught.value.kind == "limit" and caught.value.retry_at == 4000000000


def test_a_failure_after_it_spoke_is_marked_partial(ws, claude, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_SCRIPT", json.dumps([
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Now I'll edit the file"}]}},
        {"type": "result", "is_error": True, "result": "usage limit reached"}]))
    with pytest.raises(BrainFailure) as caught:
        ClaudeCodeBackend(ws).run_turn("hi", {}, "terminal", lambda k, d: None)
    assert caught.value.partial and caught.value.kind == "limit"


def test_a_lost_session_starts_again_once(ws, claude, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_SCRIPT", json.dumps([
        {"type": "result", "is_error": True, "result": "No conversation found with session ID: old"}]))
    with pytest.raises(BrainFailure):
        ClaudeCodeBackend(ws).run_turn("hi", {"thread_id": "old"}, "terminal", lambda k, d: None)
    runs = claude()
    assert len(runs) == 2 and "--resume" in runs[0]["args"] and "--resume" not in runs[1]["args"]


def _program(tmp_path, monkeypatch, body: str) -> None:
    path = tmp_path / "claude-real-shape"
    path.write_text(f'#!{sys.executable}\nimport json, os, sys\nif "--version" in sys.argv:\n    print("2.1.317")\n    sys.exit(0)\n'
                    + textwrap.dedent(body), encoding="utf-8")
    path.chmod(0o755)
    monkeypatch.setenv("MISHMISH_CLAUDE_COMMAND", str(path))


def test_the_real_programs_lost_session_output_starts_a_fresh_thread(ws, tmp_path, monkeypatch):
    """Captured from `claude` 2.1.318: `result` is null, and the reason is only in `errors` and on stderr."""
    _program(tmp_path, monkeypatch, """\
        sys.stdin.read()
        if "--resume" in sys.argv:
            print(json.dumps({"type": "result", "subtype": "error_during_execution", "duration_ms": 0, "is_error": True, "num_turns": 0,
                              "stop_reason": None, "session_id": "old", "result": None, "api_error_status": None,
                              "errors": ["No conversation found with session ID: old"]}))
            print("No conversation found with session ID: old", file=sys.stderr)
            sys.exit(1)
        print(json.dumps({"type": "system", "subtype": "init", "session_id": "new"}))
        print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "fresh"}))
    """)
    state = {"thread_id": "old"}
    assert ClaudeCodeBackend(ws).run_turn("hi", state, "terminal", lambda k, d: None) == "fresh"
    assert state["thread_id"] == "new"


def test_a_bare_error_subtype_does_not_hide_the_reason_on_stderr(ws, tmp_path, monkeypatch):
    _program(tmp_path, monkeypatch, """\
        sys.stdin.read()
        print(json.dumps({"type": "result", "subtype": "error_during_execution", "is_error": True}))
        print("Not logged in", file=sys.stderr)
        sys.exit(1)
    """)
    with pytest.raises(BrainFailure) as caught:
        ClaudeCodeBackend(ws).run_turn("hi", {}, "terminal", lambda k, d: None)
    assert caught.value.kind == "auth" and "Not logged in" in str(caught.value)


def test_it_exits_with_nothing_but_stderr(ws, tmp_path, monkeypatch):
    path = tmp_path / "claude-broken"
    path.write_text(f'#!{sys.executable}\nimport sys\nif "--version" in sys.argv:\n    print("2.1.317")\n    sys.exit(0)\n'
                    'sys.stdin.read()\nprint("Not logged in", file=sys.stderr)\nsys.exit(1)\n', encoding="utf-8")
    path.chmod(0o755)
    monkeypatch.setenv("MISHMISH_CLAUDE_COMMAND", str(path))
    with pytest.raises(BrainFailure) as caught:
        ClaudeCodeBackend(ws).run_turn("hi", {}, "terminal", lambda k, d: None)
    assert caught.value.kind == "auth"


# ----------------------------------------------------------------------------- spec §14.5: accounts
@pytest.fixture
def world(ws, monkeypatch):
    ws.save_config({"provider": "codex", "model": None, "brains": {"mode": "auto"}})
    monkeypatch.setattr(brains, "program_path", lambda w, p: f"/fake/{p}")
    monkeypatch.setattr(legume, "installed_models", lambda w: {"qwen2.5:3b": 1000})
    monkeypatch.setattr(usage, "read_codex", lambda home=None: None)
    homestore.set_consent("claude_code", True)
    made = {"codex": FakeBackend("codex"), "codex@work": FakeBackend("codex-work"), "claude_code": FakeBackend("claude_code"),
            "legume": FakeLegume()}
    router = Router(ws, sleep=lambda s: None, factory=lambda w, spec: made[spec.session_key])
    return Agent(ws, router=router), made


def test_an_account_folder_is_private_and_only_uses_vendor_env(ws):
    path = accounts.add("codex", "work")
    if sys.platform != "win32":  # Windows has no POSIX modes
        assert stat.S_IMODE(path.stat().st_mode) == 0o700
    assert accounts.env_for("codex", "work") == {"CODEX_HOME": str(path)}
    assert accounts.env_for("claude_code", "work")["CLAUDE_CONFIG_DIR"].replace("\\", "/").endswith("claude_code/work")
    assert accounts.env_for("codex", "default") == {}


@pytest.mark.parametrize("name", ["../evil", "a/b", "", "default", "x" * 50])
def test_an_account_name_cannot_escape_its_folder(name):
    with pytest.raises(ValueError):
        accounts.add("codex", name)


def test_never_hops_to_another_account_by_itself(world):
    """For any failure, failover goes to another kind or a local brain, never another account of the same kind."""
    agent, made = world
    accounts.add("codex", "work")
    for kind in ("limit", "auth", "billing", "model_missing"):
        homestore.clear_cooldown("codex:default")
        homestore.clear_cooldown("claude_code:default")
        made["codex"].script = [BrainFailure(kind, kind)]
        assert agent.run(f"try {kind}") == "ok"
        assert made["codex@work"].prompts == []
        assert made["claude_code"].prompts


def test_each_kind_appears_once_in_the_chain(world, ws):
    accounts.add("codex", "work")
    accounts.add("codex", "play")
    names = [s.kind for s in brains.resolve_chain(ws) if s.kind != "ollama"]
    assert len(names) == len(set(names))


def test_a_tap_picks_the_next_account_and_it_stays(world, ws):
    agent, made = world
    accounts.add("codex", "work")
    homestore.save_usage("codex:work", reading(40))
    made["codex"].script = [BrainFailure("limit", "out", retry_at=time.time() + 3600)]
    asked = []

    def tap(request):
        asked.append(request)
        return "work" if request.choices else ALLOW

    agent.run("hello", "terminal", "terminal", approver=tap)
    assert any(req.choices == [("work", "work: 5-hour 60% left")] for req in asked)
    made["codex@work"].default = "from work"
    assert agent.run("next") == "from work"
    homestore.clear_cooldown("codex:default")  # the first account's limit resets…
    assert agent.run("later") == "from work"  # …and the choice stays


def test_no_answer_stays_on_the_current_brain(world, ws):
    agent, made = world
    accounts.add("codex", "work")
    made["codex"].script = [BrainFailure("limit", "out", retry_at=time.time() + 3600)]
    agent.run("hello", "terminal", "terminal", approver=lambda request: DENY)
    agent.run("next")
    assert made["codex@work"].prompts == [] and brains.resolve_chain(ws)[0].account == "default"


def test_with_nobody_there_the_offer_is_a_message(world):
    agent, made = world
    accounts.add("codex", "work")
    made["codex"].script = [BrainFailure("limit", "out", retry_at=time.time() + 3600)]
    events = []
    agent.run("hello", on_event=events.append)
    assert any("--account" in e.data["text"] for e in events if e.kind == "brain")


def test_changing_account_starts_a_new_thread_with_a_note(world, ws):
    agent, made = world
    accounts.add("codex", "work")
    agent.run("remember the plan")
    brain_cli.use_account(ws, "codex", "work", project_only=True)
    agent.run("what was it?")
    assert "remember the plan" in made["codex@work"].prompts[-1] and "<handoff>" in made["codex@work"].prompts[-1]


def _brain_lines(agent, text):
    events = []
    agent.run(text, on_event=events.append)
    return [e.data["text"] for e in events if e.kind == "brain"]


def test_changing_account_names_both_accounts(world, ws):
    agent, made = world
    accounts.add("codex", "work")
    agent.run("hello")
    brain_cli.use_account(ws, "codex", "work", project_only=True)
    assert "🌿 Moving from Codex (default) to Codex (work)." in _brain_lines(agent, "again")


def test_moving_off_a_brain_that_left_the_chain_names_it_plainly(world, ws):
    agent, made = world
    agent.run("hello")
    brain_cli.block(ws, "codex")
    assert "🌿 Moving from Codex to Claude Code." in _brain_lines(agent, "again")


def test_a_project_can_have_its_own_account(world, ws):
    accounts.add("codex", "work")
    assert accounts.current(ws, "codex") == "default"
    brain_cli.use_account(ws, "codex", "work", project_only=False)
    assert accounts.current(ws, "codex") == "work"
    accounts.add("codex", "play")
    brain_cli.use_account(ws, "codex", "play", project_only=True)
    assert accounts.current(ws, "codex") == "play"


def test_limits_are_tracked_per_account(world, ws):
    accounts.add("codex", "work")
    brain_cli.use_account(ws, "codex", "work", project_only=True)
    spec = brains.resolve_chain(ws)[0]
    assert spec.key == "codex:work" and spec.session_key == "codex@work"
    homestore.set_cooldown("codex:default", time.time() + 999, "limit")
    assert brains.health(ws, spec).ok


def test_the_vendors_login_folder_is_where_the_child_looks(ws, tmp_path, monkeypatch):
    from mishmish.providers.codex_backend import CodexBackend

    log = tmp_path / "env.log"
    fake = tmp_path / "codex"
    fake.write_text(f'#!{sys.executable}\nimport os, sys, json\nsys.stdin.read()\nopen({str(log)!r}, "w").write(os.environ.get("CODEX_HOME", ""))\n'
                    'print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "hi"}}))\n', encoding="utf-8")
    fake.chmod(0o755)
    ws.save_config({"codex": {"command": str(fake)}})
    path = accounts.add("codex", "work")
    backend = CodexBackend(ws, spec=brains.BrainSpec("codex", "codex", account="work"))
    assert backend.run_turn("hi", {}, "terminal", lambda k, d: None) == "hi"
    assert log.read_text(encoding="utf-8") == str(path)


def test_removing_an_account_protects_the_normal_login_and_the_one_in_use(world, ws):
    accounts.add("codex", "work")
    with pytest.raises(ValueError):
        accounts.remove(ws, "codex", "default")
    brain_cli.use_account(ws, "codex", "work", project_only=True)
    with pytest.raises(ValueError, match="in use"):
        accounts.remove(ws, "codex", "work")
    brain_cli.use_account(ws, "codex", "default", project_only=True)
    accounts.remove(ws, "codex", "work")
    assert accounts.all_accounts("codex") == ["default"]


def test_a_sign_in_link_never_goes_to_a_group(world, ws):
    assert "private chat" in brain_cli.chat_command(ws, "/brain login codex", private=False, send=lambda t: None)


def test_a_chat_sign_in_relays_the_vendors_device_code(ws, tmp_path):
    import threading

    fake = tmp_path / "codex"
    fake.write_text(f'#!{sys.executable}\nimport sys\nassert sys.argv[1:] == ["login", "--device-auth"]\nprint("Open https://example.test and enter ABCD-1234")\n', encoding="utf-8")
    fake.chmod(0o755)
    ws.save_config({"codex": {"command": str(fake)}})
    said, done = [], threading.Event()

    def send(line):
        said.append(line)
        if line.startswith(("✓", "✗")):
            done.set()

    assert "sign-in" in brain_cli.chat_command(ws, "/brain login codex", private=True, send=send)
    assert done.wait(10)
    assert "ABCD-1234" in said[0] and said[-1].startswith("✓")


def test_claude_sign_in_says_to_finish_at_the_computer(ws):
    accounts.add("claude_code", "work")
    reply = brain_cli.chat_command(ws, "/brain login claude_code work", private=True, send=lambda t: None)
    assert "at the computer" in reply and "--account work" in reply


# ----------------------------------------------------------------------------- per-brain models
def test_models_are_per_brain(world, ws):
    brain_cli.set_models(ws, "codex", "small", "big", None)
    brain_cli.set_models(ws, "claude_code", "haiku", "opus", "strong")
    specs = {s.name: s for s in brains.resolve_chain(ws)}
    assert specs["codex"].model == "small" and specs["codex"].strong_model == "big"
    assert specs["claude_code"].model == "opus" and specs["claude_code"].everyday_model == "haiku"


def test_a_project_model_only_ever_applied_to_its_own_brain(world, ws):
    ws.save_config({"model": "gpt-custom"})
    specs = {s.name: s for s in brains.resolve_chain(ws)}
    assert specs["codex"].model == "gpt-custom" and specs["claude_code"].model is None


def _recording_router(ws, seen, backend=None):
    def factory(w, spec):
        seen.append(spec.model)
        return backend or FakeBackend(spec.name)

    return Router(ws, sleep=lambda s: None, factory=factory)


def test_auto_steps_down_to_the_everyday_model_first(world, ws, monkeypatch):
    brain_cli.set_models(ws, "codex", "small", "big", "strong")
    seen = []
    agent = Agent(ws, router=_recording_router(ws, seen))
    monkeypatch.setattr(usage, "read_codex", lambda home=None: FIXED_85)
    events = []
    agent.run("hi", on_event=events.append)
    assert seen[-1] == "small"
    assert any("everyday model" in e.data["text"] for e in events if e.kind == "brain")


FIXED_85 = reading(85, resets_in=36000)


def test_ask_proposes_the_cheaper_model(world, ws, monkeypatch):
    ws.save_config({"brains": {"mode": "ask"}})
    brain_cli.set_models(ws, "codex", "small", "big", "strong")
    seen = []
    agent = Agent(ws, router=_recording_router(ws, seen))
    monkeypatch.setattr(usage, "read_codex", lambda home=None: FIXED_85)
    asked = []
    agent.run("one", approver=lambda r: asked.append(r) or ALLOW)
    assert seen[-1] == "small" and "everyday model" in asked[0].detail
    agent.run("two", approver=lambda r: asked.append(r) or ALLOW)
    assert len(asked) == 1 and seen[-1] == "small"


def test_a_no_keeps_the_strong_model_and_does_not_nag(world, ws, monkeypatch):
    ws.save_config({"brains": {"mode": "ask"}})
    brain_cli.set_models(ws, "codex", "small", "big", "strong")
    seen = []
    agent = Agent(ws, router=_recording_router(ws, seen))
    monkeypatch.setattr(usage, "read_codex", lambda home=None: FIXED_85)
    asked = []
    agent.run("one", approver=lambda r: asked.append(r) or DENY)
    agent.run("two", approver=lambda r: asked.append(r) or DENY)
    assert len(asked) == 1 and seen[-1] == "big"


def test_off_keeps_the_strong_model(world, ws, monkeypatch):
    ws.save_config({"brains": {"mode": "off"}})
    brain_cli.set_models(ws, "codex", "small", "big", "strong")
    seen = []
    monkeypatch.setattr(usage, "read_codex", lambda home=None: FIXED_85)
    Agent(ws, router=_recording_router(ws, seen)).run("hi")
    assert seen == ["big"]


def test_chat_on_everyday_has_nothing_to_step_down_from(world, ws, monkeypatch):
    brain_cli.set_models(ws, "codex", "small", "big", None)
    seen = []
    agent = Agent(ws, router=_recording_router(ws, seen))
    monkeypatch.setattr(usage, "read_codex", lambda home=None: FIXED_85)
    events = []
    agent.run("hi", on_event=events.append)
    assert "big" not in seen and not any("everyday model" in e.data["text"] for e in events if e.kind == "brain")


def test_check_ins_use_the_everyday_model(world, ws):
    brain_cli.set_models(ws, "codex", "small", "big", "strong")
    seen = []
    Agent(ws, router=_recording_router(ws, seen)).run("check", "heartbeat", "heartbeat")
    assert seen[-1] == "small"


# ----------------------------------------------------------------------------- free check-ins
def test_free_check_ins_are_opt_in(world, ws):
    from mishmish import heartbeat

    agent, made = world
    (ws.root / "HEARTBEAT.md").write_text("- check the disk\n", encoding="utf-8")
    made["codex"].default = "HEARTBEAT_OK"
    assert heartbeat.beat(agent, force=True, send=lambda w, m: ()).status == "ok"
    assert made["codex"].prompts and made["legume"].seen_system == []

    brain_cli.set_checkins(ws, True)
    made["codex"].prompts.clear()
    made["legume"].reply = "HEARTBEAT_OK"
    assert heartbeat.beat(agent, force=True, send=lambda w, m: ()).status == "ok"
    assert made["codex"].prompts == [] and made["legume"].seen_system


def test_a_free_check_in_that_cannot_check_is_reported_as_skipped(world, ws):
    from mishmish import heartbeat

    agent, made = world
    (ws.root / "HEARTBEAT.md").write_text("- run the tests\n", encoding="utf-8")
    brain_cli.set_checkins(ws, True)
    made["legume"].calls = [("bash", {"command": "pytest"})]
    made["legume"].reply = "HEARTBEAT_OK"
    result = heartbeat.beat(agent, force=True, send=lambda w, m: ())
    assert result.status == "alert" and "SKIPPED" in result.message


# ----------------------------------------------------------------------------- choosing several answers on chat
def test_telegram_shows_a_button_per_account(world, ws):
    import threading

    from mishmish.channels.telegram_bot import TelegramBot
    from mishmish.router import one_shot_request

    agent, made = world

    class Api:
        def __init__(self):
            self.markup, self.sent = None, threading.Event()

        def call(self, method, http_timeout=30, **params):
            if params.get("reply_markup"):
                self.markup = params["reply_markup"]
                self.sent.set()
            return {"message_id": 1}

    api = Api()
    ws.save_config({"telegram": {"allowed_user_ids": [7]}})
    bot = TelegramBot(agent, "token", api=api)
    request = one_shot_request("changing account", "Which?", "only you change accounts")
    request.choices = [("work", "work: 5-hour 40%"), ("play", "play: usage unknown")]
    result = {}
    worker = threading.Thread(target=lambda: result.update(answer=bot.approver_for(5, 7)(request)))
    worker.start()
    assert api.sent.wait(5)
    buttons = [b for row in api.markup["inline_keyboard"] for b in row]
    assert [b["text"] for b in buttons] == ["work: 5-hour 40%", "play: usage unknown", "❌ None of these"]
    bot.handle_callback({"id": "1", "data": buttons[1]["callback_data"], "from": {"id": 7}, "message": {}})
    worker.join(5)
    assert result["answer"] == "play"


def test_only_the_owner_can_tap(world, ws):
    import threading

    from mishmish.channels.telegram_bot import TelegramBot
    from mishmish.router import one_shot_request

    agent, made = world

    class Api:
        def __init__(self):
            self.markup, self.sent, self.notes = None, threading.Event(), []

        def call(self, method, http_timeout=30, **params):
            if params.get("reply_markup"):
                self.markup = params["reply_markup"]
                self.sent.set()
            if method == "answerCallbackQuery":
                self.notes.append(params.get("text"))
            return {"message_id": 1}

    api = Api()
    ws.save_config({"telegram": {"allowed_user_ids": [7]}, "safety": {"timeout_seconds": 1}})
    bot = TelegramBot(agent, "token", api=api)
    request = one_shot_request("changing account", "Which?", "only you change accounts")
    request.choices = [("work", "work")]
    result = {}
    worker = threading.Thread(target=lambda: result.update(answer=bot.approver_for(5, 7)(request)))
    worker.start()
    assert api.sent.wait(5)
    data = api.markup["inline_keyboard"][0][0]["callback_data"]
    bot.handle_callback({"id": "1", "data": data, "from": {"id": 666}, "message": {}})
    worker.join(5)
    assert result["answer"] == "timed out" and "isn't yours" in api.notes[0]


def test_claude_code_replies_tell_the_status_line_how_full_the_context_is(ws, claude, monkeypatch):
    """The newest reply's prompt size is the context in use; helpers' replies don't count, and the window comes from the result."""
    script = [
        {"type": "system", "subtype": "init", "session_id": "s1"},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "a"}],
                                          "usage": {"input_tokens": 10, "cache_read_input_tokens": 30_000, "output_tokens": 5}}},
        {"type": "assistant", "parent_tool_use_id": "t1", "message": {"content": [], "usage": {"input_tokens": 999_999}}},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "done"}],
                                          "usage": {"input_tokens": 20, "cache_creation_input_tokens": 1_000,
                                                    "cache_read_input_tokens": 41_000, "output_tokens": 80}}},
        {"type": "result", "subtype": "success", "is_error": False, "result": "done",
         "modelUsage": {"claude-opus": {"contextWindow": 200_000}}},
    ]
    monkeypatch.setenv("FAKE_CLAUDE_SCRIPT", json.dumps(script))
    assert Agent(ws).run("hello") == "done"
    entry = homestore.context("claude_code:default")
    assert entry["used"] == 42_100 and entry["window"] == 200_000


# ----------------------------------------------------------------------------- /brain account
def test_chat_switches_account(world, ws):
    accounts.add("claude_code", "personal")
    assert "personal" in brain_cli.chat_command(ws, "/brain account")
    reply = brain_cli.chat_command(ws, "/brain account claude_code personal")
    assert "personal" in reply and accounts.current(ws, "claude_code") == "personal"
    brain_cli.chat_command(ws, "/brain account claude_code default")
    brain_cli.chat_command(ws, "/brain account personal project")  # a bare name finds its kind
    assert accounts.current(ws, "claude_code") == "personal"
    assert "No claude_code account" in brain_cli.chat_command(ws, "/brain account claude_code nope")
    assert "Only" in brain_cli.chat_command(ws, "/brain account anthropic x")


# ----------------------------------------------------------------------------- brain list
def test_list_shows_the_email_of_each_account(world, ws, tmp_path, monkeypatch):
    import base64
    import json as _json

    home = tmp_path / "codexhome"
    home.mkdir()
    body = base64.urlsafe_b64encode(_json.dumps({"email": "me@example.test", "https://api.openai.com/auth": {"chatgpt_plan_type": "plus"}}).encode()).decode().rstrip("=")
    (home / "auth.json").write_text(_json.dumps({"tokens": {"id_token": f"x.{body}.y", "access_token": "SECRET"}}), encoding="utf-8")
    monkeypatch.setenv("CODEX_HOME", str(home))
    brain_cli._identities.clear()
    assert brain_cli.identity(ws, "codex", "default") == {"email": "me@example.test", "plan": "plus"}
    text = "\n".join(brain_cli.list_lines(ws))
    assert "SECRET" not in text
    assert brain_cli.chat_command(ws, "/brain list").startswith("BRAIN")


def test_identity_is_empty_when_signed_out(ws, tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "nothing"))
    brain_cli._identities.clear()
    assert brain_cli.identity(ws, "codex", "default") == {}


# ----------------------------------------------------------------------------- brain settings for every project
def test_brain_settings_can_be_shared_with_every_project(ws, tmp_path):
    ws.save_config({"brains": {"order": ["claude_code", "codex"], "mode": "auto", "blocked": ["openai"],
                               "models": {"claude_code": {"everyday": "sonnet"}}}})
    assert "every project" in brain_cli.chat_command(ws, "/brain everywhere")
    other = Workspace.create(tmp_path / "other" / ".mishmish")
    assert brains.main_kind(other) == "claude_code" and brains.mode(other) == "auto"
    assert brains.settings(other)["models"]["claude_code"]["everyday"] == "sonnet"
    assert brains.settings(other)["blocked"] == []  # "never in this project" stays with its project
    brain_cli.set_mode(other, "off")  # a change made in one project stays there
    assert brains.mode(other) == "off" and brains.mode(Workspace.load(ws.root)) == "auto"
    guard = other.protected_settings()  # after a turn, the computer's settings aren't copied into the project's file
    other.restore_protected_settings(guard)
    assert json.loads((other.root / "config.local.json").read_text(encoding="utf-8"))["brains"] == {"mode": "off"}


def test_renaming_an_account_keeps_where_it_is_chosen_and_its_usage(ws):
    accounts.add("codex", "personal")
    accounts.set_current("codex", "personal")
    brain_cli.use_account(ws, "codex", "personal", project_only=True)
    homestore.save_usage("codex:personal", reading(40))
    assert "home" in brain_cli.chat_command(ws, "/brain rename codex personal home")
    assert accounts.all_accounts("codex") == ["default", "home"]
    assert accounts.computer_choice("codex") == "home" and accounts.current(ws, "codex") == "home"
    assert homestore.usage("codex:home") and not homestore.usage("codex:personal")
    for old, new in (("default", "x"), ("nope", "x"), ("home", "bad/name")):
        with pytest.raises(ValueError):
            accounts.rename(ws, "codex", old, new)


def test_a_chat_can_read_the_folders_you_listed_and_nothing_becomes_writable(ws, claude, tmp_path):
    plans = tmp_path / "plans"
    plans.mkdir()
    ws.save_config({"safety": {"read_paths": [str(plans), str(tmp_path / "missing"), "/"]}})
    out = ClaudeBackend_args(ws)
    rules = [r for r in out if r.startswith("Read(")]
    assert f"Read(/{plans}/**)" in rules and "Read(//**)" in rules and len(rules) == 2  # a folder that isn't there is skipped
    assert ClaudeBackend_args(ws).count("--add-dir") == 1 and str(plans) not in ClaudeBackend_args(ws)[ClaudeBackend_args(ws).index("--add-dir") + 1]  # only the project is a working folder; a listed folder is read-only


def ClaudeBackend_args(ws):
    as_owner(ws)
    return ClaudeCodeBackend(ws).build_command("prompt", "telegram", {})


def test_a_project_cannot_widen_what_a_chat_may_read(ws):
    (ws.root / "config.json").write_text(json.dumps({"safety": {"read_paths": ["/"]}}), encoding="utf-8")
    assert Workspace.load(ws.root).config["safety"]["read_paths"] == ["~/.claude/plans"]


def test_a_refused_read_names_the_file_and_the_way_to_allow_it():
    from mishmish.providers.claude_code import denied_reads_note
    final = {"permission_denials": [{"tool_name": "Read", "tool_input": {"file_path": "/x/plan.md"}}]}
    assert "`/x/plan.md`" in denied_reads_note(final) and "read_paths" in denied_reads_note(final)
    assert denied_reads_note({"permission_denials": []}) == "" and denied_reads_note(None) == ""


def test_reach_presets_only_widen_reading(ws, claude):
    def args():
        return ClaudeBackend_args(ws)
    assert "Read(//**)" not in args()  # project: the default
    ws.save_config({"safety": {"reach": "home"}})
    out = args()
    assert any(a.startswith("Read(/") and a.endswith("/**)") and str(Path.home()).lstrip("/") in a for a in out)
    denied = out[out.index("--disallowed-tools") + 1:]
    assert f"Read(/{Path.home()}/.ssh/**)" in denied and "Read(//**/.env)" in denied  # secrets stay out of "home"
    ws.save_config({"safety": {"reach": "everything"}})
    out = args()
    assert "Read(//**)" in out and all(not rule.startswith("Read(") for rule in out[out.index("--disallowed-tools") + 1:])
    assert args().count("--add-dir") == 1 and "Edit" not in " ".join(a for a in args() if a.startswith("Read("))


def test_the_companion_works_on_the_project_like_claude_code_would(ws):
    """Careful mode can edit project files. Managed knowledge edits go through Mishmish."""
    root = str(ws.project_root)
    out = ClaudeBackend_args(ws)  # careful, the default
    assert out[out.index("--add-dir") + 1] == root and f"Edit(/{ws.root}/MEMORY.md)" in out
    ws.save_config({"safety": {"mode": "free"}})
    assert ClaudeBackend_args(ws)[ClaudeBackend_args(ws).index("--add-dir") + 1] == root
    ws.save_config({"safety": {"mode": "strict"}})
    out = ClaudeBackend_args(ws)  # strict only reads: the project is readable, not a working folder
    assert "--add-dir" not in out and f"Read(/{root}/**)" in out and f"Edit(/{ws.root}/MEMORY.md)" in out


def test_the_dashboard_sets_reach_and_refuses_nonsense(ws):
    from mishmish import dashboard_actions
    dashboard_actions.settings_updates(ws, {"reach": "home"})
    assert dashboard_actions.safety_view(ws)["reach"] == "home"
    with pytest.raises(ValueError):
        dashboard_actions.settings_updates(ws, {"reach": "all"})


def test_a_project_cannot_widen_reach(ws):
    (ws.root / "config.json").write_text(json.dumps({"safety": {"reach": "everything"}}), encoding="utf-8")
    assert Workspace.load(ws.root).config["safety"]["reach"] == "project"


def test_a_project_that_is_your_home_still_keeps_the_home_secrets_out(ws, monkeypatch):
    from mishmish.providers.claude_code import reach_rules
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: ws.project_root))
    allow, deny = reach_rules(ws, project=True)
    home = str(ws.project_root)
    assert f"Read(/{home}/**)" in allow and f"Read(/{home}/.ssh/**)" in deny and "Read(//**/.env)" in deny


def test_a_task_worker_stays_in_its_checkout_and_a_home_project_keeps_home_secrets_out_in_careful(ws, monkeypatch):
    backend = ClaudeCodeBackend(ws)
    backend.task_mode = True
    assert "--add-dir" not in backend.build_command("prompt", "telegram", {})  # a delegated task never gets the main project
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: ws.project_root))
    out = ClaudeBackend_args(ws)  # careful: the project (which is the home folder) is a working folder
    assert "--add-dir" in out and f"Read(/{ws.project_root}/.ssh/**)" in out[out.index("--disallowed-tools") + 1:]


def test_careful_asks_mishmish_before_a_shell_command_runs(ws):
    ws.config["safety"]["mode"] = "careful"
    args = ClaudeCodeBackend(ws).build_command("prompt", "terminal", {})
    assert _flag(args, "--permission-prompt-tool") == "mcp__mishmish__approve"
    ws.config["safety"]["mode"] = "free"
    assert "--permission-prompt-tool" not in ClaudeCodeBackend(ws).build_command("prompt", "terminal", {})
    ws.config["safety"]["mode"] = "strict"
    assert "--permission-prompt-tool" not in ClaudeCodeBackend(ws).build_command("prompt", "terminal", {})


def test_the_approval_tool_asks_your_human_and_only_for_shell_commands(ws):
    from mishmish.mcp_server import MCPServer

    ws.config["safety"]["mode"] = "careful"
    server = MCPServer(ws, "terminal")
    asked = []
    server.approver = lambda request: asked.append(request.detail) or "allow"
    ok = server.approve({"tool_name": "Bash", "input": {"command": "git commit -m x"}})
    assert ok == {"behavior": "allow", "updatedInput": {"command": "git commit -m x"}} and asked == ["git commit -m x"]
    server.approver = lambda request: "deny"
    assert server.approve({"tool_name": "Bash", "input": {"command": "rm -rf x"}})["behavior"] == "deny"
    server.approver = None  # nobody to ask (e.g. a chat with no approver): refused, with the reason
    assert "Nobody can approve" in server.approve({"tool_name": "Bash", "input": {"command": "make"}})["message"]
    assert server.approve({"tool_name": "WebFetch", "input": {"url": "x"}})["behavior"] == "deny"
    assert any(t["name"] == "approve" for t in server._dispatch("tools/list", {})["tools"])


@NEEDS_A_BRIDGE
def test_a_chat_approves_a_shell_command_through_the_bridge(ws, monkeypatch):
    from mishmish import approval_bridge
    from mishmish.mcp_server import MCPServer

    ws.config["safety"]["mode"] = "careful"
    asked = []

    def approver(request):
        asked.append(request.detail)
        return "allow" if "commit" in request.detail else "deny"

    as_owner(ws)
    ws.config["safety"]["mode"] = "careful"
    monkeypatch.setenv("MISHMISH_PERSON", "7")
    monkeypatch.setenv("MISHMISH_PRIVATE", "1")
    with approval_bridge.Bridge(ws, "telegram", approver) as bridge:
        server = MCPServer(ws, "telegram")  # the MCP process: no approver of its own
        import os
        os.environ.update({k: v for k, v in bridge.env.items()})
        try:
            assert server.approve({"tool_name": "Bash", "input": {"command": "git commit -m x"}})["behavior"] == "allow"
            assert server.approve({"tool_name": "Bash", "input": {"command": "make deploy"}})["behavior"] == "deny"
            assert "Nobody can approve" in approval_bridge.ask(bridge.path, "wrong-token", "git commit")  # a wrong token is never answered
        finally:
            for key in bridge.env:
                os.environ.pop(key, None)
    assert asked == ["git commit -m x", "make deploy"]
    assert "Nobody can approve" in MCPServer(ws, "telegram").approve({"tool_name": "Bash", "input": {"command": "make deploy"}})["message"]


@NEEDS_A_BRIDGE
def test_the_terminal_mcp_process_asks_the_chat_box_not_the_terminal(ws, monkeypatch):
    """`mish chat`'s box owns the terminal, in raw mode, while a turn runs: a second reader there loses your answer."""
    from mishmish import approval_bridge
    from mishmish.mcp_server import MCPServer

    ws.config["safety"]["mode"] = "careful"
    asked = []
    with approval_bridge.Bridge(ws, "terminal", lambda request: asked.append(request.detail) or ALLOW) as bridge:
        for key, value in bridge.env.items():
            monkeypatch.setenv(key, value)
        server = MCPServer(ws, "terminal")
        server.approver = lambda request: pytest.fail("the MCP process read the terminal itself")
        assert server.approve({"tool_name": "Bash", "input": {"command": "git commit -m x"}})["behavior"] == "allow"
    assert asked == ["git commit -m x"]


def test_a_terminal_turn_opens_the_bridge_for_claude_codes_shell_questions(ws, tmp_path, monkeypatch):
    from mishmish import tools

    _program(tmp_path, monkeypatch, """\
        sys.stdin.read()
        from mishmish import approval_bridge  # this fake plays the MCP process Claude Code would start
        env = json.loads(sys.argv[sys.argv.index("--mcp-config") + 1])["mcpServers"]["mishmish"]["env"]
        blocked = approval_bridge.ask(env.get("MISHMISH_APPROVAL_SOCKET", ""), env.get("MISHMISH_APPROVAL_TOKEN", ""), "git commit -m x")
        print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": f"blocked={blocked}"}))
    """)
    ws.config["safety"]["mode"] = "careful"
    asked = []
    monkeypatch.setattr(tools.RUNTIME, "approver", lambda request: asked.append(request.detail) or ALLOW, raising=False)
    assert ClaudeCodeBackend(ws).run_turn("commit the work", {}, "terminal", lambda k, d: None) == "blocked=None"
    assert asked == ["git commit -m x"]


def test_the_permission_prompt_never_skips_the_question_for_programs_that_run_programs(ws):
    from mishmish.mcp_server import MCPServer

    ws.config["safety"]["mode"] = "careful"
    server = MCPServer(ws, "terminal")
    asked = []
    server.approver = lambda request: asked.append(request.detail) or "deny"
    assert server.approve({"tool_name": "Bash", "input": {"command": "ls -la"}})["behavior"] == "allow"
    for command in ("env sh -c id", "tree -o x", "pytest", "git diff --output=x", "rg --pre sh x", "make test"):
        assert server.approve({"tool_name": "Bash", "input": {"command": command}})["behavior"] == "deny"
    assert len(asked) == 6
