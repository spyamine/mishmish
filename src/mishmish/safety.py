"""Ask before acting: three safety modes, risk rules, "always allow" rules and approval requests.

Modes (config `safety.mode`, per-channel overrides in `safety.channels`):
- free     never asks (only if you choose it; Telegram, Discord and heartbeats stay careful until you choose a mode)
- careful  the default. Asks before risky actions: shell commands (except a safe list), project file changes,
           deleting files, connecting channels, unknown tools
- strict   asks before everything except reading

Each channel answers approval requests its own way: a prompt in the terminal, buttons on Telegram and
Discord. Nobody answering within `safety.timeout_seconds` means "no".
"""

from __future__ import annotations

import fnmatch
import re
import shlex
import threading
import time
import unicodedata
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .workspace import Workspace

MODES = ("free", "careful", "strict")
CHAT_CHANNELS = ("telegram", "discord")
GUARDED_CHANNELS = (*CHAT_CHANNELS, "heartbeat")
# These decide what the mishmish may do, so changing them always needs your OK (only `free` mode, chosen by you, skips it).
CONTROL_FILES = ("config.json", "config.local.json", "credentials.json")
# These steer later turns, including unattended ones, so a chat can't quietly rewrite them.
STEERING_FILES = ("HEARTBEAT.md", "AGENTS.md")

ALLOW, DENY, ALWAYS = "allow", "deny", "always"
ALLOW_SHELL_TURN = "allow_shell_turn"
SHELL_OK_WORDS = {"ok", "okay"}

READ_ONLY_TOOLS = {"read_file", "list_dir", "web_fetch", "channel_status", "use_skill", "recall_lessons", "whats_new", "queue_request",
                   "propose_delegation", "draft_mission", "draft_watch", "recall_chats", "show_settings"}  # these only write a note: the real decision is asked for separately
OWN_FOLDER_TOOLS = {"record_lesson", "lesson_applied", "create_skill", "write_note", "set_statusline", "new_chat", "change_settings",
                    "undo_settings_change"}  # set_statusline only proposes commands: you approve them  # only write inside the mishmish's own folder
FILE_WRITE_TOOLS = {"write_file", "edit_file"}
SHELL_OPERATORS = (";", "&", "|", ">", "<", "`", "$(", "\n")

DEFAULT_SAFE_COMMANDS = [
    "ls", "cat", "head", "tail", "pwd", "echo", "wc", "grep", "rg", "which", "date", "whoami", "uname",
    "df", "du", "tree", "printenv",
    "git status", "git diff", "git log", "git show", "git branch",
    "pytest", "python -m pytest", "python3 -m pytest", "npm test", "make test",
]
# Claude Code's own shell, reached through the permission prompt, only skips the question for these. Programs that run
# other programs or project code (env, test runners, git with its configured drivers) always ask; `rg --pre` runs a program.
PROMPT_SAFE_COMMANDS = ["ls", "cat", "head", "tail", "pwd", "wc", "grep", "which", "date", "whoami", "uname", "df", "du",
                        "git status"]  # no `tree` (-o writes a file)


# For these programs the second word matters ("git status" vs "git push"), so "always" remembers both.
TWO_WORD_PROGRAMS = {"git", "npm", "pnpm", "yarn", "npx", "docker", "kubectl", "pip", "pip3", "uv", "cargo", "go",
                     "make", "brew", "apt", "apt-get", "gh", "python", "python3", "node", "systemctl", "terraform"}


@dataclass
class ApprovalRequest:
    tool: str
    args: dict[str, Any]
    summary: str  # one line, e.g. "digging in the soil: rm -rf build/"
    verb: str  # garden verb, e.g. "digging in the soil"
    detail: str  # the exact thing that will happen
    reason: str  # why we ask
    always_label: str  # what "always" would allow
    rule: dict  # the rule saved on "always"
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    offer_always: bool = True  # False: a one-time decision, so no "always" answer is offered or accepted
    choices: list[tuple[str, str]] = field(default_factory=list)  # (value, label): pick one instead of allow/deny
    grant: Any = None  # exactly what a yes is good for, and until when (policy.Grant)

    def headline(self, name: str) -> str:
        """e.g. "Mishmish asks before digging in the soil (shell command)"."""
        return f"{name} asks before {self.verb} ({self.reason})"


Approver = Callable[[ApprovalRequest], str]  # returns ALLOW | DENY | ALWAYS


