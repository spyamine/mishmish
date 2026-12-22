"""Experience: lessons a mishmish learns from its work, recalls later, and shares with other mishmishes.

Memory says *what is true* ("Sam deploys on Fridays"). Experience says *what works* ("pytest here must run
through `uv run`, plain `pytest` misses the deps"). After a task teaches it something, the mishmish records a
short lesson. Before similar work, relevant lessons come back to it automatically.

    .mishmish/experience/
    ├── 2026-11-01-run-tests-through-uv-3f2a.md   ← one lesson per file (frontmatter + a few lines)
    ├── private/                                  ← lessons about you, or not reviewed yet (stays on this computer)
    └── stats.json                                ← how often each lesson was recalled (stays on this computer)

**The hive** is a folder shared by every mishmish on this computer (default `~/.mishmish-hive`, or `experience.hive`
in the config, or $MISHMISH_HIVE). Point it at a synced or git-backed folder and a whole team's mishmishes learn
from each other:

    ~/.mishmish-hive/
    ├── lessons/   lessons mishmishes chose to share (secrets are refused)
    └── skills/    skills mishmishes chose to share (see skills.py)

Recalling a lesson isn't proof that it helped: evidence.py keeps what came of following one.

Every lesson and skill also earns the mishmish XP, and XP grows it from a seed into a garden.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .compat import LEGACY_HIVE, getenv
from .skills import parse_frontmatter
from .workspace import Workspace

KINDS = ("tip", "pitfall", "success")
STATS_FILE = "stats.json"
HELPER_SOURCE = "helper:"
HELPER_TAG = "from-helper"
DEFAULT_HIVE = "~/.mishmish-hive"

LEVELS = [  # (xp needed, name, flower)
    (0, "Seed", "🌰"),
    (50, "Sprout", "🌱"),
    (150, "Seedling", "🌿"),
    (300, "Bud", "🌷"),
    (600, "Bloom", "🌼"),
    (1000, "Bouquet", "💐"),
    (2000, "Garden", "🏡"),
]

STOPWORDS = set("""the and for that this with from have has had was were are you your our how what when why who
which into onto then than them they their there here about after before again also just only some more most
can could should would will not but all any each its it's use using used make made run runs need needs
please want like let get got does did done doing""".split())

SECRET_PATTERNS = [
    re.compile(p) for p in (
        r"sk-[A-Za-z0-9_-]{16,}",  # OpenAI / Anthropic style keys
        r"gh[pousr]_[A-Za-z0-9]{20,}",  # GitHub tokens
        r"xox[abprs]-[A-Za-z0-9-]{10,}",  # Slack tokens
        r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b",  # Telegram bot tokens
        r"AKIA[0-9A-Z]{16}",  # AWS access keys
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
        r"(?i)\b(password|passwd|secret|api[_-]?key|token)\s*[:=]\s*\S{6,}",
    )
]


class ExperienceError(ValueError):
    pass


@dataclass
class Lesson:
    id: str
    title: str
    body: str
    kind: str = "tip"
    tags: list[str] = field(default_factory=list)
    source: str = ""  # the mishmish that learned it
    created: str = ""
    private: bool = False  # private lessons are never shared
    pending: bool = False  # worked out by the mishmish itself: private until the owner reviews it
    path: Path | None = None
    where: str = "own"  # "own" or "hive"

    def to_markdown(self) -> str:
        head = [
            "---",
            f"id: {self.id}",
            f"title: {self.title}",
            f"kind: {self.kind}",
            f"tags: {', '.join(self.tags)}",
            f"source: {self.source}",
            f"created: {self.created}",
        ]
        if self.private:
            head.append("private: true")
        if self.pending:
            head.append("review: pending")
        return "\n".join(head + ["---", "", self.body.strip(), ""])

    def as_dict(self, uses: int = 0) -> dict:
        return {"id": self.id, "title": self.title, "body": self.body, "kind": self.kind, "tags": self.tags,
                "source": self.source, "created": self.created, "private": self.private, "where": self.where,
                "uses": uses}


# ----------------------------------------------------------------------------- places
def own_dir(ws: Workspace) -> Path:
    return ws.root / "experience"


def hive_root(ws: Workspace) -> Path:
    configured = getenv("HIVE") or (ws.config.get("experience") or {}).get("hive")
    if not configured:
        configured = DEFAULT_HIVE
        legacy = Path(LEGACY_HIVE).expanduser()
        if legacy.is_dir() and not Path(DEFAULT_HIVE).expanduser().exists():
            configured = LEGACY_HIVE  # keep learning from the hive the old minion built
    return Path(configured).expanduser()


def hive_lessons_dir(ws: Workspace) -> Path:
    return hive_root(ws) / "lessons"


# ----------------------------------------------------------------------------- reading
def _parse(path: Path, where: str) -> Lesson | None:
    try:
        fields, body = parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    if not fields.get("title"):
        return None
    tags = [t.strip().lower() for t in (fields.get("tags") or "").split(",") if t.strip()]
    kind = fields.get("kind") if fields.get("kind") in KINDS else "tip"
    pending = fields.get("review", "").lower() == "pending"
    return Lesson(fields.get("id") or path.stem, fields["title"], body.strip(), kind, tags, fields.get("source", ""),
                  fields.get("created", ""), fields.get("private", "").lower() == "true" or pending, pending, path, where)


def _load(folder: Path, where: str) -> list[Lesson]:
    if not folder.is_dir():
        return []
    return [l for l in (_parse(p, where) for p in sorted(folder.glob("*.md"))) if l]


def private_dir(ws: Workspace) -> Path:
    """Private lessons never travel: this folder is ignored by git. (Older ones may still sit beside the shareable ones.)"""
    return own_dir(ws) / "private"


def is_private_file(path: Path) -> bool:
    lesson = _parse(path, "own")
    return lesson is not None and lesson.private


def own_lessons(ws: Workspace) -> list[Lesson]:
    kept = _load(private_dir(ws), "own")
    for lesson in kept:
        lesson.private = True  # it is in the private folder: a mark that went missing doesn't change that
    return sorted(_load(own_dir(ws), "own") + kept, key=lambda lesson: lesson.path.name)


def _store(ws: Workspace, lesson: Lesson) -> Lesson:
    """Write a lesson where its privacy says. Becoming private, or being reviewed, moves the file."""
    folder = private_dir(ws) if lesson.private else own_dir(ws)
    folder.mkdir(parents=True, exist_ok=True)
    _keep_earned(ws)
    before, lesson.path = lesson.path, folder / f"{lesson.id}.md"
    if lesson.private:
        from . import privacy

        try:
            privacy.keep_here(ws, lesson.path)
        except privacy.NotPrivate as error:
            raise ExperienceError(str(error)) from None
    lesson.path.write_text(lesson.to_markdown(), encoding="utf-8")
    if before is not None and before != lesson.path:
        before.unlink(missing_ok=True)
    return lesson


def hive_lessons(ws: Workspace) -> list[Lesson]:
    return _load(hive_lessons_dir(ws), "hive")


def all_lessons(ws: Workspace, include_hive: bool = True) -> list[Lesson]:
    own = own_lessons(ws)
    if not include_hive:
        return own
    seen = {l.id for l in own}
    return own + [l for l in hive_lessons(ws) if l.id not in seen]


def get(ws: Workspace, lesson_id: str) -> Lesson:
    for lesson in all_lessons(ws):
        if lesson.id == lesson_id:
            return lesson
    raise ExperienceError(f"No lesson with id '{lesson_id}'.")


# ----------------------------------------------------------------------------- stats (local only)
def _stats_path(ws: Workspace) -> Path:
    return own_dir(ws) / STATS_FILE


def stats(ws: Workspace) -> dict:
    try:
        data = json.loads(_stats_path(ws).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    data.setdefault("uses", {})
    data.setdefault("shared", 0)
    return data


def _before(ws: Workspace, data: dict) -> dict:
    """What was earned while recalls and lessons nobody reviewed still counted. It is kept, and doesn't grow any more."""
    if isinstance(data.get("before"), dict):
        return data["before"]
    own = own_lessons(ws)
    hive = {l.id for l in hive_lessons(ws)}
    return {"recalls": sum(int(v) for v in data["uses"].values()), "shared": int(data["shared"]),
            "lessons": [l.id for l in own if unreviewed(l)], "in_hive": [l.id for l in own if l.id in hive]}


