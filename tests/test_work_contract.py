"""What "a piece of work" means, whichever interface you use. Fake workers and temporary projects only.

| Request                    | Private (terminal, CLI, linked DM)| Group chat            | Assistant profile | Check-in or helper |
|----------------------------|-----------------------------------|-----------------------|-------------------|--------------------|
| start (codex, claude_code) | tracked                           | one-off               | refused           | refused            |
| once                       | one-off                           | one-off               | refused           | refused            |
| list, status               | shown                             | refused, reveals nothing | shown          | refused            |
| resume                     | tracked, one attempt at a time    | refused               | refused           | refused            |

Tracked and one-off work differ on purpose:

|                            | Tracked                           | One-off                               |
|----------------------------|-----------------------------------|---------------------------------------|
| Where changes land         | a separate worktree, never merged | the checkout you have open            |
| Needs                      | a Git project with a commit       | any folder                            |
| Afterwards                 | a record: list, status, resume    | nothing to resume                     |
| Who hears the result       | you, word for word                | the main brain, as its next turn      |
| The same message twice     | the first task is shown again     | runs again (the dashboard's old way)  |

The dashboard's POST /api/delegate is one-off and stays so (pinned in test_dashboard.py). Tracked work there is a separate,
explicit choice.
"""

import asyncio
import os
import subprocess
import threading
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from conftest import link
from mishmish import cli, tasks, work_view
from mishmish.agent import Agent
from mishmish.dashboard import CHANNEL, SESSION_ID, DashboardApp
from mishmish.failures import BrainFailure
from mishmish.work_service import WorkRefused, WorkRequest, WorkService, WrongProject
from mishmish.workspace import Workspace

from test_delegation import Helper, _committed_project, world  # noqa: F401  (world is a fixture)


