"""The mishmish's built-in tools. Full power: the user is responsible for where the mishmish runs."""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import signal
import subprocess
import threading
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .execution import WORKTREE_TOOLS
from .workspace import Workspace

MAX_OUTPUT_CHARS = 50_000

# Per-thread info about the turn being run (set by the agent), e.g. RUNTIME.channel == "terminal".
RUNTIME = threading.local()
RUNTIME.channel = None
RUNTIME.session = None
RUNTIME.approver = None  # safety.Approver for this turn (set by the channel), None = nobody to ask
RUNTIME.person = ""  # the chat account asking, and whether only they can read the answer (see policy.shared_now)
RUNTIME.private = False
RUNTIME.task = ""  # the tracked task being worked on, if any
RUNTIME.attempt = ""  # which turn this is, or which attempt at the task: an approval is never good for another one
RUNTIME.objective = ""  # what was asked, to choose what goes in the prompt when not everything fits (see context.py)
RUNTIME.limit = None  # policy.Limit: the most this thread may do, for work asked earlier. set_turn never touches it
RUNTIME.saved = None  # (task, attempt) of the saved request the turns on this thread carry out (deferred.acting_for)
RUNTIME.execution = None  # execution.ExecutionContext while an attempt at a tracked task runs: task, attempt and access come from it
RUNTIME.access = ""  # who could read this conversation when the turn started (see policy.access_changed)
# Set by the terminal channel: prompts the human for a secret without echo (e.g. getpass).
SECRET_PROMPT: Callable[[str], str] | None = None


def set_turn(channel: str | None, session: str | None = None, approver=None, person: object = "", private: bool = False) -> None:
    """Who and what the tools of this thread are working for. It comes from the connection, never from what was typed."""
    RUNTIME.channel, RUNTIME.session, RUNTIME.approver = channel, session, approver
    RUNTIME.person, RUNTIME.private, RUNTIME.attempt = str(person or ""), bool(private), uuid.uuid4().hex
    RUNTIME.task = RUNTIME.access = RUNTIME.objective = ""
    if getattr(RUNTIME, "saved", None):
        RUNTIME.task, RUNTIME.attempt = RUNTIME.saved
    RUNTIME.execution = None
    RUNTIME.checkpoint = ""
    RUNTIME.recovering = False


def turn_env(channel: str | None) -> dict[str, str]:
    """The same facts, for the mishmish's own tools running inside a brain's program."""
    if RUNTIME.__dict__.get("channel") != channel:
        return {}
    if getattr(RUNTIME, "execution", None):
        return RUNTIME.execution.env()
    env = {"MISHMISH_PERSON": str(getattr(RUNTIME, "person", "")), "MISHMISH_PRIVATE": "1" if getattr(RUNTIME, "private", False) else "",
           "MISHMISH_ACCESS": str(getattr(RUNTIME, "access", ""))}
    if getattr(RUNTIME, "limit", None):
        env["MISHMISH_LIMIT"] = json.dumps(sorted(RUNTIME.limit.rights))
    if getattr(RUNTIME, "checkpoint", ""):
        env["MISHMISH_CHECKPOINT"] = RUNTIME.checkpoint
        env["MISHMISH_RECOVERING"] = "1" if RUNTIME.recovering else ""
    return env


def _truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n\n... [{len(text) - limit} characters truncated] ...\n\n{text[-half:]}"


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[Workspace, dict[str, Any]], str]


@dataclass
class ToolResult:
    content: str
    is_error: bool = False


