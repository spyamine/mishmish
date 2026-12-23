"""Two projects on one computer: each is itself, wherever its folder is, and nothing of one counts in the other."""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time

import pytest
from conftest import link

from mishmish import aliases, execution, homestore, missions, notices, owner, policy, projects, registry, runtime, safety, tasks, tools, watches
from mishmish.work_service import WorkRefused, WorkRequest, WorkService, WrongProject
from mishmish.workspace import Workspace


def make(folder):
    ws = Workspace.create(folder / ".mishmish")
    projects.remember(ws)
    return ws


@pytest.fixture
def a(tmp_path, ws):  # `ws` clears the environment
    return make(tmp_path / "a")


@pytest.fixture
def b(tmp_path, ws):
    return make(tmp_path / "b")


def git(folder, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args], cwd=folder, check=True, capture_output=True)


def committed(ws):
    git(ws.project_root, "init", "-q")
    (ws.project_root / "code.txt").write_text("one\n", encoding="utf-8")
    git(ws.project_root, "add", "code.txt")
    git(ws.project_root, "commit", "-qm", "first")


def ask(ws, operation="list", **fields):
    return WorkRequest(operation, ws.root, "cli", "cli", True, **fields)


def waiting(ws, seconds=600):
    """A task whose attempt is alive and waits for one answer."""
    store = tasks.Tasks(ws)
    task, _ = store.create("change it", strategy=execution.REVIEW)
    number, _, _ = store.claim(task, "codex", "default", None, "strict")
    with store._db() as db:
        db.execute("""INSERT INTO work_approvals (id, project, task, attempt, action, scope, summary, expires, state)
                      VALUES ('a1b2c3d4e5', ?, ?, ?, 'x', '{}', 'write one file', ?, 'pending')""",
                   (registry.identity(ws), task, number, time.time() + seconds))
        store._transition(db, task, number, "waiting for approval", "Approval requested.")
    return task, number


def approval(ws):
    with tasks.Tasks(ws)._db() as db:
        return db.execute("SELECT state FROM work_approvals").fetchone()[0]


def answer(ws, request):
    return WorkService(ws).control(request)


# ----------------------------------------------------------------------------- who is who
def test_a_project_keeps_one_identity_and_two_projects_differ(a, b):
    assert registry.identity(a) == registry.identity(Workspace(a.root)) != registry.identity(b)
    assert WorkRequest("list", a.root, "cli", "cli", True).project_id == registry.identity(a)
    assert policy.grant(a, "bash", {"command": "ls"}, 1).project == registry.identity(a)


def test_an_identity_in_shared_files_is_ignored(a, b):
    shared = json.loads((b.root / "config.json").read_text(encoding="utf-8"))
    shared.update(project=registry.identity(a), owner={"project": registry.identity(a), "accounts": {"telegram": {"7": "you"}}})
    (b.root / "config.json").write_text(json.dumps(shared), encoding="utf-8")
    assert registry.identity(b) not in ("", registry.identity(a))
    assert not owner.is_you(Workspace(b.root), "telegram", 7)


def test_a_mark_copied_into_another_project_gives_it_nothing(a, b):
    known = registry.identity(a)
    shutil.copy2(a.root / registry.MARK, b.root / registry.MARK)
    assert registry.identity(b) == "" and registry.identity(a) == known


def test_another_projects_mark_written_into_ones_own_is_not_believed(a, b):
    known, own = registry.identity(a), registry.identity(b)
    mark = b.root / registry.MARK
    before = mark.read_text(encoding="utf-8")
    mark.write_text((a.root / registry.MARK).read_text(encoding="utf-8"), encoding="utf-8")  # the same file, in the same folder
    assert registry.identity(b) == "" and registry.identity(a) == known
    if sys.platform != "linux" or registry._born_on_linux(mark):
        mark.write_text(before, encoding="utf-8")
        assert registry.identity(b) == own


def test_a_git_clone_is_a_project_of_its_own(a, tmp_path):
    committed(a)
    git(a.project_root, "add", "-f", ".mishmish/config.json")
    git(a.project_root, "commit", "-qm", "travel")
    git(tmp_path, "clone", "-q", str(a.project_root), "clone")
    assert registry.identity(Workspace(tmp_path / "clone" / ".mishmish")) not in ("", registry.identity(a))


