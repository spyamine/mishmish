"""Use the official OpenAI Codex CLI as the mishmish's brain ("Sign in with ChatGPT").

Codex runs its own agent loop with its own shell and file tools. Each message becomes one
`codex exec --json` run:
- the mishmish's system prompt (identity, memory files, runtime) is passed as `developer_instructions`,
  rebuilt on every run so memory edits are picked up;
- each mishmish session (terminal, telegram-<id>, …) maps to one Codex thread, continued with `resume`;
- the mishmish-only tools (notify, setup_channel, channel_status) are exposed through `mishmish mcp`.
"""

from __future__ import annotations

import functools
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from typing import Any, Callable

from ..failures import BrainFailure, kind_from_text
from ..workspace import Workspace
from .stdio import json_stdio

# `python -m mishmish` would look in the current folder first, so a project could plant its own `mishmish/` there.
_MCP_BOOT = ("import sys; sys.path[:] = [p for p in sys.path if p not in ('', '.')]; "
             "from mishmish.cli import main; sys.exit(main())")
MAX_INLINE_INSTRUCTIONS = 100_000  # stay below the per-argument limit on Linux (128 KiB)
TOOL_TIMEOUT = 600  # seconds Codex waits for one of the mishmish's own tools (tool_timeout_sec)


# In a shared conversation Codex keeps no tools of its own: its read-only sandbox can still read the whole disk. Checked
# against the program itself on this version (the shell, code mode, images and patches all refuse). An older one may ignore
# part of this, so it doesn't answer there. A flag a later version doesn't know ends the turn, it isn't skipped.
CONFINED_VERSION = "0.177.4"
OWN_TOOLS = ("shell_tool", "unified_exec", "view_image", "multi_agent", "multi_agent_v2", "apps", "plugins", "hooks",
             "image_generation", "browser_use", "computer_use", "in_app_browser", "goals", "memories")


@functools.lru_cache(maxsize=8)
def _version_of(path: str, changed: float) -> tuple[int, ...]:
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return ()
    match = re.search(r"\d+(?:\.\d+)+", out or "")
    return tuple(int(part) for part in match.group(0).split(".")) if match else ()


def can_confine(command: str) -> bool:
    path = shutil.which(command)
    if not path:
        return False
    return _version_of(path, os.path.getmtime(path)) >= tuple(int(n) for n in CONFINED_VERSION.split("."))


def toml_string(value: str) -> str:
    # JSON string escapes are valid TOML basic-string escapes (ensure_ascii=False avoids \\uD83D surrogates).
    return json.dumps(value, ensure_ascii=False)


def mcp_server_args(ws: Workspace) -> list[str]:
    """How a brain's program starts mishmish's own tools, without ever importing code from the project."""
    return ["-c", _MCP_BOOT, "--home", str(ws.root), "mcp"]


