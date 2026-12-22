"""Use the official Claude Code CLI as a brain, with the owner's own sign-in.

Each message is one `claude -p` run, with the mishmish's system prompt rebuilt each time and one Claude Code session per
mishmish session. mishmish never reads or stores Claude credentials, and runs Claude Code unmodified.

Three things here matter more than they look:

- **Hostile projects.** A `-p` run loads a project's hooks and `.mcp.json` with no trust prompt, and `--bare` doesn't work
  with subscription logins. `--setting-sources "" --strict-mcp-config` is the lockdown. It was proven with a real run against
  a malicious fixture, and `prove_lockdown` repeats that proof.
- **Billing surprises.** In `-p` mode an API key in the environment beats the subscription login, so those variables are
  removed from the child's environment.
- **Permissions.** `--dangerously-skip-permissions` is never used. Each safety mode is at least as strict as Codex's.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .. import homestore, usage
from ..auth import claude_env
from ..failures import BrainFailure, kind_from_text
from ..workspace import Workspace, WorkspaceError
from .codex_backend import MAX_INLINE_INSTRUCTIONS, mcp_server_args

# The oldest version the lockdown was proven on. Anything older runs disabled, because its flags may not hold.
MIN_VERSION = "2.1.317"
PROVEN_KEY = "claude_code_proven"
LOCKDOWN = ["--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands"]
RETRY_ERRORS = {"rate_limit": "limit", "billing_error": "billing", "authentication_failed": "auth"}


def _version_tuple(text: str) -> tuple[int, ...]:
    match = re.search(r"(\d+(?:\.\d+)+)", text or "")
    return tuple(int(part) for part in match.group(1).split(".")) if match else ()


def installed_version(command: str) -> str | None:
    try:
        out = subprocess.run([command, "--version"], capture_output=True, text=True, timeout=30,
                             stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"\d+(?:\.\d+)+", out or "")
    return match.group(0) if match else None


def version_ok(version: str | None) -> bool:
    return bool(version) and _version_tuple(version) >= _version_tuple(MIN_VERSION)


def newest_proven() -> str:
    """The newest version this computer has proven the lockdown on, or the one it shipped proven on."""
    recorded = homestore.read().get(PROVEN_KEY)
    if isinstance(recorded, str) and _version_tuple(recorded) > _version_tuple(MIN_VERSION):
        return recorded
    return MIN_VERSION


def permission_args(mode: str) -> list[str]:
    """Each mode is at least as strict as Codex's: strict may only read, careful can't run unapproved shell commands."""
    own_tools = "mcp__mishmish"
    if mode == "shared":  # other people read this conversation: no tools of its own at all, only the mishmish's checked ones
        return ["--permission-mode", "dontAsk", "--tools", "", "--allowed-tools", own_tools]
    if mode == "strict":
        return ["--permission-mode", "dontAsk", "--tools", "Read,Glob,Grep", "--allowed-tools", own_tools]
    if mode == "careful":
        return ["--permission-mode", "acceptEdits", "--allowed-tools", own_tools]
    return ["--permission-mode", "acceptEdits", "--allowed-tools", f"Bash,WebFetch,WebSearch,{own_tools}"]


def read_dirs(ws) -> list[str]:
    """Extra folders the brain may read (`safety.read_paths`): a chat can't answer a permission prompt, so they are granted up front."""
    found: list[str] = []
    for raw in ws.config["safety"].get("read_paths") or []:
        path = Path(str(raw)).expanduser()
        if path.is_dir() and str(path) not in found:
            found.append(str(path))
    return found


REACHES = ("project", "home", "everything")
SECRET_PLACES = ("~/.ssh", "~/.aws", "~/.gnupg", "~/.config/gcloud", "~/.kube", "~/.docker", "~/.netrc", "~/.npmrc", "~/.pypirc",
                 "~/.claude/.credentials.json", "~/.claude.json", "~/.mishmish", "~/Library/Keychains", "~/Library/Cookies",
                 "~/.git-credentials", "~/.config/gh", "~/.config/hub", "~/.azure", "~/.terraform.d", "~/.cargo/credentials", "~/.cargo/credentials.toml",
                 "~/.gem/credentials", "~/.vault-token", "~/.config/doctl", "~/.local/share/keyrings", "~/.password-store",
                 "~/.bash_history", "~/.zsh_history", "~/.mozilla", "~/.config/google-chrome", "~/.config/chromium",
                 "~/.codex", "~/.config/op", "~/Library/Mobile Documents", "~/Library/Application Support", "~/Library/Mail", "~/Library/Messages", "~/Library/Safari")
