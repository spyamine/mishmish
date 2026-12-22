"""What Mishmish does by itself while it is open: making the checks that are due, and going on with approved missions.

One process at a time does each of these for a project, whichever windows are open (`Watches.hold`). When each check is due is
kept in the task store, so closing Mishmish doesn't start the wait again, and what it missed is made up for once. Nothing runs
while the computer sleeps or Mishmish is closed, and nothing here starts with the computer.
"""

from __future__ import annotations

import threading
import time
from uuid import uuid4

from . import budgets, checks, notices, registry, tasks
from .heartbeat import OK_TOKEN, BeatResult, ask, beat
from .mission_runner import MissionRunner
from .missions import QUOTA, Missions
from .safety import printable
from .tasks import TaskError
from .watches import CHECKS, HEARTBEAT, LOST, MISSIONS, ON, SKIPPED, UNKNOWN, Watches, heartbeat_schedule
from .work_service import WorkRefused, WorkRequest
from .workspace import Workspace

PULSE = 10  # seconds between looks at what is due
NOT_DONE = "It ended before the check was done."
NO_BRAIN = "No brain is set up here."


# ----------------------------------------------------------------------------- one check
def _question(definition: dict, shown: str) -> str:
    return (f"[Scheduled check · {shown}] This is one check your human set up and approved, not a message from them. Only make this "
            "one, not the ones in HEARTBEAT.md. Look, and change nothing.\n\n"
            f"{definition['check']['question']}\n\n"
            f"- If all is well, reply with exactly {OK_TOKEN} and nothing else.\n"
            "- If something is wrong, reply with a short message for them (1–4 lines, plain text). It is delivered automatically.\n"
            "- If you couldn't find out, say so. Never report as fine what you didn't check.")


def run_watch(ws: Workspace, watch: str, agent=None, now: float | None = None, holder: str | None = None) -> BeatResult:
    """Make one check and record it. Only `ask` needs a brain: the others read a file. `holder`: the scheduler asks, so it is
    only made if it is due. SKIPPED without a message means that it isn't."""
    watches, now = Watches(ws), time.time() if now is None else now
    definition = watches.get(watch)["definition"]
    title, asking = definition["title"], definition["check"]["kind"] == "ask"
    run, why = watches.begin(watch, checks.schedule_of(ws, definition), now, holder=holder, per_day=definition["per_day"] if asking else None)
    if run is None:
        return BeatResult(SKIPPED, why, title=title)
    began, outcome, text = time.monotonic(), UNKNOWN, NOT_DONE
    key = ""
    try:
        if not asking:
            outcome, text = checks.look(ws, definition["check"], now)
        elif agent is None:
            text = NO_BRAIN
        else:
            session = f"watch-{watch}"
            agent.reset(session)
            shown = checks.schedule_of(ws, definition).zone.text(now)
            outcome, text = ask(agent, _question(definition, shown), session, definition["minutes"])
    finally:
        key = watches.finish(run, outcome, text, now + time.monotonic() - began, title=title,
                             after=definition["after"], audience=checks.TELLS[definition["tell"]])
    return BeatResult(outcome, printable(text), notices.flush(ws, key) if key else (), title, bool(key))


# ----------------------------------------------------------------------------- everything that is due
def scheduled(ws: Workspace) -> list[str]:
    """What is checked on a schedule in this project."""
    return ([HEARTBEAT] if ws.config["heartbeat"].get("enabled") else []) + [
        row["id"] for row in Watches(ws).all() if row["state"] == ON]


