import json
import os

import pytest

from minion.workspace import Workspace, WorkspaceError, find_workspace


def test_create_lays_out_files(ws):
    for name in ("AGENTS.md", "SOUL.md", "IDENTITY.md", "USER.md", "TOOLS.md", "MEMORY.md", "BOOTSTRAP.md"):
        assert (ws.root / name).is_file()
    assert (ws.root / "memory").is_dir()
    assert ws.is_bootstrapping
    assert ws.name == "minion"
    assert ws.config["provider"] == "anthropic"
    assert ws.config["model"] == "claude-opus-5-5"


def test_create_twice_fails(ws):
    with pytest.raises(WorkspaceError):
        Workspace.create(ws.root)


def test_find_workspace_walks_up(ws, tmp_path):
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    assert find_workspace(nested) == ws.root


def test_identity_name_parsed(ws):
    (ws.root / "IDENTITY.md").write_text("# IDENTITY.md\n\n- **Name:** Kevin\n- **Emoji:** 🍌\n")
    assert ws.name == "Kevin"
    assert ws.emoji == "🍌"


def test_system_prompt_contains_files_and_runtime(ws):
    ws.daily_note_path().write_text("did a thing today")
    prompt = ws.system_prompt("discord")
    assert '<workspace_file name="SOUL.md">' in prompt
    assert '<workspace_file name="BOOTSTRAP.md">' in prompt
    assert "did a thing today" in prompt
    assert "channel: discord" in prompt
    assert "still being born" in prompt
    (ws.root / "BOOTSTRAP.md").unlink()
    assert "still being born" not in ws.system_prompt()


def test_credentials_file_and_env_override(ws, monkeypatch):
    ws.save_credentials(anthropic_api_key="from-file")
    path = ws.root / "credentials.json"
    assert json.loads(path.read_text()) == {"anthropic_api_key": "from-file"}
    if os.name == "posix":
        assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert ws.credential("anthropic_api_key") == "from-file"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "from-env")
    assert ws.credential("anthropic_api_key") == "from-env"


def test_save_config_deep_merges(ws):
    ws.save_config({"anthropic": {"effort": "xhigh"}})
    assert ws.config["anthropic"]["effort"] == "xhigh"
    assert ws.config["anthropic"]["compaction"] is True
    assert Workspace(ws.root).config["anthropic"]["effort"] == "xhigh"
