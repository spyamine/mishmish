"""If you can do it in the terminal, you can do it on the page. These fail when a new command or file gets forgotten."""

import base64
import json
import re
import shutil
import sys
import time
from importlib import resources
from pathlib import Path

import pytest

from mishmish import accounts, brain_cli, brains, experience, homestore, skills, usage
from mishmish.channels import manager as channels
from mishmish.cli import build_parser
from mishmish.dashboard import CHAT_COVERAGE, CLI_COVERAGE, DashboardApp
from mishmish.workspace import DEFAULT_CONFIG

PAGE = (resources.files("mishmish") / "assets" / "dashboard.html").read_text(encoding="utf-8")
TERMINAL = (Path(__file__).parent.parent / "src" / "mishmish" / "channels" / "terminal.py").read_text(encoding="utf-8")


@pytest.fixture
def app(ws):
    return DashboardApp(ws, agent=object(), token="secret")


def _commands():
    parser = build_parser()
    sub = next(a for a in parser._actions if a.dest == "command" or hasattr(a, "choices") and isinstance(a.choices, dict))
    return sub.choices


def _features(command):
    """Every option of a command, and every action it takes as its first word."""
    found = []
    for action in command._actions:
        if action.dest == "help":
            continue
        found += [o for o in action.option_strings if o.startswith("--")]
        if not action.option_strings and action.dest == "action":
            found += list(action.choices or [])
    return found


def _addresses(entry):
    return [v for v in entry.values() if isinstance(v, str) and v.startswith("/api/")]


def test_every_command_has_a_place_on_the_page():
    missing = [name for name in _commands() if name not in CLI_COVERAGE]
    assert not missing, f"Add these to CLI_COVERAGE in dashboard.py, with a route or an 'outside' reason: {missing}"
    assert set(CLI_COVERAGE) <= set(_commands()), "CLI_COVERAGE lists commands that no longer exist"


def test_every_option_and_action_has_a_place_on_the_page():
    missing = [f"{name} {feature}" for name, command in _commands().items() for feature in _features(command)
               if "outside" not in CLI_COVERAGE[name] and feature not in CLI_COVERAGE[name]]
    assert not missing, f"Add these to CLI_COVERAGE in dashboard.py: {missing}"


def test_every_chat_command_has_a_place_on_the_page():
    used = set(re.findall(r'text(?: ==| in \(| \.startswith\(|\.startswith\()\s*"(/[a-z]+)', TERMINAL))
    used |= set(re.findall(r'"(/[a-z]+)"', TERMINAL))
    assert used and not used - set(CHAT_COVERAGE), f"Add these to CHAT_COVERAGE in dashboard.py: {used - set(CHAT_COVERAGE)}"


def test_every_address_named_exists(app):
    paths = {path for _, path in app.routes()}
    named = [a for entry in CLI_COVERAGE.values() for a in _addresses(entry)]
    named += [a for a in CHAT_COVERAGE.values() if a.startswith("/api/")]
    assert not [a for a in named if a not in paths]


def test_the_page_really_calls_every_address(app):
    """An address nothing on the page calls is a feature only a programmer can reach."""
    not_buttons = {"/api/approvals", "/api/live"}  # the poll reads approvals through /api/live
    missing = [path for _, path in app.routes() if path not in not_buttons and path not in PAGE]
    assert "/api/live" in PAGE
    assert not missing, f"Nothing on the page calls: {missing}"


def test_tracked_work_is_a_choice_and_one_off_stays_the_default():
    box = PAGE[PAGE.index('id="delegate-box"'):PAGE.index('id="input"')]
    assert re.search(r'value="once" checked', box) and 'value="tracked"' in box and not re.search(r'value="tracked" checked', box)
    script = PAGE[PAGE.index("<script>"):]
    assert not re.search(r"delegate-mode[^\n]*\.checked\s*=[^=]", script), "the page must never change the mode by itself"


def _leaves(node, prefix=""):
    for key, value in node.items():
        if isinstance(value, dict) and value:
            yield from _leaves(value, f"{prefix}{key}.")
        else:
            yield f"{prefix}{key}"


def test_every_setting_is_on_the_page(app):
    shown = {row["key"] for row in app.route("GET", "/api/config", {}, {})["settings"]}
    assert not [key for key in _leaves(DEFAULT_CONFIG) if key not in shown]