def shell_approval_for_turn(ask: Approver) -> Approver:
    """Remember explicit shell consent in this turn's approver, without saving a rule."""
    allowed = False
    lock = threading.Lock()

    def approve(request: ApprovalRequest) -> str:
        nonlocal allowed
        if request.tool != "bash":
            return ask(request)
        with lock:
            if allowed:
                return ALLOW
            answer = ask(request)
            if answer == ALLOW_SHELL_TURN:
                allowed = True
                return ALLOW
            return answer

    return approve


# ----------------------------------------------------------------------------- what you approve must be visible
_LONG_BLANKS = re.compile(r"[ \t]{21,}|\n{3,}")
MAX_QUESTION_LINES = 15


def _hidden_char(char: str) -> bool:
    """Control and format characters can erase a line, move the cursor or reorder text on screen."""
    return char not in "\n\t" and unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp", "Cs", "Co", "Cn")


def is_plain(text: str, max_lines: int = MAX_QUESTION_LINES) -> bool:
    """Would you really see all of this? Rejects hidden characters, padding that pushes text off screen, and code fences
    that could break out of a chat's quoted block. Ordinary text in any language passes."""
    return (not any(_hidden_char(c) for c in text) and not _LONG_BLANKS.search(text) and "```" not in text
            and text.count("\n") < max_lines)


def printable(text: str) -> str:
    """Shows hidden characters as visible codes, so text can't rewrite what a terminal displays."""
    return "".join(c.encode("unicode_escape").decode() if _hidden_char(c) else c for c in text)


# ----------------------------------------------------------------------------- config helpers
def mode_for(ws: Workspace, channel: str | None) -> str:
    cfg = ws.config["safety"]
    mode = (cfg.get("channels") or {}).get(channel or "")
    if not mode:
        mode = cfg.get("mode") or "careful"
        # A stolen chat account could otherwise run commands here. Heartbeats count too: they run unattended, from a
        # checklist a chat can change. All of them stay careful until you choose a mode on this computer.
        if channel in (*GUARDED_CHANNELS, "scheduled") and mode == "free" and not ws.safety_mode_chosen():
            mode = "careful"
    from .permissions import profile

    level = profile(ws, channel)
    if level != "legacy":
        return "strict" if level == "assistant" else "careful"
    return mode if mode in MODES else "careful"  # unknown values fail safe


def set_mode(ws: Workspace, mode: str) -> list[str]:
    """Set the main mode, and tighten any channel's own mode that is looser than it (a terminal that was made `free` at
    `mishmish init` must not stay free after you say `strict`). A `free` pin is simply dropped, so the channel follows the
    main mode. Any other pin is raised to the new mode, never deleted: a pin on Telegram must not vanish and leave it open
    the day you say `free`. Returns the channels that were changed."""
    rank = {m: i for i, m in enumerate(MODES)}  # free < careful < strict
    channels = dict(ws.config["safety"].get("channels") or {})
    changed = []
    for channel, own in sorted(channels.items()):
        if rank.get(own, 1) < rank.get(mode, 1):
            changed.append(channel)
            if own == "free":
                del channels[channel]
            else:
                channels[channel] = mode
    ws.save_config({"safety": {"mode": mode}})
    if changed:
        ws.save_config({"safety": {"channels": None}})  # replace, not merge, so removals stick
        ws.save_config({"safety": {"channels": channels}})
    return changed


def safe_commands(ws: Workspace) -> list[str]:
    return list(ws.config["safety"].get("safe_commands") or DEFAULT_SAFE_COMMANDS)


def rules(ws: Workspace) -> list[dict]:
    """What you always allow here. In a folder that was copied, that was said about another project (see registry.py)."""
    from . import registry

    found = list(ws.config["safety"].get("rules") or [])
    return found if found and registry.identity(ws) else []


def add_rule(ws: Workspace, rule: dict) -> None:
    current = rules(ws)
    if rule not in current:
        ws.save_config({"safety": {"rules": current + [rule]}})


def describe_rule(rule: dict) -> str:
    tool = rule.get("tool", "?")
    if "prefix" in rule:
        return f'{tool}: commands starting with "{rule["prefix"]}"'
    if "path" in rule:
        return f"{tool}: files matching {rule['path']}"
    return f"{tool}: always"


