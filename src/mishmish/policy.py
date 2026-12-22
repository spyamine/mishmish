"""The one place that decides what a request may do here: allowed, ask first, or refused, with the reason.

Two questions are answered. `work` says who may list, inspect, start, resume, stop, steer or approve tracked work. `tool`
says whether one tool call may run. Neither asks anybody: `safety.check` does the asking, and decides again once you have
answered, because settings can change while a question waits. Where two restrictions meet, the stricter one wins.

A conversation is **shared** when somebody other than the owner can write in it or read the answer: every group, and the
private chat of an account that isn't linked to you (see owner.py). What is private stays out of shared conversations: your
tracked work, other conversations, notes about you, keys and settings. A shell can read all of that, so shared
conversations have none, and a brain that can't give up its own shell doesn't answer there.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import owner, registry
from .execution import SCHEDULED
from .workspace import CHANNEL_ID_KEYS, PERSONAL_PATTERNS, PRIVATE_PATTERNS, Workspace

ALLOW, ASK, DENY = "allow", "ask", "deny"
CHATS = tuple(CHANNEL_ID_KEYS)  # telegram, discord

READS = ("list", "status")
WORK = (*READS, "start", "review", "resume", "once", "stop", "steer", "approve", "accept", "check",
        "plan")  # "plan": draft or edit a mission, which runs nothing until the owner approves it

FILE_TOOLS = ("read_file", "list_dir", "write_file", "edit_file", "delete_file")
WRITES = ("write_file", "edit_file", "delete_file")
PATH_ARGS = ("path", "cwd", "source", "file", "folder")
# All a shared conversation has. Nobody's yes there can add to it, because the people there aren't all you, so a new tool
# stays out until somebody decides it is safe here: nothing that changes settings, or that later turns will read.
SHARED_TOOLS = (*FILE_TOOLS, "transcribe_audio", "web_fetch", "notify", "use_skill", "recall_lessons", "recall_chats", "new_chat",
                "whats_new", "propose_delegation", "queue_request", "brain_status", "show_queue", "mishmish_help")
OWNER_ONLY = {"bash": "run shell commands", "setup_channel": "connect a chat channel", "change_settings": "change settings",
              "undo_settings_change": "change settings", "manage_voice": "change settings", "set_statusline": "change settings",
              "record_lesson": "teach lessons that other conversations read", "create_skill": "teach skills that other conversations read",
              "lesson_applied": "say which of the owner's lessons helped",
              "write_note": "write in the owner's notes"}  # how to say it
# In the project, what programs run or follow by themselves. In the mishmish's own folder everything steers it.
# `_steers` adds what learning.py takes your preferences from.
STEERING_FOLDERS = {".git", ".claude", ".codex", ".github", ".husky", ".vscode"}
STEERING_FILES = {"agents.override.md", ".mcp.json", ".envrc"}


@dataclass(frozen=True)
class Scope:
    """What the decision covers. If any of it changes while you are being asked, the answer is no longer good."""
    project: str
    channel: str | None
    profile: str
    mode: str
    shared: bool


@dataclass(frozen=True)
class Decision:
    effect: str
    reason: str = ""
    scope: Scope | None = None
    once: bool = False  # a yes covers this one action, never the next

    @property
    def allowed(self) -> bool:
        return self.effect == ALLOW


# ----------------------------------------------------------------------------- whose conversation is this
def is_shared(ws: Workspace, channel: str | None, person: object = "", private: bool = False) -> bool:
    """Can somebody other than the owner write here or read the answer? Not knowing counts as yes."""
    return channel in CHATS and not (private and owner.is_you(ws, channel, person))


def shared_now(ws: Workspace, channel: str | None) -> bool:
    """The same, for the turn running on this thread. Who is asking comes from the connection (see tools.set_turn)."""
    from .tools import RUNTIME

    mine = getattr(RUNTIME, "channel", None) == channel
    return is_shared(ws, channel, getattr(RUNTIME, "person", "") if mine else "",
                     bool(getattr(RUNTIME, "private", False)) if mine else False)


OWNER, SHARED = "owner", "shared"  # who can read a conversation. Each one has the same readers for its whole life.
ACCESS_CHANGED = ("Who can read this chat changed while I was working, so I stopped here. What was said before is kept for the "
                  "owner. Send your message again to start fresh.")
LIMIT_CHANGED = ("This was asked when this place had other permissions, so I stopped here. It stays saved until the owner decides "
                 "(mishmish brain queue).")


class AccessChanged(Exception):
    """Nothing from this conversation may go to a brain any more."""

    def __init__(self, text: str = ACCESS_CHANGED):
        super().__init__(text)


def stopped(ws: Workspace, channel: str | None) -> str | None:
    """Why this turn may not go on, or None."""
    if not access_changed(ws, channel):
        return None
    return LIMIT_CHANGED if over_limit(ws, channel) else ACCESS_CHANGED


def access(ws: Workspace, channel: str | None) -> str:
    return SHARED if shared_now(ws, channel) else OWNER


def access_changed(ws: Workspace, channel: str | None) -> bool:
    """Since the turn on this thread started. It matters both ways: an account linked meanwhile must not pull what is
    private into a conversation that guests could read."""
    from .tools import RUNTIME

    started = getattr(RUNTIME, "access", "")
    return bool(started) and started != access(ws, channel) or over_limit(ws, channel)


# ----------------------------------------------------------------------------- work that was asked for earlier
def rights(ws: Workspace, channel: str | None, person: object = "", private: bool = False) -> frozenset[str]:
    """What a conversation may do right now, as names. One that has all the names of another may do at least as much, so
    "no more than before" is a question of sets, and what can't be compared counts as more."""
    from .permissions import directory, profile
    from .providers.codex_backend import CodexBackend
    from .safety import MODES, mode_for, rules, safe_commands

    safety, codex = ws.config["safety"], ws.config["codex"]
    found = set() if is_shared(ws, channel, person, private) else {OWNER}
    found |= {f"mode:{name}" for name in MODES[MODES.index(mode_for(ws, channel)):]}  # from free to strict: each has the next ones too
    found |= {"assistant": set(), "developer": {"profile:developer"}, "autonomous": {"profile:developer", "profile:autonomous"},
              "legacy": {"profile:legacy"}}[profile(ws, channel)]
    found |= {f"rule:{json.dumps(rule, sort_keys=True, default=str)}" for rule in rules(ws)}
    found |= {f"safe:{command}" for command in safe_commands(ws)} | {f"read:{path}" for path in safety.get("read_paths") or []}
    found |= {"home": {"reach:home"}, "everything": {"reach:home", "reach:everything"}}.get(str(safety.get("reach")), set())
    box = "danger-full-access" if codex.get("bypass_sandbox") else codex.get("sandbox") or "workspace-write"
    found |= {"read-only": set(), "workspace-write": {"codex:write"}}.get(box, {"codex:write", "codex:everything"})
    for name, place in (("shell", directory(ws, channel)), ("codex", CodexBackend(ws).working_directory(channel))):
        if place != ws.root:  # its own folder is the least: the project holds it
            found.add(f"{name}-starts:{'project' if place == ws.project_root else place}")
    return frozenset(found | {f"codex:{arg}" for arg in codex.get("extra_args") or []})


