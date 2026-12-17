"""What this mishmish knows, where each thing came from, who may read it, and your say over it.

The Markdown files stay the truth: nothing here copies them, and editing, removing or adding one changes the catalog the next
time it is read. Each item has an id, a source, a view (identity, personal, project, expertise) and three answers that are
kept apart:

- **visibility**: who may read it. Only you, or anyone in this project's conversations.
- **trust**: whether you reviewed it. What nobody reviewed is at most a hint.
- **origin**: who wrote it, from which conversation or file, and who could read that then.

Only you can let others read something. Your yes is for one exact text and is kept in private/knowledge.json, which never
comes with a project. So an item without one, or changed since, is yours alone, whatever its file says. A brain that writes in
MEMORY.md, TOOLS.md, a skill or a shared lesson proposes a change: `Guard` puts it in private/proposed/ and leaves the file as it was.

Notes handed from one brain to the next (handoff.py) aren't knowledge. They belong to one conversation and go with it.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field, replace
from importlib import resources
from pathlib import Path
from typing import Callable

from . import gitsetup, privacy
from .workspace import PERSONAL_PATTERNS, PRIVATE_DIR, Workspace

OWNER, PROJECT = "owner", "project"  # who may read it
EACH = "each"  # for a source: every item says it for itself, and nothing said means the owner only
REVIEWED, UNMARKED, UNREVIEWED, QUARANTINED = "reviewed", "no record", "not reviewed", "quarantined"
VIEWS = ("identity", "personal", "project", "expertise")

LEDGER = f"{PRIVATE_DIR}/knowledge.json"  # your approvals. Only `_save_ledger` writes it
ORIGINS = f"{PRIVATE_DIR}/origins.json"  # where things came from: to show you, never to decide anything
FORGOTTEN = f"{PRIVATE_DIR}/forgotten.json"
DISCOVERY = f"{PRIVATE_DIR}/discovery.json"
UNDO = f"{PRIVATE_DIR}/undo"
TURNS = f"{PRIVATE_DIR}/turns"
PROPOSED = f"{PRIVATE_DIR}/proposed"
PROPOSED_SKILLS = f"{PROPOSED}/skills"
PORTABLE_FILES = ("TOOLS.md", "MEMORY.md", "PROJECT.md", "DECISIONS.md")  # facts about the project, which travel with it
IDENTITY_FILES = ("AGENTS.md", "SOUL.md", "IDENTITY.md", "BOOTSTRAP.md")
PREFIX = {"TOOLS.md": "tools", "MEMORY.md": "memory", "PROJECT.md": "project", "DECISIONS.md": "decision", "USER.md": "you"}
KEPT_UNDOS = 20

_lock = threading.RLock()


class KnowledgeError(ValueError):
    pass


# ----------------------------------------------------------------------------- Markdown as a list of items
@dataclass(frozen=True)
class Block:
    """One list item or paragraph, with the headings above it (not the file's own title)."""
    section: str
    text: str
    start: int
    end: int


_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_BULLET = re.compile(r"^(?:[-*+]|\d+[.)])\s+")


def blocks(text: str) -> list[Block]:
    lines, found, path = text.splitlines(), [], {}
    i = 0
    while i < len(lines):
        heading = _HEADING.match(lines[i])
        if heading:
            level = len(heading.group(1))
            path = {k: v for k, v in path.items() if k < level}
            if level > 1:
                path[level] = heading.group(2)
            i += 1
            continue
        if not lines[i].strip():
            i += 1
            continue
        start, bullet, fence = i, bool(_BULLET.match(lines[i])), ""
        while i < len(lines):
            line = lines[i]
            mark = line.strip()[:3]
            if mark in ("```", "~~~"):
                fence = "" if fence == mark else fence or mark
            elif not fence:
                if not line.strip():
                    following = next((l for l in lines[i:] if l.strip()), "")
                    if not (bullet and following[:2] in ("  ", "\t") or bullet and following[:1] == "\t"):
                        break
                elif i > start and (_HEADING.match(line) or _BULLET.match(line)):
                    break
            i += 1
        end = i
        while end > start and not lines[end - 1].strip():
            end -= 1
        found.append(Block(" › ".join(path[k] for k in sorted(path)), "\n".join(lines[start:end]), start, end))
    return found


def _cut(text: str, block: Block, instead: str | None = None) -> str:
    lines = text.splitlines()
    lines[block.start:block.end] = instead.splitlines() if instead else []
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).rstrip("\n") + "\n"


def _insert(text: str, section: str, block: str) -> str:
    """Add a block at the end of its section, making the section when there is none."""
    same = [b for b in blocks(text) if b.section == section]
    if same:
        lines, at = text.splitlines(), same[-1].end
        glue = [] if _BULLET.match(same[-1].text) and _BULLET.match(block) else [""]
        lines[at:at] = [*glue, *block.splitlines()]
        return "\n".join(lines).rstrip("\n") + "\n"
    heads = [f"{'#' * (n + 2)} {name}" for n, name in enumerate(section.split(" › "))] if section else []
    if not section:  # before the first heading, or it would fall under the last one
        lines = text.splitlines()
        at = next((n for n, line in enumerate(lines) if (m := _HEADING.match(line)) and len(m.group(1)) > 1), None)
        if at is not None:
            lines[at:at] = [*block.splitlines(), ""]
            return "\n".join(lines).rstrip("\n") + "\n"
    return "\n\n".join(part for part in (text.rstrip("\n"), *heads, block) if part) + "\n"


def normal(text: str) -> str:
    """For telling whether two texts say the same thing in the same words."""
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())


def render(found: list["Item"]) -> str:
    """Items as Markdown again: only their headings, so no other heading of the file shows."""
    text = ""
    for item in found:
        text = _insert(text, item.section, item.text)
    return text.strip()


def _digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode("utf-8", "replace")).hexdigest()


# ----------------------------------------------------------------------------- one item
@dataclass(frozen=True)
class Item:
    id: str
    view: str
    kind: str  # identity, fact, preference, note, lesson, skill, suggestion
    title: str
    text: str
    source: str  # the file, relative to the workspace, or its full path when it is elsewhere
    visibility: str = OWNER
    trust: str = UNMARKED
    author: str = "unknown"  # you, mishmish, helper, import, unknown
    origin: str = ""  # the conversation or file it came from
    access: str = ""  # who could read that, then
    created: str = ""
    approved: str = ""  # when you let others read this text
    travels: bool = False  # it is in a file that goes with the project
    section: str = ""
    why: str = ""  # why it has this visibility
    scope: str = "this project"
    pin: str = field(default="", repr=False)  # what `version` covers, when that is more than the text

    @property
    def version(self) -> str:
        return _digest(self.pin or self.section, self.title if self.kind in ("lesson", "preference") else "", self.text)

    @property
    def needs_review(self) -> bool:
        return self.trust in (UNREVIEWED, QUARANTINED) or (self.kind in ("lesson", "skill", "fact") and self.travels and self.visibility == OWNER)

    def as_dict(self) -> dict:
        names = ("id", "view", "kind", "title", "text", "source", "visibility", "trust", "author", "origin", "access", "created",
                 "approved", "travels", "section", "why", "scope", "version", "needs_review")
        return {name: getattr(self, name) for name in names}


def strictest(*found: str) -> str:
    """What comes from several sources may be read only by those who may read all of them."""
    return PROJECT if found and all(value == PROJECT for value in found) else OWNER