def test_the_page_never_writes_null():
    """replaceChildren turns null into the word "null", unlike the page's el() helper, so its arguments must be filtered."""
    for call in re.finditer(r"replaceChildren\(\s*\n?\s*(?!\.\.\.)([^)]*\?[^)]*:\s*null)", PAGE):
        raise AssertionError(f"replaceChildren with a possible null: {call.group(0)[:80]}")


def test_the_page_doesnt_send_people_to_the_terminal():
    text = re.sub(r"<script>.*</script>", lambda m: re.sub(r"/api/[a-z/-]*", "", m.group(0)), PAGE, flags=re.S)
    assert not re.findall(r"(?:Run|run|with:?)\s+`?mishmish [a-z]+", text), "Offer a button rather than a command"


# ----------------------------------------------------------------------------- each action does what the command does
def post(app, path, **body):
    return app.route("POST", path, {}, body)


def wait_for(app, task_id):
    for _ in range(1000):  # a busy computer can take a while
        state = app.route("GET", f"/api/tasks/{task_id}", {}, {})
        if state["done"]:
            return state
        time.sleep(0.02)
    raise AssertionError("task didn't finish")


def test_settings_of_every_kind(app, ws):
    post(app, "/api/config", key="anthropic.effort", value="xhigh")
    assert ws.config["anthropic"]["effort"] == "xhigh"
    post(app, "/api/config", key="telegram.show_tool_calls", value=True)
    assert ws.config["telegram"]["show_tool_calls"] is True
    assert app.overview()["show_commands"] is False
    post(app, "/api/config", key="chat.show_commands", value=True)
    assert ws.config["chat"]["show_commands"] is True
    assert app.overview()["show_commands"] is True  # what the switch on the Garden page reads
    post(app, "/api/config", key="safety.channels", value={"telegram": "strict"})
    post(app, "/api/config", key="safety.channels", value={"discord": "strict"})
    assert ws.config["safety"]["channels"] == {"discord": "strict"}  # replaced, not merged
    with pytest.raises(ValueError):
        post(app, "/api/config", key="nonsense.key", value=1)
    with pytest.raises(ValueError):
        post(app, "/api/config", key="safety", value="free")  # a whole section isn't a setting


def test_a_saved_setting_lands_where_the_cli_would_put_it(app, ws):
    post(app, "/api/config", key="codex.extra_args", value=["--x"])
    assert "extra_args" not in (ws._read_json("config.json").get("codex") or {})
    assert ws._read_json("config.local.json")["codex"]["extra_args"] == ["--x"]


def test_heartbeat_and_safety_details(app, ws):
    o = post(app, "/api/settings", heartbeat_every=15, heartbeat_hours="09:00-17:00", safety_timeout=60,
             safety_channel={"channel": "telegram", "mode": "strict"})
    assert o["heartbeat_every"] == 15 and o["heartbeat_hours"] == "09:00-17:00"
    assert ws.config["safety"]["timeout_seconds"] == 60
    view = app.route("GET", "/api/safety", {}, {})
    assert next(c for c in view["channels"] if c["channel"] == "telegram")["effective"] == "strict"
    post(app, "/api/settings", safety_channel={"channel": "telegram", "mode": "default"})
    assert "telegram" not in ws.config["safety"]["channels"]
    post(app, "/api/settings", heartbeat_hours="all")
    assert ws.config["heartbeat"]["active_hours"] == ""
    with pytest.raises(ValueError):
        post(app, "/api/settings", heartbeat_hours="whenever")
    with pytest.raises(ValueError):
        post(app, "/api/settings", heartbeat_every=0)


def test_always_rules(app, ws):
    ws.save_config({"safety": {"rules": [{"tool": "bash", "prefix": "git"}, {"tool": "bash", "prefix": "ls"}]}})
    assert len(app.route("GET", "/api/safety", {}, {})["rules"]) == 2
    post(app, "/api/rules/remove", index=0)
    assert ws.config["safety"]["rules"] == [{"tool": "bash", "prefix": "ls"}]
    post(app, "/api/rules/remove")
    assert ws.config["safety"]["rules"] == []


