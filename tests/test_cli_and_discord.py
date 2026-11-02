from mishmish.channels.discord_bot import split_message
from mishmish.cli import main
from mishmish.workspace import Workspace


def test_cli_init_status_config(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MISHMISH_HOME", raising=False)
    assert main(["init", "--no-auth", "--provider", "openai"]) == 0
    ws = Workspace.load()
    assert ws.config["provider"] == "openai" and ws.config["model"] == "gpt-5"
    assert main(["config", "shell.cwd", "project"]) == 0
    assert Workspace.load().shell_cwd == tmp_path
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "OpenAI via API key (missing)" in out and "gpt-5" in out and "BOOTSTRAP.md pending" in out


def test_split_message():
    text = ("line\n" * 1000).strip()
    chunks = split_message(text)
    assert all(len(c) <= 2000 for c in chunks)
    assert "".join(c + "\n" for c in chunks).count("line") == 1000
    assert split_message("x" * 4500) == ["x" * 2000, "x" * 2000, "x" * 500]


def test_help_command(capsys):
    from mishmish.help import TOPICS

    assert main([]) == 0
    out = capsys.readouterr().out
    assert all(key in out for key in TOPICS)
    assert main(["help", "telegram"]) == 0  # alias -> channels
    assert "@BotFather" in capsys.readouterr().out
    assert main(["help", "nope"]) == 0
    assert "Unknown help topic" in capsys.readouterr().out
