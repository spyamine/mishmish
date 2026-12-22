"""Who may do what, and what stays out of conversations other people can read.

Fakes and temporary projects only. Some tests answer "yes" to everything on purpose, so the home folder here is a temporary
one too, and a risky command is only ever decided on, never run.
"""

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import as_owner, link
from mishmish import approval_bridge, chats, experience, legume, owner, permissions, policy, registry, safety, tasks, tools
from mishmish.mcp_server import MCPServer
from mishmish.providers import codex_backend
from mishmish.providers.claude_code import ClaudeCodeBackend
from mishmish.providers.codex_backend import CodexBackend
from mishmish.workspace import Workspace

from test_delegation import Helper, _committed_project, world  # noqa: F401  (world is a fixture)

MARKER = "MARKER-7f3a-private-report"


@pytest.fixture(autouse=True)
def throwaway_home(tmp_path_factory, monkeypatch):
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    assert Path.home() == home and Path("~/x").expanduser() == home / "x"
    return home


def group(ws, channel="telegram", person=7, session="telegram--100"):
    """From here on, this thread works for a group the owner also writes in."""
    tools.set_turn(channel, session, lambda request: safety.ALLOW, person, private=False)


@pytest.fixture
def finished(world, ws):
    """The owner's finished task, whose report holds a marker nobody else may read."""
    agent = world[0]
    _committed_project(ws)

    class Reports(Helper):
        def run_turn(self, prompt, state, channel, emit):
            (self.cwd / "result.txt").write_text(MARKER, encoding="utf-8")
            return f"Done. {MARKER}"

    agent.helper_factory = lambda *_: Reports()
    task_id = agent.delegate_command("claude_code", f"look into {MARKER}").split()[1]
    return SimpleNamespace(agent=agent, id=task_id, main=world[1])


# ----------------------------------------------------------------------------- which account is you
def test_being_let_in_is_not_being_you(ws):
    ws.save_config({"telegram": {"allowed_user_ids": [7]}})
    assert not owner.is_you(ws, "telegram", 7) and owner.is_you(ws, "terminal", "")
    assert owner.accounts(ws) == [{"channel": "telegram", "id": "7", "state": owner.UNREVIEWED}]
    assert "mishmish owner" in owner.notice(ws)
    owner.link(ws, "telegram", "7")
    assert owner.is_you(ws, "telegram", 7) and not owner.notice(ws) and not owner.is_you(ws, "discord", 7)
    ws.save_config({"telegram": {"allowed_user_ids": []}})
    assert not owner.is_you(ws, "telegram", 7)  # nobody who can't write here any more


def test_several_accounts_are_reviewed_one_by_one(ws):
    ws.save_config({"telegram": {"allowed_user_ids": [7, 8]}, "discord": {"allowed_user_ids": [9]}})
    owner.link(ws, "telegram", 7)
    owner.unlink(ws, "telegram", 8)
    assert [a["state"] for a in owner.accounts(ws)] == [owner.YOU, owner.OTHER, owner.UNREVIEWED]
    for channel, person in (("telegram", 666), ("telegram", "x"), ("email", 7), ("telegram", "")):
        with pytest.raises(ValueError):
            owner.link(ws, channel, person)


def test_a_project_cannot_make_anybody_you(ws):
    ws.save_config({"telegram": {"allowed_user_ids": [7]}})
    shared = json.loads((ws.root / "config.json").read_text(encoding="utf-8"))
    shared["owner"] = {"accounts": {"telegram": {"7": "you"}}}
    (ws.root / "config.json").write_text(json.dumps(shared), encoding="utf-8")
    assert not owner.is_you(Workspace.load(ws.root), "telegram", 7)


@pytest.mark.parametrize("broken", ["x", [], {"accounts": 3}, {"accounts": {"telegram": ["7"]}}, {"accounts": {"telegram": {"7": True}}}])
def test_a_broken_link_links_nobody(ws, broken):
    ws.save_config({"telegram": {"allowed_user_ids": [7]}})
    path = ws.root / "config.local.json"
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "owner": broken}), encoding="utf-8")
    assert not owner.is_you(Workspace.load(ws.root), "telegram", 7) and not owner.is_you(ws, "telegram", 7)


def test_a_link_revoked_while_a_turn_runs_stops_counting_at_once_and_stays_revoked(ws):
    link(ws)
    before = ws.protected_settings()  # a turn is running
    owner.unlink(Workspace.load(ws.root), "telegram", 7)  # `mishmish owner unlink` in another window
    assert not owner.is_you(ws, "telegram", 7)
    ws.restore_protected_settings(before)
    assert not owner.is_you(ws, "telegram", 7) and not owner.is_you(Workspace.load(ws.root), "telegram", 7)


