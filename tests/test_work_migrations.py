"""The task store's versions, and the context each attempt works in. Fake workers and temporary projects only."""

import dataclasses
import json
import sqlite3
import threading
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import link
from mishmish import execution, policy, registry, safety, tasks, tools, work_schema, work_view
from mishmish.agent import Agent
from mishmish.mcp_server import MCPServer
from mishmish.tools import ToolBox
from mishmish.work_service import WorkRefused, WorkRequest, WorkService

from test_delegation import Helper, _committed_project, world  # noqa: F401  (world is a fixture)

OLD = """
    CREATE TABLE tasks (id TEXT PRIMARY KEY, goal TEXT, base TEXT, request TEXT UNIQUE);
    CREATE TABLE runs (
        number INTEGER PRIMARY KEY, task TEXT, program TEXT, account TEXT, model TEXT, mode TEXT,
        state TEXT, owner INTEGER, child INTEGER, thread TEXT, report TEXT, request TEXT UNIQUE
    );
    CREATE INDEX runs_by_task ON runs (task, number);
"""
DONE, FAILED, WAITING = "a" * 12, "b" * 12, "c" * 12


def old_store(ws, filled=True):
    store = tasks.Tasks(ws)
    store.root.mkdir()
    with closing(sqlite3.connect(store.path)) as db, db:
        db.executescript(OLD)
        if filled:
            db.executemany("INSERT INTO tasks VALUES (?, ?, ?, ?)",
                           [(DONE, "done", "1" * 40, "terminal:1"), (FAILED, "failed", "2" * 40, None), (WAITING, "waiting", "3" * 40, None)])
            db.executemany("INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                (4, DONE, "codex", "default", "m", "careful", "completed", 999999999, None, "thread-1", "All good.", "terminal:1"),
                (7, FAILED, "claude_code", "work", None, "strict", "interrupted", 999999999, None, None, "It broke.", None)])
    return store


def raw(path, query):
    with closing(sqlite3.connect(path)) as db:
        return db.execute(query).fetchall()


def test_a_fresh_store_gets_the_current_version_and_no_backup(ws):
    _committed_project(ws)
    store = tasks.Tasks(ws)
    task_id, _ = store.create("x", kind="tests", origin="telegram", session="telegram-7", requirements=[{"run": "pytest"}])
    task = store.get(task_id)[0]
    assert raw(store.path, "PRAGMA user_version") == [(work_schema.SCHEMA,)]
    assert (task["kind"], task["strategy"], task["owner"], task["origin"], task["session"]) == (
        "tests", "worktree", "local", "telegram", "telegram-7")
    assert json.loads(task["requirements"]) == [{"run": "pytest"}] and task["created_at"]
    assert not list(store.root.glob("*.bak*"))


def test_old_tasks_keep_their_ids_reports_and_worktrees(ws):
    store = old_store(ws)
    before = raw(store.path, "SELECT * FROM runs"), raw(store.path, "SELECT * FROM tasks")
    assert [(t["id"], t["state"]) for t in store.summaries()] == [(WAITING, "queued"), (FAILED, "interrupted"), (DONE, "completed")]
    shown = work_view.details(store, DONE)
    assert (shown["report"], shown["run"], shown["strategy"], shown["created_at"]) == ("All good.", 4, "worktree", None)
    assert shown["worktree"] == str(store.root / DONE)
    backup = store.root / "tasks.sqlite3.v0.bak"
    assert (raw(backup, "SELECT * FROM runs"), raw(backup, "SELECT * FROM tasks")) == before
    assert raw(backup, "PRAGMA user_version") == [(0,)]
    with pytest.raises(tasks.TaskError, match="complete"):
        store.claim(DONE, "codex", "default", None, "careful")
    assert store.claim(FAILED, "codex", "default", None, "careful")[2] == "strict"  # still no more than before


def test_opening_an_upgraded_store_changes_nothing(ws):
    store = old_store(ws)
    store.summaries()
    backup = store.root / "tasks.sqlite3.v0.bak"
    before = store.path.read_bytes(), backup.read_bytes(), backup.stat().st_mtime_ns
    tasks.Tasks(ws).summaries()
    assert (store.path.read_bytes(), backup.read_bytes(), backup.stat().st_mtime_ns) == before


def test_a_failure_halfway_leaves_the_old_store_whole(ws, monkeypatch):
    store = old_store(ws)
    before = raw(store.path, "SELECT sql FROM sqlite_master ORDER BY name")
    good = work_schema.ADDED
    monkeypatch.setattr(work_schema, "ADDED", {**good, "runs": (*good["runs"], ("broken", "TEXT NOT NULL"))})  # SQLite refuses this one, last
    with pytest.raises(tasks.TaskError, match="Nothing was changed"):
        store.summaries()
    assert raw(store.path, "SELECT sql FROM sqlite_master ORDER BY name") == before and raw(store.path, "PRAGMA user_version") == [(0,)]
    monkeypatch.setattr(work_schema, "ADDED", good)
    assert len(store.summaries()) == 3


