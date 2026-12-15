"""The owner's own list of brains: accounts included, the same level after a switch, set up by talking (2026-12-09 spec)."""

import json
import os
import shutil
import time
from pathlib import Path

import pytest

from mishmish import accounts, auth, brain_cli, brains, homestore, legume, levels, statusline, tools, usage
from mishmish.agent import Agent
from mishmish.failures import BrainFailure
from mishmish.router import Router
from mishmish.safety import ALLOW

from test_brain_survival import FakeBackend, FakeLegume, reading

PEOPLE = {
    ("claude_code", "default"): {"email": "me@x", "plan": "pro", "auth": "claude.ai"},
    ("claude_code", "g-account"): {"email": "me@x", "plan": "pro", "auth": "claude.ai"},
    ("claude_code", "bberry"): {"email": "b@x", "plan": "pro", "auth": "claude.ai"},
    ("claude_code", "sidekick"): {"email": "s@x", "auth": "claude.ai"},
    ("codex", "default"): {"email": "c@x", "plan": "plus"},
}


@pytest.fixture
def team(ws, monkeypatch):
    """Claude Code with three extra accounts, Codex, and legume mode, all fake."""
    ws.save_config({"provider": "claude_code", "model": None})
    monkeypatch.setattr(brains, "program_path", lambda w, p: f"/fake/{p}")
    monkeypatch.setattr(legume, "installed_models", lambda w: {"qwen2.5:3b": 1000})
    monkeypatch.setattr(usage, "read_codex", lambda home=None: None)
    monkeypatch.setattr(brain_cli, "identity", lambda w, kind, account, now=None: PEOPLE.get((kind, account), {}))
    monkeypatch.setattr(brain_cli, "login_ok", lambda w, spec: True)
    for name in ("g-account", "bberry", "sidekick"):
        accounts.add("claude_code", name)
    made = {key: FakeBackend(key) for key in
            ("claude_code", "claude_code@g-account", "claude_code@bberry", "claude_code@sidekick", "codex")}
    made["legume"] = FakeLegume()
    seen = []

    def factory(w, spec):
        seen.append((spec.session_key, spec.model))
        return made[spec.session_key]

    return Agent(ws, router=Router(ws, sleep=lambda s: None, factory=factory)), made, seen


def keys(ws):
    return [s.session_key for s in brains.resolve_chain(ws)]


# ----------------------------------------------------------------------------- the list
def test_a_list_with_accounts_becomes_the_chain(team, ws):
    brain_cli.set_chain(ws, ["g-account", "bberry", "codex"])
    assert keys(ws) == ["claude_code@g-account", "claude_code@bberry", "codex"]


def test_duplicate_identities_are_left_out_but_unknown_plan_is_allowed(team, ws):
    text = brain_cli.set_chain(ws, ["claude_code@g-account", "claude_code", "claude_code@sidekick", "codex"])
    assert "default has the same email as g-account" in text
    assert keys(ws) == ["claude_code@g-account", "claude_code@sidekick", "codex"]


def test_an_ambiguous_bare_name_asks_which_kind(team, ws):
    accounts.add("codex", "work")
    accounts.add("claude_code", "work")
    with pytest.raises(ValueError, match="claude_code@work or codex@work"):
        brain_cli.set_chain(ws, ["work"])


def test_a_list_where_nothing_can_answer_is_refused(team, ws, monkeypatch):
    monkeypatch.setattr(brain_cli, "login_ok", lambda ws, spec: False)
    with pytest.raises(ValueError, match="Nothing in that list can answer"):
        brain_cli.set_chain(ws, ["claude_code@sidekick"])
    assert brains.chain_setting(ws) is None


