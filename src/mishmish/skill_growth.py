"""Growing skills out of lessons that proved themselves, and going back when one turns out wrong.

- **A draft** is offered once a lesson worked in enough separate pieces of work (evidence.py). It shows the whole text, what it would
  replace, who could use it and what it may do. Nothing exists before you say yes to exactly that text, and then only you use it:
  letting others read it, or sharing it, is a step of its own (knowledge.py, sharing.py).
- **Versions**: each text of a skill that you approved is kept, and so is what a change replaces. They stay on this computer.
- **Your decisions** (your yes and no, what is off, which versions you approved) are in the ledger of your approvals, which is put
  back after each turn. The kept copies are only used when they are still what the ledger says.
- **Off**: a skill that is turned off is not named in any prompt and can't be opened, and no other skill of that name steps in.
"""

from __future__ import annotations

import datetime as dt
import difflib
import re
import shutil
import time
from pathlib import Path

from . import evidence, experience, knowledge, policy, privacy, skills, tasks
from .skills import SkillError
from .safety import printable
from .workspace import Workspace

NEEDED = 3  # separate pieces of work a lesson must have helped
MAX_DRAFTS = 5
KEPT = 20  # versions of one skill
VERSIONS = knowledge.SKILL_VERSIONS


def _only_you() -> None:
    if policy.from_a_turn():
        raise SkillError("Only you decide on skills, never a brain or anything it starts.")


def _own(ws: Workspace, name: str) -> skills.Skill | None:
    return next((s for s in skills.everything(ws) if s.source == "own" and s.path.name == name), None)


# ----------------------------------------------------------------------------- your decisions
def _said(ws: Workspace) -> dict[str, dict]:
    found = knowledge.Ledger(ws).skills
    return {key: found[key] if isinstance(found.get(key), dict) else {} for key in ("off", "declined", "grown", "versions")}


def _save(ws: Workspace, said: dict[str, dict]) -> None:
    book = knowledge.Ledger(ws)
    knowledge._save_ledger(ws, book.readers, book.trusted, {key: value for key, value in said.items() if value})


def forget(ws: Workspace, name: str, item_id: str) -> str:
    """You had the skill forgotten: its earlier versions go too. Those of another skill of yours with that name stay, and it says so."""
    book, said = knowledge.Ledger(ws), _said(ws)
    there = [skill for skill in skills.everything(ws) if skill.path.name == name]
    others = any(s.source == "own" and book.judged(knowledge.skill_item(ws, s)).trust == knowledge.REVIEWED for s in there)
    notes = said["versions"].pop(name, {})
    left = {}
    for version, note in notes.items() if others else ():
        items = [i for i in note.get("items", []) if i != item_id]
        if items or not note.get("items"):  # whose it is wasn't always written down
            left[version] = {**note, "items": items}
    if left:
        said["versions"][name] = left
    if name in off_for_nothing(ws):  # what you turned off stays off for whatever else has that name
        said["off"].pop(name, None)
    _save(ws, said)
    _remove_copies(ws, name, set(left))
    return f" {len(left)} earlier version(s) stay: they belong to your other skill called {name}." if left else ""


def texts_left(ws: Workspace, name: str) -> set[str]:
    """The versions that still belong to a skill of that name, after one of them was forgotten."""
    return {*_said(ws)["versions"].get(name, {}), *(evidence.version(ws, s) for s in skills.everything(ws) if s.path.name == name)}


def _remove_copies(ws: Workspace, name: str, left: set[str]) -> None:
    """Only kept copies, and only here: a folder that became a link leads to files that aren't ours to delete."""
    folder = ws.root / VERSIONS / name
    if folder.resolve() != ws.root.resolve() / VERSIONS / name:
        if folder.is_symlink():
            folder.unlink()
        return
    for path in list(folder.iterdir()) if folder.is_dir() else ():
        if path.name in left or not re.fullmatch(r"[0-9a-f]{16}|putting-back", path.name):
            continue
        path.unlink() if path.is_symlink() else shutil.rmtree(path, ignore_errors=True)
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()


# ----------------------------------------------------------------------------- drafts


def _content(ws: Workspace, name: str, lesson, checks: list[str]) -> str:
    """Only words you reviewed: the lesson's own, and the commands you gave as checks."""
    check = "\n".join(f"- `{command}` passes" for command in checks) or "Say how you made sure that it worked."
    title = " ".join(lesson.title.split())
    return (f"---\nname: {name}\ndescription: {title}\n---\n\n# {title}\n\n## When to use\nWork like this: {title}\n\n"
            f"## Steps\n{lesson.body.strip()}\n\n## Check\n{check}\n")


