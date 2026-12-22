"""What a lesson or skill was good for, by what came of the work that followed it.

Recalling one, or handing it to a worker, proves nothing. A **use** begins when whoever did the work names the lesson and says what
they did with it. What came of it is never taken from their word: it is read from the task's own checks and from what you
accepted (tasks.py), each time somebody asks. Until one of those says so, a use is unsure.

A use belongs to one exact text. Correct a lesson and it starts again, with its history kept under the old text. The same work
counts once, however often it is retried, checked or asked for again. Your own word (`judge`) comes last and only adds: nothing
older is changed or removed. About the whole lesson it counts as one piece of work, on however many days you say it.

It is all in the private task store, which stays on this computer.
"""

from __future__ import annotations

import datetime as dt
import re
import time
from uuid import uuid4

from . import tasks
from .workspace import Workspace

WORKED, FAILED, UNSURE = "worked", "failed", "unsure"
VERDICTS = (WORKED, FAILED)
STALE_DAYS = 180
HOW_CHARS = 300
STATEMENTS = (
    # `how` is empty while the lesson was only given to a worker. `work` stands for what was asked, so asking again isn't new work.
    """CREATE TABLE IF NOT EXISTS lesson_uses (
        id TEXT PRIMARY KEY, item TEXT NOT NULL, version TEXT NOT NULL, task TEXT, attempt TEXT NOT NULL, work TEXT NOT NULL,
        how TEXT, at REAL NOT NULL, UNIQUE (item, version, attempt))""",
    "CREATE INDEX IF NOT EXISTS lesson_uses_by_task ON lesson_uses (task)",
    """CREATE TABLE IF NOT EXISTS lesson_verdicts (
        number INTEGER PRIMARY KEY, use_id TEXT NOT NULL, item TEXT NOT NULL, version TEXT NOT NULL, verdict TEXT NOT NULL,
        whole INTEGER NOT NULL, note TEXT NOT NULL, at REAL NOT NULL)""",  # whole: about the lesson, not about that one use
)
STATES = {
    "never used": "not used yet",
    WORKED: "worked",
    FAILED: "didn't work",
    "mixed": "worked, and also didn't",
    UNSURE: "used, but nothing says if it worked",
    "old text": "worked before its text changed",
    "long ago": f"worked, but more than {STALE_DAYS} days ago",
}
NOT_A_USE = "Only you judge a lesson, never a brain or anything it starts."


class EvidenceError(ValueError):
    pass


def _digest(*parts: str) -> str:
    from .knowledge import _digest as digest

    return digest(*parts)[:16]


def version(ws: Workspace, thing) -> str:
    """Of a lesson's words, or of everything in a skill's folder. Tags and who may read it don't change what it says."""
    from . import knowledge, skills

    if isinstance(thing, skills.Skill):
        return knowledge.skill_item(ws, thing).version[:16]
    return _digest(thing.title, thing.body.strip())


def item_id(thing) -> str:
    from . import skills

    return f"skill:{thing.path.name}" if isinstance(thing, skills.Skill) else f"lesson:{thing.id}"


def _work(goal: str) -> str:
    return _digest(" ".join(re.findall(r"\w+", goal.casefold())))


def _find(ws: Workspace, name: str):
    """The lesson or skill with this id, as it is now, among those you can use."""
    from . import experience, skills

    kind, _, rest = name.partition(":")
    if kind == "skill":
        found = next((s for s in skills.everything(ws) if s.path.name == rest), None)
        if found is None:
            raise EvidenceError(f"No skill named '{rest}'.")
        return found
    return experience.get(ws, rest if kind == "lesson" else name)


# ----------------------------------------------------------------------------- noting it
def _store(ws: Workspace) -> tasks.Tasks:
    store = tasks.Tasks(ws)
    if not store.path.is_file():
        ws.ensure_private_patterns()
        store.root.mkdir(mode=0o700, exist_ok=True)
    return store


def _note(db, item: str, text: str, task: str | None, attempt: str, work: str, how: str | None) -> str:
    db.execute("""INSERT INTO lesson_uses (id, item, version, task, attempt, work, how, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                  ON CONFLICT (item, version, attempt) DO UPDATE SET how = COALESCE(lesson_uses.how, excluded.how)""",
               (uuid4().hex[:8], item, text, task, attempt, work, how, time.time()))
    return db.execute("SELECT id FROM lesson_uses WHERE (item, version, attempt) = (?, ?, ?)", (item, text, attempt)).fetchone()["id"]


