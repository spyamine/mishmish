"""A saved request never gets more rights than it was asked with, whatever was linked or changed since. Only the owner's own,
explicit yes gives it more. And none is lost on the way. Fakes and temporary projects only."""

import json

import pytest

from conftest import link
from mishmish import brain_cli, legume, owner, policy, safety, tools
from mishmish.failures import BrainFailure
from mishmish.workspace import Workspace

from test_chats import Script
from test_delegation import world  # noqa: F401  (a fixture)

CHAT = "telegram-7"
ME = {"person": 7, "private": True}
GUEST = "MARKER-asked-before-linking"
MINE = "MARKER-asked-by-me"


@pytest.fixture(autouse=True)
def born(ws):
    (ws.root / "BOOTSTRAP.md").unlink(missing_ok=True)
    ws.save_config({"telegram": {"allowed_user_ids": [7]}})


def ask_from_telegram(ws, text):
    tools.set_turn("telegram", CHAT, None, 7, True)
    legume.add_to_queue(ws, text)
    tools.set_turn(None)


def requests(ws):
    return [item["request"] for item in legume.queued(ws)]


def finish(agent):
    told = []
    legume.finish_queue(agent, told.append)
    return "\n".join(told)


def linked_after(ws):
    """The reported case: asked while unlinked, then the account is linked."""
    ask_from_telegram(ws, GUEST)
    assert legume.queued(ws)[0]["shared"] is True
    link(ws)
    ws.reload()


# ----------------------------------------------------------------------------- linking
def test_linking_does_not_turn_a_guests_request_into_yours(world, ws):
    agent, main, _, _ = world
    linked_after(ws)
    for turn in (("telegram", CHAT, None, 7, True), ("terminal", "terminal")):
        tools.set_turn(*turn)
        assert legume.queued_for_turn(ws) == []
    asked = []
    agent.run("hi", CHAT, "telegram", approver=lambda r: asked.append(r.detail) or safety.ALLOW, **ME)
    agent.run("hi", approver=lambda r: asked.append(r.detail) or safety.ALLOW)
    assert GUEST not in "".join(main.prompts + asked) and requests(ws) == [GUEST]


def test_finishing_the_queue_does_not_either(world, ws):
    agent, main, _, _ = world
    linked_after(ws)
    finish(agent)
    assert GUEST not in "".join(main.prompts) and requests(ws) == [GUEST]


def test_an_account_linked_in_another_window_changes_nothing(world, ws):
    """This process hasn't read the new link yet. The turn it starts will."""
    agent, main, _, _ = world
    ask_from_telegram(ws, GUEST)
    link(Workspace.load(ws.root))
    finish(agent)
    assert GUEST not in "".join(main.prompts) and requests(ws) == [GUEST]


def test_an_account_linked_just_as_the_turn_starts_changes_nothing(world, ws):
    agent, main, _, _ = world
    ask_from_telegram(ws, GUEST)
    run = agent.run

    def linked_first(*args, **kwargs):
        link(Workspace.load(ws.root))
        return run(*args, **kwargs)

    agent.run = linked_first
    said = finish(agent)
    assert GUEST not in "".join(main.prompts) and requests(ws) == [GUEST] and "Finished" not in said


def test_a_guest_who_is_still_a_guest_gets_theirs_as_before(world, ws):
    agent, main, _, _ = world
    ask_from_telegram(ws, GUEST)
    seen = []
    original = main.run_turn
    main.run_turn = lambda *a: seen.append(policy.shared_now(ws, "telegram")) or original(*a)
    assert "Finished" in finish(agent)
    assert seen == [True] and GUEST in "".join(main.prompts) and requests(ws) == []


# ----------------------------------------------------------------------------- unlinking
def test_unlinking_keeps_yours_away_from_the_guest_who_is_left(world, ws):
    agent, main, _, _ = world
    link(ws)
    ask_from_telegram(ws, MINE)
    owner.unlink(ws, "telegram", 7)
    finish(agent)
    agent.run("hi", CHAT, "telegram", approver=lambda r: safety.ALLOW, **ME)
    assert MINE not in "".join(main.prompts) and requests(ws) == [MINE]
    agent.run("hi", approver=lambda r: safety.ALLOW)
    assert MINE in main.prompts[-1] and requests(ws) == []


