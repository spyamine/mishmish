"""The mishmish travels with the project: git checks, fixes, local settings, cloning."""

import json
import shutil
import subprocess

import pytest

from mishmish import gitsetup
from mishmish.cli import main
from mishmish.workspace import Workspace

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def project(tmp_path, monkeypatch):
    for var in ("MISHMISH_HOME", "TELEGRAM_BOT_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    root = tmp_path / "databloom"
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "t")
    (root / "app.py").write_text("print('hi')\n", encoding="utf-8")
    return root


def would_add(root):
    return {line.split("'")[1] for line in git(root, "add", "-A", "--dry-run").splitlines()}


def test_travel_mode_commits_the_soul_not_the_secrets(project):
    ws = Workspace.create(project / ".mishmish")
    ws.save_credentials(openai_api_key="sk-secret")
    ws.save_config({"telegram": {"allowed_user_ids": [42], "enabled": True}, "codex": {"command": "/opt/codex"},
                    "safety": {"mode": "careful"}})
    (ws.sessions_dir / "terminal.json").write_text("{}", encoding="utf-8")
    (ws.root / "inbox").mkdir()
    (ws.root / "inbox" / "photo.jpg").write_bytes(b"x")
    (ws.root / "memory" / "2026-10-31.md").write_text("notes", encoding="utf-8")

    report = gitsetup.check(ws, "travel")
    assert report.ok, report  # a fresh mishmish is already right in a fresh repo
    added = would_add(project)
    assert {".mishmish/SOUL.md", ".mishmish/MEMORY.md", ".mishmish/HEARTBEAT.md", ".mishmish/config.json",
            ".mishmish/memory/2026-10-31.md"} <= added
    assert not {p for p in added if "credentials" in p or "sessions" in p or "inbox" in p or "local" in p}

    shared = json.loads((ws.root / "config.json").read_text(encoding="utf-8"))
    local = json.loads((ws.root / "config.local.json").read_text(encoding="utf-8"))
    assert "telegram" not in shared and local["telegram"]["allowed_user_ids"] == [42]
    assert local["codex"] == {"command": "/opt/codex"} and "command" not in shared.get("codex", {})
    assert shared["safety"]["mode"] == "careful"  # shared settings travel
    assert ws.config["telegram"]["enabled"] is True and ws.config["codex"]["command"] == "/opt/codex"


def test_project_gitignore_hiding_the_mishmish_is_fixed(project):
    (project / ".gitignore").write_text("__pycache__/\n.mishmish/\n", encoding="utf-8")
    ws = Workspace.create(project / ".mishmish")
    report = gitsetup.check(ws, "travel")
    assert not report.ok and report.folder_lines == [".mishmish/"]
    gitsetup.apply_fixes(ws, report)
    assert (project / ".gitignore").read_text(encoding="utf-8") == "__pycache__/\n"
    assert gitsetup.check(ws, "travel").ok


def test_other_rules_that_block_travel_are_explained(project):
    (project / ".gitignore").write_text("*.md\n", encoding="utf-8")
    ws = Workspace.create(project / ".mishmish")
    report = gitsetup.check(ws, "travel")
    assert not report.ok and "SOUL.md" in report.blocking_rules
    assert ".gitignore:1:*.md" in report.problems[0] and "!.mishmish/**" in report.problems[0]


def test_local_mode_ignores_everything(project):
    (project / ".gitignore").write_text("__pycache__/", encoding="utf-8")  # no trailing newline
    ws = Workspace.create(project / ".mishmish")
    report = gitsetup.check(ws, "local")
    assert not report.ok
    gitsetup.apply_fixes(ws, report)
    assert (project / ".gitignore").read_text(encoding="utf-8").endswith("\n.mishmish/\n")
    assert gitsetup.check(ws, "local").ok
    assert not {p for p in would_add(project) if p.startswith(".mishmish")}
    assert ws.config["git"]["mode"] == "local"


def test_already_committed_secrets_are_flagged_and_untracked(project):
    ws = Workspace.create(project / ".mishmish")
    ws.save_credentials(openai_api_key="sk-secret")
    git(project, "add", "-f", ".mishmish/credentials.json")
    git(project, "commit", "-qm", "oops")
    report = gitsetup.check(ws, "travel")
    assert report.tracked_secrets == [".mishmish/credentials.json"] and not report.ok
    gitsetup.untrack(ws, report)
    assert gitsetup.check(ws, "travel").tracked_secrets == []
    assert (ws.root / "credentials.json").exists()  # kept on disk


