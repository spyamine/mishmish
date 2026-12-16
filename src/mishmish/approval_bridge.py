"""Let the MCP process ask the process that holds your chat buttons.

Claude Code's `--permission-prompt-tool` lands in mishmish's MCP server, a separate process from the one that talks to
Telegram or Discord. For one turn the main process listens on a private socket (a 0700 folder, plus a random token);
the MCP server sends the shell command there, and the answer comes from the same `safety.check` and approver as any
other action. If nothing listens (no approver, or no Unix sockets), the MCP server answers "nobody can approve".
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import tempfile
import threading
from typing import Any

SOCKET_ENV, TOKEN_ENV = "APPROVAL_SOCKET", "APPROVAL_TOKEN"
MAX_REQUEST = 64_000


def available() -> bool:
    return hasattr(socket, "AF_UNIX")


class Bridge:
    """Context manager: while open, shell-command approvals from the MCP process reach `approver`."""

    def __init__(self, ws, channel: str | None, approver):
        self.ws, self.channel, self.approver = ws, channel, approver
        self.token = secrets.token_hex(16)
        self._dir = tempfile.mkdtemp(prefix="mm-")  # mkdtemp is 0700
        self.path = os.path.join(self._dir, "a.sock")
        self._server: socket.socket | None = None

    @property
    def env(self) -> dict[str, str]:
        return {f"MISHMISH_{SOCKET_ENV}": self.path, f"MISHMISH_{TOKEN_ENV}": self.token}

    def __enter__(self) -> "Bridge":
        self._server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server.bind(self.path)
        os.chmod(self.path, 0o600)
        self._server.listen(4)
        threading.Thread(target=self._accept, daemon=True).start()
        return self

    def __exit__(self, *exc: Any) -> None:
        try:
            if self._server:
                self._server.close()
        finally:
            shutil.rmtree(self._dir, ignore_errors=True)

    def _accept(self) -> None:
        while True:
            try:
                conn, _ = self._server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: socket.socket) -> None:
        from . import safety

        with conn:
            try:
                data = conn.makefile("r", encoding="utf-8").readline(MAX_REQUEST)
                msg = json.loads(data)
                if not secrets.compare_digest(str(msg.get("token", "")), self.token):
                    return
                if "project_request" in msg:
                    detail = str(msg["project_request"])
                    request = safety.ApprovalRequest("project_action", {}, detail[:120], "taking a project action",
                                                     detail, "one-time approval", "", {}, offer_always=False)
                    blocked = None if self.approver(request) == safety.ALLOW else "Project action denied."
                else:
                    blocked = safety.check(self.ws, "bash", {"command": str(msg.get("command", ""))},
                                           self.channel, self.approver, safe=safety.PROMPT_SAFE_COMMANDS)
                reply = {"blocked": blocked}
            except Exception as e:
                reply = {"blocked": f"Approval failed: {e}"}
            try:
                conn.sendall((json.dumps(reply) + "\n").encode("utf-8"))
            except OSError:
                pass


def ask(path: str, token: str, command: str, *, project=False) -> str | None:
    """From the MCP process: None = go ahead, text = why the command was refused. No listener = nobody to ask."""
    from .safety import NOBODY_MESSAGE

    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.connect(path)
            s.sendall((json.dumps({"token": token, ("project_request" if project else "command"): command}) + "\n").encode("utf-8"))
            line = s.makefile("r", encoding="utf-8").readline()
        return json.loads(line).get("blocked")
    except (OSError, ValueError, AttributeError):
        return NOBODY_MESSAGE.format(why="the chat can't be reached from here")
