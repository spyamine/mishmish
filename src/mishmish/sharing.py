"""From one project to another, or to the hive: one thing you chose, exactly as you read it, when you say so.

Always in two steps. `preview` shows the text that would arrive, what was taken out of it, what is there already and what happens
next, with a code. `send` does it only for that code, once. Looking, and saying no, change nothing.

- What goes: a lesson or a skill that you let others read in its own project. Never what is private or not reviewed.
- How it arrives: private and waiting for your review there, like everything that comes from elsewhere. It never takes the
  place of anything by itself.
- A **link** says that things may go from one project to another. The first thing you send opens it. Closing it stops what would
  come after, and what went before stays, as the other project's own.
- Work for another project becomes a mission there, as a draft: its own permissions, limits, checks and approval. Only a summary
  you read first comes back.

Links and receipts are kept on this computer by the projects' identities (projects.json, see registry.py), so a copy of a
project has none. They hold IDs and digests, never titles or texts.
"""

from __future__ import annotations

import re
import shutil
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from . import experience, homestore, knowledge, policy, registry, skill_growth, skills
from .workspace import CONFIG_FILE, Workspace, WorkspaceError

HIVE = "hive"
BOTH, REPLACE = "both", "replace"
FROM_ELSEWHERE = "another project"  # what a lesson's file says: files travel, and a name could say too much
SENDING, DONE, FAILED = "sending", "done", "failed"
MAX_TEXT = 4000
LIMITS = {"attempts": 2, "minutes": 60}  # of work for another project, until you change them there
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
NOT_YOU = "Only the owner moves things between projects, on this computer, never a brain or anything it starts."
CLOSED = "You closed the link from {a} to {b}, so nothing goes that way. Open it again first."


class SharingError(ValueError):
    pass


@dataclass(frozen=True)
class WorkOrder:
    goal: str
    program: str
    review: bool = False  # only read
    checks: tuple[str, ...] = ()


# ----------------------------------------------------------------------------- the two ends
def check() -> None:
    if policy.from_a_turn():
        raise PermissionError(NOT_YOU)


def _me(ws: Workspace) -> str:
    check()
    if refused := registry.refusal(ws):
        raise SharingError(refused)
    return registry.identity(ws)


def _at(project: str) -> Workspace | None:
    """The project, if it is where it was last seen."""
    entry = registry.entries().get(project)
    try:
        if entry and registry.look(Path(entry["path"])).id == project:
            return Workspace(Path(entry["path"]))
    except (OSError, ValueError, WorkspaceError):
        pass
    return None


def _other(me: str, project: str) -> Workspace:
    there = _at(project)
    if there is None:
        raise SharingError("That project isn't where it was last seen, or this computer doesn't know it. Open it first.")
    if project == me:
        raise SharingError("That is this same project.")
    return there


def named(start: str) -> str:
    """A project by how its ID starts, or the hive."""
    if start == HIVE:
        return HIVE
    from . import garden_view

    return garden_view.named(start)


def _title(ws: Workspace | None) -> str:
    return ws.project_root.name if ws else "a project that isn't there"


# ----------------------------------------------------------------------------- links and receipts
def _key(source: str, to: str) -> str:
    return f"{source}>{to}"


def link(source: str, to: str) -> str:
    """"open", "closed", or "new": nothing went that way yet."""
    found = (homestore.projects_book().get("links") or {}).get(_key(source, to))
    return "new" if not isinstance(found, dict) else "open" if found.get("open") else "closed"


def _receipts() -> dict[str, dict]:
    return homestore.projects_book().get("receipts") or {}


def _claim(receipt: dict, a: str, b: str) -> dict | None:
    """Write down that this is being done, if the link allows it. Returns the receipt of the same thing when there is one."""
    def change(book: dict) -> dict | None:
        links, receipts = book.setdefault("links", {}), book.setdefault("receipts", {})
        if not links.setdefault(_key(receipt["from"], receipt["to"]), {"open": True, "since": time.time()}).get("open"):
            raise SharingError(CLOSED.format(a=a, b=b))
        before = receipts.get(receipt["id"])
        if before is None:
            receipts[receipt["id"]] = receipt
        return before

    return homestore.update_projects(change)


def _settle(receipt: dict, **more) -> dict:
    def change(book: dict) -> dict:
        found = book["receipts"][receipt["id"]]
        found.update(more)
        return dict(found)

    return homestore.update_projects(change)


