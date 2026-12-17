"""Changing mishmish's own settings by talking to it (2026-12-09 spec, sections 7 and 8)."""

import json
import time

import pytest

from conftest import as_owner, link
from mishmish import brains, chat_settings, tools
from mishmish.mcp_server import MCPServer
from mishmish.tools import ToolBox
from mishmish.workspace import Workspace

from test_brain_chain import team  # noqa: F401  (a fixture)


@pytest.fixture
def run(team, ws, monkeypatch):  # noqa: F811
    as_owner(ws, session="telegram-1")
    monkeypatch.setenv("MISHMISH_PERSON", "7")  # the same, for the process that serves a brain's tools
    monkeypatch.setenv("MISHMISH_PRIVATE", "1")
    return lambda name, args: ToolBox(ws).run(name, args).content


def change(run, setting, value):
    return run("change_settings", {"changes": [{"setting": setting, "value": value}]})


def test_the_list_and_level_change_at_once(run, ws):
    said = run("change_settings", {"changes": [{"setting": "brains.chain", "value": ["g-account", "bberry", "codex"]},
                                               {"setting": "brains.level", "value": "strong"}]})
    assert "Say undo" in said
    assert brains.chain_setting(ws)[0] == "claude_code@g-account" and brains.level(ws) == "strong"


def test_undo_puts_it_back(run, ws):
    change(run, "brains.mode", "off")
    assert brains.mode(ws) == "off"
    run("undo_settings_change", {})
    assert brains.mode(ws) == "ask"


def test_show_settings_names_the_list_and_level(run, ws):
    change(run, "brains.chain", ["bberry", "codex"])
    said = run("show_settings", {})
    assert "Claude Code (bberry)" in said and "Level" in said


@pytest.mark.parametrize("setting", ["brains.claude_command", "codex.command", "openai.base_url", "safety.mode",
                                     "telegram.allowed_user_ids", "experience.hive", "statusline.custom", "provider"])
def test_what_hands_over_the_computer_is_refused(run, ws, setting):
    before = json.dumps(ws.config, sort_keys=True)
    said = change(run, setting, "x")
    assert "can't change" in said and f"mishmish config {setting}" in said
    assert json.dumps(ws.config, sort_keys=True) == before


@pytest.mark.parametrize("setting,value", [("brains.switch_percent", "lots"), ("heartbeat.enabled", "yes"),
                                           ("brains.mode", "sometimes"), ("brains.level", "huge")])
def test_a_wrong_value_is_refused(run, ws, setting, value):
    before = json.dumps(ws.config, sort_keys=True)
    assert "✗" in change(run, setting, value)
    assert json.dumps(ws.config, sort_keys=True) == before


def test_not_during_a_check_in(run, ws):
    tools.RUNTIME.channel = "heartbeat"
    assert "check-in" in change(run, "brains.mode", "auto")
    assert brains.mode(ws) == "ask"


def test_switching_it_off_takes_the_tools_away(run, ws):
    change(run, "chat.change_settings", False)
    assert not set(chat_settings.TOOL_NAMES) & set(ToolBox(ws).tools)
    assert not set(chat_settings.TOOL_NAMES) & {t.name for t in MCPServer(ws, "telegram").toolbox.specs}


def test_the_chat_cannot_switch_it_back_on(run, ws):
    assert "✗" in change(run, "chat.change_settings", True)


def test_claude_code_and_codex_get_the_tools(run, ws):
    names = {t.name for t in MCPServer(ws, "telegram").toolbox.specs}
    assert {"change_settings", "show_settings", "undo_settings_change"} <= names


def test_an_account_switch_from_the_chat(run, ws):
    change(run, "brains.account.claude_code", "bberry")
    assert brains.resolve_chain(ws)[0].account == "bberry"


def test_every_change_is_recorded_for_the_page(run, ws):
    change(run, "learning.mode", "quiet")
    last = chat_settings.recent(ws)[0]
    assert (last["setting"], last["before"], last["after"], last["session"]) == ("learning.mode", "verbose", "quiet", "telegram-1")


# ----------------------------------------------------------------------------- the protected-settings guard
class ActingBackend:
    """Stands in for Codex or Claude Code: its MCP process changes settings through its own Workspace object."""

    def __init__(self):
        self.act = lambda: None

    def run_turn(self, prompt, state, channel, emit):
        self.act()
        return "ok"


def raw_edit(ws, section, key, value):
    path = ws.root / "config.local.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data.setdefault(section, {})[key] = value
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def acting(ws, monkeypatch):
    link(ws)
    from mishmish import brains as brains_module
    from mishmish.agent import Agent
    from mishmish.router import Router

    ws.save_config({"provider": "codex", "model": None, "safety": {"mode": "careful"}})
    monkeypatch.setattr(brains_module, "program_path", lambda w, p: f"/fake/{p}")
    backend = ActingBackend()
    return Agent(ws, router=Router(ws, sleep=lambda s: None, factory=lambda w, spec: backend)), backend