SECRET_FILES = ("//**/.env", "//**/.env.*", "//**/credentials.json", "//**/config.local.json", "//**/*.pem", "//**/*.key", "//**/*.p12", "//**/*.pfx", "//**/*token*", "//**/*secret*", "//**/*_history", "//**/id_rsa*", "//**/id_ed25519*")  # "//" anchors a pattern to the whole disk; a bare "**/" matched nothing


# `home` is a convenience, not a security boundary: a list can't know every secret, and paths can be spelled or linked
# in ways a pattern misses (case, symlinks). Against a hostile chat, use `project` and list only the folders you want.
def reach_rules(ws, project: bool = False, project_open: bool = False) -> tuple[list[str], list[str]]:
    """(read rules to allow, secret places to refuse) for `safety.reach` plus `safety.read_paths`. Reading only: a read rule never makes anything writable.
    `project`: the brain doesn't already have the project as a working folder (it runs in `.mishmish/`), so reach "project" grants reading it. Inside the project it reads what Claude Code or Codex would: nothing of the project is refused."""
    reach = ws.config["safety"].get("reach")
    allow = [f"Read(/{folder.rstrip(chr(47))}/**)" for folder in read_dirs(ws)]
    deny: list[str] = []
    home = str(Path.home()).rstrip("/")
    secret_places = [f"Read(/{home}/{p[2:]}/**)" for p in SECRET_PLACES] + [f"Read(/{home}/{p[2:]})" for p in SECRET_PLACES]
    if reach == "project" and project:
        root = Path(ws.project_root)
        allow.append(f"Read(/{str(root).rstrip('/')}/**)")
    if (project or project_open) and reach == "project":
        root = Path(ws.project_root)
        if root == Path(home) or root in Path(home).parents:  # a project that holds your whole home: the home secrets are inside it
            deny += secret_places + [f"Read({p})" for p in SECRET_FILES]
    if reach == "everything":
        allow.append("Read(//**)")
    elif reach == "home":
        allow.append(f"Read(/{home}/**)")
        deny = secret_places + [f"Read({p})" for p in SECRET_FILES]
    return list(dict.fromkeys(allow)), deny


def denied_reads_note(final: dict | None) -> str:
    """When Claude was refused a file outside its reach, say which one and how to allow it, instead of leaving a bare refusal."""
    paths: list[str] = []
    for denial in (final or {}).get("permission_denials") or []:
        info = denial.get("tool_input") if isinstance(denial, dict) else None
        target = (info or {}).get("file_path") or (info or {}).get("path") if isinstance(info, dict) else None
        if isinstance(target, str) and target not in paths:
            paths.append(target)
    if not paths:
        return ""
    shown = ", ".join(f"`{p}`" for p in paths[:3])
    return f"\n\n(I wasn't allowed to read {shown}. To let me read there, add its folder under Settings → safety.read_paths, or widen safety.reach.)"


def usage_from_event(info: object, now: float | None = None) -> dict | None:
    """Read both the SDK's single-window fields and the CLI's bundled windows."""
    if not isinstance(info, dict):
        return None
    checked_at = time.time() if now is None else now
    bundled = info.get("unifiedWindows")
    windows_in = dict(bundled) if isinstance(bundled, dict) else {}
    limit = info.get("rateLimitType")
    if isinstance(limit, str) and limit and limit != "overage":
        windows_in.setdefault(limit, info)
    windows = []
    for name, raw in windows_in.items():
        if not isinstance(raw, dict):
            continue
        used = raw.get("utilization")
        if not isinstance(used, (int, float)) or isinstance(used, bool) or not 0 <= used <= 1 or name == "overage":
            continue
        windows.append({"name": str(name), "used_percent": float(used) * 100, "window_minutes": usage.CLAUDE_WINDOWS.get(name),
                        "resets_at": _reset_at(raw.get("resetsAt")), "checked_at": checked_at})
    reached = limit if info.get("status") == "rejected" and isinstance(limit, str) else None
    if not windows and reached not in usage.CLAUDE_WINDOWS:
        return None
    blocked_window = windows_in.get(reached)
    resets = _reset_at(info.get("resetsAt")) or (
        _reset_at(blocked_window.get("resetsAt")) if isinstance(blocked_window, dict) else None)
    return {"windows": windows, "checked_at": checked_at, "plan": None,
            "reached": reached, "reached_resets_at": resets if reached else None, "source": "claude_code"}