def _copy(a, tmp_path):
    shutil.copytree(a.project_root, tmp_path / "copy", symlinks=True)
    return Workspace(tmp_path / "copy" / ".mishmish")


def _restored(a, tmp_path):
    shutil.copytree(a.project_root, tmp_path / "backup", symlinks=True)
    shutil.rmtree(a.project_root)
    shutil.copytree(tmp_path / "backup", a.project_root, symlinks=True)
    return Workspace(a.root)


def _new_there(a, tmp_path):
    shutil.rmtree(a.project_root)
    return make(a.project_root)


@pytest.mark.parametrize("other", [_copy, _restored, _new_there, lambda a, tmp_path: make(tmp_path / "b")],
                         ids=["copy", "restored over its old path", "new project there", "another project"])
def test_nothing_made_for_a_counts_elsewhere(a, tmp_path, other):
    link(a)
    assert owner.is_you(a, "telegram", 7)
    task, number = waiting(a)
    known = registry.identity(a)
    yes = ask(a, "approve", task_id=task, attempt=number, approval_id="a1b2c3d4e5", goal="yes", delivery="delivery-1")
    grant = policy.grant(a, "bash", {"command": "ls"}, time.time() + 60)
    there = other(a, tmp_path)
    assert registry.identity(there) != known
    with pytest.raises(WrongProject):
        answer(there, yes)
    fresh = ask(there, "approve", task_id=task, attempt=number, approval_id="a1b2c3d4e5", goal="yes", delivery="delivery-2")
    with pytest.raises((WorkRefused, tasks.TaskError)):
        answer(there, fresh)
    if tasks.Tasks(there).path.is_file():
        assert approval(there) == "pending"
    assert policy.grant(there, "bash", {"command": "ls"}, grant.expires_at) != grant
    assert not owner.is_you(Workspace(there.root), "telegram", 7)
    assert all(account["state"] != owner.YOU for account in owner.accounts(Workspace(there.root)))


def test_what_was_always_allowed_does_not_come_with_a_copy(a, tmp_path):
    a.save_config({"safety": {"rules": [{"tool": "bash", "command": "make"}]}})
    copy = _copy(a, tmp_path)
    assert safety.rules(a) and not safety.rules(copy)
    registry.settle(copy, registry.SEPARATE)
    assert safety.rules(a) and not safety.rules(Workspace(copy.root))


def test_an_unsettled_copy_runs_nothing_by_itself(a, tmp_path):
    a.save_config({"heartbeat": {"enabled": True}})
    registry.identity(a)
    link(a)
    a.save_config({"telegram": {"enabled": True}})
    a.save_credentials(telegram_bot_token="t")
    with tasks.Tasks(a)._db() as db:
        assert notices.enqueue(db, a, "k", "hello") == 1
    copy = _copy(a, tmp_path)
    assert not runtime.Runtime(copy).hold(copy, watches.CHECKS)
    assert notices.flush(copy) == ()
    with tasks.Tasks(copy)._db() as db:
        assert notices.status(db, "k")[0]["state"] == "waiting"
    registry.settle(copy, registry.SEPARATE)
    with tasks.Tasks(copy)._db() as db:
        assert notices.status(db, "k")[0]["state"] == "dropped"


def test_a_tracked_worker_of_a_cannot_act_in_b(a, b):
    context = execution.ExecutionContext(registry.identity(a), "local", "", "terminal", "owner", "terminal", "0" * 12, "1",
                                         "worktree", str(a.project_root), "careful")
    assert "doesn't belong" in context.refusal(b, "read_file", "terminal")
    with pytest.raises(execution.ExecutionError):  # a path isn't an identity
        execution.ExecutionContext(str(a.root), "local", "", "terminal", "owner", "terminal", "0" * 12, "1", "worktree",
                                   str(a.project_root), "careful")


# ----------------------------------------------------------------------------- after a move
def _moved(a, tmp_path):
    os.rename(a.project_root, tmp_path / "elsewhere")
    return Workspace(tmp_path / "elsewhere" / ".mishmish")


PLAN = {"objective": "Tidy", "criteria": ["It is tidy"], "actions": ["read"], "budget": {"attempts": 2, "minutes": 10},
        "tasks": [{"id": "look", "goal": "Look", "strategy": "review", "program": "codex"}]}


