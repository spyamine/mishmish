"""What is known, read from the Markdown each time, and who may read each thing. Reading only: see knowledge.py for the rest."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import threading
import uuid
from dataclasses import dataclass, field, replace
from importlib import resources
from pathlib import Path
from typing import Callable

from . import privacy
from .workspace import PRIVATE_DIR, Workspace

OWNER, PROJECT = "owner", "project"  # who may read it
EACH = "each"  # for a source: every item says it for itself, and nothing said means the owner only
REVIEWED, UNMARKED, UNREVIEWED, QUARANTINED = "reviewed", "no record", "not reviewed", "quarantined"
VIEWS = ("identity", "personal", "project", "expertise")

LEDGER = f"{PRIVATE_DIR}/knowledge.json"  # your approvals. Only `_save_ledger` writes it
SKILL_VERSIONS = f"{PRIVATE_DIR}/skill-versions"  # what you approved, to go back to. The ledger says which of them you did
ORIGINS = f"{PRIVATE_DIR}/origins.json"  # where things came from: to show you, never to decide anything
FORGOTTEN = f"{PRIVATE_DIR}/forgotten.json"
DISCOVERY = f"{PRIVATE_DIR}/discovery.json"
UNDO = f"{PRIVATE_DIR}/undo"


def turns_of(root: Path) -> Path:
    from . import homestore

    return homestore.home() / "turns" / hashlib.sha256(str(root.resolve()).encode("utf-8", "surrogateescape")).hexdigest()[:16]


def turns_dir(ws: Workspace) -> Path:
    """What each running turn started from. Outside the project: a brain that may write in the workspace must not be able to
    say what your approvals were."""
    return turns_of(ws.root)


PROPOSED = f"{PRIVATE_DIR}/proposed"
PROPOSED_SKILLS = f"{PROPOSED}/skills"
PORTABLE_FILES = ("TOOLS.md", "MEMORY.md", "PROJECT.md", "DECISIONS.md")  # facts about the project, which travel with it
IDENTITY_FILES = ("AGENTS.md", "SOUL.md", "IDENTITY.md", "BOOTSTRAP.md")
PREFIX = {"TOOLS.md": "tools", "MEMORY.md": "memory", "PROJECT.md": "project", "DECISIONS.md": "decision", "USER.md": "you"}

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
        return self.trust in (UNREVIEWED, QUARANTINED) or (self.kind in ("lesson", "skill", "fact", "identity") and self.travels
                                                           and self.visibility == OWNER and self.source != "HEARTBEAT.md")

    def as_dict(self) -> dict:
        names = ("id", "view", "kind", "title", "text", "source", "visibility", "trust", "author", "origin", "access", "created",
                 "approved", "travels", "section", "why", "scope", "version", "needs_review")
        return {name: getattr(self, name) for name in names}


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


def ledger_bytes(ws: Workspace) -> bytes | None:
    """Your approvals as you left them; None: there are none, and nothing (b""): they can't be read. While a turn runs here, a brain may have written over the file, so memory speaks."""
    from .knowledge_guard import _guards

    guard = next(iter(_guards(ws)), None)
    if guard:
        return b"" if guard.ledger is None and guard.ledger_unreadable else guard.ledger
    return b"" if ledger_unreadable(ws) else _bytes(ws.root / LEDGER)


def ledger_unreadable(ws: Workspace) -> bool:
    """Something is there and can't be read. That isn't the same as never having decided anything."""
    return os.path.lexists(ws.root / LEDGER) and _bytes(ws.root / LEDGER) is None


class Ledger:
    """Your approvals, read once for a whole operation."""

    def __init__(self, ws: Workspace):
        raw = ledger_bytes(ws)
        try:
            data = {} if raw is None else json.loads(raw)
        except ValueError:
            data = None
        self.readable = isinstance(data, dict)
        data = data if self.readable else {}
        self.readers = data.get("readers") if isinstance(data.get("readers"), dict) else {}
        self.trusted = data.get("trusted") if isinstance(data.get("trusted"), dict) else {}
        self.skills = data.get("skills") if isinstance(data.get("skills"), dict) else {}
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


def _bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes() if path.is_file() and not path.is_symlink() else None
    except OSError:
        return None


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


def shipped(name: str) -> str:
    """An identity file as it comes with mishmish."""
    if name not in _shipped:
        _shipped[name] = (resources.files("mishmish") / "templates" / name).read_text(encoding="utf-8")
    return _shipped[name]


_shipped: dict[str, str] = {}


BIRTH = f"{PROPOSED}/birth"  # what your mishmish wrote about itself during birth. Afterwards only you change it (see Guard)