def test_a_newer_store_is_refused_untouched(ws):
    store = old_store(ws)
    with closing(sqlite3.connect(store.path)) as db:
        db.execute("PRAGMA user_version = 99")
    before = store.path.read_bytes()
    for ask in (store.summaries, lambda: store.get(DONE), lambda: store.claim(FAILED, "codex", "default", None, "careful")):
        with pytest.raises(tasks.TaskError, match="newer Mishmish"):
            ask()
    assert store.path.read_bytes() == before


@pytest.mark.parametrize("filled", (True, False))
def test_many_openings_at_once_make_one_good_store(ws, filled):
    store = old_store(ws, filled)
    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(lambda _: len(tasks.Tasks(ws).summaries()), range(16)))
    assert set(found) == {3 if filled else 0}
    assert raw(store.path, "PRAGMA user_version") == [(work_schema.SCHEMA,)]
    assert raw(store.root / "tasks.sqlite3.v0.bak", "PRAGMA user_version") == [(0,)]  # never a copy of the upgraded one


# ----------------------------------------------------------------------------- strategies
def test_a_review_reads_a_folder_without_git(world, ws):
    agent, _, _, _ = world
    worker = Helper(default="Two problems.")
    agent.helper_factory = lambda *_: worker
    reply = agent.delegate_command("review", "codex look for problems", private=True)
    [task] = tasks.Tasks(ws).summaries()
    assert "completed" in reply and "Two problems." in reply and "Worktree" not in reply and "Base" not in reply
    assert (worker.cwd, worker.task_mode, worker.task_safety) == (ws.project_root.resolve(), True, "strict")
    assert not tasks.Tasks(ws).worktree(task["id"]).exists()
    with pytest.raises(tasks.TaskError, match="Git project"):
        tasks.Tasks(ws).create("change it")


def test_a_group_cannot_start_a_review(ws):
    ran = []
    with pytest.raises(WorkRefused):
        WorkService(ws).handle(WorkRequest("review", ws.root, "telegram", "g", False, program="codex", goal="x", person="7"),
                               lock=threading.Lock(), tracked=ran.append, once=ran.append)
    assert not ran


@pytest.mark.parametrize("change", ("strategy = 'elsewhere'", "base = NULL"))
def test_work_that_cannot_be_done_its_own_way_is_not_done_another(world, ws, change):
    agent, _, _, _ = world
    _committed_project(ws)
    store = tasks.Tasks(ws)
    task_id, _ = store.create("x")
    with store._db() as db:
        db.execute(f"UPDATE tasks SET {change}")
    agent.helper_factory = lambda *_: pytest.fail("no worker may start")
    reply = agent.delegate_command("resume", f"{task_id} codex", private=True)
    assert "can't work the way" in reply or "no verified commit" in reply
    assert not store.worktree(task_id).exists()


# ----------------------------------------------------------------------------- one context per attempt
def running(ws, strategy="worktree", ceiling="careful", **more):
    store = tasks.Tasks(ws)
    task_id, _ = store.create("x", strategy=strategy)
    number, _, _ = store.claim(task_id, "codex", "default", None, ceiling)
    return execution.ExecutionContext(**{
        "project": registry.identity(ws), "owner": "local", "person": "", "conversation": "terminal", "access": "owner",
        "channel": "terminal", "task": task_id, "attempt": str(number), "strategy": strategy,
        "folder": str(ws.project_root.resolve()), "ceiling": ceiling, **more})


def test_two_tasks_at_once_never_share_a_context(world, ws):
    _committed_project(ws)
    link(ws)
    meet = threading.Barrier(2, timeout=20)
    seen, events = {}, {"terminal": [], "telegram": []}

    class Both(Helper):
        def run_turn(self, prompt, state, channel, emit):
            meet.wait()
            emit("tool_call", {"name": "bash", "args": {}})
            launched = json.loads(self.extra_mcp_env[execution.ENV])
            meet.wait()
            seen[channel] = tools.RUNTIME.execution, policy.grant(ws, "bash", {}, 0), launched, json.loads(tools.turn_env(channel)[execution.ENV])
            return "ok"

    agent = world[0]
    agent.helper_factory = lambda *_: Both()

    def start(channel, session, person):
        agent.delegate_command("codex", f"for {channel}", session, channel, events[channel].append, private=True, person=person)
        return tools.RUNTIME.execution, tools.RUNTIME.task

    with ThreadPoolExecutor(2) as pool:
        after = list(pool.map(lambda a: start(*a), (("terminal", "terminal", ""), ("telegram", "telegram-7", "7"))))
    assert after == [(None, ""), (None, "")]
    assert seen["terminal"][0].task != seen["telegram"][0].task
    for channel, (context, grant, launched, env) in seen.items():
        assert context.channel == channel and launched == env == json.loads(context.env()[execution.ENV])
        assert (grant.task, grant.attempt) == (context.task, context.attempt)
        assert {(e.data["task"], e.data["attempt"]) for e in events[channel]} == {(context.task, context.attempt)}
        assert tasks.Tasks(ws).get(context.task)[0]["origin"] == channel