def test_a_moved_project_waits_for_your_word_and_then_goes_on(a, tmp_path, monkeypatch):
    monkeypatch.setattr(missions.delegate, "helper_spec", lambda *args: None)
    link(a)
    committed(a)
    store = tasks.Tasks(a)
    kept, _ = store.create("keep it")
    store.prepare(store.get(kept)[0])
    plans = missions.Missions(a)
    mission = plans.define(ask(a), PLAN)
    plans.approve(ask(a), mission, plans.preview(ask(a), mission)["token"])
    check = watches.Watches(a).define(ask(a), {"title": "Readme", "check": {"kind": "file", "path": "code.txt", "hours": 5}, "schedule": {"every": 60}})
    with store._db() as db:
        db.execute("UPDATE watches SET state = 'on' WHERE id = ?", (check,))
    known, before = registry.identity(a), str(a.root)
    homestore.update(lambda d: d.setdefault("aliases", {}).__setitem__("zqa", {"path": "", "project": before}))

    moved = _moved(a, tmp_path)
    assert registry.identity(moved) == "" and registry.question(moved)["can_move"]["id"] == known
    with pytest.raises(WorkRefused, match="moved, copied or restored"):
        WorkService(moved).accept(ask(moved, "start", goal="x", program="codex"))
    assert WorkService(moved).view(ask(moved)).tasks  # looking is fine

    registry.settle(moved, registry.MOVED)
    assert registry.identity(moved) == known and owner.is_you(Workspace(moved.root), "telegram", 7)
    assert WorkService(moved).view(ask(moved, "status", task_id=kept)).task["id"] == kept
    store = tasks.Tasks(moved)
    assert store.prepare(store.get(kept)[0], create=False).is_dir()  # Git found its separate copy again
    assert not missions.Missions(moved).get(mission)["approved"]
    assert watches.Watches(moved).get(check)["state"] == "draft"
    assert aliases.project_of("zqa") == str(moved.root)


def test_an_approval_from_before_the_move_is_asked_again(a, tmp_path):
    task, number = waiting(a)
    yes = ask(a, "approve", task_id=task, attempt=number, approval_id="a1b2c3d4e5", goal="yes")
    moved = _moved(a, tmp_path)
    registry.settle(moved, registry.MOVED)
    assert "over" in answer(moved, yes).reply and approval(moved) != "approved"
    tasks.Tasks(moved).check_resumable(task)  # and the task itself can go on


def test_a_copy_cannot_take_the_identity_while_the_original_is_there(a, tmp_path):
    copy = _copy(a, tmp_path)
    with pytest.raises(registry.RegistryError, match="still has that project"):
        registry.settle(copy, registry.MOVED)
    link(a)
    registry.settle(copy, registry.SEPARATE)
    assert registry.identity(copy) not in ("", registry.identity(a))
    assert owner.is_you(a, "telegram", 7) and not owner.is_you(Workspace(copy.root), "telegram", 7)


def test_a_brain_cannot_say_which_project_it_is(a, tmp_path, monkeypatch):
    copy = _copy(a, tmp_path)
    monkeypatch.setenv("MISHMISH_TURN", "1")
    with pytest.raises(PermissionError):
        registry.settle(copy, registry.SEPARATE)


# ----------------------------------------------------------------------------- the list
def rows():
    return {row["folder"]: row for row in projects.listing()}


def test_the_list_tells_every_kind_of_folder_apart(a, b, tmp_path):
    waiting(a)
    copy = _copy(a, tmp_path)
    projects.remember(copy)
    os.symlink(a.project_root, tmp_path / "other-name")
    projects.remember(Workspace(tmp_path / "other-name" / ".mishmish"))
    os.rename(b.project_root, tmp_path / "gone")
    found = rows()
    assert len(found) == 3
    here, clone, gone = found[str(a.project_root)], found[str(copy.project_root)], found[str(b.project_root)]
    assert (here["state"], here["stale"], here["work"]["running"], here["work"]["waiting"]) == ("ok", False, 1, 1)
    assert (clone["state"], clone["id"], clone["stale"]) == ("unsettled", "", True) and clone["work"] is None
    assert (gone["state"], gone["stale"]) == ("missing", True) and gone["seen"] and gone["name"] == b.name
    make(b.project_root)
    assert sorted(row["state"] for row in projects.listing() if row["folder"] == str(b.project_root)) == ["ok", "replaced"]