@dataclass
class Limit:
    """The most that what runs under it may do, and whether it stopped because it could have done more."""
    rights: frozenset[str]
    broken: bool = field(default=False, compare=False)


@contextmanager
def at_most(allowed):
    """Hold everything this thread runs to the rights a request was made with. Turns started inside can't lift it. If the
    conversation may do more by then, or others can read it, the turn stops: it is never carried on with other rights."""
    from .tools import RUNTIME

    before, RUNTIME.limit = getattr(RUNTIME, "limit", None), Limit(frozenset(allowed))
    try:
        yield RUNTIME.limit
    finally:
        RUNTIME.limit = before


def over_limit(ws: Workspace, channel: str | None) -> bool:
    from .tools import RUNTIME

    limit = getattr(RUNTIME, "limit", None)
    if not limit:
        return False
    now = rights(ws, channel, getattr(RUNTIME, "person", ""), bool(getattr(RUNTIME, "private", False)))
    limit.broken = limit.broken or not now <= limit.rights or (OWNER in limit.rights) != (OWNER in now)
    return limit.broken


def grants(ws: Workspace, channel: str | None) -> str:
    """A name for the tools a brain is given here. A provider's own thread is never continued under another one."""
    from .permissions import profile

    return profile(ws, channel) + ("+shared" if shared_now(ws, channel) else "")