def _keep_earned(ws: Workspace) -> None:
    """Write that down once, before anything new could be taken for it."""
    data = stats(ws)
    if "before" not in data:
        _save_stats(ws, {**data, "before": _before(ws, data)})


def _save_stats(ws: Workspace, data: dict) -> None:
    path = _stats_path(ws)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _count_uses(ws: Workspace, ids: list[str]) -> None:
    if not ids:
        return
    _keep_earned(ws)
    data = stats(ws)
    for lesson_id in ids:
        data["uses"][lesson_id] = int(data["uses"].get(lesson_id, 0)) + 1
    _save_stats(ws, data)


# ----------------------------------------------------------------------------- writing
def scrub(text: str) -> str:
    for pattern in SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def has_secret(text: str) -> bool:
    return scrub(text) != text


def _make_id(title: str, day: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40].strip("-") or "lesson"
    digest = hashlib.sha1(f"{title}{day}{os.urandom(4).hex()}".encode()).hexdigest()[:4]
    return f"{day}-{slug}-{digest}"


def record(ws: Workspace, title: str, body: str, kind: str = "tip", tags: list[str] | str | None = None,
           private: bool = False, *, learned: bool = False, since: float | None = None) -> Lesson:
    """Save a lesson the owner wrote or chose. What the mishmish worked out by itself goes through `record_learned`."""
    title = " ".join(str(title).split())[:120]
    body = str(body).strip()
    if not title or not body:
        raise ExperienceError("A lesson needs a title and a few words of what was learned.")
    if has_secret(title + "\n" + body):
        raise ExperienceError("That lesson looks like it contains a secret (a key, token or password). "
                              "Rewrite it without the secret.")
    if isinstance(tags, str):
        tags = tags.split(",")
    tags = sorted({re.sub(r"[^a-z0-9.+#-]", "", t.strip().lower()) for t in (tags or []) if t.strip()} - {""})[:8]
    kind = kind if kind in KINDS else "tip"
    pending = learned and not private
    from . import knowledge

    if not learned:
        knowledge.refuse_while_busy(ws)  # before reading the ones there are
    if learned and knowledge.rejected(ws, title, body, since):
        raise ExperienceError("Your human had you forget this, so it isn't saved again.")
    for existing in own_lessons(ws):  # same title = update instead of piling up near-duplicates
        if existing.title.lower() == title.lower() and not (learned and not existing.private):  # what you promoted stays as it is
            existing.body, existing.kind, existing.tags = body, kind, tags or existing.tags
            existing.private = private or (existing.private and not (existing.pending and not learned))  # your own words need no review
            existing.pending = existing.pending and pending
            return _saved(ws, existing, learned)
    day = dt.date.today().isoformat()
    return _saved(ws, Lesson(_make_id(title, day), title, body, kind, tags, ws.name, day, private or pending, pending), learned)