def test_project_account_controls_preserve_the_automatic_chain_and_computer_defaults(team, ws, tmp_path):
    from mishmish.workspace import Workspace

    other = Workspace.create(tmp_path / "other" / ".mishmish", provider="claude_code")
    ws.save_config({"brains": {"mode": "ask"}})
    brain_cli.set_project_brain(ws, "claude_code@sidekick", True, first=True)
    assert keys(ws)[:2] == ["claude_code@sidekick", "claude_code"]
    assert brains.effective_mode(ws) == "ask" and homestore.consent("claude_code") is None
    assert "claude_code@sidekick" not in keys(other)
    brain_cli.set_project_brain(ws, "claude_code@default", False)
    assert "claude_code" not in keys(ws) and "claude_code" in keys(other)
    brain_cli.block(ws, "claude_code")
    assert not any(s.kind == "claude_code" for s in brains.resolve_chain(ws))
    brain_cli.set_project_brain(ws, "claude_code@bberry", True)
    assert [s.account for s in brains.resolve_chain(ws) if s.kind == "claude_code"] == ["bberry"]


def test_project_enabling_appends_to_a_custom_chain_and_reenabling_keeps_the_order(team, ws):
    brain_cli.set_chain(ws, ["codex", "g-account"])
    brain_cli.set_project_brain(ws, "claude_code@bberry", True)
    assert keys(ws) == ["codex", "claude_code@g-account", "claude_code@bberry"]
    brain_cli.set_project_brain(ws, "claude_code@g-account", False)
    assert keys(ws) == ["codex", "claude_code@bberry"]
    brain_cli.set_project_brain(ws, "claude_code@g-account", True)
    assert keys(ws) == ["codex", "claude_code@g-account", "claude_code@bberry"]


def test_ask_mode_approval_is_for_the_specific_account(team, ws):
    agent, made, _ = team
    ws.save_config({"provider": "codex", "brains": {"mode": "ask"}})
    for name in ("claude_code@bberry", "claude_code@sidekick"):
        brain_cli.set_project_brain(ws, name, True)
    homestore.set_cooldown("codex:default", time.time() + 300, "limit", "out")
    homestore.set_cooldown("claude_code:bberry", time.time() + 300, "limit", "out")
    ws.update_brain_state({"approved_brain": "claude_code@bberry"})
    asked = []
    agent.run("hello", approver=lambda request: asked.append(request) or ALLOW)
    assert any("Claude Code (sidekick)" in request.detail for request in asked)
    assert made["claude_code@sidekick"].prompts and not made["claude_code@bberry"].prompts
    assert ws.read_brain_state()["approved_brain"] == "claude_code@sidekick"


def test_legume_only_when_named(team, ws):
    brain_cli.set_chain(ws, ["g-account", "codex"])
    assert all(s.role != "legume" for s in brains.resolve_chain(ws))
    brain_cli.set_chain(ws, ["g-account", "legume", "codex"])
    assert keys(ws)[-1] == "legume"  # the caretaker still goes last


def test_off_goes_back_to_the_automatic_chain(team, ws):
    brain_cli.set_chain(ws, ["g-account"])
    brain_cli.clear_chain(ws)
    assert brains.chain_setting(ws) is None and keys(ws)[-1] == "legume"


def test_the_vendor_note_is_said_once(team, ws):
    assert "terms" in brain_cli.set_chain(ws, ["g-account", "bberry"])
    assert "terms" not in brain_cli.set_chain(ws, ["bberry", "g-account"])


def test_renaming_an_account_renames_it_in_the_list(team, ws, monkeypatch):
    monkeypatch.setattr(auth, "sign_out", lambda *a: True)
    brain_cli.set_chain(ws, ["g-account", "bberry", "codex"])
    accounts.rename(ws, "claude_code", "bberry", "b2")
    assert brains.chain_setting(ws) == ["claude_code@g-account", "claude_code@b2", "codex"]


def test_a_removed_account_is_skipped(team, ws):
    brain_cli.set_chain(ws, ["g-account", "bberry", "codex"])
    shutil.rmtree(accounts.folder("claude_code", "bberry"))
    assert keys(ws) == ["claude_code@g-account", "codex"]


