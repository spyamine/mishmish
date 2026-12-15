"""Other names for mishmish: one for every project (mm), or one that opens a single project from anywhere (naima)."""

import os
import sys
from pathlib import Path

import pytest

from mishmish import aliases, cli, homestore
from mishmish.dashboard import DashboardApp
from mishmish.workspace import Workspace

EXE = ".exe" if sys.platform == "win32" else ""


@pytest.fixture(autouse=True)
def typed_as_mishmish(monkeypatch):
    monkeypatch.setattr(aliases, "_current", "mishmish")  # restored after each test, whatever main() set


@pytest.fixture
def bin_dir():
    return Path(os.environ["MISHMISH_ALIAS_DIR"])


def run_as(monkeypatch, name, *args, cwd=None):
    """Start mishmish the way a launcher called `name` does."""
    monkeypatch.setattr(sys, "argv", [str(Path(os.environ["MISHMISH_ALIAS_DIR"]) / name), *args])
    if cwd:
        monkeypatch.chdir(cwd)
    return cli.main()


# ----------------------------------------------------------------------------- the name you typed
@pytest.mark.parametrize("argv0, name", [
    ("C:\\Users\\me\\.local\\bin\\naima", "naima"), ("/home/me/.local/bin/mm", "mm"), ("C:\\bin\\MM.exe", "mm"),
    ("/x/site-packages/mishmish/__main__.py", "mishmish"), ("-c", "mishmish"), ("", "mishmish"), ("/bin/minion", "minion"),
])
def test_the_name_you_typed(argv0, name):
    assert aliases.invoked(argv0) == name


def test_hints_name_the_command_you_typed(monkeypatch):
    text = "Run `mishmish update` or `mishmish`, see mishmish help, --home: mishmish --home X chat"
    assert aliases.as_typed(text) == text  # started as mishmish: nothing changes
    aliases.use("naima")
    assert aliases.as_typed(text) == "Run `naima update` or `naima`, see naima help, --home: naima --home X chat"
    prose = "your mishmish is ready · ~/.mishmish-hive · .mishmish/ · MISHMISH_HOME · spyamine/mishmish.git · mishmish's memory"
    assert aliases.as_typed(prose) == prose
    assert aliases.as_typed("usage: mishmish\n       config") == "usage: naima\n       config"  # argparse wraps lines


def test_every_command_is_known_to_the_hints():
    parser = cli.build_parser()
    sub = next(a for a in parser._actions if isinstance(getattr(a, "choices", None), dict))
    assert set(sub.choices) == set(aliases.SUBCOMMANDS)


def test_help_and_usage_use_the_typed_name(monkeypatch, capsys):
    with pytest.raises(SystemExit):
        run_as(monkeypatch, "naima", "--help")
    out = capsys.readouterr().out
    assert out.startswith("usage: naima") and "`naima" in out and "mishmish config" not in out
    assert run_as(monkeypatch, "naima", "help", "commands") == 0
    assert "naima chat" in capsys.readouterr().out


# ----------------------------------------------------------------------------- making them
def test_a_computer_alias(bin_dir, capsys):
    assert cli.main(["alias", "add", "zq"]) == 0
    launcher = bin_dir / f"zq{EXE}"
    assert launcher.is_file() or launcher.is_symlink()
    if sys.platform != "win32":
        assert os.readlink(launcher) == "mishmish"  # follows mishmish through updates
    assert aliases.project_of("zq") is None
    assert [r["name"] for r in aliases.listing()] == ["zq"] and aliases.listing()[0]["ok"]
    assert "another name for mishmish" in capsys.readouterr().out
    assert cli.main(["alias", "remove", "zq"]) == 0
    assert not launcher.exists() and not launcher.is_symlink() and aliases.listing() == []