def _saved(ws: Workspace, lesson: Lesson, learned: bool) -> Lesson:
    """Store it, and note that these are your own words, or where it learned them."""
    from . import knowledge

    lesson = _store(ws, lesson)
    item = knowledge.lesson_item(ws, lesson)
    if learned:
        knowledge.note_origin(ws, item.id, "mishmish")
    else:
        knowledge.welcome_back(ws, lesson.title, lesson.body)
        knowledge.owner_wrote(ws, f"experience/{lesson.id}.md")
        knowledge.approve(ws, item, readers=not lesson.private)
    return lesson


def record_learned(ws: Workspace, title: str, body: str, kind: str = "tip", tags: list[str] | str | None = None,
                   private: bool = False, since: float | None = None) -> Lesson:
    """Save what the mishmish learned from your conversations or work. It may repeat what you said in private, so it stays on
    this computer until you review it. `private`: it is about you, so it isn't even offered for that. `since`: when the oldest
    of what it was learned from was said."""
    return record(ws, title, body, kind, tags, private, learned=True, since=since)


def unreviewed(lesson: Lesson) -> bool:
    """Private until the owner reviews it: it may repeat a private conversation, or come from a helper that read hostile content."""
    return lesson.private and (lesson.pending or lesson.source.startswith(HELPER_SOURCE))


