"""The Garden: your projects side by side, for `mishmish garden` and the first page of the dashboard.

Numbers and names only (see snapshot.py). What a task, question or check is about is read in its own project, by opening it.
Only you, at this computer, see the list: an account that is you in one project learns nothing here about another.
"""

from __future__ import annotations

import time
from pathlib import Path

from . import decisions, policy, projects, registry

ATTENTION, ACTIVE, QUIET = "attention", "active", "quiet"
TITLES = {ATTENTION: "Needs you", ACTIVE: "At work", QUIET: "Quiet"}
FACTS = ("id", "path", "folder", "name", "emoji", "state", "stale", "problem", "seen", "changed", "work", "checks", "brain")
NOT_YOURS = "Only the owner sees the list of projects, on this computer, never a brain or anything it starts."


def check() -> None:
    if policy.from_a_turn():
        raise PermissionError(NOT_YOURS)


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def _needs(row: dict, questions: int) -> list[str]:
    work, checks = row["work"] or {}, row["checks"] or {}
    said = [row["problem"]] if row["state"] not in (projects.OK, registry.NEW) else []
    for number, one, many in ((work.get("waiting", 0) + questions, "question waits for your approval", "questions wait for your approval"),
                              (work.get("attention", 0), "job stopped before it was done", "jobs stopped before they were done"),
                              (checks.get("failing", 0), "check found something wrong", "checks found something wrong"),
                              (checks.get("overdue", 0), "check is overdue", "checks are overdue"),
                              (checks.get("drafts", 0), "check waits for you to approve it", "checks wait for you to approve them")):
        if number:
            said.append(_count(number, one, many))
    return said


def _facts(row: dict, busy: bool) -> list[str]:
    work, checks, brain = row["work"] or {}, row["checks"] or {}, row["brain"] or {}
    said = [row["problem"]] if row["problem"] and row["state"] in (projects.OK, registry.NEW) else []
    if busy:
        said.append("Working on this dashboard's chat or a job")
    for number, one, many in ((work.get("running", 0), "job running", "jobs running"), (work.get("missions", 0), "mission open", "missions open"),
                              (work.get("unfinished", 0), "older unfinished job", "older unfinished jobs"),
                              (checks.get("on", 0), "scheduled check", "scheduled checks")):
        if number:
            said.append(_count(number, one, many))
    if checks.get("on") and not checks["running"]:
        said.append("Nothing is making its checks right now")
    if brain.get("state") in ("unavailable", "unknown"):
        said.append(f"Brain: {brain['label']}")
    return said


def overview(rooms: dict[str, dict] | None = None, here: str = "", now: float | None = None) -> dict:
    """`rooms` is what a dashboard has open: {project: {"busy": bool, "questions": number}}. `here` is the one it shows."""
    check()
    now, rooms = time.time() if now is None else now, rooms or {}
    try:
        rows = projects.listing(now)
    except (OSError, ValueError):
        return {"projects": [], "decisions": [], "hidden": 0, "at": now, "error": "This computer's list of projects can't be read. Nothing was changed. "
                                                                 f"Look at projects.json in {registry.homestore.home()}."}
    found = []
    for row in rows:
        key = row["id"] or registry.unsettled_name(row["path"])
        room = rooms.get(key) or {}
        needs = _needs(row, room.get("questions", 0))
        active = room.get("busy") or (row["work"] or {}).get("running") or (row["work"] or {}).get("missions") or (row["checks"] or {}).get("running")
        found.append({**{name: row[name] for name in FACTS}, "key": key, "title": Path(row["folder"]).name or row["folder"], "open": key in rooms, "here": key == here, "hidden": row["hidden"],
                      "group": ATTENTION if needs else ACTIVE if active else QUIET, "needs": needs,
                      "lines": needs + _facts(row, bool(room.get("busy")))})
    order = list(TITLES)
    shown = sorted((row for row in found if not row["hidden"]), key=lambda row: order.index(row["group"]))  # stable: the last opened first
    return {"projects": shown, "decisions": decisions.waiting(found, rooms, now), "hidden": len(found) - len(shown), "at": now, "error": ""}


def since(then: float | None, now: float) -> str:
    if not then:
        return "never"
    minutes = max(0, now - then) / 60
    for size, one in ((1440, "day"), (60, "hour"), (1, "minute")):
        if minutes >= size:
            number = int(minutes // size)
            return f"{number} {one}{'' if number == 1 else 's'} ago"
    return "just now"


def text() -> str:
    found = overview()
    if found["error"]:
        return f"⚠ {found['error']}"
    lines = []
    if found["decisions"]:
        lines.append(f"Waiting for your answer ({len(found['decisions'])})")
        for each in found["decisions"]:
            left = f" · {max(1, round((each['expires'] - found['at']) / 60))} min left" if each["expires"] and each["state"] == decisions.WAITING else ""
            lines += [f"  ✋ {each['title']} · {each['folder']}", f"      {each['about']}{' · ' + each['id'] if each['id'] else ''}{left}"]
        lines.append("  Answer in the project itself: open it on the dashboard, or run mishmish chat there.")
    for group, title in TITLES.items():
        rows = [row for row in found["projects"] if row["group"] == group]
        if not rows:
            continue
        lines += [f"{title} ({len(rows)})"]
        for row in rows:
            seen = f"last opened {since(row['seen'], found['at'])}" if row["seen"] else "not opened lately"
            lines.append(f"  {row['emoji'] or '🌱'} {row['title']} · {row['name']} · {row['folder']}{' · may be out of date' if row['stale'] else ''}")
            lines += [f"      {line}" for line in row["lines"]]
            lines.append(f"      {seen}" + (f" · {row['id'][:8]}" if row["id"] else ""))
    if not lines:
        lines = ["Nothing is growing here yet. Go to a folder and run: mishmish init"]
    if found["hidden"]:
        lines.append(f"{found['hidden']} hidden (opening one brings it back)")
    return "\n".join(lines)


def named(start: str) -> str:
    """The project whose ID starts like that."""
    check()
    found = [project for project in registry.entries() if start and project.startswith(start.lower())]
    if len(found) != 1:
        raise ValueError("Give the ID that `mishmish garden` shows next to the project.")
    return found[0]
