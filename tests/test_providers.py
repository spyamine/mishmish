"""Provider adapters, exercised against fake SDK clients (no network)."""

from types import SimpleNamespace

from anthropic.types.beta import BetaMessage

from mishmish.agent import Agent
from mishmish.providers.anthropic_provider import AnthropicProvider
from mishmish.providers.openai_provider import OpenAIProvider
from mishmish.tools import ToolBox


# ----------------------------------------------------------------------------- anthropic fake
def _beta_message(content, stop_reason):
    return BetaMessage.model_validate({
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
        "content": content, "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    })


class FakeAnthropic:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        outer = self

        class _Stream:
            def __init__(self, resp):
                self.resp = resp

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def get_final_message(self):
                return self.resp

        class _Messages:
            def stream(self, **kwargs):
                outer.calls.append({**kwargs, "messages": [dict(m) for m in kwargs["messages"]]})
                return _Stream(outer.responses.pop(0))

        self.beta = SimpleNamespace(messages=_Messages())


def test_anthropic_tool_loop_and_request_shape(ws):
    fake = FakeAnthropic([
        _beta_message([
            {"type": "thinking", "thinking": "", "signature": "sig123"},
            {"type": "text", "text": "Let me look."},
            {"type": "tool_use", "id": "tu_1", "name": "bash", "input": {"command": "echo hi"}},
        ], "tool_use"),
        _beta_message([{"type": "text", "text": "It printed hi."}], "end_turn"),
    ])
    provider = AnthropicProvider("k", "claude-opus-5-5", options=ws.config["anthropic"], client=fake)
    events = []
    reply = Agent(ws, provider=provider).run("run echo", on_event=events.append)

    assert reply == "It printed hi."
    assert [e.kind for e in events] == ["text", "tool_call", "tool_result", "text"]
    first, second = fake.calls
    assert first["thinking"] == {"type": "adaptive"}
    assert first["output_config"] == {"effort": "high"}
    assert first["fallbacks"] == "default"
    assert set(first["betas"]) == {"compact-2026-01-12", "server-side-fallback-2026-07-01"}
    assert first["tools"][0].keys() == {"name", "description", "input_schema"}
    # thinking block is sent back verbatim (signature preserved), and tool results follow in one user turn
    assistant = second["messages"][1]
    assert assistant["content"][0] == {"type": "thinking", "thinking": "", "signature": "sig123"}
    results = second["messages"][2]
    assert results["role"] == "user" and results["content"][0]["tool_use_id"] == "tu_1"
    assert "hi" in results["content"][0]["content"]


def test_anthropic_refusal(ws):
    fake = FakeAnthropic([_beta_message([], "refusal")])
    provider = AnthropicProvider("k", "m", options={}, client=fake)
    assert "declined" in Agent(ws, provider=provider).run("hmm")


def test_anthropic_repairs_interrupted_turn(ws):
    provider = AnthropicProvider("k", "m", options={}, client=None)
    messages = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "bash", "input": {}}]},
    ]
    provider.repair(messages)
    assert messages[-1]["content"][0]["is_error"] is True
    provider.add_user_message(messages, "again")
    # merged into the trailing user turn instead of creating two user turns in a row
    assert len(messages) == 3 and messages[-1]["content"][-1] == {"type": "text", "text": "again"}


def test_session_persists_between_runs(ws):
    fake = FakeAnthropic([
        _beta_message([{"type": "text", "text": "one"}], "end_turn"),
        _beta_message([{"type": "text", "text": "two"}], "end_turn"),
    ])
    provider = AnthropicProvider("k", "m", options={}, client=fake)
    Agent(ws, provider=provider).run("first", session_id="s")
    Agent(ws, provider=provider).run("second", session_id="s")
    roles = [m["role"] for m in fake.calls[1]["messages"]]
    assert roles == ["user", "assistant", "user"]


# ----------------------------------------------------------------------------- openai fake
def _chat_response(content=None, tool_calls=None, finish="stop"):
    tcs = None
    if tool_calls:
        tcs = [SimpleNamespace(id=i, function=SimpleNamespace(name=n, arguments=a)) for i, n, a in tool_calls]
    msg = SimpleNamespace(content=content, tool_calls=tcs)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason=finish)])


class FakeOpenAI:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

        def create(**kwargs):
            self.calls.append({**kwargs, "messages": [dict(m) for m in kwargs["messages"]]})
            return self.responses.pop(0)

        self.chat = SimpleNamespace(completions=SimpleNamespace(create=create))


def test_openai_tool_loop(ws):
    fake = FakeOpenAI([
        _chat_response(None, [("c1", "write_file", '{"path": "IDENTITY.md", "content": "- **Name:** Stuart"}')], "tool_calls"),
        _chat_response("I'm Stuart now."),
    ])
    provider = OpenAIProvider("k", "gpt-5", options={}, client=fake)
    assert Agent(ws, provider=provider).run("be stuart") == "I'm Stuart now."
    assert ws.name == "Stuart"
    second = fake.calls[1]["messages"]
    assert second[0]["role"] == "system"
    assert second[-1] == {"role": "tool", "tool_call_id": "c1", "content": second[-1]["content"]}
    assert fake.calls[0]["tools"][0]["type"] == "function"


def test_openai_history_trim_starts_at_user():
    provider = OpenAIProvider("k", "m", options={"max_history_chars": 300}, client=SimpleNamespace())
    msgs = []
    for i in range(10):
        msgs += [{"role": "user", "content": f"u{i}" * 10}, {"role": "assistant", "content": f"a{i}" * 10}]
    trimmed = provider._trimmed(msgs)
    assert trimmed[0]["role"] == "user" and len(trimmed) < len(msgs)
