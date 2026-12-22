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
import re
import shutil
import time
from pathlib import Path

from . import gitsetup, privacy
# This module is the one the rest of mishmish uses. The catalog and the guard are its parts, and nobody else imports them.
from .knowledge_catalog import (  # noqa: F401
    BIRTH, DISCOVERY, EACH, FORGOTTEN, IDENTITY_FILES, LEDGER, ORIGINS, OWNER, PORTABLE_FILES, PROJECT, PROPOSED, PROPOSED_SKILLS, QUARANTINED, SKILL_VERSIONS,
    REVIEWED, SOURCES, UNDO, UNMARKED, UNREVIEWED, VIEWS, Block, Item, KnowledgeError, Ledger, Source, _BULLET, _HEADING, _bytes,
    _cut, _digest, _insert, _lock, _read, _rel, _skill_files, _template, _text, _write, blocks, catalog, find, judged_skill, lesson_item,
    lesson_readable, load, normal, note_origin, open_to_others, preference_id, render, skill_id, skill_item, skill_readable,
    called, for_others, identity_path, shipped, text_items, turns_dir, who_it_is)
from .knowledge_guard import (  # noqa: F401
    Guard, _guards, _keep_skill, hold_write, owner_wrote, refuse_records, refuse_while_busy, settle)
from .workspace import PRIVATE_DIR, Workspace

KEPT_UNDOS = 20


# ----------------------------------------------------------------------------- your approvals
def _save_ledger(ws: Workspace, readers: dict, trusted: dict, skills: dict | None = None) -> None:
    """`skills`: what you decided on skills (skill_growth.py). It is kept here because a turn can't change this file and keep it so."""
    refuse_while_busy(ws)
    book = Ledger(ws)
    if not book.readable:  # writing a new one would drop every decision in it, also what you turned off
        raise KnowledgeError(f"The file with your approvals ({LEDGER}) can't be read, so nothing was changed. Put it back from a backup, or "
                             "move it away to start without approvals.")
    skills = book.skills if skills is None else skills
    _write(ws, LEDGER, {"readers": readers, "trusted": trusted, **({"skills": skills} if skills else {})})
    for guard in _guards(ws):
        guard.ledger = _bytes(ws.root / LEDGER)


def approve(ws: Workspace, *items: Item, readers: bool = True) -> None:
    """By you. `readers`: others may read it too, not only that you trust it."""
    with _lock:
        refuse_while_busy(ws)  # before reading them: what an earlier turn left is put right first
        book, at = Ledger(ws), dt.datetime.now().isoformat(timespec="seconds")
        for item in items:
            entry = {"version": item.version, "at": at, "by": "you"}
            (book.readers if readers else book.trusted)[item.id] = entry
            if not readers:
                book.readers.pop(item.id, None)
        _save_ledger(ws, book.readers, book.trusted)
        for item in items:
            if item.kind == "skill" and item.id.startswith(("skill:", "proposed-skill:")):
                _keep_version(ws, item, readers)


def _keep_version(ws: Workspace, item: Item, readers: bool) -> None:
    """So that you can come back to what you approved (skill_growth.py). It must not cost you the approval."""
    from . import skill_growth, skills

    folder = ws.root / item.source
    try:
        for skill in skills._load_dir(folder.parent, "own", folder.name):
            if skill_item(ws, skill).version == item.version:
                skill_growth.keep(ws, skill, "you approved it", True, readers)
    except (OSError, ValueError):
        pass


def _withdraw(ws: Workspace, *ids: str, trust_too: bool = True) -> None:
    with _lock:
        settle(ws)
        book = Ledger(ws)
        if any(i in book.readers or trust_too and i in book.trusted for i in ids):
            for item_id in ids:
                book.readers.pop(item_id, None)
                if trust_too:
                    book.trusted.pop(item_id, None)
            _save_ledger(ws, book.readers, book.trusted)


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
        settle(ws)
        items = [e for e in _read(ws, FORGOTTEN).get("items") or [] if isinstance(e, dict)]
        items.append({"kind": kind, "title": title, "text": text, "origin": origin, "at": time.time()})
        _write(ws, FORGOTTEN, {"items": items[-500:]})


