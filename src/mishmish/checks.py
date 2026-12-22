"""What a scheduled check looks at, and how to say it in words.

There is a short list of kinds. `file` and `tests` only read one file of the project, and use no brain. `ask` is a question for
your brain, for what needs judgement. A definition is complete, in one form, and never changed: a different check is a new one.
"""

from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from . import notices
from .safety import is_plain, printable
from .schedule import DAYS, Schedule, parse_active_hours, zone, zone_of
from .workspace import Workspace

HEALTHY, UNHEALTHY, UNKNOWN, SKIPPED = "healthy", "unhealthy", "unknown", "skipped"
KINDS = {"file": "a file that must have changed recently", "tests": "a saved test report (JUnit XML)",
         "ask": "a question for your brain"}
TELLS = {"alerts": notices.ALERTS, "owner": notices.OWNER, "nobody": None}
MAX_REPORT = 5_000_000
MAX_A_DAY = 100
CLOCK_SLACK = 300  # seconds a file may be from the future


class CheckError(ValueError):
    """The check doesn't hold together. Nothing was saved."""


# ----------------------------------------------------------------------------- the definition
def _fields(value: object, allowed: tuple[str, ...], what: str) -> dict:
    if not isinstance(value, dict):
        raise CheckError(f"The {what} must be a set of named fields.")
    unknown = [str(name) for name in value if name not in allowed]
    if unknown:
        raise CheckError(f"The {what} has a field this Mishmish doesn't know: {printable(', '.join(unknown))[:200]}.")
    return value