def test_a_project_alias_opens_its_project_from_anywhere(ws, monkeypatch, tmp_path):
    assert cli.main(["--home", str(ws.root), "alias", "add", "zqproj", "--project"]) == 0
    assert aliases.project_of("zqproj") == str(ws.root)
    seen = {}
    monkeypatch.setattr(cli, "cmd_status", lambda args: seen.setdefault("home", args.home) and 0)
    elsewhere = tmp_path / "elsewhere"
    Workspace.create(elsewhere / ".mishmish")  # even inside another project, the name means its own
    run_as(monkeypatch, "zqproj", "status", cwd=elsewhere)
    assert seen["home"] == str(ws.root)
    seen.clear()
    run_as(monkeypatch, "zqproj", "--home", str(elsewhere / ".mishmish"), "status")
    assert seen["home"] == str(elsewhere / ".mishmish")  # --home still wins


def test_a_project_alias_for_a_named_folder(ws):
    assert cli.main(["alias", "add", "zqfolder", "--project", str(ws.project_root)]) == 0
    assert aliases.project_of("zqfolder") == str(ws.root)
    assert cli.main(["alias", "add", "zqnone", "--project", str(ws.project_root / "nothing-here")]) == 1


def test_a_moved_project_is_explained_not_replaced(ws, monkeypatch, tmp_path, capsys):
    aliases.add("zqgone", ws.root)
    (ws.root / "config.json").unlink()
    Workspace.create(tmp_path / "here" / ".mishmish")
    assert run_as(monkeypatch, "zqgone", "status", cwd=tmp_path / "here") == 1  # never quietly another project
    assert "no mishmish there any more" in capsys.readouterr().err
    assert run_as(monkeypatch, "zqgone", "help") == 0
    assert aliases.listing()[0]["problem"] == "its project isn't there any more"


@pytest.mark.parametrize("name, why", [
    ("mishmish", "own names"), ("minion", "own names"), ("chat", "mishmish command"), ("nul", "Windows"),
    ("9lives", "letters"), ("has space", "letters"), ("a" * 33, "letters"), ("", "letters"),
])
def test_names_that_are_refused(name, why):
    with pytest.raises(aliases.AliasError, match=why):
        aliases.add(name)


def test_a_name_never_hides_another_program(bin_dir, monkeypatch):
    (bin_dir / f"zqtaken{EXE}").write_text("someone else's program", encoding="utf-8")
    with pytest.raises(aliases.AliasError, match="already a `zqtaken`"):
        aliases.add("zqtaken")
    assert (bin_dir / f"zqtaken{EXE}").read_text(encoding="utf-8") == "someone else's program"
    monkeypatch.setattr(aliases.shutil, "which", lambda name: "/usr/bin/claude" if name == "claude" else None)
    with pytest.raises(aliases.AliasError, match="/usr/bin/claude"):
        aliases.add("claude")
    assert aliases.listing() == []


def test_adding_again_changes_what_it_opens(ws):
    aliases.add("zqagain")
    aliases.add("zqagain", ws.root)
    assert aliases.project_of("zqagain") == str(ws.root) and len(aliases.listing()) == 1


def test_remove_all(capsys):
    aliases.add("zqone")
    aliases.add("zqtwo")
    assert cli.main(["alias", "remove", "--all"]) == 0
    assert aliases.listing() == [] and "zqone, zqtwo" in capsys.readouterr().out
    assert cli.main(["alias", "remove", "zqone"]) == 1


def test_without_the_mishmish_command_nothing_is_made(bin_dir):
    (bin_dir / f"mishmish{EXE}").unlink()
    with pytest.raises(aliases.AliasError, match="can't find the `mishmish` command"):
        aliases.add("zqlost")