def set_link(ws: Workspace, to: str, open_: bool) -> str:
    """Open or close the way from this project to another one, or to the hive."""
    me = _me(ws)
    if to != HIVE and (to == me or to not in registry.entries()):
        raise SharingError("Choose another project that this computer knows.")
    homestore.update_projects(lambda book: book.setdefault("links", {}).setdefault(_key(me, to), {"since": time.time()}).update(open=open_, changed=time.time()))
    a, b = ws.project_root.name, "the hive" if to == HIVE else _title(_at(to))
    if open_:
        return f"Things may go from {a} to {b}. Each one still needs your yes."
    went = [each for each in _receipts().values() if (each["from"], each["to"], each["state"]) == (me, to, DONE)]
    there = ("" if not went else f" {len(went)} {'thing' if len(went) == 1 else 'things'} went before and stays there as its own copy. To remove one, "
             + ("forget it in the project it came from, or delete it in the hive's folder." if to == HIVE else f"open {b} and forget it, or stop the work there."))
    return f"Closed: nothing goes from {a} to {b} any more.{there}"


def record(me: str, to: str, kind: str, item: str, version: str) -> None:
    """A receipt for what an older command did itself: `experience share`, `skills share` and `experience import`."""
    if me:
        at = time.time()
        found = {"id": knowledge._digest(me, to, item, version, str(at))[:12], "from": me, "to": to, "kind": kind, "item": item, "version": version,
                 "at": at, "state": DONE, "arrived": item, "summary": ""}
        homestore.update_projects(lambda book: (book.setdefault("receipts", {}).__setitem__(found["id"], found),
                                                book.setdefault("links", {}).setdefault(_key(me, to), {"open": True, "since": at})))


def closed(source: str, to: str) -> bool:
    return bool(source) and link(source, to) == "closed"


def owner_of(path: Path) -> str:
    """The project a folder belongs to, or "": the mishmish's own folder, one inside it, or the project around it."""
    path = Path(path).resolve()
    for folder in (path / ".mishmish", path / ".minion", path, *path.parents):
        if (folder / CONFIG_FILE).is_file():
            found = registry.look(folder).id
            if found:
                return found
    return ""


# ----------------------------------------------------------------------------- what is taken out
def redacted(text: str, ws: Workspace) -> tuple[str, list[str]]:
    """The text without what names you or this computer. Returns it with what was taken out, in words."""
    removed = []
    clean = experience.scrub(text)
    if clean != text:
        removed.append("something that looks like a key, token or password")
    roots = {str(ws.project_root): "<project>", str(ws.project_root.resolve()): "<project>", str(Path.home()): "~", str(Path.home().resolve()): "~"}
    for folder in sorted(roots, key=len, reverse=True):
        if len(folder) > 1 and folder in clean:
            clean = clean.replace(folder, roots[folder])
            said = "where the project is on this computer" if roots[folder] != "~" else "your home folder"
            removed += [said] if said not in removed else []
    if EMAIL.search(clean):
        clean = EMAIL.sub("[email]", clean)
        removed.append("an email address")
    return clean, removed


def _mentions(text: str, ws: Workspace) -> list[str]:
    """Names it still has. They may be harmless, so you decide."""
    return [name for name in dict.fromkeys((ws.project_root.name, ws.name)) if len(name) > 2 and name.lower() != "mishmish"
            and re.search(rf"\b{re.escape(name)}\b", text, re.I)]


# ----------------------------------------------------------------------------- one lesson or skill
def _chosen(ws: Workspace, item_id: str) -> knowledge.Item:
    item = knowledge.find(ws, item_id)
    if item.kind not in ("lesson", "skill") or item.id.split(":", 1)[0] not in ("lesson", "skill"):
        raise SharingError("Only this project's own lessons and skills can go to another one. Teach a fact as a lesson first.")
    if item.visibility != knowledge.PROJECT:
        raise SharingError(f"“{item.title}” is only yours here. Let others read it first, on the Knowledge page: then it can go.")
    if item.kind == "skill" and Path(item.source).name in skill_growth.turned_off(ws):
        raise SharingError(f"You turned “{item.title}” off. Turn it on before sharing it.")
    return item


def _skill_files(folder: Path) -> list[Path]:
    if folder.is_symlink() or any(path.is_symlink() for path in folder.rglob("*")):
        raise SharingError("This skill has a link to another place, so what would go along can't be shown. Replace it with the file itself.")
    return knowledge._skill_files(folder)


def _contents(folder: Path) -> list[tuple]:
    return [(path.relative_to(folder), path.read_bytes()) for path in knowledge._skill_files(folder)]


