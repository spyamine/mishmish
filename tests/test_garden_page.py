"""The Garden: every project on one page, and switching between them while they work."""

import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_dashboard import call
from test_dashboard_parity import PAGE

from mishmish import garden_view, homestore, projects, registry, safety, tasks
from mishmish.cli import main
from mishmish.dashboard import CLI_COVERAGE, Conflict, DashboardApp, serve
from mishmish.workspace import Workspace


class Slow:
    """An agent whose turn lasts until it is released, and can ask something first."""

    def __init__(self, ws, asks=False):
        self.ws, self.asks, self.release, self.started, self.steps, self.answers = ws, asks, threading.Event(), threading.Event(), [], []

    def is_running(self, session):
        return self.started.is_set() and not self.release.is_set()

    def steer(self, session, text):
        return False

    def run(self, text, *, session_id, channel, on_event, approver):
        self.started.set()
        if self.asks:
            self.answers.append(approver(safety.build_request(self.ws, "bash", {"command": "echo MARKER-A"}, "shell command")))
        assert self.release.wait(10)
        on_event(SimpleNamespace(kind="text", data={"text": f"late words of {self.ws.project_root.name}", "final": False}))
        return f"done in {self.ws.project_root.name}"


@pytest.fixture
def two(tmp_path, ws):
    made = [Workspace.create(tmp_path / name / ".mishmish") for name in ("a", "b")]
    for each in made:
        projects.remember(each)
    return made


@pytest.fixture
def app(two):
    app = DashboardApp(None, token="secret")
    app.open_project(lambda: two[0])
    return app


def post(app, address, **body):
    return app.route("POST", address, {}, body)


def until(check):
    end = time.time() + 10
    while not check():
        assert time.time() < end
        time.sleep(0.01)


# ----------------------------------------------------------------------------- switching
def test_a_job_goes_on_in_its_own_project_while_you_look_at_another(app, two):
    a, b = two
    app._agent = slow = Slow(a, asks=True)
    job = post(app, "/api/chat", text="work")["job"]
    until(lambda: app.approvals.pending())
    question = app.approvals.pending()[0]["id"]
    in_a = registry.identity(a)

    post(app, "/api/home/open", path=str(b.project_root))
    assert app.ws.root == b.root and app.live()["job"] is None and app.live()["approvals"] == []
    assert post(app, f"/api/approvals/{question}", answer="allow") == {"ok": False}  # asked in A, so not answered in B
    with pytest.raises(KeyError):
        app.route("GET", f"/api/chat/{job}", {}, {})

    with app.at(in_a):  # a tab that still shows A
        assert app.ws.root == a.root and app.live()["job"] == job
        assert post(app, f"/api/approvals/{question}", answer="allow") == {"ok": True}
    slow.release.set()
    with app.at(in_a):
        until(lambda: app.job(job)["done"])
        found = app.job(job)
    assert found["reply"] == "done in a" and found["events"][-1]["data"]["text"] == "late words of a"
    assert app.jobs == {} and slow.answers == ["allow"]
    app.open_project(lambda: Workspace(a.root))  # coming back finds it as it was
    assert app.job(job)["reply"] == "done in a"


