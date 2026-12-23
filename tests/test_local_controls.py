"""Owner controls never need an answering provider or a shell approval."""
import time

import pytest

from mishmish import accounts, brain_cli, brains, homestore, local_controls, quota_refresh
from mishmish.channels import terminal
from mishmish.dashboard import DashboardApp
from test_brain_chain import team  # noqa: F401
from test_quota_refresh import _reading


@pytest.mark.parametrize("text", ["switch to bberry", "change the brain to bberry", "use Claude Code@bberry",
                                  "/brain use bberry", "please switch to account bberry!"])
def test_switch_without_a_model_or_computer_wide_change(team, ws, text):
    agent, _, seen = team
    ws.save_config({"brains": {"chain": ["codex", "claude_code"]}})
    assert "claude_code@bberry" in agent.run(text)
    assert not seen
    assert accounts.current(ws, "claude_code") == "bberry"
    assert accounts.computer_choice("claude_code") == "default"
    assert [s.project_entry for s in brains.resolve_chain(ws)] == [
        "claude_code@bberry", "codex@default", "claude_code@default"]


@pytest.mark.parametrize("text, task", [
    ("continue with bberry", "continue"),
    ("work on section 3 using bberry", "work on section 3"),
    ("switch to bberry and fix the failing tests", "fix the failing tests"),
    ("/brain use claude_code@bberry Build XYZ", "Build XYZ"),
])
def test_switch_and_task_preserve_context(team, ws, text, task):
    agent, backends, _ = team
    ws.save_config({"brains": {"chain": ["codex", "claude_code"]}})
    agent.run("our dossier plan")
    assert agent.run(text) == "ok"
    assert agent.last_turns["terminal"]["brain"] == "claude_code@bberry"
    prompt = backends["claude_code@bberry"].prompts[-1]
    assert "our dossier plan" in prompt and prompt.endswith(task)
    assert len(backends["codex"].prompts) == 1


def test_provider_uses_current_account_and_can_switch_back(team, ws):
    agent, _, seen = team
    accounts.set_current("claude_code", "bberry")
    assert "codex@default" in agent.run("change brain to codex")
    assert "claude_code@bberry" in agent.run("use claude code")
    assert not seen


@pytest.mark.parametrize("text", ["explain how to switch to bberry", "switch to main", "use python",
                                  "review a doc with git", "test this:\nswitch to bberry", "don't use bberry"])
def test_ordinary_text_stays_ordinary(team, text):
    assert local_controls.switch_request(text) is None


def test_no_model_on_unavailable_or_ambiguous_switch(team, ws, monkeypatch):
    agent, _, seen = team
    before = brains.resolve_chain(ws)
    accounts.add("codex", "bberry")
    assert "Several brains" in agent.run("continue with bberry")
    assert "No task started" in agent.run("/brain use claude_code@typo build")
    monkeypatch.setattr(brain_cli, "login_ok", lambda *_: False)
    assert "verify" in agent.run("use claude_code@bberry")
    assert brains.resolve_chain(ws) == before
    assert not seen


def test_disabled_and_failed_switch_leave_previous_preference(team, ws, monkeypatch):
    agent, _, seen = team
    brain_cli.block(ws, "claude_code@bberry")
    before = ws.own_local_section("brains")
    assert "disabled" in agent.run("switch to bberry")
    monkeypatch.setattr(brain_cli, "resolve_chain", lambda w: [])
    assert "Restored" in agent.run("switch to sidekick")
    assert ws.own_local_section("brains") == before
    assert not seen


def test_local_commands_in_dashboard_and_cli(team, ws):
    agent, _, seen = team
    dashboard = DashboardApp(ws, agent=agent)
    job = dashboard.chat("/brain use bberry")["job"]
    for _ in range(200):
        if dashboard.jobs[job]["done"]:
            break
        time.sleep(.01)
    assert "claude_code@bberry" in dashboard.jobs[job]["reply"]
    assert "bberry" in agent.run("which brain is active?", channel="cli")
    assert "bberry" in agent.run("/brain", channel="cli")
    assert not seen