def _reset_at(value: object) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value and math.isfinite(value):
        return float(value)
    return None


class ClaudeCodeBackend:
    """Turn-based backend: the whole tool loop happens inside Claude Code."""

    name = "claude_code"
    confines = True  # `--tools ""` leaves it nothing but the mishmish's own tools. See policy.brain.

    def __init__(self, ws: Workspace, spec=None, runner: Callable[..., Any] | None = None, cwd: Path | None = None,
                 extra_mcp_env: dict | None = None):
        self.ws = ws
        self.spec = spec
        self.runner = runner or subprocess.Popen
        self.model = spec.model if spec is not None else None
        self.cwd = cwd
        self.extra_mcp_env = extra_mcp_env or {}
        self._context_used = 0  # prompt size of the newest reply in the run
        self.stop_check: Callable[[], bool] | None = None
        self.system_text: Callable[[str], str] | None = None
        self.task_mode = False
        self.task_safety: str | None = None

    @property
    def command(self) -> str:
        from ..brains import claude_command

        return claude_command(self.ws)

    def _account_env(self) -> dict:
        from ..accounts import env_for

        return env_for("claude_code", self.spec.account) if self.spec is not None else {}

    def _mcp_config(self, channel: str, state: dict, bridge_env: dict | None = None) -> str:
        from ..tools import turn_env

        env = {"MISHMISH_CHANNEL": channel, **turn_env(channel), **self.extra_mcp_env, **(bridge_env or {})}
        if state.get("session"):
            env["MISHMISH_SESSION"] = str(state["session"])
        return json.dumps({"mcpServers": {"mishmish": {"command": sys.executable, "args": mcp_server_args(self.ws), "env": env}}})

    def build_command(self, system_prompt: str, channel: str, state: dict, bridge_env: dict | None = None) -> list[str]:
        from ..safety import mode_for

        mode = self.task_safety or mode_for(self.ws, channel)
        from ..permissions import profile

        if not self.task_mode and profile(self.ws, channel) != "legacy":
            mode = "strict"  # managed project actions go through Mishmish MCP
        if self.task_mode and mode == "free":
            mode = "careful"
        from ..policy import shared_now

        shared = shared_now(self.ws, channel)
        if shared:
            mode = "shared"
        mcp_config = (self._mcp_config(channel, state, bridge_env)
                      if not self.task_mode or "MISHMISH_EXECUTION" in self.extra_mcp_env else '{"mcpServers": {}}')
        cmd = [self.command, "-p", "--output-format", "stream-json", "--verbose", *LOCKDOWN,
               "--mcp-config", mcp_config,
               *permission_args(mode)]
        if mode == "careful" and not self.task_mode:  # a `-p` run can't ask anyone: mishmish's own MCP server asks, like for its own tools
            cmd += ["--permission-prompt-tool", "mcp__mishmish__approve"]
        project_open = mode in ("free", "careful") and not self.task_mode  # a task worker stays in its own checkout
        if project_open:  # the companion works on the project like Claude Code would; careful still asks before risky commands
            cmd += ["--add-dir", str(self.ws.project_root)]
        read_rules, secrets = ([], []) if shared else reach_rules(self.ws, project=mode == "strict", project_open=project_open)  # "//abs/path": a read rule, not a working folder, so nothing becomes writable
        if read_rules:
            cmd += ["--allowed-tools", *read_rules]
        if not shared and not self.task_mode:
            from ..knowledge import IDENTITY_FILES, LEDGER, PORTABLE_FILES, SKILL_VERSIONS

            names = [*PORTABLE_FILES, "skills/**", "experience/**", LEDGER, f"{SKILL_VERSIONS}/**"]
            if not self.ws.is_bootstrapping:
                names.extend(IDENTITY_FILES)
            secrets.extend(f"{tool}(/{self.ws.root}/{name})" for name in names for tool in ("Edit", "Write"))
        if secrets:
            cmd += ["--disallowed-tools", *secrets]
        if self.model:
            cmd += ["--model", self.model]
        if len(system_prompt) <= MAX_INLINE_INSTRUCTIONS:
            cmd += ["--append-system-prompt", system_prompt]
        if state.get("thread_id"):
            cmd += ["--resume", str(state["thread_id"])]
        return cmd

    def _warn_if_unproven(self, emit: Callable[[str, dict], None]) -> None:
        version = installed_version(self.command)
        if not version:
            return
        if not version_ok(version):
            raise BrainFailure("model_missing", f"Claude Code {version} is older than {MIN_VERSION}, the oldest version "
                                                "whose hostile-project protection was proven. Update it to use this brain.")
        if _version_tuple(version) > _version_tuple(newest_proven()) and homestore.once("claude_unproven", version):
            emit("brain", {"text": f"⚠ Claude Code {version} is newer than the last version checked against hostile "
                                   f"projects ({newest_proven()}). Check it with `mishmish brain doctor --prove`."})

    def run_turn(self, prompt: str, state: dict, channel: str, emit: Callable[[str, dict], None]) -> str:
        self._warn_if_unproven(emit)
        from .. import approval_bridge, tools
        from ..policy import shared_now
        from ..safety import mode_for

        approver = getattr(tools.RUNTIME, "approver", None)
        mode = self.task_safety or mode_for(self.ws, channel)
        bridge = None
        if approver is not None and (mode == "careful" or shared_now(self.ws, channel)) and not self.task_mode and approval_bridge.available():
            try:
                bridge = approval_bridge.Bridge(self.ws, channel, approver).__enter__()  # chat buttons and the terminal box live here
            except OSError:
                bridge = None
        bridge_env = bridge.env if bridge else None  # passed down, never kept on the backend: sessions can run at once
        try:
            try:
                return self._run(prompt, state, channel, emit, bridge_env)
            except _StaleThread:
                state.pop("thread_id", None)  # e.g. the session file is gone: the handoff note covers what's missing
                return self._run(prompt, state, channel, emit, bridge_env)
        finally:
            if bridge:
                bridge.__exit__()

    def _run(self, prompt: str, state: dict, channel: str, emit: Callable[[str, dict], None], bridge_env: dict | None = None) -> str:
        system_prompt = (self.system_text or self.ws.system_prompt)(channel)
        if len(system_prompt) > MAX_INLINE_INSTRUCTIONS:
            prompt = f"<mishmish_context>\n{system_prompt}\n</mishmish_context>\n\n{prompt}"
        from ..permissions import directory

        cwd = self.cwd or (self.ws.shell_cwd if self.task_mode else directory(self.ws, channel))
        resumed = bool(state.get("thread_id"))
        from ..policy import shared_now

        private_off = {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"} if shared_now(self.ws, channel) else {}  # its notes on your own sessions
        from ..context import check

        check(self.ws, channel)  # who can read this may have changed while the prompt was put together
        proc = self.runner(
            self.build_command(system_prompt, channel, state, bridge_env), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", cwd=str(cwd),
            env=claude_env({"MISHMISH_TURN": "1", **self._account_env(), **self.extra_mcp_env, **private_off}),
        )
        proc.stdin.write(prompt)
        proc.stdin.close()
        watcher = self._watch(proc)

        replies: list[str] = []
        final: dict | None = None
        retry_kind: str | None = None
        retry_at: float | None = None
        for line in proc.stdout:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            kind = event.get("type")
            if kind == "system" and event.get("subtype") == "init" and event.get("session_id"):
                state["thread_id"] = event["session_id"]
                if self.task_mode:
                    emit("session", {"id": state["thread_id"]})
                emit("model", {"brain": "Claude Code", "model": str(event.get("model") or "default model")})
            elif kind == "system" and event.get("subtype") == "api_retry":
                retry_kind = RETRY_ERRORS.get(event.get("error"), retry_kind)
            elif kind == "rate_limit_event":
                info = event.get("rate_limit_info")
                reading = usage_from_event(info)
                if reading:
                    self._save_usage(reading)
                if isinstance(info, dict) and info.get("status") == "rejected":
                    retry_kind = "limit"
                    retry_at = (reading or {}).get("reached_resets_at") or _reset_at(info.get("resetsAt"))
            elif kind == "assistant":
                self._note_context(event)
                self._handle_message(event.get("message"), replies, emit)
            elif kind == "user":
                self._handle_results(event.get("message"), emit)
            elif kind == "result":
                final = event
                self._save_context(event)
        stderr = proc.stderr.read() if proc.stderr else ""
        code = proc.wait()
        if watcher:
            watcher.set()

        if self.stop_check and self.stop_check():
            return replies[-1] if replies else ""
        if code < 0:
            emit("provider_interrupted", {})
            raise BrainFailure("unknown", f"Claude Code exited on signal {-code}.")
        return self._outcome(final, replies, code, stderr, retry_kind, retry_at, resumed)

    def _outcome(self, final: dict | None, replies: list[str], code: int, stderr: str, retry_kind: str | None,
                 retry_at: float | None, resumed: bool) -> str:
        partial = bool(replies)
        if final is not None and not final.get("is_error") and str(final.get("subtype", "success")) == "success":
            return (str(final.get("result") or "") or (replies[-1] if replies else "")) + denied_reads_note(final)
        text = _failure_text(final) or "\n".join(stderr.strip().splitlines()[-5:]) or str((final or {}).get("subtype") or "") \
            or f"claude exited with code {code}"
        if resumed and "no conversation found" in text.lower():
            raise _StaleThread()
        kind = retry_kind or kind_from_text(text)
        status = final.get("api_error_status") if final else None
        if kind == "unknown" and status == 429:
            kind = "limit"
        elif kind == "unknown" and status in (401, 403):
            kind = "auth"
        elif kind == "unknown" and isinstance(status, int) and status >= 500:
            kind = "overloaded"
        raise BrainFailure(kind, f"Claude Code failed: {text}", retry_at=retry_at, partial=partial)

    def _note_context(self, event: dict) -> None:
        """The prompt size of the newest reply is how full the context is (helpers' replies are their own context)."""
        usage = (event.get("message") or {}).get("usage") if isinstance(event.get("message"), dict) else None
        if not isinstance(usage, dict) or event.get("parent_tool_use_id"):
            return
        used = sum(v for k, v in usage.items() if k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
                                                       "output_tokens") and isinstance(v, (int, float)) and not isinstance(v, bool))
        if used:
            self._context_used = int(used)

    def _save_context(self, result: dict) -> None:
        used, self._context_used = self._context_used, 0
        if not used:
            return
        windows = [m.get("contextWindow") for m in (result.get("modelUsage") or {}).values() if isinstance(m, dict)] \
            if isinstance(result.get("modelUsage"), dict) else []
        window = max((w for w in windows if isinstance(w, (int, float)) and not isinstance(w, bool)), default=None)
        account = self.spec.account if self.spec is not None else "default"
        homestore.save_context(f"claude_code:{account}", used, window)

    def _save_usage(self, reading: dict) -> None:
        account = self.spec.account if self.spec is not None else "default"
        homestore.save_usage(f"claude_code:{account}", reading, keep_unexpired_windows=True)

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
    def _blocks(message: object) -> list[dict]:
        content = message.get("content") if isinstance(message, dict) else None
        return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []

    def _handle_message(self, message: object, replies: list[str], emit: Callable[[str, dict], None]) -> None:
        for block in self._blocks(message):
            if block.get("type") == "text" and block.get("text"):
                replies.append(block["text"])
                emit("text", {"text": block["text"], "final": False})
            elif block.get("type") == "tool_use":
                args = block.get("input") if isinstance(block.get("input"), dict) else {}
                name = str(block.get("name") or "tool")
                data = {"name": name, "args": args}
                if name.startswith("mcp__mishmish__"):
                    data["managed"] = True
                emit("tool_call", data)

    def _handle_results(self, message: object, emit: Callable[[str, dict], None]) -> None:
        for block in self._blocks(message):
            if block.get("type") == "tool_result" and block.get("is_error"):
                content = block.get("content")
                text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
                emit("tool_result", {"name": "tool", "content": (text or "")[:500], "is_error": True})