def from_worker(ws: Workspace, given: list[tuple[str, str]], named: list[tuple[str, str]], goal: str, task: str = "", attempt: str = "") -> int:
    """After a worker's report. `given`: (item, version) from its brief. `named`: (id, what it did), in its own words. It can only
    name what it was given, now or earlier in the same task. Returns how many uses were noted."""
    from . import handoff

    if not given and not named or not (given or task):
        return 0
    noted = 0
    with _store(ws)._db() as db:
        db.execute("BEGIN IMMEDIATE")
        if task:
            goal = db.execute("SELECT goal FROM tasks WHERE id = ?", (task,)).fetchone()["goal"]
        attempt, work = attempt or f"once:{uuid4().hex[:12]}", _work(goal)
        for item, text in given:
            _note(db, item, text, task or None, attempt, work, None)
        known = dict(given)
        if task:  # it goes on in the same conversation, so its brief isn't said again
            for row in db.execute("SELECT item, version FROM lesson_uses WHERE task = ? ORDER BY at", (task,)).fetchall():
                known.setdefault(row["item"], row["version"])
        for name, how in named:
            item = name if name in known else f"lesson:{name}"
            if item in known:
                _note(db, item, known[item], task or None, attempt, work, handoff.redacted(ws, how, HOW_CHARS) or "named")
                noted += 1
    return noted


def from_chat(ws: Workspace, name: str, how: str, session: str) -> str:
    """The brain you chat with says it followed one. Only you can say what came of it. One chat counts once a day."""
    from . import handoff

    thing, how = _find(ws, name), " ".join(how.split())
    if not how:
        raise EvidenceError("Say in a few words what you did with it.")
    attempt = f"chat:{session or 'terminal'}:{dt.date.today().isoformat()}"
    with _store(ws)._db() as db:
        return _note(db, item_id(thing), version(ws, thing), None, attempt, _digest(attempt), handoff.redacted(ws, how, HOW_CHARS))