def birth_identity_path(ws: Workspace, name: str, baseline: bytes | None) -> Path:
    """Use the birth draft alongside the original version. An owner's later file edit takes precedence."""
    version = hashlib.sha256(baseline).hexdigest() if baseline is not None else "absent"
    return ws.root / BIRTH / version / name


def identity_path(ws: Workspace, path: Path) -> Path:
    if path.parent == ws.root and path.name in IDENTITY_FILES[:3]:
        birth = birth_identity_path(ws, path.name, _bytes(path))
        if birth.is_file() and not birth.is_symlink():
            return birth
    return path


def _identity(ws: Workspace) -> list[Item]:
    """Each file is one item, with everything in it: a heading or a comment there is an instruction too."""
    found = [Item(f"identity:{name}", "identity", "identity", name, _text(ws.root / name), name, travels=True,
                  why="you haven't said others may read it, so they get the one that comes with mishmish")
             for name in IDENTITY_FILES if (ws.root / name).is_file()]
    for name in IDENTITY_FILES[:3]:
        path = identity_path(ws, ws.root / name)
        if path.parent != ws.root:
            found.append(Item(f"birth-identity:{name}", "identity", "identity", name, _text(path), _rel(ws, path),
                              trust=UNREVIEWED, author="mishmish", why="your mishmish wrote it during birth"))
    return found + [Item(f"proposed-identity:{name}", "identity", "identity", name, _text(ws.root / PROPOSED / name), f"{PROPOSED}/{name}",
                         trust=UNREVIEWED, author="mishmish", why="your mishmish proposed it")
                    for name in IDENTITY_FILES if (ws.root / PROPOSED / name).is_file()]


def who_it_is(ws: Workspace, mine: bool, book: Ledger | None = None) -> list[Item]:
    """The identity files in force. For you: the version you trusted for yourself, else the file. For others: only what you let
    them read, else the one that comes with mishmish, so nothing a brain wrote there gets out by itself."""
    known, found = {item.id: item for item in load(ws, "identity", book)}, []
    for name in IDENTITY_FILES:
        item, draft = known.get(f"identity:{name}"), known.get(f"proposed-identity:{name}")
        if not mine and name == "BOOTSTRAP.md":
            continue
        if mine and draft and draft.trust == REVIEWED:
            found.append(replace(draft, source=name))
        elif mine and (birth := known.get(f"birth-identity:{name}")):
            found.append(replace(birth, source=name))
        elif item and (mine or item.visibility == PROJECT):
            found.append(item)
        elif item and name != "IDENTITY.md":  # the shipped one only says that there is no name yet
            found.append(replace(item, text=shipped(name), visibility=PROJECT, trust=REVIEWED, author="mishmish", origin="", access="",
                                 why="it comes with mishmish"))
    return found


def called(ws: Workspace, shared: bool = False) -> tuple[str, str]:
    """Its name and emoji, as these readers may know them."""
    from .workspace import name_in

    return name_in(next((i.text for i in who_it_is(ws, not shared) if i.title == "IDENTITY.md"), ""))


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
    Source("identity", "identity", EACH, _identity),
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
        elif item.kind == "identity" and item.text.split() == shipped(item.title).split():
            judged = replace(judged, visibility=PROJECT, trust=REVIEWED, why="it comes with mishmish")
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


def for_others(ws: Workspace, path: Path) -> str | None:
    """What people other than you get when they open this file of the mishmish's own folder: the same as their prompt says, made
    from the items you approved and never from the file itself. So a heading, a comment, a field or a line that wasn't in what you
    looked at can't come along. None: nothing in it is theirs to read."""
    from . import experience, skills

    path = path.resolve()
    if path.parent == ws.root and path.name in IDENTITY_FILES:
        return next((i.text for i in who_it_is(ws, mine=False) if i.title == path.name), None)
    if path.parent == ws.root and path.name in PORTABLE_FILES:
        return render([i for i in load(ws, path.name) if i.visibility == PROJECT and i.travels]) or None
    if path.parent == experience.own_dir(ws).resolve() and path.suffix == ".md":
        lesson = experience._parse(path, "own")
        if lesson is None or not lesson_readable(ws, lesson):
            return None
        return f"# {lesson.title}\n\n{lesson.kind}{''.join(f' · {tag}' for tag in lesson.tags)}\n\n{lesson.body}"
    for skill in skills.everything(ws):
        if path in {p.resolve() for p in _skill_files(skill.path)}:
            data = _bytes(path)  # read first: what the approval is checked against must be no older than this
            return data.decode("utf-8", "replace") if data is not None and skill_readable(ws, skill) and _bytes(path) == data else None
    return None


def open_to_others(ws: Workspace, path: Path) -> bool:
    return for_others(ws, path) is not None