def test_listing_starts_nothing_and_writes_nothing(a, b, tmp_path, monkeypatch):
    old = tmp_path / "old" / ".mishmish"
    Workspace.create(old)
    homestore.update(lambda d: d["projects"].append(str(old)))  # known from before projects had an identity
    waiting(a)
    with sqlite3.connect(tasks.Tasks(a).path) as db:
        db.execute("PRAGMA user_version = 12")  # an older store is read as it is, or not at all: never upgraded by looking

    def files():
        return {p: p.stat().st_mtime_ns for root in (tmp_path, homestore.home()) for p in root.rglob("*") if p.is_file()}

    def never(*args, **kwargs):
        raise AssertionError("listing started something")

    before = files()
    monkeypatch.setattr(subprocess, "Popen", never)
    monkeypatch.setattr("urllib.request.urlopen", never)
    monkeypatch.setattr("http.client.HTTPConnection.connect", never)
    found = rows()
    assert files() == before
    assert found[str(old.parent)]["state"] == "new" and found[str(a.project_root)]["work"] is None
    assert found[str(a.project_root)]["stale"] and found[str(a.project_root)]["problem"]


def test_the_list_says_nothing_private(a, monkeypatch):
    task, _ = waiting(a)
    with tasks.Tasks(a)._db() as db:
        db.execute("UPDATE tasks SET goal = 'MARKER-GOAL', reason = 'MARKER-REASON'")
        db.execute("UPDATE work_approvals SET summary = 'MARKER-SUMMARY'")
    (a.root / "USER.md").write_text("MARKER-USER", encoding="utf-8")
    assert "MARKER" not in json.dumps(projects.listing()) and task not in json.dumps(projects.listing())


def test_one_unreadable_project_does_not_hide_the_others(a, b):
    (a.root / "config.json").write_text("{", encoding="utf-8")
    found = rows()
    assert found[str(a.project_root)]["state"] == "unreadable" and found[str(b.project_root)]["state"] == "ok"


def test_an_unreadable_list_is_never_written_over(a):
    book = homestore.home() / "projects.json"
    book.write_text("{", encoding="utf-8")
    assert registry.identity(a) == ""
    with pytest.raises(WorkRefused, match="list of projects"):
        WorkService(a).accept(ask(a, "start", goal="x", program="codex"))
    assert book.read_text(encoding="utf-8") == "{"


def test_a_private_folder_that_is_a_link_gets_no_mark(a, tmp_path):
    ws = Workspace.create(tmp_path / "linked" / ".mishmish")
    (tmp_path / "target").mkdir()
    (ws.root / "private").symlink_to(tmp_path / "target")
    assert registry.identity(ws) == "" and not list((tmp_path / "target").iterdir())


def test_two_processes_agree_on_a_new_identity(tmp_path, ws):
    from concurrent.futures import ThreadPoolExecutor

    fresh = Workspace.create(tmp_path / "fresh" / ".mishmish")
    with ThreadPoolExecutor(8) as pool:
        assert len(set(pool.map(lambda _: registry.identity(Workspace(fresh.root)), range(16)))) == 1
    assert len(registry.entries()) == 1


def test_a_copy_made_of_links_is_still_a_copy(a, tmp_path):
    known = registry.identity(a)
    shutil.copytree(a.project_root, tmp_path / "links", copy_function=os.link)
    assert registry.identity(Workspace(tmp_path / "links" / ".mishmish")) == "" and registry.identity(a) == known
    other = Workspace.create(tmp_path / "other" / ".mishmish")
    (other.root / "private").symlink_to(a.root / "private")
    assert registry.identity(other) == "" and registry.identity(a) == known
    shutil.rmtree(a.project_root)
    os.rename(tmp_path / "links", a.project_root)  # and also when it takes the place of the original
    assert registry.identity(Workspace(a.root)) == ""


def test_a_move_takes_nothing_from_a_new_project_at_the_old_place(a, tmp_path):
    from mishmish.knowledge_catalog import turns_of

    registry.identity(a)
    moved = _moved(a, tmp_path)
    new = make(a.project_root)
    turns_of(new.root).mkdir(parents=True)
    (turns_of(new.root) / "1-x").write_text("of the new one", encoding="utf-8")
    homestore.update(lambda d: d.setdefault("aliases", {}).__setitem__("zqnew", {"path": "", "project": str(new.root)}))
    registry.settle(moved, registry.MOVED)
    assert (turns_of(new.root) / "1-x").is_file() and not turns_of(moved.root).exists()
    assert aliases.project_of("zqnew") == str(new.root)
