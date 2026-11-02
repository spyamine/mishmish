"""The agent loop: model <-> tools, with per-channel sessions persisted in the workspace."""

from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .providers import Provider, make_provider
from . import tools
from .tools import ToolBox
from .workspace import Workspace


@dataclass
class Event:
    kind: str  # "text" | "tool_call" | "tool_result" | "error"
    data: dict[str, Any]


EventHandler = Callable[[Event], None]


class SessionStore:
    """One JSON file per conversation (e.g. `terminal`, `discord-<channel id>`)."""

    def __init__(self, ws: Workspace):
        self.ws = ws

    def _path(self, session_id: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session_id)
        return self.ws.sessions_dir / f"{safe}.json"

    def load(self, session_id: str, provider: str) -> list[dict]:
        path = self._path(session_id)
        if not path.is_file():
            return []
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError:
            return []
        # History is provider-native; a different provider starts fresh.
        return data.get("messages", []) if data.get("provider") == provider else []

    def save(self, session_id: str, provider: str, messages: list[dict]) -> None:
        path = self._path(session_id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"provider": provider, "messages": messages}, ensure_ascii=False))
        os.replace(tmp, path)

    def reset(self, session_id: str) -> None:
        self._path(session_id).unlink(missing_ok=True)

    def exists(self, session_id: str) -> bool:
        return self._path(session_id).is_file()

    def load_state(self, session_id: str, provider: str) -> dict:
        path = self._path(session_id)
        try:
            data = json.loads(path.read_text()) if path.is_file() else {}
        except json.JSONDecodeError:
            data = {}
        return dict(data.get("state") or {}) if data.get("provider") == provider else {}

    def save_state(self, session_id: str, provider: str, state: dict) -> None:
        path = self._path(session_id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"provider": provider, "state": state}, ensure_ascii=False))
        os.replace(tmp, path)


class Agent:
    def __init__(self, workspace: Workspace, provider: Provider | None = None, toolbox: ToolBox | None = None):
        self.ws = workspace
        self.provider = provider or make_provider(workspace)
        self.toolbox = toolbox or ToolBox(workspace)
        self.sessions = SessionStore(workspace)
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    def _lock(self, session_id: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(session_id, threading.Lock())

    def reset(self, session_id: str) -> None:
        with self._lock(session_id):
            self.sessions.reset(session_id)

    def _with_experience(self, text: str) -> str:
        """Add lessons from past work that match this message (see experience.auto_recall)."""
        from .experience import auto_recall

        try:
            return auto_recall(self.ws, text)
        except Exception:  # experience must never stop the mishmish from answering
            return text

    def _run_backend_turn(self, user_text: str, session_id: str, channel: str, emit: EventHandler) -> str:
        """Backends like Codex run the whole tool loop themselves; we only keep their thread id."""
        state = self.sessions.load_state(session_id, self.provider.name)
        try:
            reply = self.provider.run_turn(user_text, state, channel, lambda kind, data: emit(Event(kind, data)))
        finally:
            self.sessions.save_state(session_id, self.provider.name, state)
        return reply

    def run(
        self,
        user_text: str,
        session_id: str = "terminal",
        channel: str = "terminal",
        on_event: EventHandler | None = None,
        approver=None,
    ) -> str:
        """Run one user turn to completion and return the mishmish's final reply.

        `approver` answers "ask before acting" requests for this turn (see safety.py); None = nobody to ask.
        """
        emit = on_event or (lambda e: None)
        with self._lock(session_id):
            tools.RUNTIME.channel = channel
            tools.RUNTIME.approver = approver
            user_text = self._with_experience(user_text)
            if hasattr(self.provider, "run_turn"):
                return self._run_backend_turn(user_text, session_id, channel, emit)
            messages = self.sessions.load(session_id, self.provider.name)
            self.provider.repair(messages)
            self.provider.add_user_message(messages, user_text)
            self.sessions.save(session_id, self.provider.name, messages)

            replies: list[str] = []
            max_steps = int(self.ws.config.get("max_steps", 60))
            for _ in range(max_steps):
                # The prompt is rebuilt every step so edits to memory files take effect immediately.
                step = self.provider.step(self.ws.system_prompt(channel), messages, self.toolbox.specs)
                self.sessions.save(session_id, self.provider.name, messages)
                if step.text:
                    replies.append(step.text)
                    emit(Event("text", {"text": step.text, "final": step.done}))
                if step.done:
                    break
                if not step.tool_calls:
                    continue
                results = []
                for call in step.tool_calls:
                    emit(Event("tool_call", {"name": call.name, "args": call.args}))
                    result = self.toolbox.run(call.name, call.args)
                    emit(Event("tool_result", {"name": call.name, "content": result.content, "is_error": result.is_error}))
                    results.append((call, result))
                self.provider.add_tool_results(messages, results)
                self.sessions.save(session_id, self.provider.name, messages)
            else:
                self.provider.repair(messages)
                self.sessions.save(session_id, self.provider.name, messages)
                replies.append(f"[Stopped after {max_steps} steps. Say 'continue' to let me keep going.]")
                emit(Event("text", {"text": replies[-1], "final": True}))

            return replies[-1] if replies else ""