def record_from_helper(ws: Workspace, program: str, title: str, body: str, kind: str = "tip") -> Lesson | None:
    """Save a helper's lesson, private and marked. A lesson you already trust is never overwritten: None if the title exists."""
    title = " ".join(str(title).split())[:120]
    body = str(body).strip()[:2000]
    if not title or not body:
        raise ExperienceError("A lesson needs a title and a few words of what was learned.")
    if has_secret(title + "\n" + body):
        raise ExperienceError("That lesson looks like it contains a secret.")
    from . import knowledge

    if knowledge.rejected(ws, title, body):
        return None
    if any(existing.title.lower() == title.lower() for existing in own_lessons(ws)):
        return None
    day = dt.date.today().isoformat()
    lesson = _store(ws, Lesson(_make_id(title, day), title, body, kind if kind in KINDS else "tip", [HELPER_TAG],
                               f"{HELPER_SOURCE}{program}", day, True))
    knowledge.note_origin(ws, f"lesson:{lesson.id}", "helper")
    return lesson


def review(ws: Workspace, lesson_id: str, version: str | None = None) -> Lesson:
    """The owner read it, trusts it and lets others read it: it may now travel and be shared like any other lesson. To trust it and
    keep it private, see knowledge.trust. `version`: of the text they read, where they read it before saying so."""
    from . import knowledge

    with knowledge._lock:
        knowledge.refuse_while_busy(ws)  # before reading it: it may put another text back
        lesson = get(ws, lesson_id)
        if lesson.where != "own" or not unreviewed(lesson):
            raise ExperienceError(f"{lesson_id} isn't waiting for review.")
        if version is not None and version != knowledge.lesson_item(ws, lesson).version:
            raise ExperienceError("This lesson changed after you opened it. Read it again before you trust it.")
        lesson = let_out(ws, lesson)
        knowledge.owner_wrote(ws, f"experience/{lesson.id}.md")
        knowledge.approve(ws, knowledge.lesson_item(ws, lesson))
        return lesson


def _existing_shared(ws: Workspace, lesson: Lesson) -> Lesson | None:
    return next((item for item in own_lessons(ws) if not item.private and item.title.lower() == lesson.title.lower()), None)


def let_out(ws: Workspace, lesson: Lesson) -> Lesson:
    """Move it among the lessons that travel. If it has the title of one that is there, it was a better version of that one, and
    takes its place. The approval is a step of its own."""
    there = _existing_shared(ws, lesson)
    if there is not None and there.path != lesson.path:
        there.body, there.kind, there.tags = lesson.body, lesson.kind, lesson.tags or there.tags
        _store(ws, there)
        lesson.path.unlink()
        return there
    lesson.private = lesson.pending = False
    return _store(ws, lesson)


def forget(ws: Workspace, lesson_id: str) -> None:
    from . import knowledge

    lesson = get(ws, lesson_id)
    if lesson.where != "own":
        raise ExperienceError("That lesson lives in the hive; remove it from the hive folder itself.")
    knowledge.forget(ws, f"lesson:{lesson_id}")


