"""Claude via the official Anthropic SDK (API key auth)."""

from __future__ import annotations

from typing import Any

import anthropic

from ..tools import Tool, ToolResult
from .base import Provider, Step, ToolCall

COMPACTION_BETA = "compact-2026-01-12"
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self, api_key: str, model: str, max_tokens: int = 64000, options: dict | None = None, client=None,
                 on_usage=None):
        self.client = client or anthropic.Anthropic(api_key=api_key)
        self.on_usage = on_usage
        self.model = model
        self.max_tokens = max_tokens
        self.options = options or {}

    # ---------------------------------------------------------------- history helpers
    def add_user_message(self, messages: list[dict], text: str) -> None:
        last = messages[-1] if messages else None
        if last and last["role"] == "user":
            # Never send two user turns in a row: extend the trailing one (it got no reply).
            content = last["content"]
            if isinstance(content, str):
                content = [{"type": "text", "text": content}]
            last["content"] = [*content, {"type": "text", "text": text}]
        else:
            messages.append({"role": "user", "content": text})

    def add_tool_results(self, messages: list[dict], results: list[tuple[ToolCall, ToolResult]]) -> None:
        blocks = [
            {"type": "tool_result", "tool_use_id": call.id, "content": result.content or "(no output)",
             **({"is_error": True} if result.is_error else {})}
            for call, result in results
        ]
        # All results for one assistant turn go in a single user message.
        messages.append({"role": "user", "content": blocks})

    def pending_tool_calls(self, messages: list[dict]) -> list[ToolCall]:
        if not messages or messages[-1]["role"] != "assistant":
            return []
        content = messages[-1]["content"]
        if not isinstance(content, list):
            return []
        return [ToolCall(b["id"], b["name"], b.get("input") or {}) for b in content if b.get("type") == "tool_use"]

    # ---------------------------------------------------------------- request
    def _request_kwargs(self, system: str, messages: list[dict], tools: list[Tool]) -> dict[str, Any]:
        opts = self.options
        betas: list[str] = []
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": messages,
            "tools": [{"name": t.name, "description": t.description, "input_schema": t.parameters} for t in tools],
            "cache_control": {"type": "ephemeral"},
        }
        if opts.get("thinking", True):
            kwargs["thinking"] = {"type": "adaptive"}
        if opts.get("effort"):
            kwargs["output_config"] = {"effort": opts["effort"]}
        if opts.get("compaction", True):
            betas.append(COMPACTION_BETA)
            kwargs["context_management"] = {"edits": [{"type": "compact_20260112"}]}
        if opts.get("server_fallbacks", True):
            betas.append(FALLBACK_BETA)
            kwargs["fallbacks"] = "default"
        if betas:
            kwargs["betas"] = betas
        return kwargs

    def step(self, system: str, messages: list[dict], tools: list[Tool]) -> Step:
        kwargs = self._request_kwargs(system, messages, tools)
        # Streaming avoids HTTP timeouts on long turns; we only need the final message.
        with self.client.beta.messages.stream(**kwargs) as stream:
            response = stream.get_final_message()
        if self.on_usage:
            usage = getattr(response, "usage", None)
            self.on_usage(int(getattr(usage, "input_tokens", 0) or 0), int(getattr(usage, "output_tokens", 0) or 0))

        content = [b.model_dump(mode="json", by_alias=True, exclude_none=True) for b in response.content]
        messages.append({"role": "assistant", "content": content})

        text = "\n".join(b["text"] for b in content if b.get("type") == "text" and b.get("text")).strip()
        stop = response.stop_reason

        if stop == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None) if details else None
            note = f"[The model declined this request{f' ({category})' if category else ''}.]"
            return Step(text=f"{text}\n{note}".strip(), done=True)
        if stop == "pause_turn":
            return Step(text=text, done=False)  # server paused a long turn: send history back to resume

        calls = [ToolCall(b["id"], b["name"], b.get("input") or {}) for b in content if b.get("type") == "tool_use"]
        if stop == "max_tokens":
            if calls:  # a truncated tool call can't be trusted; report it instead of running it
                self.add_tool_results(
                    messages,
                    [(c, ToolResult("Your response hit max_tokens before this call completed. Retry with smaller steps.", True)) for c in calls],
                )
                return Step(text=text, done=False)
            return Step(text=f"{text}\n[Reply truncated: hit max_tokens.]".strip(), done=True)
        return Step(text=text, tool_calls=calls, done=not calls)