def drafts(ws: Workspace) -> list[dict]:
    """Lessons that are ready to become a skill, each with everything you need to decide."""
    book, answers, found = evidence.Book(ws), _said(ws), []
    if not book.uses:
        return []
    taken = {s.path.name: s for s in reversed(skills.everything(ws))}
    for lesson in experience.own_lessons(ws):
        standing = evidence.standing(ws, lesson, book)
        if experience.unreviewed(lesson) or standing["state"] != evidence.WORKED or standing["verified"] < NEEDED:
            continue
        if standing["version"] in (answers["declined"].get(lesson.id), (answers["grown"].get(lesson.id) or {}).get("version")):
            continue
        draft = _draft(ws, lesson, standing, taken, (answers["grown"].get(lesson.id) or {}).get("name"))
        if printable(draft["text"]) == draft["text"]:  # with hidden characters you couldn't see all of what you approve
            found.append(draft)
    return sorted(found, key=lambda d: (-len(d["examples"]), d["lesson"]))[:MAX_DRAFTS]


def _draft(ws: Workspace, lesson, standing: dict, taken: dict, before: str | None) -> dict:
    name = before or skills.slugify(re.sub(r"[^a-z0-9]+", "-", lesson.title.lower()).strip("-")[:40].strip("-") or f"lesson-{lesson.id[-4:]}")
    base, number = name, 2
    ledger = knowledge.Ledger(ws)
    # One of the hive or of mishmish keeps its name. So does one of yours that you haven't read as it is now: a yes to the draft
    # would be a yes to the other files in its folder too.
    while name in taken and (taken[name].source != "own"
                             or ledger.judged(knowledge.skill_item(ws, taken[name])).trust != knowledge.REVIEWED):
        name, number = f"{base}-{number}", number + 1
    there = _own(ws, name)
    examples, checks = [], []
    with tasks.Tasks(ws)._db() as db:
        for at, task in standing["works"]:
            row = db.execute("SELECT goal, requirements FROM tasks WHERE id = ?", (task,)).fetchone() if task else None
            examples.append({"at": at, "task": task, "goal": tasks.printable(row["goal"])[:200] if row else "you said that it worked"})
            for command in tasks.Tasks.requirements(row) if row else ():
                if command not in checks:
                    checks.append(command)
    text = _content(ws, name, lesson, checks[:3])
    old = there.read() if there else ""
    diff = "\n".join(difflib.unified_diff(old.splitlines(), text.splitlines(), f"{name} now" if there else "nothing", f"{name} proposed", lineterm=""))
    more = there.files() if there else []
    commands = [c for c in dict.fromkeys(re.findall(r"`([^`\n]+)`", text))][:10]
    return {"lesson": lesson.id, "title": lesson.title, "name": name, "text": text, "diff": diff, "replaces": there.path.name if there else "",
            "examples": examples,
            "scope": "Only you, in this project. Letting others read it, or sharing it, is a separate yes."
                     + (f" Its other files, which you approved before, stay as they are: {', '.join(more)}." if more else ""),
            "permissions": "It gives no permission: whatever it says to do is still asked and refused as before."
                           + (f" It names: {', '.join(commands)}." if commands else " It names no commands."),
            "code": knowledge._digest(lesson.id, standing["version"], text, knowledge.skill_item(ws, there).version if there else "", str(there.path if there else ""))[:10]}


def accept(ws: Workspace, lesson_id: str, code: str) -> str:
    """Yes to exactly the text with this code."""
    _only_you()
    with knowledge._lock:
        knowledge.refuse_while_busy(ws)
        draft = next((d for d in drafts(ws) if d["lesson"] == lesson_id), None)
        if draft is None or not code or code != draft["code"]:
            raise SkillError("This isn't the text you read: something changed since, or the code is wrong. Nothing was saved. Look at it again.")
        there, free = _own(ws, draft["name"]), off_for_nothing(ws)
        if there:
            keep(ws, there, "replaced by a draft from a lesson")
            there.file.write_text(draft["text"], encoding="utf-8")
            folder = there.path
        else:
            folder = ws.root / knowledge.PROPOSED_SKILLS / draft["name"]
            privacy.keep_here(ws, folder / skills.SKILL_FILE)
            folder.mkdir(parents=True)
            (folder / skills.SKILL_FILE).write_text(draft["text"], encoding="utf-8")
        _approved(ws, folder)
        said = _said(ws)
        said["grown"][lesson_id] = {"version": evidence.version(ws, experience.get(ws, lesson_id)), "name": draft["name"]}
        if there or draft["name"] in free:
            said["off"].pop(draft["name"], None)
        _save(ws, said)
    return draft["name"]


def decline(ws: Workspace, lesson_id: str) -> None:
    """No. It isn't asked again unless the lesson's text changes and proves itself anew."""
    _only_you()
    with knowledge._lock:
        said = _said(ws)
        said["declined"][lesson_id] = evidence.version(ws, experience.get(ws, lesson_id))
        _save(ws, said)


