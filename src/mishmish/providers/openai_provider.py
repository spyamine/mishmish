"""OpenAI (or any OpenAI-compatible endpoint via base_url) through the Chat Completions API."""

from __future__ import annotations

import json
from typing import Any

import openai

from ..tools import Tool, ToolResult
from .base import Provider, Step, ToolCall


class OpenAIProvider(Provider):
    name = "openai"

    def __init__(self, api_key: str, model: str, max_tokens: int = 64000, options: dict | None = None, client=None,
                 on_usage=None):
        self.options = options or {}
        extra = {"timeout": self.options["timeout"]} if self.options.get("timeout") else {}
        self.client = client or openai.OpenAI(api_key=api_key, base_url=self.options.get("base_url") or None, **extra)
        self.on_usage = on_usage
        self.model = model
        self.max_tokens = max_tokens

    def add_user_message(self, messages: list[dict], text: str) -> None:
        messages.append({"role": "user", "content": text})

    def add_tool_results(self, messages: list[dict], results: list[tuple[ToolCall, ToolResult]]) -> None:
        for call, result in results:
            content = result.content or "(no output)"
            if result.is_error:
                content = f"ERROR: {content}"
            messages.append({"role": "tool", "tool_call_id": call.id, "content": content})

    def pending_tool_calls(self, messages: list[dict]) -> list[ToolCall]:
        answered = set()
        for msg in reversed(messages):
            if msg["role"] == "tool":
                answered.add(msg["tool_call_id"])
                continue
            if msg["role"] == "assistant" and msg.get("tool_calls"):
                return [
                    ToolCall(tc["id"], tc["function"]["name"], _parse_args(tc["function"]["arguments"]))
                    for tc in msg["tool_calls"]
                    if tc["id"] not in answered
                ]
            return []
        return []

    def _trimmed(self, messages: list[dict]) -> list[dict]:
        """Drop the oldest turns when history gets too long (always cut at a user message)."""
        limit = int(self.options.get("max_history_chars") or 0)
        if not limit:
            return messages
        size = sum(len(json.dumps(m)) for m in messages)
        start = 0
        while size > limit and start < len(messages) - 1:
            size -= len(json.dumps(messages[start]))
            start += 1
            while start < len(messages) - 1 and messages[start]["role"] != "user":
                size -= len(json.dumps(messages[start]))
                start += 1
        return messages[start:]

    def step(self, system: str, messages: list[dict], tools: list[Tool]) -> Step:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, *self._trimmed(messages)],
            "tools": [
                {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
                for t in tools
            ],
        }
        if self.options.get("reasoning_effort"):
            kwargs["reasoning_effort"] = self.options["reasoning_effort"]
        if self.options.get("send_max_tokens"):
            kwargs["max_completion_tokens"] = self.max_tokens

        response = self.client.chat.completions.create(**kwargs)
        if self.on_usage:
            usage = getattr(response, "usage", None)
            self.on_usage(int(getattr(usage, "prompt_tokens", 0) or 0), int(getattr(usage, "completion_tokens", 0) or 0))
        choice = response.choices[0]
        msg = choice.message

        entry: dict[str, Any] = {"role": "assistant", "content": msg.content or ""}
        calls: list[ToolCall] = []
        if msg.tool_calls:
            entry["tool_calls"] = []
            for tc in msg.tool_calls:
                entry["tool_calls"].append(
                    {"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                )
                calls.append(ToolCall(tc.id, tc.function.name, _parse_args(tc.function.arguments)))
        messages.append(entry)

        text = (msg.content or "").strip()
        if choice.finish_reason == "length" and not calls:
            text = f"{text}\n[Reply truncated: hit the length limit.]".strip()
        return Step(text=text, tool_calls=calls, done=not calls)


def _parse_args(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {"value": value}
    except json.JSONDecodeError:
        return {"_invalid_json": raw}