# ----------------------------------------------------------------------------- what is private
def _private_names() -> tuple[set[str], set[str]]:
    patterns = [p for p in (*PRIVATE_PATTERNS, *PERSONAL_PATTERNS) if "*" not in p]
    return {p.rstrip("/").casefold() for p in patterns if p.endswith("/")}, {p.casefold() for p in patterns if not p.endswith("/")}


def _computer_places() -> list[Path]:
    """Where programs keep keys and past conversations on this computer."""
    from . import homestore, usage
    from .providers.claude_code import SECRET_PLACES

    places = [Path(p).expanduser() for p in (*SECRET_PLACES, "~/.claude")]
    return [*places, homestore.home(), usage.codex_home(None), *(Path(os.environ[k]) for k in ("CLAUDE_CONFIG_DIR",) if os.environ.get(k))]


def _same(a: Path, b: Path) -> bool:
    if str(a).casefold() == str(b).casefold():
        return True
    try:
        return os.path.samefile(a, b)  # a folder can be reached by more than one name
    except OSError:
        return False


def private_place(ws: Workspace, path: Path, session: str | None = None) -> str | None:
    """What a path holds, when that is private. Links and `..` are followed first; upper and lower case are the same."""
    path = Path(path).resolve()
    folders, files = _private_names()
    for base in (path, *path.parents):
        home = base.parent
        if not (_same(home, ws.root) or home.name.casefold() in (".mishmish", ".minion")):
            continue
        name = base.name.casefold()
        real = next((p.name.casefold() for p in _listed(home) if _same(p, base)), name)
        if name == "inbox" and session and path != base and path.relative_to(base).parts[0] == inbox_name(session):
            return None  # what this conversation itself was sent
        if {name, real} & folders or (path == base and {name, real} & files):
            return f"{base.name} is private to the owner"
        if name == "experience":
            inside = path.relative_to(base).as_posix().casefold()
            if f"experience/{inside}" in files or any(f"experience/{inside}/".startswith(f"{f}/") for f in folders):
                return "it is private to the owner"
            from .experience import is_private_file

            if path.is_file() and is_private_file(path):
                return "that lesson is private to the owner"
    if any(path == place or path.is_relative_to(place) for place in map(_resolved, _computer_places())):
        return "it can hold keys or other conversations"
    return None


def _listed(folder: Path) -> list[Path]:
    try:
        return list(folder.iterdir())
    except OSError:
        return []


def _resolved(path: Path) -> Path:
    try:
        return path.resolve()
    except OSError:
        return path


def inbox_name(session: str) -> str:
    return "".join(c if c.isalnum() or c in "_.-" else "_" for c in session)


def _holds_secrets(ws: Workspace, path: Path) -> bool:
    """By its name: keys, passwords and logins that a project may have lying around."""
    from .legume import SECRET_FOLDERS, SECRET_NAMES

    parts = path.relative_to(ws.project_root).parts if path.is_relative_to(ws.project_root) else path.parts
    return bool(SECRET_NAMES.match(path.name) or path.suffix.casefold() in (".p12", ".pfx")
                or SECRET_FOLDERS & {part.casefold() for part in parts})


def _steers(ws: Workspace, path: Path) -> bool:
    """Would programs or brains on this computer run or follow what is written there?"""
    from .learning import AGENT_FILES, AGENT_GLOBS

    folders = STEERING_FOLDERS | {pattern.split("/")[0].casefold() for pattern in AGENT_GLOBS}
    files = STEERING_FILES | {name.split("/")[-1].casefold() for name in AGENT_FILES}
    parts = path.relative_to(ws.project_root).parts if path.is_relative_to(ws.project_root) else path.parts
    return bool(folders & {part.casefold() for part in parts}) or path.name.casefold() in files


