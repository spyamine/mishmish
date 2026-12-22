"""A tiny MCP (Model Context Protocol) stdio server exposing the mishmish's own tools.

Used by the Codex backend: Codex brings its own shell and file tools, and reaches the mishmish-specific
ones (notify, setup_channel, channel_status) through this server. Run with `mishmish mcp`.
"""

from __future__ import annotations

import json
import re
import os
import sys
from typing import Any

from pathlib import Path

from . import approval_bridge, execution, registry, tools
from . import chat_settings
from .compat import getenv
from .tools import ToolBox
from .workspace import Workspace


def _version() -> str:
    from . import __version__  # imported late: the package finishes loading before this runs
    return __version__

EXPOSED_TOOLS = ("notify", "setup_channel", "channel_status", "use_skill", "create_skill", "record_lesson",
                 "recall_lessons", "lesson_applied", "share_experience", "propose_delegation", "draft_mission", "draft_watch", "whats_new", "set_statusline", "new_chat", "recall_chats",
                 "transcribe_audio", "manage_voice",
                 "change_settings", "show_settings", "undo_settings_change")
# A helper reads what it's given and reports back. It can't delegate, change channels, or write lessons or skills that would
# skip review: what it learned arrives through its report instead (see delegate.py).
HELPER_TOOLS = ("use_skill", "recall_lessons")
DEFAULT_PROTOCOL = "2025-06-18"
# Claude Code's `--permission-prompt-tool`: in careful mode a `-p` run can't ask anyone, so it asks here instead.
APPROVE_TOOL = "approve"
APPROVE_SPEC = {
    "name": APPROVE_TOOL,
    "description": "Used by Claude Code itself to ask your human before a shell command runs. Don't call it.",
    "inputSchema": {"type": "object", "properties": {"tool_name": {"type": "string"}, "input": {"type": "object"}},
                    "required": ["tool_name", "input"]},
}


def _tty_prompt(prompt: str) -> str:
    # stdin/stdout carry the MCP protocol, so ask the human on the terminal directly.
    with open("/dev/tty", "r+") as tty:
        return _read_hidden(tty, prompt)


def _read_hidden(tty, prompt: str) -> str:
    import termios

    fd = tty.fileno()
    old = termios.tcgetattr(fd)
    new = termios.tcgetattr(fd)
    new[3] &= ~termios.ECHO
    tty.write(prompt)
    tty.flush()
    try:
        termios.tcsetattr(fd, termios.TCSAFLUSH, new)
        line = tty.readline()
    finally:
        termios.tcsetattr(fd, termios.TCSAFLUSH, old)
        tty.write("\n")
        tty.flush()
    return line.rstrip("\n")


