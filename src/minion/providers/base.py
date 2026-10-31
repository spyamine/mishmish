"""Provider interface. Each provider keeps conversation history in its own native, JSON-serializable format.

Native history matters: Claude's thinking and compaction blocks must be sent back exactly as received,
so we never translate history between providers. Switching provider starts a fresh session.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..tools import Tool, ToolResult


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass
class Step:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    done: bool = True


class Provider(ABC):
    name: str = "base"

    @abstractmethod
    def add_user_message(self, messages: list[dict], text: str) -> None:
        """Append a user message to native history."""

    @abstractmethod
    def step(self, system: str, messages: list[dict], tools: list[Tool]) -> Step:
        """Call the model once, append its reply to `messages`, and report text + tool calls."""

    @abstractmethod
    def add_tool_results(self, messages: list[dict], results: list[tuple[ToolCall, ToolResult]]) -> None:
        """Append tool results to native history."""

    @abstractmethod
    def pending_tool_calls(self, messages: list[dict]) -> list[ToolCall]:
        """Tool calls at the end of history that never got results (e.g. after a crash)."""

    def repair(self, messages: list[dict]) -> None:
        """Make history valid again after an interrupted turn, append-only (never rewrite earlier turns)."""
        pending = self.pending_tool_calls(messages)
        if pending:
            self.add_tool_results(
                messages, [(c, ToolResult("Interrupted before this tool ran.", is_error=True)) for c in pending]
            )
