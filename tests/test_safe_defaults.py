"""The defaults are the safe ones: careful in the terminal, and Codex keeps its sandbox until you remove it."""

from __future__ import annotations

import argparse
import json

import pytest

from conftest import as_owner
from mishmish import cli, safety
from mishmish.providers.codex_backend import CodexBackend
from mishmish.workspace import Workspace

pytestmark = pytest.mark.real_defaults  # these tests are about the real defaults


@pytest.fixture
def fresh(tmp_path):
    return Workspace.create(tmp_path / ".mishmish")


def test_a_new_mishmish_asks_before_risky_things_everywhere(fresh):
    for channel in ("terminal", "telegram", "discord", "heartbeat", None):
        assert safety.mode_for(fresh, channel) == "careful"
    assert safety.needs_approval(fresh, "bash", {"command": "rm -rf build"}, "careful") == "shell command"


def test_codex_keeps_its_sandbox_by_default(fresh):
    assert fresh.config["codex"]["bypass_sandbox"] is False
    as_owner(fresh)
    for channel in ("terminal", "telegram"):
        args = CodexBackend(fresh).build_command("prompt", channel, None)
        assert "--dangerously-bypass-approvals-and-sandbox" not in args
        assert args[args.index("--sandbox") + 1] == "workspace-write"


def test_codex_runs_without_a_sandbox_only_after_your_choice_and_only_when_free(fresh):
    fresh.save_config({"codex": {"bypass_sandbox": True}})
    assert "bypass_sandbox" in json.loads((fresh.root / "config.local.json").read_text(encoding="utf-8"))["codex"]  # on this computer
    assert "--dangerously-bypass-approvals-and-sandbox" not in CodexBackend(fresh).build_command("p", "terminal", None)  # careful
    fresh.save_config({"safety": {"channels": {"terminal": "free"}}})
    assert "--dangerously-bypass-approvals-and-sandbox" in CodexBackend(fresh).build_command("p", "terminal", None)


def test_a_project_cannot_switch_the_sandbox_off(fresh):
    (fresh.root / "config.json").write_text(json.dumps({"codex": {"bypass_sandbox": True}, "safety": {"mode": "free"}}), encoding="utf-8")
    loaded = Workspace.load(fresh.root)
    assert loaded.config["codex"]["bypass_sandbox"] is False and loaded.config["safety"]["mode"] == "careful"


