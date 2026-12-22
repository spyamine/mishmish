"""The states tracked work can be in, where each may go from there, and the errors that say why not."""

from __future__ import annotations

RESUMABLE = {"queued", "waiting for quota", "blocked", "paused", "interrupted", "stopped", "failed"}
RETIRED = ("completed", "stopped")  # a saved request in one of these is off the queue
# Every state a task can be in, and where it may go from there. `_transition` is the only writer of a task's state.
_ENDED = {"waiting for quota", "blocked", "paused", "interrupted", "stopped", "failed"}
_WAITING = {"running", "verifying", "stopped"}  # claimed again, checked again, or a saved request discarded
TRANSITIONS = {
    "queued": {"queued", "running", "stopped"},
    "running": {"running", "waiting for approval", "verifying", "queued", *_ENDED},
    "waiting for approval": {"waiting for approval", "running", *_ENDED},
    "verifying": {"verifying", "running", "completed", *_ENDED},
    "completed": {"verifying"},
    "waiting for quota": _WAITING,
    "blocked": _WAITING,
    "paused": _WAITING,
    "interrupted": {*_WAITING, "queued"},  # "queued": the owner took a saved request on again
    "stopped": {"running", "verifying"},
    "failed": _WAITING,
}


class TaskError(ValueError):
    pass


class LimitReached(TaskError):
    """The mission this task belongs to has used what it may. Nothing was started."""