class MCPServer:
    def __init__(self, ws: Workspace, channel: str | None = None):
        self.ws = ws
        self.channel = channel
        exposed = HELPER_TOOLS if getenv("HELPER") else EXPOSED_TOOLS
        from . import policy
        from .permissions import profile, PROJECT_TOOLS

        self._set_turn(None)
        self.level = policy.grants(ws, channel)
        tracked = getattr(tools.RUNTIME, "execution", None)
        if tracked:
            exposed = execution.REVIEW_TOOLS if tracked.ceiling == "strict" else execution.WORKTREE_TOOLS
        elif policy.shared_now(ws, channel):  # the brain was started without tools of its own: these are all it has for files
            exposed = tuple(name for name in exposed if name in policy.SHARED_TOOLS) + policy.FILE_TOOLS
        elif profile(ws, channel) in ("developer", "autonomous") and not getenv("HELPER"):
            exposed += PROJECT_TOOLS
        if not chat_settings.enabled(ws):
            exposed = tuple(name for name in exposed if name not in chat_settings.TOOL_NAMES)
        self.toolbox = ToolBox(ws, [t for t in tools.BUILTIN_TOOLS if t.name in exposed])
        self.approver = None  # set by run_mcp when a terminal is attached

    def _set_turn(self, approver) -> None:
        tracked = execution.from_env()  # raises when a tracked worker has no valid context: it then gets no tools at all
        if tracked:
            if tracked.channel != self.channel or tracked.project != registry.identity(self.ws):
                raise execution.ExecutionError("The task's context is for another project or channel, so nothing was done.")
            from .tasks import Tasks

            store = Tasks(self.ws)
            task, run = store.get(tracked.task)
            if (run is None or str(run["number"]) != tracked.attempt or run["mode"] != tracked.ceiling
                    or (run["origin"] and run["origin"] != tracked.channel) or task["strategy"] != tracked.strategy
                    or store.prepare(task, create=False) != Path(tracked.folder)):
                raise execution.ExecutionError("The task's context does not match its recorded attempt.")
            return execution.enter(tracked, approver)
        tools.set_turn(self.channel, getenv("SESSION"), approver, getenv("PERSON") or "", bool(getenv("PRIVATE")))
        tools.RUNTIME.access = getenv("ACCESS") or ""
        checkpoint = getenv("CHECKPOINT") or ""
        if re.fullmatch(r"turn-[a-f0-9]{32}", checkpoint):
            tools.RUNTIME.checkpoint = checkpoint
            tools.RUNTIME.recovering = bool(getenv("RECOVERING"))
        if getenv("LIMIT"):  # work that was asked for earlier, with the rights it was asked with
            from .policy import Limit

            tools.RUNTIME.limit = Limit(frozenset(json.loads(getenv("LIMIT"))))

    def handle(self, msg: dict) -> dict | None:
        method, msg_id = msg.get("method"), msg.get("id")
        if msg_id is None:  # notification
            return None
        try:
            result = self._dispatch(method, msg.get("params") or {})
        except _MethodNotFound:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Unknown method {method}"}}
        except Exception as e:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32603, "message": str(e)}}
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _dispatch(self, method: str, params: dict) -> Any:
        if method == "initialize":
            return {
                "protocolVersion": params.get("protocolVersion") or DEFAULT_PROTOCOL,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "mishmish", "version": _version()},
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            tracked = getattr(tools.RUNTIME, "execution", None)
            return {"tools": [
                {"name": t.name, "description": t.description, "inputSchema": t.parameters}
                for t in self.toolbox.specs
            ] + ([] if tracked else [APPROVE_SPEC])}
        if method == "tools/call":
            self._set_turn(self.approver)
            from . import permissions, policy, safety

            self.ws.reload()
            if getattr(tools.RUNTIME, "execution", None) and params["name"] == APPROVE_TOOL:
                return {"content": [{"type": "text", "text": "This worker can request approval through its checked file tools."}],
                        "isError": True}
            if params["name"] in permissions.PROJECT_TOOLS and self.level != policy.grants(self.ws, self.channel):
                return {"content": [{"type": "text", "text": "Permissions changed. Start a new turn."}], "isError": True}
            if params["name"] in permissions.PROJECT_TOOLS and getenv(approval_bridge.SOCKET_ENV):
                def approve(request):  # the main process decides for itself too, and asks you about this exact action
                    denied = approval_bridge.ask(getenv(approval_bridge.SOCKET_ENV), getenv(approval_bridge.TOKEN_ENV) or "",
                                                 tool=params["name"], args=request.args)
                    return denied or safety.ALLOW

                tools.RUNTIME.approver = approve
            if params["name"] == APPROVE_TOOL:
                return {"content": [{"type": "text", "text": json.dumps(self.approve(params.get("arguments") or {}))}], "isError": False}
            result = self.toolbox.run(params["name"], params.get("arguments") or {})
            return {"content": [{"type": "text", "text": result.content}], "isError": result.is_error}
        raise _MethodNotFound(method)

    def approve(self, args: dict) -> dict:
        """Answer Claude Code's permission prompt. Only shell commands can be approved: they go through the same
        rules, "always allow" list and approver as any other action. Anything else stays refused, as before."""
        from . import safety

        original = args.get("input") if isinstance(args.get("input"), dict) else {}
        if args.get("tool_name") != "Bash" or not str(original.get("command") or "").strip():
            return {"behavior": "deny", "message": f"{args.get('tool_name') or 'This action'} is not allowed in careful mode."}
        # The main process holds the chat buttons, or the terminal box: in raw mode while it runs, so a second reader
        # there would lose your answer. Ask it whenever it listens; reading /dev/tty here is only for when it doesn't.
        if getenv(approval_bridge.SOCKET_ENV):
            blocked = approval_bridge.ask(getenv(approval_bridge.SOCKET_ENV), getenv(approval_bridge.TOKEN_ENV) or "", str(original["command"]))
        else:
            blocked = safety.check(self.ws, "bash", {"command": str(original["command"])}, self.channel, self.approver, safe=safety.PROMPT_SAFE_COMMANDS)
        if blocked:
            return {"behavior": "deny", "message": blocked}
        return {"behavior": "allow", "updatedInput": original}

    def serve(self, stdin=None, stdout=None) -> None:
        stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            reply = self.handle(msg)
            if reply is not None:
                stdout.write(json.dumps(reply) + "\n")
                stdout.flush()


class _MethodNotFound(Exception):
    pass


def run_mcp(ws: Workspace) -> None:
    channel = getenv("CHANNEL")
    server = MCPServer(ws, channel)
    if channel == "terminal" and os.path.exists("/dev/tty"):
        tools.SECRET_PROMPT = _tty_prompt
        server.approver = _tty_approver(ws)
    server.serve()


def _tty_approver(ws: Workspace):
    """Ask before acting from inside the MCP process: prompt on the terminal directly."""
    from . import safety

    def approve(request) -> str:
        # Two handles: one text file opened "r+" on a terminal fails with "File or stream is not seekable".
        with open("/dev/tty", "w") as out, open("/dev/tty", "r") as inp:
            out.write(f"\n  ✋ {request.headline(ws.name)}\n     {safety.printable(request.detail)}\n")
            while True:
                out.write(f"  Allow? [y]es · [n]o · [a]lways allow {request.always_label} › " if request.offer_always
                          else "  Allow? [y]es · [n]o › ")
                out.flush()
                answer = inp.readline().strip().lower()
                if answer in ("y", "yes"):
                    return safety.ALLOW
                if answer in ("a", "always") and request.offer_always:
                    return safety.ALWAYS
                if answer in ("n", "no", ""):
                    return safety.DENY

    return approve
