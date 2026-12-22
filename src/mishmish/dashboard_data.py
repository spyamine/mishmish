"""What the dashboard reads: the workspace's files and its conversations, exactly as they are on disk.

Two rules keep the page honest. Files are listed by walking the folder, so a new kind of file shows up by itself; what stays
out is the short list below. Conversations come from whichever record really holds them, since brains like Codex and Claude
Code keep their own history and only leave a thread id behind.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from pathlib import Path, PurePosixPath

from . import brains, handoff
from .knowledge import DISCOVERY, FORGOTTEN, LEDGER, ORIGINS, PROPOSED, identity_path
from .registry import MARK
from .workspace import ADDED_DIR, CONTEXT_FILES, PERSONAL_PATTERNS, PRIVATE_DIR, Workspace

RECORDS = (LEDGER, ORIGINS, FORGOTTEN, DISCOVERY, MARK)  # your own decisions (see knowledge.py), and which project this is

EDITABLE_FILES = tuple(CONTEXT_FILES) + ("BOOTSTRAP.md",)
DAILY_NOTE_RE = re.compile(r"^memory/\d{4}-\d{2}-\d{2}\.md$")
# Never shown or changed here, whatever the case of the name (APFS and NTFS don't care about case either).
SECRET_RE = re.compile(r"(^|/)(credentials(\.[^/]*)?|\.env(\.[^/]*)?|[^/]*\.(pem|key|p12|pfx)|id_(rsa|ed25519|ecdsa|dsa))$", re.I)
ELSEWHERE_DIRS = {"sessions", "tasks"}  # shown as Conversations and Work, from the same files
NEVER_DIRS = {".git", "__pycache__"}  # at any depth: an installed skill can bring its own .git, and its remote may hold a token
NOT_NOTES_DIRS = {"experience", "skills", "skills-quarantine", "inbox"}  # each has its own page, or is read-only evidence
EDITABLE_SUFFIXES = {".md", ".txt"}
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
MAX_TEXT = 1_000_000
MAX_IMAGE = 10_000_000
GROUPS = {"memory": "notes", "experience": "lessons", "skills": "skills", "skills-quarantine": "skills", "inbox": "inbox"}
HOUSEKEEPING_PREFIX = handoff.LAST_WORDS_PROMPT[:24]
SESSION_LABELS = {"terminal": "Terminal", "dashboard": "Dashboard", "heartbeat": "Check-ins", "cli": "One-off questions",
                  "telegram": "Telegram", "discord": "Discord"}


PERSONAL_FILES = {name for name in PERSONAL_PATTERNS if not name.endswith("/")}


class Conflict(Exception):
    """The file changed after you opened it, so saving would overwrite someone else's work."""


# ----------------------------------------------------------------------------- files
def _is_elsewhere(rel: str) -> bool:
    parts = [part.lower() for part in rel.split("/")]
    return parts[0] in ELSEWHERE_DIRS or any(part in NEVER_DIRS for part in parts)


def _is_secret(rel: str) -> bool:
    return bool(SECRET_RE.search(rel))


def _can_edit(rel: str) -> bool:
    rel = rel.removeprefix(f"{ADDED_DIR}/")
    parts = rel.split("/")
    return Path(rel).suffix.lower() in EDITABLE_SUFFIXES and parts[0].lower() not in NOT_NOTES_DIRS and len(parts) <= 2


def _group(rel: str) -> str:
    if rel in EDITABLE_FILES:
        return "mind"
    if "/" in rel:
        return GROUPS.get(rel.split("/")[0], "system")
    return "notes" if Path(rel).suffix.lower() in EDITABLE_SUFFIXES else "system"


def _walk(ws: Workspace):
    """Every file in the workspace except the folders shown elsewhere, as (relative name, path)."""
    root = ws.root
    for folder, dirs, names in os.walk(root):
        rel_folder = Path(folder).relative_to(root).as_posix()
        dirs[:] = sorted(d for d in dirs if d.lower() not in NEVER_DIRS and (rel_folder != "." or d.lower() not in ELSEWHERE_DIRS))
        for name in sorted(names):
            rel = name if rel_folder == "." else f"{rel_folder}/{name}"
            if not name.endswith(".tmp"):
                yield rel, Path(folder) / name


