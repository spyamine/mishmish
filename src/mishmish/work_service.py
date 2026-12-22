"""Starting, finding and resuming work, the same way from every interface.

An interface (terminal, CLI, bots, dashboard) says who is asking in a WorkRequest, and gets facts back. Formatting stays
with the caller, and WorkRunner runs the worker. Who is asking (`origin`, `person`, `private`) comes from the connection
itself, never from what someone typed. What they may do is decided in policy.py.
"""

from __future__ import annotations

import re
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from . import delegate, execution, policy, registry, tasks, verify, work_view
from .brains import BrainSpec
from .safety import printable
from .work_approval import answer
from .workspace import Workspace

READS = policy.READS
STARTS = ("start", "review")  # change a separate copy, or only read the folder
OPERATIONS = (*READS, *STARTS, "resume", "once", *tasks.CONTROLS, *tasks.DECISIONS)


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
    attempt: int = 0
    approval_id: str = ""
    rights: tuple[str, ...] | None = None
    checks: tuple[str, ...] = ()  # what must pass before a new task counts as done
    project_id: str = ""  # which project that is (registry.py), also when its folder is moved or replaced meanwhile

    def __post_init__(self):
        if not self.project_id:
            object.__setattr__(self, "project_id", registry.identity(self.project))

    @classmethod
    def scheduled(cls, project: Path, operation: str = "start", **fields) -> WorkRequest:
        """Work for the owner that no conversation asked for. A scheduler passes `delivery` so a slot runs once."""
        return cls(operation, project, execution.SCHEDULED, "", True, **fields)

    @property
    def key(self) -> str | None:
        return f"{self.actor or self.origin}:{self.delivery}" if self.delivery else None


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
        return work_view.list_text(self.tasks or []) if self.task is None else work_view.status_text(self.task)


def authorized(ws: Workspace, request: WorkRequest, operation: str) -> None:
    """Raises unless this person may do that from there. Asked before any lookup, so a refusal says nothing about what exists."""
    decision = policy.work(Workspace(ws.root), operation, project=request.project, origin=request.origin, person=request.person,
                           private=request.private, helper=delegate.is_helper(), project_id=request.project_id)
    if not decision.allowed:
        raise (WrongProject if decision.reason == policy.WRONG_PROJECT else WorkRefused)(decision.reason)


