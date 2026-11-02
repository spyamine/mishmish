import pytest

from mishmish.workspace import Workspace


@pytest.fixture
def ws(tmp_path, monkeypatch):
    for var in ("MISHMISH_HOME", "MINION_HOME", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "DISCORD_BOT_TOKEN", "DISCORD_WEBHOOK_URL"):
        monkeypatch.delenv(var, raising=False)
    return Workspace.create(tmp_path / ".mishmish")
