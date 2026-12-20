"""Missions: a goal, the tasks that reach it, and the limits they must stay within.

A mission is a plan you approve before anything runs. Its tasks stay part of the plan until they start, so nothing can pick
one up early. Each edit is a new revision, and an approval belongs to one revision: change the plan, and what you approved
no longer counts. Once it has started, its plan stays as you approved it. mission_runner.py carries it out.
"""

from __future__ import annotations

import graphlib
import hashlib
import json
import re
import time
from datetime import datetime
from uuid import uuid4

from . import brains, budgets, delegate, policy, tasks, verify
from .execution import OWNER_REF, REVIEW, SCHEDULED, WORKTREE
from .safety import is_plain, printable
from .work_service import WorkRefused, WorkRequest, WrongProject
from .workspace import Workspace

DECISION = "decision"  # a task for the owner: the mission waits there, and no worker gets it
HOW = {REVIEW: "reads the project folder, changes nothing", WORKTREE: "works in a separate Git copy",
       DECISION: "waits for you"}
ACTIONS = {"read": "read the project", "change": "change files in separate Git copies", "check": "run the checks listed here"}
STOPS = {"task failed": "a task fails", "approval needed": "a worker needs your approval"}
BUDGET = ("attempts", "minutes")  # always set; a limit on `usage` is a choice
TO_REVIEW = "needs your review"  # shown instead of "completed" while a result is neither checked nor accepted
CONTROLS = {"pause": "paused", "stop": "stopped"}  # pausing lets the current task finish, stopping ends it too
MAX_TASKS, MAX_TEXT, MAX_LIMIT = 50, 4000, 1_000_000


def in_order(plan: dict) -> list[dict]:
    """The tasks, each one after those it waits for."""
    steps = {step["id"]: step for step in plan["tasks"]}
    return [steps[name] for name in graphlib.TopologicalSorter({name: step["after"] for name, step in steps.items()}).static_order()]


def later(plan: dict, names: list[str]) -> list[str]:
    """Every task that comes after one of these, directly or not, in the plan's order."""
    reached = set(names)
    for step in in_order(plan):
        if reached.intersection(step["after"]):
            reached.add(step["id"])
    return [step["id"] for step in plan["tasks"] if step["id"] in reached and step["id"] not in names]


def redo_later(store: tasks.Tasks, db, mission: str, task: str) -> None:
    """A task is about to be done again, so whatever was made or decided from its earlier result is to be done again too. Those
    tasks keep their files and their cost, but no longer count for the mission. Called in the transaction that claims it."""
    row = db.execute("SELECT step FROM mission_steps WHERE mission = ? AND task = ?", (mission, task)).fetchone()
    if row is None:
        return
    plan = json.loads(db.execute("SELECT plan FROM mission_plans WHERE mission = ? ORDER BY revision DESC LIMIT 1",
                                 (mission,)).fetchone()["plan"])
    again = later(plan, [row["step"]])
    for name in again:
        used = db.execute("SELECT task FROM mission_steps WHERE mission = ? AND step = ?", (mission, name)).fetchone()
        if used and used["task"] and store._state(store._latest(db, used["task"])) == "running":
            raise MissionError(f"'{name}' is still working from its earlier result. Stop it, or wait until it ends.")
        db.execute("DELETE FROM mission_steps WHERE mission = ? AND step = ?", (mission, name))
    if again:  # redone by hand: the mission was over, and now it isn't
        db.execute("UPDATE missions SET state = 'blocked', reason = ? WHERE id = ? AND state = 'completed'",
                   (f"'{row['step']}' was done again. Resuming does what came after it again: {', '.join(again)}."[:500], mission))


class MissionError(tasks.TaskError):
    """The plan doesn't hold together, or the mission isn't in a state for that."""


# ----------------------------------------------------------------------------- the plan
def _fields(value: object, allowed: tuple[str, ...], what: str) -> dict:
    if not isinstance(value, dict):
        raise MissionError(f"The {what} must be a set of named fields.")
    unknown = [str(key) for key in value if key not in allowed]
    if unknown:
        raise MissionError(f"The {what} has a field this Mishmish doesn't know: {printable(', '.join(unknown))[:200]}.")
    return value