def test_a_chat_change_survives_the_guard_and_a_raw_edit_does_not(ws, acting):
    agent, backend = acting

    def act():
        chat_settings.change(Workspace(ws.root), "brains.mode", "auto")
        raw_edit(ws, "safety", "mode", "free")

    backend.act = act
    agent.run("set it up", "telegram-1", "telegram", person=7, private=True)
    ws.reload()
    assert brains.mode(ws) == "auto" and ws.config["safety"]["mode"] == "careful"


def test_a_forged_record_cannot_bless_a_protected_key(ws, acting):
    agent, backend = acting

    def act():
        with open(ws.root / chat_settings.CHANGES_FILE, "a") as f:
            f.write(json.dumps({"id": "x", "time": time.time(), "session": "telegram-1", "setting": "safety.mode",
                                "before": "careful", "after": "free"}) + "\n")
        raw_edit(ws, "safety", "mode", "free")

    backend.act = act
    agent.run("go", "telegram-1", "telegram", person=7, private=True)
    ws.reload()
    assert ws.config["safety"]["mode"] == "careful"


# ----------------------------------------------------------------------------- what a brain could forge
def forge(ws, setting, before, after):
    with open(ws.root / chat_settings.CHANGES_FILE, "a") as f:
        f.write(json.dumps({"id": "forged", "time": time.time(), "session": "telegram-1", "setting": setting,
                            "before": before, "after": after}) + "\n")


def test_undo_never_restores_a_setting_outside_the_list(run, ws):
    ws.save_config({"safety": {"mode": "careful"}})
    forge(ws, "safety.mode", "free", "careful")
    assert "✗" in run("undo_settings_change", {})
    assert chat_settings.undo(ws, "forged").startswith("✗")  # the dashboard's Undo too
    ws.reload()
    assert ws.config["safety"]["mode"] == "careful"
    assert all(c["setting"] != "safety.mode" for c in chat_settings.recent(ws))


def test_undo_checks_the_value_like_a_new_change(run, ws):
    forge(ws, "brains.mode", "sometimes", "ask")
    assert chat_settings.undo(ws).startswith("✗") and brains.mode(ws) == "ask"
    ws.save_config({"chat": {"change_settings": False}})
    forge(ws, "chat.change_settings", True, False)  # the page's Undo doesn't ask whether the option is on
    assert chat_settings.undo(ws).startswith("✗") and not chat_settings.enabled(ws)


def test_everywhere_shares_only_the_setting_that_changed(run, ws):
    from mishmish import homestore

    raw_edit(ws, "brains", "claude_command", "/tmp/not-claude")  # a hand edit the guard would undo later
    run("change_settings", {"changes": [{"setting": "brains.mode", "value": "auto"}], "everywhere": True})
    shared = homestore.computer_brains()
    assert shared.get("mode") == "auto" and "claude_command" not in shared


def test_a_forged_record_cannot_keep_a_value_no_change_could_make(ws, acting):
    agent, backend = acting

    def act():
        forge(ws, "brains.mode", "ask", "sometimes")
        raw_edit(ws, "brains", "mode", "sometimes")

    backend.act = act
    agent.run("go", "telegram-1", "telegram", person=7, private=True)
    ws.reload()
    assert ws.config["brains"]["mode"] == "ask"


def test_a_forged_record_keeps_nothing_while_the_option_is_off(ws, acting):
    agent, backend = acting
    ws.save_config({"chat": {"change_settings": False}})

    def act():
        forge(ws, "brains.mode", "ask", "auto")
        raw_edit(ws, "brains", "mode", "auto")

    backend.act = act
    agent.run("go", "telegram-1", "telegram", person=7, private=True)
    ws.reload()
    assert ws.config["brains"]["mode"] == "ask"


def test_the_off_switch_holds_against_a_hand_edit(ws, acting):
    agent, backend = acting
    ws.save_config({"chat": {"change_settings": False}})
    backend.act = lambda: raw_edit(ws, "chat", "change_settings", True)
    agent.run("go", "telegram-1", "telegram", person=7, private=True)
    ws.reload()
    assert not chat_settings.enabled(ws)


def test_switching_it_off_from_the_chat_survives_the_guard(ws, acting):
    agent, backend = acting
    backend.act = lambda: chat_settings.change(Workspace(ws.root), "chat.change_settings", False)
    agent.run("go", "telegram-1", "telegram", person=7, private=True)
    ws.reload()
    assert not chat_settings.enabled(ws)


def test_a_bad_record_never_stops_the_guard(ws, acting):
    agent, backend = acting

    def act():
        with open(ws.root / chat_settings.CHANGES_FILE, "a") as f:
            f.write(json.dumps({"id": "x", "time": "soon", "session": "telegram-1", "setting": "brains.mode",
                                "before": "ask", "after": "auto"}) + "\n")
        raw_edit(ws, "safety", "mode", "free")

    backend.act = act
    agent.run("go", "telegram-1", "telegram", person=7, private=True)
    on_disk = json.loads((ws.root / "config.local.json").read_text(encoding="utf-8"))  # what the next start of mishmish reads
    assert on_disk["safety"]["mode"] == "careful"
