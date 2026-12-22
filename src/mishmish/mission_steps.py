"""The order of a mission's tasks, and what has to be done again after one of them is."""

from __future__ import annotations

import graphlib
import json

from .work_states import TaskError


class MissionError(TaskError):
    """The plan doesn't hold together, or the mission isn't in a state for that."""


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


def redo_later(store, db, mission: str, task: str) -> None:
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