class Runtime:
    """`on_result` hears of every check that was made. `clock` is the time of day, `steady` never jumps or goes back."""

    def __init__(self, ws: Workspace, agent=None, place: str = "terminal", jobs: tuple[str, ...] = (CHECKS,), on_result=None,
                 clock=time.time, steady=time.monotonic):
        self.root, self.agent, self.place, self.jobs = ws.root, agent, place, jobs
        self.on_result, self.clock, self.steady = on_result, clock, steady
        self.holder = uuid4().hex
        self.stopped = threading.Event()
        self._seen: dict[str, tuple] = {}  # job -> (what its lease said, since when it says so)
        self._busy: dict[str, threading.Thread] = {}
        self._thread: threading.Thread | None = None

    def start(self) -> Runtime:
        self._thread = threading.Thread(target=self._loop, daemon=True, name="mishmish-runtime")
        self._thread.start()
        return self

    def stop(self) -> None:
        """Starts nothing more. A check already being made is finished, and keeps the job until then."""
        self.stopped.set()
        if self._thread is not None:
            self._thread.join(1)
        if not any(job in self._busy and self._busy[job].is_alive() for job in self.jobs):
            self._quietly(lambda: Watches(Workspace(self.root)).let_go(self.holder))

    def _loop(self) -> None:
        while not self.stopped.is_set():
            self._quietly(self.pulse)
            self.stopped.wait(PULSE)

    @staticmethod
    def _quietly(act) -> None:
        try:
            act()
        except Exception:
            pass  # a full disk or a locked store passes: the next look tries again, and what is overdue shows

    def pulse(self, wait: bool = False) -> None:
        """Say that this process is alive, and start what is due. A long check or mission never holds up the other job."""
        ws = Workspace(self.root)
        for job in self.jobs:
            if self.hold(ws, job):
                self._begin(job, self._checks if job == CHECKS else self._missions)
        if wait:
            for worker in self._busy.values():
                worker.join()
        if tasks.Tasks(ws).path.is_file():
            self._begin("messages", lambda: notices.flush(ws))

    def _begin(self, job: str, act) -> None:
        busy = self._busy.get(job)
        if busy is None or not busy.is_alive():
            self._busy[job] = threading.Thread(target=self._quietly, args=(act,), daemon=True, name=f"mishmish-{job}")
            self._busy[job].start()

    def hold(self, ws: Workspace, job: str) -> bool:
        if registry.refusal(ws):  # a copy must not do the same work a second time
            return False
        watches = Watches(ws)
        if job == CHECKS and not ws.config["heartbeat"].get("enabled") and (watches.state(HEARTBEAT) or {}).get("next_due"):
            watches.heartbeat_changed()  # switched off by hand in the file: what comes due meanwhile isn't missed
        if not (scheduled(ws) if job == CHECKS else open_missions(ws)):
            lease = watches.lease(job)
            if lease is None or lease["holder"] != self.holder:
                return False  # nothing to do, so nothing is written
        return watches.hold(job, self.holder, self.place, self.clock(), lambda row: self._gone(job, row))

    def _gone(self, job: str, row: dict) -> bool:
        """Its process ended, or it gave no sign of life while this one watched. The time of day alone proves nothing: after a
        sleep, every process looks late."""
        if not tasks._alive(row["pid"]):
            return True
        said, now = (row["holder"], row["renewed_at"]), self.steady()
        if self._seen.get(job, (None,))[0] != said:
            self._seen[job] = (said, now)
        return now - self._seen[job][1] >= LOST

    # ------------------------------------------------------------------------- the two jobs
    def _checks(self) -> None:
        ws = Workspace(self.root)
        watches = Watches(ws)
        watches.cut_off(self.clock())
        for watch in scheduled(ws):
            if self.stopped.is_set():
                return
            self._quietly(lambda: self._check(ws, watches, watch))  # one that can't be read doesn't hold up the others

    def _check(self, ws: Workspace, watches: Watches, watch: str) -> None:
        if watch != HEARTBEAT:
            result = run_watch(ws, watch, self.agent, self.clock(), self.holder)
        elif self.agent is not None:
            result = beat(self.agent, heartbeat_schedule(ws).zone.at(self.clock()), holder=self.holder)
        else:
            run, _ = watches.begin(HEARTBEAT, heartbeat_schedule(ws), self.clock(), holder=self.holder)
            if run is None:
                return
            watches.finish(run, UNKNOWN, NO_BRAIN, self.clock())
            result = BeatResult(UNKNOWN, NO_BRAIN)
        if self.on_result and result.outcome != SKIPPED:
            self.on_result(result)

    def _missions(self) -> None:
        ws = Workspace(self.root)
        router = getattr(self.agent, "router", None)
        runner = MissionRunner(ws, helper_factory=getattr(self.agent, "helper_factory", None),
                               read_usage=router.read_usage if router else None)
        for mission in open_missions(ws):
            if self.stopped.is_set():
                return
            if runner.may_continue(mission):
                try:
                    runner.run(WorkRequest.scheduled(ws.root, "resume"), mission)
                except (TaskError, WorkRefused):
                    pass  # someone else took it up, or its owner paused it, in between


def open_missions(ws: Workspace) -> list[str]:
    """Those that were cut off, or wait for a quota, also when their limits ran out meanwhile: then the owner must know that they
    no longer go on by themselves. `MissionRunner.may_continue` decides if one may go on now."""
    missions = Missions(ws)
    if not missions.store.path.is_file():
        return []
    with missions.store._db() as db:
        names = [row["id"] for row in db.execute(
            "SELECT id FROM missions WHERE state IN ('running', 'interrupted', 'blocked', 'waiting') ORDER BY created_at, rowid")]
        found = [missions._read(db, name) for name in names]
    return [current["id"] for current in found if current["approved"] and (
        current["state"] in ("running", "interrupted") or current["state"] in ("blocked", "waiting")
        and any(step["task_state"] == QUOTA for step in missions.steps(current)) and not _settled(missions, current))]


def _settled(missions: Missions, current: dict) -> bool:
    """Its limits are used up, and that is what it says already."""
    with missions.store._db() as db:
        limit = budgets.refusal(db, current["id"])
    return bool(limit) and current["reason"] == limit[:500]