# ----------------------------------------------------------------------------- matching
def _tokens(command: str) -> list[str] | None:
    if any(op in command for op in SHELL_OPERATORS):
        return None  # chained/redirected commands are never auto-approved
    try:
        return shlex.split(command)
    except ValueError:
        return None


def _starts_with(tokens: list[str], prefix: str) -> bool:
    words = prefix.split()
    return bool(words) and tokens[: len(words)] == words


def is_safe_command(command: str, safe: list[str]) -> bool:
    tokens = _tokens(command)
    return bool(tokens) and any(_starts_with(tokens, entry) for entry in safe)


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except ValueError:
        return False


def _project_relative(ws: Workspace, path: Path) -> str:
    try:
        return path.resolve().relative_to(ws.project_root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def rule_matches(ws: Workspace, rule: dict, tool: str, args: dict) -> bool:
    if rule.get("tool") != tool:
        return False
    if "prefix" in rule:
        tokens = _tokens(str(args.get("command", "")))
        return bool(tokens) and _starts_with(tokens, rule["prefix"])
    if "path" in rule:
        if not args.get("path"):
            return False
        path = _project_relative(ws, ws.resolve(str(args["path"])))
        if rule["path"] == "*" and "/" in path:
            return False  # saved for a file at the top of the project: not for every file on this computer
        return fnmatch.fnmatch(path, rule["path"])
    return True


# ----------------------------------------------------------------------------- the decision
def _own_file(ws: Workspace, args: dict, names: tuple[str, ...]) -> bool:
    """Does this path resolve to one of these files in the mishmish's folder? (Symlinks and `..` can't hide it, and case
    is ignored because macOS and Windows folders usually ignore it too.)"""
    target = str(ws.resolve(str(args.get("path", ""))).resolve()).casefold()
    return any(target == str((ws.root / name).resolve()).casefold() for name in names)


def needs_approval(ws: Workspace, tool: str, args: dict, mode: str, channel: str | None = None,
                   safe: list[str] | None = None) -> str | None:
    """Why this call needs a human OK under `mode`, or None if it can run right away."""
    if mode == "free" or tool in READ_ONLY_TOOLS:
        return None
    if tool == "transcribe_audio":  # reading, once voice is set up; the first use downloads to this computer
        from . import voice

        return None if voice.is_ready() else "sets up speech-to-text on this computer (a one-time download)"
    if tool in (*FILE_WRITE_TOOLS, "delete_file"):  # checked before "always allow" rules: a rule can't pre-approve these
        if _own_file(ws, args, CONTROL_FILES):
            return "changes the mishmish's own settings or keys"
        if channel in (*GUARDED_CHANNELS, "scheduled") and _own_file(ws, args, STEERING_FILES):
            return "changes instructions that later turns will follow"
    if any(rule_matches(ws, r, tool, args) for r in rules(ws)):
        return None
    if tool == "manage_voice":  # looking is reading; installing, deleting and settings reach every project
        from . import voice

        return voice.approval_reason(args)
    if mode == "strict":
        return "strict mode: every action except reading needs your OK"

    # careful
    if tool == "bash":
        if is_safe_command(str(args.get("command", "")), safe if safe is not None else safe_commands(ws)):
            return None
        return "shell command"
    if tool in FILE_WRITE_TOOLS:
        path = ws.resolve(str(args.get("path", "")))
        return None if _inside(path, ws.root) else "changes a file outside the mishmish's own folder"
    if tool == "delete_file":
        path = ws.resolve(str(args.get("path", "")))
        if path.resolve() == (ws.root / "BOOTSTRAP.md").resolve():
            return None  # retiring the birth ritual is always fine
        return "deletes a file"
    if tool == "notify":
        return None  # messaging *you* is fine
    if tool in OWN_FOLDER_TOOLS:
        return None  # like writing its own memory files
    if tool == "share_experience":
        return "shares lessons or skills with other mishmishes (the hive)"
    if tool == "setup_channel":
        return "connects a new chat channel"
    return f"'{tool}' is not a built-in tool"


def build_request(ws: Workspace, tool: str, args: dict, reason: str) -> ApprovalRequest:
    from .garden import tool_verb

    verb = tool_verb(tool)[0]
    if tool == "bash":
        command = str(args.get("command", ""))
        tokens = _tokens(command) or command.split()[:1] or ["?"]
        prefix = " ".join(tokens[:2]) if tokens[0] in TWO_WORD_PROGRAMS and len(tokens) > 1 else tokens[0]
        detail = command
        rule, always = {"tool": "bash", "prefix": prefix}, f'commands starting with "{prefix}"'
    elif "path" in args:
        path = ws.resolve(str(args["path"]))
        rel = _project_relative(ws, path)
        folder = rel.rsplit("/", 1)[0] + "/*" if "/" in rel else "*"
        detail = f"{tool} {rel}"
        rule, always = {"tool": tool, "path": folder}, f"{tool} for files matching {folder}"
    else:
        shown = ", ".join(f"{k}={str(v)[:60]}" for k, v in args.items() if k != "token")
        detail = f"{tool} {shown}".strip()
        rule, always = {"tool": tool}, f"{tool}, always"
    return ApprovalRequest(tool, args, f"{verb}: {detail[:120]}", verb, detail, reason, always, rule)


DENIED_MESSAGE = (
    "Your human did not approve this action{why}. Don't retry it or work around it. Explain what you wanted "
    "to do and why, or ask them how they'd like to proceed."
)
NOBODY_MESSAGE = (
    "Nobody can approve actions right now ({why}). Don't do this now. If it matters, mention in your reply "
    "that it needs your human's OK, with the exact command or file."
)


ANSWER_GRACE = 30  # seconds: an answer given just in time still has to travel


def check(ws: Workspace, tool: str, args: dict, channel: str | None, approver: Approver | None,
          min_mode: str | None = None, safe: list[str] | None = None) -> str | None:
    """Gate one tool call. Returns None to proceed, or a message explaining why it was not run.

    What may happen is decided in policy.py. This asks when it has to, and then decides again: a yes is only good while the
    settings it was given under still hold. `min_mode` is the loosest mode this brain may run in (a local worker)."""
    from . import policy, registry
    from .tools import RUNTIME

    if "channel" not in RUNTIME.__dict__:  # a new thread that nobody said what it works for (see tools.set_turn)
        return "This thread has no turn or task to act for, so nothing was done."
    attempt = getattr(RUNTIME, "execution", None)
    if attempt:
        refused = attempt.refusal(ws, tool, channel)
        if refused:
            return refused
        min_mode = attempt.ceiling if min_mode is None else MODES[max(MODES.index(min_mode), MODES.index(attempt.ceiling))]
    ended = policy.stopped(ws, channel)
    if ended:
        return ended

    def decide(place: Workspace):
        return policy.tool(place, tool, args, channel, min_mode=min_mode, safe=safe)

    decision = decide(ws)
    if decision.effect == policy.DENY:
        return decision.reason
    if decision.allowed:
        return None
    request = build_request(ws, tool, args, decision.reason)
    if decision.once or decision.scope.shared or registry.refusal(ws):  # a rule would count everywhere, and only the owner makes those
        request.offer_always = False
    if decision.once:
        if tool == "bash":
            request.tool = "project_command"
            request.detail = f"Working directory: {args.get('cwd') or ws.project_root}\n{request.detail}"
    if approver is None and not attempt:
        return NOBODY_MESSAGE.format(why=f"{decision.scope.mode} mode, no one to ask on '{channel or 'this channel'}'")
    until = time.time() + float(ws.config["safety"].get("timeout_seconds") or 600) + ANSWER_GRACE
    grant = request.grant = policy.grant(ws, tool, args, until)
    if attempt:
        from .work_approval import wait

        request.offer_always = False
        return wait(ws, request, decision, decide, lambda: policy.grant(ws, tool, args, until),
                    getattr(RUNTIME, "approval_notice", None))
    try:  # the file too: while a turn runs, `ws` deliberately doesn't see what was written to it from elsewhere
        saved = decide(Workspace(ws.root))
        answer = approver(request)
    except Exception as e:
        return DENIED_MESSAGE.format(why=f" (approval failed: {e})")
    if answer != ALLOW and not (answer == ALWAYS and request.offer_always):
        return DENIED_MESSAGE.format(why="" if answer == DENY else f" ({answer})")
    try:
        stale = (policy.stale(grant, decision, decide(ws), policy.grant(ws, tool, args, until))
                 or policy.stale(grant, saved, decide(Workspace(ws.root)), grant) or policy.attempt_over(ws, grant)
                 or policy.stopped(ws, channel))
    except Exception as e:
        stale = f"Your settings couldn't be read again after the answer, so nothing was done ({e})."
    if stale:
        return stale
    if answer == ALWAYS:
        add_rule(ws, request.rule)
    return None