def _reachable(ws: Workspace, path: Path) -> bool:
    real = path.resolve()
    if not real.is_relative_to(ws.root):
        return False
    rel = real.relative_to(ws.root).as_posix()
    return not _is_elsewhere(rel) and not _is_secret(rel)


def list_files(ws: Workspace) -> list[dict]:
    rows: dict[str, dict] = {}
    for name in EDITABLE_FILES:  # the files of its mind are always offered, even before they exist
        if name != "BOOTSTRAP.md" or ws.is_bootstrapping:
            rows[name] = {"name": name, "exists": False, "group": "mind", "editable": True, "size": 0, "modified": None}
    for rel, path in _walk(ws):
        if _is_secret(rel) or not _reachable(ws, path):
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        if ws.personal_path(rel) != path:
            continue  # the old copy of something you moved: `mishmish privacy` shows it, so it isn't edited by mistake
        if rel.startswith(f"{ADDED_DIR}/"):  # under its own name when there's an older part too, so you see which is which
            usual = rel.removeprefix(f"{ADDED_DIR}/")
            name = rel if ws.personal_path(usual).is_file() else usual
            rows[name] = {"name": name, "exists": True, "group": "notes" if name == rel else _group(name), "editable": _can_edit(name),
                          "size": stat.st_size, "modified": stat.st_mtime}
            continue
        if rel in RECORDS or rel.startswith(f"{PROPOSED}/"):  # your decisions, and what waits for one: the Knowledge page changes them
            rows[rel] = {"name": rel, "exists": True, "group": _group(rel), "editable": False, "size": stat.st_size, "modified": stat.st_mtime}
            continue
        shown = rel.removeprefix(f"{PRIVATE_DIR}/")
        if shown != rel and ws.personal_path(shown) != path:
            continue  # copied but not in use yet, or a backup: the Personal files card shows those
        rows[shown] = {"name": shown, "exists": True, "group": _group(shown), "editable": _can_edit(shown),
                       "size": stat.st_size, "modified": stat.st_mtime}
    return sorted(rows.values(), key=lambda r: (r["group"] != "mind", r["group"], _note_order(r["name"])))


def _note_order(name: str) -> tuple:
    return (0, tuple(-ord(c) for c in name)) if DAILY_NOTE_RE.match(name) else (1, name.lower())  # newest daily note first


def hidden_count(ws: Workspace) -> int:
    """How many files are kept out on purpose because they hold secrets, so the page can say so."""
    return sum(1 for rel, path in _walk(ws) if _is_secret(rel) or not _reachable(ws, path))


def file_path(ws: Workspace, name: str, writing: bool = False) -> Path:
    """The one gate for reading or saving: nothing outside the workspace, no secrets, no following links out of it."""
    name = name or ""
    parts = PurePosixPath(name).parts
    if not parts or name.startswith("/") or "\\" in name or "\0" in name or ".." in parts:
        raise PermissionError(f"{name!r} can't be opened from the dashboard.")
    rel = PurePosixPath(*parts).as_posix()
    path = identity_path(ws, ws.personal_path(rel))  # private files keep their names on the page
    if rel in PERSONAL_FILES or rel.startswith("memory/"):
        from . import privacy

        if not path.is_file():  # new text about you, so it goes where git doesn't see it
            path = ws.added_path(rel) if ws.added_path(rel).is_file() or not writing else privacy.place(ws, rel)
    if _is_elsewhere(rel) or _is_secret(rel) or not _reachable(ws, path):
        raise PermissionError(f"{name!r} can't be opened from the dashboard.")
    if writing:
        allowed = _can_edit(rel) and (path.is_file() or rel in EDITABLE_FILES or DAILY_NOTE_RE.match(rel))
        if not allowed:
            raise PermissionError(f"{name!r} is read-only here.")
    return path


def _in_git(ws: Workspace, rel: str, path: Path) -> bool:
    """Is it about you, and something git has or would take? What you type there yourself travels, so the page says so."""
    from . import privacy

    if rel not in PERSONAL_FILES and not rel.startswith("memory/"):
        return False
    return bool(privacy.travels(ws, path.relative_to(ws.root).as_posix()))


