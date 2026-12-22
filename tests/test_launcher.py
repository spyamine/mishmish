"""Nobody should need a terminal: a double-click opens the dashboard, and a page creates the project."""

import http.client
import json
import plistlib
import stat
import sys
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from mishmish import launcher, projects
from mishmish.cli import build_parser, cmd_dashboard
from mishmish.dashboard import DashboardApp, reopen_running, serve
from mishmish.workspace import Workspace


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder = tmp_path / "me"
    folder.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: folder))
    monkeypatch.delenv("MISHMISH_HOME", raising=False)
    monkeypatch.delenv("MINION_HOME", raising=False)
    monkeypatch.setattr(projects, "best_brain", lambda: "codex")
    return folder


@pytest.fixture
def app(home):
    return DashboardApp(None, token="secret")


def post(app, address, **body):
    return app.route("POST", address, {}, body)


def get(app, address, **query):
    return app.route("GET", address, {k: [v] for k, v in query.items()}, {})


# ----------------------------------------------------------------------------- the launcher
def test_mac_app_starts_the_dashboard_and_gets_out_of_the_way(tmp_path):
    made = launcher.create(tmp_path, "darwin", run=lambda *a, **k: subprocess.CompletedProcess(a, 0))
    assert made == tmp_path / "Mishmish.app"
    info = plistlib.loads((made / "Contents" / "Info.plist").read_bytes())
    assert info["CFBundleExecutable"] == "Mishmish" and info["LSUIElement"] is True
    script = made / "Contents" / "MacOS" / "Mishmish"
    if sys.platform != "win32":  # Windows has no execute bit
        assert script.stat().st_mode & stat.S_IXUSR
    text = script.read_text(encoding="utf-8")
    assert "dashboard --pick" in text and text.rstrip().endswith("&")  # exits at once, or a second double-click does nothing
    assert ">/dev/null" in text  # the private link never reaches a log
    if sys.platform != "win32":  # a Windows path with backslashes is not a bash path
        assert subprocess.run(["bash", "-n", str(script)]).returncode == 0