def _text(value: object, what: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
        raise MissionError(f"Write the {what}, in at most {MAX_TEXT} characters.")
    return value.strip()


def _list(value: object, what: str) -> list:
    if not isinstance(value, list) or len(value) > MAX_TASKS:
        raise MissionError(f"The {what} must be a list of at most {MAX_TASKS}.")
    return value


def _choices(value: object, known: dict, what: str, hint: str = "") -> list[str]:
    chosen = _list(value, what)
    for name in chosen:
        if not isinstance(name, str) or name not in known:
            raise MissionError(f"'{printable(str(name))[:80]}' isn't one of the {what}: {', '.join(known)}.{hint}")
    return [name for name in known if name in chosen]


def _amount(value: object) -> bool:
    return type(value) is int and 0 < value <= MAX_LIMIT


def _deadline(value: object) -> str | None:
    if value is None:
        return None
    try:
        when = datetime.fromisoformat(re.sub(r"[zZ]$", "+00:00", value))
        if when.tzinfo is not None:
            when.timestamp()  # the far ends of the calendar can't be compared with now
    except (TypeError, ValueError, OverflowError):
        raise MissionError("Write the deadline like 2027-01-15T18:00+01:00.") from None
    if when.tzinfo is None:
        raise MissionError("The deadline needs its timezone, like 2027-01-15T18:00+01:00.")
    return when.isoformat()


def _task(value: object) -> dict:
    task = _fields(value, ("id", "goal", "strategy", "program", "after", "checks"), "task")
    name = task.get("id")
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", name):
        raise MissionError("Give each task a short name of lowercase letters, digits and dashes.")
    strategy = task.get("strategy")
    chosen = WORKTREE if strategy is None else strategy  # recommended: the project's own files stay as they are
    if not isinstance(chosen, str) or chosen not in HOW:
        raise MissionError(f"Task '{name}' can't work as '{printable(str(chosen))[:40]}'. Choose one of: {', '.join(HOW)}.")
    program = task.get("program")
    if chosen == DECISION:
        if program is not None:
            raise MissionError(f"Task '{name}' is a decision for you, so it has no worker.")
    elif program not in brains.PROGRAMS:
        raise MissionError(f"Choose the worker of task '{name}': {' or '.join(brains.PROGRAMS)}.")
    checks = _list(task.get("checks", []), f"checks of task '{name}'")
    if checks and chosen != WORKTREE:
        raise MissionError(f"Task '{name}' can't have checks: only a task that changes files can.")
    for command in checks:
        if not isinstance(command, str) or not command.strip() or len(command) > 2000 or len(command.splitlines()) != 1:
            raise MissionError(f"Write each check of task '{name}' as one line, in at most 2000 characters.")
        if not is_plain(command.strip(), max_lines=1):
            raise MissionError(f"A check of task '{name}' has hidden characters or long gaps, so you couldn't see all of it.")
    return {"id": name, "goal": _text(task.get("goal"), f"goal of task '{name}'"), "strategy": chosen,
            "recommended": strategy is None, "program": program, "after": _list(task.get("after", []), f"tasks before '{name}'"),
            "checks": [command.strip() for command in checks]}


def _check_order(steps: list[dict]) -> None:
    names = [step["id"] for step in steps]
    for name in names:
        if names.count(name) > 1:
            raise MissionError(f"Two tasks are named '{name}'.")
    for step in steps:
        for before in step["after"]:
            if not isinstance(before, str) or before not in names:
                raise MissionError(f"Task '{step['id']}' waits for a task that isn't there: no task '{printable(str(before))[:40]}'.")
        step["after"] = [name for name in names if name in step["after"]]
    try:
        graphlib.TopologicalSorter({step["id"]: step["after"] for step in steps}).prepare()
    except graphlib.CycleError as error:
        circle = error.args[1][:-1]
        start = circle.index(min(circle, key=names.index))
        circle = [*circle[start:], *circle[:start], circle[start]]
        raise MissionError(f"These tasks wait for each other, so none could start: {' → '.join(circle)}.") from None


def validated(value: object) -> dict:
    """The plan, complete and in one form. Anything missing, unknown or contradictory is refused, never guessed."""
    plan = _fields(value, ("objective", "criteria", "tasks", "actions", "budget", "deadline", "stop_when"), "plan")
    objective = _text(plan.get("objective"), "objective")
    criteria = [_text(item, "success criteria") for item in _list(plan.get("criteria"), "success criteria")]
    if not criteria:
        raise MissionError("Write at least one of the success criteria: how you will know it is done.")
    steps = [_task(item) for item in _list(plan.get("tasks"), "tasks")]
    if not steps:
        raise MissionError("A mission needs at least one task.")
    _check_order(steps)

    actions = _choices(plan.get("actions"), ACTIONS, "actions a mission may take",
                       " For anything else, like publishing, add a decision task.")
    workers = [step for step in steps if step["strategy"] != DECISION]
    needed = {"read": workers, "change": [step for step in steps if step["strategy"] == WORKTREE],
              "check": [step for step in steps if step["checks"]]}
    for action, users in needed.items():
        if users and action not in actions:
            raise MissionError(f"Task '{users[0]['id']}' needs '{action}', which isn't among the allowed actions.")

    budget = _fields(plan.get("budget"), budgets.AMOUNTS, "budget")
    amounts = [name for name in budgets.AMOUNTS if name in BUDGET or name in budget]
    for name in amounts:
        if not _amount(budget.get(name)):
            raise MissionError(f"The budget needs a whole number of {name}, more than 0.")
    if budget["attempts"] < len(workers):
        raise MissionError(f"{budget['attempts']} attempts can't cover {len(workers)} tasks: each needs at least one.")
    return {"objective": objective, "criteria": criteria, "tasks": steps, "actions": actions,
            "budget": {name: budget[name] for name in amounts}, "deadline": _deadline(plan.get("deadline")),
            "stop_when": _choices(plan.get("stop_when", []), STOPS, "reasons to stop")}


# ----------------------------------------------------------------------------- the record
class Missions:
    """Who is asking is checked first, so a refusal says nothing about what exists."""

    def __init__(self, ws: Workspace):
        self.ws = ws
        self.store = tasks.Tasks(ws)

    def _authorize(self, request: WorkRequest, operation: str) -> None:
        decision = policy.work(Workspace(self.ws.root), operation, project=request.project, origin=request.origin,
                               person=request.person, private=request.private, helper=delegate.is_helper())
        if not decision.allowed:
            raise (WrongProject if decision.reason == policy.WRONG_PROJECT else WorkRefused)(decision.reason)
        if operation == "approve" and policy.from_a_turn():
            raise WorkRefused(policy.OWNER_DECIDES)

    @staticmethod
    def _checked(plan: object) -> dict:
        """A check is a command run with the owner's rights, so nothing a brain starts can write one, not even in a draft."""
        checked = validated(plan)
        if policy.from_a_turn() and any(step["checks"] for step in checked["tasks"]):
            raise WorkRefused(policy.OWNER_DECIDES)
        return checked

    def _check_id(self, mission: str) -> None:
        if not re.fullmatch(r"[a-f0-9]{12}", str(mission)) or not self.store.path.is_file():
            raise MissionError(f"No mission {printable(str(mission))[:40]} in this project.")

    def _read(self, db, mission: str) -> dict:
        row = db.execute("""SELECT m.*, p.revision, p.plan, a.ceiling, a.at AS approved_at FROM missions m
                            JOIN mission_plans p ON p.mission = m.id
                            LEFT JOIN mission_approvals a ON a.mission = p.mission AND a.revision = p.revision
                            WHERE m.id = ? ORDER BY p.revision DESC LIMIT 1""", (mission,)).fetchone()
        if row is None:
            raise MissionError(f"No mission {mission} in this project.")
        state, reason = row["state"], row["reason"]
        if state == "running" and not tasks._alive(row["runner"]):  # a stop or pause it never got to obey still counts
            state = CONTROLS.get(row["wanted"], "interrupted")
        if state == "completed":  # one of its results may have been checked again since, and not have passed
            undone = [found["step"] for found in db.execute(
                """SELECT s.step FROM mission_steps s JOIN tasks t ON t.id = s.task
                   WHERE s.mission = ? AND t.state != 'completed' ORDER BY s.rowid""", (mission,))]
            if undone:
                again = later(json.loads(row["plan"]), undone)
                state, reason = "blocked", f"'{undone[0]}' was checked again, and its result isn't confirmed." + (
                    f" Resuming does it again, and what came after it: {', '.join(again)}." if again else "")
        return {"id": row["id"], "owner": row["owner"], "origin": row["origin"], "session": row["session"],
                "created_at": row["created_at"], "revision": row["revision"], "plan": json.loads(row["plan"]),
                "approved": row["approved_at"] is not None, "approved_at": row["approved_at"], "ceiling": row["ceiling"],
                "state": state,
                "reason": reason, "base": row["base"], "wanted": row["wanted"], "limits": budgets.limits(db, mission)}

    @staticmethod
    def _save_plan(db, mission: str, revision: int, plan: dict) -> None:
        db.execute("INSERT INTO mission_plans (mission, revision, plan, at) VALUES (?, ?, ?, ?)",
                   (mission, revision, json.dumps(plan), time.time()))

    def get(self, mission: str) -> dict:
        """The current plan, and whether you approved exactly that one. `ceiling` is the most it was approved to do."""
        self._check_id(mission)
        with self.store._db() as db:
            return self._read(db, mission)

    def define(self, request: WorkRequest, plan: object) -> str:
        """Save a mission as a draft and return its ID. A repeated message gets the same one."""
        self._authorize(request, "plan")
        checked = self._checked(plan)
        self.ws.ensure_private_patterns()
        self.store.root.mkdir(mode=0o700, exist_ok=True)
        mission = uuid4().hex[:12]
        with self.store._db() as db:
            created = db.execute("""INSERT INTO missions (id, owner, origin, session, request, created_at)
                                    VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(request) DO NOTHING""",
                                 (mission, OWNER_REF, request.origin, request.actor, request.key, time.time())).rowcount
            if not created:
                return db.execute("SELECT id FROM missions WHERE request = ?", (request.key,)).fetchone()["id"]
            self._save_plan(db, mission, 1, checked)
        return mission

    def edit(self, request: WorkRequest, mission: str, plan: object, revision: int) -> dict:
        """Replace the plan you were looking at. Any change needs a new approval, and saving the same plan changes nothing."""
        self._authorize(request, "plan")
        checked = self._checked(plan)
        self._check_id(mission)
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self._read(db, mission)
            if checked == current["plan"]:
                return current
            if current["state"] != "draft":
                raise MissionError("This mission has started, so its plan stays as you approved it. Define a new one to change it.")
            if revision != current["revision"]:
                raise MissionError("This mission changed since you opened it. Open it again before editing.")
            self._save_plan(db, mission, current["revision"] + 1, checked)
            return self._read(db, mission)

    def _preview(self, current: dict, origin: str) -> dict:
        fresh, plan = Workspace(self.ws.root), current["plan"]
        # It will run with nobody watching, so it gets no more than unattended work does, whoever approves it.
        # Approving the same version again never gives it more than the first approval did.
        ceiling = policy.attempt_mode(fresh, SCHEDULED, policy.attempt_mode(fresh, origin, current["ceiling"]))
        blockers = []
        changing = [step["id"] for step in plan["tasks"] if step["strategy"] == WORKTREE]
        if changing:
            try:
                self.store.head()
            except tasks.TaskError:
                blockers.append(f"These tasks need a Git project with a first commit: {', '.join(changing)}. Set Git up, or "
                                f"make them '{REVIEW}' to only read.")
        if budgets.passed(current["limits"]["deadline"]):
            blockers.append("The deadline has passed. Choose a later one.")
        for program in dict.fromkeys(step["program"] for step in plan["tasks"] if step["program"]):
            try:
                delegate.helper_spec(fresh, program)
            except delegate.DelegationError as error:
                blockers.append(str(error))
        shown = json.dumps([str(fresh.root.resolve()), current["id"], current["revision"], plan, ceiling], sort_keys=True)
        return {**current, "ceiling": ceiling, "blockers": blockers,
                "token": hashlib.sha256(shown.encode()).hexdigest()}

    def preview(self, request: WorkRequest, mission: str) -> dict:
        """What would be done, how, and within which limits, as facts. `token` stands for exactly this."""
        self._authorize(request, "status")
        return self._preview(self.get(mission), request.origin)

    def approve(self, request: WorkRequest, mission: str, token: str) -> dict:
        """Approve the plan the preview showed, and no other. It starts nothing."""
        self._authorize(request, "approve")
        self._check_id(mission)
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            self._authorize(request, "approve")  # the wait for the lock may have been long
            shown = self._preview(self._read(db, mission), request.origin)
            if token != shown["token"]:
                raise MissionError("The plan or its permissions changed since that preview. Look at it again, then approve.")
            if shown["blockers"]:
                raise MissionError("It can't be approved yet. " + " ".join(shown["blockers"]))
            db.execute("""INSERT OR REPLACE INTO mission_approvals (mission, revision, ceiling, origin, at)
                          VALUES (?, ?, ?, ?, ?)""", (mission, shown["revision"], shown["ceiling"], request.origin, time.time()))
            return self._read(db, mission)

    # ------------------------------------------------------------------------- once it runs
    def steps(self, current: dict) -> list[dict]:
        """Where each task of the plan stands, in the plan's order, worked out from the tracked tasks themselves."""
        with self.store._db() as db:
            rows = {row["step"]: row for row in db.execute("SELECT * FROM mission_steps WHERE mission = ?", (current["id"],))}
        found: dict[str, dict] = {}
        for step in in_order(current["plan"]):
            row = rows.get(step["id"])
            here = found[step["id"]] = {"id": step["id"], "task": row["task"] if row else None, "task_state": None, "reason": ""}
            refused = row["reason"] if row else ""
            if here["task"]:
                task, run, active = self.store.standing(here["task"])
                here["task_state"] = task["state"]
                if active or task["state"] == "completed":
                    here["state"] = "running" if active else "completed"
                    continue
                if run is not None:
                    refused = refused or task["reason"] or f"It is {task['state']}."
            elif row and row["answer"] == "yes":
                here["state"] = "completed"
                continue
            declined = bool(row and row["answer"] == "no")
            before = [found[name] for name in step["after"]]
            broken = next((other for other in before if other["state"] in ("failed", "blocked")), None)
            skipped = next((other for other in before if other["state"] == "skipped"), None)
            if skipped:  # left out by your no, which nothing else can change
                here["state"], here["reason"] = "skipped", skipped["reason"]
            elif broken:
                here["state"] = "blocked"
                here["reason"] = (broken["reason"] if broken["state"] == "blocked" else
                                  f"Waits for '{broken['id']}', which isn't done: {broken['reason']}")
            elif any(other["state"] != "completed" for other in before):
                here["state"] = "waiting"
            elif declined:
                here["state"], here["reason"] = "skipped", f"You said no to '{step['id']}'."
            elif refused:
                here["state"], here["reason"] = "failed", refused
            else:
                here["state"] = "needs you" if step["strategy"] == DECISION else "ready"
        return [found[step["id"]] for step in current["plan"]["tasks"]]

    def reviewable(self, task: str) -> bool:
        """Is there still something to look at? Not once you removed the task's copy."""
        return self.store.get(task)[0]["strategy"] != WORKTREE or self.store.worktree(task).is_dir()

    def _awaits_review(self, task: str) -> bool:
        """Does neither a check nor the owner vouch for its files as they are now?"""
        found, run = self.store.get(task)
        verification, accepted = verify.standing(self.store, found, run, self.store.checks(task, run["number"]))
        return verification != verify.PASSED and accepted != "yes" and self.reviewable(task)

    def listed(self, request: WorkRequest, limit: int = 20) -> list[dict]:
        """The newest missions, enough of each to recognise it."""
        self._authorize(request, "status")
        if not self.store.path.is_file():
            return []
        with self.store._db() as db:
            names = [row["id"] for row in db.execute("SELECT id FROM missions ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,))]
        found = []
        for current in map(self.get, names):
            steps = [step for step, plan in zip(self.steps(current), current["plan"]["tasks"]) if plan["strategy"] != DECISION]
            unseen = current["state"] == "completed" and any(step["task"] and self._awaits_review(step["task"]) for step in steps)
            found.append({"id": current["id"], "state": TO_REVIEW if unseen else current["state"], "objective": printable(current["plan"]["objective"]),
                          "approved": current["approved"], "tasks": len(steps),
                          "done": sum(step["state"] == "completed" for step in steps)})
        return found

    def progress(self, request: WorkRequest, mission: str) -> dict:
        """The mission, where each of its tasks stands, and what it has used of its limits, as facts."""
        self._authorize(request, "status")
        current = self.get(mission)
        steps = self.steps(current)
        with self.store._db() as db:
            return {**current, "steps": steps, "spent": budgets.spent(db, mission)}

    def extend(self, request: WorkRequest, mission: str, *, deadline: str | None = None, **more) -> dict:
        """Allow a started mission more than its plan does: so many more attempts, minutes or points of usage, or a later
        deadline. It starts nothing. More usage also accepts that what some attempts used so far is unknown."""
        self._authorize(request, "approve")
        _fields(more, budgets.AMOUNTS, "extension")
        if not more and deadline is None:
            raise MissionError("Say what to extend: " + ", ".join((*budgets.AMOUNTS, "deadline")) + ".")
        for name, value in more.items():
            if not _amount(value):
                raise MissionError(f"Extend by a whole number of {name}, more than 0.")
        later_deadline = _deadline(deadline)
        self._check_id(mission)
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            self._authorize(request, "approve")  # the wait for the lock may have been long
            current = self._read(db, mission)
            if request.key and db.execute("SELECT 1 FROM mission_extensions WHERE request = ?", (request.key,)).fetchone():
                return current
            if current["state"] in ("draft", "completed"):
                raise MissionError("This mission hasn't started, so change its plan instead." if current["state"] == "draft" else
                                   "This mission is complete.")
            for name in (*more, *(["deadline"] if later_deadline else [])):
                if current["limits"][name] is None:
                    raise MissionError(f"This mission has no limit on {name}, so there is nothing to extend.")
            if later_deadline and (budgets.passed(later_deadline) or
                          datetime.fromisoformat(later_deadline) <= datetime.fromisoformat(current["limits"]["deadline"])):
                raise MissionError("Choose a later deadline than the current one, and not in the past.")
            db.execute("""INSERT INTO mission_extensions (mission, attempts, minutes, usage, deadline, seen, origin, request, at)
                          VALUES (?, ?, ?, ?, ?, (SELECT COALESCE(MAX(number), 0) FROM runs WHERE clock IS NULL
                                  AND task IN (SELECT id FROM tasks WHERE request LIKE ?)), ?, ?, ?)""",
                       (mission, *(more.get(name, 0) for name in budgets.AMOUNTS), later_deadline, budgets.tasks_of(mission), request.origin, request.key, time.time()))
            self._answered(db, mission)
            return self._read(db, mission)

    @staticmethod
    def _answered(db, mission: str) -> None:
        """Why it last ended may be what the owner just settled, so it is no longer shown as the reason."""
        db.execute("UPDATE missions SET reason = '' WHERE id = ? AND state != 'running'", (mission,))

    def control(self, request: WorkRequest, mission: str, operation: str) -> dict:
        """Pause or stop. Whatever was made so far stays, and the owner can resume either one."""
        self._authorize(request, "stop")
        if operation not in CONTROLS:
            raise MissionError(f"Choose one of: {', '.join(CONTROLS)}.")
        self._check_id(mission)
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            current = self._read(db, mission)
            if current["state"] in ("draft", "completed"):
                raise MissionError("This mission hasn't started." if current["state"] == "draft" else "This mission is complete.")
            if current["state"] == "running":
                if current["wanted"] != "stop":  # a pause never takes a stop back
                    db.execute("UPDATE missions SET wanted = ? WHERE id = ?", (operation, mission))
            elif current["state"] != "stopped":
                db.execute("UPDATE missions SET state = ?, reason = '', runner = NULL, wanted = '' WHERE id = ?",
                           (CONTROLS[operation], mission))
            return self._read(db, mission)

    def decide(self, request: WorkRequest, mission: str, step: str, yes: bool) -> dict:
        """Answer a decision task whose turn has come. A no can become a yes later. A yes may already have been acted on."""
        self._authorize(request, "accept")
        current = self.get(mission)
        chosen = next((item for item in current["plan"]["tasks"] if item["id"] == step and item["strategy"] == DECISION), None)
        if chosen is None:
            raise MissionError(f"No decision '{printable(str(step))[:40]}' in this mission.")
        if current["state"] == "draft":
            raise MissionError(f"This mission hasn't started, so '{step}' isn't ready to decide: it comes "
                               f"after {', '.join(chosen['after']) or 'the start'}.")
        states = {item["id"]: item["state"] for item in self.steps(current)}
        if states[step] == "completed":
            raise MissionError(f"You already said yes to '{step}'.")
        if any(states[name] != "completed" for name in chosen["after"]):
            raise MissionError(f"'{step}' isn't ready to decide: it comes after {', '.join(chosen['after'])}.")
        with self.store._db() as db:
            db.execute("""INSERT INTO mission_steps (mission, step, answer) VALUES (?, ?, ?)
                          ON CONFLICT(mission, step) DO UPDATE SET answer = excluded.answer WHERE answer != 'yes'""",
                       (mission, step, "yes" if yes else "no"))
            self._answered(db, mission)
        return self.progress(request, mission)


# ----------------------------------------------------------------------------- in words
def _line(text: str) -> str:
    return printable(" ".join(text.split()))


def preview_text(shown: dict) -> str:
    plan, limits = shown["plan"], shown["limits"]
    lines = [f"Mission {shown['id']} · version {shown['revision']}", _line(plan["objective"]), "", "Done when:",
             *(f"- {_line(item)}" for item in plan["criteria"]), "", "Tasks:"]
    changed: set[str] = set()  # the tasks whose result holds changes
    follows: set[str] = set()  # the tasks that start from such a result
    for step in in_order(plan):
        if changed.intersection(step["after"]):
            follows.add(step["id"])
        if step["id"] in follows or step["strategy"] == WORKTREE:
            changed.add(step["id"])
    for step in plan["tasks"]:
        how = HOW[step["strategy"]]
        if step["id"] in follows and step["strategy"] != DECISION:
            how = ("reads a copy with the changes made before it, changes nothing" if step["strategy"] == REVIEW else
                   f"{how} that starts with the changes made before it")
        parts = [step["id"], step["program"], how + (" (recommended)" if step["recommended"] else ""),
                 f"after {', '.join(step['after'])}" if step["after"] else ""]
        lines += [f"- {' · '.join(part for part in parts if part)}", f"  {_line(step['goal'])}"]
        lines += [f"  Check: {printable(command)}" for command in step["checks"]]
        if step["strategy"] == WORKTREE and not step["checks"]:
            lines.append("  No automatic check, so you review the result.")
    deadline = datetime.fromisoformat(limits["deadline"]).isoformat(" ", "minutes") if limits["deadline"] else ""
    lines += ["", "Limits:", f"- At most {limits['attempts']} attempts and {limits['minutes']} minutes of work, whichever brain does it.",
              (f"- At most {limits['usage']} points (%) of your subscriptions' longest limits, added up. They are read after each "
               "attempt, so one attempt can go past it. This is not a limit on money." if limits["usage"] is not None else
               "- No limit on subscription usage."),
              f"- Deadline: {deadline[:16]} {deadline[16:]}" if deadline else "- No deadline.",
              f"- Allowed: {', '.join(ACTIONS[action] for action in plan['actions']) or 'nothing without you'}.",
              "- Permissions: " + ("asks before everything but reading" if shown["ceiling"] == "strict" else "asks before risky actions") + ".",
              *(f"- Stops if {STOPS[reason]}." for reason in plan["stop_when"]),
              "- Nothing is merged or published.", ""]
    lines += [f"To fix first: {blocker}" for blocker in shown["blockers"]]
    lines.append("You approved this version." if shown["approved"] else "Not approved. Nothing runs before you approve it.")
    return "\n".join(lines)