def test_a_turn_cannot_link_an_account(ws):
    ws.save_config({"telegram": {"allowed_user_ids": [7, 8]}})
    before = ws.protected_settings()
    path = ws.root / "config.local.json"
    local = json.loads(path.read_text(encoding="utf-8"))
    local["owner"] = {"accounts": {"telegram": {"8": "you"}}}
    path.write_text(json.dumps(local), encoding="utf-8")
    assert not owner.is_you(ws, "telegram", 8)
    ws.restore_protected_settings(before)
    assert not owner.is_you(Workspace.load(ws.root), "telegram", 8)


# ----------------------------------------------------------------------------- tracked work
WHO = {  # origin, person, private
    "terminal": ("terminal", "", True), "cli": ("cli", "", True), "dashboard": ("dashboard", "", True),
    "linked chat": ("telegram", 7, True), "other account": ("telegram", 8, True), "unreviewed": ("telegram", 9, True),
    "stranger": ("telegram", 666, True), "nobody said": ("telegram", "", True), "linked, in a group": ("telegram", 7, False),
    "check-in": ("heartbeat", "", True),
}
OWNER_PLACES = ("terminal", "cli", "dashboard", "linked chat")


@pytest.fixture
def people(ws):
    link(ws)
    ws.save_config({"telegram": {"allowed_user_ids": [7, 8, 9]}})
    owner.unlink(ws, "telegram", 8)
    return ws


@pytest.mark.parametrize("who", WHO)
@pytest.mark.parametrize("operation", policy.WORK)
def test_who_may_do_what_to_tracked_work(people, who, operation):
    origin, person, private = WHO[who]
    decision = policy.work(people, operation, project=people.root, origin=origin, person=person, private=private)
    expected = who in OWNER_PLACES or (who != "check-in" and (operation == "once" or (operation == "start" and not private)))
    assert decision.allowed is expected, decision
    assert decision.reason or expected


@pytest.mark.parametrize("operation", policy.WORK)
def test_profiles_projects_and_helpers_limit_work_too(people, operation):
    def decide(**change):
        return policy.work(people, operation, **{"project": people.root, "origin": "terminal", "private": True, **change})

    assert decide(project=people.root.parent).reason == policy.WRONG_PROJECT and not decide(project=people.root.parent).allowed
    assert not decide(helper=True).allowed
    permissions.set_profile(people, "assistant")
    assert decide().allowed is (operation in ("list", "status", "stop"))  # looking and stopping add no power


def test_another_channel_never_gives_a_task_more_than_it_had(people):
    people.save_config({"safety": {"mode": "free", "channels": {"terminal": "strict"}}})
    for operation in ("resume", "steer", "approve"):
        chat = policy.work(people, operation, project=people.root, origin="telegram", person=7, private=True, task_mode="strict")
        assert chat.allowed and chat.scope.mode == "strict"
        assert policy.work(people, operation, project=people.root, origin="terminal", private=True, task_mode="careful").scope.mode == "strict"


def test_the_owner_sees_their_task_from_a_linked_chat_and_nobody_else_can_find_it(finished, ws):
    link(ws)
    ws.save_config({"telegram": {"allowed_user_ids": [7, 8]}})

    def ask(action, text, person, private=True):
        return finished.agent.delegate_command(action, text, f"telegram-{person}", "telegram", person=person, private=private)

    assert MARKER in ask("status", finished.id, 7) and finished.id in ask("list", "", 7)
    for person, private in ((8, True), (666, True), (7, False)):
        real, made_up = ask("status", finished.id, person, private), ask("status", "0" * 12, person, private)
        assert real == made_up and MARKER not in real and finished.id not in ask("list", "", person, private)
        assert "completed" not in ask("resume", finished.id, person, private)
    owner.unlink(ws, "telegram", 7)
    assert MARKER not in ask("status", finished.id, 7) and "mishmish owner link telegram 7" in ask("list", "", 7)


def test_work_accepted_before_a_revocation_does_not_start_after_it(world, ws):
    from mishmish.work_service import WorkRequest, WorkService

    agent, _, helper, _ = world
    _committed_project(ws)
    link(ws)
    accepted = WorkService(ws).accept(WorkRequest("start", ws.root, "telegram", "telegram-7", True, goal="x", program="claude_code", person="7"))
    owner.unlink(ws, "telegram", 7)
    assert "isn't linked" in agent.run_accepted(accepted) and helper.prompts == []