def own_file(ws: Workspace, path: Path, session: str | None) -> Path | None:
    """The same path under `ws.root`, when it is in the mishmish's own folder and not what this conversation itself was sent."""
    home = next((base for base in (path, *path.parents) if _same(base, ws.root)), None)
    if home is None or path == home:
        return None
    inside = path.relative_to(home).parts
    if inside[0].casefold() == "inbox" and session and len(inside) > 1 and inside[1] == inbox_name(session):
        return None
    return ws.root.joinpath(*inside)


def _unapproved(ws: Workspace, tool: str, path: Path, session: str | None) -> bool:
    """In the mishmish's own folder, others read what you approved, and file names alone can say what a lesson is about."""
    own = own_file(ws, path, session)
    if own is None:
        return False
    from .knowledge import open_to_others

    return tool == "list_dir" or not open_to_others(ws, own)


def readable_text(ws: Workspace, path: Path) -> str | None:
    """For a tool that opens a file: the text this conversation gets instead of the file's own, or None when that is the same."""
    from .tools import RUNTIME

    if not shared_now(ws, getattr(RUNTIME, "channel", None)):
        return None
    own = own_file(ws, Path(path).resolve(), getattr(RUNTIME, "session", None))
    if own is None:
        return None
    from .knowledge import for_others

    text = for_others(ws, own)
    if text is None:  # it was allowed a moment ago
        raise PermissionError("The owner hasn't said that others may read it.")
    return text


def _shared_refusal(ws: Workspace, tool: str, args: dict, session: str | None) -> str | None:
    """Why a shared conversation can't do this, whatever anyone there answers."""
    if tool not in SHARED_TOOLS:
        return f"can't {OWNER_ONLY.get(tool, f'use {tool}')}"
    for key in PATH_ARGS:
        raw = args.get(key)
        if raw is None and not (tool == "list_dir" and key == "path"):
            continue
        if not isinstance(raw or ".", str):
            return "can only use a plain file path"
        named = Path(os.path.abspath(ws.resolve(raw or ".")))
        path = named.resolve()
        if not path.is_relative_to(ws.project_root):
            return "can't reach files outside the project"
        private = private_place(ws, path, session)
        if private:
            return f"can't open {raw!r}: {private}"
        if tool not in WRITES and _unapproved(ws, tool, path, session):
            return f"can't open {raw!r}: the owner hasn't said that others may read it"
        if _holds_secrets(ws, path) or _holds_secrets(ws, named):
            return f"can't open {raw!r}: it can hold keys or passwords"
        if tool in WRITES:
            own = any(_same(base, ws.root) for base in (path, *path.parents))
            if own or _steers(ws, path) or _steers(ws, named):
                return f"can't change {raw!r}: it steers what runs on this computer"
    return None


SHARED_MESSAGE = ("This conversation {why}. Only the owner can, on their computer or in a private chat with an account they "
                  "linked (mishmish owner). Don't work around it.")


# ----------------------------------------------------------------------------- one tool call
def scope(ws: Workspace, channel: str | None, min_mode: str | None = None, shared: bool | None = None) -> Scope:
    from .permissions import profile
    from .safety import MODES, mode_for

    mode = mode_for(ws, channel)
    if min_mode and MODES.index(min_mode) > MODES.index(mode):
        mode = min_mode
    return Scope(str(ws.root), channel, profile(ws, channel), mode, shared_now(ws, channel) if shared is None else shared)


def tool(ws: Workspace, name: str, args: dict, channel: str | None, *, shared: bool | None = None,
         min_mode: str | None = None, safe: list[str] | None = None) -> Decision:
    """May this call run? `min_mode` is the loosest mode this brain may have, whatever yours is (a small local model)."""
    from .permissions import review
    from .safety import needs_approval
    from .tools import RUNTIME

    here = scope(ws, channel, min_mode, shared)
    if here.shared:
        why = _shared_refusal(ws, name, args, getattr(RUNTIME, "session", None))
        if why:
            return Decision(DENY, SHARED_MESSAGE.format(why=why), here)
    project = review(ws, channel, name, args)
    if project == DENY:
        return Decision(DENY, "Blocked by project permissions. Only the owner can change /permissions.", here)
    if getattr(RUNTIME, "execution", None) and name in ("write_file", "edit_file"):
        return Decision(ASK, "changes a file in the task checkout through Mishmish", here, once=True)
    if project == ALLOW and min_mode is None:
        return Decision(ALLOW, "allowed by your project permissions", here)
    if project == ASK:
        return Decision(ASK, "requires one-time project approval", here, once=True)
    reason = needs_approval(ws, name, args, here.mode, channel, safe)
    return Decision(ASK, reason, here) if reason else Decision(ALLOW, "", here)