def test_each_page_keeps_to_the_project_it_shows(app, two):
    server = serve(app, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    try:
        port = server.server_address[1]
        a, b = map(registry.identity, two)
        call(port, "POST", "/api/home/open", {"path": str(two[1].project_root)})
        assert call(port, "GET", "/api/live", headers={"X-Mishmish-Project": a})[1]["project_id"] == a
        assert call(port, "GET", "/api/live")[1]["project_id"] == b
        assert call(port, "POST", "/api/config", {"key": "heartbeat.every_minutes", "value": 77}, headers={"X-Mishmish-Project": a})[0] == 200
        assert [Workspace(each.root).config["heartbeat"]["every_minutes"] for each in two] == [77, 30]
        assert call(port, "GET", "/api/live", headers={"X-Mishmish-Project": "f" * 32})[0] == 409
        for path in ("/api/garden/settle", "/api/home/switch-x"):
            assert call(port, "POST", path, {"choice": "separate", "key": b, "path": ""}, headers={"X-Mishmish-Project": "f" * 32})[0] == 409
        assert call(port, "GET", "/api/home", headers={"X-Mishmish-Project": "f" * 32})[1]["project"]["id"] == b  # a fresh start
    finally:
        server.shutdown()
        server.server_close()


def test_a_page_whose_folder_now_holds_another_project_is_out_of_date(app, two):
    import shutil

    known = registry.identity(two[0])
    shutil.rmtree(two[0].project_root)
    Workspace.create(two[0].root)
    with pytest.raises(Conflict), app.at(known):
        app.route("GET", "/api/overview", {}, {})


# ----------------------------------------------------------------------------- what it shows
def view(app=None):
    return app.route("GET", "/api/garden", {}, {}) if app else garden_view.overview()


def test_attention_comes_first_then_active_then_quiet(two, tmp_path):
    from test_project_isolation import waiting

    a, b = two
    quiet = Workspace.create(tmp_path / "q" / ".mishmish")
    projects.remember(quiet)
    store = tasks.Tasks(b)
    task, _ = store.create("x", strategy="review")
    store.claim(task, "codex", "default", None, "strict")
    waiting(a)
    found = [(Path(row["folder"]).name, row["group"]) for row in view()["projects"]]
    assert found == [("a", "attention"), ("b", "active"), ("q", "quiet")]
    assert "waits for your approval" in " ".join(view()["projects"][0]["lines"])


def test_a_conversation_in_the_dashboard_counts_as_active(app, two):
    app._agent = slow = Slow(two[0])
    post(app, "/api/chat", text="work")
    app.open_project(lambda: two[1])
    row = next(row for row in view(app)["projects"] if row["id"] == registry.identity(two[0]))
    assert row["group"] == "active" and row["open"] and not row["here"]
    slow.release.set()


def test_the_overview_has_nothing_private_and_a_missing_folder_says_so(app, two, tmp_path):
    import os

    app._agent = slow = Slow(two[0], asks=True)
    post(app, "/api/chat", text="MARKER-GOAL")
    until(lambda: app.approvals.pending())
    os.rename(two[1].project_root, tmp_path / "gone")
    found = view(app)
    assert "MARKER" not in json.dumps(found)
    gone = next(row for row in found["projects"] if row["state"] == "missing")
    assert gone["stale"] and gone["group"] == "attention"
    app.approvals.answer(app.approvals.pending()[0]["id"], "deny")
    slow.release.set()


def test_a_hidden_project_is_only_counted(two):
    registry.hide(registry.identity(two[0]))
    assert [row["folder"] for row in view()["projects"]] == [str(two[1].project_root)] and view()["hidden"] == 1
    projects.remember(two[0])  # opening it brings it back
    assert view()["hidden"] == 0


# ----------------------------------------------------------------------------- the command and the page
def test_the_command_lists_settles_and_hides(two, tmp_path, capsys, monkeypatch):
    import shutil

    monkeypatch.chdir(tmp_path)
    assert main(["garden"]) == 0
    shown = capsys.readouterr().out
    assert str(two[0].project_root) in shown and "Quiet" in shown
    shutil.copytree(two[0].project_root, tmp_path / "copy")
    copy = tmp_path / "copy" / ".mishmish"
    assert main(["--home", str(copy), "garden", "moved"]) == 1 and "still has that project" in capsys.readouterr().out
    assert main(["--home", str(copy), "garden", "separate"]) == 0
    assert registry.identity(Workspace(copy)) not in ("", registry.identity(two[0]))
    assert main(["garden", "hide", registry.identity(two[0])[:8]]) == 0 and view()["hidden"] == 1
    assert main(["garden", "show", registry.identity(two[0])[:8]]) == 0 and view()["hidden"] == 0


def test_a_brain_cannot_list_your_projects(two, capsys, monkeypatch):
    monkeypatch.setenv("MISHMISH_TURN", "1")
    assert main(["garden"]) == 1
    assert str(two[0].project_root) not in capsys.readouterr().out


def test_the_page_settles_a_copy_and_lists_it(app, two, tmp_path):
    import shutil

    shutil.copytree(two[0].project_root, tmp_path / "copy")
    post(app, "/api/home/open", path=str(tmp_path / "copy"))
    assert view(app)["question"]["can_move"] is None
    key = view(app)["key"]
    with pytest.raises(ValueError):
        post(app, "/api/garden/settle", choice="moved", key=key)
    for wrong in ({}, {"key": registry.identity(two[0])}):  # a page that asked about another folder
        with pytest.raises(Conflict):
            post(app, "/api/garden/settle", choice="separate", **wrong)
    assert "of its own" in post(app, "/api/garden/settle", choice="separate", key=key)["message"]
    assert view(app)["question"] is None and app.live()["project_id"] == registry.identity(app.ws)


def test_an_unreadable_list_is_said_and_not_hidden(app):
    (homestore.home() / "projects.json").write_text("{", encoding="utf-8")
    assert view(app)["projects"] == [] and "can't be read" in view(app)["error"]


def test_the_groups_reach_every_page_and_old_names_still_work():
    import re

    groups = dict(re.findall(r'"?(\w+)"?: \[([^\]]*)\]', PAGE[PAGE.index("const GROUPS"):PAGE.index("};", PAGE.index("const GROUPS"))]))
    assert list(groups) == ["garden", "chat", "work", "knowledge", "settings"]
    tabs = set(re.findall(r'"(\w+)"', " ".join(groups.values())))
    sections = set(re.findall(r'<section id="(\w+)"', PAGE)) - {"welcome"}
    assert tabs >= sections >= {"garden", "chat", "work", "sessions", "memory", "brains", "channels", "skills", "knowledge", "experience", "settings", "help"}
    assert CLI_COVERAGE["garden"]["route"] == "/api/garden"


def test_a_bot_does_not_start_in_a_copy(two, tmp_path, capsys):
    import shutil

    shutil.copytree(two[0].project_root, tmp_path / "copy")
    for channel in ("telegram", "discord"):
        assert main(["--home", str(tmp_path / "copy" / ".mishmish"), channel]) == 1
        assert "garden separate" in capsys.readouterr().out