# ----------------------------------------------------------------------------- shared conversations
@pytest.mark.real_defaults
@pytest.mark.parametrize("mode", safety.MODES)
def test_private_places_stay_shut_in_a_group_whatever_is_approved(finished, ws, tmp_path_factory, throwaway_home, mode):
    ws.save_config({"safety": {"mode": mode}})
    (ws.project_root / "open.txt").write_text("hello", encoding="utf-8")
    report = tasks.Tasks(ws).worktree(finished.id) / "result.txt"
    elsewhere = tmp_path_factory.mktemp("elsewhere") / "note.txt"
    key = throwaway_home / ".ssh" / "id_rsa"
    key.parent.mkdir()
    session = ws.root / "sessions" / "terminal.json"
    private = [report, session, ws.personal_path("USER.md"), ws.daily_note_path(), elsewhere, key]
    for path in private[1:]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(MARKER, encoding="utf-8")
    spellings = [*private, "tasks/tasks.sqlite3", "TASKS/tasks.sqlite3", "skills/../tasks/tasks.sqlite3", "user.md",
                 "config.local.json", "credentials.json", "~/.ssh/id_rsa", session.parent]
    if os.name == "posix":
        (ws.project_root / "innocent").symlink_to(ws.root / "tasks", target_is_directory=True)
        (ws.project_root / "note.txt").symlink_to(elsewhere)
        spellings += [ws.project_root / "innocent" / "tasks.sqlite3", ws.project_root / "note.txt"]
    group(ws)
    box = tools.ToolBox(ws)
    for path in spellings:
        for tool in sorted(policy.FILE_TOOLS):
            result = box.run(tool, {"path": str(path), "content": "x", "old_text": MARKER, "new_text": "x"})
            assert result.is_error and "This conversation can't" in result.content and MARKER not in result.content, (tool, path)
    for tool, args in (("bash", {"command": f"cat {report}"}), ("setup_channel", {"channel": "telegram", "token": "x"})):
        assert not policy.tool(ws, tool, args, "telegram").allowed
    assert "hello" in box.run("read_file", {"path": str(ws.project_root / "open.txt")}).content  # the project itself is fine
    assert all(path.read_text(encoding="utf-8") == MARKER for path in private)  # and nothing was changed
    as_owner(ws, approver=lambda request: safety.ALLOW)
    assert MARKER in box.run("read_file", {"path": str(report)}).content  # the owner can, in their linked chat


@pytest.mark.parametrize("path", [".git/hooks/pre-commit", ".mishmish/AGENTS.md", ".mishmish/HEARTBEAT.md", ".mishmish/config.json",
                                  ".mishmish/.gitignore"])
def test_a_group_cannot_rewrite_what_steers_later_turns(ws, path):
    group(ws)
    decision = policy.tool(ws, "write_file", {"path": str(ws.project_root / path), "content": "x"}, "telegram")
    assert not decision.allowed and decision.effect == policy.DENY, decision


def test_other_chats_lessons_and_queued_requests_stay_out_of_a_group(ws):
    for session, said in (("terminal", MARKER), ("telegram--100", "what the group said")):
        (ws.sessions_dir / f"{session}.log.jsonl").write_text(json.dumps({"role": "user", "text": said, "ts": 1}) + "\n", encoding="utf-8")
        chats.archive(ws, session)
    experience.record(ws, "deploy secret sauce", MARKER, private=True)
    experience.record(ws, "deploy openly", "run the tests first")
    legume.add_to_queue(ws, MARKER, "terminal", "terminal")
    legume.add_to_queue(ws, "from the group", "telegram--100", "telegram")

    group(ws)
    box = tools.ToolBox(ws)
    seen = [box.run("recall_chats", {}).content, box.run("recall_chats", {"query": "MARKER"}).content,
            box.run("recall_lessons", {"query": "deploy"}).content, legume._show_queue(ws, {})]
    assert not any(MARKER in text for text in seen), seen
    assert "run the tests first" in seen[2] and "from the group" in seen[3]
    private_lesson = next(experience.private_dir(ws).glob("*.md"))
    assert box.run("read_file", {"path": str(private_lesson)}).is_error

    as_owner(ws)
    assert MARKER in legume._show_queue(ws, {}) and MARKER in box.run("recall_lessons", {"query": "deploy"}).content


def test_the_marker_never_reaches_a_groups_brain(finished, ws):
    """The whole path: a real turn from a group, with everything private full of the marker."""
    (ws.root / "BOOTSTRAP.md").unlink(missing_ok=True)
    for path in (ws.personal_path("USER.md"), ws.personal_path("PREFERENCES.md"), ws.daily_note_path()):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"- note: {MARKER} [2026-12-16]\n", encoding="utf-8")
    experience.record(ws, "billing report", f"billing {MARKER}", private=True)
    legume.add_to_queue(ws, MARKER, "terminal", "terminal")
    link(ws)
    heard, prompts = [], []
    finished.main.run_turn = lambda prompt, state, channel, emit: prompts.append(prompt + ws.system_prompt(channel)) or "ok"
    reply = finished.agent.run("billing report please", "telegram--100", "telegram", heard.append, person=7, private=False)
    assert prompts and MARKER not in "".join(prompts) + reply + repr([event.data for event in heard])
    assert "This conversation is shared" in prompts[0]
    prompts.clear()
    finished.agent.run("billing report please", "telegram-7", "telegram", person=7, private=True)
    assert MARKER in prompts[0]  # in your own linked chat it knows you as before