def judge(ws: Workspace, target: str, verdict: str, note: str = "") -> str:
    """Your word: on one use by its id, or on the whole lesson by the lesson's id. It outranks what was noted before it."""
    from . import experience, policy

    if policy.from_a_turn():
        raise EvidenceError(NOT_A_USE)
    if verdict not in VERDICTS:
        raise EvidenceError("Say worked or failed.")
    note = experience.scrub(" ".join(str(note).split()))[:HOW_CHARS]
    target = str(target or "").strip()
    store = tasks.Tasks(ws)
    use = None
    if re.fullmatch(r"[0-9a-f]{8}", target) and store.path.is_file():
        with store._db() as db:
            use = db.execute("SELECT * FROM lesson_uses WHERE id = ? AND how IS NOT NULL", (target,)).fetchone()
    if use is None:
        thing = _find(ws, target)
        item, text, attempt = item_id(thing), version(ws, thing), f"you:{dt.date.today().isoformat()}"
    with _store(ws)._db() as db:
        db.execute("BEGIN IMMEDIATE")
        whole = use is None
        if whole:
            identity = _note(db, item, text, None, attempt, _digest(attempt), "you said so")
        else:
            identity, item, text = use["id"], use["item"], use["version"]
        db.execute("INSERT INTO lesson_verdicts (use_id, item, version, verdict, whole, note, at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (identity, item, text, verdict, int(whole), note, time.time()))
    return f"Noted: {'this lesson' if whole else 'that time'} {'worked' if verdict == WORKED else 'did not work'}."


def forget_words(ws: Workspace, item: str, but: set[str] = frozenset()) -> None:
    """You had it forget this lesson. That it was used stays, what was said about it doesn't. `but`: texts of another skill of that name."""
    store = tasks.Tasks(ws)
    if store.path.is_file():
        with store._db() as db:
            others = f"item = ? AND version NOT IN ({','.join('?' * len(but))})"
            db.execute(f"UPDATE lesson_uses SET how = CASE WHEN how IS NULL THEN NULL ELSE '' END WHERE {others}", (item, *but))
            db.execute(f"UPDATE lesson_verdicts SET note = '' WHERE {others}", (item, *but))


# ----------------------------------------------------------------------------- what it adds up to
class Book:
    """All of it, read once for a whole operation."""

    def __init__(self, ws: Workspace):
        self.uses: dict[str, list[dict]] = {}
        self.verdicts: dict[str, list[dict]] = {}
        store = tasks.Tasks(ws)
        if not store.path.is_file():
            return
        with store._db() as db:
            for row in db.execute("SELECT * FROM lesson_verdicts ORDER BY number").fetchall():
                self.verdicts.setdefault(row["item"], []).append(dict(row))
            for row in db.execute("SELECT * FROM lesson_uses ORDER BY at, rowid").fetchall():
                use = {**dict(row), "result": UNSURE, "by": "", "note": "", "superseded": False}
                if use["task"] and use["how"] is not None:
                    use["result"], use["by"] = _came_of(store, db, use["task"], int(use["attempt"]))
                own = [v for v in self.verdicts.get(use["item"], ()) if v["use_id"] == use["id"]]
                if own:
                    use.update(result=own[-1]["verdict"], by="you", note=own[-1]["note"])
                whole = next((v for v in reversed(self.verdicts.get(use["item"], ())) if v["whole"] and v["version"] == use["version"]), None)
                use["superseded"] = bool(whole and use["id"] != whole["use_id"] and use["at"] < whole["at"]
                                         and use["result"] not in (UNSURE, whole["verdict"]))
                self.uses.setdefault(use["item"], []).append(use)


def _came_of(store: tasks.Tasks, db, task: str, attempt: int) -> tuple[str, str]:
    """(result, who says so) of one attempt at a tracked task."""
    run = db.execute("SELECT state FROM runs WHERE number = ?", (attempt,)).fetchone()
    checks = store._checks(db, task, attempt)
    if any(check["outcome"] == "failed" for check in checks):
        return FAILED, "its check"
    if run and run["state"] == "completed" and checks and all(check["outcome"] == "passed" for check in checks):
        return WORKED, "its check"
    if db.execute("SELECT 1 FROM work_events WHERE task = ? AND attempt = ? AND state = 'accepted'", (task, attempt)).fetchone():
        return WORKED, "you accepted the result"
    return UNSURE, ""


def _by_work(rows: list[dict]) -> dict[str, dict]:
    """The last attempt that says something speaks for its work."""
    found: dict[str, dict] = {}
    for row in rows:
        if row["how"] is None or row["superseded"]:
            continue
        work = "you" if row["attempt"].startswith("you:") else row["work"]  # your word about the whole lesson is no new work
        last = found.get(work)
        if last is None or row["result"] != UNSURE or last["result"] == UNSURE:
            found[work] = row
    return found


def confirmed(ws: Workspace) -> dict[str, int]:
    """How much separate work each lesson and skill helped, over all its texts, also when it is gone by now."""
    book = Book(ws)
    return {item: count for item, rows in book.uses.items() if (count := sum(1 for r in _by_work(rows).values() if r["result"] == WORKED))}


def standing(ws: Workspace, thing, book: Book | None = None) -> dict:
    """How this lesson or skill has done, as it is written now, and everything ever noted about it, newest first."""
    book, item, text = book or Book(ws), item_id(thing), version(ws, thing)
    rows = book.uses.get(item, [])
    verdicts = book.verdicts.get(item, [])
    uses = [{key: row[key] for key in ("id", "task", "attempt", "how", "version", "at", "result", "by", "note", "superseded")}
            | {"current": row["version"] == text} for row in rows if row["how"] is not None]
    by_work = _by_work([row for row in rows if row["version"] == text])
    found = {result: [r for r in by_work.values() if r["result"] == result] for result in (WORKED, FAILED, UNSURE)}
    good, bad = found[WORKED], found[FAILED]
    if good and bad:
        state = "mixed"
    elif good:
        recent = max([r["at"] for r in good] + [v["at"] for v in verdicts if v["verdict"] == WORKED and v["version"] == text])
        state = "long ago" if time.time() - recent > STALE_DAYS * 86400 else WORKED
    elif bad:
        state = FAILED
    elif found[UNSURE]:
        state = UNSURE
    else:
        state = "old text" if any(r["result"] == WORKED for r in rows) else "never used"
    words = STATES[state]
    if good:
        words += f" · {len(good)} confirmed"
    if bad:
        words += f" · {len(bad)} failed"
    return {"item": item, "version": text, "state": state, "words": words, "verified": len(good), "failed": len(bad),
            "unsure": len(found[UNSURE]), "given": sum(1 for r in rows if r["how"] is None), "uses": uses[::-1],
            "verdicts": [{key: v[key] for key in ("verdict", "note", "at", "version", "whole")} for v in reversed(verdicts)],
            "works": sorted((r["at"], r["task"] or "") for r in good)}


def caution(ws: Workspace, thing, book: Book | None = None) -> str:
    """What to add when a lesson is brought up, so that one which failed isn't followed blindly."""
    return {FAILED: "it did not work last time", "mixed": "it didn't always work"}.get(standing(ws, thing, book)["state"], "")


def report(ws: Workspace, name: str = "") -> str:
    """In words, for `mishmish experience evidence`."""
    from . import experience
    from .safety import printable

    book = Book(ws)
    if not name:
        rows = [(lesson, standing(ws, lesson, book)) for lesson in experience.all_lessons(ws)]
        rows = [row for row in rows if row[1]["state"] != "never used"]
        if not rows:
            return "No lesson has been followed in finished work yet. Being recalled doesn't count."
        rows.sort(key=lambda row: (-row[1]["verified"], row[1]["failed"], row[0].id))
        return "\n".join(f"  {printable(lesson.title)}\n      {found['words']} · {lesson.id}" for lesson, found in rows)
    thing = _find(ws, name)
    found = standing(ws, thing, book)
    lines = [f"{printable(getattr(thing, 'title', '') or thing.name)}: {found['words']}",
             f"Given to workers who didn't say they used it: {found['given']}"]
    for use in found["uses"]:
        when = time.strftime("%Y-%m-%d", time.localtime(use["at"]))
        where = f"task {use['task']}, attempt {use['attempt']}" if use["task"] else use["attempt"].split(":")[0].replace("you", "your word").replace("once", "one-off work")
        marks = ("" if use["current"] else " · an earlier text") + (" · you corrected this later" if use["superseded"] else "")
        lines.append(f"  {use['id']} · {when} · {use['result']}" + (f" ({use['by']})" if use["by"] else "") + f" · {where}{marks}"
                     f"\n      {printable(use['how'] or '(forgotten)')}" + (f"\n      You: {printable(use['note'])}" if use["note"] else ""))
    lines.append("Correct it: mishmish experience worked|failed ID [why]")
    return "\n".join(lines)