def test_unlinking_while_it_runs_keeps_the_request(world, ws):
    agent, main, _, _ = world
    link(ws)
    ask_from_telegram(ws, MINE)

    def unlinks(prompt, state, channel, emit):
        owner.unlink(Workspace.load(ws.root), "telegram", 7)
        return "done"

    main.run_turn = unlinks
    said = finish(agent)
    assert "Finished" not in said and requests(ws) == [MINE]
    main.run_turn = lambda *a: pytest.fail("it ran again by itself")
    finish(agent)  # it may have done part of it, so it isn't repeated without you
    assert requests(ws) == [MINE]


# ----------------------------------------------------------------------------- other permissions
def test_looser_settings_do_not_reach_what_was_saved_before(world, ws):
    agent, main, _, _ = world
    looser = [
        ({"safety": {"mode": "strict"}}, {"safety": {"mode": "free"}}),
        ({"safety": {"mode": "careful"}}, {"safety": {"rules": [{"tool": "bash", "prefix": "git push"}]}}),
        ({"safety": {"mode": "careful", "profile": "assistant"}}, {"safety": {"profile": "autonomous"}}),
        ({"codex": {"bypass_sandbox": False}}, {"codex": {"bypass_sandbox": True}}),
        ({"safety": {"reach": "project"}}, {"safety": {"reach": "everything"}}),
        ({"shell": {"cwd": "workspace"}}, {"shell": {"cwd": "project"}}),
        ({"codex": {"terminal_root": "workspace"}}, {"codex": {"terminal_root": "project"}}),
    ]
    for before, after in looser:
        legume.clear_queue(ws)
        main.prompts.clear()
        ws.save_config(before)
        legume.add_to_queue(ws, MINE, "terminal", "terminal")
        ws.save_config(after)
        finish(agent)
        assert MINE not in "".join(main.prompts) and requests(ws) == [MINE], after
        ws.save_config({"safety": {"mode": "free", "profile": "legacy", "rules": []}})


def test_stricter_settings_apply_to_what_was_saved_before(world, ws):
    agent, main, _, _ = world
    legume.add_to_queue(ws, MINE, "terminal", "terminal")
    ws.save_config({"safety": {"mode": "strict"}})
    seen = []
    original = main.run_turn
    main.run_turn = lambda *a: seen.append(safety.mode_for(ws, "terminal")) or original(*a)
    finish(agent)
    assert seen == ["strict"] and requests(ws) == []


def test_tools_stop_when_the_settings_get_looser_halfway(ws):
    now = policy.rights(ws, "terminal")
    tools.set_turn("terminal", "terminal")
    with policy.at_most(now) as limit:
        assert safety.check(ws, "list_dir", {"path": "."}, "terminal", None) is None
        env = tools.turn_env("terminal")
        ws.save_config({"safety": {"rules": [{"tool": "bash", "prefix": "git push"}]}})
        assert safety.check(ws, "list_dir", {"path": "."}, "terminal", None)
    assert limit.broken and safety.check(ws, "list_dir", {"path": "."}, "terminal", None) is None
    assert json.loads(env["MISHMISH_LIMIT"]) == sorted(now)  # the brain's own tool process is held to it too


def test_the_tool_process_is_held_to_it(ws, monkeypatch):
    from mishmish.mcp_server import MCPServer

    monkeypatch.setenv("MISHMISH_LIMIT", json.dumps([]))
    reply = MCPServer(ws, "terminal")._dispatch("tools/call", {"name": "recall_lessons", "arguments": {"query": "x"}})
    tools.RUNTIME.limit = None
    assert reply["isError"]