def _approved(ws: Workspace, folder: Path, readers: bool = False) -> None:
    skill = skills._load_dir(folder.parent, "own", folder.name)[0]
    if folder.parent == skills.own_dir(ws):
        knowledge.owner_wrote(ws, f"skills/{folder.name}")
    knowledge.approve(ws, knowledge.skill_item(ws, skill), readers=readers)


# ----------------------------------------------------------------------------- versions
def keep(ws: Workspace, skill: skills.Skill, why: str, reviewed: bool | None = None, readers: bool = False, needed: str = "") -> None:
    """Keep the skill as it is now. `reviewed`: did you approve this very text? None: look it up. `needed`: a version that must not
    make room for it, because it is about to be put back."""
    item = knowledge.skill_item(ws, skill)
    if reviewed is None:
        judged = knowledge.Ledger(ws).judged(item)
        reviewed, readers = judged.trust == knowledge.REVIEWED, judged.visibility == knowledge.PROJECT
    folder, said = ws.root / VERSIONS / skill.path.name / item.version[:16], _said(ws)
    notes = said["versions"].setdefault(skill.path.name, {})
    note = notes.get(item.version[:16])
    if not note or not folder.is_dir():
        privacy.keep_here(ws, folder / skills.SKILL_FILE)
        shutil.rmtree(folder, ignore_errors=True)  # one that was cut off while it was being copied
        shutil.copytree(skill.path, folder, symlinks=True, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
        note = {"at": time.time(), "why": why, "reviewed": bool(note and note.get("reviewed"))}
    notes[item.version[:16]] = {**note, "whole": item.version, "reviewed": note["reviewed"] or reviewed, "readers": readers,
                               "items": sorted({*note.get("items", []), item.id})}
    oldest = sorted((version for version in notes if version != needed), key=lambda version: notes[version]["at"])
    for old in oldest[:max(0, len(notes) - KEPT)]:
        del notes[old]
        shutil.rmtree(ws.root / VERSIONS / skill.path.name / old, ignore_errors=True)
    _save(ws, said)


def versions(ws: Workspace, name: str) -> list[dict]:
    """Newest first, and which one is in use."""
    skill = _own(ws, skills.slugify(name))
    now = knowledge.skill_item(ws, skill).version[:16] if skill else ""
    found = [{"version": version, "at": note["at"], "why": note.get("why", ""), "reviewed": bool(note.get("reviewed")), "current": version == now}
             for version, note in _said(ws)["versions"].get(skills.slugify(name), {}).items()
             if (ws.root / VERSIONS / skills.slugify(name) / version).is_dir()]
    if skill and now not in {row["version"] for row in found}:
        found.append({"version": now, "at": skill.file.stat().st_mtime, "why": "as it is now", "current": True,
                      "reviewed": knowledge.Ledger(ws).judged(knowledge.skill_item(ws, skill)).trust == knowledge.REVIEWED})
    if not found:
        raise SkillError(f"No skill of your own named '{name}'.")
    return sorted(found, key=lambda row: (row["current"], row["at"]), reverse=True)


def text(ws: Workspace, name: str, version: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{16}", version):
        raise SkillError("Use a version from: mishmish skills versions NAME")
    skill = _own(ws, skills.slugify(name))
    if skill and knowledge.skill_item(ws, skill).version[:16] == version:
        return skill.read()
    path = ws.root / VERSIONS / skills.slugify(name) / version / skills.SKILL_FILE
    if not path.is_file():
        raise SkillError(f"There is no version {version} of {name}.")
    return path.read_text(encoding="utf-8", errors="replace")


def restore(ws: Workspace, name: str, version: str) -> str:
    """Put back a version you reviewed. The one in use is kept, and the skill is on again."""
    _only_you()
    name = skills.slugify(name)
    with knowledge._lock:
        knowledge.refuse_while_busy(ws)
        row = next((r for r in versions(ws, name) if r["version"] == version), None)
        if row is None:
            raise SkillError(f"There is no version {version} of {name}. See: mishmish skills versions {name}")
        if not row["reviewed"]:
            raise SkillError("You never reviewed that version, so it can't be put back.")
        skill = _own(ws, name)
        if not row["current"]:
            kept = ws.root / VERSIONS / name / version
            judged = knowledge.Ledger(ws).judged(knowledge.skill_item(ws, skill)) if skill else None
            if skill:
                keep(ws, skill, "replaced by an earlier version", needed=version)
            folder = skill.path if skill else ws.root / knowledge.PROPOSED_SKILLS / name
            note = _said(ws)["versions"][name][version]
            part = ws.root / VERSIONS / name / "putting-back"
            shutil.rmtree(part, ignore_errors=True)
            if any(path.is_symlink() for path in (kept, *kept.rglob("*"))):
                raise SkillError("That copy isn't what you reviewed any more, so nothing was put back.")
            for path in knowledge._skill_files(kept):  # exactly what its version stands for, and nothing beside it
                target = part / name / path.relative_to(kept)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
            fresh = skills._load_dir(part, "own", name)
            if not fresh or knowledge.skill_item(ws, fresh[0]).version != note["whole"]:
                shutil.rmtree(part, ignore_errors=True)
                raise SkillError("That copy isn't what you reviewed any more, so nothing was put back.")
            if folder.exists():
                shutil.rmtree(folder)
            folder.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(part / name), str(folder))
            shutil.rmtree(part, ignore_errors=True)
            # Others read it only if they could read both that text then and the one it replaces.
            readers = bool(judged and judged.visibility == knowledge.PROJECT and note["readers"])
            _approved(ws, folder, readers)
        _set_off(ws, name, None)
    return f"{name} is back to the version of {dt.datetime.fromtimestamp(row['at']):%Y-%m-%d %H:%M}, and in use."


# ----------------------------------------------------------------------------- on and off
class _Everything(set):
    def __contains__(self, name: object) -> bool:
        return True


def turned_off(ws: Workspace) -> set[str]:
    """When your decisions can't be read, nobody knows what you turned off, so nothing is used."""
    return set(_said(ws)["off"]) if knowledge.Ledger(ws).readable else _Everything()


def _set_off(ws: Workspace, name: str, why: str | None) -> None:
    said = _said(ws)
    if why is None and name not in said["off"] and knowledge.Ledger(ws).readable:
        return
    if why is None:
        said["off"].pop(name, None)
    else:
        before = said["off"].get(name) or {}
        said["off"][name] = {"at": time.time(), "why": why, "hive": _hive_there(ws) or bool(before) and before.get("hive", True)}
    _save(ws, said)


def _hive_there(ws: Workspace) -> bool:
    """Has it skills? One that is gone or empty may also be a disk or a share that isn't connected."""
    folder = skills.hive_dir(ws)
    try:
        return folder.is_dir() and any(folder.iterdir())
    except OSError:
        return True  # there, but closed: `off_for_nothing` finds that out by itself


def off_for_nothing(ws: Workspace) -> set[str]:
    """Names you turned off that no skill has now. A place that can't be looked at may have it, so the name isn't free. That goes for
    a hive that was there when you turned the name off and isn't now. Without a hive then, there is nothing to wait for."""
    if not knowledge.Ledger(ws).readable:
        return set()
    roots = (ws.root / knowledge.PROPOSED_SKILLS, skills.own_dir(ws), skills.hive_dir(ws), skills.builtin_dir())
    try:
        there = {path.name for root in roots if root.is_dir() for path in root.iterdir()}
        hive = _hive_there(ws)
    except OSError:
        return set()
    return {name for name, note in _said(ws)["off"].items() if name not in there and (hive or not note.get("hive", True))}


def starts_on(ws: Workspace, names: list[str], free: set[str]) -> None:
    """You just added these. One whose name was free before (`off_for_nothing`) is a new skill, so what you said about an earlier one of
    that name doesn't hold for it. Every other name stays off, and so does all of it when a brain is behind this."""
    if policy.from_a_turn():
        return
    with knowledge._lock:
        for name in free.intersection(names):
            _set_off(ws, name, None)


def still_off(ws: Workspace, names: list[str]) -> list[str]:
    """Which of these you turned off, in words, for when you just added them."""
    off = turned_off(ws)
    return [f"{name} is turned off, so it isn't used. Turn it on: mishmish skills on {name}" for name in names if name in off]


def turn(ws: Workspace, name: str, on: bool, why: str = "") -> str:
    _only_you()
    skill = next((s for s in skills.everything(ws) if name in (s.path.name, s.name)), None)
    if skill is None and not (on and name in turned_off(ws)):
        raise SkillError(f"No skill named '{name}'.")
    name = skill.path.name if skill else name
    with knowledge._lock:
        _set_off(ws, name, None if on else why)
    return f"{name} is on: it is used when a task matches." if on else f"{name} is off: no prompt names it and it can't be opened. Nothing was removed."


# ----------------------------------------------------------------------------- in words
def describe(draft: dict) -> str:
    """Exactly what a yes would save, for the chat and the command line."""
    lines = [f"This lesson worked in {len(draft['examples'])} separate pieces of work:",
             *(f"- {time.strftime('%Y-%m-%d', time.localtime(e['at']))}: {e['goal']}" + (f" (task {e['task']})" if e["task"] else "") for e in draft["examples"][:5]),
             "", f"It would replace your skill {draft['replaces']}, which is kept:" if draft["replaces"] else f"As a new skill called {draft['name']}:",
             draft["diff"], "", f"Who: {draft['scope']}", f"What it may do: {draft['permissions']}"]
    return printable("\n".join(lines))