def test_mac_app_can_be_rebuilt_but_replaces_nothing_else(tmp_path):
    fake = lambda *a, **k: subprocess.CompletedProcess(a, 0)  # noqa: E731
    made = launcher.create(tmp_path, "darwin", run=fake)
    assert launcher.create(tmp_path, "darwin", run=fake) == made
    other = tmp_path / "other"
    (other / "Mishmish.app" / "Contents").mkdir(parents=True)
    (other / "Mishmish.app" / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.someone.else"}))
    with pytest.raises(launcher.LauncherError, match="isn't a mishmish launcher"):
        launcher.create(other, "darwin", run=fake)
    assert (other / "Mishmish.app" / "Contents" / "Info.plist").exists()


def test_linux_launcher(tmp_path):
    made = launcher.create(tmp_path, "linux")
    text = made.read_text(encoding="utf-8")
    assert made.name == "Mishmish.desktop"
    if sys.platform != "win32":  # Windows has no execute bit
        assert made.stat().st_mode & stat.S_IXUSR
    assert "Terminal=false" in text and "dashboard --pick" in text


def test_windows_shortcut_asks_windows_to_make_it(tmp_path):
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    made = launcher.create(tmp_path, "win32", run=run)
    assert made.name == "Mishmish.lnk" and "CreateShortcut" in calls[0][-1] and "dashboard --pick" in calls[0][-1]


def test_windows_failure_is_explained(tmp_path):
    run = lambda command, **kwargs: subprocess.CompletedProcess(command, 1, "", "denied")  # noqa: E731
    with pytest.raises(launcher.LauncherError, match="denied"):
        launcher.create(tmp_path, "win32", run=run)


def test_no_desktop_folder_is_explained(tmp_path):
    with pytest.raises(launcher.LauncherError, match="no Desktop"):
        launcher.create(tmp_path / "nowhere", "linux")


# ----------------------------------------------------------------------------- creating a project on the page
def test_with_no_project_only_the_first_page_works(app):
    state = get(app, "/api/home")
    assert state["project"] is None and state["recent"] == []
    with pytest.raises(PermissionError, match="project"):
        get(app, "/api/overview")


def test_creating_a_project_opens_it(app, home):
    r = post(app, "/api/home/create", path=str(home / "Mishmish"))
    root = home / "Mishmish" / ".mishmish"
    assert r["project"]["path"] == str(root) and (root / "SOUL.md").is_file()
    assert app.ws.config["provider"] == "codex" and app.ws.config["git"]["mode"] == "travel"
    assert get(app, "/api/overview")["bootstrapping"] is True
    assert get(app, "/api/home")["project"]["path"] == str(root)
    assert "credentials.json" in (root / ".gitignore").read_text(encoding="utf-8")


def test_creating_uses_the_brain_you_chose(app, home):
    post(app, "/api/home/create", path=str(home / "a"), provider="anthropic", model="claude-x", git_mode="local")
    assert app.ws.config["provider"] == "anthropic" and app.ws.config["model"] == "claude-x"
    assert app.ws.config["git"]["mode"] == "local"


def test_a_folder_that_already_has_one_is_opened_not_replaced(app, home):
    (home / "p").mkdir()
    existing = Workspace.create(home / "p" / ".mishmish")
    (existing.root / "MEMORY.md").write_text("precious", encoding="utf-8")
    post(app, "/api/home/create", path=str(home / "p"))
    assert app.ws.root == existing.root and (existing.root / "MEMORY.md").read_text(encoding="utf-8") == "precious"


def test_an_old_minion_project_opens(app, home):
    (home / "old").mkdir()
    old = Workspace.create(home / "old" / ".minion")
    assert post(app, "/api/home/open", path=str(home / "old"))["project"]["path"] == str(old.root)


@pytest.mark.parametrize("where", ["home", "/"])
def test_too_broad_a_folder_is_refused(app, home, where):
    path = str(home) if where == "home" else "/"
    assert get(app, "/api/home/inspect", path=path)["too_broad"] is True
    with pytest.raises(ValueError, match="too broad"):
        post(app, "/api/home/create", path=path)
    assert not (home / ".mishmish").exists()


def test_opening_a_folder_with_nothing_there_says_so(app, home):
    with pytest.raises(ValueError, match="no mishmish"):
        post(app, "/api/home/open", path=str(home))


def test_projects_are_remembered_newest_first_and_vanish_when_deleted(app, home):
    import shutil

    post(app, "/api/home/create", path=str(home / "a"))
    post(app, "/api/home/switch")
    post(app, "/api/home/create", path=str(home / "b"))
    post(app, "/api/home/switch")
    assert [p["folder"] for p in get(app, "/api/home")["recent"]] == [str(home / "b"), str(home / "a")]
    assert projects.last().project_root == home / "b"
    shutil.rmtree(home / "b")
    assert [p["folder"] for p in get(app, "/api/home")["recent"]] == [str(home / "a")]


def test_inspect_says_whether_git_is_involved(app, home):
    subprocess.run(["git", "init", "-q", str(home / "repo")], check=True)
    assert get(app, "/api/home/inspect", path=str(home / "repo"))["in_git"] is True
    assert get(app, "/api/home/inspect", path=str(home / "fresh"))["exists"] is False


def test_the_bots_of_one_project_are_never_run_from_another(app, home, monkeypatch):
    from mishmish.channels.manager import MANAGER

    post(app, "/api/home/create", path=str(home / "a"))
    monkeypatch.setattr(MANAGER, "agent", SimpleNamespace(ws=app.ws))
    monkeypatch.setattr(MANAGER, "is_running", lambda name: name == "telegram")
    assert get(app, "/api/channels")["telegram"]["running"]
    assert post(app, "/api/home/switch") == {"ok": True} and app.ws is None  # they go on while you look elsewhere
    post(app, "/api/home/create", path=str(home / "b"))
    assert not get(app, "/api/channels")["telegram"]["running"]
    with pytest.raises(ValueError, match="bots of a run"):
        post(app, "/api/channels/start", channel="telegram")
    post(app, "/api/channels/stop", channel="telegram")
    assert MANAGER.is_running("telegram")


def test_the_folder_chooser_uses_the_computers_own(monkeypatch):
    seen = []

    def run(command, **kwargs):
        seen.append(command)
        return subprocess.CompletedProcess(command, 0, "/Users/me/Work/\n", "")

    assert projects.choose_folder("darwin", run) == "/Users/me/Work/" and seen[0][0] == "osascript"
    assert projects.choose_folder("win32", run) and seen[1][0] == "powershell"
    cancelled = lambda command, **kwargs: subprocess.CompletedProcess(command, 1, "", "User canceled")  # noqa: E731
    assert projects.choose_folder("darwin", cancelled) is None


def test_making_a_desktop_shortcut_from_the_page(app, home, monkeypatch):
    (home / "Desktop").mkdir()
    post(app, "/api/home/create", path=str(home / "a"))
    monkeypatch.setattr(launcher, "desktop_dir", lambda *a, **k: home / "Desktop")
    assert get(app, "/api/launcher")["exists"] is False
    r = post(app, "/api/launcher")
    assert Path(r["path"]).exists() and r["exists"] is True


# ----------------------------------------------------------------------------- only one, and a way to stop it
@pytest.fixture
def running(app):
    server = serve(app, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    app.url = f"http://127.0.0.1:{server.server_address[1]}/?t=secret"
    yield app, server, server.server_address[1]
    server.shutdown()
    server.server_close()


def raw(port, method, path, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path, headers=headers or {})
    res = conn.getresponse()
    body = res.read().decode()
    conn.close()
    return res.status, body


def test_a_second_double_click_reaches_the_first(running, monkeypatch):
    app, _, port = running
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    assert reopen_running(port) is True
    assert opened == [app.url]


def test_reopening_gives_nothing_away(running, monkeypatch):
    _, _, port = running
    monkeypatch.setattr("webbrowser.open", lambda url: None)
    status, body = raw(port, "POST", "/reopen", {"X-Mishmish-Reopen": "1"})
    assert status == 200 and "secret" not in body and json.loads(body) == {"mishmish": True}


def test_other_web_pages_cant_trigger_it(running, monkeypatch):
    """Without the custom header a browser would send this from any site. With it, a browser asks first, and we say nothing."""
    _, _, port = running
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    assert raw(port, "POST", "/reopen")[0] == 403
    assert raw(port, "POST", "/reopen", {"X-Mishmish-Reopen": "1", "Host": "evil.example"})[0] == 403
    assert opened == []


def test_nothing_listening_means_start_one():
    assert reopen_running(9) is False


def test_quit_needs_the_token_and_stops_the_server(home):
    app = DashboardApp(None, token="secret")
    server = serve(app, "127.0.0.1", 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    assert raw(port, "POST", "/api/quit")[0] == 401
    assert raw(port, "POST", "/api/quit", {"X-Mishmish-Token": "secret"})[0] == 200
    thread.join(5)
    assert not thread.is_alive()
    server.server_close()


# ----------------------------------------------------------------------------- the commands
def test_the_dashboard_starts_without_a_project(home, tmp_path, monkeypatch):
    monkeypatch.chdir(home)
    started = {}
    monkeypatch.setattr("mishmish.dashboard.run_dashboard", lambda ws, **kw: started.update(ws=ws, **kw) or 0)
    assert cmd_dashboard(build_parser().parse_args(["dashboard", "--no-open"])) == 0
    assert started["ws"] is None


def test_pick_opens_the_last_project(home, monkeypatch):
    ws = Workspace.create(home / "p" / ".mishmish")
    projects.remember(ws)
    monkeypatch.chdir(home)
    started = {}
    monkeypatch.setattr("mishmish.dashboard.run_dashboard", lambda ws, **kw: started.update(ws=ws, **kw) or 0)
    assert cmd_dashboard(build_parser().parse_args(["dashboard", "--pick"])) == 0
    assert started["ws"].root == ws.root and started["pick"] is True


def test_a_wrong_home_folder_is_still_an_error(home, monkeypatch, tmp_path):
    from mishmish.workspace import WorkspaceError

    monkeypatch.setattr("mishmish.dashboard.run_dashboard", lambda ws, **kw: 0)
    with pytest.raises(WorkspaceError):
        cmd_dashboard(build_parser().parse_args(["--home", str(tmp_path / "nothing"), "dashboard"]))


def test_a_project_with_no_brain_says_so_first(app, home, monkeypatch):
    monkeypatch.setattr(projects, "best_brain", lambda: "anthropic")
    post(app, "/api/home/create", path=str(home / "a"))
    first = get(app, "/api/overview")["attention"][0]
    assert first["tab"] == "brains" and "no brain" in first["text"]
