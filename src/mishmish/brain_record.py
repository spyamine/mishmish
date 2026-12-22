"""How each brain did on tracked work in this project, and, only if you ask for it, a place in the order because of that.

It counts what a check or you decided (evidence.py), never what a brain says of its own work. What isn't known is counted apart: an
attempt nobody checked is no failure, and a time that wasn't measured is no zero.

`brains.use_results` is off unless you turn it on. Then, with the presets auto and best, one of your programs may come before the others
when it clearly did better: on the same kinds of work, with the very model it would use now, and with enough of it for each program.
Everything else stays in the usual order, so the same record always gives the same answer.
"""

from __future__ import annotations

import sqlite3
import statistics
from contextlib import closing

from . import brains, tasks, work_schema
from .brains import BrainSpec
from .workspace import Workspace

NEEDED = 8  # separate tasks of one kind that were judged, for each program
CLEARLY = 0.2  # how much more of them has to have worked


def in_use(ws: Workspace) -> bool:
    return brains.settings(ws).get("use_results") is True


def _attempts(ws: Workspace) -> list[dict]:
    """Read without upgrading or writing anything. A store that can't be read says nothing, and changes no order."""
    from .evidence import _came_of

    store = tasks.Tasks(ws)
    if not store.path.is_file():
        return []
    try:
        with closing(sqlite3.connect(f"{store.path.resolve().as_uri()}?mode=ro", uri=True, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            if db.execute("PRAGMA user_version").fetchone()[0] != work_schema.SCHEMA:
                return []
            marks = ",".join("?" * len(brains.PROGRAMS))
            rows = db.execute(f"""SELECT r.number, r.task, r.program, r.model, r.state, r.seconds, t.kind FROM runs r JOIN tasks t ON t.id = r.task
                                  WHERE r.program IN ({marks}) AND r.state != 'running' ORDER BY r.number""", tuple(brains.PROGRAMS)).fetchall()
            return [{**dict(row), "result": _came_of(store, db, row["task"], row["number"])[0]} for row in rows]
    except sqlite3.Error:
        return []


def record(ws: Workspace, attempts: list[dict] | None = None) -> list[dict]:
    """One row for each program, model and kind of work. A task counts once for a program: its last attempt that was judged."""
    from .evidence import FAILED, UNSURE, WORKED

    groups: dict[tuple, dict] = {}
    for attempt in _attempts(ws) if attempts is None else attempts:
        key = attempt["program"], attempt["model"] or "", attempt["kind"]
        group = groups.setdefault(key, {"attempts": 0, "cut_off": 0, "seconds": [], "judged": {}, "tasks": set()})
        group["attempts"] += 1
        group["cut_off"] += attempt["state"] == "interrupted"
        group["tasks"].add(attempt["task"])
        if attempt["result"] != UNSURE:
            group["judged"][attempt["task"]] = attempt["result"]
        if attempt["seconds"]:
            group["seconds"].append(attempt["seconds"])
    rows = []
    for (program, model, kind), group in sorted(groups.items()):
        results = list(group["judged"].values())
        rows.append({"program": program, "label": brains.LABELS[program], "model": model, "kind": kind, "tasks": len(group["tasks"]),
                     "attempts": group["attempts"], "worked": results.count(WORKED), "failed": results.count(FAILED),
                     "unknown": len(group["tasks"]) - len(results), "cut_off": group["cut_off"],
                     "seconds": statistics.median(group["seconds"]) if group["seconds"] else None,
                     "untimed": group["attempts"] - len(group["seconds"])})
    return rows


def better(ws: Workspace, specs: list[BrainSpec]) -> tuple[BrainSpec, str] | None:
    """The program that clearly did better than all the others here, and why. None: they can't be compared, or none did."""
    programs = [s for s in specs if s.kind in brains.PROGRAMS]
    if len({s.kind for s in programs}) < 2:
        return None
    judged: dict[str, dict[str, tuple[int, int]]] = {}
    rows = record(ws)
    for spec in programs:
        judged[spec.kind] = {r["kind"]: (r["worked"], r["worked"] + r["failed"]) for r in rows
                             if r["program"] == spec.kind and r["model"] == (spec.model or "") and r["worked"] + r["failed"] >= NEEDED}
    kinds = sorted(set.intersection(*(set(found) for found in judged.values())))
    if not kinds:
        return None
    # Each kind weighs the same, so a program that was mostly given easy work gains nothing by that.
    rate = {program: sum(found[k][0] / found[k][1] for k in kinds) / len(kinds) for program, found in judged.items()}
    top = max(rate, key=lambda program: rate[program])
    if any(rate[top] - other < CLEARLY - 1e-9 for program, other in rate.items() if program != top):
        return None
    done = {program: tuple(sum(found[k][i] for k in kinds) for i in (0, 1)) for program, found in judged.items()}
    words = ", ".join(f"{brains.LABELS[p]} {done[p][0]} of {done[p][1]}" for p in sorted(rate, key=lambda p: (-rate[p], p)))
    return next(s for s in programs if s.kind == top), f"it did better here on {' and '.join(kinds)} ({words} worked)"


def first_program(specs: list[BrainSpec]) -> BrainSpec | None:
    return next((s for s in specs if s.kind in brains.PROGRAMS), None)


def arrange(ws: Workspace, specs: list[BrainSpec]) -> list[BrainSpec]:
    """The same brains. The one that did better takes the place of the first program, and the others move down by one."""
    found = better(ws, specs) if in_use(ws) else None
    if found is None:
        return specs
    rest = [s for s in specs if s is not found[0]]
    place = specs.index(first_program(specs))
    return [*rest[:place], found[0], *rest[place:]]


# ----------------------------------------------------------------------------- in words
def explain(ws: Workspace) -> str:
    from . import presets

    if not in_use(ws):
        return "It doesn't change which brain is used."
    if presets.chosen(ws) not in (presets.AUTO, presets.BEST):
        return "It may change the order, but only with the preset Auto or Best."
    if presets.placed_by_you(ws):
        return "You gave an order yourself, so it changes nothing."
    chain = presets.arrange(ws, brains.usual_chain(ws))
    moved = presets.moved_by_results(ws)  # what it did to the order, which isn't always what the record alone would say
    found = moved or better(ws, chain)
    if found is None:
        return (f"No difference yet: each program needs {NEEDED} judged tasks of the same kind with the model it uses now, and one has to do "
                f"clearly better.{_other_models(ws, chain)}")
    place = "comes first" if found[0].session_key == chain[0].session_key else "comes before the other backups"
    if moved:
        return f"{found[0].label} {place}: {found[1]}."
    if found[0] is first_program(chain):
        return f"{found[0].label} already {place}, so nothing moved: {found[1]}."
    return f"{found[0].label}: {found[1]}, but {chain[0].label} stays first: {presets.stays_first(ws, chain[0])}."


def _other_models(ws: Workspace, chain: list[BrainSpec]) -> str:
    """Delegated work runs on the strong model, so it may say nothing about the model a program chats on."""
    rows, said = [r for r in record(ws) if r["worked"] + r["failed"]], {}
    for spec in chain:
        ran_on = {r["model"] or "its default model" for r in rows if r["program"] == spec.kind}
        chats_on = spec.model or "its default model"
        if ran_on and chats_on not in ran_on:
            said.setdefault(spec.kind, f" {brains.LABELS[spec.kind]}'s judged work ran on {', '.join(sorted(ran_on))}, but it chats on {chats_on}, "
                                       "so that work doesn't count.")
    return "".join(said.values())


def text(ws: Workspace) -> str:
    rows = record(ws)
    lines = [f"How each brain did on tracked work here. Used to choose: {'yes' if in_use(ws) else 'no'}. {explain(ws)}", ""]
    if not rows:
        lines.append("No tracked work yet. It starts with /delegate PROGRAM TASK, and --done-when COMMAND has the result checked.")
    for r in rows:
        lines.append(f"  {r['label']} · {r['model'] or 'default model'} · {r['kind']}: {r['worked']} worked, {r['failed']} failed, {r['unknown']} not checked"
                     + (f", {r['cut_off']} cut off" if r["cut_off"] else "")
                     + f" · usual time {'not measured' if r['seconds'] is None else _minutes(r['seconds'])}")
    return "\n".join([*lines, "", "What it cost isn't known: a subscription doesn't say what one task takes. Change it: mishmish brain results on|off"])


def _minutes(seconds: float) -> str:
    return f"{max(1, round(seconds / 60))} min"
