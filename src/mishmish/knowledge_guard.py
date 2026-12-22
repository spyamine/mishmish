"""What a brain writes is a proposal: kept apart from what you approved, whatever tool it used."""

from __future__ import annotations

import base64
import json
import os
import subprocess
from fnmatch import fnmatch
import shutil
import uuid
from pathlib import Path, PurePosixPath

from . import gitsetup, privacy
from .knowledge_catalog import (BIRTH, DISCOVERY, FORGOTTEN, IDENTITY_FILES, LEDGER, ORIGINS, PORTABLE_FILES, PROPOSED, PROPOSED_SKILLS, SKILL_VERSIONS, UNDO, Item,
                                KnowledgeError, _bytes, _insert, _lock, _read, _rel, _skill_files, _text, _write, birth_identity_path, blocks,
                                identity_path, ledger_unreadable, note_origin, text_items, turns_dir)
from .workspace import PERSONAL_PATTERNS, PRIVATE_DIR, PRIVATE_PATTERNS, Workspace

def _alive_elsewhere(ws: Workspace) -> bool:
    """Is another process in the middle of a turn here? Its brain could be the one that is asking."""
    from .tasks import _alive

    for path in turns_dir(ws).glob("*"):
        pid = path.name.split("-")[0]
        if pid.isdigit() and int(pid) != os.getpid():
            if _alive(int(pid)):
                return True
    return False


BUSY = "Your mishmish is working in this project right now, so nothing was changed. Wait for it, or stop it, then do this again."


def refuse_while_busy(ws: Workspace) -> None:
    """For everything only you may do: not while a brain works here, and never from a command that a brain started."""
    from .compat import getenv

    if getenv("TURN") or getenv("HELPER"):
        raise KnowledgeError("Only your human can do that, themselves. Nothing was changed.")
    if _alive_elsewhere(ws):
        raise KnowledgeError(BUSY)
    settle(ws)
    with _lock:  # what you change next is built on your approvals, never on what a turn that runs here wrote over them
        for guard in _guards(ws)[:1]:
            if _bytes(ws.root / LEDGER) != guard.ledger or (ws.root / LEDGER).is_symlink():
                guard._restore_ledger()


_SETTLING: set[str] = set()


def settle(ws: Workspace) -> None:
    """Finish what an earlier turn left, before you change anything: later, it would take your change back too. Raises when your
    approvals couldn't be put back, since a change would be made on top of forged ones."""
    key = str(ws.root)
    with _lock:
        if _guards(ws) or key in _SETTLING or not any(p.name.split("-")[0].isdigit() for p in turns_dir(ws).glob("*")):
            return
        if _alive_elsewhere(ws):
            return  # that turn's own guard has it
        guard = Guard(ws)
        try:
            guard.finish()
        except Exception:
            if guard.failed & {RECORDS, BIRTH}:
                raise KnowledgeError(guard.stuck()) from None


# ----------------------------------------------------------------------------- what a brain writes is a proposal
RECORDS, INDEX = "records", "index"  # with BIRTH: what Guard.failed may name besides files