def _run_checked(ws: Workspace, tool: Tool, args: dict, tracked) -> str:
    from . import handoff, work_journal

    scope = tracked.task if tracked else getattr(RUNTIME, "checkpoint", "")
    name = tool.name
    if not scope or name not in work_journal.CHECKED_TOOLS:
        return tool.handler(ws, args)
    journal = work_journal.Journal(ws, scope, int(tracked.attempt) if tracked else None)
    retry = bool(tracked or getattr(RUNTIME, "recovering", False))
    if name == "notify":
        intent = journal.begin("notification", retry=retry)
        if intent is None:
            return "A notification was already confirmed before this handoff. Nothing was sent again."
        result = tool.handler(ws, args)
        journal.received(intent)
        return result
    if name == "bash":
        # Exit status alone cannot tell us what a command changed or sent.
        journal.begin("opaque provider action")
        return tool.handler(ws, args)
    folder = Path(tracked.folder) if tracked else ws.project_root.resolve()
    path = ws.resolve(args["path"]).resolve()
    relative = path.relative_to(folder).as_posix() if path.is_relative_to(folder) else ""
    if not relative or handoff.redacted(ws, relative, 400) != relative:
        journal.begin("opaque provider action")
        return tool.handler(ws, args)
    key = hashlib.sha256(json.dumps([name, relative, args], sort_keys=True).encode()).hexdigest()
    intent = journal.begin("file change", relative, work_journal.file_receipt(path), key, retry=retry)
    if intent is None:
        return "The prior checkpoint already records this file action. Inspect the current file before continuing."
    result = tool.handler(ws, args)
    journal.received(intent, work_journal.file_receipt(path))
    return result


