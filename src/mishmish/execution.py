"""Who and what one attempt at a tracked task is working for.

It is made once, when the attempt starts, and never changed. It is handed to the worker's launch, and from there to the
threads and processes that act for it. Whatever is missing or doesn't fit is refused, never guessed. It holds no live
permission: what may happen is computed again each time (policy.py), and `ceiling` can only take away from that.
"""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from .compat import getenv

ENV = "MISHMISH_EXECUTION"
TRACKED_HELPER = "tracked"  # the value of MISHMISH_HELPER in a tracked worker's processes: they need a context
OWNER_REF = "local"  # the one local owner (see owner.py). Chat accounts are links to them, and are never saved with a task.
WORKTREE, REVIEW = "worktree", "review"
STRATEGIES = (WORKTREE, REVIEW)  # isolated Git changes, or reading the project folder and changing nothing
DEFERRED = "turn"  # a saved request: a chat turn carries it out, so no delegate worker can claim it
SCHEDULED = "scheduled"  # an origin with no conversation behind it: work the owner set up to start by itself
CEILINGS = ("careful", "strict")
REVIEW_TOOLS = ("read_file", "list_dir")
WORKTREE_TOOLS = (*REVIEW_TOOLS, "write_file", "edit_file")


class ExecutionError(ValueError):
    """There is no context to act for, or it doesn't hold together."""


@dataclass(frozen=True)
class ExecutionContext:
    project: str  # which project, by its identity (registry.py)
    owner: str
    person: str  # the chat account asking, "" on this computer's own interfaces
    conversation: str
    access: str  # who could read that conversation when the attempt started
    channel: str
    task: str
    attempt: str
    strategy: str
    folder: str  # where the worker works
    ceiling: str  # the loosest mode it may ever have
    rights: tuple[str, ...] | None = None  # for work asked earlier: the most it may do (policy.Limit)

    def __post_init__(self):
        from .policy import CHATS, OWNER

        unattended = self.channel == SCHEDULED
        for name in ("project", "owner", "conversation", "access", "channel", "task", "attempt", "strategy", "folder", "ceiling"):
            value = getattr(self, name)
            if not isinstance(value, str) or (not value and not (unattended and name == "conversation")):
                raise ExecutionError(f"The task's context has no {name}, so nothing was done.")
        if unattended and (self.conversation or self.person):
            raise ExecutionError("Scheduled work has no conversation or chat account, so nothing was done.")
        if not isinstance(self.person, str) or (self.channel in CHATS and not self.person):
            raise ExecutionError("The task's context doesn't say who asked, so nothing was done.")
        if self.rights is not None and not (isinstance(self.rights, tuple) and all(isinstance(r, str) for r in self.rights)):
            raise ExecutionError("The task's context has unreadable limits, so nothing was done.")
        if (self.owner != OWNER_REF or self.access != OWNER or self.strategy not in STRATEGIES or self.ceiling not in CEILINGS
                or (self.strategy == REVIEW and self.ceiling != "strict") or not self.attempt.isdigit()
                or not re.fullmatch(r"[a-f0-9]{32}", self.project) or not Path(self.folder).is_absolute()):
            raise ExecutionError("The task's context doesn't hold together, so nothing was done.")

    def env(self) -> dict[str, str]:
        return {ENV: json.dumps(asdict(self))}

    def refusal(self, ws, tool: str, channel: str | None) -> str | None:
        """Why this call doesn't belong to this attempt, or None."""
        from . import registry

        if channel != self.channel or self.project != registry.identity(ws):
            return "This call doesn't belong to the task being worked on, so nothing was done."
        if self.strategy == REVIEW and tool not in REVIEW_TOOLS:
            return "This task only reads the project, so nothing was done."
        if tool not in WORKTREE_TOOLS:
            return "This tracked worker can ask about files in its checkout only."
        if not attempt_running(ws, self.task, self.attempt):
            return "This attempt at the task is over, so nothing was done."
        return None

    def ask(self, ws, request, decision, decide, wanted, notify=None) -> str | None:
        """Wait for the owner's answer to one exact action. None: go ahead. Otherwise why not. safety.py asks through this, so
        that deciding what may happen needs to know nothing of how tracked work is kept."""
        from .work_approval import wait

        return wait(ws, request, decision, decide, wanted, notify)

    def file_path(self, value: str) -> str:
        """Resolve relative file tools inside the assigned folder."""
        folder = Path(self.folder)
        path = folder / value
        resolved = path.resolve()
        if not resolved.is_relative_to(folder) or any(
            part.lower() in {".git", ".mishmish"} for part in resolved.relative_to(folder).parts
        ):
            raise ExecutionError("That file is outside the task's folder or belongs to its metadata.")
        return str(resolved)


def attempt_running(ws, task: str, attempt: str) -> bool:
    from .tasks import Tasks

    try:
        store = Tasks(ws)
        if not store.path.is_file():
            return False
        with store._db() as db:
            return store.active_attempt(db, task, int(attempt))
    except Exception:  # a task that can't be found or read has no attempt to allow anything for
        return False


def from_env() -> ExecutionContext | None:
    """The context this process was started with. None outside tracked work. A tracked worker without one is refused."""
    raw = getenv("EXECUTION")
    if not raw:
        if getenv("HELPER") == TRACKED_HELPER or getenv("TASK"):
            raise ExecutionError("This worker was started without its task's context, so it can't do anything.")
        return None
    try:
        data = json.loads(raw)
        if data.get("rights") is not None:
            data["rights"] = tuple(data["rights"])
        return ExecutionContext(**data)
    except ExecutionError:
        raise
    except (ValueError, TypeError, AttributeError):
        raise ExecutionError("The task's context can't be read, so nothing was done.") from None


def enter(context: ExecutionContext, approver=None) -> None:
    """Make this thread work for that attempt, and for nothing it did before."""
    from . import tools
    from .policy import Limit

    tools.set_turn(context.channel, context.conversation, approver, context.person, private=True)  # tracked work is always private
    runtime = tools.RUNTIME
    runtime.execution, runtime.access = context, context.access
    runtime.task, runtime.attempt = context.task, context.attempt
    runtime.limit = Limit(frozenset(context.rights)) if context.rights is not None else None


@contextmanager
def working_for(context: ExecutionContext, approver=None):
    """The same for a while. Afterwards the thread is back to exactly what it was."""
    from . import tools

    before = dict(tools.RUNTIME.__dict__)
    enter(context, approver)
    try:
        yield context
    finally:
        limit, mine = before.get("limit"), tools.RUNTIME.limit
        tools.RUNTIME.__dict__.clear()
        tools.RUNTIME.__dict__.update(before)
        if limit is not None and mine is not None and mine.broken:
            limit.broken = True  # a limit that stopped the attempt also stops the turn around it