# ----------------------------------------------------------------------------- private records
def _read(ws: Workspace, name: str) -> dict:
    try:
        data = json.loads((ws.root / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(ws: Workspace, name: str, data: dict) -> None:
    path = ws.root / name
    privacy.keep_here(ws, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(f".{uuid.uuid4().hex[:8]}.tmp")
    temp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temp, path)


class Ledger:
    """Your approvals, read once for a whole operation."""

    def __init__(self, ws: Workspace):
        data = _read(ws, LEDGER)
        self.readers = data.get("readers") if isinstance(data.get("readers"), dict) else {}
        self.trusted = data.get("trusted") if isinstance(data.get("trusted"), dict) else {}
        self.origins = _read(ws, ORIGINS)

    @staticmethod
    def _holds(found: dict, item_id: str, version: str) -> dict | None:
        entry = found.get(item_id)
        return entry if isinstance(entry, dict) and entry.get("version") == version else None

    def judged(self, item: Item) -> Item:
        """The item with what your approvals and its origin say. A changed text has no approval."""
        shared = self._holds(self.readers, item.id, item.version)
        trusted = shared or self._holds(self.trusted, item.id, item.version)
        origin = self.origins.get(item.id) if isinstance(self.origins.get(item.id), dict) else {}
        item = replace(item, author=origin.get("author") or item.author, origin=origin.get("origin") or item.origin,
                       access=origin.get("access") or item.access, created=item.created or origin.get("at") or "")
        if shared:
            return replace(item, visibility=PROJECT, trust=REVIEWED, approved=shared.get("at", ""), why="you let others read this text",
                           author="you" if item.author == "unknown" else item.author)
        why = "it changed since you approved it" if item.id in self.readers else item.why or "you haven't said others may read it"
        return replace(item, visibility=OWNER, trust=REVIEWED if trusted else item.trust, why=why)


def _alive_elsewhere(ws: Workspace) -> bool:
    """Is another process in the middle of a turn here? Its brain could be the one that is asking."""
    from .tasks import _alive

    for path in (ws.root / TURNS).glob("*") if (ws.root / TURNS).is_dir() else ():
        pid = path.name.split("-")[0]
        if pid.isdigit() and int(pid) != os.getpid():
            if _alive(int(pid)):
                return True
            path.unlink(missing_ok=True)
    return False


BUSY = "Your mishmish is working in this project right now, so nothing was changed. Wait for it, or stop it, then do this again."


def refuse_while_busy(ws: Workspace) -> None:
    """For everything only you may do: not while a brain works here, and never from a command that a brain started."""
    from .compat import getenv

    if getenv("TURN") or getenv("HELPER"):
        raise KnowledgeError("Only your human can do that, themselves. Nothing was changed.")
    if _alive_elsewhere(ws):
        raise KnowledgeError(BUSY)


def _save_ledger(ws: Workspace, readers: dict, trusted: dict) -> None:
    refuse_while_busy(ws)
    _write(ws, LEDGER, {"readers": readers, "trusted": trusted})
    for guard in _guards(ws):
        guard.ledger = _bytes(ws.root / LEDGER)


def approve(ws: Workspace, *items: Item, readers: bool = True) -> None:
    """By you. `readers`: others may read it too, not only that you trust it."""
    with _lock:
        book, at = Ledger(ws), dt.datetime.now().isoformat(timespec="seconds")
        for item in items:
            entry = {"version": item.version, "at": at, "by": "you"}
            (book.readers if readers else book.trusted)[item.id] = entry
            if not readers:
                book.readers.pop(item.id, None)
        _save_ledger(ws, book.readers, book.trusted)


def _withdraw(ws: Workspace, *ids: str, trust_too: bool = True) -> None:
    with _lock:
        book = Ledger(ws)
        if any(i in book.readers or trust_too and i in book.trusted for i in ids):
            for item_id in ids:
                book.readers.pop(item_id, None)
                if trust_too:
                    book.trusted.pop(item_id, None)
            _save_ledger(ws, book.readers, book.trusted)


def note_origin(ws: Workspace, item_id: str, author: str, origin: str = "", access: str = "") -> None:
    """Where something came from. Not knowing is fine: this only informs you."""
    from .policy import access as readers_now
    from .tools import RUNTIME

    channel = getattr(RUNTIME, "channel", None)
    origin = origin or str(getattr(RUNTIME, "session", None) or channel or "")
    access = access or getattr(RUNTIME, "access", "") or (readers_now(ws, channel) if channel else "")
    try:
        with _lock:
            found = _read(ws, ORIGINS)
            found[item_id] = {"author": author, "origin": origin, "access": access, "at": dt.date.today().isoformat()}
            _write(ws, ORIGINS, found)
    except (OSError, ValueError):
        pass


# ----------------------------------------------------------------------------- the sources
@dataclass(frozen=True)
class Source:
    """Somewhere knowledge is kept. It can't exist here without saying who may read it."""
    name: str
    view: str
    visibility: str
    load: Callable[[Workspace], list[Item]]

    def __post_init__(self):
        if self.visibility not in (OWNER, PROJECT, EACH):
            raise ValueError(f"The knowledge source {self.name!r} doesn't say who may read it.")
        if self.view not in VIEWS:
            raise ValueError(f"The knowledge source {self.name!r} has no known view.")


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8") if path.is_file() else ""
    except (OSError, UnicodeDecodeError):
        return ""


_templates: dict[str, frozenset[str]] = {}


def _template(name: str) -> frozenset[str]:
    """What the file said before anybody wrote in it."""
    if name not in _templates:
        path = resources.files("mishmish") / "templates" / name
        _templates[name] = frozenset(normal(b.text) for b in blocks(path.read_text(encoding="utf-8"))) if path.is_file() else frozenset()
    return _templates[name]


def _rel(ws: Workspace, path: Path) -> str:
    return path.relative_to(ws.root).as_posix() if path.is_relative_to(ws.root) else str(path)


def _first(text: str, limit: int = 80) -> str:
    line = re.sub(r"[*_`#]", "", _BULLET.sub("", text.strip().splitlines()[0] if text.strip() else "")).strip()
    return line if len(line) <= limit else line[:limit - 1].rstrip() + "…"


def text_items(ws: Workspace, path: Path, name: str, view: str, kind: str = "fact", **more) -> list[Item]:
    found, prefix = {}, PREFIX.get(name, "note")
    for block in blocks(_text(path)):
        if normal(block.text) in _template(name):
            continue
        said = (name, block.section, block.text) if prefix == "note" else (block.section, block.text)
        item_id = f"{prefix}:{_digest(prefix, *said)[:8]}"
        found.setdefault(item_id, Item(item_id, view, kind, _first(block.text), block.text, _rel(ws, path), section=block.section, **more))
    return list(found.values())


def _identity(ws: Workspace) -> list[Item]:
    return [Item(f"identity:{name}", "identity", "identity", name, _text(ws.root / name), name, travels=True, why="it is who your mishmish is")
            for name in IDENTITY_FILES if (ws.root / name).is_file()]


def _checklist(ws: Workspace) -> list[Item]:
    path = ws.root / "HEARTBEAT.md"
    return [Item("identity:HEARTBEAT.md", "identity", "identity", "HEARTBEAT.md", _text(path), "HEARTBEAT.md", travels=True,
                 why="it lists what you asked to be reminded of")] if path.is_file() else []


def _about_you(ws: Workspace) -> list[Item]:
    parts = [text_items(ws, path, "USER.md", "personal", why="it is about you") for path in (ws.personal_path("USER.md"), ws.added_path("USER.md"))]
    return list({item.id: item for part in parts for item in part}.values())


def preference_id(trait: str) -> str:
    trait = trait.lower().strip()
    slug = re.sub(r"[^a-z0-9]+", "-", trait).strip("-")[:50]
    return f"preference:{slug}" if slug == trait.replace(" ", "-") else f"preference:{slug or 'x'}-{_digest(trait)[:4]}"  # C and C++


def _preferences(ws: Workspace) -> list[Item]:
    from . import learning

    return [Item(preference_id(p.trait), "personal", "preference", p.trait, p.detail, _rel(ws, learning.preferences_path(ws)), created=p.learned,
                 why="it is about you", author="mishmish") for p in learning.preferences(ws)]


def _notes(ws: Workspace) -> list[Item]:
    names = {p.name for folder in (ws.personal_path("memory/x").parent, ws.added_path("memory/x").parent) if folder.is_dir()
             for p in folder.glob("*.md")}
    found = []
    for name in sorted(names):
        for path in (ws.personal_path(f"memory/{name}"), ws.added_path(f"memory/{name}")):
            found += text_items(ws, path, f"memory/{name}", "personal", "note", created=name[:10], why="daily notes are yours")
    return list({item.id: item for item in found}.values())


def _facts(name: str) -> Callable[[Workspace], list[Item]]:
    def load(ws: Workspace) -> list[Item]:
        known = text_items(ws, ws.root / name, name, "project", travels=True)
        ids = {item.id for item in known}
        waiting = text_items(ws, ws.root / PROPOSED / name, name, "project", trust=UNREVIEWED, author="mishmish",
                             why="your mishmish proposed it")
        return known + [item for item in waiting if item.id not in ids]
    return load


def lesson_item(ws: Workspace, lesson) -> Item:
    """One lesson, own or from the hive. Contradictory markers count as private: `experience._parse` already reads them so."""
    from . import experience

    own = lesson.where == "own"
    helper = lesson.source.startswith(experience.HELPER_SOURCE)
    learned = next((tag for tag in lesson.tags if tag.startswith("learned-from-")), "")
    author = "helper" if helper else "mishmish" if learned else "import" if lesson.source and lesson.source != ws.name else "unknown"
    why = ("it is marked private" if lesson.private else f"it was {learned.replace('-', ' ')}, before such things were marked: look at it once"
           if learned else "")
    return Item(f"{'lesson' if own else 'hive-lesson'}:{lesson.id}", "expertise", "lesson", lesson.title, lesson.body,
                _rel(ws, lesson.path) if lesson.path else "", trust=UNREVIEWED if experience.unreviewed(lesson) else UNMARKED,
                author=author, origin=learned.replace("learned-from-", "a ") if learned else "", created=lesson.created,
                travels=own and not lesson.private, why=why, scope="this project" if own else "every project on this computer",
                pin=f"{lesson.kind}|{','.join(lesson.tags)}")


def _lessons(ws: Workspace) -> list[Item]:
    from . import experience

    return [lesson_item(ws, lesson) for lesson in experience.all_lessons(ws)]


def _skill_files(folder: Path) -> list[Path]:
    return [p for p in sorted(folder.rglob("*")) if p.is_file() and "__pycache__" not in p.parts and p.name != ".DS_Store"]


def skill_id(ws: Workspace, skill) -> str:
    proposed = skill.path.is_relative_to(ws.root / PROPOSED_SKILLS)
    return f"{'proposed-skill' if proposed else {'own': 'skill', 'hive': 'hive-skill'}.get(skill.source, 'builtin-skill')}:{skill.path.name}"


def skill_item(ws: Workspace, skill) -> Item:
    proposed = skill.path.is_relative_to(ws.root / PROPOSED_SKILLS)
    pin = _digest(*(f"{p.relative_to(skill.path).as_posix()}:{hashlib.sha256(_bytes(p) or b'').hexdigest()}" for p in _skill_files(skill.path)))
    extra = [p for p in _skill_files(skill.path) if p != skill.file]
    text = skill.read() + "".join(f"\n\n--- {p.relative_to(skill.path).as_posix()} ---\n{_text(p) or '(not text)'}" for p in extra)
    return Item(skill_id(ws, skill), "expertise", "skill", skill.name, text, _rel(ws, skill.path),
                trust=UNREVIEWED if proposed else UNMARKED, author="mishmish" if proposed else "unknown", pin=pin,
                travels=skill.source == "own" and not proposed, why="your mishmish proposed it" if proposed else "",
                scope="this project" if skill.source == "own" else "every project on this computer")


def _skills(ws: Workspace) -> list[Item]:
    from . import skills

    found = [s for s in skills.everything(ws) if s.source != "built-in"]
    return [skill_item(ws, s) for s in found]


def _builtin_skills(ws: Workspace) -> list[Item]:
    from . import skills

    return [replace(skill_item(ws, s), why="it comes with mishmish") for s in skills.everything(ws) if s.source == "built-in"]


def _suggestions(ws: Workspace) -> list[Item]:
    try:
        data = json.loads((ws.root / "history-suggestions.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [Item(f"suggestion:{_digest(str(row.get('type')), str(row.get('title')))[:8]}", "expertise", "suggestion", str(row.get("title")),
                 str(row.get("body")), "history-suggestions.json", trust=UNREVIEWED, author="mishmish", origin=str(row.get("from") or "past chats"),
                 why="it waits in /learn history") for row in data if isinstance(row, dict)] if isinstance(data, list) else []


def _quarantine(ws: Workspace) -> list[Item]:
    from . import skills

    return [replace(skill_item(ws, s), id=f"quarantine:{s.path.name}", trust=QUARANTINED, author="helper", travels=False,
                    why="a helper wrote it by itself") for s in skills._load_dir(ws.root / "skills-quarantine", "own")]


SOURCES: dict[str, Source] = {source.name: source for source in (
    Source("identity", "identity", PROJECT, _identity),
    Source("checklist", "identity", OWNER, _checklist),
    Source("about you", "personal", OWNER, _about_you),
    Source("preferences", "personal", OWNER, _preferences),
    Source("daily notes", "personal", OWNER, _notes),
    *(Source(name, "project", EACH, _facts(name)) for name in PORTABLE_FILES),
    Source("lessons", "expertise", EACH, _lessons),
    Source("skills", "expertise", EACH, _skills),
    Source("built-in skills", "expertise", PROJECT, _builtin_skills),
    Source("suggestions", "expertise", OWNER, _suggestions),
    Source("quarantine", "expertise", OWNER, _quarantine),
)}


def load(ws: Workspace, name: str, book: Ledger | None = None) -> list[Item]:
    """The items of one source, each with who may read it. Only your approval opens what a source leaves to each item."""
    source, book = SOURCES[name], book or Ledger(ws)
    found = []
    for item in source.load(ws):
        judged = book.judged(item)
        if source.visibility != EACH:
            judged = replace(judged, visibility=source.visibility, why=item.why)
        elif item.trust == QUARANTINED or item.kind == "lesson" and not item.travels and item.id.startswith("lesson:"):
            judged = replace(judged, visibility=OWNER, why=item.why or judged.why)  # its own marker says private, and the stricter wins
        elif item.source.startswith(f"{PROPOSED}/"):
            judged = replace(judged, visibility=OWNER)
        found.append(judged)
    return found


def catalog(ws: Workspace, view: str = "", query: str = "") -> list[Item]:
    book = Ledger(ws)
    found = [item for name, source in SOURCES.items() if not view or source.view == view for item in load(ws, name, book)]
    words = query.casefold().split()
    return [i for i in found if all(w in f"{i.id} {i.title} {i.text} {i.section}".casefold() for w in words)]


def find(ws: Workspace, item_id: str) -> Item:
    item_id = str(item_id or "").strip()
    for item in catalog(ws):
        if item.id == item_id:
            return item
    raise KnowledgeError(f"There is nothing with the id {item_id!r}. It may have changed since you looked: list it again.")


def lesson_readable(ws: Workspace, lesson, book: Ledger | None = None) -> bool:
    """May others in this project's conversations read this lesson?"""
    return not lesson.private and (book or Ledger(ws)).judged(lesson_item(ws, lesson)).visibility == PROJECT


def skill_readable(ws: Workspace, skill, book: Ledger | None = None) -> bool:
    return judged_skill(ws, skill, book).visibility == PROJECT


def judged_skill(ws: Workspace, skill, book: Ledger | None = None) -> Item:
    """The skill as an item, with who may read it."""
    item = (book or Ledger(ws)).judged(skill_item(ws, skill))
    if skill.source == "built-in":
        return replace(item, visibility=PROJECT, trust=REVIEWED)
    return replace(item, visibility=OWNER) if item.id.startswith("proposed-") else item


def open_to_others(ws: Workspace, path: Path) -> bool:
    """For the file tools in a shared conversation: is everything in this file of the mishmish's own folder readable there?"""
    from . import experience, skills

    path = path.resolve()
    if path.parent == ws.root and path.name in IDENTITY_FILES:
        return True
    if path.parent == ws.root and path.name in PORTABLE_FILES:
        text = _text(path)
        shown = {normal(i.text) for i in load(ws, path.name) if i.visibility == PROJECT and i.travels} | _template(path.name)
        heads = {b.section for b in blocks(text) if normal(b.text) in shown}
        bare = [m.group(2) for m in map(_HEADING.match, text.splitlines()) if m and len(m.group(1)) > 1]
        return (all(normal(b.text) in shown for b in blocks(text)) and all(any(h in s.split(" › ") for s in heads) for h in bare))
    if path.parent == experience.own_dir(ws).resolve():
        lesson = experience._parse(path, "own")
        return lesson is not None and lesson_readable(ws, lesson)
    for skill in skills.everything(ws):
        if path.is_relative_to(skill.path.resolve()) and path.is_file():
            return skill_readable(ws, skill)
    return False


# ----------------------------------------------------------------------------- what a brain writes is a proposal
def _bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes() if path.is_file() and not path.is_symlink() else None
    except OSError:
        return None


_GUARDS: dict[str, list["Guard"]] = {}


def _guards(ws: Workspace) -> list["Guard"]:
    return _GUARDS.get(str(ws.root), [])


def owner_wrote(ws: Workspace, *names: str) -> None:
    """You changed these yourself while a turn was running, so it isn't taken for something the brain did."""
    with _lock:
        for guard in _guards(ws):
            for name in names:
                gone = [known for known in guard.before if known == name or known.startswith(f"{name}/")]
                for known in gone:
                    del guard.before[known]
                for path in [ws.root / name] if (ws.root / name).is_file() else _skill_files(ws.root / name):
                    guard.before[_rel(ws, path)] = _bytes(path) or b""


def _propose_text(ws: Workspace, name: str, before: str, now: str) -> list[Item]:
    """Put what `now` has and `before` hasn't in the private part. Returns what is new there."""
    had, target = {(b.section, b.text) for b in blocks(before)}, ws.root / PROPOSED / name
    fresh = [(b.section, b.text) for b in blocks(now) if (b.section, b.text) not in had]
    lines = {line.strip() for line in before.splitlines()}
    if not fresh:  # only a heading: that says something too
        fresh = [("", line.lstrip("# ").strip()) for line in now.splitlines() if line.strip() and line.strip() not in lines]
    if not fresh:
        return []
    privacy.keep_here(ws, target)
    text = _text(target)
    there = {(b.section, b.text) for b in blocks(text)}
    for section, block in fresh:
        if (section, block) not in there:
            text = _insert(text, section, block)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    new = [i for i in text_items(ws, target, name, "project") if (i.section, i.text) in set(fresh)]
    for item in new:
        note_origin(ws, item.id, "mishmish")
    return new


def _keep_skill(ws: Workspace, folder: Path, name: str) -> Path:
    """A copy of a skill's folder among the proposals. One that was there goes to the backups."""
    target = ws.root / PROPOSED_SKILLS / name
    privacy.keep_here(ws, target / "SKILL.md")
    if target.exists():
        shutil.move(str(target), str(privacy._shelf(ws, name)))
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(folder, target, symlinks=True)
    note_origin(ws, f"proposed-skill:{name}", "mishmish")
    return target


def _propose_lesson(ws: Workspace, text: str, fallback: str) -> str:
    from . import experience

    waiting = ws.root / PROPOSED / "experience" / fallback
    privacy.keep_here(ws, waiting)
    waiting.parent.mkdir(parents=True, exist_ok=True)
    waiting.write_text(text, encoding="utf-8")
    lesson = experience._parse(waiting, "own")
    if lesson is None:
        return _rel(ws, waiting)
    try:
        saved = experience.record_learned(ws, lesson.title, lesson.body, lesson.kind, lesson.tags)
    except experience.ExperienceError:
        return _rel(ws, waiting)
    waiting.unlink()
    return _rel(ws, saved.path)


def _portable_name(ws: Workspace, path: Path) -> str | None:
    """Its name in the workspace, when that file travels and other conversations read it."""
    for candidate in dict.fromkeys((Path(os.path.abspath(path)), path.resolve())):
        for root in (ws.root, ws.root.resolve()):
            if candidate.is_relative_to(root):
                parts = candidate.relative_to(root).parts
                if not parts:
                    continue
                top = parts[0].casefold()
                same = next((name for name in PORTABLE_FILES if len(parts) == 1 and name.casefold() == top), None)
                if same:
                    return same
                if top == "skills" and len(parts) > 2:
                    return "/".join(("skills", *parts[1:]))
                if top == "experience" and len(parts) == 2 and parts[1].endswith(".md"):
                    return "/".join(("experience", parts[1]))
    return None


def refuse_records(ws: Workspace, path: Path) -> None:
    """Your approvals, what you had it forget and the undo copies are never written by a brain's tools."""
    for name in (LEDGER, ORIGINS, FORGOTTEN, DISCOVERY, UNDO, TURNS):
        record = (ws.root / name).resolve()
        if path.resolve() == record or path.resolve().is_relative_to(record):
            raise KnowledgeError(f"{name} holds your human's own decisions. Only they can change them.")


def hold_write(ws: Workspace, path: Path, text: str) -> str | None:
    """For the file tools, before writing `text`: what happened instead, or None when it can simply be written. What a brain
    adds to files that travel waits for you. Taking something out is fine."""
    name = _portable_name(ws, path)
    if name is None:
        return None
    before = _text(ws.root / name)
    if name in PORTABLE_FILES:
        new = _propose_text(ws, name, before, text)
        if not new:
            return None
        where = f"{PROPOSED}/{name}"
    elif name.startswith("skills/"):
        skill, rest = name.split("/")[1], name.split("/", 2)[2]
        source, target = ws.root / "skills" / skill, ws.root / PROPOSED_SKILLS / skill
        if not target.is_dir():
            if source.is_dir():
                _keep_skill(ws, source, skill)
            else:
                privacy.keep_here(ws, target / rest)
                note_origin(ws, f"proposed-skill:{skill}", "mishmish")
        wanted = target / rest
        if not wanted.resolve().is_relative_to(target.resolve()):
            raise KnowledgeError("That path leaves the skill's folder.")
        wanted.parent.mkdir(parents=True, exist_ok=True)
        wanted.write_text(text, encoding="utf-8")
        where = _rel(ws, wanted)
    else:
        where = _propose_lesson(ws, text, name.split("/")[1])
    return (f"Kept as a proposal in {where}, because {name} travels with the project and others may read it. {name} is as it was. You still "
            "see the proposal in your own conversations. Your human decides: /knowledge review, or the Knowledge page.")


class Guard(privacy.Watch):
    """Made before a turn. `finish` puts back your approvals, and turns what a brain wrote in the travelling files with tools of
    its own (a shell, Claude Code, Codex) into proposals. What git brought (a pull, a checkout) is left alone."""

    def __init__(self, ws: Workspace):
        self.ws = ws
        with _lock:
            first = next(iter(_guards(ws)), None)  # a turn that runs already may have written: what was there before it counts
            self.before = dict(first.before) if first else self._now()
            self.ledger = first.ledger if first else _bytes(ws.root / LEDGER)
            self.forgotten = list(first.forgotten) if first else _read(ws, FORGOTTEN).get("items") or []
            self.pending = {**(first.pending if first else {}), **self._pending()}
            self.committed = self._committed(*self.before)
            self.moves = len(self._head_moves())
            self.marker = ws.root / TURNS / f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
            try:
                ws.ensure_private_patterns()
                self.marker.parent.mkdir(parents=True, exist_ok=True)
                self.marker.touch()
            except OSError:
                pass
            _GUARDS.setdefault(str(ws.root), []).append(self)

    def _names(self) -> list[str]:
        root = self.ws.root
        found = [root / name for name in PORTABLE_FILES]
        found += sorted((root / "experience").glob("*.md"))
        found += _skill_files(root / "skills")
        return [p.relative_to(root).as_posix() for p in found if p.is_file() and not p.is_symlink()]

    def _now(self) -> dict[str, bytes]:
        return {name: data for name in self._names() if (data := _bytes(self.ws.root / name)) is not None}

    def _pending(self) -> dict[Path, str]:
        """Lessons waiting for you. A brain can't take that mark off."""
        from . import experience

        return {l.path: l.id for l in experience.own_lessons(self.ws) if experience.unreviewed(l)}

    def _committed(self, *names: str) -> dict[str, str]:
        if not names:
            return {}
        tops = tuple(dict.fromkeys(name if name in PORTABLE_FILES else name.split("/")[0] for name in names))
        root = gitsetup.git_root(self.ws.root)
        base = f"{self.ws.root.relative_to(root).as_posix()}/" if root and self.ws.root != root else ""
        rows = (row.split("\t", 1) for row in self._git("ls-tree", "-r", "-z", "--full-tree", "HEAD", names=tops).split("\0") if "\t" in row)
        found = {path.removeprefix(base): facts.split()[2] for facts, path in rows}
        return {name: found[name] for name in names if name in found}

    def finish(self) -> list[str]:
        """Plain lines saying what waits for you now."""
        with _lock:
            try:
                return self._finish()
            finally:
                _GUARDS.get(str(self.ws.root), [self]).remove(self)
                self.marker.unlink(missing_ok=True)
                try:
                    self.marker.parent.rmdir()
                except OSError:
                    pass

    def _finish(self) -> list[str]:
        self._restore_records()
        now, said, gone, changed_skills = self._now(), [], [], set()
        for name, data in now.items():
            if data == self.before.get(name):
                continue
            if self._committed(name) and not self._changed("HEAD", name=name):
                if not self._committed_here(name):
                    continue  # a pull or a checkout: it is as committed
                gone.append(name)
            if name.startswith("skills/"):
                changed_skills.add(name.split("/")[1])
                continue
            old, path = self._before(name), self.ws.root / name
            if name in PORTABLE_FILES:
                new = _propose_text(self.ws, name, (old or b"").decode("utf-8", "replace"), data.decode("utf-8", "replace"))
                if not new:
                    continue  # only taken out
                said.append(f"{len(new)} addition(s) to {name}")
            else:
                _propose_lesson(self.ws, data.decode("utf-8", "replace"), path.name)
                said.append(f"the lesson {path.stem}")
            self._put_back(name, old)
        for skill in sorted(changed_skills):
            _keep_skill(self.ws, self.ws.root / "skills" / skill, skill)
            for name in {n for n in (*now, *self.before) if n.startswith(f"skills/{skill}/")}:
                self._put_back(name, self._before(name))
            for folder in sorted((self.ws.root / "skills").rglob("*"), reverse=True):
                if folder.is_dir() and not any(folder.iterdir()):
                    folder.rmdir()
            said.append(f"the skill {skill}")
        if gone:
            raise privacy.NotPrivate(f"a commit made just now has what nobody reviewed in {', '.join(gone)}. Take it out before you push.")
        return said

    def _before(self, name: str) -> bytes | None:
        try:
            return self._earlier(name)
        except Exception:
            return self.before.get(name)

    def _put_back(self, name: str, data: bytes | None) -> None:
        path = self.ws.root / name
        if data is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def _restore_records(self) -> None:
        path = self.ws.root / LEDGER
        if _bytes(path) != self.ledger or path.is_symlink():
            if path.is_symlink() or path.is_file():
                path.unlink()
            elif path.is_dir():
                shutil.move(str(path), str(privacy._shelf(self.ws, path.name)))
            if self.ledger is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(self.ledger)
        now = _read(self.ws, FORGOTTEN).get("items") or []
        lost = [entry for entry in self.forgotten if entry not in now]
        if lost:
            _write(self.ws, FORGOTTEN, {"items": [*lost, *now]})
        from . import experience

        for lesson in experience.own_lessons(self.ws):
            if self.pending.get(lesson.path) == lesson.id and not experience.unreviewed(lesson):
                lesson.private = lesson.pending = True
                lesson.path.write_text(lesson.to_markdown(), encoding="utf-8")


# ----------------------------------------------------------------------------- what you had it forget
def _words(text: str) -> set[str]:
    return {w[:-1] if w.endswith("s") and len(w) > 4 else w for w in normal(text).split() if len(w) > 2}


def rejected(ws: Workspace, title: str, text: str = "", since: float | None = None, origin: str = "") -> bool:
    """Did you have it forget this? `since`: when the oldest of what it was learned from was said. Said again after you had it
    forgotten, it counts as new. From the same conversation, or an unknown one, other words for it are enough."""
    words = _words(f"{title} {text}")
    for entry in _read(ws, FORGOTTEN).get("items") or []:
        if not isinstance(entry, dict) or since is not None and since > float(entry.get("at") or 0):
            continue
        old = _words(f"{entry.get('title', '')} {entry.get('text', '')}")
        if normal(title) and normal(title) == normal(str(entry.get("title", ""))) or normal(text) and normal(text) == normal(str(entry.get("text", ""))):
            return True
        same = not origin or not entry.get("origin") or entry["origin"] == origin
        if words and old and len(words & old) >= 2 and len(words & old) / min(len(words), len(old)) >= (0.5 if same else 0.75):
            return True
    return False


def reject(ws: Workspace, kind: str, title: str, text: str = "", origin: str = "") -> None:
    with _lock:
        items = [e for e in _read(ws, FORGOTTEN).get("items") or [] if isinstance(e, dict)]
        items.append({"kind": kind, "title": title, "text": text, "origin": origin, "at": time.time()})
        _write(ws, FORGOTTEN, {"items": items[-500:]})


def welcome_back(ws: Workspace, title: str, text: str = "") -> None:
    """You chose this yourself, so it is no longer something to stay away from."""
    with _lock:
        items = _read(ws, FORGOTTEN).get("items") or []
        kept = [e for e in items if normal(str(e.get("title", ""))) != normal(title) and (not text or normal(str(e.get("text", ""))) != normal(text))]
        if len(kept) != len(items):
            refuse_while_busy(ws)
            _write(ws, FORGOTTEN, {"items": kept})
            for guard in _guards(ws):
                guard.forgotten = kept


def forgotten_lines(ws: Workspace) -> str:
    """For the part that thinks back over your chats, so it doesn't offer them again."""
    items = [e for e in _read(ws, FORGOTTEN).get("items") or [] if isinstance(e, dict)][-40:]
    if not items:
        return ""
    return ("\n\nYour human had you forget these. Never write them down again, in any words:\n"
            + "\n".join(f"- {e.get('title', '')}: {str(e.get('text', ''))[:200]}" for e in items))


# ----------------------------------------------------------------------------- changing it, only by you
class _Change:
    """Files as they were, so that your last change can be undone. The copies stay in private/undo/."""

    def __init__(self, ws: Workspace, what: str, undo: bool = True):
        self.ws, self.what, self.can_undo = ws, what, undo

    def _state(self) -> dict[str, bytes]:
        ws = self.ws
        names = [LEDGER, FORGOTTEN, DISCOVERY, *PORTABLE_FILES, "USER.md", "PREFERENCES.md", f"{PRIVATE_DIR}/USER.md", f"{PRIVATE_DIR}/PREFERENCES.md",
                 "history-suggestions.json"]
        paths = [ws.root / n for n in names]
        for folder in ("memory", f"{PRIVATE_DIR}/memory", f"{PRIVATE_DIR}/added", PROPOSED, "experience", "skills"):
            paths += _skill_files(ws.root / folder) if (ws.root / folder).is_dir() else []
        return {_rel(ws, p): data for p in paths if (data := _bytes(p)) is not None and p.name not in ("stats.json", "routing.jsonl")}

    def __enter__(self):
        _lock.acquire()
        try:
            refuse_while_busy(self.ws)
            self.before = self._state()
        except BaseException:
            _lock.release()
            raise
        return self

    def __exit__(self, kind, error, trace):
        try:
            after = self._state()
            names = [n for n in {*self.before, *after} if self.before.get(n) != after.get(n)]
            if error is not None:  # all of it or nothing
                for name in names:
                    _restore(self.ws, name, self.before.get(name))
                if LEDGER in names:
                    for guard in _guards(self.ws):
                        guard.ledger = self.before.get(LEDGER)
                return
            if not names:
                return
            owner_wrote(self.ws, *(n for n in names if not n.startswith(PRIVATE_DIR)))
            folder = self.ws.root / UNDO / f"{time.time_ns():020d}"
            privacy.keep_here(self.ws, folder / "change.json")
            folder.mkdir(parents=True)
            files = {}
            for number, name in enumerate(names):
                files[name] = {"before": None, "after": hashlib.sha256(after[name]).hexdigest() if name in after else None}
                if name in self.before and self.can_undo:
                    (folder / str(number)).write_bytes(self.before[name])
                    files[name]["before"] = str(number)
            (folder / "change.json").write_text(json.dumps({"what": self.what, "undo": self.can_undo, "files": files}), encoding="utf-8")
            for old in sorted((self.ws.root / UNDO).iterdir())[:-KEPT_UNDOS]:
                shutil.rmtree(old, ignore_errors=True)
        finally:
            _lock.release()


def _restore(ws: Workspace, name: str, data: bytes | None) -> None:
    path = ws.root / name
    if data is None:
        path.unlink(missing_ok=True)
        for folder in path.parents:
            if folder in (ws.root, *ws.root.parents) or folder.parent == ws.root or any(folder.iterdir()):
                break
            folder.rmdir()
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def undo(ws: Workspace) -> str:
    """Take back your last correction, review or forgetting."""
    with _lock:
        refuse_while_busy(ws)
        folders = sorted((ws.root / UNDO).iterdir()) if (ws.root / UNDO).is_dir() else []
        if not folders:
            raise KnowledgeError("There is nothing to undo.")
        folder = folders[-1]
        change = json.loads((folder / "change.json").read_text(encoding="utf-8"))
        if not change.get("undo"):
            raise KnowledgeError(f"Your last change was: {change['what']}. Others may have read it by now, so it isn't simply undone. "
                                 "Use: /knowledge take-back ID")
        for name, entry in change["files"].items():
            now = _bytes(ws.root / name)
            if (hashlib.sha256(now).hexdigest() if now is not None else None) != entry["after"]:
                raise KnowledgeError(f"{name} changed since ({change['what']}), so undoing would lose something. Nothing was changed.")
        for name, entry in change["files"].items():
            _restore(ws, name, (folder / entry["before"]).read_bytes() if entry["before"] is not None else None)
        owner_wrote(ws, *(n for n in change["files"] if not n.startswith(PRIVATE_DIR)))
        for guard in _guards(ws):
            guard.ledger = _bytes(ws.root / LEDGER)
            guard.forgotten = _read(ws, FORGOTTEN).get("items") or []
        shutil.rmtree(folder)
        return f"Undone: {change['what']}."


def _own_lesson(ws: Workspace, item: Item):
    from . import experience

    return experience.get(ws, item.id.split(":", 1)[1])


def _replace_text(ws: Workspace, item: Item, new: str | None) -> Item | None:
    """Change or remove a fact or note in its file. New text about you goes where git doesn't see it."""
    path = ws.root / item.source
    text = _text(path)
    block = next((b for b in blocks(text) if (b.section, b.text) == (item.section, item.text)), None)
    if block is None:
        raise KnowledgeError("It changed since you looked. Nothing was changed: list it again.")
    name = item.source.removeprefix(f"{PRIVATE_DIR}/added/").removeprefix(f"{PROPOSED}/").removeprefix(f"{PRIVATE_DIR}/")
    target = path
    if new is not None and (name == "USER.md" or name.startswith("memory/")):
        target = privacy.place(ws, name)
    if target == path:
        path.write_text(_cut(text, block, new), encoding="utf-8")
    else:
        target.write_text(_insert(_text(target), item.section, new), encoding="utf-8")
        path.write_text(_cut(text, block), encoding="utf-8")
    if new is None:
        return None
    return next(i for i in text_items(ws, target, name, item.view, item.kind, travels=item.travels) if (i.section, i.text) == (item.section, new))


EDIT_ELSEWHERE = {"identity": "Edit that file yourself: the Files page, or any editor.", "skill": "Edit it on the Skills page, or its SKILL.md.",
                  "suggestion": "It isn't knowledge yet: /learn history lets you choose."}


def correct(ws: Workspace, item_id: str, text: str, version: str = "") -> str:
    """Your words replace these. It keeps the readers it had, because you wrote exactly what they will read."""
    from . import experience, learning

    item = find(ws, item_id)
    _same(item, version)
    if item.kind in EDIT_ELSEWHERE:
        raise KnowledgeError(EDIT_ELSEWHERE[item.kind])
    if item.id.startswith("hive-"):
        raise KnowledgeError("That lives in the hive, for every project. Change it in the project it came from and share it again.")
    text = str(text or "").strip()
    if not text:
        raise KnowledgeError("Write what it should say. To remove it: /knowledge forget ID")
    if experience.has_secret(text):
        raise KnowledgeError("That looks like it contains a secret (a key, token or password), so nothing was saved.")
    with _Change(ws, f"corrected “{item.title}”"):
        if item.kind == "preference":
            detail = text.split(":", 1)[1].strip() if normal(text.split(":", 1)[0]) == normal(item.title) and ":" in text else text
            learning.add_preference(ws, item.title, detail)
            new_id = item.id
        elif item.kind == "lesson":
            lesson = _own_lesson(ws, item)
            lesson.body = text
            experience._store(ws, lesson)
            fresh, new_id = lesson_item(ws, lesson), item.id
            if item.visibility == PROJECT or item.trust == REVIEWED:
                approve(ws, fresh, readers=item.visibility == PROJECT)
        else:
            mark = _BULLET.match(item.text)
            if mark and not _BULLET.match(text):
                text = mark.group(0) + "\n".join([text.splitlines()[0], *(f"  {line}" if line.strip() else "" for line in text.splitlines()[1:])])
            if any(_HEADING.match(_BULLET.sub("", line.strip())) for line in text.splitlines()) or [(b.section, b.text) for b in blocks(text)] != [("", text)]:
                raise KnowledgeError("Write it as one line or paragraph, without headings.")
            fresh = _replace_text(ws, item, text)
            new_id = fresh.id
            _withdraw(ws, item.id)
            note_origin(ws, fresh.id, "you", "your correction")
            if item.visibility == PROJECT or item.source.startswith(PROPOSED):
                approve(ws, fresh, readers=item.visibility == PROJECT)
    who = "Those who could read it read your new words." if item.visibility == PROJECT else "Only you can read it."
    return f"Corrected ({new_id}). {who} New prompts use it from now on."


LIMITS = ("What stays: your old chats say what they said (one that is still open may remember it: start a new one), git keeps earlier commits, and your backups keep copies. A note in "
          ".mishmish/private/ remembers not to learn it again, and /knowledge undo can bring it back for now.")


def forget(ws: Workspace, item_id: str, version: str = "") -> str:
    """Out of every place it is used from, and not learned again from what was said before."""
    from . import experience, learning

    item = find(ws, item_id)
    _same(item, version)
    if item.kind == "identity":
        raise KnowledgeError(EDIT_ELSEWHERE["identity"])
    if item.id.startswith(("hive-", "builtin-")):
        raise KnowledgeError(f"That isn't this project's: remove it there yourself ({item.source}).")
    also = []
    with _Change(ws, f"forgot “{item.title}”"):
        if item.kind == "preference":
            learning.drop_preference(ws, item.title)
        elif item.kind == "lesson":
            for lesson in experience.own_lessons(ws):
                if lesson.id == item.id.split(":", 1)[1] or normal(lesson.title) == normal(item.title):
                    lesson.path.unlink()
            also += _out_of_hive(ws, item)
        elif item.kind == "skill":
            shutil.rmtree(ws.root / item.source)
            also += _out_of_hive(ws, item)
        elif item.kind != "suggestion":
            _replace_text(ws, item, None)
            for twin in (t for t in catalog(ws) if t.kind in ("fact", "note") and len(normal(t.text)) > 20 and normal(t.text) == normal(item.text)):
                _replace_text(ws, twin, None)
                also.append(f"the same words in {twin.source}")
        _drop_suggestions(ws, item)
        _withdraw(ws, item.id)
        reject(ws, item.kind, item.title if item.kind not in ("fact", "note") else "", item.text[:600], item.origin)
    return f"Forgotten: “{item.title}”." + (f" Also removed: {', '.join(also)}." if also else "") + f"\n{LIMITS}"


def _drop_suggestions(ws: Workspace, item: Item) -> None:
    path = ws.root / "history-suggestions.json"
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    kept = [r for r in rows if not (isinstance(r, dict) and normal(str(r.get("title"))) == normal(item.title))]
    if len(kept) != len(rows):
        path.write_text(json.dumps(kept, ensure_ascii=False, indent=2), encoding="utf-8")


def _out_of_hive(ws: Workspace, item: Item) -> list[str]:
    """The copy this project put there, if nobody changed it since."""
    from . import experience, skills

    name = item.id.split(":", 1)[1]
    if item.kind == "lesson":
        path = experience.hive_lessons_dir(ws) / f"{name}.md"
        lesson = experience._parse(path, "hive") if path.is_file() else None
        if lesson and (lesson.title, lesson.body.strip()) == (item.title, item.text.strip()):
            path.unlink()
            return ["its copy in the hive"]
        return ["nothing from the hive: the copy there is different now"] if lesson else []
    folder = skills.hive_dir(ws) / name
    if item.id.startswith("skill:") and folder.is_dir():
        if [(p.relative_to(folder), _bytes(p)) for p in _skill_files(folder)] == _was_skill(ws, item):
            shutil.rmtree(folder)
            return ["its copy in the hive"]
        return ["nothing from the hive: look at the copy there"]
    return []


def _was_skill(ws: Workspace, item: Item) -> list:
    folder = ws.root / item.source
    return [(p.relative_to(folder), _bytes(p)) for p in _skill_files(folder)] if folder.is_dir() else []


# ----------------------------------------------------------------------------- trusting it, and letting others read it
def _same(item: Item, version: str) -> None:
    if version and version != item.version:
        raise KnowledgeError("It changed since you looked, so nothing was done. Look at it again.")


def code_for(items: list[Item]) -> str:
    """Stands for these exact texts, where they are now and who may read them."""
    return _digest(*(f"{i.id}|{i.version}|{i.visibility}|{i.source}" for i in items))[:10]


def _target(item: Item) -> str:
    """The file a fact goes to when others may read it."""
    name = Path(item.source).name
    return name if name in PORTABLE_FILES else "MEMORY.md"


def _promotable(item: Item) -> None:
    from . import experience

    if item.kind in ("identity", "suggestion") or item.trust == QUARANTINED or item.id.startswith("builtin-"):
        raise KnowledgeError(EDIT_ELSEWHERE.get(item.kind) or "Nobody can be shown this: a helper wrote it by itself. Make your own skill from it.")
    if item.kind == "preference":
        raise KnowledgeError("That is about you, so it stays yours. To tell others how to work here, teach it as a lesson.")
    if experience.has_secret(f"{item.title}\n{item.text}"):
        raise KnowledgeError(f"“{item.title}” looks like it contains a secret (a key, token or password). Correct it first.")


def preview(ws: Workspace, ids: list[str]) -> dict:
    """Everything you need to decide, and a code that stands for exactly this."""
    known = {i.id: i for i in catalog(ws)}
    items = [known.get(item_id) or find(ws, item_id) for item_id in _ids(ws, ids)]
    if not items:
        raise KnowledgeError("Say which: /knowledge promote ID")
    for item in items:
        _promotable(item)
    root = gitsetup.git_root(ws.project_root)
    mode = (ws.config.get("git") or {}).get("mode", "travel")
    rows = []
    for item in items:
        hive = item.id.startswith("hive-")
        if hive:
            git = "Git doesn't change: it stays in the hive."
        elif mode == "local" or root is not None and gitsetup.is_ignored(root, (ws.root.resolve() / "MEMORY.md").relative_to(root).as_posix()):
            git = "It doesn't travel: git ignores this mishmish's folder."
        elif root is None:
            git = "This folder isn't in git. If it ever is, it goes with the project, to everyone with the repository."
        else:
            git = "It goes in git with your next commit, to everyone with the repository."
        rows.append({**item.as_dict(), "readers_now": "you" if item.visibility == OWNER else "anyone in this project's conversations",
                     "readers_after": "anyone in this project's conversations, groups included", "git": git,
                     "file_after": item.source if hive or item.travels else _destination(item),
                     "hive": "It is in the hive already: every mishmish on this computer uses it in your conversations." if hive else
                             "It isn't put in the hive. Sharing it there is a separate step, and possible from then on." if item.kind in ("lesson", "skill") else
                             "Facts never go to the hive."})
    return {"items": rows, "code": code_for(items)}


def _destination(item: Item) -> str:
    name = item.id.split(":", 1)[1]
    return f"experience/{name}.md" if item.kind == "lesson" else f"skills/{name}" if item.kind == "skill" else _target(item)


def _ids(ws: Workspace, ids: list[str]) -> list[str]:
    """A whole file stands for everything in it: `promote PROJECT.md`."""
    found = []
    for item_id in ids:
        found += [i.id for i in load(ws, item_id)] if item_id in PORTABLE_FILES else [item_id]
    return list(dict.fromkeys(found))


def _decided(ws: Workspace, ids: list[str], code: str) -> list[Item]:
    known = {i.id: i for i in catalog(ws)}
    items = [known.get(item_id) or find(ws, item_id) for item_id in _ids(ws, ids)]
    if not items:
        raise KnowledgeError("Say which one.")
    for item in items:
        _promotable(item)
    if not code or code != code_for(items):
        raise KnowledgeError("This isn't the text you looked at: it changed since, or the code is wrong. Nothing was done. Look at it again.")
    return items


def trust(ws: Workspace, ids: list[str], code: str) -> str:
    """You read it and it's right. Still only you can read it."""
    from . import experience

    items = _decided(ws, ids, code)
    with _Change(ws, "trusted " + ", ".join(f"“{i.title}”" for i in items)):
        for item in items:
            if item.visibility == PROJECT:
                continue
            if item.kind == "lesson" and item.id.startswith("lesson:"):
                lesson = _own_lesson(ws, item)
                if lesson.private:
                    lesson.pending = False
                    if lesson.source.startswith(experience.HELPER_SOURCE):
                        lesson.source = ws.name
                    experience._store(ws, lesson)
                approve(ws, lesson_item(ws, lesson), readers=False)
            else:
                approve(ws, item, readers=False)
    return f"Trusted: {', '.join(i.title for i in items)}. Only you can read {'it' if len(items) == 1 else 'them'}."


def promote(ws: Workspace, ids: list[str], code: str) -> str:
    """Let others read exactly what you looked at."""
    items = _decided(ws, ids, code)
    with _Change(ws, "let others read " + ", ".join(f"“{i.title}”" for i in items), undo=False):
        for item in items:
            _promote(ws, item)
    return (f"Anyone in this project's conversations can read {'it' if len(items) == 1 else 'them'} now: {', '.join(f'“{i.title}”' for i in items)}. "
            "Change your mind: /knowledge take-back ID")


def _promote(ws: Workspace, item: Item) -> Item:
    from . import experience, skills

    if item.id.startswith("hive-") or item.kind != "lesson" and item.travels:
        fresh = item
    elif item.kind == "lesson":
        lesson = experience.let_out(ws, _own_lesson(ws, item))
        fresh = lesson_item(ws, lesson)
    elif item.kind == "skill":
        name, source = item.id.split(":", 1)[1], ws.root / item.source
        target = skills.own_dir(ws) / name
        if target.exists():
            shutil.move(str(target), str(privacy._shelf(ws, name)))
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(target))
        fresh = skill_item(ws, skills._load_dir(target.parent, "own", name)[0])
        _withdraw(ws, item.id)
    else:
        name = _target(item)
        path = ws.root / name
        _replace_text(ws, item, None)
        path.write_text(_insert(_text(path), item.section, item.text), encoding="utf-8")
        fresh = next(i for i in text_items(ws, path, name, "project", travels=True) if (i.section, i.text) == (item.section, item.text))
    if fresh.text.strip() != item.text.strip():
        raise KnowledgeError("It changed while it was being moved, so nothing was done. Look at it again.")
    approve(ws, fresh)
    if item.origin:
        note_origin(ws, fresh.id, item.author, item.origin, item.access)
    return fresh


def take_back(ws: Workspace, item_id: str) -> str:
    """Yours alone again, and out of the files that travel. What already left can't be called back, so you are told."""
    from . import experience

    item = find(ws, item_id)
    if item.visibility == OWNER and not item.travels or item.kind == "identity" or item.id.startswith("builtin-"):
        raise KnowledgeError("Nobody but you can read that." if item.visibility == OWNER and not item.travels else EDIT_ELSEWHERE["identity"])
    has = item.travels and gitsetup.git_root(ws.project_root) and gitsetup.tracked(
        gitsetup.git_root(ws.project_root), (ws.root.resolve() / item.source).relative_to(gitsetup.git_root(ws.project_root)).as_posix())
    said = []
    with _Change(ws, f"took back “{item.title}”", undo=False):
        _withdraw(ws, item.id)
        if item.kind == "lesson" and item.travels:
            said += _out_of_hive(ws, item)
            lesson = _own_lesson(ws, item)
            lesson.private = True
            experience._store(ws, lesson)
            approve(ws, lesson_item(ws, lesson), readers=False)
        elif item.kind == "skill" and item.travels:
            said += _out_of_hive(ws, item)
            from . import skills

            name = item.id.split(":", 1)[1]
            _keep_skill(ws, ws.root / item.source, name)
            shutil.rmtree(ws.root / item.source)
            approve(ws, skill_item(ws, skills._load_dir(ws.root / PROPOSED_SKILLS, "own", name)[0]), readers=False)
        elif item.kind == "fact":
            name = _target(item)
            _replace_text(ws, item, None)
            target = ws.root / PROPOSED / name
            privacy.keep_here(ws, target)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(_insert(_text(target), item.section, item.text), encoding="utf-8")
            approve(ws, item, readers=False)
    reply = f"Only you can read it from now on: {item.title}."
    if said:
        reply += f" The hive: {', '.join(said)}."
    if has:
        reply += (f" Git has {item.source} already: the next commit can take this out, but earlier commits, and anyone who has them, "
                  "keep it. What people read in a chat stays there.")
    else:
        reply += " What people read in a chat before this stays there."
    return reply


def explain(ws: Workspace, item_id: str) -> dict:
    """Where it came from, who may read it, and where it is used."""
    item = find(ws, item_id)
    used = {"identity": "every prompt", "fact": "every prompt, when it fits the budget", "preference": "every prompt of yours",
            "note": "today's and yesterday's are in every prompt of yours", "lesson": "a message it matches",
            "skill": "its name is in every prompt, the rest when a task matches", "suggestion": "nothing, until you save it"}[item.kind]
    if item.trust == QUARANTINED:
        used = "nothing"
    elif item.trust == UNREVIEWED and item.kind in ("lesson", "fact"):
        used += ", as a hint that nobody reviewed"
    elif item.trust == UNREVIEWED and item.kind == "skill":
        used = "nothing, until you trust it"
    return {**item.as_dict(), "used_in": used, "can": _can(item)}


def _can(item: Item) -> list[str]:
    elsewhere = item.id.startswith(("hive-", "builtin-"))
    found = []
    if item.kind in ("fact", "note", "preference") or item.kind == "lesson" and not elsewhere:
        found.append("correct")
    if item.kind != "identity" and not elsewhere:
        found.append("forget")
    if item.kind not in ("identity", "suggestion", "preference") and item.trust != QUARANTINED and not item.id.startswith("builtin-"):
        if item.visibility == OWNER:
            found += ["trust", "promote"] if item.trust == UNREVIEWED else ["promote"]
        if item.visibility == PROJECT or item.travels:
            found.append("take-back")
    return found


# ----------------------------------------------------------------------------- in words, the same for the chat and the command line
USAGE = """/knowledge [identity|personal|project|expertise] [words]   what I know
/knowledge review                  what waits for you to look at
/knowledge show ID                 one thing in full: where it came from, who can read it
/knowledge correct ID NEW TEXT     fix it
/knowledge forget ID               remove it, and don't learn it again
/knowledge trust ID...             you checked it. Only you can read it
/knowledge promote ID...           let others read it: shows everything first, with a code to confirm
/knowledge take-back ID            make it yours alone again
/knowledge undo                    undo your last correction, trust or forgetting
/knowledge context                 what goes in a prompt now, and what was left out
/knowledge discover                look around the project and propose PROJECT.md and DECISIONS.md"""
ACTIONS = ("list", "review", "show", "correct", "forget", "trust", "promote", "take-back", "undo", "context", "discover")


def _line(item: Item) -> str:
    from .safety import printable

    who = "anyone here" if item.visibility == PROJECT else "only you"
    mark = f" · {item.trust}" if item.trust in (UNREVIEWED, QUARANTINED) else ""
    return f"  {item.id}  {printable(item.title)}\n      {item.view} · {who}{mark} · {item.source}"


def command(ws: Workspace, text: str, channel: str = "terminal", person: object = "", private: bool = False) -> str:
    """Every `/knowledge ...`, from the chat box, a private chat or `mishmish knowledge`."""
    from . import policy

    decision = policy.knowledge(ws, channel, person, private)
    if not decision.allowed:
        return decision.reason
    parts = text.split(None, 2)
    action, rest = (parts[1].lower() if len(parts) > 1 else "list"), (parts[2] if len(parts) > 2 else "")
    try:
        return _command(ws, action, rest)
    except (ValueError, OSError) as error:
        return f"✗ {error}"


def _command(ws: Workspace, action: str, rest: str) -> str:
    from .safety import printable

    if action in VIEWS or action == "list":
        words = rest.split()
        view = action if action in VIEWS else words.pop(0) if words and words[0] in VIEWS else ""
        found = catalog(ws, view, " ".join(words))
        if not found:
            return "Nothing matches." if rest else "Nothing yet."
        shown = found if words else [i for i in found if i.kind != "note"] or found
        lines = [_line(i) for i in shown[:40]]
        if len(shown) > 40:
            lines.append(f"  … and {len(shown) - 40} more: add a word to search")
        if len(shown) < len(found):
            lines.append(f"  ({len(found) - len(shown)} lines of daily notes not listed: add a word to search them)")
        return "\n".join([f"What I know ({len(found)}):", *lines, "", "One in full: /knowledge show ID"])
    if action == "review":
        waiting = [i for i in catalog(ws) if i.needs_review]
        if not waiting:
            return "Nothing is waiting for you."
        return "\n".join(["Only you can read these in a chat until you decide:", *(_line(i) for i in waiting[:40]),
                          *([f"  … and {len(waiting) - 40} more"] if len(waiting) > 40 else []), "",
                          "Look at one and decide: /knowledge promote ID (nothing happens before you confirm)"])
    if action == "show":
        item = explain(ws, rest)
        origin = f"{item['author']}" + (f", from {item['origin']}" if item["origin"] else "") + (
            f" (then read by {'others too' if item['access'] == 'shared' else 'only you'})" if item["access"] else "")
        return "\n".join([
            f"{item['id']} · {printable(item['title'])}", *([f"Under: {printable(item['section'])}"] if item["section"] else []), "",
            printable(item["text"]), "", f"File: {item['source']}" + (" (travels with the project)" if item["travels"] else ""),
            f"Who can read it: {'anyone in this project’s conversations' if item['visibility'] == PROJECT else 'only you'}"
            + (f", because {item['why']}" if item["why"] else ""),
            f"From: {origin}" + (f" · {item['created']}" if item["created"] else ""), f"Reviewed: {item['trust']}" + (f" on {item['approved'][:10]}" if item["approved"] else ""),
            f"Used in: {item['used_in']}", f"You can: {', '.join(item['can']) or 'only look'}"])
    if action == "correct":
        item_id, _, words = rest.partition(" ")
        return correct(ws, item_id, words)
    if action == "forget":
        return forget(ws, rest)
    if action in ("trust", "promote"):
        ids = rest.split()
        code = ids.pop() if len(ids) > 1 and re.fullmatch(r"[0-9a-f]{10}", ids[-1]) else ""
        if code:
            return (trust if action == "trust" else promote)(ws, ids, code)
        return _preview_text(preview(ws, ids), ids)
    if action == "take-back":
        return take_back(ws, rest)
    if action == "undo":
        return undo(ws)
    if action == "context":
        from . import context

        return context.describe(ws)
    if action == "discover":
        from . import discovery

        return discovery.command(ws, rest)
    return USAGE


def _preview_text(shown: dict, ids: list[str]) -> str:
    from .safety import printable

    lines = []
    for item in shown["items"]:
        lines += [f"{item['id']} · {printable(item['title'])}", *([f"Under: {printable(item['section'])}"] if item["section"] else []), "",
                  printable(item["text"]), "",
                  f"From: {'no record of who wrote it' if item['author'] == 'unknown' else item['author']}" + (f", {item['origin']}" if item["origin"] else "") + (f" · then read by {'others too' if item['access'] == 'shared' else 'only you'}" if item["access"] else ""),
                  f"Can read it now: {item['readers_now']}", ""]
    after = shown["items"][0]
    return "\n".join([*lines, "Nothing has changed yet. Two separate choices:", "",
                      f"1. It's right, and stays yours:\n   /knowledge trust {' '.join(ids)} {shown['code']}", "",
                      f"2. Others may read it too: {after['readers_after']}.\n   "
                      + "\n   ".join(dict.fromkeys(f"{i['git']} {i['hive']} (in {i['file_after']})" for i in shown["items"]))
                      + f"\n   /knowledge promote {' '.join(ids)} {shown['code']}"])