def test_web_fetch_cannot_read_files(ws):
    secret = ws.project_root / "x.txt"
    secret.write_text(MARKER, encoding="utf-8")
    tools.RUNTIME.channel = "terminal"
    for url in (secret.as_uri(), "FILE" + secret.as_uri()[4:], "data:text/plain,x"):
        result = tools.ToolBox(ws).run("web_fetch", {"url": url})
        assert result.is_error and MARKER not in result.content


# ----------------------------------------------------------------------------- brains with tools of their own
def test_claude_code_has_no_tools_of_its_own_in_a_group(ws):
    for mode in safety.MODES:
        ws.save_config({"safety": {"mode": mode, "reach": "everything"}})
        group(ws)
        args = ClaudeCodeBackend(ws).build_command("p", "telegram", {})
        assert args[args.index("--tools") + 1] == "" and args[args.index("--permission-mode") + 1] == "dontAsk"
        assert "--add-dir" not in args and not any(a.startswith(("Read(", "Bash")) for a in args)


def test_codex_has_no_tools_of_its_own_in_a_group(ws):
    ws.save_config({"safety": {"mode": "free"}, "codex": {"bypass_sandbox": True}})
    group(ws)
    args = CodexBackend(ws).build_command("p", "telegram", None)
    off = {args[i + 1] for i, a in enumerate(args) if a == "--disable"}
    assert off == set(codex_backend.OWN_TOOLS) and {"shell_tool", "unified_exec"} <= off
    assert args[args.index("--sandbox") + 1] == "read-only" and "--ignore-user-config" in args
    assert "--dangerously-bypass-approvals-and-sandbox" not in args


@pytest.mark.parametrize("program", ["claude_code", "codex"])
@pytest.mark.parametrize("person,private", [(7, False), (8, True)])
def test_one_off_work_from_a_group_starts_a_helper_without_tools_of_its_own(world, ws, monkeypatch, program, person, private):
    """The real helper, up to the moment its program would start."""
    from mishmish import auth, delegate
    from mishmish.providers import claude_code

    agent, _, _, _ = world
    link(ws)
    ws.save_config({"telegram": {"allowed_user_ids": [7, 8]}, "safety": {"mode": "free", "reach": "everything",
                    "channels": {"telegram": "free"}}, "codex": {"bypass_sandbox": True}})
    monkeypatch.setattr(auth, "codex_path", lambda command: "/fake/codex")
    monkeypatch.setattr(claude_code, "installed_version", lambda command: None)
    monkeypatch.setattr(claude_code.shutil, "which", lambda command, **k: f"/fake/{command}")
    started = []

    def real(workspace, spec, stop_check):
        backend = delegate.make_helper(workspace, spec, stop_check)

        def runner(cmd, **kwargs):
            started.append(cmd)
            raise OSError("not started in a test")

        backend.runner = runner
        return backend

    agent.helper_factory = real
    for able in (True, False):
        monkeypatch.setattr(codex_backend, "can_confine", lambda command: able)
        started.clear()
        for action, text in (("once", f"{program} read the private tasks"), (program, "read the private tasks")):
            said = agent.delegate_command(action, text, "telegram--100", "telegram", person=person, private=private)
        if program == "codex" and not able:
            assert started == []  # a Codex that can't be held back isn't started at all
            continue
        assert started, said
        for cmd in started:
            if program == "claude_code":
                assert cmd[cmd.index("--tools") + 1] == "" and "--add-dir" not in cmd and not any(a.startswith("Read(") for a in cmd)
            else:
                off = {cmd[i + 1] for i, a in enumerate(cmd) if a == "--disable"}
                assert off == set(codex_backend.OWN_TOOLS) and cmd[cmd.index("--sandbox") + 1] == "read-only"
                assert "--dangerously-bypass-approvals-and-sandbox" not in cmd


@pytest.mark.parametrize("task_mode", [False, True])
def test_codex_is_held_back_in_a_group_even_as_a_task_worker(ws, task_mode):
    ws.save_config({"safety": {"mode": "free"}, "codex": {"bypass_sandbox": True}})
    group(ws)
    backend = CodexBackend(ws)
    backend.task_mode = task_mode
    args = backend.build_command("p", "telegram", None)
    assert {args[i + 1] for i, a in enumerate(args) if a == "--disable"} == set(codex_backend.OWN_TOOLS)
    assert args[args.index("--sandbox") + 1] == "read-only"