def welcome_back(ws: Workspace, title: str, text: str = "") -> None:
    """You chose this yourself, so it is no longer something to stay away from."""
    with _lock:
        settle(ws)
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
        names = [LEDGER, ORIGINS, FORGOTTEN, DISCOVERY, *PORTABLE_FILES, *IDENTITY_FILES, "USER.md", "PREFERENCES.md", f"{PRIVATE_DIR}/USER.md", f"{PRIVATE_DIR}/PREFERENCES.md",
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
            owner_wrote(self.ws, *(n for n in names if not n.startswith(PRIVATE_DIR) or n.startswith(BIRTH)))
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
    settle(ws)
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
        owner_wrote(ws, *(n for n in change["files"] if not n.startswith(PRIVATE_DIR) or n.startswith(BIRTH)))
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
    settle(ws)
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
    settle(ws)
    from . import evidence, experience, learning, skill_growth

    item = find(ws, item_id)
    _same(item, version)
    if item.kind == "identity":
        raise KnowledgeError(EDIT_ELSEWHERE["identity"])
    if item.id.startswith(("hive-", "builtin-")):
        raise KnowledgeError(f"That isn't this project's: remove it there yourself ({item.source}).")
    also, kept = [], ""
    with _Change(ws, f"forgot “{item.title}”"):
        if item.kind == "preference":
            learning.drop_preference(ws, item.title)
        elif item.kind == "lesson":
            for lesson in experience.own_lessons(ws):
                if lesson.id == item.id.split(":", 1)[1] or normal(lesson.title) == normal(item.title):
                    lesson.path.unlink()
            also += _out_of_hive(ws, item)
            evidence.forget_words(ws, item.id)
        elif item.kind == "skill":
            shutil.rmtree(ws.root / item.source)
            also += _out_of_hive(ws, item)
            name = Path(item.source).name
            kept = skill_growth.forget(ws, name, item.id)
            evidence.forget_words(ws, f"skill:{name}", skill_growth.texts_left(ws, name))  # its id there, also for a proposal
        elif item.kind != "suggestion":
            _replace_text(ws, item, None)
            for twin in (t for t in catalog(ws) if t.kind in ("fact", "note") and len(normal(t.text)) > 20 and normal(t.text) == normal(item.text)):
                _replace_text(ws, twin, None)
                also.append(f"the same words in {twin.source}")
        _drop_suggestions(ws, item)
        _withdraw(ws, item.id)
        reject(ws, item.kind, item.title if item.kind not in ("fact", "note") else "", item.text[:600], item.origin)
    return f"Forgotten: “{item.title}”." + (f" Also removed: {', '.join(also)}." if also else "") + kept + f"\n{LIMITS}"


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

    if item.kind == "suggestion" or item.kind == "identity" and item.title not in IDENTITY_FILES[:3] or item.trust == QUARANTINED or item.id.startswith("builtin-"):
        raise KnowledgeError(EDIT_ELSEWHERE.get(item.kind) or "Nobody can be shown this: a helper wrote it by itself. Make your own skill from it.")
    if item.kind == "preference":
        raise KnowledgeError("That is about you, so it stays yours. To tell others how to work here, teach it as a lesson.")
    if experience.has_secret(f"{item.title}\n{item.text}"):
        raise KnowledgeError(f"“{item.title}” looks like it contains a secret (a key, token or password). Correct it first.")


def preview(ws: Workspace, ids: list[str]) -> dict:
    """Everything you need to decide, and a code that stands for exactly this."""
    settle(ws)
    known = {i.id: i for i in catalog(ws)}
    items = [known.get(item_id) or find(ws, item_id) for item_id in _ids(ws, ids)]
    if not items:
        raise KnowledgeError("Say which: /knowledge promote ID")
    for item in items:
        _promotable(item)
    rows, consequences = [], []
    for item in items:
        destination = _destination(ws, item)
        paths = _destination_paths(ws, item, destination)
        git, git_state = _git_consequences(ws, paths)
        beside = ""
        if item.kind == "fact":
            lines = _text(ws.root / destination).splitlines()
            selected = {(i.section, i.text) for i in items if i.kind == "fact" and i.travels and i.source == destination}
            for block in reversed(blocks("\n".join(lines))):
                if (block.section, block.text) in selected:
                    del lines[block.start:block.end]
            beside = "\n".join(lines).strip()
        elif item.kind == "lesson" and not item.id.startswith("hive-"):
            lesson = _own_lesson(ws, item)
            beside = lesson.to_markdown().split("---", 2)[1].strip()
        hive = item.id.startswith("hive-")
        rows.append({**item.as_dict(), "readers_now": "you" if item.visibility == OWNER else "anyone in this project's conversations",
                     "readers_after": "anyone in this project's conversations, groups included", "git": git,
                     "file_after": destination, "beside": beside,
                     "hive": "It is in the hive already: every mishmish on this computer uses it in your conversations." if hive else
                             "It isn't put in the hive. Sharing it there is a separate step, and possible from then on." if item.kind in ("lesson", "skill") else
                             "Facts never go to the hive."})
        consequences.append([destination, beside, git_state])
    code = _digest(code_for(items), json.dumps(consequences))[:10]
    return {"items": rows, "code": code}


def _destination(ws: Workspace, item: Item) -> str:
    if item.id.startswith("hive-") or item.travels:
        return item.source
    if item.kind == "identity":
        return item.title
    name = item.id.split(":", 1)[1]
    if item.kind == "lesson":
        from . import experience

        lesson = _own_lesson(ws, item)
        there = experience._existing_shared(ws, lesson)
        return f"experience/{there.id if there else name}.md"
    return f"skills/{name}" if item.kind == "skill" else _target(item)


def _destination_paths(ws: Workspace, item: Item, destination: str) -> list[str]:
    if item.id.startswith("hive-"):
        return []
    if item.kind == "skill":
        source = ws.root / item.source
        return [f"{destination}/{path.relative_to(source).as_posix()}" for path in _skill_files(source)]
    return [destination]


def _git_consequences(ws: Workspace, paths: list[str]) -> tuple[str, list]:
    if not paths:
        return "Git doesn't change: it stays in the hive.", []
    root = gitsetup.git_root(ws.root)
    if root is None:
        return "This folder isn't in git. If it ever is, it goes with the project, to everyone with the repository.", [None, paths]
    states, descriptions = [], []
    for name in paths:
        rel = (ws.root.resolve() / name).relative_to(root).as_posix()
        tracked = bool(gitsetup.tracked(root, rel))
        ignored = gitsetup.is_ignored(root, rel)
        states.append((rel, tracked, ignored))
        message = "It doesn't travel: git ignores this file." if ignored and not tracked else (
            "It goes in git with your next commit, to everyone with the repository.")
        descriptions.append(f"{name}: {message}" if len(paths) > 1 else message)
    return " ".join(descriptions), [str(root), states]


def _ids(ws: Workspace, ids: list[str]) -> list[str]:
    """A whole file stands for everything in it: `promote PROJECT.md`."""
    found = []
    for item_id in ids:
        if item_id == "identity":
            items = load(ws, "identity")
            birth = {i.title for i in items if i.id.startswith("birth-identity:")}
            found.extend(i.id for i in items if i.title != "BOOTSTRAP.md" and not (i.travels and i.title in birth))
        elif item_id in IDENTITY_FILES:
            prefix = "birth-identity" if identity_path(ws, ws.root / item_id).parent != ws.root else "identity"
            found.append(f"{prefix}:{item_id}")
        else:
            found += [i.id for i in load(ws, item_id)] if item_id in PORTABLE_FILES else [item_id]
    return list(dict.fromkeys(found))


def _decided(ws: Workspace, ids: list[str], code: str) -> list[Item]:
    known = {i.id: i for i in catalog(ws)}
    items = [known.get(item_id) or find(ws, item_id) for item_id in _ids(ws, ids)]
    if not items:
        raise KnowledgeError("Say which one.")
    for item in items:
        _promotable(item)
    if not code or code != preview(ws, ids)["code"]:
        raise KnowledgeError("This isn't the text you looked at: it changed since, or the code is wrong. Nothing was done. Look at it again.")
    return items


def trust(ws: Workspace, ids: list[str], code: str) -> str:
    """You read it and it's right. Still only you can read it."""
    settle(ws)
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
    settle(ws)
    with _Change(ws, "let others read " + ", ".join(ids), undo=False):
        items = _decided(ws, ids, code)
        paths = [path for item in items for path in _destination_paths(ws, item, _destination(ws, item))]
        _, before = _git_consequences(ws, paths)
        for item in items:
            _promote(ws, item)
        if _git_consequences(ws, paths)[1] != before:
            raise KnowledgeError("What Git would take changed while moving it. Look at it again.")
    return (f"Anyone in this project's conversations can read {'it' if len(items) == 1 else 'them'} now: {', '.join(f'“{i.title}”' for i in items)}. "
            "Change your mind: /knowledge take-back ID")


def _promote(ws: Workspace, item: Item) -> Item:
    from . import experience, skills

    if item.kind == "identity" and not item.travels:
        (ws.root / item.title).write_text(item.text, encoding="utf-8")
        (ws.root / item.source).unlink()
        _withdraw(ws, item.id)
        fresh = find(ws, f"identity:{item.title}")
    elif item.id.startswith("hive-") or item.kind != "lesson" and item.travels:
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
    settle(ws)
    from . import experience

    item = find(ws, item_id)
    if (item.visibility == OWNER and not item.travels or item.id.startswith("builtin-")
            or item.kind == "identity" and item.title not in IDENTITY_FILES[:3]):
        raise KnowledgeError("Nobody but you can read that." if item.visibility == OWNER and not item.travels else EDIT_ELSEWHERE["identity"])
    has = item.travels and gitsetup.git_root(ws.project_root) and gitsetup.tracked(
        gitsetup.git_root(ws.project_root), (ws.root.resolve() / item.source).relative_to(gitsetup.git_root(ws.project_root)).as_posix())
    said = []
    with _Change(ws, f"took back “{item.title}”", undo=False):
        _withdraw(ws, item.id)
        if item.kind == "identity":
            from .knowledge_guard import _propose_identity

            draft = _propose_identity(ws, item.title, item.text)
            (ws.root / item.title).write_text(shipped(item.title), encoding="utf-8")
            approve(ws, draft, readers=False)
        elif item.kind == "lesson" and item.travels:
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
    if item.kind == "identity" and item.title in IDENTITY_FILES[:3]:
        if item.visibility == PROJECT:
            found.append("take-back")
        else:
            if item.trust == UNREVIEWED:
                found.append("trust")
            found.append("promote")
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
                  f"Can read it now: {item['readers_now']}", "",
                  *([f"Also in the destination:\n{printable(item['beside'])}", ""] if item["beside"] else [])]
    after = shown["items"][0]
    return "\n".join([*lines, "Nothing has changed yet. Two separate choices:", "",
                      f"1. It's right, and stays yours:\n   /knowledge trust {' '.join(ids)} {shown['code']}", "",
                      f"2. Others may read it too: {after['readers_after']}.\n   "
                      + "\n   ".join(dict.fromkeys(f"{i['git']} {i['hive']} (in {i['file_after']})" for i in shown["items"]))
                      + f"\n   /knowledge promote {' '.join(ids)} {shown['code']}"])