# ----------------------------------------------------------------------------- older entries
@pytest.mark.parametrize("old", [
    {"session": CHAT, "channel": "telegram"},
    {"session": CHAT, "channel": "telegram", "person": "7", "private": True},
    {"session": CHAT, "channel": "telegram", "person": "7", "private": True, "shared": True},
    {"session": CHAT, "channel": "telegram", "person": "7", "private": True, "shared": "false"},
    {},
])
def test_an_older_entry_that_may_be_a_guests_waits_for_your_yes(world, ws, old):
    agent, main, _, _ = world
    link(ws)
    (ws.root / "queue.jsonl").write_text(json.dumps({"ts": 1.0, "request": GUEST, **old}) + "\n", encoding="utf-8")
    finish(agent)
    for session, channel, who in ((CHAT, "telegram", ME), ("terminal", "terminal", {})):
        agent.run("hi", session, channel, approver=lambda r: safety.ALLOW, **who)
    assert GUEST not in "".join(main.prompts) and requests(ws) == [GUEST]


@pytest.mark.parametrize("old", [
    {"session": "terminal", "channel": "terminal"},
    {"session": CHAT, "channel": "telegram", "person": "7", "private": True, "shared": False},
])
def test_an_older_entry_of_yours_is_asked_about_and_never_run_by_itself(world, ws, old):
    agent, main, _, _ = world
    link(ws)
    (ws.root / "queue.jsonl").write_text(json.dumps({"ts": 1.0, "request": MINE, **old}) + "\n", encoding="utf-8")
    finish(agent)
    assert main.prompts == [] and requests(ws) == [MINE]
    asked = []
    agent.run("hi", approver=lambda r: asked.append(r.detail) or safety.ALLOW)
    assert MINE in asked[0] and MINE in main.prompts[-1] and requests(ws) == []


def test_a_line_that_cannot_be_read_is_kept(world, ws):
    agent, _, _, _ = world
    path = ws.root / "queue.jsonl"
    path.write_text('{"request": "cut off\n', encoding="utf-8")
    legume.add_to_queue(ws, MINE, "terminal", "terminal")
    finish(agent)
    assert requests(ws) == [] and "cut off" in path.read_text(encoding="utf-8")


# ----------------------------------------------------------------------------- adopting
def test_only_your_explicit_yes_gives_it_your_rights(world, ws):
    agent, main, _, _ = world
    linked_after(ws)
    shown = brain_cli.queue_text(ws)
    [item] = legume.queued(ws)
    assert GUEST in shown and f"queue adopt {legume.request_id(item)}" in shown and "wasn't linked" in shown
    for channel, person, private in (("telegram", 8, True), ("telegram", 7, False)):
        with pytest.raises(PermissionError):
            legume.adopt(ws, legume.request_id(item), channel=channel, session="x", person=person, private=private)
    with pytest.raises(ValueError):
        legume.adopt(ws, "nope")
    legume.adopt(ws, legume.request_id(item))
    [adopted] = legume.queued(ws)
    assert adopted["request"] == GUEST and adopted["shared"] is False and adopted["adopted"]["from"]["channel"] == "telegram"
    assert "Finished" in finish(agent)
    assert GUEST in "".join(main.prompts) and requests(ws) == []


def test_adopting_works_the_same_from_the_command_the_chat_and_the_page(ws):
    from mishmish import cli, dashboard_actions

    def saved():
        legume.clear_queue(ws)
        owner.unlink(ws, "telegram", 7)
        linked_after(ws)
        return legume.request_id(legume.queued(ws)[0])

    assert cli.main(["--home", str(ws.root), "brain", "queue", "adopt", saved()]) == 0
    assert legume.queued(Workspace.load(ws.root))[0]["shared"] is False
    tools.set_turn(None)
    assert "yours now" in brain_cli.chat_command(ws, f"/brain queue adopt {saved()}")
    assert "yours now" in dashboard_actions.brain_action(ws, "queue-adopt", {"id": saved()})["message"]