def test_brain_mode_order_block(app, ws, monkeypatch):
    monkeypatch.setattr(brains, "program_path", lambda ws, p: f"/bin/{p}")
    assert "Switch mode: auto" in post(app, "/api/brains/mode", mode="auto")["message"]
    assert ws.config["brains"]["mode"] == "auto"
    with pytest.raises(ValueError):
        post(app, "/api/brains/mode", mode="sometimes")

    assert [p["program"] for p in app.route("GET", "/api/brains", {}, {})["pending_consent"]] == ["codex", "claude_code"]
    post(app, "/api/brains/consent", name="codex", allow=True)
    post(app, "/api/brains/consent", name="claude_code", allow=False)
    view = app.route("GET", "/api/brains", {}, {})
    assert view["pending_consent"] == [] and homestore.consent("claude_code") is False
    assert [b["name"] for b in view["chain"]][:2] == ["anthropic", "codex"]

    post(app, "/api/brains/order", names=["codex", "anthropic"])
    assert app.route("GET", "/api/brains", {}, {})["chain"][0]["name"] == "codex"
    post(app, "/api/brains/block", name="codex")
    view = app.route("GET", "/api/brains", {}, {})
    assert "codex" in view["blocked"] and "codex" not in [b["name"] for b in view["chain"]]
    post(app, "/api/brains/unblock", name="codex")
    assert app.route("GET", "/api/brains", {}, {})["blocked"] == []


def test_project_picker_lists_accounts_and_toggles_the_exact_entry(app, ws, monkeypatch):
    monkeypatch.setattr(brains, "program_path", lambda ws, name: f"/bin/{name}")
    monkeypatch.setattr(brain_cli, "login_ok", lambda ws, spec: True)
    monkeypatch.setattr(brain_cli, "identity", lambda ws, kind, name: {"email": f"{name}@example.invalid"})
    ws.save_config({"provider": "codex", "brains": {"mode": "ask"}})
    accounts.add("claude_code", "project-a")
    accounts.add("claude_code", "project-b")
    now = time.time()
    homestore.save_usage("claude_code:project-a", {"source": "claude_code", "checked_at": now, "windows": [
        {"name": "seven_day", "window_minutes": 10080, "used_percent": 23, "resets_at": now + 86400}],
        "reached": "five_hour", "reached_resets_at": now + 3600})
    monkeypatch.setattr(usage, "read_codex", lambda home=None: {
        "source": "codex", "checked_at": now, "windows": [
            {"name": "secondary", "window_minutes": 10080, "used_percent": 23, "resets_at": now + 86400}]})

    def view():
        return app.route("GET", "/api/brains", {}, {})

    inventory = {b["entry"]: b for b in view()["inventory"]}
    assert {"codex@default", "claude_code@default", "claude_code@project-a", "claude_code@project-b"} <= inventory.keys()
    assert not inventory["claude_code@project-a"]["enabled"]
    assert inventory["claude_code@project-a"]["quota"] == [
        {"label": "5-hour", "used": None, "remaining": None, "reset": now + 3600, "blocked": True},
        {"label": "weekly", "used": 23, "remaining": 77, "reset": now + 86400, "blocked": False},
    ]
    assert inventory["codex@default"]["quota"] == [inventory["claude_code@project-a"]["quota"][1]]
    assert all("weekly 77% left" in inventory[entry]["usage"] for entry in ("codex@default", "claude_code@project-a"))
    post(app, "/api/brains/enable", name="claude_code@project-a")
    post(app, "/api/brains/use", name="claude_code@project-b", project=True)
    assert [b["entry"] for b in view()["chain"]][:3] == ["claude_code@project-b", "codex@default", "claude_code@project-a"]
    post(app, "/api/brains/disable", name="claude_code@project-b")
    assert [b["entry"] for b in view()["chain"]][:2] == ["codex@default", "claude_code@project-a"]
    disabled = next(b for b in view()["inventory"] if b["entry"] == "claude_code@project-b")
    assert disabled["disabled"] and not disabled["enabled"]
    assert homestore.consent("claude_code") is None and brains.effective_mode(ws) == "ask"


def test_adding_a_paid_brain_needs_a_cap_and_a_key(app, ws):
    with pytest.raises(ValueError, match="cap"):
        post(app, "/api/brains/add", name="openai", key="sk-x")
    with pytest.raises(ValueError, match="key"):
        post(app, "/api/brains/add", name="openai", cap=20)
    post(app, "/api/brains/add", name="openai", cap=20, key="sk-test")
    assert ws.credential("openai_api_key") == "sk-test"
    assert "openai" in [b["name"] for b in app.route("GET", "/api/brains", {}, {})["chain"]]
    assert "sk-test" not in json.dumps(app.route("GET", "/api/brains", {}, {}))
    assert "sk-test" not in json.dumps(app.route("GET", "/api/config", {}, {}))
    post(app, "/api/brains/remove", name="openai")
    assert "openai" not in [b["name"] for b in app.route("GET", "/api/brains", {}, {})["chain"]]


