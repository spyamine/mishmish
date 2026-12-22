"""Growing skills out of lessons that proved themselves, and going back when one turns out wrong.

- **A draft** is offered once a lesson worked in enough separate pieces of work (evidence.py). It shows the whole text, what it would
  replace, who could use it and what it may do. Nothing exists before you say yes to exactly that text, and then only you use it:
  letting others read it, or sharing it, is a step of its own (knowledge.py, sharing.py).
- **Versions**: each text of a skill that you approved is kept, and so is what a change replaces. They stay on this computer.
- **Off**: a skill that is turned off is not named in any prompt and can't be opened, and no other skill of that name steps in.
"""

from __future__ import annotations

import datetime as dt
import difflib
import json
import re
import shutil
import time
from pathlib import Path

from . import evidence, experience, knowledge, policy, privacy, skills, tasks
from .skills import SkillError
from .workspace import PRIVATE_DIR, Workspace

NEEDED = 3  # separate pieces of work a lesson must have helped
MAX_DRAFTS = 5
KEPT = 20  # versions of one skill
VERSIONS = f"{PRIVATE_DIR}/skill-versions"
OFF = f"{PRIVATE_DIR}/skills-off.json"
ANSWERS = f"{PRIVATE_DIR}/skill-drafts.json"


def _only_you() -> None:
    if policy.from_a_turn():
        raise SkillError("Only you decide on skills, never a brain or anything it starts.")


def _own(ws: Workspace, name: str) -> skills.Skill | None:
    return next((s for s in skills.everything(ws) if s.source == "own" and s.path.name == name), None)


# ----------------------------------------------------------------------------- drafts
def _answers(ws: Workspace) -> dict:
    data = knowledge._read(ws, ANSWERS)
    return {key: data[key] if isinstance(data.get(key), dict) else {} for key in ("declined", "grown")}


def _content(ws: Workspace, name: str, lesson, checks: list[str]) -> str:
    """Only words you reviewed: the lesson's own, and the commands you gave as checks."""
    check = "\n".join(f"- `{command}` passes" for command in checks) or "Say how you made sure that it worked."
    title = " ".join(lesson.title.split())
    return (f"---\nname: {name}\ndescription: {title}\n---\n\n# {title}\n\n## When to use\nWork like this: {title}\n\n"
            f"## Steps\n{lesson.body.strip()}\n\n## Check\n{check}\n")


def drafts(ws: Workspace) -> list[dict]:
    """Lessons that are ready to become a skill, each with everything you need to decide."""
    book, answers, found = evidence.Book(ws), _answers(ws), []
    if not book.uses:
        return []
    taken = {s.path.name: s for s in reversed(skills.everything(ws))}
    for lesson in experience.own_lessons(ws):
        standing = evidence.standing(ws, lesson, book)
        if experience.unreviewed(lesson) or standing["state"] != evidence.WORKED or standing["verified"] < NEEDED:
            continue
        if standing["version"] in (answers["declined"].get(lesson.id), (answers["grown"].get(lesson.id) or {}).get("version")):
            continue
        found.append(_draft(ws, lesson, standing, taken, (answers["grown"].get(lesson.id) or {}).get("name")))
    return sorted(found, key=lambda d: (-len(d["examples"]), d["lesson"]))[:MAX_DRAFTS]


def _draft(ws: Workspace, lesson, standing: dict, taken: dict, before: str | None) -> dict:
    name = before or skills.slugify(re.sub(r"[^a-z0-9]+", "-", lesson.title.lower()).strip("-")[:40].strip("-") or f"lesson-{lesson.id[-4:]}")
    base, number = name, 2
    while name in taken and taken[name].source != "own":  # one of the hive or of mishmish keeps its name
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
                     + (f" Its other files stay as they are: {', '.join(more)}." if more else ""),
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
        there = _own(ws, draft["name"])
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
        answers = _answers(ws)
        answers["grown"][lesson_id] = {"version": evidence.version(ws, experience.get(ws, lesson_id)), "name": draft["name"]}
        knowledge._write(ws, ANSWERS, answers)
        _set_off(ws, draft["name"], None)
    return draft["name"]


def decline(ws: Workspace, lesson_id: str) -> None:
    """No. It isn't asked again unless the lesson's text changes and proves itself anew."""
    _only_you()
    with knowledge._lock:
        answers = _answers(ws)
        answers["declined"][lesson_id] = evidence.version(ws, experience.get(ws, lesson_id))
        knowledge._write(ws, ANSWERS, answers)