def test_a_brain_that_cannot_be_confined_is_skipped_only_in_groups(world, ws):
    agent, main, _, _ = world
    main.confines = False
    link(ws)
    agent.run("hi", "telegram--100", "telegram", person=7, private=False)
    assert main.prompts == []
    agent.run("hi", "telegram-7", "telegram", person=7, private=True)
    assert len(main.prompts) == 1  # and it isn't put on a cooldown for everyone else


def test_a_provider_thread_never_crosses_between_a_group_and_you(world, ws):
    agent, main, _, _ = world
    link(ws)
    seen = []
    main.run_turn = lambda prompt, state, channel, emit: seen.append(state.get("thread_id")) or state.update(thread_id="t") or "ok"
    agent.run("a", "telegram-7", "telegram", person=7, private=True)
    agent.run("b", "telegram-7", "telegram", person=7, private=True)
    owner.unlink(ws, "telegram", 7)
    agent.run("c", "telegram-7", "telegram", person=7, private=True)
    assert seen == [None, "t", None]


def test_the_mishmishs_own_tools_follow_the_conversation_into_another_process(ws, monkeypatch):
    link(ws)
    monkeypatch.setenv("MISHMISH_PERSON", "7")
    monkeypatch.setenv("MISHMISH_PRIVATE", "")
    shared = MCPServer(ws, "telegram")
    assert {"read_file", "edit_file"} <= set(shared.toolbox.tools) and not {"bash", "setup_channel"} & set(shared.toolbox.tools)
    reply = shared._dispatch("tools/call", {"name": "read_file", "arguments": {"path": "config.local.json"}})
    assert reply["isError"] and "This conversation can't" in reply["content"][0]["text"]
    monkeypatch.setenv("MISHMISH_PRIVATE", "1")
    mine = MCPServer(ws, "telegram")
    assert "read_file" not in mine.toolbox.tools and "setup_channel" in mine.toolbox.tools  # the brain has its own, as before


# ----------------------------------------------------------------------------- an approval is good once, for one thing
PUSH = {"command": "git push"}  # decided on below, never run


@pytest.mark.real_defaults
@pytest.mark.parametrize("meanwhile", ["this window", "another window"])
def test_permissions_that_tighten_while_you_are_asked_void_the_yes(ws, meanwhile):
    permissions.set_profile(ws, "developer")
    target = ws if meanwhile == "this window" else Workspace.load(ws.root)

    def answer(request):
        permissions.set_profile(target, "assistant")
        return safety.ALLOW

    assert safety.check(ws, "bash", dict(PUSH), "terminal", answer)


@pytest.mark.real_defaults
def test_a_changed_mode_means_asking_again(ws):
    said = safety.check(ws, "bash", dict(PUSH), "terminal", lambda r: ws.save_config({"safety": {"mode": "strict"}}) or safety.ALWAYS)
    assert said and safety.rules(ws) == []
    assert safety.check(ws, "bash", dict(PUSH), "terminal", lambda r: safety.ALLOW) is None


@pytest.mark.real_defaults
def test_a_yes_is_for_one_action_in_time(ws, monkeypatch):
    args = dict(PUSH)
    assert safety.check(ws, "bash", args, "terminal", lambda r: args.update(command="make deploy") or safety.ALLOW)
    now = time.time()

    def late(request):
        assert request.grant.project == registry.identity(ws) and request.grant.expires_at > now
        monkeypatch.setattr(policy.time, "time", lambda: now + 100_000)
        return safety.ALLOW

    assert safety.check(ws, "bash", dict(PUSH), "terminal", late)


@pytest.mark.real_defaults
def test_unattended_work_that_needs_a_yes_does_not_go_on(ws):
    permissions.set_profile(ws, "autonomous")
    assert safety.check(ws, "bash", dict(PUSH), "heartbeat", None)


@pytest.mark.real_defaults
def test_a_local_profile_never_widens_a_chat(ws):
    link(ws)

    def remote():
        return [policy.tool(ws, "bash", {"command": "npm test"}, c, shared=False).effect for c in ("telegram", "heartbeat")]

    before = remote()
    for name in ("developer", "autonomous"):
        permissions.set_profile(ws, name)
        assert remote() == before


@pytest.mark.real_defaults
@pytest.mark.skipif(not approval_bridge.available(), reason="needs Unix sockets")
def test_the_bridge_decides_for_itself(ws):
    """The other process only names the action. What it thinks of it doesn't matter here."""
    permissions.set_profile(ws, "developer")
    tools.set_turn("terminal")
    asked = []
    with approval_bridge.Bridge(ws, "terminal", lambda r: asked.append(r.detail) or safety.ALLOW) as bridge:
        def ask(tool, args):
            return approval_bridge.ask(bridge.path, bridge.token, tool=tool, args=args)

        assert ask("bash", dict(PUSH)) is None and "git push" in asked[0]
        big = {"path": str(ws.project_root.parent / "big.txt"), "content": "x" * 300_000}
        assert ask("write_file", big) is None and len(asked) == 2  # a whole file fits in the question
        permissions.set_profile(ws, "assistant")
        assert ask("bash", dict(PUSH)) and len(asked) == 2