def test_a_thread_nobody_gave_work_to_can_neither_act_nor_ask(ws):
    asked = []

    def alone():
        return safety.check(ws, "bash", {"command": "git push"}, "terminal", asked.append), ToolBox(ws).run("read_file", {"path": "SOUL.md"}).is_error

    with ThreadPoolExecutor(1) as pool:
        refused, read_refused = pool.submit(alone).result()
    assert refused and read_refused and not asked


def test_a_thread_used_again_carries_nothing_over(ws):
    _committed_project(ws)
    context = running(ws, rights=("owner",))
    tools.set_turn("terminal", "mine")
    before = dict(tools.RUNTIME.__dict__)
    with execution.working_for(context):
        assert tools.RUNTIME.task == context.task and tools.RUNTIME.limit
    assert tools.RUNTIME.__dict__ == before
    execution.enter(context)
    tools.set_turn("terminal", "next")
    assert (tools.RUNTIME.execution, tools.RUNTIME.task, tools.RUNTIME.access) == (None, "", "")


@pytest.mark.parametrize("field", [f.name for f in dataclasses.fields(execution.ExecutionContext) if f.name not in ("person", "rights")])
def test_a_context_with_something_missing_is_refused(ws, monkeypatch, field):
    _committed_project(ws)
    context = running(ws)
    with pytest.raises(execution.ExecutionError):
        dataclasses.replace(context, **{field: ""})
    data = json.loads(context.env()[execution.ENV])
    del data[field]
    monkeypatch.setenv(execution.ENV, json.dumps(data))
    with pytest.raises(execution.ExecutionError):
        MCPServer(ws, "terminal")


def test_a_context_from_a_chat_says_who_asked_and_shared_ones_are_refused(ws):
    _committed_project(ws)
    context = running(ws)
    for wrong in ({"channel": "telegram"}, {"access": "shared"}, {"strategy": "review"}, {"ceiling": "free"}, {"attempt": "x"}):
        with pytest.raises(execution.ExecutionError):
            dataclasses.replace(context, **wrong)


def test_a_tracked_process_without_its_context_gets_no_tools(ws, monkeypatch):
    monkeypatch.setenv("MISHMISH_HELPER", execution.TRACKED_HELPER)
    for value in ("", "{", "[]", "null"):
        monkeypatch.setenv(execution.ENV, value)
        with pytest.raises(execution.ExecutionError):
            MCPServer(ws, "terminal")


def test_a_context_only_works_for_its_own_channel_project_and_attempt(ws, monkeypatch):
    _committed_project(ws)
    context = running(ws)
    monkeypatch.setenv(execution.ENV, context.env()[execution.ENV])
    with pytest.raises(execution.ExecutionError):
        MCPServer(ws, "telegram")
    execution.enter(context)
    look = lambda channel="terminal": safety.check(ws, "read_file", {"path": "x"}, channel, None)  # noqa: E731
    assert look() is None and "doesn't belong" in look("cli")
    tasks.Tasks(ws).finish(int(context.attempt), "stopped", "")
    assert "over" in look()


def test_a_review_and_a_ceiling_only_take_away(ws):
    """The computer is in free mode here, so whatever is refused is refused by the context."""
    execution.enter(running(ws, "review", "strict"))
    assert safety.check(ws, "read_file", {"path": "x"}, "terminal", None) is None
    for name, args in (("write_file", {"path": "x", "content": "y"}), ("bash", {"command": "ls"})):
        assert "only reads" in safety.check(ws, name, args, "terminal", lambda r: safety.ALLOW)
    _committed_project(ws)
    execution.enter(running(ws))
    assert safety.check(ws, "bash", {"command": "git push"}, "terminal", None)


def test_a_worker_is_not_launched_without_its_context(ws):
    from mishmish import delegate

    _committed_project(ws)
    context = running(ws)
    tools.set_turn("terminal", "terminal")  # this thread isn't working for that attempt
    ran = []
    result = delegate.run_helper(ws, "codex", "x", "terminal", lambda *_: None, attempt=context,
                                 factory=lambda *_: type("B", (Helper,), {"run_turn": lambda *a: ran.append(a)})())
    assert not result.ok and not ran