def test_a_committed_config_cannot_set_the_list(team, ws):
    (ws.root / "config.json").write_text(json.dumps({"brains": {"chain": ["codex"]}}), encoding="utf-8")
    ws.reload()
    assert brains.chain_setting(ws) is None


def test_the_chat_sets_and_clears_the_list(team, ws):
    brain_cli.chat_command(ws, "/brain chain g-account bberry codex")
    assert brains.chain_setting(ws) == ["claude_code@g-account", "claude_code@bberry", "codex"]
    brain_cli.chat_command(ws, "/brain chain off")
    assert brains.chain_setting(ws) is None


def test_an_explicit_default_stays_the_default_account(team, ws):
    brain_cli.use_account(ws, "claude_code", "g-account", False)  # the account in use is now g-account
    brain_cli.set_chain(ws, ["claude_code@default", "codex"])
    first = brains.resolve_chain(ws)[0]
    assert (first.kind, first.account) == ("claude_code", "default")


# ----------------------------------------------------------------------------- moving down the list, in code
def out():
    return BrainFailure("limit", "out", retry_at=time.time() + 3600)


def lines(agent, text, *args, **kwargs):
    events = []
    agent.run(text, *args, on_event=events.append, **kwargs)
    return [e.data["text"] for e in events if e.kind == "brain"]


@pytest.fixture
def listed(team, ws):
    brain_cli.set_chain(ws, ["g-account", "bberry", "codex"])
    return team


def test_running_out_moves_down_the_list_in_the_same_turn(listed, ws):
    agent, made, seen = listed
    made["claude_code@g-account"].script = [out()]
    made["claude_code@bberry"].default = "from bberry"
    said = lines(agent, "hi")
    assert made["claude_code@bberry"].prompts and "🌿 Using Claude Code (bberry) instead." in said


def test_then_to_codex(listed, ws):
    agent, made, seen = listed
    made["claude_code@g-account"].script = [out()]
    made["claude_code@bberry"].script = [out()]
    agent.run("hi")
    assert made["codex"].prompts


def test_it_comes_back_to_the_first_when_alive(listed, ws):
    agent, made, seen = listed
    made["claude_code@g-account"].script = [out()]
    agent.run("hi")
    homestore.clear_cooldown("claude_code:g-account")
    assert any(line.startswith("🌿 Claude Code (g-account) is available again.") for line in lines(agent, "again"))


def test_a_check_in_switches_with_nobody_to_ask(listed, ws, monkeypatch):
    ws.save_config({"brains": {"mode": "ask"}})
    sent = []
    monkeypatch.setattr(tools, "send_notification", lambda w, text: sent.append(text))
    agent, made, seen = listed
    made["claude_code@g-account"].script = [out()]
    agent.run("check", "heartbeat", "heartbeat")
    assert made["claude_code@bberry"].prompts and any("bberry" in text for text in sent)


def test_everything_out_gives_the_floor_never_legume(listed, ws):
    agent, made, seen = listed
    for key in ("claude_code:g-account", "claude_code:bberry", "codex:default"):
        homestore.set_cooldown(key, time.time() + 3600, "limit")
    reply = agent.run("hi")
    assert all(key != "legume" for key, _ in seen) and "out until" in reply


def test_no_account_offer_when_a_list_is_set(listed, ws):
    agent, made, seen = listed
    asked = []
    made["claude_code@g-account"].script = [out()]
    agent.run("hi", "terminal", "terminal", approver=lambda r: asked.append(r) or ALLOW)
    assert not any(r.choices for r in asked)


# ----------------------------------------------------------------------------- the same level after a switch
def codex_models(slugs):
    home = Path(os.environ["CODEX_HOME"])
    home.mkdir(parents=True, exist_ok=True)
    (home / "models_cache.json").write_text(json.dumps({"models": [{"slug": s, "visibility": "list"} for s in slugs]}), encoding="utf-8")


def test_strong_means_opus_and_the_newest_astra(team, ws):
    codex_models(["gpt-6.2-astra", "gpt-6.10-astra", "gpt-6.2-sol"])
    brain_cli.set_chain(ws, ["g-account", "codex"])
    brain_cli.set_level(ws, "strong")
    assert [s.model for s in brains.resolve_chain(ws)] == ["opus", "gpt-6.10-astra"]