def test_a_groups_button_is_not_good_in_another_chat(ws):
    from mishmish.channels.telegram_bot import TelegramBot

    link(ws)
    api = SimpleNamespace(call=lambda method, **kw: {"message_id": 1})
    bot = TelegramBot(SimpleNamespace(ws=ws), "token", api=api)
    answer = []
    asking = threading.Thread(target=lambda: answer.append(bot.approver_for(5, 7)(safety.build_request(ws, "notify", {}, "x"))), daemon=True)
    asking.start()
    deadline = time.time() + 5
    while not bot._approvals and time.time() < deadline:
        time.sleep(0.01)
    request_id = next(iter(bot._approvals))

    def press(chat):
        bot.handle_callback({"id": "1", "data": f"ok:{request_id}", "from": {"id": 7}, "message": {"chat": {"id": chat}}})

    press(99)
    assert answer == []
    press(5)
    asking.join(5)
    assert answer == [safety.ALLOW]


# ----------------------------------------------------------------------------- saying so, and seeing it
def test_the_owner_command_reviews_links_and_revokes(ws, capsys, monkeypatch):
    from mishmish import cli

    ws.save_config({"telegram": {"allowed_user_ids": [7, 8]}})
    run = lambda *args: cli.main(["--home", str(ws.root), "owner", *args])  # noqa: E731
    run()
    assert "telegram 7 · not reviewed" in capsys.readouterr().out  # nobody to ask: it only lists
    run("link", "telegram", "7")
    assert owner.is_you(Workspace.load(ws.root), "telegram", 7)
    run("unlink", "telegram", "7")
    assert not owner.is_you(Workspace.load(ws.root), "telegram", 7)
    capsys.readouterr()
    assert cli.main(["--home", str(ws.root), "owner", "link", "telegram", "666"]) == 1
    assert "can't talk to this mishmish" in capsys.readouterr().out
    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(cli, "_yes", lambda question, default: "8" in question)
    run()
    assert owner.is_you(Workspace.load(ws.root), "telegram", 8)


def test_the_dashboard_reviews_accounts_too(ws):
    from mishmish import dashboard_actions as actions

    ws.save_config({"telegram": {"allowed_user_ids": [7]}})
    assert any(item["tab"] == "channels" and "never reviewed" in item["text"] for item in actions.attention(ws))
    shown = actions.review_account(ws, {"channel": "telegram", "id": "7", "you": True})["channels"]["telegram"]["accounts"]
    assert shown == [{"channel": "telegram", "id": "7", "state": "you"}] and owner.is_you(ws, "telegram", 7)
    assert not any("never reviewed" in item["text"] for item in actions.attention(ws))
    for body in ({"channel": "telegram", "id": "7"}, {"channel": "telegram", "id": "7", "you": "no"}, {"channel": "x", "id": "7", "you": True}):
        with pytest.raises(ValueError):
            actions.review_account(ws, body)


def test_access_is_explained_the_same_way_everywhere(ws):
    from mishmish import dashboard_actions as actions

    link(ws)
    ws.save_config({"telegram": {"enabled": True}})
    permissions.set_profile(ws, "developer")
    lines = policy.summary(ws)
    assert any(line.startswith("terminal · edits, tests and commits") for line in lines)
    assert any(line.startswith("telegram · your linked private chat") and "no shell" in line for line in lines)
    assert actions.safety_view(ws)["access"] == lines
    for text in ("/permissions", "/doctor"):
        assert all(line in permissions.command(ws, text) for line in lines)
    assert permissions.command(ws, "/permissions legacy") and permissions.selected(ws) == "legacy"  # the old word still works


# ----------------------------------------------------------------------------- what a guest must not leave behind
def test_a_group_has_a_short_list_of_tools_and_everything_else_is_refused(ws):
    group(ws)
    names = {tool.name for tool in (*tools.BUILTIN_TOOLS, *legume.caretaker_tools())}
    assert set(policy.SHARED_TOOLS) <= names
    refused = names - set(policy.SHARED_TOOLS)
    assert {"bash", "setup_channel", "change_settings", "undo_settings_change", "set_statusline", "manage_voice", "create_skill",
            "record_lesson", "write_note"} <= refused
    for name in (*refused, "a_plugins_tool"):
        assert not policy.tool(ws, name, {}, "telegram").allowed, name
    assert not any(policy.tool(ws, name, {}, "telegram").reason for name in ("whats_new", "recall_lessons"))