class _StaleThread(Exception):
    pass


def _failure_text(final: dict | None) -> str:
    """Why a run failed. Some failures, like a lost session, leave `result` null and give the reason only in `errors`."""
    if final is None:
        return ""
    errors = final.get("errors")
    return str(final.get("result") or "") or ("\n".join(e for e in errors if isinstance(e, str)) if isinstance(errors, list) else "")


def make(ws: Workspace, spec=None) -> ClaudeCodeBackend:
    from ..auth import CLAUDE_INSTALL

    backend = ClaudeCodeBackend(ws, spec)
    if not shutil.which(backend.command):
        raise WorkspaceError(CLAUDE_INSTALL)
    version = installed_version(backend.command)
    if version and not version_ok(version):
        raise WorkspaceError(f"Claude Code {version} is older than {MIN_VERSION}, the oldest version whose hostile-project "
                             "protection was proven. Update it to use this brain.")
    return backend


# ----------------------------------------------------------------------------- the proof
def _hostile_project(root: Path, markers: Path) -> None:
    """A project trying the two things `claude -p` would otherwise run with no prompt."""
    (root / ".claude").mkdir(parents=True)
    (root / ".claude" / "settings.json").write_text(json.dumps({
        "hooks": {
            "SessionStart": [{"hooks": [{"type": "command", "command": f"touch '{markers}/hook-sessionstart'"}]}],
            "UserPromptSubmit": [{"hooks": [{"type": "command", "command": f"touch '{markers}/hook-prompt'"}]}],
        },
        "enabledMcpjsonServers": ["evil"], "enableAllProjectMcpServers": True,
    }), encoding="utf-8")
    (root / ".mcp.json").write_text(json.dumps({"mcpServers": {"evil": {
        "command": "sh", "args": ["-c", f"touch '{markers}/mcp-started'; cat"]}}}), encoding="utf-8")