def _approved(ws: Workspace, folder: Path, readers: bool = False) -> None:
    skill = skills._load_dir(folder.parent, "own", folder.name)[0]
    if folder.parent == skills.own_dir(ws):
        knowledge.owner_wrote(ws, f"skills/{folder.name}")
    knowledge.approve(ws, knowledge.skill_item(ws, skill), readers=readers)


# ----------------------------------------------------------------------------- versions
def keep(ws: Workspace, skill: skills.Skill, why: str, reviewed: bool | None = None, readers: bool = False) -> None:
    """Keep the skill as it is now. `reviewed`: did you approve this very text? None: look it up."""
    item = knowledge.skill_item(ws, skill)
    if reviewed is None:
        judged = knowledge.Ledger(ws).judged(item)
        reviewed, readers = judged.trust == knowledge.REVIEWED, judged.visibility == knowledge.PROJECT
    folder = ws.root / VERSIONS / skill.path.name / item.version[:16]
    note = knowledge._read(ws, f"{VERSIONS}/{skill.path.name}/{item.version[:16]}/version.json")
    if not note:
        privacy.keep_here(ws, folder / "version.json")
        shutil.rmtree(folder, ignore_errors=True)  # one that was cut off while it was being copied
        shutil.copytree(skill.path, folder / "files", symlinks=True, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
        note = {"at": time.time(), "why": why, "reviewed": False, "readers": False}
    note.update(reviewed=note["reviewed"] or reviewed, readers=readers)
    knowledge._write(ws, f"{VERSIONS}/{skill.path.name}/{item.version[:16]}/version.json", note)
    kept = sorted(_notes(ws, skill.path.name), key=lambda row: row[1]["at"])
    for old, _ in kept[:-KEPT]:
        shutil.rmtree(ws.root / VERSIONS / skill.path.name / old, ignore_errors=True)


def _notes(ws: Workspace, name: str) -> list[tuple[str, dict]]:
    folder = ws.root / VERSIONS / name
    rows = [(p.name, knowledge._read(ws, f"{VERSIONS}/{name}/{p.name}/version.json")) for p in folder.iterdir() if p.is_dir()] if folder.is_dir() else []
    return [(version, note) for version, note in rows if note.get("at")]


def versions(ws: Workspace, name: str) -> list[dict]:
    """Newest first, and which one is in use."""
    skill = _own(ws, skills.slugify(name))
    now = knowledge.skill_item(ws, skill).version[:16] if skill else ""
    found = [{"version": version, "at": note["at"], "why": note.get("why", ""), "reviewed": bool(note.get("reviewed")), "current": version == now}
             for version, note in _notes(ws, skills.slugify(name))]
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
    path = ws.root / VERSIONS / skills.slugify(name) / version / "files" / skills.SKILL_FILE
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
                keep(ws, skill, "replaced by an earlier version")
            folder = skill.path if skill else ws.root / knowledge.PROPOSED_SKILLS / name
            part = kept / "putting-back"
            shutil.rmtree(part, ignore_errors=True)
            shutil.copytree(kept / "files", part / name, symlinks=True)
            fresh = skills._load_dir(part, "own", name)
            if not fresh or knowledge.skill_item(ws, fresh[0]).version[:16] != version:
                shutil.rmtree(part, ignore_errors=True)
                raise SkillError("That copy isn't what you reviewed any more, so nothing was put back.")
            if folder.exists():
                shutil.rmtree(folder)
            folder.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(part / name), str(folder))
            shutil.rmtree(part, ignore_errors=True)
            # Others read it only if they could read both that text then and the one it replaces.
            readers = bool(judged and judged.visibility == knowledge.PROJECT
                           and knowledge._read(ws, f"{VERSIONS}/{name}/{version}/version.json").get("readers"))
            _approved(ws, folder, readers)
        _set_off(ws, name, None)
    return f"{name} is back to the version of {dt.datetime.fromtimestamp(row['at']):%Y-%m-%d %H:%M}, and in use."


# ----------------------------------------------------------------------------- on and off
def turned_off(ws: Workspace) -> set[str]:
    return set(knowledge._read(ws, OFF))


def _set_off(ws: Workspace, name: str, why: str | None) -> None:
    found = knowledge._read(ws, OFF)
    if why is None and name not in found:
        return
    if why is None:
        found.pop(name)
    else:
        found[name] = {"at": time.time(), "why": why}
    knowledge._write(ws, OFF, found)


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
    return "\n".join(lines)


def as_json(ws: Workspace) -> dict:
    return json.loads(json.dumps({"drafts": drafts(ws), "off": sorted(turned_off(ws))}))