def _schema(properties: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": properties, "required": required}


# ----------------------------------------------------------------------------- handlers
def _read_file(ws: Workspace, args: dict) -> str:
    path = ws.resolve(args["path"])
    from .knowledge import identity_path
    from .policy import readable_text

    text = readable_text(ws, path)
    if text is None:
        text = identity_path(ws, path).read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    offset = max(int(args.get("offset") or 1), 1)
    limit = int(args.get("limit") or 2000)
    chunk = lines[offset - 1 : offset - 1 + limit]
    numbered = "\n".join(f"{i:>6}\t{line}" for i, line in enumerate(chunk, start=offset))
    footer = ""
    if offset - 1 + limit < len(lines):
        footer = f"\n[showing lines {offset}-{offset + len(chunk) - 1} of {len(lines)}; pass offset to read more]"
    return _truncate(numbered + footer) or "(empty file)"


def _write_file(ws: Workspace, args: dict) -> str:
    from . import knowledge, privacy

    path = ws.resolve(args["path"])
    knowledge.refuse_records(ws, path)
    privacy.refuse_old_place(ws, path)
    from .knowledge_guard import draft_text

    before = draft_text(ws, path) if args.get("append") and knowledge.identity_path(ws, path).is_file() else ""
    held = knowledge.hold_write(ws, path, before + args["content"])
    if held:
        return held
    path.parent.mkdir(parents=True, exist_ok=True)
    if args.get("append"):
        with path.open("a", encoding="utf-8") as f:
            f.write(args["content"])
        return f"Appended {len(args['content'])} characters to {path}"
    path.write_text(args["content"], encoding="utf-8")
    return f"Wrote {len(args['content'])} characters to {path}"


def _edit_file(ws: Workspace, args: dict) -> str:
    from . import knowledge

    path = ws.resolve(args["path"])
    knowledge.refuse_records(ws, path)
    from .knowledge_guard import draft_text

    text = draft_text(ws, path)
    old, new = args["old_text"], args["new_text"]
    if new.strip():  # removing is fine
        from . import privacy

        privacy.refuse_old_place(ws, path)
    count = text.count(old)
    if count == 0:
        raise ValueError("old_text not found in file")
    if count > 1 and not args.get("replace_all"):
        raise ValueError(f"old_text occurs {count} times; add more context or set replace_all")
    changed = text.replace(old, new) if args.get("replace_all") else text.replace(old, new, 1)
    held = knowledge.hold_write(ws, path, changed)
    if held:
        return held
    path.write_text(changed, encoding="utf-8")
    return f"Edited {path} ({count if args.get('replace_all') else 1} replacement(s))"


def _delete_file(ws: Workspace, args: dict) -> str:
    from . import knowledge

    path = ws.resolve(args["path"])
    knowledge.refuse_records(ws, path)
    from .knowledge_guard import identity_held

    if identity_held(ws, path):
        raise knowledge.KnowledgeError("Only your human can remove an identity file.")
    path.unlink()
    return f"Deleted {path}"


def _list_dir(ws: Workspace, args: dict) -> str:
    path = ws.resolve(args.get("path") or ".")
    entries = []
    for child in sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        entries.append(child.name + ("/" if child.is_dir() else ""))
    return "\n".join(entries) or "(empty directory)"


def _bash(ws: Workspace, args: dict) -> str:
    timeout = int(args.get("timeout") or ws.config["shell"]["timeout"])
    cwd = ws.resolve(args["cwd"]) if args.get("cwd") else ws.shell_cwd
    proc = subprocess.Popen(
        args["command"],
        shell=True,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        text=True,
        errors="replace",
        env={**os.environ, "MISHMISH_TURN": "1"},  # what it starts isn't you (see policy.knowledge)
        start_new_session=(os.name == "posix"),  # lets us kill the whole process group on timeout
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        status = f"[exit code {proc.returncode}]"
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            proc.kill()
        stdout, stderr = proc.communicate()
        status = f"[timed out after {timeout}s; process killed]"
    parts = []
    if stdout:
        parts.append(stdout.rstrip())
    if stderr:
        parts.append(f"[stderr]\n{stderr.rstrip()}")
    parts.append(status)
    from .knowledge import _guards
    from .privacy import NotPrivate

    for guard in _guards(ws):
        try:
            held = guard.checkpoint()
        except NotPrivate as error:
            parts.append(str(error))
        else:
            if held:
                parts.append(f"Kept as a proposal: {', '.join(held)}")
    return _truncate("\n".join(parts))


def _strip_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()


def _web_fetch(ws: Workspace, args: dict) -> str:
    if not re.match(r"(?i)https?://", str(args["url"])):  # file:// would read this computer, past every file rule
        raise ValueError("Only http:// and https:// addresses can be fetched.")
    req = urllib.request.Request(args["url"], headers={"User-Agent": "mishmish/0.1"})
    from .net import open_public
    from .policy import shared_now

    guests = shared_now(ws, getattr(RUNTIME, "channel", None))  # they mustn't look around your network through this computer
    with (open_public if guests else urllib.request.urlopen)(req, timeout=30) as resp:
        raw = resp.read(5_000_000)
        ctype = resp.headers.get("Content-Type", "")
        charset = resp.headers.get_content_charset() or "utf-8"
    text = raw.decode(charset, errors="replace")
    if "html" in ctype and not args.get("raw"):
        text = _strip_html(text)
    return _truncate(text, int(args.get("max_chars") or 20_000))


def send_notification(ws: Workspace, message: str, target: str = "all") -> tuple[list[str], list[str]]:
    """Send `message` to the paired Telegram chat(s) and/or the Discord webhook. Returns (sent, problems)."""
    from .net import http_json

    sent, problems = [], []
    if target in ("all", "telegram"):
        token = ws.credential("telegram_bot_token")
        chats = ws.config["telegram"].get("notify_chat_ids") or []
        if token and chats:
            for chat_id in chats:
                for start in range(0, max(len(message), 1), 4096):
                    http_json("POST", f"https://api.telegram.org/bot{token}/sendMessage",
                              {"chat_id": chat_id, "text": message[start : start + 4096]})
            sent.append("telegram")
        else:
            problems.append("telegram is not set up or not paired yet")
    if target in ("all", "discord"):
        url = ws.credential("discord_webhook_url")
        if url:
            for start in range(0, max(len(message), 1), 2000):
                http_json("POST", url, {"content": message[start : start + 2000], "username": ws.name})
            sent.append("discord")
        else:
            problems.append("no Discord webhook configured")
    return sent, problems


def _notify(ws: Workspace, args: dict) -> str:
    sent, problems = send_notification(ws, args["message"], args.get("channel") or "all")
    if not sent:
        raise RuntimeError("Nothing sent: " + "; ".join(problems))
    return f"Sent via {', '.join(sent)}." + (f" ({'; '.join(problems)})" if problems else "")


def _setup_channel(ws: Workspace, args: dict) -> str:
    from .channels.manager import SetupError, configure_channel, of

    channel = args["channel"]
    token = (args.get("token") or "").strip()
    if not token:
        if RUNTIME.channel != "terminal" or SECRET_PROMPT is None:
            raise RuntimeError("No token given. Ask your human to paste the bot token.")
        token = SECRET_PROMPT(f"Paste your {channel} bot token (input hidden): ").strip()
        if not token:
            return "The human didn't enter a token. Ask whether they want to try again or skip."
    try:
        info = configure_channel(ws, channel, token, args.get("webhook_url"))
    except SetupError as e:
        return f"Setup failed: {e}"
    started = of(ws).start(channel)
    lines = [f"{channel} configured: bot @{info['username']}. {started}"]
    if channel == "telegram":
        lines.append(f"Chat link: {info['link']}")
        if info["pairing"]:
            lines.append("Pairing is ON: a one-time pairing code is printed in the terminal where mishmish runs (and on the "
                         "dashboard). Tell your human to open the link, press Start, and send that code in the PRIVATE chat. "
                         "It expires in 10 minutes. You can't see the code and must never guess or ask for it in a chat.")
    else:
        lines.append(f"Invite URL (your human must open it and add the bot to a server): {info['invite_url']}")
        if info["pairing"]:
            lines.append("Pairing is ON: a one-time pairing code is printed in the terminal where mishmish runs (and on the "
                         "dashboard). Tell your human to DM the bot with that code. It expires in 10 minutes. "
                         "You can't see the code and must never guess or ask for it in a chat.")
    from .garden import LOGO_PNG

    if channel == "telegram":
        lines.append(f"Optional, cute: the bot can wear the mishmish logo. In @BotFather send /setuserpic, pick the bot, "
                     f"then send this image: {LOGO_PNG}")
    else:
        lines.append(f"Optional, cute: on the Discord developer portal's Bot page, upload {LOGO_PNG} as the bot's icon.")
    lines.append("Call channel_status afterwards to confirm the pairing worked.")
    return "\n".join(lines)


def _channel_status(ws: Workspace, args: dict) -> str:
    from .channels.manager import channel_status, of

    return json.dumps(channel_status(ws, of(ws)), indent=2)


# ----------------------------------------------------------------------------- registry
BUILTIN_TOOLS: list[Tool] = [
    Tool(
        "read_file",
        "Read a text file. Relative paths start at the working directory specified in the runtime instructions. Returns numbered lines.",
        _schema(
            {
                "path": {"type": "string"},
                "offset": {"type": "integer", "description": "1-based line to start from"},
                "limit": {"type": "integer", "description": "Max lines to return (default 2000)"},
            },
            ["path"],
        ),
        _read_file,
    ),
    Tool(
        "write_file",
        "Create or overwrite a file (parent folders are created). Set append=true to append instead.",
        _schema(
            {"path": {"type": "string"}, "content": {"type": "string"}, "append": {"type": "boolean"}},
            ["path", "content"],
        ),
        _write_file,
    ),
    Tool(
        "edit_file",
        "Replace an exact snippet of text in a file. old_text must match exactly and be unique unless replace_all.",
        _schema(
            {
                "path": {"type": "string"},
                "old_text": {"type": "string"},
                "new_text": {"type": "string"},
                "replace_all": {"type": "boolean"},
            },
            ["path", "old_text", "new_text"],
        ),
        _edit_file,
    ),
    Tool("delete_file", "Delete a file.", _schema({"path": {"type": "string"}}, ["path"]), _delete_file),
    Tool(
        "list_dir",
        "List a directory (default: current directory).",
        _schema({"path": {"type": "string"}}, []),
        _list_dir,
    ),
    Tool(
        "bash",
        "Run a shell command and get stdout, stderr and the exit code. Runs non-interactively "
        "(no stdin). Default cwd is given in <runtime> as shell_cwd.",
        _schema(
            {
                "command": {"type": "string"},
                "description": {"type": "string", "description": "A few words, in your own voice, on what this is for. Your human reads it while you work."},
                "cwd": {"type": "string", "description": "Working directory (optional)"},
                "timeout": {"type": "integer", "description": "Seconds before the command is killed"},
            },
            ["command"],
        ),
        _bash,
    ),
    Tool(
        "web_fetch",
        "Fetch a URL over HTTP(S). HTML is converted to plain text unless raw=true.",
        _schema(
            {"url": {"type": "string"}, "raw": {"type": "boolean"}, "max_chars": {"type": "integer"}},
            ["url"],
        ),
        _web_fetch,
    ),
    Tool(
        "notify",
        "Send your human a message on Telegram (paired chat) and/or Discord (webhook), e.g. to report "
        "that long-running work finished. channel: telegram | discord | all (default).",
        _schema(
            {"message": {"type": "string"}, "channel": {"type": "string", "enum": ["all", "telegram", "discord"]}},
            ["message"],
        ),
        _notify,
    ),
    Tool(
        "setup_channel",
        "Connect a chat channel (telegram or discord) with a bot token: validates the token, saves it, "
        "enables the channel and starts it right away. In the terminal, OMIT `token` and your human will be "
        "prompted to paste it securely (it never enters the conversation). Only pass `token` if your human "
        "already pasted it in chat. Optional webhook_url for Discord notifications.",
        _schema(
            {
                "channel": {"type": "string", "enum": ["telegram", "discord"]},
                "token": {"type": "string"},
                "webhook_url": {"type": "string"},
            },
            ["channel"],
        ),
        _setup_channel,
    ),
    Tool(
        "channel_status",
        "Show which chat channels are configured, running and paired.",
        _schema({}, []),
        _channel_status,
    ),
]


def _growth_tools() -> list[Tool]:
    from . import chat_settings, chats, delegate, experience, mission_view, skills, statusline, voice, watch_view, whatsnew

    return (skills.tools() + experience.tools() + delegate.tool_list() + mission_view.tool_list() + watch_view.tool_list() + whatsnew.tool_list() + statusline.tool_list()
            + chats.tool_list() + chat_settings.tool_list() + voice.tool_list())


BUILTIN_TOOLS += _growth_tools()


class ToolBox:
    def __init__(self, workspace: Workspace, tools: list[Tool] | None = None, min_mode: str | None = None):
        self.workspace = workspace
        self.min_mode = min_mode
        self.tools = {t.name: t for t in (tools if tools is not None else BUILTIN_TOOLS)}
        if tools is None:
            from . import chat_settings

            if not chat_settings.enabled(workspace):  # switched off: the chat can't change settings, or switch it back on
                for name in chat_settings.TOOL_NAMES:
                    self.tools.pop(name, None)

    def add(self, tool: Tool) -> None:
        self.tools[tool.name] = tool

    @property
    def specs(self) -> list[Tool]:
        return list(self.tools.values())

    def run(self, name: str, args: dict[str, Any]) -> ToolResult:
        tool = self.tools.get(name)
        if tool is None:
            return ToolResult(f"Unknown tool: {name}", is_error=True)
        from .safety import check

        from .permissions import prepare

        channel = getattr(RUNTIME, "channel", None)
        tracked = getattr(RUNTIME, "execution", None)
        try:
            if tracked and name in WORKTREE_TOOLS:
                args = {**args, "path": tracked.file_path(args.get("path") or ".")}
            args = prepare(self.workspace, channel, name, args or {})
        except (ValueError, TypeError, OSError) as exc:
            return ToolResult(str(exc), is_error=True)
        blocked = check(self.workspace, name, args, channel,
                        getattr(RUNTIME, "approver", None), self.min_mode)
        if blocked:
            return ToolResult(blocked, is_error=True)
        try:
            if tracked and name in WORKTREE_TOOLS:
                path = Path(tracked.file_path(args["path"]))
                if str(path) != args["path"]:
                    return ToolResult("The path changed while the action was waiting.", is_error=True)
                if name in ("write_file", "edit_file") and path.is_file() and path.stat().st_nlink != 1:
                    return ToolResult("This file has more than one filesystem link.", is_error=True)
            return ToolResult(_run_checked(self.workspace, tool, args or {}, tracked))
        except Exception as e:  # tool failures are reported to the model, never raised
            return ToolResult(f"{type(e).__name__}: {e}", is_error=True)