def test_started_by_python_m_it_finds_this_install_on_path(monkeypatch, tmp_path):
    """The Desktop icon runs `python -m mishmish`: names must still go where you type them, not into the tool's folder."""
    monkeypatch.delenv("MISHMISH_ALIAS_DIR")
    venv, other, mine = tmp_path / "venv", tmp_path / "other-install", tmp_path / "local-bin"
    for folder, content in ((venv, "ours"), (other, "another mishmish"), (mine, "ours")):
        folder.mkdir()
        (folder / f"mishmish{EXE}").write_text(content, encoding="utf-8")
    monkeypatch.setattr(sys, "executable", str(venv / "python"))
    monkeypatch.setattr(sys, "argv", [str(tmp_path / "pkg" / "__main__.py")])
    monkeypatch.setenv("PATH", os.pathsep.join(["relative-bin", str(other), str(mine)]))
    assert aliases.bin_dir() == mine.resolve()
    monkeypatch.setenv("PATH", str(other))
    assert aliases.bin_dir() is None  # never another install's folder
    monkeypatch.setattr(sys, "argv", [str(other / "mishmish")])
    assert aliases.bin_dir() == other.resolve()  # started by that command: its folder


def test_the_list_lives_on_this_computer_only(ws):
    aliases.add("zqhere", ws.root)
    assert "zqhere" in homestore.read()["aliases"]
    assert "zqhere" not in (ws.root / "config.json").read_text(encoding="utf-8")


# ----------------------------------------------------------------------------- /alias in the chat
def test_alias_in_the_chat(ws):
    assert "No other names yet" in aliases.chat_command(ws, "/alias") and "project" in aliases.chat_command(ws, "/alias")
    assert "another name for mishmish" in aliases.chat_command(ws, "/alias add zqchat")
    assert "opens this project" in aliases.chat_command(ws, "/alias add zqhome project")
    assert aliases.project_of("zqhome") == str(ws.root) and aliases.project_of("zqchat") is None
    listed = aliases.chat_command(ws, "/alias list")
    assert "zqchat" in listed and "zqhome" in listed and "opens this project" in listed
    assert "✗" in aliases.chat_command(ws, "/alias add minion")
    assert "is gone" in aliases.chat_command(ws, "/alias remove zqchat")
    assert "zqhome" in aliases.chat_command(ws, "/alias remove all") and aliases.listing() == []
    assert aliases.chat_command(ws, "/alias whatever") == aliases.CHAT_USAGE


def test_the_terminal_chat_knows_alias():
    terminal = (Path(cli.__file__).parent / "channels" / "terminal.py").read_text(encoding="utf-8")
    assert terminal.count('text == "/alias"') == 2  # also while it's working: it needs no brain


# ----------------------------------------------------------------------------- offered for you
def test_init_offers_a_name_for_the_project(ws, monkeypatch, tmp_path):
    project = tmp_path / "Naima AI"
    new = Workspace.create(project / ".mishmish")
    monkeypatch.setattr(cli, "_yes", lambda prompt, default=True: True)
    cli._offer_project_alias(new)
    assert aliases.project_of("naima-ai") == str(new.root)
    assert aliases.suggestion(project) is None  # taken now


def test_saying_no_makes_nothing(ws, monkeypatch):
    monkeypatch.setattr(cli, "_yes", lambda prompt, default=True: False)
    cli._offer_project_alias(ws)
    assert aliases.listing() == []


def test_the_dashboard_card(ws):
    app = DashboardApp(ws, agent=object(), token="secret")
    view = app.route("GET", "/api/aliases", {}, {})
    assert view["built_in"] == ["mishmish", "mish", "minion"] and view["can_add"] and view["suggestion"]
    made = app.route("POST", "/api/aliases/add", {}, {"name": "zqpage", "project": True})
    assert made["aliases"][0]["here"] and made["suggestion"] is None and "opens this project" in made["message"]
    app.route("POST", "/api/aliases/add", {}, {"name": "zqpage2", "project": False})
    with pytest.raises(ValueError, match="own names"):
        app.route("POST", "/api/aliases/add", {}, {"name": "minion"})
    assert app.route("POST", "/api/aliases/remove", {}, {"name": "zqpage"})["message"] == "zqpage is gone"
    assert app.route("POST", "/api/aliases/remove", {}, {"all": True})["aliases"] == []