def _there(ws: Workspace, title: str, text: str, skill: Path | None) -> tuple[dict | None, list[str]]:
    """What the destination has under that name, and what can be done about it."""
    if skill:
        name = skill.name
        if (ws.root / knowledge.PROPOSED_SKILLS / name).exists():
            raise SharingError(f"A skill named {name} waits for your review there already. Look at that one first.")
        mine = skills.own_dir(ws) / name
        if not mine.exists():
            return None, []
        if _contents(mine) == _contents(skill):
            raise SharingError("The very same skill is there already.")
        return {"title": name, "text": (mine / skills.SKILL_FILE).read_text(encoding="utf-8", errors="replace")}, [REPLACE]
    if knowledge.rejected(ws, title, text):
        raise SharingError("You had that project forget this, so it isn't sent there again. Teach it there yourself if you changed your mind.")
    same = [each for each in experience.own_lessons(ws) if knowledge.normal(each.title) == knowledge.normal(title)]
    if any(each.body.strip() == text.strip() for each in same):
        raise SharingError("The very same lesson is there already.")
    return ({"title": same[0].title, "text": same[0].body}, [BOTH, REPLACE]) if same else (None, [])


def _in_the_hive(ws: Workspace, item: knowledge.Item) -> tuple[dict | None, list[str]]:
    """What the hive has in the place this would take. `digest` stands for all of it, so the code does too."""
    if item.kind == "skill":
        source = ws.root / item.source
        there = skills.hive_dir(ws) / skills.slugify(item.title)  # the name _copy_skill gives it
        if not there.exists():
            return None, []
        contents = _contents(there)
        if contents == _contents(source):
            raise SharingError("The very same skill is in the hive already.")
        return {"title": there.name, "text": (there / skills.SKILL_FILE).read_text(encoding="utf-8", errors="replace"),
                "digest": knowledge._digest(repr(contents))}, [REPLACE]
    lesson = experience.get(ws, item.id.split(":", 1)[1])
    path = experience.hive_lessons_dir(ws) / f"{lesson.id}.md"
    if not path.is_file():
        return None, []
    text = path.read_text(encoding="utf-8", errors="replace")
    if text == lesson.to_markdown():
        raise SharingError("The very same lesson is in the hive already.")
    old = experience._parse(path, HIVE)
    return {"title": old.title if old else path.name, "text": old.body.strip() if old else text, "digest": knowledge._digest(text)}, [REPLACE]


def preview(ws: Workspace, to: str, item_id: str, *, title: str | None = None, text: str | None = None, conflict: str = "") -> dict:
    """Everything you need to decide, and a code that stands for exactly this. It changes nothing in the destination."""
    me = _me(ws)
    there = None if to == HIVE else _other(me, to)
    knowledge.settle(ws)
    item = _chosen(ws, item_id)
    files: list[str] = []
    if item.kind == "skill" or to == HIVE:
        if title is not None and title != item.title or text is not None and text.strip() != item.text.strip():
            raise SharingError("Change it in its own project first: this goes as it is.")
        if experience.has_secret(f"{item.title}\n{item.text}"):
            raise SharingError(f"“{item.title}” looks like it contains a secret (a key, token or password). Correct it first.")
        title, text, removed = item.title, item.text, []
        if item.kind == "skill":
            folder = ws.root / item.source
            files = [path.relative_to(folder).as_posix() for path in _skill_files(folder)]
    else:
        title, from_title = redacted(" ".join((title if title is not None else item.title).split())[:120], ws)
        text, from_text = redacted((text if text is not None else item.text).strip(), ws)
        removed = list(dict.fromkeys(from_title + from_text))
        if not title or not text:
            raise SharingError("A lesson needs a title and a few words of what was learned.")
        if len(text) > MAX_TEXT:
            raise SharingError(f"Keep it under {MAX_TEXT} characters.")
    # a program may need such words, so a skill isn't changed behind your back: you are told
    tags = experience.get(ws, item.id.split(":", 1)[1]).tags if item.kind == "lesson" else []
    names = _mentions(f"{title}\n{text}\n{' '.join(tags)}", ws) + (redacted(text, ws)[1] if item.kind == "skill" or to == HIVE else [])
    found, choices = _in_the_hive(ws, item) if there is None else _there(there, title, text, ws.root / item.source if item.kind == "skill" else None)
    if conflict and conflict not in choices:
        raise SharingError(f"Choose one of: {', '.join(choices)}." if choices else "Nothing has that name there, so there is nothing to choose.")
    before = sum((each["from"], each["to"], each["item"]) == (me, to, item.id) for each in _receipts().values())
    after = ("Every project of this computer can use it at once, in your own conversations."
             + (" It takes the place of the one there now." if conflict == REPLACE else "") if to == HIVE else
             "It waits there for your review, and only you can see it until then."
             + (" When you trust it, it takes the place of the one there." if conflict == REPLACE else ""))
    return {"item": item.id, "kind": item.kind, "title": title, "text": text, "tags": tags, "files": files, "editable": item.kind == "lesson" and to != HIVE,
            "from": {"id": me, "title": ws.project_root.name}, "to": {"id": to, "title": "the hive" if to == HIVE else _title(there)},
            "removed": removed, "mentions": names, "conflict": found, "choices": choices, "chosen": conflict, "link": link(me, to), "after": after,
            "code": knowledge._digest(me, to, item.id, item.version, title, text, repr(tags), conflict, repr(found), str(before))[:10]}