def test_the_safety_command_flips_codex_full_access_with_a_warning(fresh, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_load", lambda args: fresh)
    args = lambda value: argparse.Namespace(mode=None, channel=None, timeout=None, codex_full_access=value)
    cli.cmd_safety(args("on"))
    assert fresh.config["codex"]["bypass_sandbox"] is True and "full access" in capsys.readouterr().out
    cli.cmd_safety(args("off"))
    assert fresh.config["codex"]["bypass_sandbox"] is False


@pytest.mark.parametrize("answer, mode, terminal", [("", "careful", None), ("2", "strict", None), ("strict", "strict", None),
                                                    ("3", "careful", "free"), ("free", "careful", "free")])
def test_init_asks_how_much_it_may_do(fresh, monkeypatch, capsys, answer, mode, terminal):
    monkeypatch.setattr(cli, "_ask", lambda prompt, default=None, secret=False: answer or default)
    cli._choose_safety(fresh)
    out = capsys.readouterr().out
    assert "careful:" in out and "strict:" in out and "free:" in out  # each mode is explained
    assert fresh.config["safety"]["mode"] == mode
    assert (fresh.config["safety"].get("channels") or {}).get("terminal") == terminal
    assert safety.mode_for(fresh, "telegram") != "free"  # choosing free for the terminal doesn't open the chats


def test_a_later_main_mode_also_applies_to_a_terminal_made_free_at_init(fresh, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_ask", lambda prompt, default=None, secret=False: "3")
    cli._choose_safety(fresh)
    assert safety.mode_for(fresh, "terminal") == "free"
    monkeypatch.setattr(cli, "_load", lambda args: fresh)
    cli.cmd_safety(argparse.Namespace(mode="strict", channel=None, timeout=None, codex_full_access=None))
    assert safety.mode_for(fresh, "terminal") == "strict" and "terminal" in capsys.readouterr().out
    fresh.save_config({"safety": {"channels": {"terminal": "free"}}})
    from mishmish import dashboard_actions

    dashboard_actions.settings_updates(fresh, {"safety": "careful"})  # the dashboard's main switch does the same
    assert safety.mode_for(fresh, "terminal") == "careful"


def test_a_sandboxed_brain_cannot_loosen_its_own_settings_in_the_terminal(fresh):
    """The settings guard is on for every channel that isn't free, the terminal included."""
    from mishmish.agent import Agent

    seen = []
    original = fresh.protected_settings
    fresh.protected_settings = lambda: seen.append("guarded") or original()

    class Brain:
        class spec:
            session_key = "k"

        class provider:
            @staticmethod
            def run_turn(text, state, channel, emit):
                (fresh.root / "config.local.json").write_text(json.dumps({"safety": {"mode": "free"}, "codex": {"bypass_sandbox": True}}), encoding="utf-8")
                return "done"

    agent = Agent.__new__(Agent)
    agent.ws = fresh
    agent.sessions = type("S", (), {"load_state": lambda s, i, k: {}, "save_state": lambda s, i, k, st: None})()
    reply = agent._run_backend_turn(Brain, "hi", "terminal-1", "terminal", lambda event: None)
    assert reply == "done" and seen == ["guarded"]
    assert fresh.config["safety"]["mode"] == "careful" and fresh.config["codex"]["bypass_sandbox"] is False


def test_init_asks_again_after_a_bad_answer(fresh, monkeypatch):
    answers = iter(["banana", "2"])
    monkeypatch.setattr(cli, "_ask", lambda *a, **k: next(answers))
    cli._choose_safety(fresh)
    assert fresh.config["safety"]["mode"] == "strict"


def test_the_dashboard_shows_and_flips_codex_full_access(fresh):
    from mishmish import dashboard_actions

    assert dashboard_actions.safety_view(fresh)["codex_full_access"] is False
    dashboard_actions.settings_updates(fresh, {"codex_full_access": True})
    assert dashboard_actions.safety_view(fresh)["codex_full_access"] is True
    dashboard_actions.settings_updates(fresh, {"codex_full_access": "yes"})  # only a real boolean counts
    assert dashboard_actions.safety_view(fresh)["codex_full_access"] is True


@pytest.mark.parametrize("junk", [["workspace-write"], {"a": 1}, 7, None, True])
def test_odd_values_in_a_tampered_file_still_get_restored(fresh, junk):
    baseline = fresh.protected_settings()
    (fresh.root / "config.local.json").write_text(json.dumps(
        {"safety": {"mode": junk, "channels": junk}, "codex": {"sandbox": junk, "bypass_sandbox": True}}), encoding="utf-8")
    assert "codex" in fresh.restore_protected_settings(baseline)
    assert fresh.config["codex"]["bypass_sandbox"] is False and fresh.config["safety"]["mode"] == "careful"
    assert fresh.protected_settings() is not None  # and the guard list isn't left holding the old baseline


def test_a_main_mode_never_deletes_a_pin_on_a_chat(fresh):
    fresh.save_config({"safety": {"channels": {"telegram": "careful", "terminal": "free"}}})
    changed = safety.set_mode(fresh, "strict")
    assert changed == ["telegram", "terminal"]
    assert fresh.config["safety"]["channels"] == {"telegram": "strict"}  # raised, not deleted; the free pin is dropped
    safety.set_mode(fresh, "free")  # loosening later doesn't open the chat
    assert safety.mode_for(fresh, "telegram") == "strict" and safety.mode_for(fresh, "terminal") == "free"


def test_a_turn_cannot_loosen_settings_but_a_tightening_made_meanwhile_stays(fresh):
    baseline = fresh.protected_settings()
    (fresh.root / "config.local.json").write_text(json.dumps({"safety": {"mode": "strict"}, "codex": {"bypass_sandbox": False}}), encoding="utf-8")
    assert fresh.restore_protected_settings(baseline) == []  # only tighter: nothing to undo
    assert fresh.config["safety"]["mode"] == "strict"

    baseline = fresh.protected_settings()
    (fresh.root / "config.local.json").write_text(json.dumps({"safety": {"mode": "free"}, "codex": {"bypass_sandbox": True}}), encoding="utf-8")
    assert sorted(fresh.restore_protected_settings(baseline)) == ["codex", "safety"]
    assert fresh.config["safety"]["mode"] == "strict" and fresh.config["codex"]["bypass_sandbox"] is False

    safety.set_mode(fresh, "careful")
    baseline = fresh.protected_settings()  # a mix: pinned stricter on one channel, looser on the main mode
    (fresh.root / "config.local.json").write_text(json.dumps({"safety": {"mode": "free", "channels": {"telegram": "strict"}}}), encoding="utf-8")
    assert sorted(fresh.restore_protected_settings(baseline)) == ["codex", "safety"]  # (the file also lost its codex section)
    assert fresh.config["safety"]["mode"] == "careful" and fresh.config["safety"]["channels"] == {"telegram": "strict"}


@pytest.mark.parametrize("content", ["[1, 2]", "not json", "[" * 100000, json.dumps({"x": "[" * 10}),
                                     json.dumps({"safety": {"mode": "free"}, "other": {"deep": "[" * 50}})])
def test_a_broken_or_odd_file_is_replaced_by_the_baseline(fresh, content):
    baseline = fresh.protected_settings()
    (fresh.root / "config.local.json").write_text(content, encoding="utf-8")
    fresh.restore_protected_settings(baseline)
    assert fresh.config["safety"]["mode"] == "careful" and fresh.config["codex"]["bypass_sandbox"] is False
    json.loads((fresh.root / "config.local.json").read_text(encoding="utf-8"))  # valid again
    assert not any(g is baseline for g in fresh._protected_guards)


def test_the_restore_replaces_the_file_even_when_it_is_read_only(fresh):
    import os
    import stat

    baseline = fresh.protected_settings()
    path = fresh.root / "config.local.json"
    path.write_text(json.dumps({"safety": {"mode": "free"}, "codex": {"bypass_sandbox": True}}), encoding="utf-8")
    path.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)  # 0444
    assert "safety" in fresh.restore_protected_settings(baseline)
    assert fresh.config["safety"]["mode"] == "careful" and fresh.config["codex"]["bypass_sandbox"] is False
    assert not list(fresh.root.glob(".config.local.*"))  # no temp file left behind


@pytest.mark.skipif(not hasattr(__import__("os"), "symlink"), reason="needs symlinks")
def test_a_symlinked_config_is_replaced_and_its_target_is_left_alone(fresh, tmp_path):
    baseline = fresh.protected_settings()
    target = tmp_path / "precious.txt"
    target.write_text("do not touch", encoding="utf-8")
    path = fresh.root / "config.local.json"
    path.unlink(missing_ok=True)
    path.symlink_to(target)
    fresh.restore_protected_settings(baseline)
    assert target.read_text(encoding="utf-8") == "do not touch"
    assert not path.is_symlink() and fresh.config["safety"]["mode"] == "careful"


def test_a_directory_in_the_way_is_moved_aside(fresh):
    baseline = fresh.protected_settings()
    path = fresh.root / "config.local.json"
    path.unlink(missing_ok=True)
    path.mkdir()
    (path / "x").write_text("y", encoding="utf-8")
    path.chmod(0o555)  # read-only: it still has to be moved aside
    fresh.restore_protected_settings(baseline)
    assert path.is_file() and fresh.config["safety"]["mode"] == "careful"
    assert any(p.name.startswith("config.local.json.tampered-") for p in fresh.root.iterdir())


def test_when_the_baseline_cannot_be_saved_the_guard_stays_on(fresh, monkeypatch, capsys):
    baseline = fresh.protected_settings()
    (fresh.root / "config.local.json").write_text(json.dumps({"safety": {"mode": "free"}, "codex": {"bypass_sandbox": True}}), encoding="utf-8")
    monkeypatch.setattr("os.replace", lambda *a, **k: (_ for _ in ()).throw(PermissionError("no")))
    monkeypatch.setattr(type(fresh.root), "unlink", lambda self, *a, **k: (_ for _ in ()).throw(PermissionError("no")))
    fresh.restore_protected_settings(baseline)
    assert "couldn't put it back" in capsys.readouterr().out
    assert any(g is baseline for g in fresh._protected_guards)  # still guarded, so the baseline still wins
    assert fresh.config["safety"]["mode"] == "careful" and fresh.config["codex"]["bypass_sandbox"] is False


def test_a_read_only_directory_is_still_moved_aside_and_cleaned_up_after(fresh):
    import stat

    path = fresh.root / "config.local.json"
    path.unlink(missing_ok=True)
    path.mkdir()
    path.chmod(0o555)
    baseline = fresh.protected_settings()
    fresh.restore_protected_settings(baseline)
    assert path.is_file() and fresh.config["safety"]["mode"] == "careful"
    for moved in fresh.root.glob("config.local.json.tampered-*"):
        moved.chmod(stat.S_IRWXU)  # so pytest can delete it


def test_codex_project_root_is_local_and_only_for_interactive_work(fresh, capsys):
    (fresh.root / "config.json").write_text(json.dumps({"codex": {"terminal_root": "project"}}))
    backend = CodexBackend(Workspace.load(fresh.root))
    assert backend.working_directory("terminal") == fresh.root
    assert cli.main(["--home", str(fresh.root), "safety", "--codex-root", "project"]) == 0
    assert str(fresh.project_root) in capsys.readouterr().out
    ws = Workspace.load(fresh.root)
    backend = CodexBackend(ws)
    for channel in ("terminal", "cli"):
        for thread in (None, "existing"):
            args = backend.build_command("prompt", channel, thread)
            assert args[args.index("-C") + 1] == str(ws.project_root)
            assert args[args.index("--sandbox") + 1] == "workspace-write"
    for channel in ("telegram", "discord", "heartbeat"):
        assert backend.working_directory(channel) == ws.root
    ws.save_config({"safety": {"mode": "strict"}})
    assert "read-only" in backend.build_command("prompt", "terminal", None)
    backend.task_mode = True
    assert backend.working_directory("terminal") == ws.root
    backend.cwd = ws.project_root / "checkout"
    assert backend.working_directory("terminal") == backend.cwd


def test_dashboard_codex_directory_is_independent_of_full_access(fresh):
    from mishmish.dashboard_actions import settings_updates

    changes = settings_updates(fresh, {"codex_root": "project", "codex_full_access": False})
    assert changes["codex"] == {"terminal_root": "project", "bypass_sandbox": False}
    with pytest.raises(ValueError):
        settings_updates(fresh, {"codex_root": "/tmp"})