@dataclass(frozen=True)
class Grant:
    """What one yes is good for: this action, in this project, by this attempt, until then."""
    project: str  # its identity (registry.py), not its folder
    task: str  # the tracked task, or "" outside tracked work
    attempt: str  # the number of the attempt at that task, or else this turn
    action: str
    expires_at: float


def grant(ws: Workspace, tool_name: str, args: dict, expires_at: float) -> Grant:
    from .tools import RUNTIME

    action = hashlib.sha256(json.dumps([tool_name, args], sort_keys=True, default=str).encode("utf-8", "replace")).hexdigest()
    context = getattr(RUNTIME, "execution", None)  # tracked work says for itself what it is
    task, attempt = (context.task, context.attempt) if context else (getattr(RUNTIME, "task", ""), getattr(RUNTIME, "attempt", ""))
    return Grant(registry.name(ws), str(task), str(attempt), action, expires_at)


def attempt_running(ws: Workspace, task: str, attempt: str) -> bool:
    from .tasks import Tasks

    try:
        store = Tasks(ws)
        if not store.path.is_file():
            return False
        with store._db() as db:
            return store.active_attempt(db, task, int(attempt))
    except Exception:  # a task that can't be found or read has no attempt to allow anything for
        return False


def attempt_over(ws: Workspace, given: Grant) -> str | None:
    """Why a yes for tracked work no longer counts: its attempt ended, or another one took over, while you were asked."""
    if not given.task or attempt_running(ws, given.task, given.attempt):
        return None
    return "The attempt that asked for this is over, so nothing was done. Resume the task and it can ask again."


def stale(given: Grant, before: Decision, now: Decision, wanted: Grant) -> str | None:
    """Why a yes no longer counts, or None. `now` is the decision made again, and `wanted` what is about to be done."""
    if now.effect == DENY:
        return now.reason
    if time.time() > given.expires_at:
        return "That approval came too late, so nothing was done. If it is still wanted, ask again."
    if given != wanted:
        return "That approval was for something else, so nothing was done. Ask again."
    if now.effect == ASK and now.scope != before.scope:
        return "Permissions changed while the question was waiting, so nothing was done. If it is still wanted, ask again."
    return None


# ----------------------------------------------------------------------------- tracked work
def attempt_mode(ws: Workspace, channel: str | None, previous: str | None = None) -> str:
    """What a worker may do. Resuming from a looser channel never gives a task more than its earlier attempt had."""
    from .safety import mode_for

    return "strict" if "strict" in (mode_for(ws, channel), previous) else "careful"