def _snapshot_at(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and "before" in data else {}


_GUARDS: dict[str, list["Guard"]] = {}


def _guards(ws: Workspace) -> list["Guard"]:
    return _GUARDS.get(str(ws.root), [])


def owner_wrote(ws: Workspace, *names: str) -> None:
    """You changed these yourself while a turn was running, so it isn't taken for something the brain did."""
    with _lock:
        for guard in _guards(ws):
            for name in names:
                if name.startswith(f"{BIRTH}/"):
                    guard.drafts.pop(name, None)
                    if (data := _bytes(ws.root / name)) is not None:
                        guard.drafts[name] = data
                    continue
                gone = [known for known in guard.before if known == name or known.startswith(f"{name}/")]
                for known in gone:
                    del guard.before[known]
                for path in [ws.root / name] if (ws.root / name).is_file() else _skill_files(ws.root / name):
                    rel = _rel(ws, path)
                    guard.before[rel] = _bytes(path) or b""
                    guard.modes[rel] = "100755" if path.stat().st_mode & 0o111 else "100644"
            guard._save_snapshot()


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
                same = next((name for name in (*PORTABLE_FILES, *IDENTITY_FILES) if len(parts) == 1 and name.casefold() == top), None)
                if same:
                    return same
                if top == "skills" and len(parts) > 2:
                    return "/".join(("skills", *parts[1:]))
                if top == "experience" and len(parts) == 2 and parts[1].endswith(".md"):
                    return "/".join(("experience", parts[1]))
    return None


def refuse_records(ws: Workspace, path: Path) -> None:
    """Your approvals, what you had it forget and the undo copies are never written by a brain's tools."""
    for name in (LEDGER, ORIGINS, FORGOTTEN, DISCOVERY, UNDO, BIRTH, SKILL_VERSIONS, None):
        record = (ws.root / name if name else turns_dir(ws)).resolve()
        if path.resolve() == record or path.resolve().is_relative_to(record):
            raise KnowledgeError(f"{name or record} holds your human's own decisions. Only they can change them.")


def _clear_way(ws: Workspace, path: Path) -> None:
    """Move aside whatever stands where a proposal's folder or file goes, so nothing is written through a link."""
    place = ws.root / PROPOSED
    for part in (place, *(place / p for p in reversed(path.relative_to(place).parents) if p != Path(".")), path):
        if part.is_symlink() or (part.is_dir() if part == path else part.exists() and not part.is_dir()):
            shutil.move(str(part), str(privacy._shelf(ws, part.name)))


def _write_identity(ws: Workspace, path: Path, text: str) -> None:
    _clear_way(ws, path)
    privacy.keep_here(ws, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _propose_identity(ws: Workspace, name: str, text: str) -> Item:
    from .knowledge_catalog import find

    _write_identity(ws, ws.root / PROPOSED / name, text)
    return find(ws, f"proposed-identity:{name}")


def identity_held(ws: Workspace, path: Path) -> bool:
    name = _portable_name(ws, path)
    guard = next(iter(_guards(ws)), None)
    return name in IDENTITY_FILES and not (guard.birth if guard else ws.is_bootstrapping)


def draft_text(ws: Workspace, path: Path) -> str:
    draft = ws.root / PROPOSED / path.name
    if identity_held(ws, path) and draft.is_file():
        return _text(draft)
    return identity_path(ws, path).read_text(encoding="utf-8")


def hold_write(ws: Workspace, path: Path, text: str) -> str | None:
    """For the file tools, before writing `text`: what happened instead, or None when it can simply be written. What a brain
    adds to files that travel waits for you. Taking something out is fine."""
    name = _portable_name(ws, path)
    if name is None:
        return None
    before = _text(ws.root / name)
    if name in IDENTITY_FILES:
        if not identity_held(ws, path):
            if name == "BOOTSTRAP.md":
                return None
            _write_identity(ws, birth_identity_path(ws, name, _bytes(ws.root / name)), text)
            return f"Wrote {name} for your human. It stays private until they promote it."
        if name == "BOOTSTRAP.md":
            raise KnowledgeError("Only your human can start the birth again.")
        _propose_identity(ws, name, text)
        where = f"{PROPOSED}/{name}"
    elif name in PORTABLE_FILES:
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
            _SETTLING.add(str(ws.root))
            try:
                self._start()
            finally:
                _SETTLING.discard(str(ws.root))

    def _start(self) -> None:
        ws = self.ws
        self.said = []
        self.index_left: dict = {}
        done = []
        self.root = gitsetup.git_root(ws.root)
        self.base = (ws.root.resolve().relative_to(self.root).as_posix() + "/"
                     if self.root and ws.root.resolve() != self.root else "")
        self.marker = turns_dir(ws) / f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
        ws.ensure_private_patterns()
        try:
            self.marker.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            turns = sorted(self.marker.parent.iterdir(), key=lambda path: path.stat().st_mtime_ns)
        except OSError:
            turns = []  # this turn is guarded all the same, from memory
        from .tasks import _alive

        first = next(iter(_guards(ws)), None)
        saved = first._snapshot() if first else {}
        left: dict = {}
        for path in turns:
            pid = path.name.split("-")[0]
            if not pid.isdigit():
                continue
            snapshot = _snapshot_at(path)
            if _alive(int(pid)):
                if not saved and snapshot:
                    saved = snapshot
            else:
                if snapshot:
                    left.update(self._recover(snapshot))  # raises, and keeps the file, when your approvals can't be put back
                done.append(path)
        try:
            self._load_snapshot(saved)
        except (OSError, subprocess.SubprocessError) as error:  # git can't be asked: everything else is guarded all the same
            self.root = None
            self._load_snapshot(saved)
            self.said.append(f"git couldn't be read, so check what is staged before you commit ({error})")
        for name, data in left.items():  # still not back: what it should be stays what it was, never what is there now
            self.before.pop(name, None)
            if data is not None:
                self.before[name] = data
        for name, value in self.index_left.items():  # the same for what is staged
            setattr(self, name, value)
        if self._save_snapshot() or not (left or self.index_left):
            for path in done:  # only now: until here, being cut off again must not lose them
                path.unlink(missing_ok=True)
        _GUARDS.setdefault(str(ws.root), []).append(self)

    def _recover(self, snapshot: dict) -> dict[str, bytes | None]:
        """Finish what a turn before this one couldn't. Returns the files that still couldn't be put back, as they should be."""
        self._load_snapshot(snapshot)
        again = set(snapshot.get("failed") or [])
        try:
            if snapshot.get("ended"):  # that turn ended: only what failed then, since you may have changed the rest yourself
                self._retry(again)
            else:
                self.said.extend(self._finish())
                self.said.append("recovered a turn that was cut off")
        except Exception as error:
            self.said.append(f"what is left of an earlier turn ({error})")
        if self.failed & {RECORDS, BIRTH}:
            raise KnowledgeError(self.stuck())
        if INDEX in self.failed:
            self.index_left = {name: getattr(self, name) for name in ("stage", "staged_changes", "moves", "committed")}
        return {name: self.before.get(name) for name in self.failed if name != INDEX}

    def stuck(self) -> str:
        return ("I couldn't put your approvals back as they were, so I stopped before using them. Check that I can write "
                f"in {self.ws.root / PROPOSED}, then do that again.")

    def _retry(self, again: set[str]) -> None:
        self.failed = set()
        errors: list[Exception] = []
        for name, restore in ((RECORDS, self._restore_records), (BIRTH, self._restore_birth)):
            if name in again:
                self._attempt(name, restore, errors)
        if INDEX in again:
            self._attempt(INDEX, lambda: self._clean_index(errors), errors)
        for name in sorted(again - {RECORDS, BIRTH, INDEX}):
            if (data := _bytes(self.ws.root / name)) is not None and data != self.before.get(name):
                self._rescue(name, data)
            self._return(name, self.before.get(name), errors)
        if errors:
            raise errors[0]

    def _attempt(self, name: str, step, errors: list[Exception]) -> list[str]:
        try:
            return step() or []
        except Exception as error:
            errors.append(error)
            self.failed.add(name)
            return []

    def _save_snapshot(self, marker: Path | None = None, ended: bool = False) -> bool:
        """From memory, never from what is on disk. `ended`: the turn is over, and only what `failed` names is left to do."""
        marker = marker or self.marker
        temp = marker.with_name(f".{marker.name}.tmp")
        try:
            marker.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temp.touch(mode=0o600)
            temp.write_text(json.dumps({**self._snapshot(), "ended": ended}), encoding="utf-8")
            os.replace(temp, marker)
            return True
        except OSError as error:
            if not any("cut off now" in line for line in self.said):
                self.said.append(f"a turn that is cut off now couldn't be recovered later ({error})")
            return False

    def _snapshot(self) -> dict:
        return {"before": {name: base64.b64encode(data).decode("ascii") for name, data in self.before.items()},
                "ledger": base64.b64encode(self.ledger).decode("ascii") if self.ledger is not None else None,
                "ledger_unreadable": self.ledger_unreadable, "forgotten": self.forgotten, "stage": self.stage, "moves": self.moves, "committed": self.committed,
                "birth": self.birth, "modes": self.modes, "staged_changes": sorted(self.staged_changes),
                "links": self.links, "failed": sorted(self.failed),
                "drafts": {name: base64.b64encode(data).decode("ascii") for name, data in self.drafts.items()}}

    def _load_snapshot(self, saved: dict) -> None:
        ws = self.ws
        self.before = {name: base64.b64decode(data) for name, data in saved["before"].items()} if saved else self._now()
        self.ledger = (base64.b64decode(saved["ledger"]) if saved["ledger"] is not None else None) if saved else _bytes(ws.root / LEDGER)
        self.ledger_unreadable = bool(saved.get("ledger_unreadable")) if saved else ledger_unreadable(ws)
        self.forgotten = saved["forgotten"] if saved else _read(ws, FORGOTTEN).get("items") or []
        self.drafts = ({name: base64.b64decode(data) for name, data in saved["drafts"].items()} if "drafts" in saved
                       else {name: data for name, path in self._birth_files().items() if (data := _bytes(path)) is not None})
        self.links = saved["links"] if "links" in saved else self._links_now()
        self.failed: set[str] = set()  # what couldn't be put back: RECORDS, BIRTH, INDEX, or a file
        self.pending = self._pending()
        self.stage = saved["stage"] if saved else self._index()
        self.moves = saved["moves"] if saved else len(self._head_moves())
        self.committed = saved["committed"] if saved else self._committed(*self.before)
        if saved:
            self.staged_changes = set(saved.get("staged_changes", self.stage))
        elif self.root:
            changed = self._run_git("diff", "--cached", "--name-only", "--no-renames", "-z", "--", self.base or ".")
            self.staged_changes = {name for path in changed.split(b"\0") if path
                                   and self._watched(name := os.fsdecode(path).removeprefix(self.base))}
        else:
            self.staged_changes = set()
        self.birth = saved["birth"] if saved else ws.is_bootstrapping
        self.modes = saved.get("modes", {}) if saved else {
            name: "100755" if (ws.root / name).stat().st_mode & 0o111 else "100644" for name in self.before}

    def _run_git(self, *args: str, data: bytes | None = None) -> bytes:
        result = subprocess.run(["git", "-C", str(self.root), *args], input=data, capture_output=True, timeout=30)
        if result.returncode:
            raise OSError(result.stderr.decode("utf-8", "replace").strip())
        return result.stdout

    def _index(self) -> dict[str, list[str]]:
        if self.root is None:
            return {}
        entries = {}
        for row in self._run_git("ls-files", "--stage", "-z", "--", self.base or ".").split(b"\0"):
            if not row:
                continue
            facts, path = row.split(b"\t", 1)
            name = os.fsdecode(path).removeprefix(self.base)
            if self._watched(name):
                entries.setdefault(name, []).append(facts.decode("ascii"))
        return entries

    @staticmethod
    def _private(name: str) -> bool:
        return any(name.startswith(pattern) if pattern.endswith("/") else fnmatch(name, pattern)
                   for pattern in (*PRIVATE_PATTERNS, *PERSONAL_PATTERNS))

    @classmethod
    def _watched(cls, name: str) -> bool:
        return cls._private(name) or name in (*PORTABLE_FILES, *IDENTITY_FILES) or name.startswith(("skills/", "experience/"))

    def _owner_blob(self, name: str, mode: str, oid: str, stage: str = "0") -> bool:
        original = self.before.get(name)
        if original is None or mode != self.modes.get(name) or stage != "0":
            return False
        return self._run_git("hash-object", "--path=" + self.base + name, "--stdin", data=original).strip().decode("ascii") == oid

    def _clean_index(self, errors: list[Exception]) -> list[str]:
        if self.root is None:
            return []
        current = self._index()
        repairs, said = [], []
        for name in dict.fromkeys((*current, *self.stage)):
            entries, original = current.get(name, []), self.stage.get(name, [])
            if entries == original:
                continue
            if (name == "BOOTSTRAP.md" and name not in self.staged_changes and not entries
                    and not (self.ws.root / name).exists()):
                continue  # staging the completed ritual's removal
            owner_blob = not self._private(name) and len(entries) == 1 and self._owner_blob(name, *entries[0].split())
            if owner_blob and name not in self.staged_changes:
                continue
            if (name not in self.staged_changes and not self._private(name)
                    and len(self._head_moves()) != self.moves and not self._committed_here(name)):
                committed = self._committed(name).get(name)
                if (not entries and committed is None) or (len(entries) == 1 and entries[0].split()[1] == committed):
                    continue  # a checkout or pull
            repairs.append((name, len((entries or original)[0].split()[1])))
            if not entries or owner_blob:
                continue
            try:  # git is put right below, whether or not this could be kept
                if kept := self._keep_staged(name, *entries[0].split()):
                    said.append(kept)
            except Exception as error:
                errors.append(error)
        if repairs:
            updates = []
            for name, width in repairs:
                path = os.fsencode(self.base + name)
                updates.append(b"0 " + b"0" * width + b"\t" + path + b"\0")
                updates.extend(entry.encode("ascii") + b"\t" + path + b"\0" for entry in self.stage.get(name, []))
            try:
                self._run_git("update-index", "-z", "--index-info", data=b"".join(updates))
            except OSError as error:
                raise privacy.NotPrivate(f"Git still has unreviewed staged changes. Check git restore --staged before you commit: {error}") from error
        return said

    def _keep_staged(self, name: str, mode: str, oid: str, stage: str) -> str | None:
        """Make what was staged a proposal. Returns what to say about it."""
        if self._private(name) or mode not in ("100644", "100755") or stage != "0" or oid == self.committed.get(name):
            return None
        # Prefer any later working-tree edit when both versions are present.
        data = self._run_git("cat-file", "blob", oid)
        if data == _bytes(self.ws.root / name):
            return None
        text = data.decode("utf-8", "replace")
        if name in PORTABLE_FILES:
            previous = self.before.get(name) or b""
            return f"staged additions to {name}" if _propose_text(self.ws, name, previous.decode("utf-8", "replace"), text) else None
        if name in IDENTITY_FILES:
            self._keep_identity(name, text)
        elif name.startswith("skills/") and len(Path(name).parts) > 2:
            _, skill, rest = name.split("/", 2)
            target = self.ws.root / PROPOSED_SKILLS / skill
            source = self.ws.root / "skills" / skill
            if not target.exists() and source.is_dir():
                _keep_skill(self.ws, source, skill)
            path = target / rest
            if not path.resolve().is_relative_to(target.resolve()):
                return None
            privacy.keep_here(self.ws, path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        elif name.startswith("experience/") and name.endswith(".md"):
            _propose_lesson(self.ws, text, Path(name).name)
        else:
            return None
        return f"staged changes to {name}"

    def _keep_identity(self, name: str, text: str) -> bool:
        """During birth it is who your mishmish is. Afterwards it is a proposal, and this is True."""
        if self.birth and name in IDENTITY_FILES[:3]:
            _write_identity(self.ws, birth_identity_path(self.ws, name, self.before.get(name)), text)
            return False
        _propose_identity(self.ws, name, text)
        return True

    def _birth_files(self) -> dict[str, Path]:
        place = self.ws.root / BIRTH
        if any(part.is_symlink() for part in (place, place.parent)) or not place.is_dir():
            return {}
        return {p.relative_to(self.ws.root).as_posix(): p for p in sorted(place.rglob("*")) if p.is_file() and not p.is_symlink()}

    def _restore_birth(self) -> list[str]:
        """What was written during birth speaks for your mishmish without a yes from you, so nothing is added to it later."""
        place = self.ws.root / BIRTH
        there = self._birth_files()
        now = {name: _bytes(path) for name, path in there.items()}
        links = [p for p in (place.parent, place, *(place.rglob("*") if there or place.is_dir() else ())) if p.is_symlink()]
        if self.birth or (now == self.drafts and not links):
            return []
        changed = []
        try:
            for name in IDENTITY_FILES[:3]:
                path = birth_identity_path(self.ws, name, self.before.get(name)).relative_to(self.ws.root).as_posix()
                if now.get(path) is not None and now[path] != self.drafts.get(path):
                    changed.append((name, now[path].decode("utf-8", "replace")))
        finally:
            if place.parent.is_symlink():
                shutil.move(str(place.parent), str(privacy._shelf(self.ws, place.parent.name)))
            if place.is_symlink() or place.exists():
                shutil.move(str(place), str(privacy._shelf(self.ws, place.name)))
            for name, data in self.drafts.items():
                self._put_back(name, data)
        for name, text in changed:
            _propose_identity(self.ws, name, text)
        return [f"changes to {name}" for name, _ in changed] or ["changes to what was written during birth, which I undid"]

    def _rescue(self, name: str, data: bytes) -> None:
        """It couldn't become a proposal, and it can't stay where it is."""
        try:
            privacy._shelf(self.ws, name).write_bytes(data)
        except OSError:
            pass

    def _check_commits(self) -> None:
        if self.root is None:
            return
        gone = set()
        moves = self._head_moves()
        for commit, how in moves[:len(moves) - self.moves]:
            if not how.startswith("commit"):
                continue
            rows = self._run_git("diff-tree", "--root", "--no-commit-id", "--no-renames", "-r", "-z", commit, "--", self.base or ".")
            fields = rows.split(b"\0")
            for facts, path in zip(fields[::2], fields[1::2]):
                name = os.fsdecode(path).removeprefix(self.base)
                _, mode, _, oid, action = facts.decode("ascii").split()
                if not self._watched(name) or action == "D":
                    continue
                if (f"{mode} {oid} 0" not in self.stage.get(name, [])
                        and (name in self.staged_changes or not self._owner_blob(name, mode, oid))):
                    gone.add(name)
        if gone:
            raise privacy.NotPrivate(f"a commit made just now has what nobody reviewed in {', '.join(sorted(gone))}. Take it out before you push.")

    def checkpoint(self) -> list[str]:
        with _lock:
            held = self._finish()
            self.said.extend(held)
            return held

    def _names(self) -> list[str]:
        root = self.ws.root
        found = [root / name for name in (*PORTABLE_FILES, *IDENTITY_FILES)]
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
                self.checkpoint()
                if self.birth and not self.ws.is_bootstrapping:
                    self.said.append("birth is complete. Let others read your identity with /knowledge promote identity")
                return self.said
            finally:
                _GUARDS.get(str(self.ws.root), [self]).remove(self)
                if self.failed and not _guards(self.ws):  # the next turn puts it back before it starts
                    self._save_snapshot(self.marker.with_name(f"0-{self.marker.name.split('-')[1]}"), ended=True)
                self.marker.unlink(missing_ok=True)
                try:
                    self.marker.parent.rmdir()
                except OSError:
                    pass

    def _finish(self) -> list[str]:
        """Your approvals come first, and one thing that fails never keeps the rest from being put back."""
        errors: list[Exception] = []
        said: list[str] = []
        self.failed = set()
        for name, step in ((RECORDS, self._restore_records), (BIRTH, self._restore_birth), (INDEX, lambda: self._clean_index(errors))):
            said.extend(self._attempt(name, step, errors))
        if self.index_left:
            if self.root is None:
                self.failed.add(INDEX)  # git couldn't be asked this time either
            elif INDEX not in self.failed:
                self.index_left = {}
        for step in (lambda: self._separate(errors), self._check_commits):
            try:
                said.extend(step() or [])
            except Exception as error:
                errors.append(error)
        if errors:
            self.said.extend(said)
            if len(errors) == 1:
                raise errors[0]
            raise privacy.NotPrivate(" ".join(dict.fromkeys(str(error) for error in errors)))
        return said

    def _return(self, name: str, data: bytes | None, errors: list[Exception]) -> None:
        try:
            self._put_back(name, data)
        except OSError as error:
            errors.append(error)
            self.failed.add(name)

    def _from_git(self, name: str, errors: list[Exception]) -> bool:
        """Did a pull or a checkout bring this version? When git can't say, a brain wrote it."""
        try:
            return bool(self._committed(name)) and not self._changed("HEAD", name=name) and not self._committed_here(name)
        except Exception as error:
            errors.append(error)
            return False

    def _removed_by_git(self, name: str, errors: list[Exception]) -> bool:
        try:
            return len(self._head_moves()) != self.moves and not self._committed_here(name) and not self._changed("HEAD", name=name)
        except Exception as error:
            errors.append(error)
            return False

    def _separate(self, errors: list[Exception]) -> list[str]:
        """Turn what is new in the files that travel into proposals, and put the files back."""
        said: list[str] = []
        now, changed_skills = self._now(), set()
        for name in IDENTITY_FILES:
            path = self.ws.root / name
            data = now.pop(name, None)
            if data == self.before.get(name) and not path.is_symlink():
                continue
            if self.birth and name == "BOOTSTRAP.md" and not path.exists() and not path.is_symlink():
                continue
            if self._removed_by_git(name, errors):
                continue
            if data is not None:
                try:
                    if self._keep_identity(name, data.decode("utf-8", "replace")):
                        said.append(f"changes to {name}")
                except Exception as error:
                    errors.append(error)
                    self._rescue(name, data)
            self._return(name, self.before.get(name), errors)
        for name, data in now.items():
            if data == self.before.get(name):
                continue
            if self._from_git(name, errors):
                continue  # a pull or a checkout: it is as committed
            if name.startswith("skills/"):
                changed_skills.add(name.split("/")[1])
                continue
            old, path = self._before(name), self.ws.root / name
            try:
                if name in PORTABLE_FILES:
                    new = _propose_text(self.ws, name, (old or b"").decode("utf-8", "replace"), data.decode("utf-8", "replace"))
                    if not new:
                        continue  # only taken out
                    said.append(f"{len(new)} addition(s) to {name}")
                else:
                    _propose_lesson(self.ws, data.decode("utf-8", "replace"), path.name)
                    said.append(f"the lesson {path.stem}")
            except Exception as error:
                errors.append(error)
                self._rescue(name, data)
            self._return(name, old, errors)
        for skill in sorted(changed_skills):
            try:
                _keep_skill(self.ws, self.ws.root / "skills" / skill, skill)
            except Exception as error:
                errors.append(error)
                for name in (n for n in now if n.startswith(f"skills/{skill}/")):
                    self._rescue(name, now[name])
            for name in {n for n in (*now, *self.before) if n.startswith(f"skills/{skill}/")}:
                self._return(name, self._before(name), errors)
            for folder in sorted((self.ws.root / "skills").rglob("*"), reverse=True):
                try:
                    if folder.is_dir() and not folder.is_symlink() and not any(folder.iterdir()):
                        folder.rmdir()
                except OSError:
                    pass  # an empty folder says nothing
            said.append(f"the skill {skill}")
        return said

    def _before(self, name: str) -> bytes | None:
        try:
            return self._earlier(name)
        except Exception:
            return self.before.get(name)

    def _put_back(self, name: str, data: bytes | None) -> None:
        path, parts = self.ws.root / name, PurePosixPath(name)
        if parts.is_absolute() or ".." in parts.parts or not parts.parts or path == self.ws.root:
            raise OSError(f"{name} isn't in the workspace")
        for parent in reversed(parts.parents):  # a folder that became a link during the turn would lead the writing elsewhere
            place = self.ws.root / parent
            if parent.parts and place.is_symlink() and self.links.get(parent.as_posix()) != os.readlink(place):
                place.unlink()
        if path.is_symlink():
            path.unlink()
        if data is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def _links_now(self) -> dict[str, str]:
        """Folders that were links when the turn started: yours, so they stay."""
        root = self.ws.root
        places = [root / PRIVATE_DIR, root / "experience", root / "skills", *((root / "skills").glob("*") if (root / "skills").is_dir() else ())]
        return {p.relative_to(root).as_posix(): os.readlink(p) for p in places if p.is_symlink()}

    def _restore_ledger(self) -> None:
        path = self.ws.root / LEDGER
        if self.ledger is None and self.ledger_unreadable:
            if not ledger_unreadable(self.ws):  # nobody could read it before, so what is there now isn't yours: still unreadable
                self._put_back(LEDGER, b"")
            return
        if _bytes(path) != self.ledger or path.is_symlink():
            if path.is_dir() and not path.is_symlink():
                shutil.move(str(path), str(privacy._shelf(self.ws, path.name)))
            self._put_back(LEDGER, self.ledger)

    def _restore_records(self) -> None:
        self._restore_ledger()
        now = _read(self.ws, FORGOTTEN).get("items") or []
        lost = [entry for entry in self.forgotten if entry not in now]
        if lost:
            _write(self.ws, FORGOTTEN, {"items": [*lost, *now]})
        from . import experience

        for lesson in experience.own_lessons(self.ws):
            if self.pending.get(lesson.path) == lesson.id and not experience.unreviewed(lesson):
                lesson.private = lesson.pending = True
                lesson.path.write_text(lesson.to_markdown(), encoding="utf-8")