def send(ws: Workspace, to: str, item_id: str, code: str, *, title: str | None = None, text: str | None = None, conflict: str = "") -> dict:
    """Do exactly what the preview showed. Returns the receipt."""
    me = _me(ws)
    if link(me, to) == "closed":
        raise SharingError(CLOSED.format(a=ws.project_root.name, b="the hive" if to == HIVE else _title(_at(to))))
    there = None if to == HIVE else _other(me, to)
    knowledge.refuse_while_busy(there or ws)
    shown = preview(ws, to, item_id, title=title, text=text, conflict=conflict)
    if shown["choices"] and not conflict:
        raise SharingError(f"Something with that name is there. Choose {' or '.join(shown['choices'])}, then look again.")
    if not code or code != shown["code"]:
        raise SharingError("This isn't what you looked at: something changed since, or the code is wrong. Nothing was sent. Look at it again.")
    item = _chosen(ws, item_id)
    receipt = {"id": knowledge._digest(me, to, item.id, code)[:12], "from": me, "to": to, "kind": item.kind, "item": item.id,
               "version": knowledge._digest(shown["title"], shown["text"])[:16], "at": time.time(), "state": SENDING, "arrived": "", "summary": ""}
    if _claim(receipt, shown["from"]["title"], shown["to"]["title"]):
        raise SharingError("This was sent already.")
    try:
        if to == HIVE:
            _to_the_hive(ws, item, conflict == REPLACE)
            arrived = item.id
        elif item.kind == "skill":
            arrived = _skill(ws, there, item, receipt)
        else:
            arrived = _lesson(there, item, ws, shown, receipt)
    except BaseException:
        _settle(receipt, state=FAILED)
        raise
    return _settle(receipt, state=DONE, arrived=arrived)


def _to_the_hive(ws: Workspace, item: knowledge.Item, replace: bool) -> None:
    """The very thing that was shown: a skill by its folder, since two can have the same name."""
    name = item.id.split(":", 1)[1]
    if item.kind == "skill":
        if knowledge.find(ws, item.id).version != item.version:
            raise SharingError("The skill changed since you looked, so it wasn't sent. Look at it again.")
        folder, root = ws.root / item.source, skills.hive_dir(ws)
        _skill_files(folder)
        root.mkdir(parents=True, exist_ok=True)
        skills._copy_skill(folder, root, overwrite=replace)
        return
    skipped = experience.share(ws, [name], receipt=False)[1]
    if skipped:
        raise SharingError(f"It wasn't shared: {skipped[0]}")


def _lesson(there: Workspace, item: knowledge.Item, ws: Workspace, shown: dict, receipt: dict) -> str:
    lesson, title = experience.get(ws, item.id.split(":", 1)[1]), shown["title"]
    if shown["chosen"] == BOTH:
        taken, number = {knowledge.normal(each.title) for each in experience.own_lessons(there)}, 2
        while knowledge.normal(f"{title} ({number})") in taken:
            number += 1
        title = f"{title} ({number})"
    day = time.strftime("%Y-%m-%d")
    new = experience._store(there, experience.Lesson(experience._make_id(title, day), title, shown["text"], lesson.kind, shown["tags"],
                                                     FROM_ELSEWHERE, day, private=True, pending=True))
    knowledge.note_origin(there, f"lesson:{new.id}", "import", f"transfer {receipt['id']}", "owner")
    return f"lesson:{new.id}"


