"""Starting, finding and resuming work, the same way from every interface.

An interface (terminal, CLI, bots, dashboard) says who is asking in a WorkRequest, and gets facts back. How they are shown,
and how a worker is run, stay with the caller. Who is asking (`origin`, `person`, `private`) comes from the connection
itself, never from what someone typed. What they may do is decided in policy.py.
"""

from __future__ import annotations

import re
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from . import delegate, execution, policy, tasks
from .brains import BrainSpec
from .workspace import Workspace

READS = policy.READS
STARTS = ("start", "review")  # change a separate copy, or only read the folder
OPERATIONS = (*READS, *STARTS, "resume", "once")  # policy.WORK also decides stop, steer and approve, which nothing offers yet


class WorkRefused(ValueError):
    """This person, place or profile may not do that."""


class WrongProject(WorkRefused):
    """The request was made for a project other than the one open here."""


@dataclass(frozen=True)
class WorkRequest:
    operation: str
    project: Path  # the workspace it is meant for
    origin: str  # the channel it came through
    actor: str  # the conversation it came from: for routing, locks and repeated messages, never for who may do what
    private: bool  # only the owner can read the answer
    task_id: str = ""
    goal: str = ""
    program: str = ""
    delivery: str = ""  # the same for a repeated message, so it isn't done twice
    person: str = ""  # the chat account that asked (this computer's own interfaces are always the owner)

    @property
    def key(self) -> str | None:
        return f"{self.actor}:{self.delivery}" if self.delivery else None


@dataclass(frozen=True)
class Accepted:
    """Work that may run now. A duplicate was accepted before, so it must not run again."""
    request: WorkRequest
    task_id: str
    spec: BrainSpec | None = None
    duplicate: bool = False


@dataclass(frozen=True)
class WorkResult:
    tasks: list[dict] | None = None
    task: dict | None = None
    reply: str | None = None  # what one-off work, or a worker that just ran, said

    def text(self) -> str:
        if self.reply is not None:
            return self.reply
        return tasks.list_text(self.tasks or []) if self.task is None else tasks.status_text(self.task)


def read_command(request: WorkRequest, action: str, text: str) -> WorkRequest:
    """`/delegate ACTION TEXT` as a request. Raises WorkRefused with the usage when it doesn't make sense."""
    words = text.split()
    if request.operation in ("once", "review"):
        parts = text.split(None, 1)
        if len(parts) != 2:
            raise WorkRefused(f"/delegate {request.operation} codex|claude_code TASK")
        return replace(request, program=parts[0], goal=parts[1])
    if request.operation == "start":
        return replace(request, program=action, goal=text)
    if len(words) not in {"list": (0,), "status": (1,), "resume": (1, 2)}[request.operation]:
        raise WorkRefused(tasks.HELP)
    return replace(request, task_id=words[0] if words else "", program=words[1] if len(words) == 2 else "")


class WorkService:
    def __init__(self, ws: Workspace):
        self.ws = ws
        self.store = tasks.Tasks(ws)

    def trackable(self) -> str | None:
        """The commit tracked work would start from, or None when this folder can only have one-off work."""
        try:
            return self.store.head()
        except tasks.TaskError:
            return None

    def authorize(self, request: WorkRequest) -> None:
        """Before any lookup, so a refusal says nothing about what exists."""
        if request.operation not in OPERATIONS:
            raise WorkRefused(f"Choose one of: {', '.join(OPERATIONS)}.")
        decision = policy.work(self.ws, request.operation, project=request.project, origin=request.origin, person=request.person,
                               private=request.private, helper=delegate.is_helper())
        if decision.effect == policy.DENY:
            raise (WrongProject if decision.reason == policy.WRONG_PROJECT else WorkRefused)(decision.reason)

    def view(self, request: WorkRequest) -> WorkResult:
        self.authorize(request)
        if request.operation == "list":
            return WorkResult(tasks=self.store.summaries())
        return WorkResult(task=self.store.details(request.task_id))

    def accept(self, request: WorkRequest) -> Accepted:
        """Check and record tracked work, without running it. What is wrong with it is raised here, not found out later."""
        self.authorize(request)
        if not request.private or request.operation not in (*STARTS, "resume"):
            raise WorkRefused("Only work started in private can be tracked.")
        if request.operation in STARTS:
            spec = delegate.helper_spec(self.ws, request.program)
            review = request.operation == "review"
            task_id, created = self.store.create(
                request.goal, request.key, kind="review" if review else delegate.task_kind(request.goal),
                strategy=execution.REVIEW if review else execution.WORKTREE, origin=request.origin, session=request.actor)
            return Accepted(request, task_id, spec, duplicate=not created)
        task, previous = self.store.get(request.task_id)
        self.store.check_strategy(task["strategy"])
        if request.key and self.store.attempted(request.key):
            return Accepted(request, request.task_id, duplicate=True)
        if not request.program and not previous:
            raise tasks.TaskError(f"Choose a worker: /delegate resume {request.task_id} codex or claude_code.")
        spec = delegate.helper_spec(self.ws, request.program or previous["program"])
        self.store.check_resumable(request.task_id)
        return Accepted(request, request.task_id, spec)

    def handle(self, request: WorkRequest, *, lock: AbstractContextManager, tracked: Callable[[Accepted], str],
               once: Callable[[WorkRequest], str]) -> WorkResult:
        """Do all of it while the caller waits. `tracked` and `once` run the worker."""
        self.authorize(request)
        if request.operation in READS:
            return self.view(request)
        if request.operation == "once" or not request.private:
            return WorkResult(reply=once(request))  # a group has no private record to keep, so its work is one-off
        with lock:
            accepted = self.accept(request)
            if accepted.duplicate:
                return WorkResult(task=self.store.details(accepted.task_id))
            return WorkResult(reply=tracked(accepted))


def valid_delivery(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9-]{8,64}", value))