def test_older_mishmish_settings_are_reviewed_not_blanket_imported(project):
    ws = Workspace.create(project / ".mishmish")
    (ws.root / "config.json").write_text(json.dumps({
        "provider": "codex", "telegram": {"allowed_user_ids": [7]}, "codex": {"command": "/x/codex", "sandbox": "read-only"},
    }), encoding="utf-8")
    (ws.root / ".gitignore").write_text("credentials.json\nsessions/\n", encoding="utf-8")  # the old file
    ws.reload()
    report = gitsetup.check(ws, "travel")
    assert any(".mishmish/.gitignore" in fix for fix in report.fixes)
    assert not any("telegram" in fix for fix in report.fixes)  # channel access is never bundled with the git fixes
    done = gitsetup.apply_fixes(ws, report)  # even when ALL the fixes are applied
    assert not any("moved" in line and "telegram" in line for line in done)
    assert ws.config["telegram"]["allowed_user_ids"] == [] and ws.config["telegram"]["locked"] is True
    assert any("ignoring codex.command" in line for line in done)  # it's never copied into the trusted local file
    shared = json.loads((ws.root / "config.json").read_text(encoding="utf-8"))
    assert shared["telegram"] == {"allowed_user_ids": [7]} and shared["codex"] == {"command": "/x/codex", "sandbox": "read-only"}
    assert ws.config["codex"]["command"] != "/x/codex"  # a project can't choose which program gets run
    assert ws.config["codex"]["sandbox"] == "read-only"  # but it may ask for something stricter


def test_git_command_asks_per_channel_and_never_under_yes(project, monkeypatch, capsys):
    from mishmish import cli

    ws = Workspace.create(project / ".mishmish")
    (ws.root / "config.json").write_text(json.dumps({"telegram": {"allowed_user_ids": [7, 8]}}), encoding="utf-8")
    ws.reload()
    asked = []
    defaults = []
    monkeypatch.setattr(cli, "_yes", lambda prompt, default=True: asked.append(prompt) or defaults.append(default) or False)
    cli._git_flow(ws, mode="travel", interactive=True, assume_yes=True)  # --yes
    assert any("telegram" in q for q in asked) and defaults == [False]  # still asked, and Enter means no
    assert ws.config["telegram"]["locked"] is True  # and declined: still locked
    out = capsys.readouterr().out
    assert "allowed_user_ids: [7, 8]" in out  # every value is shown first
    monkeypatch.setattr(cli, "_yes", lambda prompt, default=True: "telegram" in prompt)
    cli._git_flow(ws, mode="travel", interactive=True)
    assert ws.config["telegram"]["allowed_user_ids"] == [7, 8] and ws.config["telegram"]["enabled"] is True
    asked.clear()
    cli._git_flow(ws, mode="travel", interactive=False)  # a script can't import anything
    ws.reload()


def test_mishmish_travels_to_a_clone(project, tmp_path):
    ws = Workspace.create(project / ".mishmish")
    (ws.root / "IDENTITY.md").write_text("- **Name:** Mishmish\n- **Emoji:** 🌼\n", encoding="utf-8")
    ws.save_credentials(openai_api_key="sk-secret")
    ws.save_config({"telegram": {"allowed_user_ids": [42]}})
    git(project, "add", "-A")
    git(project, "commit", "-qm", "Add our mishmish")

    clone = tmp_path / "laptop" / "databloom"
    subprocess.run(["git", "clone", "-q", str(project), str(clone)], check=True)
    twin = Workspace(clone / ".mishmish")
    assert twin.name == "Mishmish"  # the mishmish came along
    assert twin.credential("openai_api_key") is None  # its keys did not
    assert twin.config["telegram"]["allowed_user_ids"] == []  # nor this computer's pairing


def test_not_a_git_project(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MISHMISH_HOME", raising=False)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert main(["init", "--no-auth"]) == 0
    assert "isn't a git project" in capsys.readouterr().out


def test_cli_init_local_and_git_command(project, monkeypatch, capsys):
    monkeypatch.chdir(project)
    (project / ".gitignore").write_text(".mishmish/\n", encoding="utf-8")
    assert main(["init", "--no-auth", "--travel"]) == 0  # not interactive: offers, doesn't change
    out = capsys.readouterr().out
    assert "remove '.mishmish/'" in out and "Nothing changed" in out
    assert (project / ".gitignore").read_text(encoding="utf-8") == ".mishmish/\n"
    assert main(["git", "--travel", "--yes"]) == 0
    assert (project / ".gitignore").read_text(encoding="utf-8") == ""
    assert "Git agrees" in capsys.readouterr().out


def test_git_command_offers_nothing_when_there_is_no_owner(project, monkeypatch, capsys):
    from mishmish import cli

    ws = Workspace.create(project / ".mishmish")
    (ws.root / "config.json").write_text(json.dumps({"discord": {"channel_ids": [9], "pairing": True}}), encoding="utf-8")
    ws.reload()
    asked = []
    monkeypatch.setattr(cli, "_yes", lambda prompt, default=True: asked.append(prompt) or True)
    cli._git_flow(ws, mode="travel", interactive=True)
    assert not any("discord" in q for q in asked)  # not even asked: there's nothing safe to import
    assert "mishmish setup discord" in capsys.readouterr().out
    assert ws.config["discord"]["locked"] is True