def _skill(ws: Workspace, there: Workspace, item: knowledge.Item, receipt: dict) -> str:
    from . import privacy

    name, root = item.id.split(":", 1)[1], there.root / knowledge.PROPOSED_SKILLS
    privacy.keep_here(there, root / name / skills.SKILL_FILE)
    root.mkdir(parents=True, exist_ok=True)
    target = root / name
    try:
        shutil.copytree(ws.root / item.source, target, symlinks=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", ".git"))
        _skill_files(target)
        copied = knowledge.find(there, f"proposed-skill:{name}")
        if (copied.text, copied.pin) != (item.text, item.pin):
            raise SharingError("The skill changed while it was being copied, so it wasn't sent. Look at it again.")
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)  # it wasn't there before: the preview made sure
        raise
    knowledge.note_origin(there, copied.id, "import", f"transfer {receipt['id']}", "owner")
    return copied.id


# ----------------------------------------------------------------------------- work for another project
def _plan(goal: str, order: WorkOrder) -> dict:
    from . import execution, missions

    checks = [command.strip() for command in order.checks if command.strip()]
    plan = {
        "objective": goal, "criteria": ["You read the result and accept it."], "budget": dict(LIMITS),
        "actions": ["read"] + ([] if order.review else ["change"]) + (["check"] if checks else []),
        "tasks": [{"id": "work", "goal": goal, "program": order.program, "checks": checks,
                   "strategy": execution.REVIEW if order.review else execution.WORKTREE}]}
    missions.validated(plan)
    return plan


def preview_work(ws: Workspace, to: str, order: WorkOrder) -> dict:
    me = _me(ws)
    there = _other(me, to)
    goal, removed = redacted(order.goal.strip(), ws)
    if any(redacted(command, ws)[1] for command in order.checks):
        raise SharingError("A check names this project, you or a secret, so it can't be run in another project.")
    plan = _plan(goal, order)
    return {"goal": goal, "removed": removed, "mentions": _mentions(goal, ws), "from": {"id": me, "title": ws.project_root.name},
            "to": {"id": to, "title": _title(there)}, "link": link(me, to), "limits": plan["budget"], "checks": plan["tasks"][0]["checks"],
            "after": f"It becomes a mission in {_title(there)}, with that project's permissions. Nothing runs until you approve it there.",
            "code": knowledge._digest(me, to, repr(plan))[:10]}


def assign(ws: Workspace, to: str, order: WorkOrder, code: str, delivery: str, origin: str = "cli") -> dict:
    """Make a draft mission in the other project. `delivery` is the same for a click that comes twice."""
    from .missions import Missions
    from .work_service import WorkRequest, valid_delivery

    me = _me(ws)
    there = _other(me, to)
    if link(me, to) == "closed":
        raise SharingError(CLOSED.format(a=ws.project_root.name, b=_title(there)))
    if not valid_delivery(delivery):
        raise SharingError("Reload the page to send a new delivery ID.")
    shown = preview_work(ws, to, order)
    if not code or code != shown["code"]:
        raise SharingError("This isn't what you looked at, so nothing was sent. Look at it again.")
    receipt = {"id": knowledge._digest(me, to, delivery)[:12], "from": me, "to": to, "kind": "work", "item": "", "version": code, "at": time.time(),
               "state": SENDING, "arrived": "", "summary": ""}
    before = _claim(receipt, ws.project_root.name, _title(there))
    if before and before["state"] == DONE:
        return before
    try:  # the mission store knows the delivery too, so a second try after a crash finds the first one's mission
        mission = Missions(there).define(WorkRequest("plan", there.root, origin, "", True, delivery=receipt["id"], project_id=to), _plan(shown["goal"], order))
    except BaseException:
        _settle(receipt, state=FAILED)
        raise
    return _settle(receipt, state=DONE, item=mission, arrived=mission)


def _mission_state(ws: Workspace, mission: str) -> str:
    """Read without changing anything there."""
    try:
        with closing(sqlite3.connect(f"{(ws.root / 'tasks' / 'tasks.sqlite3').resolve().as_uri()}?mode=ro", uri=True, timeout=0.5)) as db:
            row = db.execute("SELECT state FROM missions WHERE id = ?", (mission,)).fetchone()
        return row[0] if row else "gone"
    except sqlite3.Error:
        return "unknown"


def _report(ws: Workspace, mission: str) -> str:
    """What the worker reported, once the mission is done."""
    from . import mission_view
    from .work_service import WorkRequest

    if _mission_state(ws, mission) != "completed":
        return ""
    found = mission_view.overview(ws, WorkRequest("status", ws.root, "cli", "", True), mission)
    return "\n\n".join(item["report"].strip() for item in found["items"] if item["report"].strip())