def _version(raw: bytes | None) -> str:
    return hashlib.sha256(raw).hexdigest()[:16] if raw is not None else ""


def read_file(ws: Workspace, name: str) -> dict:
    path = file_path(ws, name)
    rel = PurePosixPath(name).as_posix()
    info = {"name": name, "editable": _can_edit(rel) and (path.is_file() or rel in EDITABLE_FILES or bool(DAILY_NOTE_RE.match(rel)))}
    if not path.is_file():
        return {**info, "kind": "text", "content": "", "version": "", "exists": False, "size": 0}
    size = path.stat().st_size
    info.update(exists=True, size=size, in_git=_in_git(ws, rel, path))
    suffix = path.suffix.lower()
    if suffix in IMAGE_TYPES:
        if size > MAX_IMAGE:
            return {**info, "kind": "too_large", "editable": False}
        raw = path.read_bytes()
        data = base64.b64encode(raw).decode()
        return {**info, "kind": "image", "editable": False, "version": _version(raw), "data": f"data:{IMAGE_TYPES[suffix]};base64,{data}"}
    if size > MAX_TEXT:
        return {**info, "kind": "too_large", "editable": False}
    raw = path.read_bytes()
    try:
        return {**info, "kind": "text", "content": raw.decode("utf-8"), "version": _version(raw)}
    except UnicodeDecodeError:
        return {**info, "kind": "binary", "editable": False}


def save_file(ws: Workspace, name: str, content: str, version: str | None = None) -> dict:
    from . import knowledge

    with knowledge._lock:
        knowledge.settle(ws)  # before comparing: it may put back another text than the one you opened
        return _save_file(ws, name, content, version)


def _save_file(ws: Workspace, name: str, content: str, version: str | None) -> dict:
    path = file_path(ws, name, writing=True)
    if version is not None:
        current = _version(path.read_bytes()) if path.is_file() else ""
        if current != version:
            raise Conflict(f"{name} changed after you opened it. Reload it before saving.")
    from . import knowledge

    path.parent.mkdir(parents=True, exist_ok=True)
    raw = content.encode("utf-8")
    was_shared = path.parent == ws.root and name in knowledge.IDENTITY_FILES and any(
        item.title == name and item.visibility == knowledge.PROJECT for item in knowledge.load(ws, "identity"))
    if was_shared:
        knowledge.refuse_while_busy(ws)
    path.write_bytes(raw)
    if was_shared:
        knowledge.approve(ws, knowledge.find(ws, f"identity:{name}"))
    knowledge.owner_wrote(ws, name, *([path.relative_to(ws.root).as_posix()] if path.is_relative_to(ws.root / knowledge.BIRTH) else []))
    return {"saved": name, "version": _version(raw)}