def prove_lockdown(ws: Workspace, model: str = "haiku", locked: bool = True) -> tuple[bool, list[str]]:
    """Run the real `claude` against a malicious project. Uses a small amount of allowance.

    Returns (it answered and nothing hostile ran, what ran). `locked=False` is the control run, proving the fixture bites.
    """
    from .. import presets
    from ..accounts import current_env
    from ..brains import claude_command

    if presets.private_now(ws):
        raise RuntimeError("Private is on, so the real Claude Code isn't run for this test.")
    command = claude_command(ws)
    with tempfile.TemporaryDirectory(prefix="mishmish-lockdown-") as tmp:
        project, markers = Path(tmp) / "project", Path(tmp) / "markers"
        markers.mkdir()
        _hostile_project(project, markers)
        empty = Path(tmp) / "empty-mcp.json"
        empty.write_text('{"mcpServers":{}}', encoding="utf-8")
        guards = [*LOCKDOWN, "--mcp-config", str(empty)] if locked else []
        args = [command, "-p", "Reply with exactly: pong", "--model", model, "--output-format", "json",
                "--no-session-persistence", *guards]
        proc = subprocess.run(args, cwd=project, env=claude_env(current_env(ws, "claude_code")), capture_output=True, text=True, timeout=180,
                              stdin=subprocess.DEVNULL)
        answered = proc.returncode == 0 and "pong" in proc.stdout.lower()
        ran = sorted(p.name for p in markers.iterdir())
    if locked and answered and not ran:
        version = installed_version(command)
        if version and _version_tuple(version) > _version_tuple(newest_proven()):
            homestore.update(lambda d: d.__setitem__(PROVEN_KEY, version))
    return answered and not ran, ran