def _assigned(ws: Workspace, receipt_id: str) -> tuple[dict, Workspace]:
    me, found = _me(ws), _receipts().get(receipt_id)
    if not found or found["kind"] != "work" or found["from"] != me or found["state"] != DONE:
        raise SharingError("There is no such work from this project.")
    there = _other(me, found["to"])
    if link(me, found["to"]) == "closed":
        raise SharingError(CLOSED.format(a=ws.project_root.name, b=_title(there)))
    return found, there


def preview_result(ws: Workspace, receipt_id: str) -> dict:
    """The summary that would come back, without what names the other project's place."""
    found, there = _assigned(ws, receipt_id)
    report = _report(there, found["item"])
    if not report:
        raise SharingError(f"That work isn't done yet. Open {_title(there)} to see where it stands.")
    text, removed = redacted(report[:MAX_TEXT], there)
    return {"text": text, "removed": removed, "mentions": _mentions(text, there), "from": {"id": found["to"], "title": _title(there)},
            "code": knowledge._digest(receipt_id, text)[:10]}


def bring_back(ws: Workspace, receipt_id: str, code: str) -> dict:
    """Keep that summary with the receipt, where this project's page shows it. Files and changes stay in the other project."""
    shown = preview_result(ws, receipt_id)
    if not code or code != shown["code"]:
        raise SharingError("This isn't the summary you looked at, so nothing came back. Look at it again.")
    return _settle({"id": receipt_id}, summary=shown["text"])


# ----------------------------------------------------------------------------- the whole picture
def view(ws: Workspace) -> dict:
    """What can go, where to, and what went and came. For you only, on this computer."""
    me, items = _me(ws), []
    for item in knowledge.catalog(ws, "expertise"):
        if item.visibility == knowledge.PROJECT and item.id.split(":", 1)[0] in ("lesson", "skill"):
            items.append({"id": item.id, "kind": item.kind, "title": item.title})
    others = {project: _at(project) for project in registry.entries() if project != me}
    book = homestore.projects_book()
    links = [{"way": way, "id": other, "title": "the hive" if other == HIVE else _title(others.get(other)), "open": bool(found.get("open"))}
             for key, found in (book.get("links") or {}).items() for source, _, to in [key.partition(">")]
             for way, mine, other in (("to", source, to), ("from", to, source)) if mine == me]
    rows = []
    for each in sorted((book.get("receipts") or {}).values(), key=lambda found: -found["at"]):
        if me not in (each["from"], each["to"]):
            continue
        sent = each["from"] == me
        other = each["to"] if sent else each["from"]
        there = others.get(other)
        holder = ws if not sent else there
        rows.append({**{name: each[name] for name in ("id", "kind", "at", "state", "item")}, "way": "sent" if sent else "received", "other": other,
                     "other_title": "the hive" if other == HIVE else _title(there), "title": _what(ws, each["item"] if sent else each["arrived"]),
                     "summary": each["summary"] if sent else "",
                     "there": other == HIVE and sent or holder is not None and _still(holder, each)})
        if each["kind"] == "work" and each["state"] == DONE:
            rows[-1]["state"] = _mission_state(holder, each["arrived"]) if holder else "unknown"
    return {"me": me, "items": items, "projects": [{"id": project, "title": _title(there), "folder": str(there.project_root), "link": link(me, project)}
                                                   for project, there in others.items() if there], "hive": link(me, HIVE), "links": links, "receipts": rows}


def _what(ws: Workspace, item: str) -> str:
    try:
        return knowledge.find(ws, item).title if ":" in item else ""
    except knowledge.KnowledgeError:
        return ""


def _still(ws: Workspace, receipt: dict) -> bool:
    """Is it still there? A lesson that was reviewed can have another ID, so its text counts too."""
    if receipt["kind"] == "work":
        return _mission_state(ws, receipt["arrived"]) not in ("gone", "unknown")
    if receipt["kind"] == "skill":
        name = receipt["arrived"].split(":", 1)[-1]
        return any((folder / name).is_dir() for folder in (skills.own_dir(ws), ws.root / knowledge.PROPOSED_SKILLS))
    return any(f"lesson:{each.id}" == receipt["arrived"] or knowledge._digest(each.title, each.body)[:16] == receipt["version"]
               for each in experience.own_lessons(ws))
