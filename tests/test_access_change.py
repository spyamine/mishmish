"""What was said while a chat was yours stays yours: it never comes back into a prompt once other people can read that chat.

Every conversation is read by one audience for its whole life. When that changes, the old one goes to History as it was and a
new one starts. Approvals of tracked work are tied to the attempt that asked. Fakes and temporary projects only.
"""

import json
import types

import pytest

from conftest import as_owner, link
from mishmish import approval_bridge, chats, delegate, execution, experience, handoff, history_review, learning, legume, owner, policy, registry, safety, tasks, tools, work_view
from mishmish.agent import Agent
from mishmish.failures import BrainFailure
from mishmish.mcp_server import MCPServer
from mishmish.workspace import Workspace
from mishmish.work_service import WorkRequest, WorkService

from test_brain_survival import FakeBackend
from test_chats import Script
from test_delegation import Helper, _committed_project, world  # noqa: F401  (world is a fixture)
from test_learning import SPEC, Scripted, factory

SECRET = "MARKER-51c9-said-in-private"
CHAT = "telegram-7"
ME = {"person": 7, "private": True}


@pytest.fixture(autouse=True)
def born(ws):
    (ws.root / "BOOTSTRAP.md").unlink(missing_ok=True)
    link(ws)


def revoke(ws):
    owner.unlink(Workspace.load(ws.root), "telegram", 7)  # `mishmish owner unlink` in another window


def say(agent, text, **more):
    return agent.run(text, CHAT, "telegram", **{**ME, **more})


def everything(brain, ws):
    """All a brain was given, its instructions included."""
    return "\n".join(brain.prompts) + ws.system_prompt("telegram")


# ----------------------------------------------------------------------------- one conversation, one audience
def test_the_old_chat_does_not_come_back_in_a_handoff_note(world, ws):
    agent, main, _, _ = world
    say(agent, f"remember {SECRET}")
    agent.sessions.update_meta(CHAT, last_words={"brain": "claude_code", "text": SECRET})
    revoke(ws)
    main.prompts.clear()
    reply = say(agent, "what did we talk about?")
    assert main.prompts and SECRET not in everything(main, ws) + reply
    assert SECRET not in json.dumps(handoff.entries(ws, CHAT)) + json.dumps(agent.sessions.meta(CHAT))


def test_stored_messages_do_not_come_back_for_a_brain_we_call_step_by_step(ws):
    heard = []

    class Listens(Script):
        def step(self, system, messages, tool_list):
            heard.append(json.dumps(messages) + system)
            return super().step(system, messages, tool_list)

    agent = Agent(ws, provider=Listens([]))
    say(agent, f"remember {SECRET}")
    say(agent, "still there?")
    assert SECRET in heard[-1]  # your own chat goes on as before
    revoke(ws)
    say(agent, "what did we talk about?")
    assert SECRET not in heard[-1] and "what did we talk about?" in heard[-1]


def test_the_old_chat_is_kept_for_you_and_only_you(world, ws):
    agent, _, _, _ = world
    say(agent, f"remember {SECRET}")
    revoke(ws)
    say(agent, "hello")
    [kept] = chats.history(ws)
    assert kept["access"] == policy.OWNER and SECRET in json.dumps(chats.view(ws, kept["id"]))
    box = tools.ToolBox(ws)
    tools.set_turn("telegram", CHAT, None, 7, True)
    for args in ({}, {"query": "remember"}, {"id": kept["id"]}):
        assert SECRET not in box.run("recall_chats", args).content
    tools.set_turn("terminal", "terminal")
    assert SECRET in box.run("recall_chats", {"id": kept["id"]}).content


def test_a_guests_own_old_chats_stay_theirs(world, ws):
    agent, _, _, _ = world
    revoke(ws)
    say(agent, "guest words one")
    agent.new_chat(CHAT)
    tools.set_turn("telegram", CHAT, None, 7, True)
    assert "guest words one" in tools.ToolBox(ws).run("recall_chats", {"query": "guest"}).content


def test_linking_again_starts_fresh_and_each_chat_keeps_its_own_readers(world, ws):
    agent, main, _, _ = world
    say(agent, f"remember {SECRET}")
    revoke(ws)
    say(agent, "guest words")
    link(ws)
    say(agent, "me again")
    assert sorted(m["access"] for m in chats.history(ws)) == [policy.OWNER, policy.SHARED]
    assert "guest words" not in main.prompts[-1]


@pytest.mark.parametrize("session,private", [(CHAT, True), ("telegram--100", False)])
def test_a_chat_from_before_this_existed_counts_as_private(world, ws, session, private):
    """Nothing says who could read it, so nobody else gets it."""
    agent, main, _, _ = world
    handoff.append(ws, session, "user", SECRET)
    handoff.append(ws, session, "assistant", SECRET, "claude_code")
    revoke(ws)
    agent.run("hi", session, "telegram", person=7, private=private)
    assert SECRET not in "".join(main.prompts)
    tools.set_turn("telegram", session, None, 7, private)
    assert SECRET not in tools.ToolBox(ws).run("recall_chats", {}).content
    assert SECRET in json.dumps([chats.view(ws, m["id"]) for m in chats.history(ws)])  # not lost