def test_a_switch_keeps_the_level(team, ws):
    agent, made, seen = team
    brain_cli.set_chain(ws, ["g-account", "bberry", "codex"])
    brain_cli.set_level(ws, "strong")
    made["claude_code@g-account"].script = [out()]
    made["claude_code@bberry"].script = [out()]
    agent.run("hi")
    assert made["codex"].prompts
    assert ("claude_code@bberry", "opus") in seen and ("codex", "gpt-6.2-astra") in seen


def test_without_a_level_default_stays_default(team, ws):
    brain_cli.set_chain(ws, ["g-account"])
    assert brains.resolve_chain(ws)[0].model is None


def test_the_owners_models_beat_the_defaults(team, ws):
    brain_cli.set_models(ws, "claude_code", "haiku", None, None)
    brain_cli.set_chain(ws, ["g-account"])
    brain_cli.set_level(ws, "everyday")
    assert brains.resolve_chain(ws)[0].model == "haiku"


def test_no_step_down_with_a_list(team, ws, monkeypatch):
    agent, made, seen = team
    brain_cli.set_chain(ws, ["codex"])
    brain_cli.set_level(ws, "strong")
    monkeypatch.setattr(usage, "read_codex", lambda home=None: reading(85, resets_in=36000))
    said = lines(agent, "hi")
    assert made["codex"].prompts and ("codex", "gpt-6.2-sol") not in seen
    assert not any("everyday model" in line for line in said)


@pytest.mark.parametrize("content", [None, "not json", "{}", '{"models": 3}', '{"models": [{"slug": 5}]}'])
def test_a_missing_or_broken_model_list_falls_back(tmp_path, content):
    if content is not None:
        (tmp_path / "models_cache.json").write_text(content, encoding="utf-8")
    assert levels.newest("astra", tmp_path) == "gpt-6.2-astra"


def test_the_chat_sets_the_level(team, ws):
    brain_cli.set_chain(ws, ["g-account", "codex"])
    assert brain_cli.chat_command(ws, "/brain level strong").startswith(
        "Chat now uses the strong level: Claude Code opus, Codex gpt-6.2-astra.")
    brain_cli.chat_command(ws, "/brain level off")
    assert brains.level(ws) is None


# ----------------------------------------------------------------------------- showing it
def test_the_status_line_names_account_and_model(team, ws):
    brain_cli.set_chain(ws, ["bberry", "codex"])
    brain_cli.set_level(ws, "strong")
    spec = brains.resolve_chain(ws)[0]
    assert statusline.piece_brain(ws, spec)[0] == "Claude Code (bberry) · opus"
    assert statusline.piece_next(ws, spec)[0] == "next: Codex"


def test_next_names_the_account(team, ws):
    brain_cli.set_chain(ws, ["g-account", "bberry", "codex"])
    spec = brains.resolve_chain(ws)[0]
    assert statusline.piece_next(ws, spec)[0] == "next: Claude Code (bberry)"


def test_brain_shows_the_next_accounts_the_switching_and_the_level(team, ws):
    brain_cli.set_chain(ws, ["g-account", "bberry", "codex"])
    brain_cli.set_level(ws, "strong")
    shown = brain_cli.status_lines(ws)
    assert "Next     Claude Code (bberry), then Codex" in shown
    assert "Switch   auto (your list)" in shown and "Level    strong" in shown


def test_use_moves_an_entry_to_the_front(team, ws):
    brain_cli.set_chain(ws, ["g-account", "bberry", "codex"])
    assert "first in your list" in brain_cli.use(ws, "codex")
    assert brains.chain_setting(ws)[0] == "codex"
    brain_cli.use_account(ws, "claude_code", "bberry", False)
    assert brains.chain_setting(ws)[:2] == ["claude_code@bberry", "codex"]