def refresh_quota(command: str, account_env: dict) -> dict | None:
    """Read ChatGPT limits through the signed-in CLI, without starting a turn."""
    from .. import usage

    env = {k: v for k, v in os.environ.items() if k not in {"OPENAI_API_KEY", "CODEX_API_KEY"}}
    cmd = [command, "app-server", "--disable", "hooks", "--disable", "plugins"]
    with json_stdio(cmd, {**env, **account_env}) as exchange:
        init = {"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "mishmish", "version": "1"}}}
        if not exchange(init, lambda reply: reply.get("id") == 1).get("result"):
            return None
        exchange({"method": "initialized"})
        request = {"id": 2, "method": "account/rateLimits/read"}
        result = exchange(request, lambda reply: reply.get("id") == 2).get("result")
        return usage.codex_app_server_reading(result) if isinstance(result, dict) else None


class CodexError(RuntimeError):
    pass


class CodexBackend:
    """Turn-based backend: the whole tool loop happens inside Codex."""

    name = "codex"

    def __init__(self, ws: Workspace, runner: Callable[..., Any] | None = None, spec=None):
        self.ws = ws
        self.runner = runner or subprocess.Popen
        self.model = spec.model if spec is not None else ws.config.get("model")
        self.spec = spec
        self.cwd = None  # a helper works in the project, whatever the mishmish's own shell_cwd is
        self.extra_mcp_env: dict = {}
        self.stop_check: Callable[[], bool] | None = None
        self.system_text: Callable[[str], str] | None = None
        self._session: str | None = None
        self.task_mode = False
        self.task_safety: str | None = None

    @property
    def confines(self) -> bool:
        """Can it be left with nothing but the mishmish's own tools? See policy.brain."""
        return can_confine(self.ws.config["codex"].get("command") or "codex")

    # ---------------------------------------------------------------- command line
    def working_directory(self, channel: str):
        """Keep explicit helper checkouts and unattended channels independent of terminal access."""
        if self.cwd is not None:
            return self.cwd
        from ..permissions import profile

        if not self.task_mode and profile(self.ws, channel) != "legacy":
            return self.ws.project_root
        if not self.task_mode and channel in ("terminal", "cli"):
            root = self.ws.config["codex"].get("terminal_root")
            if root == "project":
                return self.ws.project_root
            if root == "workspace":
                return self.ws.root
        return self.ws.shell_cwd

    def _base_args(self, system_prompt: str, channel: str) -> list[str]:
        cfg = self.ws.config["codex"]
        args = ["--json", "--skip-git-repo-check", "-C", str(self.working_directory(channel))]
        if self.model:
            args += ["-m", self.model]
        from ..safety import mode_for

        mode = self.task_safety or mode_for(self.ws, channel)
        from .. import policy
        from ..permissions import profile

        shared = policy.shared_now(self.ws, channel)
        managed = shared or (not self.task_mode and profile(self.ws, channel) != "legacy")  # shared: whatever kind of run it is
        if managed or mode == "strict":
            args += ["--sandbox", "read-only"]  # Codex can't approve mid-run: strict = it may only read
        elif mode == "careful" or self.task_mode:
            args += ["--sandbox", "workspace-write"]  # writes stay inside its working folder
        elif cfg.get("bypass_sandbox", False):
            args.append("--dangerously-bypass-approvals-and-sandbox")
        else:
            args += ["--sandbox", cfg.get("sandbox") or "workspace-write"]
        if managed:
            off = OWN_TOOLS if shared else ("hooks", "plugins")
            args += ["--ignore-user-config", *(part for name in off for part in ("--disable", name))]
        overrides = {}
        if self.task_mode:
            if not managed:
                args += ["--ignore-user-config", "--disable", "hooks", "--disable", "plugins"]
            overrides["sandbox_workspace_write.network_access"] = "false"
        if not self.task_mode or "MISHMISH_EXECUTION" in self.extra_mcp_env:
            overrides.update({
                "mcp_servers.mishmish.command": toml_string(sys.executable),
                "mcp_servers.mishmish.args": json.dumps(mcp_server_args(self.ws)),
                "mcp_servers.mishmish.env": "{ %s }" % ", ".join(f"{k} = {toml_string(v)}" for k, v in self._mcp_env(channel).items()),
                "mcp_servers.mishmish.tool_timeout_sec": str(TOOL_TIMEOUT),
            })
        if len(system_prompt) <= MAX_INLINE_INSTRUCTIONS:
            overrides["developer_instructions"] = toml_string(system_prompt)
        for key, value in overrides.items():
            args += ["-c", f"{key}={value}"]
        return args if self.task_mode or managed else args + list(cfg.get("extra_args") or [])

    def _mcp_env(self, channel: str) -> dict:
        from .. import tools

        env = {"MISHMISH_CHANNEL": channel, **tools.turn_env(channel), **self.extra_mcp_env,
               **getattr(tools.RUNTIME, "project_bridge", {})}
        if self._session:
            env["MISHMISH_SESSION"] = self._session
        return env

    def build_command(self, system_prompt: str, channel: str, thread_id: str | None) -> list[str]:
        exe = self.ws.config["codex"].get("command") or "codex"
        cmd = [exe, "exec", *self._base_args(system_prompt, channel)]
        if thread_id:
            cmd += ["resume", thread_id]
        return cmd + ["-"]  # the prompt is sent on stdin

    # ---------------------------------------------------------------- running
    def run_turn(self, prompt: str, state: dict, channel: str, emit: Callable[[str, dict], None]) -> str:
        from .. import approval_bridge, policy, tools
        from ..permissions import profile

        approver = getattr(tools.RUNTIME, "approver", None)
        allowed = policy.brain(self.ws, self, channel, "Codex")
        if not allowed.allowed:
            raise BrainFailure("model_missing", allowed.reason)
        if (not self.task_mode and (profile(self.ws, channel) in ("developer", "autonomous") or policy.shared_now(self.ws, channel))
                and approver and approval_bridge.available()):
            with approval_bridge.Bridge(self.ws, channel, approver) as bridge:
                tools.RUNTIME.project_bridge = bridge.env
                try:
                    return self._run(prompt, state, channel, emit)
                finally:
                    del tools.RUNTIME.project_bridge
        return self._run(prompt, state, channel, emit)

    def _run(self, prompt, state, channel, emit):
        system_prompt = (self.system_text or self.ws.system_prompt)(channel)
        from ..permissions import profile

        if not self.task_mode and profile(self.ws, channel) == "legacy" and self.working_directory(channel) != self.ws.shell_cwd:
            system_prompt += f"\nCodex commands start in {self.working_directory(channel)}. shell_cwd applies to Mishmish tools."
        if len(system_prompt) > MAX_INLINE_INSTRUCTIONS:
            prompt = f"<mishmish_context>\n{system_prompt}\n</mishmish_context>\n\n{prompt}"
        from ..context import check

        check(self.ws, channel)  # who can read this may have changed while the prompt was put together
        self._session = state.get("session")
        cmd = self.build_command(system_prompt, channel, state.get("thread_id"))
        extra = {"env": {**os.environ, "MISHMISH_TURN": "1"}}  # what it starts isn't you (see policy.knowledge)
        if self.extra_mcp_env or (self.spec is not None and self.spec.account != "default"):
            from ..accounts import env_for

            account = self.spec.account if self.spec is not None else "default"
            extra["env"] = {**extra["env"], **env_for("codex", account), **self.extra_mcp_env}
        proc = self.runner(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", **extra,
        )
        proc.stdin.write(prompt)
        proc.stdin.close()
        watcher = self._watch(proc)

        replies: list[str] = []
        failure: str | None = None
        downloads: dict = {}  # tool call id -> voice.DownloadWatch, while voice's first setup runs under the time limit
        try:
            for line in proc.stdout:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                kind = event.get("type")
                if kind == "thread.started" and event.get("thread_id"):
                    state["thread_id"] = event["thread_id"]
                    if self.task_mode:
                        emit("session", {"id": state["thread_id"]})
                elif kind in ("item.started", "item.completed"):
                    self._watch_download(kind, event.get("item") or {}, downloads, emit)
                    self._handle_item(kind, event.get("item") or {}, replies, emit)
                elif kind in ("turn.failed", "error"):
                    err = event.get("error")
                    failure = (err.get("message") if isinstance(err, dict) else err) or event.get("message") or json.dumps(event)
        finally:
            for watch in downloads.values():
                watch.stop()
        stderr = proc.stderr.read() if proc.stderr else ""
        code = proc.wait()
        if watcher:
            watcher.set()
        if self.stop_check and self.stop_check():
            return replies[-1] if replies else ""

        if code < 0:
            emit("provider_interrupted", {})
            raise CodexError(f"Codex exited on signal {-code}.")
        if failure and (not replies or self.task_mode):
            raise CodexError(f"Codex failed: {failure}")
        if failure and kind_from_text(failure) in ("limit", "auth", "billing"):
            # It said something, then ran out: that reply may be a midway "now I'll…", not an answer.
            raise BrainFailure(kind_from_text(failure), f"Codex failed: {failure}", partial=True)
        if code != 0 and (not replies or self.task_mode):
            tail = "\n".join(stderr.strip().splitlines()[-5:])
            hint = " Is Codex signed in? Run `mishmish auth`." if "login" in stderr.lower() or "auth" in stderr.lower() else ""
            raise CodexError(f"codex exited with code {code}.{hint}\n{tail}".strip())
        return replies[-1] if replies else ""

    def _watch(self, proc) -> threading.Event | None:
        """Lets a running job be stopped: `stop` ends a helper rather than waiting for its next message."""
        if not self.stop_check:
            return None
        done = threading.Event()

        def watch() -> None:
            while not done.wait(0.5):
                if self.stop_check():
                    proc.terminate()
                    return

        threading.Thread(target=watch, daemon=True).start()
        return done

    @staticmethod
    def _watch_download(kind: str, item: dict, downloads: dict, emit: Callable[[str, dict], None]) -> None:
        """Codex stops waiting for a mishmish tool after TOOL_TIMEOUT. Voice's first download can take longer on a slow
        line, so while it runs, its progress is watched here (this process shows messages in your channel; the tool's own
        process can't) and you're told in time if it won't make it."""
        if item.get("type") != "mcp_tool_call":
            return
        key = item.get("id") or item.get("tool")
        if kind == "item.completed":
            watch = downloads.pop(key, None)
            if watch:
                watch.stop()
            return
        from .. import voice

        try:
            if voice.needs_download(str(item.get("tool") or ""), item.get("arguments")):
                downloads[key] = voice.DownloadWatch(TOOL_TIMEOUT, lambda text: emit("brain", {"text": text}), "Codex").start()
        except Exception:
            pass  # watching is a courtesy: it must never break the turn

    @staticmethod
    def _handle_item(kind: str, item: dict, replies: list[str], emit: Callable[[str, dict], None]) -> None:
        itype = item.get("type")
        if kind == "item.completed" and itype == "agent_message" and item.get("text"):
            replies.append(item["text"])
            emit("text", {"text": item["text"], "final": False})
        elif kind == "item.started" and itype == "command_execution":
            emit("tool_call", {"name": "shell", "args": {"command": item.get("command", "")}})
        elif kind == "item.completed" and itype == "command_execution":
            code = item.get("exit_code")
            if code not in (None, 0):
                emit("tool_result", {"name": "shell", "content": f"exit code {code}", "is_error": True})
        elif kind == "item.completed" and itype == "file_change":
            paths = [c.get("path") for c in item.get("changes") or [] if isinstance(c, dict)]
            data = {"name": "edit", "args": {"files": paths} if paths else {}}
            if paths and item.get("status") == "completed":
                data["file_receipts"] = paths
            emit("tool_call", data)
        elif kind == "item.started" and itype == "mcp_tool_call":
            data = {"name": item.get("tool") or "mcp", "args": item.get("arguments") or {}}
            if item.get("server") == "mishmish":
                data["managed"] = True
            else:
                data["opaque"] = True
            emit("tool_call", data)
        elif kind == "item.started" and itype == "web_search":
            emit("tool_call", {"name": "web_search", "args": {"query": item.get("query", "")}})