def stamp(ws: Workspace) -> str:
    """Changes whenever anything in the workspace does, so the page knows when to look again. Cheap enough to poll."""
    count, newest = 0, 0
    for folder, dirs, names in os.walk(ws.root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in names + [""]:  # "": the folder itself, whose time changes when a file is removed
            try:
                newest = max(newest, os.stat(os.path.join(folder, name)).st_mtime_ns)
                count += 1
            except OSError:
                pass
    return f"{count}:{newest}"


# ----------------------------------------------------------------------------- conversations
def _clean_user_text(text: str) -> str:
    """What you wrote, without what mishmish wrapped around it on the way to the brain."""
    text = re.sub(r"\n*<experience>.*?</experience>\s*$", "", text, flags=re.S)
    text = re.sub(r"^\s*<handoff>.*?</handoff>\s*", "", text, flags=re.S)
    return text.strip()


def render_session(messages: list[dict]) -> list[dict]:
    """Provider-native history (Claude or OpenAI style) → simple {role, text, tools} bubbles."""
    out: list[dict] = []
    housekeeping = False
    for msg in messages:
        role = msg.get("role")
        if role not in ("user", "assistant"):
            continue
        content = msg.get("content")
        texts, used = [], []
        if isinstance(content, str):
            texts.append(content)
        elif isinstance(content, list):
            for block in content:
                kind = block.get("type") if isinstance(block, dict) else None
                if kind == "text" and block.get("text"):
                    texts.append(block["text"])
                elif kind == "tool_use":
                    used.append(block.get("name", "?"))
        for call in msg.get("tool_calls") or []:
            used.append((call.get("function") or {}).get("name", "?"))
        text = "\n".join(texts).strip()
        if role == "user" and text:
            housekeeping = text.startswith(HOUSEKEEPING_PREFIX)  # a brain's private note to the next one, not your chat
        if housekeeping:
            continue
        if role == "user":
            text = _clean_user_text(text)
        if text or used:
            out.append({"role": role, "text": text, "tools": used})
    return out


def brain_label(key: str) -> str:
    return "mishmish" if (key or "").partition("@")[0] == "floor" else brains.key_label(key)


def render_log(entries: list[dict]) -> list[dict]:
    """The brain-neutral record every routed turn leaves, whichever brain answered."""
    out = []
    for entry in entries:
        role, text = entry.get("role"), str(entry.get("text") or "")
        if role not in ("user", "assistant"):
            continue
        out.append({"role": role, "text": text, "tools": entry.get("tools") or [], "brain": brain_label(entry.get("brain") or ""),
                    "ts": entry.get("ts"), "failed": entry.get("status") == "failed",
                    "truncated": not entry.get("whole") and len(text) >= handoff.ENTRY_CHARS})
    return out


def _user_turns(bubbles: list[dict]) -> int:
    return sum(1 for b in bubbles if b["role"] == "user")


def _read_native(ws: Workspace, session_id: str, folder=None) -> dict:
    from .agent import upgrade_session

    path = (folder or ws.sessions_dir) / f"{session_id}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        data = {}  # a damaged history must not hide what the log still knows
    return upgrade_session(data if isinstance(data, dict) else {})


def transcript(ws: Workspace, session_id: str, folder=None) -> dict:
    """A conversation from the fullest record. The native history has each step, so it's used when it covers every turn.

    Otherwise the log wins: only it spans several brains, and Codex and Claude Code leave nothing else here.
    """
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", session_id or ""):
        raise PermissionError("bad session id")
    data = _read_native(ws, session_id, folder)
    active = data.get("active")
    entries = data["brains"]
    native = max((render_session(e.get("messages") or []) for e in entries.values() if isinstance(e, dict)),
                 key=_user_turns, default=[])
    logged = render_log(handoff.entries(ws, session_id, folder))
    shown: dict = {"id": session_id, "provider": active, "label": session_label(session_id)}
    if native and _user_turns(native) >= _user_turns(logged):
        return {**shown, "source": "history", "messages": native}
    if logged:
        return {**shown, "source": "log", "messages": logged}
    keepers = [brain_label(key) for key, e in entries.items() if isinstance(e, dict) and "state" in e]
    if keepers:
        who = keepers[-1] if active is None else brain_label(active)
        return {**shown, "source": "none", "messages": [],
                "note": f"This conversation is older than mishmish's own record, and its words are kept by {who}, so they can't be shown here."}
    return {**shown, "source": "none", "messages": []}


def session_label(session_id: str) -> str:
    return SESSION_LABELS.get(session_id.split("-")[0], session_id)


def session_ids(ws: Workspace) -> list[str]:
    """Every conversation with any record at all. A turn that failed early may have left only its log."""
    ids = {p.stem for p in ws.sessions_dir.glob("*.json")}
    ids |= {p.name[:-len(".log.jsonl")] for p in ws.sessions_dir.glob("*.log.jsonl")}
    return [i for i in ids if re.fullmatch(r"[A-Za-z0-9_.-]+", i)]


def session_summary(ws: Workspace, session_id: str) -> dict:
    shown = transcript(ws, session_id)
    bubbles = shown["messages"]
    words = [b["text"] for b in bubbles if b["text"]]
    times = [p.stat().st_mtime for p in (ws.sessions_dir / f"{session_id}.json", handoff.log_path(ws, session_id)) if p.is_file()]
    return {"id": session_id, "label": shown["label"], "updated": max(times, default=0), "turns": _user_turns(bubbles),
            "preview": re.sub(r"^\[dashboard\]\s*", "", words[-1]).replace("**", "").replace("`", "")[:120] if words else "", "kept_elsewhere": bool(shown.get("note"))}