def test_the_owner_hears_that_something_waits(ws, monkeypatch):
    from test_legume_mode import Watched
    from mishmish import brains

    monkeypatch.setattr(legume, "brain_health", lambda w, spec, now=None: brains.Health("ready"))
    ws.save_config({"brains": {"legume": {"resume": "auto"}}})
    linked_after(ws)
    told, agent = [], Watched(ws)
    watcher = legume.Comeback(agent, told.append)
    assert watcher.check() == "told" and "/brain queue" in told[0] and GUEST not in told[0]
    assert watcher.check() is None and not agent.runs and requests(ws) == [GUEST]


# ----------------------------------------------------------------------------- interrupted
def test_a_crash_loses_nothing_and_repeats_nothing(world, ws, monkeypatch):
    agent, main, _, _ = world
    legume.add_to_queue(ws, MINE, "terminal", "terminal")
    during = []

    def killed(prompt, state, channel, emit):
        during.append((requests(ws), (ws.root / "queue.jsonl").read_text(encoding="utf-8")))
        return "done"

    main.run_turn = killed
    finish(agent)
    [(listed, on_disk)] = during
    assert listed == [] and MINE in on_disk  # nobody else takes it, and it is still written down
    entry = json.loads(on_disk)
    entry["run"]["pid"] = 2 ** 22 + 12345  # as a process that is gone would have left it
    (ws.root / "queue.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")
    assert requests(ws) == [MINE]
    main.run_turn = lambda *a: pytest.fail("it ran again by itself")
    finish(agent)
    assert requests(ws) == [MINE] and "stopped partway" in brain_cli.queue_text(ws)


def test_no_brain_to_finish_it_keeps_it(world, ws):
    agent, main, _, _ = world
    legume.add_to_queue(ws, MINE, "terminal", "terminal")

    def out(*args):
        raise BrainFailure("limit", "out of usage")

    for backend in world[1:]:
        if hasattr(backend, "run_turn"):
            backend.run_turn = out
    agent.router.choose = lambda turn: None
    said = finish(agent)
    assert "Finished" not in said and requests(ws) == [MINE]


def test_a_yes_in_the_chat_keeps_it_until_a_brain_answered(world, ws):
    agent, main, _, _ = world
    legume.add_to_queue(ws, MINE, "terminal", "terminal")
    choose, tries = agent.router.choose, []

    def once(turn):
        tries.append(1)
        return choose(turn) if len(tries) == 1 else None

    agent.router.choose = once

    def out(*args):
        raise BrainFailure("limit", "out of usage")

    main.run_turn = out
    agent.run("hi", approver=lambda r: safety.ALLOW)
    assert requests(ws) == [MINE]


def test_a_request_saved_while_the_queue_runs_is_kept(world, ws):
    agent, main, _, _ = world
    legume.add_to_queue(ws, MINE, "terminal", "terminal")

    def adds(prompt, state, channel, emit):
        legume.add_to_queue(ws, "another one", "terminal", "terminal")
        return "done"

    main.run_turn = adds
    finish(agent)
    assert requests(ws) == ["another one"]


def test_stopping_it_does_not_drop_it(world, ws):
    agent, main, _, _ = world
    for start in (lambda: finish(agent), lambda: agent.run("hi", approver=lambda r: safety.ALLOW)):
        legume.clear_queue(ws)
        legume.add_to_queue(ws, MINE, "terminal", "terminal")
        main.run_turn = lambda *a: agent.cancel("terminal") and "stopping"
        start()
        assert requests(ws) == [MINE] and legume.queued(ws)[0]["interrupted"]


def test_asking_to_finish_what_waits_for_your_yes_says_so(ws):
    from mishmish.dashboard import DashboardApp

    linked_after(ws)
    assert "adopt" in brain_cli.chat_command(ws, "/brain queue run")
    with pytest.raises(ValueError, match="yes"):
        DashboardApp(ws).finish_queue()


def test_what_you_take_on_cannot_redraw_your_terminal(ws):
    legume.add_to_queue(ws, "tidy up\x1b[2K\x1b[1A" + "x" * 300, "telegram--100", "telegram")
    said = legume.adopt(ws, legume.request_id(legume.queued(ws)[0]))
    assert "\x1b" not in said and "\\x1b[2K" in said and said.endswith("… (longer than shown)")