def test_your_own_chats_from_before_this_existed_go_on(world, ws):
    agent, main, _, _ = world
    for session, channel in (("terminal", "terminal"), (CHAT, "telegram")):
        handoff.append(ws, session, "user", "from last week")
        handoff.append(ws, session, "assistant", "sure", "claude_code")
        agent.run("go on", session, channel, **(ME if channel == "telegram" else {}))
        assert "from last week" in main.prompts[-1]
    assert chats.history(ws) == []


def test_a_damaged_record_is_not_shown_to_others(world, ws):
    agent, main, _, _ = world
    say(agent, f"remember {SECRET}")
    (ws.sessions_dir / f"{CHAT}.json").write_text("{not json", encoding="utf-8")
    revoke(ws)
    say(agent, "hi")
    assert SECRET not in main.prompts[-1]


def test_if_the_old_chat_cannot_be_put_away_nothing_is_asked(world, ws, monkeypatch):
    agent, main, _, _ = world
    say(agent, f"remember {SECRET}")
    revoke(ws)
    main.prompts.clear()

    def full(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(chats, "archive", full)
    with pytest.raises(OSError):
        say(agent, "hi")
    assert main.prompts == []


def test_one_off_work_follows_the_same_rule(world, ws):
    agent, main, helper, _ = world
    say(agent, f"remember {SECRET}")
    revoke(ws)
    main.prompts.clear()
    agent.delegate_command("once", "claude_code tidy up", CHAT, "telegram", **ME)
    assert helper.prompts and SECRET not in "".join(main.prompts + helper.prompts)


def test_a_proposal_left_from_your_chat_is_dropped(world, ws):
    agent, _, helper, _ = world
    say(agent, "hi")
    delegate._proposal_path(ws, CHAT).write_text(json.dumps({"program": "claude_code", "task": SECRET}), encoding="utf-8")
    chats.request_path(ws, CHAT).write_text(json.dumps({"title": SECRET, "summary": SECRET}), encoding="utf-8")
    revoke(ws)
    asked = []
    say(agent, "hi", approver=lambda r: asked.append(r.detail) or safety.ALLOW)
    assert not any(SECRET in text for text in asked) and helper.prompts == []
    assert not any(SECRET in json.dumps(m) for m in chats.history(ws) if m.get("access") == policy.SHARED)


# ----------------------------------------------------------------------------- while a turn runs
def test_revoking_during_a_turn_stops_it_before_the_next_brain(world, ws):
    agent, main, _, _ = world
    claude = agent.router.factory(ws, types.SimpleNamespace(name="claude_code"))

    def out(prompt, state, channel, emit):
        revoke(ws)
        raise BrainFailure("limit", "out of quota")

    main.run_turn = out
    reply = say(agent, f"remember {SECRET}")
    assert claude.prompts == [] and SECRET not in reply and "Who can read this chat changed" in reply


def test_revoking_during_a_turn_stops_the_step_by_step_loop_and_its_reply(ws):
    steps = []

    class Revokes(Script):
        def step(self, system, messages, tool_list):
            steps.append(json.dumps(messages))
            revoke(ws)
            return super().step(system, messages, tool_list)

    agent = Agent(ws, provider=Revokes([{"name": "list_dir", "input": {"path": "."}}, SECRET]))
    assert SECRET not in say(agent, "hi") and len(steps) == 1
    agent = Agent(ws, provider=Revokes([SECRET]))
    link(ws)
    assert SECRET not in say(agent, "hi")


def test_a_message_sent_after_revoking_does_not_join_the_running_turn(world, ws):
    agent, main, _, _ = world
    joined = []

    def busy(prompt, state, channel, emit):
        if joined:
            return "ok"
        joined.append(agent.steer(CHAT, "one more thing"))
        revoke(ws)
        joined.append(agent.steer(CHAT, "from a guest"))
        return "ok"

    main.run_turn = busy
    say(agent, "hi")
    assert joined == [True, False]


def test_an_account_linked_during_a_turn_gets_nothing_private_into_it(world, ws):
    agent, main, _, _ = world
    experience.record(ws, "deploy secret sauce", SECRET, private=True)
    revoke(ws)
    ws.reload()
    results = []

    def links(prompt, state, channel, emit):
        link(ws)
        results.append(tools.ToolBox(ws).run("recall_lessons", {"query": "deploy secret sauce"}))
        return "ok"

    main.run_turn = links
    say(agent, "hi")
    assert results[0].is_error and SECRET not in results[0].content


def test_the_other_process_notices_too(ws, monkeypatch):
    experience.record(ws, "deploy secret sauce", SECRET, private=True)
    monkeypatch.setenv("MISHMISH_PERSON", "7")
    monkeypatch.setenv("MISHMISH_PRIVATE", "1")
    monkeypatch.setenv("MISHMISH_ACCESS", policy.SHARED)  # what the turn started with
    reply = MCPServer(ws, "telegram")._dispatch("tools/call", {"name": "recall_lessons", "arguments": {"query": "deploy sauce"}})
    assert reply["isError"] and SECRET not in reply["content"][0]["text"]


def test_a_tracked_tasks_result_is_not_told_to_an_account_revoked_meanwhile(world, ws):
    agent, _, _, _ = world
    _committed_project(ws)

    class Revokes(Helper):
        def run_turn(self, prompt, state, channel, emit):
            revoke(ws)
            return SECRET

    agent.helper_factory = lambda *_: Revokes()
    assert SECRET not in agent.delegate_command("claude_code", "look into it", CHAT, "telegram", **ME)
    [task] = tasks.Tasks(ws).summaries()
    assert SECRET in work_view.status(tasks.Tasks(ws), task["id"])  # you still find it here


# ----------------------------------------------------------------------------- what waits, what is learned
def test_what_you_queued_in_private_waits_for_you(world, ws):
    agent, main, _, _ = world
    as_owner(ws, session=CHAT)
    legume.add_to_queue(ws, SECRET)
    revoke(ws)
    tools.set_turn("telegram", CHAT, None, 7, True)
    legume.add_to_queue(ws, "a guest's request")
    assert SECRET not in legume._show_queue(ws, {}) and "a guest's request" in legume._show_queue(ws, {})
    asked = []
    say(agent, "hi", approver=lambda r: asked.append(r.detail) or safety.DENY)
    assert not any(SECRET in text for text in asked)
    legume.finish_queue(agent, lambda text: None)
    assert SECRET not in "".join(main.prompts) and "a guest's request" in "".join(main.prompts)
    assert [item["request"] for item in legume.queued(ws)] == [SECRET]
    agent.run("hi", approver=lambda r: safety.ALLOW)
    assert SECRET in main.prompts[-1]  # at your computer it can still be finished


def test_a_queue_that_could_not_be_finished_keeps_who_asked(world, ws):
    agent, _, _, _ = world
    as_owner(ws, session=CHAT)
    legume.add_to_queue(ws, SECRET)
    before = legume.queued(ws)

    def fails(*args, **kwargs):
        raise RuntimeError("no brain")

    agent.run = fails
    legume.finish_queue(agent, lambda text: None)
    [after] = legume.queued(ws)
    assert after.pop("attempt") == 1
    assert after.pop("interrupted") is True  # it may be partly done, so it waits for your review
    assert [after] == before


def test_learning_never_mixes_the_two(world, ws):
    """What guests said isn't about you, and what was learned from you isn't announced to them."""
    agent, _, _, _ = world
    say(agent, f"my words {SECRET}")
    revoke(ws)
    say(agent, "I prefer guest things")
    agent.new_chat(CHAT)
    say(agent, "I prefer guest things, live")
    for windows in (learning.history(ws), history_review.windows(ws)):
        assert "guest things" not in json.dumps(windows)
    assert SECRET in json.dumps(history_review.windows(ws))


def test_chat_app_records_that_do_not_say_who_wrote_them_teach_nothing(ws):
    for session in ("telegram--100", "discord-5", "terminal"):
        for archived in (True, False):
            handoff.append(ws, session, "user", f"I prefer {session}")
            handoff.append(ws, session, "assistant", "ok", "codex")
            if archived:
                (chats.archive_dir(ws) / chats.archive(ws, session) / "meta.json").unlink()
    for windows in (learning.history(ws), history_review.windows(ws)):
        assert "telegram--100" not in json.dumps(windows) and "discord-5" not in json.dumps(windows) and "prefer terminal" in json.dumps(windows)


def test_a_look_back_that_ends_after_revoking_says_nothing(world, ws):
    agent, _, _, _ = world
    handoff.append(ws, CHAT, "user", "I prefer short answers")
    handoff.append(ws, CHAT, "assistant", "ok", "codex")
    tools.set_turn("telegram", CHAT, None, 7, True)

    class Slow(Scripted):
        def run_turn(self, *args):
            revoke(ws)
            return super().run_turn(*args)

    agent.learning_factory = factory(Slow())
    said = []
    agent._look_back(types.SimpleNamespace(spec=SPEC), CHAT, "telegram", said.append)
    agent.wait_for_learning()
    assert said == [] and learning.preferences(ws)


def test_picking_up_a_guests_chat_makes_it_yours_without_learning_from_it(world, ws):
    agent, main, _, _ = world
    revoke(ws)
    say(agent, "I prefer guest things")
    agent.new_chat(CHAT)
    agent.resume_chat(chats.history(ws)[0]["id"], "terminal")
    main.prompts.clear()
    agent.run("what was this?", "terminal", "terminal")
    assert "guest things" in main.prompts[0]
    agent.new_chat("terminal")
    assert [m["access"] for m in chats.history(ws)] == [policy.OWNER]


def test_facts_saved_when_a_private_chat_closes_are_not_read_in_a_group(ws):
    as_owner(ws, session=CHAT)
    chats._new_chat(ws, {"title": "t", "summary": "s", "memory": [SECRET]})
    assert SECRET in ws.system_prompt("telegram") and SECRET not in (ws.root / "MEMORY.md").read_text(encoding="utf-8")
    revoke(ws)
    assert SECRET not in ws.system_prompt("telegram") + legume.system_prompt(ws, "telegram")


# ----------------------------------------------------------------------------- which attempt asked
PUSH = {"command": "git push"}  # decided on below, never run


def attempt(agent, ws, during):
    """Runs `during(channel)` inside a tracked attempt, where its worker would be working."""
    _committed_project(ws)

    class Works(Helper):
        def run_turn(self, prompt, state, channel, emit):
            during(channel)
            return "Done."

    agent.helper_factory = lambda *_: Works()
    agent.delegate_command("claude_code", "do it")
    [task] = tasks.Tasks(ws).summaries()
    return task["id"]


@pytest.mark.real_defaults
def test_a_yes_names_the_task_and_attempt_that_asked(world, ws):
    agent, _, _, _ = world
    grants, env = [], []

    def during(channel):
        env.append(tools.turn_env(channel))
        def decide(request):
            grant = request.grant
            grants.append(grant)
            reply = WorkService(ws).control(WorkRequest("approve", ws.root, "telegram", CHAT, True,
                task_id=grant.task, person="7", attempt=int(grant.attempt), approval_id=request.id, goal="yes"))
            assert reply.text().endswith("approved.")

        tools.RUNTIME.approval_notice = decide
        assert safety.check(ws, "write_file", {"path": str(ws.project_root / "tracked.txt")}, channel, None) is None

    task_id = attempt(agent, ws, during)
    run = tasks.Tasks(ws).get(task_id)[1]
    assert (grants[0].task, grants[0].attempt) == (task_id, str(run["number"]))
    sent = json.loads(env[0]["MISHMISH_EXECUTION"])
    assert (sent["task"], sent["attempt"]) == (task_id, str(run["number"]))
    assert tools.RUNTIME.task == ""  # and nothing after it is taken for that task


@pytest.mark.real_defaults
def test_a_yes_for_an_attempt_that_is_over_does_nothing(world, ws):
    agent, _, _, _ = world
    said = []

    def during(channel):
        def late(request):
            store = tasks.Tasks(ws)
            store.finish(int(request.grant.attempt), "stopped", "stopped elsewhere")

        tools.RUNTIME.approval_notice = late
        said.append(safety.check(ws, "write_file", {"path": str(ws.project_root / "tracked.txt")}, channel, None))

    attempt(agent, ws, during)
    assert said[0] and "attempt" in said[0]


@pytest.mark.real_defaults
def test_outside_tracked_work_a_yes_is_tied_to_the_turn(ws):
    grants = []
    for _ in range(2):
        tools.set_turn("terminal", "terminal")
        safety.check(ws, "bash", dict(PUSH), "terminal", lambda r: grants.append(r.grant) or safety.DENY)
    assert grants[0].task == "" and grants[0].attempt and grants[0].attempt != grants[1].attempt


@pytest.mark.real_defaults
@pytest.mark.skipif(not approval_bridge.available(), reason="needs Unix sockets")
def test_the_bridge_keeps_the_task_and_attempt(ws, monkeypatch):
    _committed_project(ws)
    store = tasks.Tasks(ws)
    task_id, _ = store.create("x")
    number, _, _ = store.claim(task_id, "codex", "default", None, "careful")
    execution.enter(execution.ExecutionContext(
        registry.identity(ws), "local", "", "terminal", "owner", "terminal", task_id, str(number), "worktree", str(store.prepare(store.get(task_id)[0])), "careful"))
    with approval_bridge.Bridge(ws, "terminal", lambda r: pytest.fail("tracked shell permission was requested")) as bridge:
        assert "tracked worker" in approval_bridge.ask(bridge.path, bridge.token, "git push")
    for name, value in tools.turn_env("terminal").items():
        monkeypatch.setenv(name, value)
    MCPServer(ws, "terminal")  # the other process
    assert (tools.RUNTIME.task, tools.RUNTIME.attempt) == (task_id, str(number))