def test_busy_dashboard_does_not_steer_control_requests(team, ws):
    agent, _, _ = team
    app = DashboardApp(ws, agent=agent)
    app.current_job = "test"
    app.jobs["test"] = {"done": False}
    assert app.chat("switch to bberry") == {"reply": local_controls.BUSY}
    assert not agent._steering


def test_terminal_never_discards_task_after_slash_command(team, ws, monkeypatch):
    agent, backends, _ = team
    lines = iter(["/brain use bberry run tests", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(lines))
    terminal._chat(agent, None)
    assert backends["claude_code@bberry"].prompts[-1].endswith("run tests")


def test_startup_verifies_exact_cross_provider_target(team, ws, monkeypatch):
    monkeypatch.setattr(quota_refresh, "is_stale", lambda _: False)
    ws.save_config({"brains": {"chain": ["codex", "claude_code"]}})
    homestore.set_consent("claude_code", True)
    homestore.save_usage("codex:default", _reading(100))
    homestore.save_usage("claude_code:default", _reading(60))
    homestore.save_usage("claude_code:bberry", _reading(20))
    homestore.save_usage("claude_code:sidekick", _reading(5))
    brain_cli.block(ws, "claude_code@sidekick")
    assert "bberry" in quota_refresh.rehome_if_exhausted(ws)
    assert brains.resolve_chain(ws)[0].project_entry == "claude_code@bberry"
    assert accounts.computer_choice("claude_code") == "default"


def test_failed_target_cannot_fall_back_to_another_account(team, ws):
    from mishmish.failures import BrainFailure

    agent, backends, _ = team
    ws.save_config({"brains": {"chain": ["codex", "claude_code"]}})
    backends["claude_code@bberry"].script.append(BrainFailure("auth", "signed out"))
    assert "No other account" in agent.run("work on section 3 using bberry")
    assert not backends["codex"].prompts and not backends["claude_code"].prompts


def test_startup_requires_verifiable_login_and_recent_usage(team, ws, monkeypatch):
    monkeypatch.setattr(quota_refresh, "is_stale", lambda _: False)
    monkeypatch.setattr(brain_cli, "login_ok", lambda w, s: None if s.account == "bberry" else True)
    homestore.save_usage("claude_code:default", _reading(99))
    homestore.save_usage("claude_code:bberry", _reading(10))
    homestore.save_usage("claude_code:sidekick", _reading(20, time.time() - 3600))
    assert "no eligible account" in quota_refresh.rehome_if_exhausted(ws)
    assert accounts.current(ws, "claude_code") == "default"


def test_remote_prose_cannot_change_the_project_brain(team, ws):
    agent, backends, _ = team
    before = brains.resolve_chain(ws)
    agent.run("switch to bberry", "telegram-1", "telegram")
    assert brains.resolve_chain(ws) == before
    assert backends["claude_code"].prompts


def test_cli_and_dashboard_select_the_same_project_default(team, ws):
    from mishmish import cli

    assert cli.main(["--home", str(ws.root), "brain", "use", "bberry"]) == 0
    ws.reload()
    assert accounts.current(ws, "claude_code") == "bberry"
    app = DashboardApp(ws, agent=team[0])
    app.route("POST", "/api/brains/use", {}, {"project": True, "name": "claude_code@sidekick"})
    assert accounts.current(ws, "claude_code") == "sidekick"
    assert brains.resolve_chain(ws)[0].project_entry == "claude_code@sidekick"
    assert accounts.computer_choice("claude_code") == "default"


def test_private_refuses_a_switch_to_an_account_elsewhere(team, ws, monkeypatch):
    agent, _, seen = team
    ws.save_config({"brains": {"preset": "private"}})
    monkeypatch.setattr(brain_cli, "login_ok", lambda *a: pytest.fail("an account elsewhere was asked"))
    assert "Private is on" in agent.run("switch to bberry")
    assert not seen


@pytest.mark.parametrize("text", ["/brain why", "/brain preset", "/brain price", "/brain results"])
def test_every_way_to_look_at_brains_works_without_a_model(team, ws, text):
    agent, _, seen = team
    assert agent.run(text) == brain_cli.chat_command(ws, text)
    assert not seen
