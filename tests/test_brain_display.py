"""What mishmish says it's running on has to be what it's really running on, wherever it says so."""

import argparse
import io
import sys
import time

import pytest

from mishmish import brain_cli, brains, cli, homestore
from mishmish.agent import Agent
from mishmish.channels.terminal import run_terminal
from mishmish.dashboard import DashboardApp
from mishmish.router import Router, Turn

from test_brain_survival import reading, world  # noqa: F401  (world is a fixture)


def on_claude_code(ws, monkeypatch):
    """Set up with Codex, then moved to Claude Code: `provider` in the config still says codex."""
    ws.save_config({"provider": "codex", "model": "gpt-old"})
    monkeypatch.setattr(brains, "program_path", lambda w, p: f"/fake/{p}")
    brain_cli.use(ws, "claude_code")
    assert ws.config["provider"] == "codex"


def test_the_chat_banner_shows_the_brain_in_use(ws, monkeypatch, capsys):
    on_claude_code(ws, monkeypatch)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))  # piped: the chat ends straight away
    (ws.root / "BOOTSTRAP.md").unlink(missing_ok=True)
    ws.reload()
    run_terminal(Agent(ws))
    out = capsys.readouterr().out
    assert "Claude Code" in out and "codex" not in out.lower() and "gpt-old" not in out


def test_mishmish_status_agrees_with_itself(ws, monkeypatch, capsys):
    on_claude_code(ws, monkeypatch)
    monkeypatch.setattr(cli, "_load", lambda args: ws)
    monkeypatch.setattr(brain_cli, "login_ok", lambda w, spec: True)
    cli.cmd_status(argparse.Namespace())
    out = capsys.readouterr().out
    assert "Claude subscription via Claude Code (signed in)" in out
    assert "Codex" not in out.split("Next")[0] and "gpt-old" not in out


def test_status_checks_the_sign_in_of_the_account_in_use(ws, monkeypatch, capsys):
    on_claude_code(ws, monkeypatch)
    monkeypatch.setattr(cli, "_load", lambda args: ws)
    seen = []
    monkeypatch.setattr(brain_cli, "login_ok", lambda w, spec: seen.append(spec.name) or False)
    cli.cmd_status(argparse.Namespace())
    assert seen == ["claude_code"] and "NOT signed in" in capsys.readouterr().out


def test_status_describes_a_local_brain_as_local(world, ws, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr(cli, "_load", lambda args: ws)
    for spec in brains.resolve_chain(ws):
        if spec.is_real:
            homestore.set_cooldown(spec.key, time.time() + 600, "limit", "out")
    cli.cmd_status(argparse.Namespace())
    out = capsys.readouterr().out
    assert "OpenAI via API key" not in out and "local model" in out


def test_the_dashboard_shows_the_brain_in_use(ws, monkeypatch):
    on_claude_code(ws, monkeypatch)
    overview = DashboardApp(ws).overview()
    assert overview["provider"] == "claude_code" and overview["brain"] == "Claude Code"
    assert overview["model"] != "gpt-old"


def test_the_safety_note_about_codex_follows_the_brains_not_the_old_setting(ws, monkeypatch, capsys):
    on_claude_code(ws, monkeypatch)
    ws.save_config({"safety": {"mode": "careful"}, "brains": {"blocked": ["codex"]}})
    monkeypatch.setattr(cli, "_load", lambda args: ws)
    cli.cmd_safety(argparse.Namespace(mode=None, channel=None, timeout=None, codex_full_access=None))
    assert "ChatGPT/Codex" not in capsys.readouterr().out


def test_the_brain_list_marks_the_one_really_in_use_when_the_first_is_out(world, ws):  # noqa: F811
    ws.save_config({"brains": {"mode": "auto"}})
    homestore.set_cooldown(brains.resolve_chain(ws)[0].key, time.time() + 600, "limit", "out")
    lines = brain_cli.chain_lines(ws)
    assert "active" not in lines[0] and "active" in lines[1] and "Claude Code" in lines[1]


# Whether a backup takes over depends on the switch mode: don't announce one that won't be used.
@pytest.mark.parametrize("mode", ["ask", "off"])
def test_a_backup_that_needs_your_yes_is_not_shown_as_in_use(world, ws, mode):  # noqa: F811
    ws.save_config({"brains": {"mode": mode}})
    homestore.set_cooldown(brains.resolve_chain(ws)[0].key, time.time() + 600, "limit", "out")
    lines = brain_cli.status_lines(ws)
    assert lines[0].split()[1] == "Codex" and "out until" in lines[3]


def _real_choice(agent, ws):
    return agent.router.choose(Turn("terminal", "terminal", None, lambda text: None))


def _main_out(ws):
    homestore.set_cooldown(brains.resolve_chain(ws)[0].key, time.time() + 600, "limit", "out")


def _main_low(ws):
    homestore.save_usage(brains.resolve_chain(ws)[0].key, reading(99))


@pytest.mark.parametrize("mode, setup", [
    ("auto", None), ("ask", None), ("off", None),
    ("auto", _main_out),
    ("auto", _main_low),
    ("ask", lambda ws: (_main_out(ws), ws.update_brain_state({"approved_brain": "claude_code"}))),
    ("ask", lambda ws: (_main_low(ws), ws.update_brain_state({"approved_brain": "claude_code"}))),
], ids=["auto", "ask", "off", "auto-out", "auto-low", "ask-out-approved", "ask-low-approved"])
def test_what_is_shown_is_what_the_router_really_picks(world, ws, mode, setup):  # noqa: F811
    agent, _ = world
    ws.save_config({"brains": {"mode": mode}})
    if setup:
        setup(ws)
    assert agent.router.expected().name == _real_choice(agent, ws).spec.name


def test_only_local_help_left_in_ask_mode_is_shown_as_such(world, ws):  # noqa: F811
    agent, _ = world
    ws.save_config({"brains": {"mode": "ask", "blocked": ["claude_code"]}})
    _main_out(ws)
    assert agent.router.expected().name == "legume" == _real_choice(agent, ws).spec.name


def test_a_preference_that_cant_take_effect_says_so(ws, monkeypatch):
    ws.save_config({"provider": "codex"})
    monkeypatch.setattr(brains, "program_path", lambda w, p: f"/fake/{p}")
    answer = brain_cli.use(ws, "openai")  # a paid brain with no monthly cap is never used
    assert brains.resolve_chain(ws)[0].name == "codex"
    assert "Preferring" not in answer and "Codex" in answer
    assert not ws.config["brains"].get("prefer")


def test_a_refused_preference_keeps_the_one_you_had_and_names_it(ws, monkeypatch):
    on_claude_code(ws, monkeypatch)
    answer = brain_cli.use(ws, "openai")
    assert "Claude Code stays first" in answer
    assert brains.resolve_chain(ws)[0].name == "claude_code"


def test_a_real_preference_still_takes_effect(ws, monkeypatch):
    on_claude_code(ws, monkeypatch)
    assert brains.resolve_chain(ws)[0].name == "claude_code" and ws.config["brains"]["prefer"] == "claude_code"


def test_signing_in_tells_you_when_another_brain_stays_first(ws, monkeypatch, capsys):
    on_claude_code(ws, monkeypatch)
    cli._warn_if_not_first(ws, "anthropic")
    out = capsys.readouterr().out
    assert "Claude Code" in out and "mishmish brain use anthropic" in out


def test_signing_in_says_nothing_when_that_brain_is_first(ws, monkeypatch, capsys):
    on_claude_code(ws, monkeypatch)
    cli._warn_if_not_first(ws, "claude_code")
    assert capsys.readouterr().out == ""
