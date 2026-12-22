"""What you see of a mission and the commands that steer it, the same from every interface.

`overview` gives facts, worked out from the tasks each time, so nothing here can be out of date. `text` puts them in words.
Who may see or do what is decided in missions.py, before anything is looked up.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from . import budgets, policy, tasks, verify, work_view
from .brains import PROGRAMS
from .compat import getenv
from .execution import WORKTREE
from .missions import ACTIONS as ALLOWED
from .missions import QUOTA
from .missions import CONTROLS, DECISION, HOW, STOPS, TO_REVIEW, MissionError, Missions, in_order, preview_text
from .safety import printable
from .tools import RUNTIME, Tool, _schema
from .work_service import WorkRefused, WorkRequest
from .workspace import Workspace

RUNS = ("start", "resume")  # these run workers, so the caller carries them out (see Agent.mission_command)
NEEDS = {"list": "status", "status": "status", "plan": "status", "new": "plan", "edit": "plan", "approve": "approve",
         "start": "resume", "resume": "resume", "pause": "stop", "stop": "stop", "decide": "accept", "extend": "approve"}
ACTIONS = tuple(NEEDS)
HELP = ("/mission list · /mission status ID · /mission plan ID · /mission approve ID CODE\n"
        "/mission start ID · /mission pause ID · /mission stop ID · /mission resume ID\n"
        "/mission decide ID TASK yes|no · /mission extend ID attempts=N minutes=N usage=N deadline=TIME\n"
        "On this computer: /mission new FILE · /mission edit ID VERSION FILE")
CODE = 12  # how much of the preview's token is typed
MAX_FILE = 500_000
STATES = {"ended": "ended, without what you said no to"}


# ----------------------------------------------------------------------------- facts
def _item(missions: Missions, plan: dict, step: dict) -> dict:
    found = {**step, "goal": printable(plan["goal"]), "strategy": plan["strategy"], "program": plan["program"], "after": plan["after"],
             "attempt": None, "verification": None, "accepted": "no", "verified": False, "checks": [], "report": "",
             "worktree": None, "changes": "", "approvals": [], "recovery": "", "reviewable": False}
    if step["task"]:
        task = work_view.details(missions.store, step["task"])
        found.update({name: task[name] for name in ("verification", "accepted", "checks", "report", "worktree", "changes", "recovery")},
                     attempt=task["run"], approvals=[request for request in task["approvals"] if request["state"] == "pending"])
        found["reviewable"] = missions.reviewable(step["task"])
        # What was finished counts as verified by a check that still holds, or by the owner, never by the worker's word.
        found["verified"] = step["state"] == "completed" and (task["verification"] == verify.PASSED or task["accepted"] == "yes")
    return found


def _allowance(limits: dict, spent: dict) -> dict:
    used = {"attempts": spent["attempts"], "minutes": math.ceil(spent["seconds"] / 60), "usage": round(spent["usage"], 1)}
    return {**{name: None if limits[name] is None else
               {"limit": limits[name], "used": used[name], "left": round(max(0, limits[name] - used[name]), 1)} for name in budgets.AMOUNTS},
            "deadline": limits["deadline"], "unknown": spent["unknown"]}


def _awaited(item: dict, items: list[dict]) -> bool:
    """Will a task that hasn't been set up yet start from this one's files?"""
    reached, following = {item["id"]}, False
    for other in in_order({"tasks": items}):
        if reached.intersection(other["after"]):
            following = following or other["strategy"] != DECISION and not other["task"] and other["state"] != "skipped"
            if other["strategy"] != WORKTREE:  # a review or a decision passes on what it was given
                reached.add(other["id"])
    return following


def _to_review(found: dict) -> dict | None:
    """The first finished result that neither a check nor the owner vouches for."""
    return next((item for item in found["items"] if item["state"] == "completed" and item["task"] and not item["verified"]
                 and item["reviewable"]), None)


def _next(found: dict, refusal: str) -> dict:
    """The one thing to do now. `command` is for a chat; a page has a button for each `kind`."""
    mission, items = found["id"], found["items"]

    def say(kind: str, text: str, command: str = "") -> dict:
        return {"kind": kind, "text": text, "command": command}

    unseen = _to_review(found) if found["shown_state"] in ("ended", TO_REVIEW) else None
    if unseen and unseen["verification"] != "manual":
        return say("check", f"The files of '{unseen['id']}' changed after their check. Check them again.",
                   f"/delegate check {unseen['task']} {unseen['attempt']}")
    if unseen:
        return say("accept", f"Review the result of '{unseen['id']}', and accept it if it is right.",
                   f"/delegate accept {unseen['task']} {unseen['attempt']}")
    if found["state"] == "completed":
        return say("done", "Read the results, then bring the changes you want into your branch." if
                   any(item["worktree"] for item in items) else "Read the reports.")
    if found["state"] == "draft":
        if found["preview"]["blockers"]:
            return say("fix", " ".join(found["preview"]["blockers"]))
        if not found["approved"]:
            return say("approve plan", "Read the plan, and approve it if it is right.",
                       f"/mission approve {mission} {found['preview']['token'][:CODE]}")
        return say("start", "You approved this plan, so it can start.", f"/mission start {mission}")
    if found["approvals"]:
        request = found["approvals"][0]
        return say("approve", f"'{request['step']}' waits for your approval.",
                   f"/delegate approve {request['task']} {request['attempt']} {request['id']} yes|no")
    if found["state"] == "running":
        if found["wanted"]:
            return say("wait", "It pauses after the current task." if found["wanted"] == "pause" else "It is stopping.")
        working = [item["id"] for item in items if item["state"] == "running"]
        return say("wait", f"Nothing from you. Working on {', '.join(working) or 'the next task'}.")
    unsure = next((item for item in items if item["recovery"]), None)
    if unsure:
        return say("review", f"Review what '{unsure['id']}' may have done, resume that task, then resume the mission.",
                   f"/delegate resume {unsure['task']} reviewed {unsure['attempt']}")
    asking = next((item for item in items if item["state"] == "needs you"), None)
    if asking:
        return say("decide", f"Decide: {' '.join(asking['goal'].split())}", f"/mission decide {mission} {asking['id']} yes|no")
    edited = next((item for item in items if item["state"] == "completed" and item["verification"] == "stale" and _awaited(item, items)), None)
    if edited:
        return say("check", f"The files of '{edited['id']}' changed after their check. Check them again, then resume.",
                   f"/delegate check {edited['task']} {edited['attempt']}")
    if found["shown_state"] == "ended":
        declined = next(item["id"] for item in items if item["state"] == "skipped")
        return say("ended", "Nothing is left to do. You can still change your no to a yes.", f"/mission decide {mission} {declined} yes")
    if refusal and any(item["state"] != "completed" for item in items):
        return say("extend", refusal, f"/mission extend {mission} " + (
            "deadline=2027-01-15T18:00+01:00" if budgets.passed(found["limits"]["deadline"]) else "attempts=N minutes=N"))
    if "task failed" not in found["plan"]["stop_when"] and any(item["state"] == "failed" and item["task_state"] == QUOTA for item in items):
        return say("resume", "A subscription limit stopped it. `mishmish serve` goes on with it once the limit is back, or resume it "
                             "yourself.", f"/mission resume {mission}")
    return say("resume", "Resume it to go on.", f"/mission resume {mission}")


def overview(ws: Workspace, request: WorkRequest, mission: str) -> dict:
    missions = Missions(ws)
    found = missions.progress(request, mission)  # checks who is asking first
    items = [_item(missions, plan, step) for plan, step in zip(found["plan"]["tasks"], found.pop("steps"))]
    work = [item for item in items if item["strategy"] != DECISION]
    states = [item["state"] for item in items]
    shown = missions.preview(request, mission)
    plan = {**found["plan"], "objective": printable(found["plan"]["objective"]),  # a brain may have written them
            "criteria": [printable(line) for line in found["plan"]["criteria"]]}
    found.update(
        plan=plan, items=items, shown_state=found["state"],
        preview={"text": preview_text(shown), "token": shown["token"], "blockers": shown["blockers"]},
        allowance=_allowance(found["limits"], found["spent"]),
        approvals=[{**approval, "step": item["id"], "task": item["task"]} for item in items for approval in item["approvals"]],
        counts={"tasks": len(work), "done": sum(item["state"] == "completed" for item in work),
                "verified": sum(item["verified"] for item in work), "skipped": states.count("skipped"),
                "blocked": states.count("blocked"), "decisions": states.count("needs you")})
    if found["state"] not in ("draft", "running", "completed") and "skipped" in states and set(states) <= {"completed", "skipped"}:
        found["shown_state"] = "ended"
    elif found["state"] == "completed" and _to_review(found):
        found["shown_state"] = TO_REVIEW
    with missions.store._db() as db:
        refusal = budgets.refusal(db, mission)
    return {**found, "next": _next(found, refusal)}


# ----------------------------------------------------------------------------- in words
def _line(value: str, limit: int = 300) -> str:
    return printable(" ".join(value.split()))[:limit]


def _item_lines(item: dict) -> list[str]:
    lines = [f"- {item['id']} · {item['program'] or 'your decision'}"
             + (f" · task {item['task']} · attempt {item['attempt']}" if item["task"] else "")]
    if item["reason"] and item["state"] in ("failed", "blocked", "skipped"):
        lines.append(f"  {_line(item['reason'])}")
    if item["state"] == "completed" and item["task"]:
        accepted = " · accepted by you" if item["accepted"] == "yes" else ""
        lines.append(f"  Verification: {work_view.VERIFICATION[item['verification']]}{accepted}")
    lines += [f"  Check {check['outcome']}: {printable(check['command'])}" for check in item["checks"]]
    if item["report"] and item["state"] == "completed":
        lines.append(f"  Worker's report: {_line(item['report'])}")
    if item["worktree"]:
        lines.append(f"  Files: {item['worktree']}")
    return lines


GROUPS = (("completed", "Done"), ("running", "Working on"), ("needs you", "Needs your decision"), ("failed", "Not done"),
          ("blocked", "Blocked"), ("skipped", "Skipped because of your no"), ("ready", "Ready"), ("waiting", "Waiting for others"))


def text(found: dict) -> str:
    following = [f"Next: {printable(found['next']['text'])}", *([found["next"]["command"]] if found["next"]["command"] else [])]
    if found["state"] == "draft":
        return "\n".join([found["preview"]["text"], "", *following])
    counts, allowance = found["counts"], found["allowance"]
    lines = [f"Mission {found['id']} · {STATES.get(found['shown_state'], found['shown_state'])}", _line(found["plan"]["objective"]),
             f"Verified {counts['verified']} of {counts['tasks']} tasks · done {counts['done']}"
             + "".join(f" · {name} {counts[name]}" for name in ("skipped", "blocked") if counts[name])]
    if found["reason"]:
        lines.append(_line(found["reason"], 500))
    for state, title in GROUPS:
        chosen = [item for item in found["items"] if item["state"] == state]
        if chosen:
            lines += ["", f"{title}:", *(line for item in chosen for line in _item_lines(item))]
    for request in found["approvals"]:
        lines += ["", f"Approval {request['id']} for '{request['step']}':", printable(request["summary"])]  # all of it: a yes is for exactly this
    left = [f"{allowance[name]['left']} of {allowance[name]['limit']} {'points of usage' if name == 'usage' else name}"
            for name in budgets.AMOUNTS if allowance[name]]
    lines += ["", f"Left: {', '.join(left)}" + (f" · until {allowance['deadline']}" if allowance["deadline"] else "")]
    if allowance["unknown"] and allowance["usage"]:
        lines.append("Some attempts didn't report their usage, so less may be left.")
    if found["state"] == "completed" or found["shown_state"] == "ended":
        lines += ["Done when:", *(f"- {_line(item)}" for item in found["plan"]["criteria"]), "Nothing was merged or published."]
    return "\n".join([*lines, "", *following])


def list_text(found: list[dict]) -> str:
    return "\n".join(f"{item['id']} · {item['state']} · {item['done']} of {item['tasks']} done · {_line(item['objective'], 72)}"
                     for item in found) or "No missions in this project."


# ----------------------------------------------------------------------------- commands
def json_file(ws: Workspace, request: WorkRequest, name: str, what: str = "plan") -> object:
    if request.origin not in ("terminal", "cli"):
        raise WorkRefused(f"A {what} can only be read from a file on this computer. Here, say what you want and I can draft one.")
    try:
        path = Path(ws.project_root) / Path(name).expanduser()
        if path.stat().st_size > MAX_FILE:
            raise MissionError(f"That file is too large to be a {what}.")
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise MissionError(f"Couldn't read {printable(name)[:200]}.") from None
    except ValueError as error:
        raise error if isinstance(error, MissionError) else MissionError(f"That file isn't a {what} in JSON.") from None


def _more(words: list[str]) -> dict:
    found: dict = {}
    for word in words:
        name, equals, value = word.partition("=")
        if not equals or name not in (*budgets.AMOUNTS, "deadline") or name in found:
            raise MissionError(HELP)
        if name != "deadline" and not (value.isascii() and value.isdigit() and len(value) < 10):
            raise MissionError(f"Extend by a whole number of {name}, more than 0.")
        found[name] = value if name == "deadline" else int(value)
    return found


def target(ws: Workspace, request: WorkRequest, action: str, text_: str) -> str:
    """The mission to run, once it is clear that this person may."""
    Missions(ws)._authorize(request, NEEDS[action])
    if len(text_.split()) != 1:
        raise MissionError(HELP)
    return text_.strip()


def command(ws: Workspace, request: WorkRequest, action: str, text_: str = "") -> str:
    """Every `/mission` command that doesn't run a worker, answered in words. What can't be done is said, not raised."""
    try:
        return _command(ws, request, action, text_)
    except (WorkRefused, tasks.TaskError) as error:
        return str(error)


def _command(ws: Workspace, request: WorkRequest, action: str, text_: str) -> str:
    missions = Missions(ws)
    missions._authorize(request, NEEDS.get(action, "status"))  # who may ask comes before what they asked
    words = text_.split()
    if action == "new" and words:
        mission = missions.define(request, json_file(ws, request, text_.strip()))
        return text(overview(ws, request, mission))
    if action == "edit" and len(words) >= 3 and words[1].isdigit():
        missions.edit(request, words[0], json_file(ws, request, text_.split(None, 2)[2].strip()), int(words[1]))
        return text(overview(ws, request, words[0]))
    if action == "extend" and len(words) >= 2:
        missions.extend(request, words[0], **_more(words[1:]))
        return text(overview(ws, request, words[0]))
    sizes = {"list": 0, "status": 1, "plan": 1, "approve": 2, "pause": 1, "stop": 1, "decide": 3}
    if len(words) != sizes.get(action, -1) or action == "decide" and words[2] not in ("yes", "no"):
        raise MissionError(HELP)
    if action == "list":
        return list_text(missions.listed(request))
    mission = words[0]
    if action == "plan":
        return preview_text(missions.preview(request, mission))
    if action == "approve":
        token = missions.preview(request, mission)["token"]
        missions.approve(request, mission, token if len(words[1]) >= CODE and token.startswith(words[1]) else words[1])
    elif action in CONTROLS:
        found = missions.control(request, mission, action)
        if found["state"] == "running":
            return (f"Mission {mission} is stopping." if found["wanted"] == "stop" else
                    f"Mission {mission} pauses after the current task.")
    elif action == "decide":
        missions.decide(request, mission, words[1], words[2] == "yes")
        return f"You said {words[2]} to '{words[1]}'.\n" + text(overview(ws, request, mission))
    return text(overview(ws, request, mission))


# ----------------------------------------------------------------------------- a brain's draft
def from_a_brain(ws: Workspace, what: str) -> WorkRequest:
    """A brain drafting something in the conversation it is answering, with no more access than that has."""
    channel = getattr(RUNTIME, "channel", None) or ""
    if getattr(RUNTIME, "execution", None) or getenv("HELPER"):
        raise WorkRefused(f"A worker can't draft {what}.")
    return WorkRequest("plan", ws.root, channel, getattr(RUNTIME, "session", None) or "",
                       not policy.shared_now(ws, channel),  # a turn on this computer is private without saying so
                       person=getattr(RUNTIME, "person", "") or "")


def _draft(ws: Workspace, args: dict) -> str:
    """Save what a brain proposes. It is refused a check here as well, since some brains run in the owner's own process."""
    plan = args.get("plan")
    found = plan.get("tasks") if isinstance(plan, dict) else None
    if isinstance(found, list) and any(isinstance(step, dict) and step.get("checks") for step in found):
        raise WorkRefused("Only your human can add checks: they are commands that run on their computer. Leave them out, and say "
                          "in your reply which checks you suggest.")
    request = from_a_brain(ws, "a mission")
    missions, mission = Missions(ws), str(args.get("mission") or "")
    if mission:
        missions.edit(request, mission, plan, args.get("version"))
    else:
        mission = missions.define(request, plan)
    return (f"{preview_text(missions.preview(request, mission))}\n\nSaved as a draft. Nothing runs before your human approves it, and "
            f"you can't. Sum it up for them, and say they can read and approve it with /mission status {mission} or on the Work page.")