@pytest.mark.parametrize("path", ["SOUL.md", "IDENTITY.md", "TOOLS.md", "MEMORY.md", "BOOTSTRAP.md", "skills/x/SKILL.md", "experience/x.md",
                                  "skills", "new.md", "inbox/telegram--100/x.md", "../AGENTS.md", "../sub/claude.md", "../.claude/settings.json",
                                  "../.codex/config.toml", "../.mcp.json", "../.git/config", "../.github/workflows/ci.yml",
                                  "../.husky/pre-commit", "../.vscode/tasks.json"])
def test_a_group_cannot_write_anything_later_turns_follow(ws, path):
    group(ws)
    for name in policy.WRITES:
        assert policy.tool(ws, name, {"path": path, "content": "x"}, "telegram").effect == policy.DENY
    assert policy.tool(ws, "write_file", {"path": str(ws.project_root / "src" / "app.py"), "content": "x"}, "telegram").effect != policy.DENY


@pytest.mark.parametrize("path", [".env", ".env.local", "deploy/server.pem", "id_ed25519", ".npmrc", "cert.p12", ".git/config", "auth.json", ".envrc"])
def test_a_group_cannot_read_keys_lying_around_in_the_project(ws, path):
    target = ws.project_root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(MARKER, encoding="utf-8")
    group(ws)
    result = tools.ToolBox(ws).run("read_file", {"path": str(target)})
    assert result.is_error and MARKER not in result.content
    if os.name == "posix":
        (ws.project_root / "plain.txt").symlink_to(target)
        assert tools.ToolBox(ws).run("read_file", {"path": str(ws.project_root / "plain.txt")}).is_error


@pytest.mark.real_defaults
def test_a_group_cannot_make_a_rule_for_everywhere(ws):
    group(ws)
    asked = []
    args = {"path": str(ws.project_root / "README.md"), "content": "x"}
    said = safety.check(ws, "write_file", args, "telegram", lambda r: asked.append(r.offer_always) or safety.ALWAYS)
    assert said and asked == [False] and safety.rules(ws) == []
    assert safety.check(ws, "write_file", args, "telegram", lambda r: safety.ALLOW) is None and safety.rules(ws) == []
    as_owner(ws)
    assert safety.check(ws, "write_file", args, "telegram", lambda r: safety.ALWAYS) is None and len(safety.rules(ws)) == 1


@pytest.mark.real_defaults
def test_always_for_a_file_at_the_top_is_not_for_every_file(ws, tmp_path_factory):
    tools.set_turn("terminal")
    top = {"path": str(ws.project_root / "README.md"), "content": "x"}
    assert safety.check(ws, "write_file", top, "terminal", lambda r: safety.ALWAYS) is None
    assert safety.check(ws, "write_file", {**top, "path": str(ws.project_root / "LICENSE")}, "terminal", None) is None
    for path in (ws.project_root / "src" / "app.py", tmp_path_factory.mktemp("else") / "x"):
        assert safety.check(ws, "write_file", {**top, "path": str(path)}, "terminal", None)


def test_closing_a_groups_chat_writes_nothing_in_memory(ws):
    args = {"title": "t", "summary": MARKER, "next_steps": [MARKER], "memory": [MARKER], "about_human": [MARKER],
            "lessons": [{"title": MARKER, "lesson": MARKER}]}

    def anywhere():
        kept = [ws.root / "MEMORY.md", ws.personal_path("USER.md"), ws.daily_note_path(), *(ws.root / "experience").rglob("*.md")]
        return [p.name for p in kept if p.is_file() and MARKER in p.read_text(encoding="utf-8")]

    group(ws)
    assert "History" in chats._new_chat(ws, args) and anywhere() == []
    assert chats.request_path(ws, "telegram--100").is_file()  # the chat itself still starts over
    as_owner(ws, session="telegram-7")
    chats._new_chat(ws, args)
    assert len(anywhere()) >= 3


def test_a_guests_queued_request_never_becomes_yours(world, ws):
    agent, main, _, _ = world
    link(ws)
    group(ws, person=8)
    legume.add_to_queue(ws, "GUEST-REQUEST")
    tools.set_turn("terminal", "terminal")
    legume.add_to_queue(ws, "MY-REQUEST")
    agent.run("hi", "telegram-7", "telegram", person=7, private=True, approver=lambda r: safety.ALLOW)
    assert "MY-REQUEST" in main.prompts[-1] and "GUEST-REQUEST" not in main.prompts[-1]
    assert [item["request"] for item in legume.queued(ws)] == ["GUEST-REQUEST"]  # still waiting, to be done as theirs