def test_choosing_the_main_brain(app, ws, monkeypatch):
    with pytest.raises(ValueError, match="API key"):
        post(app, "/api/brains/main", provider="anthropic")
    r = post(app, "/api/brains/main", provider="anthropic", key="sk-ant-x", model="claude-x")
    assert ws.credential("anthropic_api_key") == "sk-ant-x" and ws.config["model"] == "claude-x" and "main brain" in r["message"]
    monkeypatch.setattr(brains, "program_path", lambda ws, p: None)
    with pytest.raises(ValueError, match="isn't installed"):
        post(app, "/api/brains/main", provider="codex")
    monkeypatch.setattr(brains, "program_path", lambda ws, p: f"/bin/{p}")
    monkeypatch.setattr("mishmish.auth.codex_logged_in", lambda *a, **k: False)
    with pytest.raises(ValueError, match="Sign in"):
        post(app, "/api/brains/main", provider="codex")
    monkeypatch.setattr("mishmish.auth.codex_logged_in", lambda *a, **k: True)
    post(app, "/api/brains/main", provider="codex")
    assert ws.config["provider"] == "codex" and ws.config["model"] is None


@pytest.mark.skipif(sys.platform == "win32", reason="the fake sign-in runs /bin/sh")
def test_signing_in_shows_the_vendors_messages(app, ws, monkeypatch):
    seen = {}

    def fake_login(command, device_auth=False, env=None, run=None):
        seen["ran"] = run(["/bin/sh", "-c", "echo 'Open https://example.test/code'"])
        return True

    monkeypatch.setattr("mishmish.auth.codex_login", fake_login)
    state = wait_for(app, post(app, "/api/brains/login", name="codex")["task"])
    assert state["ok"] and any("https://example.test/code" in line for line in state["lines"])
    assert seen["ran"].returncode == 0


def test_a_failed_sign_in_says_what_to_do(app, monkeypatch):
    monkeypatch.setattr("mishmish.auth.codex_login", lambda *a, **k: False)
    state = wait_for(app, post(app, "/api/brains/login", name="codex")["task"])
    assert not state["ok"] and any("mishmish brain login codex" in line for line in state["lines"])


def test_checking_and_drilling_run_as_tasks(app):
    state = wait_for(app, post(app, "/api/brains/doctor")["task"])
    assert state["done"] and state["lines"]
    assert wait_for(app, post(app, "/api/brains/drill")["task"])["done"]


def test_a_local_brain_is_set_up_with_the_same_steps(app, ws, monkeypatch):
    from mishmish import legume

    # Pin the machine: no Ollama installed or running, whatever this computer really has.
    real_which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None if name == "ollama" else real_which(name, *a, **k))
    monkeypatch.setattr(legume, "installed_models", lambda ws: None)
    plan = app.route("GET", "/api/brains/local-plan", {"role": ["legume"]}, {})
    assert plan["ollama_running"] is False
    state = wait_for(app, post(app, "/api/brains/add-local", role="legume")["task"])
    assert state["ok"] is False and any("Ollama" in line for line in state["lines"])

    monkeypatch.setattr(legume, "installed_models", lambda ws: {"tiny:1b": 1})
    monkeypatch.setattr(legume, "tool_call_test", lambda ws, model: (True, "It can call tools."))
    state = wait_for(app, post(app, "/api/brains/add-local", role="worker", model="tiny:1b")["task"])
    assert state["ok"] and ws.config["brains"]["worker"]["model"] == "tiny:1b"


def test_connecting_a_channel_without_a_terminal(app, ws, monkeypatch):
    monkeypatch.setitem(channels.VALIDATORS, "telegram", lambda token: {"username": "my_bot", "id": 1, "link": "https://t.me/my_bot"})
    with pytest.raises(ValueError, match="token"):
        post(app, "/api/channels/setup", channel="telegram", token=" ")
    r = post(app, "/api/channels/setup", channel="telegram", token="123:abc")
    assert r["info"]["link"] == "https://t.me/my_bot"
    view = app.route("GET", "/api/channels", {}, {})["telegram"]
    assert view["token_set"] and view["enabled"] and not view["running"] and "BotFather" in view["guide"]
    assert "123:abc" not in json.dumps(view)
    post(app, "/api/channels/toggle", channel="telegram", enabled=False)
    assert ws.config["telegram"]["enabled"] is False