def _git(ws, *args):
    return subprocess.run(["git", *args], cwd=ws.project_root, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def folder(ws):
    """An ordinary folder: no Git at all."""
    return ws


@pytest.fixture
def empty_repo(ws):
    """Git, but nothing committed yet."""
    _git(ws, "init", "-q")
    return ws


@pytest.fixture
def repo(ws):
    """A repository with a first commit."""
    _committed_project(ws)
    return ws


class Writes(Helper):
    """A worker that changes a file, then finishes or fails."""

    def __init__(self, text="worker edit\n", error=None, runs=None):
        super().__init__(default="Changed the file.")
        self.text, self.error, self.runs = text, error, runs if runs is not None else []

    def run_turn(self, prompt, state, channel, emit):
        self.runs.append(str(self.cwd))
        (self.cwd / "tracked.txt").write_text(self.text, encoding="utf-8")
        if self.error:
            raise self.error
        return self.default


def use(agent, worker):
    agent.helper_factory = lambda *_: worker
    return worker


def rows(ws, query):
    with tasks.Tasks(ws)._db() as db:
        return [tuple(row) for row in db.execute(query)]


def worktrees(ws):
    return [line for line in _git(ws, "worktree", "list", "--porcelain").splitlines() if line.startswith("worktree ")][1:]


# ----------------------------------------------------------------------------- tracked work
def test_tracked_work_starts_from_one_commit_in_one_worktree(world, repo):
    agent, main, _, _ = world
    worker = use(agent, Writes())
    reply = agent.delegate_command("claude_code", "fix the file", request_id="1")
    task_id = reply.split()[1]
    assert "completed" in reply and "Changed the file." in reply and main.prompts == []
    assert rows(repo, "SELECT id, base FROM tasks") == [(task_id, _git(repo, "rev-parse", "HEAD").strip())]
    assert len(worktrees(repo)) == 1 and os.path.samefile(worker.runs[0], tasks.Tasks(repo).worktree(task_id))
    assert (repo.project_root / "tracked.txt").read_text(encoding="utf-8") == "original\n"  # nothing is merged for you


def test_the_same_message_twice_is_one_task(world, repo):
    agent, _, _, _ = world
    worker = use(agent, Writes())
    first = agent.delegate_command("claude_code", "fix the file", request_id="1")
    again = Agent(Workspace.load(repo.root))
    again.helper_factory = agent.helper_factory
    assert again.delegate_command("claude_code", "fix the file", request_id="1") == first
    assert len(worker.runs) == 1 and len(rows(repo, "SELECT id FROM tasks")) == 1
    link(repo)
    agent.delegate_command("claude_code", "fix the file", "telegram-5", "telegram", person=7, request_id="1")  # another chat's message 1
    assert len(rows(repo, "SELECT id FROM tasks")) == 2


def test_list_and_status_say_the_same_thing_after_a_restart(world, repo):
    agent, _, _, _ = world
    use(agent, Writes())
    reply = agent.delegate_command("claude_code", "fix the file")
    task_id = reply.split()[1]
    other = Agent(Workspace.load(repo.root))
    assert other.delegate_command("list", "") == f"{task_id} · completed · fix the file"
    assert other.delegate_command("status", task_id) == reply
    assert f"Worktree: {tasks.Tasks(repo).worktree(task_id)}" in reply and "M\ttracked.txt" in reply


def test_interrupted_work_resumes_where_it_was_and_completed_work_does_not(world, repo):
    agent, _, _, _ = world
    use(agent, Writes("half done\n", BrainFailure("limit", "daily limit")))
    task_id = agent.delegate_command("claude_code", "fix the file").split()[1]
    _git(repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "Later")

    restarted = Agent(Workspace.load(repo.root))
    seen = []

    class Continues(Writes):
        def run_turn(self, prompt, state, channel, emit):
            seen.append((self.cwd / "tracked.txt").read_text(encoding="utf-8"))
            return super().run_turn(prompt, state, channel, emit)

    use(restarted, Continues("done\n"))
    assert "completed" in restarted.delegate_command("resume", task_id)
    assert seen == ["half done\n"]
    assert rows(repo, "SELECT state FROM runs ORDER BY number") == [("waiting for quota",), ("completed",)]
    assert len(worktrees(repo)) == 1
    assert rows(repo, "SELECT base FROM tasks")[0][0] == _git(repo, "rev-parse", "HEAD~1").strip()  # still the first commit
    assert "is complete" in restarted.delegate_command("resume", task_id)
    assert len(rows(repo, "SELECT number FROM runs")) == 2


def test_a_run_whose_process_is_gone_reads_as_interrupted(world, repo, monkeypatch):
    store = tasks.Tasks(repo)
    task_id, _ = store.create("fix the file")
    store.claim(task_id, "claude_code", "default", None, "careful")
    assert "running" in work_view.list_text(store.summaries())
    monkeypatch.setattr(tasks, "_alive", lambda pid: False)
    assert "interrupted" in work_view.list_text(tasks.Tasks(repo).summaries())


def test_two_claims_at_once_start_one_worker(world, repo):
    agent, _, _, _ = world
    use(agent, Writes(error=BrainFailure("limit", "daily limit")))
    task_id = agent.delegate_command("claude_code", "fix the file").split()[1]
    link(repo)
    started, release, together, replies = [], threading.Event(), threading.Barrier(2), []

    class Slow(Writes):
        def run_turn(self, prompt, state, channel, emit):
            started.append(channel)
            release.wait(10)
            return "Done."

    def resume(session):
        mine = Agent(Workspace.load(repo.root))
        use(mine, Slow())
        together.wait(10)
        reply = mine.delegate_command("resume", task_id, session, "telegram", person=7)
        replies.append(reply)
        release.set()  # the one that was refused comes back first, and lets the other finish

    both = [threading.Thread(target=resume, args=(f"telegram-{n}",)) for n in (1, 2)]
    [t.start() for t in both]
    [t.join(20) for t in both]
    assert len(started) == 1
    assert sorted("already running" in reply for reply in replies) == [False, True]
    assert len(rows(repo, "SELECT number FROM runs")) == 2 and len(worktrees(repo)) == 1


# ----------------------------------------------------------------------------- folders tracked work can't use
@pytest.mark.parametrize("project", ["folder", "empty_repo"])
def test_without_a_commit_tracked_work_says_so_and_changes_nothing(world, request, project):
    agent, main, helper, built = world
    ws = request.getfixturevalue(project)
    reply = agent.delegate_command("claude_code", "fix the file")
    assert "first commit" in reply and "/delegate once" in reply
    assert helper.prompts == [] and main.prompts == []  # it never falls back to one-off by itself
    assert agent.delegate_command("list", "") == "No delegate tasks in this project."
    assert agent.delegate_command("once", "claude_code fix the file") == "reported back"
    assert len(helper.prompts) == 1 and not (ws.root / "tasks" / "tasks.sqlite3").exists()


# ----------------------------------------------------------------------------- who may do what
def test_one_off_work_is_always_there_to_choose(world, repo):
    agent, main, helper, _ = world
    assert agent.delegate_command("once", "claude_code fix the file") == "reported back"
    assert helper.prompts and "Its report follows" in main.prompts[-1]
    assert agent.delegate_command("list", "") == "No delegate tasks in this project."


def test_a_group_learns_nothing_about_private_work(world, repo):
    agent, _, _, _ = world
    worker = use(agent, Writes(error=BrainFailure("limit", "daily limit")))
    task_id = agent.delegate_command("claude_code", "the secret launch").split()[1]
    for action, text in (("list", ""), ("status", task_id), ("status", "0" * 12), ("resume", task_id), ("resume", "0" * 12)):
        assert agent.delegate_command(action, text, "telegram-9", "telegram", private=False) == \
            "Open the bot in a private chat to manage delegate tasks."
    assert len(worker.runs) == 1


def test_a_group_start_is_one_off(world, repo):
    agent, main, helper, _ = world
    assert agent.delegate_command("claude_code", "fix it", "telegram-9", "telegram", private=False) == "reported back"
    assert helper.prompts and agent.delegate_command("list", "") == "No delegate tasks in this project."


def test_the_assistant_profile_may_look_but_not_work(world, repo):
    agent, _, _, _ = world
    worker = use(agent, Writes(error=BrainFailure("limit", "daily limit")))
    task_id = agent.delegate_command("claude_code", "fix the file").split()[1]
    repo.save_config({"safety": {"profile": "assistant"}})
    for action, text in (("claude_code", "x"), ("once", "claude_code x"), ("resume", task_id)):
        assert agent.delegate_command(action, text) == "Delegation is disabled in the assistant profile."
    assert task_id in agent.delegate_command("list", "") and "waiting for quota" in agent.delegate_command("status", task_id)
    assert len(worker.runs) == 1


@pytest.mark.parametrize("who", ["heartbeat", "helper"])
def test_a_check_in_or_a_helper_cannot_work_or_look(world, repo, monkeypatch, who):
    agent, _, helper, _ = world
    if who == "helper":
        monkeypatch.setenv("MISHMISH_HELPER", "1")
    channel = "heartbeat" if who == "heartbeat" else "terminal"
    for action, text in (("claude_code", "x"), ("once", "claude_code x"), ("list", ""), ("status", "0" * 12), ("resume", "0" * 12)):
        assert "Only a human" in agent.delegate_command(action, text, channel, channel)
    assert helper.prompts == []


# ----------------------------------------------------------------------------- the shared operations, without any wording
def ask(ws, operation, **changes):
    given = {"project": ws.root, "origin": "terminal", "actor": "terminal", "private": True, **changes}
    return WorkRequest(operation, **given)


def test_work_is_returned_as_facts_not_sentences(world, repo):
    agent, _, _, _ = world
    use(agent, Writes())
    task_id = agent.delegate_command("claude_code", "fix the file").split()[1]
    service = WorkService(repo)
    (row,) = service.view(ask(repo, "list")).tasks
    assert (row["id"], row["state"], row["goal"], row["program"]) == (task_id, "completed", "fix the file", "claude_code")
    task = service.view(ask(repo, "status", task_id=task_id)).task
    assert task["state"] == "completed" and task["report"] == "Changed the file." and task["changes"] == "M\ttracked.txt"
    assert task["base"] == _git(repo, "rev-parse", "HEAD").strip() and task["worktree"] == str(tasks.Tasks(repo).worktree(task_id))


def test_accepting_work_records_it_before_anything_runs(world, repo):
    _, _, helper, _ = world
    service = WorkService(repo)
    request = ask(repo, "start", program="claude_code", goal="fix the file", delivery="one")
    first, again = service.accept(request), service.accept(request)
    assert (first.duplicate, again.duplicate, again.task_id) == (False, True, first.task_id)
    assert service.view(ask(repo, "list")).tasks[0]["state"] == "queued" and helper.prompts == []


def test_a_resume_is_refused_before_it_is_handed_to_a_worker(world, repo):
    agent, _, _, _ = world
    use(agent, Writes())
    task_id = agent.delegate_command("claude_code", "fix the file").split()[1]
    with pytest.raises(ValueError, match="is complete"):
        WorkService(repo).accept(ask(repo, "resume", task_id=task_id))


@pytest.mark.parametrize("operation", ["list", "status", "resume"])
def test_a_task_id_gives_a_group_nothing(repo, operation):
    service = WorkService(repo)
    task_id = service.accept(ask(repo, "start", program="claude_code", goal="the secret launch")).task_id
    group = {"origin": "telegram", "actor": "telegram-9", "private": False}
    answers = []
    for known in (task_id, "0" * 12):
        with pytest.raises(WorkRefused) as refused:
            service.authorize(ask(repo, operation, task_id=known, **group))
            service.view(ask(repo, operation, task_id=known, **group))
        answers.append(str(refused.value))
    assert answers[0] == answers[1] and "secret" not in answers[0]
    with pytest.raises(WorkRefused):  # the operations check for themselves, whoever calls them
        (service.accept if operation == "resume" else service.view)(ask(repo, operation, task_id=task_id, **group))


def test_a_request_for_another_project_is_refused(repo, tmp_path):
    elsewhere = Workspace.create(tmp_path / "other" / ".mishmish")
    service = WorkService(repo)
    for request in (ask(elsewhere, "list"), ask(elsewhere, "start", program="codex", goal="x")):
        with pytest.raises(WrongProject):
            (service.accept if request.operation == "start" else service.view)(request)
    assert service.view(ask(repo, "list")).tasks == []


def test_unknown_operations_are_refused(repo):
    with pytest.raises(WorkRefused):
        WorkService(repo).authorize(ask(repo, "merge"))


def test_a_folder_says_whether_it_can_track_work(ws):
    service = WorkService(ws)
    assert service.trackable() is None
    _committed_project(ws)
    assert service.trackable() == _git(ws, "rev-parse", "HEAD").strip()


@pytest.mark.parametrize("action, text", [("list", "extra"), ("status", ""), ("status", "a b"), ("resume", ""), ("resume", "a b c")])
def test_a_malformed_command_gets_the_usage(repo, world, action, text):
    assert world[0].delegate_command(action, text) == work_view.HELP


# ----------------------------------------------------------------------------- the same from every interface
class Places:
    """Says one `/delegate ...` line the way a person would in each interface, and gives back what they'd read."""

    def __init__(self, agent, ws, monkeypatch, capsys):
        self.agent, self.ws, self.capsys, self.messages, self.asked = agent, ws, capsys, 0, []
        ws.save_config({"telegram": {"allowed_user_ids": [7], "status_messages": False},
                        "discord": {"allowed_user_ids": [7], "status_messages": False}})
        link(ws, "telegram")
        link(ws, "discord")
        monkeypatch.setattr(cli, "_agent", lambda _: agent)
        self.app = DashboardApp(ws, agent=agent, token="secret")

    def terminal(self, action, text):
        return self.agent.delegate_command(action, text, approver=self._approver)

    def cli(self, action, text):
        self.capsys.readouterr()
        command = ["work", action] if action in ("list", "status") else ["delegate", action]
        cli.main(["--home", str(self.ws.root), *command, *text.split()])
        said = self.capsys.readouterr()
        return said.out + said.err

    def telegram(self, action, text, kind="private", command="delegate"):
        from mishmish.channels.telegram_bot import TelegramBot

        self.messages += 1
        api = MagicMock()
        bot = TelegramBot(self.agent, "token", api=api)
        bot.me = {"id": 999, "username": "mishmish_bot"}
        bot.approver_for = lambda *_: self._approver
        bot.handle({"message_id": self.messages, "chat": {"id": 5, "type": kind}, "from": {"id": 7, "first_name": "Sam"},
                    "text": f"/{command}{'' if kind == 'private' else '@mishmish_bot'} {action} {text}".strip()})
        return "\n".join(c.kwargs.get("text", "") for c in api.call.call_args_list if c.args[0] == "sendMessage")

    def discord(self, action, text, command="delegate"):
        import discord

        from mishmish.channels.discord_bot import MishmishBot

        self.messages += 1

        async def go():
            bot = MishmishBot(self.agent)
            bot._connection.user = SimpleNamespace(id=1, mentioned_in=lambda m: False)
            channel = MagicMock(spec=discord.DMChannel)
            channel.id, channel.send, channel.typing = 5, AsyncMock(), MagicMock()
            channel.typing.return_value = MagicMock(__aenter__=AsyncMock(), __aexit__=AsyncMock(return_value=False))
            await bot.on_message(SimpleNamespace(
                author=SimpleNamespace(bot=False, id=7, display_name="Sam"), channel=channel, id=self.messages, attachments=[],
                content=f"/{command} {action} {text}".strip(), mention_everyone=False))
            await asyncio.sleep(0.05)
            return "\n".join(str(c.args[0]) for c in channel.send.call_args_list if c.args)

        return asyncio.run(go())

    def dashboard(self, action, text):
        self.messages += 1
        body = {"project": str(self.ws.root), "delivery": f"delivery-{self.messages}"}
        try:
            if action == "list":
                return work_view.list_text(self.app.work(body)["tasks"])
            words = text.split()
            if action == "status":
                return work_view.status_text(self.app.work_task({**body, "id": words[0]}))
            begun = (self.app.start_work("resume", {**body, "id": words[0], "program": "".join(words[1:])}) if action == "resume"
                     else self.app.start_work("start", {**body, "program": action, "goal": text}))
        except (ValueError, PermissionError) as error:
            return str(error)
        for _ in range(500):
            job = self.app.job(begun["job"])
            if job["done"]:
                return job["error"] or job["reply"]
            time.sleep(0.01)
        raise AssertionError("the job never ended")

    def _approver(self, request):
        self.asked.append(request)
        return "deny"


EVERYWHERE = ["terminal", "cli", "telegram", "discord", "dashboard"]


@pytest.fixture
def places(world, repo, monkeypatch, capsys):
    return Places(world[0], repo, monkeypatch, capsys)


def only_task(ws):
    ((task_id,),) = rows(ws, "SELECT id FROM tasks")
    return task_id


@pytest.mark.parametrize("place", EVERYWHERE)
def test_work_completes_the_same_way_everywhere(world, repo, places, place):
    use(world[0], Writes())
    said = getattr(places, place)("claude_code", "fix the file")
    task_id = only_task(repo)
    assert f"Task {task_id} · completed" in said and "Changed the file." in said
    assert places.asked == []  # asking for it was the yes
    for other in EVERYWHERE:
        assert f"{task_id} · completed · fix the file" in getattr(places, other)("list", "")
        assert "Changed the file." in getattr(places, other)("status", task_id)
        assert "is complete" in getattr(places, other)("resume", task_id)
    assert len(rows(repo, "SELECT number FROM runs")) == 1


@pytest.mark.parametrize("place", EVERYWHERE)
def test_work_that_failed_anywhere_resumes_everywhere(world, repo, places, place):
    use(world[0], Writes("half\n", BrainFailure("limit", "daily limit")))
    assert "waiting for quota" in places.terminal("claude_code", "fix the file")
    task_id = only_task(repo)
    use(world[0], Writes())
    assert "completed" in getattr(places, place)("resume", task_id)
    assert len(worktrees(repo)) == 1


@pytest.mark.parametrize("place", EVERYWHERE)
def test_running_work_is_refused_a_second_worker_everywhere(world, repo, places, place):
    store = tasks.Tasks(repo)
    task_id, _ = store.create("fix the file")
    store.claim(task_id, "claude_code", "default", None, "careful")  # by this process, which is alive
    worker = use(world[0], Writes())
    assert "already running" in getattr(places, place)("resume", task_id)
    assert worker.runs == [] and len(rows(repo, "SELECT number FROM runs")) == 1


@pytest.mark.parametrize("place", ["terminal", "cli", "dashboard"])
def test_the_assistant_profile_is_refused_on_this_computer(world, repo, places, place):
    """Profiles are for this computer's interfaces. Telegram and Discord keep their own safety mode."""
    worker = use(world[0], Writes())
    repo.save_config({"safety": {"profile": "assistant"}})
    assert "disabled in the assistant profile" in getattr(places, place)("claude_code", "fix the file")
    assert "No delegate tasks" in getattr(places, place)("list", "") and worker.runs == []


def test_a_telegram_group_is_refused_before_anything_is_looked_up(world, repo, places):
    use(world[0], Writes())
    places.terminal("claude_code", "the secret launch")
    for action, text in (("list", ""), ("status", only_task(repo)), ("resume", only_task(repo))):
        said = places.telegram(action, text, kind="group")
        assert "private chat" in said and "secret" not in said


@pytest.mark.parametrize("place", ["telegram", "discord"])
def test_a_bot_asks_as_the_conversation_it_is_in(world, repo, places, monkeypatch, place):
    from mishmish.work_service import WorkService as Service

    seen, real = [], Service.authorize
    monkeypatch.setattr(Service, "authorize", lambda self, request: seen.append((request.origin, request.actor)) or real(self, request))
    getattr(places, place)("list", "")
    getattr(places, place)("status", "0" * 12)
    assert set(seen) == {(place, f"{place}-5")}


def test_the_dashboard_asks_as_itself(places, repo):
    request = places.app._work_request("start", {"project": str(repo.root), "actor": "telegram-5", "origin": "heartbeat", "private": False})
    assert (request.origin, request.actor, request.private) == (CHANNEL, SESSION_ID, True)  # what the page sends can't change it


# ----------------------------------------------------------------------------- mishmish work
def test_the_work_command_says_what_to_do_next(world, repo, places, capsys):
    use(world[0], Writes("half\n", BrainFailure("limit", "daily limit")))
    places.terminal("claude_code", "fix the file")
    task_id = only_task(repo)
    assert cli.main(["--home", str(repo.root), "work"]) == 0
    assert capsys.readouterr().out == f"{task_id} · waiting for quota · fix the file\n"
    assert cli.main(["--home", str(repo.root), "work", "status", task_id]) == 0
    assert f"Next: Resume it: mishmish delegate resume {task_id}" in capsys.readouterr().out


@pytest.mark.parametrize("wrong", [["status"], ["status", "nope"], ["list", "extra"]])
def test_the_work_command_explains_a_mistake(repo, capsys, wrong):
    assert cli.main(["--home", str(repo.root), "work", *wrong]) == 1
    assert capsys.readouterr().err.startswith("✗ ")


def test_the_work_command_needs_no_brain(repo, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_agent", lambda ws: pytest.fail("looking at work must not need a brain"))
    assert cli.main(["--home", str(repo.root), "work", "list"]) == 0
    assert "No delegate tasks" in capsys.readouterr().out


@pytest.mark.parametrize("way", ["ctrl-c", "/stop"])
def test_every_way_to_stop_tracked_work_is_written_down_before_the_worker_ends(world, way):  # noqa: F811
    """It must still count if Mishmish is closed before the worker has stopped."""
    agent = world[0]
    _committed_project(agent.ws)
    seen = []

    class Stopped(Helper):
        def run_turn(self, prompt, state, channel, emit):
            task = agent.running_delegate_task("terminal")
            assert agent.cancel("terminal") if way == "ctrl-c" else "stop requested" in agent.request_stop("terminal", "terminal")
            seen.extend([task, *work_view.details(tasks.Tasks(agent.ws), task)["controls"]])
            return "partial"

    agent.helper_factory = lambda ws, spec, stop: Stopped()
    agent.delegate_command("codex", "Change it")
    assert len(seen) == 2 and seen[1].endswith("stop requested.")
    assert work_view.details(tasks.Tasks(agent.ws), seen[0])["controls"] == [seen[1].replace("requested", "confirmed")]
    assert not agent.is_running("terminal") and agent.running_delegate_task("terminal") is None


def test_the_store_and_the_permission_rules_do_not_reach_back_into_what_uses_them():
    """Each of these once hid a circle in an import inside a function."""
    import ast
    from pathlib import Path

    def named(module):
        tree = ast.parse((Path(tasks.__file__).parent / f"{module}.py").read_text(encoding="utf-8"))
        return {name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                for name in ((node.module,) if node.module else tuple(alias.name for alias in node.names))}

    users = {"work_view", "work_journal", "work_approval", "work_service", "work_runner", "verify", "missions", "watches", "evidence"}
    for module in ("work_states", "work_schema", "mission_steps", "tasks", "handoff", "safety", "policy"):
        assert not named(module) & users, module
    assert "tasks" not in named("safety") | named("policy") | named("handoff") | named("work_schema")