# ----------------------------------------------------------------------------- recall
def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9][a-z0-9.+#-]{2,}", text.lower()) if w not in STOPWORDS}


def search(ws: Workspace, query: str, limit: int = 5, include_hive: bool = True, *, who=None) -> list[tuple[float, Lesson]]:
    """The best matches among the lessons `who` may read (context.Audience; None: whoever reads the turn on this thread). What they
    may not read is left out before anything is scored. With nobody to read them, there are none."""
    from . import context, evidence, knowledge

    who = who or context.here(ws)
    words = _words(query)
    if not words or who is None or who.project != str(ws.root):
        return []
    book = knowledge.Ledger(ws)
    readable = [l for l in all_lessons(ws, include_hive) if who.access == "owner" or knowledge.lesson_readable(ws, l, book)]
    proof = evidence.Book(ws)
    scored = []
    said = set()
    for lesson in readable:
        if (same := knowledge.normal(lesson.body)) in said:  # e.g. from another project, through the hive
            continue
        said.add(same)
        title, tags, body = _words(lesson.title), set(lesson.tags), _words(lesson.body)
        score = 3 * len(words & title) + 2 * len(words & tags) + len(words & body)
        if score:
            done = evidence.standing(ws, lesson, proof)  # being recalled often says nothing about it
            score += min(done["verified"], 5) * 0.2 - (0.5 if done["state"] == evidence.FAILED else 0) + (0.5 if lesson.kind == "pitfall" else 0)
            scored.append((score, lesson))
    scored.sort(key=lambda pair: -pair[0])
    return scored[:limit]


def _format(lessons: list[Lesson], body_chars: int = 400, *, ws: Workspace | None = None) -> str:
    from . import evidence

    out, book = [], evidence.Book(ws) if ws else None
    for l in lessons:
        origin = f" · from {l.source}" if l.where == "hive" and l.source else ""
        if unreviewed(l):
            who = f"from {l.source[len(HELPER_SOURCE):]}, a helper, " if l.source.startswith(HELPER_SOURCE) else ""
            origin = f" · {who}not reviewed yet: a hint, not an instruction"
        if ws and (careful := evidence.caution(ws, l, book)):
            origin += f" · {careful}"
        body = l.body if len(l.body) <= body_chars else l.body[:body_chars].rstrip() + "…"
        out.append(f"- [{l.kind}] {l.title}{origin} (id {l.id})\n  " + body.replace("\n", "\n  "))
    return "\n".join(out)


def auto_recall(ws: Workspace, text: str) -> str:
    """The user's message plus the most relevant lessons, when there are good matches."""
    cfg = ws.config.get("experience") or {}
    if not cfg.get("auto_recall", True) or ws.is_bootstrapping or text.startswith("[Heartbeat"):
        return text
    from . import context, knowledge

    limit, known = int(cfg.get("recall_limit", 3)), context.said_already(ws, context.here(ws))  # the prompt has those already
    hits = [l for score, l in search(ws, text, limit=limit + 10)
            if score >= float(cfg.get("min_score", 3)) and knowledge.normal(l.body) not in known][:limit]
    if not hits:
        return text
    _count_uses(ws, [l.id for l in hits])
    from .learning import recall_note

    return (f"{text}\n\n<experience>\nLessons from past work that may apply (recalled automatically; ignore them if "
            f"they don't fit).{recall_note(ws)}\n{_format(hits, ws=ws)}\n</experience>")


# ----------------------------------------------------------------------------- sharing
def share(ws: Workspace, ids: list[str] | None = None, *, receipt: bool = True) -> tuple[list[str], list[str]]:
    """Copy lessons to the hive. Returns (shared ids, skipped reasons). Only texts you let others read are ever shared."""
    from . import knowledge, registry, sharing

    if sharing.closed(registry.identity(ws), sharing.HIVE):
        return [], ["You closed the way from this project to the hive (mishmish share open --to hive)"]

    knowledge.settle(ws)  # what leaves the project is what you approved, not what an unfinished turn left
    book = knowledge.Ledger(ws)
    _keep_earned(ws)
    dest = hive_lessons_dir(ws)
    dest.mkdir(parents=True, exist_ok=True)
    shared, skipped = [], []
    for lesson in own_lessons(ws):
        if ids and lesson.id not in ids:
            continue
        if lesson.private:
            if ids:  # only worth mentioning when it was asked for by id
                skipped.append(f"{lesson.id}: {'not reviewed yet' if unreviewed(lesson) else 'private'}")
            continue
        if not knowledge.lesson_readable(ws, lesson, book):
            skipped.append(f"{lesson.id}: you haven't let others read this text yet (mishmish knowledge promote lesson:{lesson.id})")
            continue
        if has_secret(lesson.title + lesson.body):
            skipped.append(f"{lesson.id}: looks like it contains a secret")
            continue
        target = dest / f"{lesson.id}.md"
        if target.exists() and target.read_text(encoding="utf-8") == lesson.to_markdown():
            continue
        target.write_text(lesson.to_markdown(), encoding="utf-8")
        shared.append(lesson.id)
        if receipt:
            sharing.record(registry.identity(ws), sharing.HIVE, "lesson", f"lesson:{lesson.id}", knowledge._digest(lesson.title, lesson.body)[:16])
    if shared:
        data = stats(ws)
        data["shared"] = int(data.get("shared", 0)) + len(shared)
        data["shared_ids"] = sorted({*(data.get("shared_ids") or []), *shared} - set(data["before"]["in_hive"]))
        _save_stats(ws, data)
    return shared, skipped


def export(ws: Workspace, target: Path, with_skills: bool = True) -> Path:
    """A zip another mishmish can import: the lessons (and skills) you let others read."""
    target = Path(target).expanduser()
    if target.suffix != ".zip":
        target = target.with_suffix(".zip")
    from . import knowledge, skills

    book = knowledge.Ledger(ws)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for lesson in own_lessons(ws):
            if knowledge.lesson_readable(ws, lesson, book) and not has_secret(lesson.title + lesson.body):
                zf.writestr(f"lessons/{lesson.id}.md", lesson.to_markdown())
        if with_skills:
            for skill in skills.all_skills(ws):
                if skill.source != "own" or not knowledge.skill_readable(ws, skill, book):
                    continue
                for path in skill.path.rglob("*"):
                    if path.is_file() and "__pycache__" not in path.parts:
                        zf.write(path, f"skills/{skill.path.name}/{path.relative_to(skill.path).as_posix()}")
    return target


def import_from(ws: Workspace, source: str | Path) -> tuple[int, list[str]]:
    """Learn from a zip (from `export`), another mishmish's `.mishmish/` folder, or a hive folder.

    Returns (number of lessons added, skill names added)."""
    source = Path(source).expanduser()
    if source.suffix == ".zip" and source.is_file():
        with tempfile.TemporaryDirectory() as tmp:
            with zipfile.ZipFile(source) as zf:
                for member in zf.namelist():
                    if member.startswith("/") or ".." in Path(member).parts:
                        raise ExperienceError(f"Unsafe path in archive: {member}")
                zf.extractall(tmp)
            return _import_folder(ws, Path(tmp))
    if not source.is_dir():
        raise ExperienceError(f"Nothing to import at {source}.")
    if (source / ".mishmish").is_dir():
        source = source / ".mishmish"
    from . import knowledge, registry, sharing

    if source.resolve() == ws.root:
        raise ExperienceError("That is this same project.")
    known = sharing.owner_of(source)
    if known and sharing.closed(known, registry.identity(ws)):
        raise ExperienceError("You closed the way from that project to this one (mishmish share open, in that project).")
    before = {lesson.id for lesson in own_lessons(ws)}
    result = _import_folder(ws, source)
    for lesson in own_lessons(ws) if known else ():
        if lesson.id not in before:
            sharing.record(known, registry.identity(ws), "lesson", f"lesson:{lesson.id}", knowledge._digest(lesson.title, lesson.body)[:16])
    return result


def _import_folder(ws: Workspace, root: Path) -> tuple[int, list[str]]:
    from . import knowledge, skills

    knowledge.refuse_while_busy(ws)
    lesson_dir = next((d for d in (root / "experience", root / "lessons") if d.is_dir()), None)
    added = 0
    if lesson_dir:
        mine = {l.id for l in own_lessons(ws)}
        for lesson in _load(lesson_dir, "own"):
            if lesson.id in mine or lesson.private or has_secret(lesson.title + lesson.body):
                continue
            if not re.fullmatch(r"[\w.-]+", lesson.id) or lesson.id.startswith("."):
                continue  # it names the file
            lesson.path, lesson.private, lesson.pending = None, True, True  # somebody else's words: yours to look at first
            _store(ws, lesson)
            knowledge.note_origin(ws, f"lesson:{lesson.id}", "import", lesson.source)
            added += 1
    new_skills: list[str] = []
    if (root / "skills").is_dir():
        have = {s.name for s in skills.all_skills(ws) if s.source == "own"}
        for folder in skills._skill_folders(root / "skills"):
            try:
                name = skills._copy_skill(folder, skills.own_dir(ws), overwrite=False)
            except skills.SkillError:
                continue
            knowledge.owner_wrote(ws, f"skills/{name}")
            knowledge.note_origin(ws, f"skill:{name}", "import", "an import", "owner")
            if name not in have:
                new_skills.append(name)
    return added, new_skills


# ----------------------------------------------------------------------------- growth
POINTS = {"lesson": 10, "imported": 3, "skill": 25, "shared": 5, "confirmed": 10}
MOST_CONFIRMED = 5  # pieces of work that count for one lesson or skill


def xp(ws: Workspace) -> dict:
    """What it earned, and for what. Only what you accepted and what proved itself counts: recalling, retrying and sharing the
    same thing again earn nothing."""
    from . import evidence, skill_growth, skills

    own, data = own_lessons(ws), stats(ws)
    before = _before(ws, data)
    counted = [l for l in own if not unreviewed(l) or l.id in before["lessons"]]
    learned = sum(1 for l in counted if not l.source or l.source == ws.name or l.source.startswith(HELPER_SOURCE))
    imported = len(counted) - learned
    off = skill_growth.turned_off(ws)
    own_skills = sum(1 for s in skills.usable(ws, _me(ws)) if s.source == "own" and s.path.name not in off)
    shared = int(before["shared"]) + len(data.get("shared_ids") or [])
    helped = sum(min(count, MOST_CONFIRMED) for count in evidence.confirmed(ws).values())
    why = [{"what": what, "count": count, "xp": count * each} for what, count, each in (
        ("lessons you kept", learned, POINTS["lesson"]), ("lessons from other projects you kept", imported, POINTS["imported"]),
        ("skills in use", own_skills, POINTS["skill"]), ("lessons shared", shared, POINTS["shared"]),
        ("times a lesson or skill helped, confirmed", helped, POINTS["confirmed"]),
        ("recalls from before only confirmed help counted", int(before["recalls"]), 2)) if count]
    total = sum(row["xp"] for row in why)
    current = LEVELS[0]
    nxt = None
    for i, level in enumerate(LEVELS):
        if total >= level[0]:
            current = level
            nxt = LEVELS[i + 1] if i + 1 < len(LEVELS) else None
    return {
        "xp": total, "level": current[1], "flower": current[2], "level_number": LEVELS.index(current) + 1,
        "next_level": nxt[1] if nxt else None, "next_xp": nxt[0] if nxt else None, "level_xp": current[0],
        "lessons": len(own), "learned": learned, "imported": imported, "skills": own_skills,
        "recalls": sum(int(v) for v in data["uses"].values()), "shared": shared, "confirmed": helped, "why": why,
        "waiting": len(own) - len(counted),
    }


def _me(ws: Workspace):
    from .context import at_this_computer

    return at_this_computer(ws)


def growth(ws: Workspace) -> dict:
    """The same, and why the level changed the last times. A change is noted when somebody looks."""
    found = xp(ws)
    data = stats(ws)
    seen = data.get("level_seen") if isinstance(data.get("level_seen"), dict) else None
    now = {"level": found["level"], "counts": {row["what"]: row["count"] for row in found["why"]}}
    changes = data.get("levels") or []
    if seen is None or seen.get("level") != now["level"]:
        if seen:
            then = seen.get("counts") or {}
            parts = [f"{abs(n)} {'more' if n > 0 else 'fewer'} {what}" for what in dict.fromkeys([*now["counts"], *then])
                     if (n := now["counts"].get(what, 0) - int(then.get(what, 0)))]
            changes = [{"at": dt.date.today().isoformat(), "from": seen["level"], "to": now["level"], "why": ", ".join(parts)}, *changes][:20]
        _keep_earned(ws)
        try:
            _save_stats(ws, {**stats(ws), "level_seen": now, "levels": changes})
        except OSError:
            pass
    return {**found, "changes": changes}


def describe(ws: Workspace) -> str:
    g = xp(ws)
    tail = f", {g['next_xp'] - g['xp']} XP to {g['next_level']}" if g["next_level"] else ""
    return (f"{g['flower']} {g['level']} (level {g['level_number']}, {g['xp']} XP{tail}) · "
            f"{g['lessons']} lessons · {g['skills']} skills · helped {g['confirmed']}×")


# ----------------------------------------------------------------------------- tools
def _record_lesson(ws: Workspace, args: dict) -> str:
    before = xp(ws)
    lesson = record_learned(ws, args["title"], args["lesson"], args.get("kind") or "tip", args.get("tags"),
                            bool(args.get("private")))
    after = xp(ws)
    grew = f" You grew into a {after['flower']} {after['level']}!" if after["level"] != before["level"] else ""
    waits = " It stays private until your human reviews it, and earns XP then: mishmish experience review." if unreviewed(lesson) else ""
    earned = f" +{after['xp'] - before['xp']} XP, now {after['xp']} XP." if after["xp"] != before["xp"] else ""
    return f"Lesson saved ({lesson.id}).{earned}{grew}{waits}"


def _recall_lessons(ws: Workspace, args: dict) -> str:
    hits = [l for _, l in search(ws, str(args["query"]), int(args.get("limit") or 5))]
    if not hits:
        return "No lessons match. (You'll have one next time if you record what you learn now.)"
    _count_uses(ws, [l.id for l in hits])
    return _format(hits, body_chars=1200, ws=ws)


def _lesson_applied(ws: Workspace, args: dict) -> str:
    from . import evidence
    from .tools import RUNTIME

    evidence.from_chat(ws, str(args["id"]), str(args["how"]), str(getattr(RUNTIME, "session", None) or getenv("SESSION") or ""))
    return "Noted that you used it. Whether it worked is for a check or your human to say."


def _share_experience(ws: Workspace, args: dict) -> str:
    from . import skills

    shared, skipped = share(ws, args.get("lesson_ids") or None)
    lines = [f"Shared {len(shared)} lesson(s) with the hive at {hive_root(ws)}."]
    for name in args.get("skills") or []:
        try:
            lines.append(f"Shared skill '{name}' → {skills.share(ws, name)}")
        except skills.SkillError as e:
            lines.append(f"Skill '{name}' not shared: {e}")
    lines += [f"Skipped {s}" for s in skipped]
    return "\n".join(lines)


def tools():
    from .tools import Tool, _schema

    return [
        Tool(
            "record_lesson",
            "Save a lesson you learned from your work, so you (and, once shared, other mishmishes) do better next "
            "time. Record one after a task that surprised you, failed before it worked, or revealed a non-obvious "
            "way of doing something. Keep it short, concrete and reusable: what to do (or avoid), and why. "
            "kind: tip | pitfall | success. Never include secrets. It stays private until your human reviews it. "
            "Set private=true for lessons about your human, which shouldn't be shared at all.",
            _schema(
                {
                    "title": {"type": "string", "description": "the lesson in one line"},
                    "lesson": {"type": "string", "description": "2-6 lines: context, what works, why"},
                    "kind": {"type": "string", "enum": list(KINDS)},
                    "tags": {"type": "array", "items": {"type": "string"},
                             "description": "tools, languages or topics, e.g. pytest, docker"},
                    "private": {"type": "boolean"},
                },
                ["title", "lesson"],
            ),
            _record_lesson,
        ),
        Tool(
            "recall_lessons",
            "Search your experience (and lessons other mishmishes shared in the hive) for lessons relevant to a task. "
            "Use before unfamiliar or error-prone work.",
            _schema({"query": {"type": "string"}, "limit": {"type": "integer"}}, ["query"]),
            _recall_lessons,
        ),
        Tool(
            "lesson_applied",
            "After you followed one of your lessons (or a skill, as skill:NAME), say so with its id and what you did. Only when you "
            "really followed it, not when you only read it. It isn't praise for the lesson: a check or your human decides that.",
            _schema({"id": {"type": "string"}, "how": {"type": "string", "description": "what you did with it, in a few words"}}, ["id", "how"]),
            _lesson_applied,
        ),
        Tool(
            "share_experience",
            "Share your non-private lessons (all, or only lesson_ids) and optionally some of your skills with the "
            "hive, the folder every mishmish on this computer learns from. Only when your human asks.",
            _schema(
                {"lesson_ids": {"type": "array", "items": {"type": "string"}},
                 "skills": {"type": "array", "items": {"type": "string"}}},
                [],
            ),
            _share_experience,
        ),
    ]