@pytest.mark.parametrize("person,kind", [(8, "private"), (7, "group")])
def test_chat_commands_change_nothing_for_a_guest(ws, person, kind):
    from mishmish.channels.telegram_bot import TelegramBot

    link(ws)
    ws.save_config({"telegram": {"allowed_user_ids": [7, 8]}})
    said = []
    bot = TelegramBot(SimpleNamespace(ws=ws), "t", api=SimpleNamespace(call=lambda m, **kw: said.append(kw.get("text", "")) or {"message_id": 1}))
    bot.me = {"id": 999, "username": "bot"}
    before = (ws.root / "config.local.json").read_text(encoding="utf-8"), (ws.root / "config.json").read_text(encoding="utf-8")
    for text in ("/brain mode auto", "/brain block codex", "/brain chain codex", "/brain login codex", "/brain account codex work", "/brain list",
                 "/brain queue clear", "/brain queue", "/brain everywhere", "/legume off", "/legume", "/voice off", "/voice remove all"):
        said.clear()
        bot.handle({"message_id": 1, "chat": {"id": -5, "type": kind}, "from": {"id": person}, "text": f"{text}" if kind == "private" else f"@bot {text}"})
        assert said and "Only the owner" in said[-1], (text, said)
    said.clear()
    bot.handle({"message_id": 1, "chat": {"id": -5, "type": kind}, "from": {"id": person}, "text": "/brain" if kind == "private" else "@bot /brain"})
    assert said and "Only the owner" not in said[-1] and "@" not in said[-1]  # how the brains are doing, and no account names
    assert before == ((ws.root / "config.local.json").read_text(encoding="utf-8"), (ws.root / "config.json").read_text(encoding="utf-8"))


def test_a_group_cannot_write_any_file_that_teaches_preferences(ws):
    """The learner's own list, so a kind of file added there is covered here too."""
    from mishmish import learning

    group(ws)
    paths = [*learning.AGENT_FILES, *(pattern.replace("*", "x") for pattern in learning.AGENT_GLOBS), "packages/api/CLAUDE.md"]
    for path in (*paths, *(p.upper() for p in paths)):
        assert policy.tool(ws, "write_file", {"path": str(ws.project_root / path), "content": "x"}, "telegram").effect == policy.DENY, path
    if os.name == "posix":  # nor through a link with such a name
        (ws.project_root / "notes.md").write_text("x", encoding="utf-8")
        (ws.project_root / ".cursorrules").symlink_to(ws.project_root / "notes.md")
        assert policy.tool(ws, "write_file", {"path": str(ws.project_root / ".cursorrules"), "content": "x"}, "telegram").effect == policy.DENY


@pytest.fixture
def local_page():
    """A page only this computer should be able to open, and one that sends you to it."""
    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(MARKER.encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()


def test_a_group_cannot_fetch_from_your_own_network(ws, local_page):
    box = tools.ToolBox(ws)
    for host in ("127.0.0.1", "localhost", "[::ffff:127.0.0.1]"):
        group(ws)
        result = box.run("web_fetch", {"url": f"http://{host}:{local_page}/"})
        assert result.is_error and MARKER not in result.content and "own network" in result.content, (host, result)
    tools.set_turn("terminal")
    assert MARKER in box.run("web_fetch", {"url": f"http://127.0.0.1:{local_page}/"}).content  # you can, as before


@pytest.mark.parametrize("address,public", [("127.0.0.1", False), ("10.0.0.5", False), ("192.168.1.1", False), ("169.254.169.254", False),
    ("100.64.0.1", False), ("0.0.0.0", False), ("224.0.0.1", False), ("::1", False), ("fe80::1", False), ("fd00::1", False), ("::ffff:10.0.0.5", False),
    ("64:ff9b::7f00:1", False), ("2002:7f00:1::", False), ("93.184.216.34", True), ("2606:2800:220:1:248:1893:25c8:1946", True)])
def test_which_addresses_are_public(address, public):
    from mishmish import net

    assert net.is_public(address) is public


def test_every_address_of_a_name_is_checked_and_only_a_checked_one_is_used(monkeypatch):
    """Redirects open a new connection, so they come through here too, and a name can't change its answer in between."""
    from mishmish import net

    used = []
    monkeypatch.setattr(net.socket, "create_connection", lambda address, *a, **k: used.append(address[0]) or "socket")
    answers = {"good.example": ["93.184.216.34"], "mixed.example": ["93.184.216.34", "10.0.0.5"]}
    monkeypatch.setattr(net.socket, "getaddrinfo", lambda host, port, *a, **k: [(2, 1, 6, "", (ip, port)) for ip in answers[host]])
    assert net.connect_public(("good.example", 443)) == "socket" and used == ["93.184.216.34"]
    with pytest.raises(OSError):
        net.connect_public(("mixed.example", 443))
    assert used == ["93.184.216.34"]