def test_a_rejected_token_is_explained(app, monkeypatch):
    def reject(token):
        raise channels.SetupError("Telegram rejected this token. Copy it again from @BotFather.")

    monkeypatch.setitem(channels.VALIDATORS, "telegram", reject)
    with pytest.raises(ValueError, match="rejected"):
        post(app, "/api/channels/setup", channel="telegram", token="bad")


def test_git_from_the_page(app, ws):
    assert app.route("GET", "/api/git", {}, {})["in_git"] is False
    post(app, "/api/git/action", action="apply", mode="local")
    assert ws.config["git"]["mode"] == "local"


def test_lessons_review_export_import(app, ws, tmp_path):
    helper = experience.record_from_helper(ws, "codex", "Check the lockfile", "It drifts.")
    listed = app.route("GET", "/api/lessons", {}, {})
    assert listed[0]["unreviewed"] is True
    assert any("helpers" in item["text"] for item in app.overview()["attention"])
    post(app, "/api/lessons/review", id=helper.id)
    assert app.route("GET", "/api/lessons", {}, {})[0]["unreviewed"] is False

    packed = app.route("GET", "/api/lessons/export", {}, {})
    assert packed["name"].endswith(".zip")
    from mishmish.workspace import Workspace

    other = DashboardApp(Workspace.create(tmp_path / "other" / ".mishmish"), agent=object(), token="x")
    assert post(other, "/api/lessons/import", data=packed["data"])["lessons"] == 1
    with pytest.raises(Exception):
        post(other, "/api/lessons/import", data=base64.b64encode(b"not a zip").decode())
    with pytest.raises(ValueError):
        post(other, "/api/lessons/import")


def test_skills_install_from_the_hive(app, ws):
    skills.create(ws, "release", "Cut a release")
    skills.share(ws, "release")
    skills.remove(ws, "release")
    assert next(s for s in app.route("GET", "/api/skills", {}, {}) if s["name"] == "release")["source"] == "hive"
    assert post(app, "/api/skills/install", source="release")["installed"] == ["release"]
    assert next(s for s in app.route("GET", "/api/skills", {}, {}) if s["name"] == "release")["source"] == "own"


def test_whatsnew_help_and_update(app, monkeypatch):
    news = app.route("GET", "/api/whatsnew", {}, {})
    assert news["entries"] and news["unseen"] == 1
    assert any("new in mishmish" in item["text"] for item in app.overview()["attention"])
    post(app, "/api/whatsnew/seen")
    assert app.route("GET", "/api/whatsnew", {}, {})["unseen"] == 0
    assert {t["key"] for t in app.route("GET", "/api/help", {}, {})} >= {"start", "brains", "safety"}
    called = []
    monkeypatch.setattr("mishmish.updater.check", lambda install: called.append(1))
    assert app.route("GET", "/api/update", {}, {})["kind"]  # opening Settings never goes online
    assert not called


def test_reset_clears_conversations_and_keeps_memory(app, ws):
    (ws.sessions_dir / "terminal.json").write_text("{}", encoding="utf-8")
    (ws.root / "MEMORY.md").write_text("keep me", encoding="utf-8")
    post(app, "/api/reset")
    assert app.sessions() == [] and (ws.root / "MEMORY.md").read_text(encoding="utf-8") == "keep me"
    post(app, "/api/reset", rebirth=True)
    assert ws.is_bootstrapping


def test_the_live_stamp_notices_new_and_removed_files(app, ws):
    first = app.route("GET", "/api/live", {}, {})["stamp"]
    (ws.root / "TODO.md").write_text("x", encoding="utf-8")
    second = app.route("GET", "/api/live", {}, {})["stamp"]
    assert second != first
    (ws.root / "TODO.md").unlink()
    assert app.route("GET", "/api/live", {}, {})["stamp"] != second


def test_the_page_script_can_start(tmp_path):
    """One name declared twice, or one stray bracket, and the whole page stays empty."""
    import collections
    import shutil
    import subprocess

    script = re.search(r"<script>(.*?)</script>", PAGE, re.S).group(1)
    names = collections.Counter(re.findall(r"^(?:const|let|class|(?:async )?function) (\w+)", script, re.M))
    assert [name for name, times in names.items() if times > 1] == []
    if shutil.which("node"):
        (tmp_path / "page.js").write_text(script, encoding="utf-8")
        done = subprocess.run(["node", "--check", str(tmp_path / "page.js")], capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