def tool_list() -> list[Tool]:
    text_, names = {"type": "string"}, {"type": "array", "items": {"type": "string"}}
    number = {"type": "integer", "minimum": 1}
    step = _schema({"id": {**text_, "description": "a short name: lowercase letters, digits and dashes"}, "goal": text_,
                    "strategy": {**text_, "enum": list(HOW), "description": "; ".join(f"{name}: {how}" for name, how in HOW.items())},
                    "program": {**text_, "enum": list(PROGRAMS), "description": "the worker; leave it out for a decision"},
                    "after": {**names, "description": "the tasks it waits for"}}, ["id", "goal", "strategy"])
    plan = _schema({"objective": text_, "criteria": {**names, "description": "how your human will know it is done"},
                    "tasks": {"type": "array", "items": step},
                    "actions": {"type": "array", "items": {**text_, "enum": list(ALLOWED)}, "description": "what the tasks need"},
                    "budget": _schema({"attempts": number, "minutes": number, "usage": number}, ["attempts", "minutes"]),
                    "deadline": {**text_, "description": "with its UTC offset, like 2027-01-15T18:00+01:00"},
                    "stop_when": {"type": "array", "items": {**text_, "enum": list(STOPS)}}},
                   ["objective", "criteria", "tasks", "actions", "budget"])
    return [Tool("draft_mission",
                 "Draft a mission when your human gives a goal that takes several tasks: the tasks, their order, and limits. It is only "
                 "a draft, which they read and approve. Without Git, use only `review` and `decision` tasks. Publishing, or anything "
                 "else that can't be undone, is a `decision`. To change a draft, give its `mission` and `version`.",
                 _schema({"plan": plan, "mission": text_, "version": number}, ["plan"]), _draft)]
