"""Talking to the mishmish while it works: messages sent mid-run are read at its next step."""

import threading

from mishmish.agent import STEER_NOTE, STOPPED, Agent
from mishmish.providers.base import Provider, Step, ToolCall


class Scripted(Provider):
    """Claude-style history. Runs `tool_rounds` tool calls, then answers. `on_tool` runs while a tool is 'working'."""

    name = "anthropic"

    def __init__(self, tool_rounds=2, on_tool=None):
        self.rounds, self.on_tool, self.calls, self.seen = tool_rounds, on_tool, 0, []

    def add_user_message(self, messages, text):
        messages.append({"role": "user", "content": text})

    def step(self, system, messages, tools):
        self.calls += 1
        self.seen.append([m["content"] for m in messages if m["role"] == "user" and isinstance(m["content"], str)])
        if self.calls <= self.rounds:
            block = {"type": "tool_use", "id": f"t{self.calls}", "name": "bash", "input": {"command": "true"}}
            messages.append({"role": "assistant", "content": [block]})
            return Step("", [ToolCall(block["id"], "bash", block["input"])], done=False)
        messages.append({"role": "assistant", "content": [{"type": "text", "text": "done"}]})
        return Step("done", done=True)

    def add_tool_results(self, messages, results):
        if self.on_tool:
            self.on_tool()
        messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": c.id, "content": r.content} for c, r in results]})

    def pending_tool_calls(self, messages):
        return []


def test_steer_with_nothing_running_returns_false(ws):
    agent = Agent(ws, provider=Scripted())
    assert agent.steer("terminal", "hello") is False
    assert agent.cancel("terminal") is False


def test_message_sent_mid_run_is_read_at_the_next_step(ws):
    holder = {}
    provider = Scripted(tool_rounds=2, on_tool=lambda: holder["agent"].steer("terminal", "use tabs, not spaces") if provider.calls == 1 else None)
    agent = holder["agent"] = Agent(ws, provider=provider)
    events = []
    reply = agent.run("write the file", on_event=events.append)
    assert reply == "done"
    second_call = provider.seen[1]
    assert STEER_NOTE + "use tabs, not spaces" in second_call  # read before the very next model call
    assert any(e.kind == "steer" and e.data["text"] == "use tabs, not spaces" for e in events)
    assert not agent.is_running("terminal")


def test_message_arriving_while_it_answers_gets_its_own_answer(ws):
    holder = {}

    class LateProvider(Scripted):
        def step(self, system, messages, tools):
            step = super().step(system, messages, tools)
            if step.done and self.calls == 1:
                holder["agent"].steer("terminal", "one more thing")  # lands just as it finishes answering
            return step

    provider = LateProvider(tool_rounds=0)
    agent = holder["agent"] = Agent(ws, provider=provider)
    agent.run("hi")
    assert provider.calls == 2  # it did not drop the message: it went around once more
    assert STEER_NOTE + "one more thing" in provider.seen[1]


def test_cancel_stops_after_the_current_step(ws):
    holder = {}
    provider = Scripted(tool_rounds=5, on_tool=lambda: holder["agent"].cancel("terminal"))
    agent = holder["agent"] = Agent(ws, provider=provider)
    reply = agent.run("go")
    assert reply == STOPPED and provider.calls == 1
    assert not agent.is_running("terminal")
    provider.on_tool, provider.rounds = None, 0
    assert agent.run("again") == "done"  # the cancel flag doesn't leak into the next turn


def test_messages_are_session_scoped(ws):
    holder = {}
    provider = Scripted(tool_rounds=1, on_tool=lambda: holder["other"].append(holder["agent"].steer("telegram-1", "x")))
    agent = holder["agent"] = Agent(ws, provider=provider)
    holder["other"] = []
    agent.run("go", session_id="terminal")
    assert holder["other"] == [False]  # a different chat's message is not pushed into this run


def test_leftover_steering_never_leaks_into_the_next_turn(ws):
    holder = {}

    def cancel_and_add():
        holder["agent"].cancel("terminal")
        holder["agent"].steer("terminal", "late")

    provider = Scripted(tool_rounds=1, on_tool=cancel_and_add)
    agent = holder["agent"] = Agent(ws, provider=provider)
    agent.run("go")  # stopped before it could read "late"
    provider.on_tool, provider.rounds = None, 0
    agent.run("next")
    assert not any("late" in str(item) for item in provider.seen[-1])


def test_second_message_waits_when_nothing_is_running_but_run_is_serialized(ws):
    agent = Agent(ws, provider=Scripted(tool_rounds=0))
    results = []
    threads = [threading.Thread(target=lambda: results.append(agent.run("hi"))) for _ in range(3)]
    [t.start() for t in threads]
    [t.join(5) for t in threads]
    assert results == ["done"] * 3


def test_a_note_typed_during_an_allow_question_is_not_swallowed_as_the_answer():
    import threading

    from mishmish.channels.terminal import _Live, _Questions

    questions = _Questions(_Live())
    got = []
    t = threading.Thread(target=lambda: got.append(questions.ask("Allow? ")), daemon=True)
    t.start()
    while questions._waiting is None:
        pass
    assert questions.offer("also use tabs") is False  # a note, not an answer
    assert questions.offer("y") is True
    t.join(2)
    assert got == ["y"] and questions.offer("y") is False  # nobody is waiting any more