def read_command(request: WorkRequest, action: str, text: str) -> WorkRequest:
    """`/delegate ACTION TEXT` as a request. Raises WorkRefused with the usage when it doesn't make sense."""
    words = text.split()
    checks: tuple[str, ...] = ()
    if request.operation in ("start", "once", "review"):
        text, *found = re.split(r"(?:^|\s)--done-when(?=\s|$)", text)
        checks = tuple(command.strip() for command in found)
        if checks:
            if request.operation != "start" or not request.private:
                raise WorkRefused("--done-when works with tracked tasks only, started in private.")
            if not all(checks):
                raise WorkRefused("Write the command that must pass after --done-when.")
            text = text.strip()
    if request.operation in tasks.DECISIONS:
        if len(words) != 2 or not re.fullmatch(r"[1-9][0-9]{0,17}", words[1]):
            raise WorkRefused(work_view.HELP)
        return replace(request, task_id=words[0], attempt=int(words[1]))
    if request.operation in ("once", "review"):
        parts = text.split(None, 1)
        if len(parts) != 2:
            raise WorkRefused(f"/delegate {request.operation} codex|claude_code TASK")
        return replace(request, program=parts[0], goal=parts[1])
    if request.operation == "start":
        return replace(request, program=action, goal=text, checks=checks)
    if request.operation in tasks.CONTROLS:
        parts = text.split(None, 2)
        if len(parts) != (2 if request.operation == "stop" else 3):
            raise WorkRefused(work_view.HELP)
        task_id, number = parts[:2]
        if not re.fullmatch(r"[1-9][0-9]{0,17}", number):
            raise WorkRefused("Use the attempt number shown in /delegate status ID.")
        tail = parts[2] if len(parts) == 3 else ""
        approval_id = ""
        if request.operation == "approve":
            response = tail.split()
            if len(response) != 2 or response[1] not in ("yes", "no"):
                raise WorkRefused(work_view.HELP)
            approval_id, tail = response
        return replace(request, task_id=task_id, attempt=int(number), goal=tail, approval_id=approval_id)
    if request.operation == "resume" and len(words) in (3, 4) and words[1] == "reviewed":
        if not re.fullmatch(r"[1-9][0-9]{0,17}", words[2]):
            raise WorkRefused("Use the attempt number shown in /delegate status ID.")
        return replace(request, task_id=words[0], attempt=int(words[2]), program=words[3] if len(words) == 4 else "")
    if len(words) not in {"list": (0,), "status": (1,), "resume": (1, 2)}[request.operation]:
        raise WorkRefused(work_view.HELP)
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
        if request.operation not in OPERATIONS:
            raise WorkRefused(f"Choose one of: {', '.join(OPERATIONS)}.")
        authorized(self.ws, request, request.operation)

    def view(self, request: WorkRequest) -> WorkResult:
        self.authorize(request)
        if request.operation == "list":
            return WorkResult(tasks=self.store.summaries())
        return WorkResult(task=work_view.details(self.store, request.task_id))

    def accept(self, request: WorkRequest) -> Accepted:
        """Check and record tracked work, without running it. What is wrong with it is raised here, not found out later."""
        self.authorize(request)
        if not request.private or request.operation not in (*STARTS, "resume"):
            raise WorkRefused("Only work started in private can be tracked.")
        if request.operation in STARTS:
            if request.checks and policy.from_a_turn():
                raise WorkRefused(policy.OWNER_DECIDES)
            if request.checks and request.operation != "start":
                raise WorkRefused("A read-only review changes nothing, so only tracked changes take checks.")
            spec = delegate.helper_spec(self.ws, request.program)
            review = request.operation == "review"
            task_id, created = self.store.create(
                request.goal, request.key, kind="review" if review else delegate.task_kind(request.goal),
                strategy=execution.REVIEW if review else execution.WORKTREE, origin=request.origin, session=request.actor,
                ceiling=policy.attempt_mode(Workspace(self.ws.root), request.origin),
                requirements=[command.strip()[:2000] for command in request.checks if command.strip()])
            return Accepted(request, task_id, spec, duplicate=not created)
        if request.attempt and (policy.from_a_turn() or request.origin == execution.SCHEDULED):  # saying the uncertain actions were reviewed
            raise WorkRefused(policy.OWNER_DECIDES)
        task, previous = self.store.get(request.task_id)
        self.store.check_strategy(task["strategy"])
        if request.key and self.store.attempted(request.key):
            return Accepted(request, request.task_id, duplicate=True)
        self.store.check_resumable(request.task_id)
        if type(request.attempt) is not int or not 0 <= request.attempt < 10**18:
            raise WorkRefused("Use the attempt number shown in /delegate status ID.")
        status = work_view.details(self.store, request.task_id)
        if request.attempt and request.attempt != status["run"]:
            raise WorkRefused("That checkpoint is out of date. Open the current task status.")
        if status["recovery"] and not request.attempt:
            raise WorkRefused(work_view.next_step(status, "/delegate resume"))
        if not request.program and not previous:
            raise tasks.TaskError(f"Choose a worker: /delegate resume {request.task_id} codex or claude_code.")
        spec = delegate.helper_spec(self.ws, request.program or previous["program"])
        return Accepted(request, request.task_id, spec)

    def control(self, request: WorkRequest) -> WorkResult:
        self.authorize(request)
        if (request.operation not in tasks.CONTROLS or type(request.attempt) is not int
                or not 0 < request.attempt < 10**18):
            raise WorkRefused(work_view.HELP)
        # Guarded here, where an answer comes in. The worker that later uses it runs in a brain's process tree itself.
        if request.operation != "stop" and policy.from_a_turn():
            raise WorkRefused(policy.OWNER_DECIDES)
        self.store.get(request.task_id)
        if request.operation == "approve":
            if not re.fullmatch(r"[a-f0-9]{10}", request.approval_id) or request.goal not in ("yes", "no"):
                raise WorkRefused(work_view.HELP)
            return WorkResult(reply=answer(self.store, request))
        if request.operation == "steer" and not request.goal.strip():
            raise WorkRefused("Write a note for the next checkpoint.")
        return WorkResult(reply=self.store.control(request.operation, request.task_id, request.attempt,
                          printable(request.goal.strip())[:4000], request.key, lambda: self.authorize(request)))

    def decide(self, request: WorkRequest, *, stop_check: Callable[[], bool] = lambda: False) -> WorkResult:
        """Run a finished task's checks again, or accept its result. Neither one merges anything."""
        self.authorize(request)
        if request.operation not in tasks.DECISIONS or type(request.attempt) is not int or not 0 < request.attempt < 10**18:
            raise WorkRefused(work_view.HELP)
        if request.operation == "accept":
            status = work_view.details(self.store, request.task_id)
            if status["verification"] not in (verify.PASSED, "manual"):
                what = "It changed since the check" if status["verification"] == "stale" else "It is not completed"
                raise tasks.TaskError(f"{what}. See /delegate status {request.task_id}.")
            verify.accept(self.store, request.task_id, request.attempt)
        else:
            def stop() -> bool:
                return stop_check() or self.store.stop_requested(request.task_id, request.attempt)

            task, run = self.store.reclaim(request.task_id, request.attempt)
            state, reason = "interrupted", "The check didn't finish."
            try:
                state, reason = verify.check_task(self.store, task, request.attempt, self.store.prepare(task, create=False),
                                                  request.origin, stop)
            except tasks.TaskError as error:
                state, reason = "blocked", str(error)
            finally:
                self.store.finish(request.attempt, state, run["report"] or "", reason)
        self.authorize(request)  # a check takes a while: who may read the answer can have changed meanwhile
        return WorkResult(task=work_view.details(self.store, request.task_id))

    def dispatch(self, accepted: Accepted, *, helper_factory=None, read_usage=None, emit=None, cancelled=lambda: False,
                 claimed=None, guard=None) -> str:
        from .work_runner import WorkRunner

        self.authorize(accepted.request)
        if accepted.duplicate:
            return work_view.status(self.store, accepted.task_id)
        return WorkRunner(self.ws, helper_factory=helper_factory, read_usage=read_usage).run(accepted, emit, cancelled, claimed, guard)

    def submit(self, request: WorkRequest, **runner_options) -> WorkResult:
        """Accept and dispatch a job without an Agent or a conversational session."""
        return WorkResult(reply=self.dispatch(self.accept(request), **runner_options))

    def handle(self, request: WorkRequest, *, lock: AbstractContextManager, tracked: Callable[[Accepted], str],
               once: Callable[[WorkRequest], str], checking: Callable[[WorkRequest], WorkResult] | None = None) -> WorkResult:
        """Do all of it while the caller waits. `tracked` and `once` run the worker."""
        self.authorize(request)
        if request.operation in READS:
            return self.view(request)
        if request.operation in tasks.CONTROLS:
            return self.control(request)
        if request.operation in tasks.DECISIONS:
            with lock:
                return checking(request) if checking and request.operation == "check" else self.decide(request)
        if request.operation == "once" or not request.private:
            return WorkResult(reply=once(request))  # a group has no private record to keep, so its work is one-off
        with lock:
            accepted = self.accept(request)
            if accepted.duplicate:
                return WorkResult(task=work_view.details(self.store, accepted.task_id))
            return WorkResult(reply=tracked(accepted))


def valid_delivery(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9-]{8,64}", value))