def work(ws: Workspace, operation: str, *, project: object, origin: str, person: object = "", private: bool = False,
         helper: bool = False, task_mode: str | None = None, project_id: str = "") -> Decision:
    """May this person do that to tracked work, from here? Decided before any lookup, so a refusal reveals nothing.

    `project_id` is which project the request was made for, and decides when it is known: another one may be in that folder by now.
    `task_mode` is what the task's latest attempt was allowed. Stopping needs no more than being the owner; everything that
    lets work go further also needs a profile that allows work."""
    from .permissions import profile

    here = replace(scope(ws, origin, shared=is_shared(ws, origin, person, private)), mode=attempt_mode(ws, origin, task_mode))

    def no(reason: str) -> Decision:
        return Decision(DENY, reason, here)

    if operation not in WORK:
        return no(f"Choose one of: {', '.join(WORK)}.")
    if project_id != registry.identity(ws) if project_id else Path(str(project)).resolve() != ws.root.resolve():
        return no(WRONG_PROJECT)
    unsettled = operation not in READS and registry.refusal(ws)
    if unsettled:
        return no(unsettled)
    if operation not in (*READS, "stop") and profile(ws, origin) == "assistant":
        return no("Delegation is disabled in the assistant profile.")
    if origin == SCHEDULED and (person or from_a_turn() or operation not in (*READS, "start", "review", "resume")):
        return no("Scheduled work can only start or resume tasks, and never from a brain or a chat account.")
    if origin == "heartbeat" or helper:
        return no("Only a human in an interactive channel can start or inspect a delegate task.")
    if operation in ("accept", "check") and from_a_turn():
        return no(OWNER_DECIDES)
    if operation == "once" or (operation == "start" and not private):
        return Decision(ALLOW, "one-off work leaves no record", here)  # it runs with what this conversation may use
    if not private:
        return no("Open the bot in a private chat to manage delegate tasks.")
    if not owner.is_you(ws, origin, person):
        return no(owner.how_to_link(origin, person) + (" One-off work is fine: /delegate once codex|claude_code TASK"
                                                       if operation == "start" else ""))
    return Decision(ALLOW, "", here)


def knowledge(ws: Workspace, channel: str | None, person: object = "", private: bool = False) -> Decision:
    """May this person see and change what the mishmish knows, and decide who reads it? Only you, yourself: a brain's tools never
    get here, and neither does a command run by a helper."""
    from .compat import getenv

    here = scope(ws, channel, shared=is_shared(ws, channel, person, private))
    if channel == "heartbeat" or getenv("HELPER") or getenv("TURN"):
        return Decision(DENY, "Only the owner decides about knowledge, never a brain, a check-in or a helper.", here)
    if here.shared:
        return Decision(DENY, "Only the owner can do that, on their computer or in a private chat with an account they linked (mishmish owner).", here)
    return Decision(ALLOW, "", here)


OWNER_DECIDES = "Only the owner approves, steers, reviews and accepts tracked work, never a brain or anything it starts."


def from_a_turn() -> bool:
    """Is this process something a brain or a helper started? Then it isn't the owner, whatever channel it uses."""
    from .compat import getenv

    return bool(getenv("TURN") or getenv("HELPER"))


WRONG_PROJECT = "This was meant for another project. Open that project, or reload this page."


# ----------------------------------------------------------------------------- which brain may answer
def confines(provider: object) -> bool:
    """Can this brain's own program be held to the mishmish's checked tools? Brains we call step by step always are."""
    return not hasattr(provider, "run_turn") or bool(getattr(provider, "confines", False))


def brain(ws: Workspace, provider: object, channel: str | None, label: str = "This brain") -> Decision:
    here = scope(ws, channel)
    if here.shared and not confines(provider):
        return Decision(DENY, f"{label} can't be kept away from the owner's private work, so it doesn't answer in shared "
                              "conversations. Write from a private chat linked to the owner (mishmish owner), or use another brain.", here)
    return Decision(ALLOW, "", here)


# ----------------------------------------------------------------------------- in words
def summary(ws: Workspace) -> list[str]:
    """What each place may do right now, for /permissions, the doctor and the dashboard."""
    from .safety import GUARDED_CHANNELS

    words = {"free": "never asks", "careful": "asks before risky actions", "strict": "asks before everything but reading"}
    lines = []
    for name in (*owner.LOCAL, *GUARDED_CHANNELS):
        if name in CHATS and not ws.config[name].get("enabled"):
            continue
        here = scope(ws, name, shared=False)
        what = {"assistant": "reads the project, changes nothing", "developer": "edits, tests and commits; installs and pushes ask",
                "autonomous": "edits, tests, installs and commits; pushes and deletes ask"}.get(here.profile, words[here.mode])
        if name in CHATS:
            what = f"your linked private chat {what} · elsewhere: no shell, no private files, no tracked work"
        elif name == "heartbeat":
            what = f"check-ins, unattended: {what}, and with nobody to ask, what needs a yes isn't done"
        lines.append(f"{name} · {what}")
    return lines