def _text(value: object, what: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise CheckError(f"Write the {what}, in at most {limit} characters.")
    if not is_plain(value.strip(), max_lines=20):
        raise CheckError(f"The {what} has hidden characters or long gaps, so you couldn't see all of it.")
    return value.strip()


def _number(value: object, what: str, most: int) -> int:
    if type(value) is not int or not 0 < value <= most:
        raise CheckError(f"Give the {what} as a whole number from 1 to {most}.")
    return value


def _path(value: object) -> str:
    text = _text(value, "path of the file", 300).replace("\\", "/")
    parts = text.split("/")
    if text.startswith(("/", "~")) or ":" in parts[0] or ".." in parts or "\n" in text:
        raise CheckError("Name a file inside the project, like reports/tests.xml.")
    return text


def _look_at(value: object) -> dict:
    kind = value.get("kind") if isinstance(value, dict) else None
    if not isinstance(kind, str) or kind not in KINDS:
        raise CheckError("Choose what to check: " + "; ".join(f"{name}: {what}" for name, what in KINDS.items()) + ".")
    if kind == "ask":
        found = _fields(value, ("kind", "question"), "check")
        return {"kind": kind, "question": _text(found.get("question"), "question", 2000)}
    found = _fields(value, ("kind", "path", "hours"), "check")
    hours = found.get("hours")
    if hours is not None or kind == "file":
        hours = _number(hours, "hours before it is too old", 24 * 366)
    return {"kind": kind, "path": _path(found.get("path")), "hours": hours}


def _when(value: object) -> dict:
    found = _fields(value, ("every", "hours", "at", "days"), "schedule")
    if ("at" in found) == ("every" in found):
        raise CheckError("Say when: every so many minutes, or at a time of day.")
    if "every" in found:
        if "days" in found:
            raise CheckError("Days go with a time of day.")
        hours = found.get("hours") or ""
        try:
            parse_active_hours(hours)
        except ValueError as error:
            raise CheckError(str(error)) from None
        return {"every": _number(found["every"], "minutes between checks", 7 * 24 * 60), "hours": str(hours).strip()}
    at = found["at"]
    if "hours" in found or not isinstance(at, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
        raise CheckError("Write the time of day like 09:00.")
    days = found.get("days", list(DAYS))
    if not isinstance(days, list) or not days or any(day not in DAYS for day in days):
        raise CheckError(f"Choose the days from: {', '.join(DAYS)}.")
    return {"at": at, "days": [day for day in DAYS if day in days]}


def validated(ws: Workspace, value: object) -> dict:
    """The definition, complete and in one form. Anything unknown or contradictory is refused, never guessed."""
    found = _fields(value, ("title", "check", "schedule", "timezone", "tell", "after", "minutes", "per_day"), "check")
    look = _look_at(found.get("check"))
    name = found.get("timezone")
    try:
        where = (zone(name) if isinstance(name, str) and name else zone_of(ws)).name
    except ValueError as error:
        raise CheckError(str(error)) from None
    tell = found.get("tell", "alerts")
    if not isinstance(tell, str) or tell not in TELLS:
        raise CheckError("Choose who is told: alerts (your alert chats), owner (your own private chats) or nobody.")
    whole = {"title": _text(found.get("title"), "name of the check", 100).replace("\n", " "), "check": look,
             "schedule": _when(found.get("schedule")), "timezone": where, "tell": tell,
             "after": _number(found.get("after", 1), "failures before you are told", 20)}
    if look["kind"] == "ask":
        return {**whole, "minutes": _number(found.get("minutes", 10), "minutes one answer may take", 120),
                "per_day": _number(found.get("per_day", 24), "answers a day", MAX_A_DAY)}
    if "minutes" in found or "per_day" in found:
        raise CheckError("This check uses no brain, so it needs no limits on that.")
    return whole


def schedule_of(ws: Workspace, definition: dict) -> Schedule:
    when = definition["schedule"]
    try:
        where = zone(definition["timezone"])
    except ValueError:
        where = zone_of(ws)  # the computer it was made on didn't say what its zone is called
    return Schedule(where, when.get("every", 0), when.get("hours", ""), when.get("at", ""), tuple(when.get("days", DAYS)))


def looks_at(look: dict) -> str:
    if look["kind"] == "ask":
        return f"asks your brain: {look['question']}"
    if look["kind"] == "file":
        return f"{look['path']} must have changed in the last {look['hours']} hours. No brain is used."
    return (f"the test report {look['path']} must show no failures"
            + (f", and be less than {look['hours']} hours old" if look["hours"] else "") + ". No brain is used.")


# ----------------------------------------------------------------------------- looking, without a brain
def _age(path: Path, now: float) -> float:
    return (now - path.stat().st_mtime) / 3600


def look(ws: Workspace, check: dict, now: float | None = None) -> tuple[str, str]:
    """(outcome, what was seen). It reads one file of the project, and what it can't make out is unknown."""
    now = time.time() if now is None else now
    project, name = ws.project_root.resolve(), check["path"]
    try:
        path = (project / name).resolve()
        if not path.is_relative_to(project) or {".git", ".mishmish"} & {part.lower() for part in path.relative_to(project).parts}:
            return UNKNOWN, f"{name} leads outside the project's own files, so it wasn't read."
        if not path.exists():
            return (UNHEALTHY if check["kind"] == "file" else UNKNOWN), f"{name} isn't there."
        if not path.is_file():
            return UNKNOWN, f"{name} isn't a file."
        age = _age(path, now)
        if age * 3600 < -CLOCK_SLACK:
            return UNKNOWN, f"{name} says it was changed in the future, so its age can't be known."
        old = check["hours"] is not None and age > check["hours"]
        if check["kind"] == "file":
            seen = f"{name} was last changed {max(0, age):.1f} hours ago"
            return (UNHEALTHY, f"{seen}, more than {check['hours']}.") if old else (HEALTHY, f"{seen}.")
        if old:
            return UNKNOWN, f"{name} is {age:.1f} hours old, so it says nothing about now."
        return _tests(path, name)
    except (OSError, RuntimeError, ValueError) as error:
        return UNKNOWN, f"{name} couldn't be read ({type(error).__name__})."


def _tests(path: Path, name: str) -> tuple[str, str]:
    if path.stat().st_size > MAX_REPORT:
        return UNKNOWN, f"{name} is too large to read."
    raw = path.read_bytes()
    if b"\0" in raw or b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:  # those can make a small file expand without end
        return UNKNOWN, f"{name} isn't a plain test report."
    try:
        cases = list(ET.fromstring(raw).iter("testcase"))
    except ET.ParseError:
        return UNKNOWN, f"{name} isn't a complete test report."
    failed = [case for case in cases if case.find("failure") is not None or case.find("error") is not None]
    ran = [case for case in cases if case.find("skipped") is None]
    if failed:
        names = ", ".join(printable(case.get("name") or "?")[:80] for case in failed[:3])
        return UNHEALTHY, f"{len(failed)} of {len(cases)} tests failed: {names}{', …' if len(failed) > 3 else ''}"
    if not ran:
        return UNKNOWN, f"{name} has no test that ran."
    return HEALTHY, f"{len(ran)} tests passed."
