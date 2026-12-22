"""Closing a chat without losing it: saved history, and what the agent carries into the next chat.

A new chat used to delete the old one. Now the old one is moved into `sessions/archive/<id>/` (its history, its log and a
small `meta.json`), so you can read it and pick it up again, and the agent can write down what must outlive it first
(`new_chat` tool): a summary and next steps in today's daily note, facts in USER.md, and lessons in its experience. All of it
stays private: what other people may read is for you to choose.

Each saved chat remembers who could read it (`access`), and is only ever shown to them.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import time
from pathlib import Path

from . import handoff, tools
from .compat import getenv
from .experience import ExperienceError, has_secret
from .tools import Tool, _schema
from .workspace import Workspace

ARCHIVE = "archive"
MAX_ITEMS = 12
ITEM_CHARS = 600
SUMMARY_CHARS = 3000
ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


class ChatError(Exception):
    pass


def _safe(session_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", session_id)


def archive_dir(ws: Workspace) -> Path:
    return ws.sessions_dir / ARCHIVE


def _entry_dir(ws: Workspace, archive_id: str) -> Path:
    if not ID_PATTERN.fullmatch(archive_id or "") or ".." in archive_id:
        raise ChatError("That isn't a saved chat.")
    folder = archive_dir(ws) / archive_id
    if not folder.is_dir():
        raise ChatError("That saved chat is gone.")
    return folder


def _json_path(ws: Workspace, session_id: str) -> Path:
    return ws.sessions_dir / f"{_safe(session_id)}.json"


# ----------------------------------------------------------------------------- the request to start over
def request_path(ws: Workspace, session_id: str) -> Path:
    return ws.sessions_dir / f"{_safe(session_id)}.newchat"


def take_request(ws: Workspace, session_id: str) -> dict | None:
    """The brain's request to start a fresh chat once its turn ends (it may run in another process, so it's a file)."""
    path = request_path(ws, session_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    path.unlink(missing_ok=True)
    return data if isinstance(data, dict) else {}


# ----------------------------------------------------------------------------- saving and listing
def _first_words(text: str, limit: int = 60) -> str:
    text = re.sub(r"^\[[a-z-]+\]\s*", "", " ".join(str(text).split()))
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _live_meta(session_file: Path) -> dict:
    try:
        return dict(json.loads(session_file.read_text(encoding="utf-8")).get("meta") or {})
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def access(ws: Workspace, session_id: str) -> str | None:
    """Who can read this live conversation (policy.OWNER or SHARED), or None when nothing says: then it counts as private."""
    return _live_meta(_json_path(ws, session_id)).get("access")


def by_guests(session_id: str, access: str | None) -> bool:
    """May others than you have written it? In a chat app, yes, unless the record says it was only you."""
    from .policy import CHATS, OWNER

    return access != OWNER if str(session_id).split("-")[0] in CHATS else access not in (None, OWNER)


def recorded(ws: Workspace, session_id: str) -> bool:
    return _json_path(ws, session_id).is_file() or handoff.log_path(ws, session_id).is_file()


def archive(ws: Workspace, session_id: str, title: str = "", summary: str = "") -> str | None:
    """Move a conversation into history and return its id; None when there was nothing worth keeping."""
    from . import dashboard_data as data

    shown = data.transcript(ws, session_id)
    bubbles = shown["messages"]
    turns = sum(1 for b in bubbles if b["role"] == "user")
    source = _json_path(ws, session_id)
    log = handoff.log_path(ws, session_id)
    request_path(ws, session_id).unlink(missing_ok=True)
    if turns == 0 and not shown.get("note"):
        source.unlink(missing_ok=True)  # nothing was said: not worth a place in history
        log.unlink(missing_ok=True)
        return None
    if not source.is_file() and not log.is_file():
        return None
    live = _live_meta(source)
    kept = live.get("history") if isinstance(live.get("history"), dict) else {}  # a chat picked up again keeps its title and summary
    title, summary = title or kept.get("title", ""), summary or kept.get("summary", "")
    first = next((b["text"] for b in bubbles if b["role"] == "user" and b["text"]), "")
    last = next((b["text"] for b in reversed(bubbles) if b["text"]), "")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    archive_id = f"{stamp}-{_safe(session_id)}"
    folder = archive_dir(ws) / archive_id
    n = 1
    while folder.exists():
        n += 1
        folder = archive_dir(ws) / f"{archive_id}-{n}"
    folder.mkdir(parents=True)
    if source.is_file():
        os.replace(source, folder / "session.json")
    if log.is_file():
        os.replace(log, folder / "session.log.jsonl")
    meta = {"id": folder.name, "session": session_id, "label": shown["label"], "archived_at": time.time(), "turns": turns,
            "title": " ".join(title.split())[:120] or _first_words(first) or "Untitled chat",
            "summary": summary.strip()[:SUMMARY_CHARS],
            "preview": _first_words(last, 120), **({"access": live["access"]} if live.get("access") else {})}
    (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return folder.name


def _meta(folder: Path) -> dict | None:
    try:
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return meta if isinstance(meta, dict) else None


def history(ws: Workspace) -> list[dict]:
    """Saved chats, newest first."""
    root = archive_dir(ws)
    if not root.is_dir():
        return []
    found = [m for m in (_meta(f) for f in root.iterdir() if f.is_dir()) if m]
    return sorted(found, key=lambda m: -float(m.get("archived_at") or 0))


def view(ws: Workspace, archive_id: str) -> dict:
    """A saved chat as the page shows it (read-only)."""
    from . import dashboard_data as data

    folder = _entry_dir(ws, archive_id)
    meta = _meta(folder) or {"id": archive_id}
    shown = data.transcript(ws, "session", folder)
    return {**shown, "id": archive_id, "label": meta.get("title") or shown["label"], "archived": meta}


def resume(ws: Workspace, archive_id: str, into: str) -> dict:
    """Make a saved chat the live one for `into`. Whatever was live there is saved to history first.

    Only you can do this, at this computer, so from here on the chat is yours, whoever could read it before."""
    from .agent import upgrade_session
    from .policy import OWNER, SHARED

    folder = _entry_dir(ws, archive_id)
    meta = _meta(folder) or {"id": archive_id}
    archive(ws, into)  # the chat being left isn't thrown away
    if (folder / "session.json").is_file():
        os.replace(folder / "session.json", _json_path(ws, into))
    if (folder / "session.log.jsonl").is_file():
        os.replace(folder / "session.log.jsonl", handoff.log_path(ws, into))
    words = {k: meta[k] for k in ("title", "summary") if meta.get(k)}
    path = _json_path(ws, into)
    try:
        data = upgrade_session(json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {})
        data["meta"] = {**(data.get("meta") or {}), "access": OWNER, **({"history": words} if words else {})}
        if meta.get("access") == SHARED:
            data["meta"]["learned_upto"] = len(handoff.entries(ws, into))  # what guests said isn't about you
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    shutil.rmtree(folder, ignore_errors=True)
    return meta


def delete(ws: Workspace, archive_id: str) -> None:
    shutil.rmtree(_entry_dir(ws, archive_id))


# ----------------------------------------------------------------------------- what the agent carries over
def _items(value, limit: int = MAX_ITEMS) -> list[str]:
    if isinstance(value, str):
        value = [value]
    return [" ".join(str(v).split())[:ITEM_CHARS] for v in (value or []) if str(v).strip()][:limit]


def carry_over(ws: Workspace, args: dict) -> list[str]:
    """Write what must outlive the chat into the right files. Returns plain lines saying what was saved."""
    title = " ".join(str(args.get("title") or "").split())[:120] or "a closed chat"
    summary = str(args.get("summary") or "").strip()[:SUMMARY_CHARS]
    next_steps = _items(args.get("next_steps"))
    memory = _items(args.get("memory"))
    about_human = _items(args.get("about_human"))
    lessons = [l for l in (args.get("lessons") or []) if isinstance(l, dict)][:MAX_ITEMS]
    from . import handoff, knowledge, learning

    session = str(getattr(tools.RUNTIME, "session", None) or getenv("SESSION") or "")
    since = learning.oldest(handoff.entries(ws, session)) if session else None
    memory, about_human = ([text for text in texts if not knowledge.rejected(ws, "", text, since, session)] for texts in (memory, about_human))
    everything = "\n".join([title, summary, *next_steps, *memory, *about_human,
                            *(f"{l.get('title', '')}\n{l.get('lesson', '')}" for l in lessons)])
    if has_secret(everything):
        raise ChatError("That looks like it contains a secret (a key, token or password). Rewrite it without the secret.")
    if not summary:
        raise ChatError("Say what this chat was about, what's done and what's left, so the next chat can pick it up.")
    now = dt.datetime.now()
    saved: list[str] = []
    from . import privacy

    try:  # both, before anything is written: it's all saved or none of it
        daily = privacy.place(ws, f"memory/{now:%Y-%m-%d}.md")
        person = privacy.place(ws, "USER.md") if memory or about_human else None
    except privacy.NotPrivate as error:
        raise ChatError(str(error)) from None
    shown = lambda path: path.relative_to(ws.root).as_posix()  # noqa: E731

    note = [f"## {now:%H:%M} · Closed chat: {title}", summary]
    if next_steps:
        note += ["Still to do:", *(f"- {s}" for s in next_steps)]
    note.append("(The whole chat is kept in History on the dashboard, `/history` in the terminal.)")
    privacy.append(daily, "\n".join(note))
    saved.append(f"summary and next steps in {shown(daily)}")

    heading = f"### From a closed chat ({now:%Y-%m-%d}): {title}"
    if memory:  # MEMORY.md travels with the project and is read in groups, so nothing from a private chat goes there by itself
        privacy.append(person, "\n".join([f"{heading} (facts; move what others may read to MEMORY.md)", *(f"- {m}" for m in memory)]))
        saved.append(f"{len(memory)} fact(s) in {shown(person)}, which stays private")
    if about_human:
        privacy.append(person, "\n".join([heading, *(f"- {m}" for m in about_human)]))
        saved.append(f"{len(about_human)} note(s) about your human in {shown(person)}")

    from . import experience

    kept = 0
    for lesson in lessons:
        try:
            experience.record_learned(ws, str(lesson.get("title") or ""), str(lesson.get("lesson") or ""),
                                      str(lesson.get("kind") or "tip"), lesson.get("tags"), bool(lesson.get("private")), since)
            kept += 1
        except ExperienceError as error:
            saved.append(f"skipped a lesson: {error}")
    if kept:
        saved.append(f"{kept} lesson(s) in your experience, private until your human reviews them")
    return saved


def _new_chat(ws: Workspace, args: dict) -> str:
    channel = getattr(tools.RUNTIME, "channel", None) or getenv("CHANNEL")
    session = getattr(tools.RUNTIME, "session", None) or getenv("SESSION")
    if channel == "heartbeat":
        return "A check-in has no chat to close."
    if not session:
        return "There is no conversation to start over from here."
    from .policy import shared_now

    if shared_now(ws, channel):  # what it writes there is read in every conversation, so other people's words stay out
        saved = ["this chat in History, and nothing in your memory files, because other people write here"]
    else:
        try:
            saved = carry_over(ws, args)
        except ChatError as error:
            return f"Nothing was saved and the chat goes on: {error}"
    request_path(ws, session).write_text(json.dumps({"title": str(args.get("title") or "")[:120],
                                                     "summary": str(args.get("summary") or "")[:SUMMARY_CHARS]}),
                                         encoding="utf-8")
    return ("Saved: " + "; ".join(saved) + ". The old chat moves to History and a fresh one starts as soon as you finish "
            "this reply, so end with a short goodbye and don't start new work.")


def _history_here(ws: Workspace) -> list[dict]:
    """A shared conversation can look back on itself, never on the owner's other chats, nor on this one from before it was
    shared. A chat saved without saying who could read it counts as private."""
    from .policy import SHARED, shared_now

    from . import presets

    found = history(ws)
    if not presets.private(ws):  # what was said while Private was on isn't for a brain that may think elsewhere
        found = [m for m in found if not any(e.get("private") for e in handoff.entries(ws, "session", ws.sessions_dir / "archive" / m["id"]))]
    if not shared_now(ws, getattr(tools.RUNTIME, "channel", None)):
        return found
    session = getattr(tools.RUNTIME, "session", None)
    return [m for m in found if session and m.get("session") == session and m.get("access") == SHARED]


def _recall_chats(ws: Workspace, args: dict) -> str:
    """Look through saved chats: a list (optionally matching `query`), or one chat read in full with `id`."""
    wanted = str(args.get("id") or "").strip()
    if wanted and wanted not in {m["id"] for m in _history_here(ws)}:
        return "That saved chat is gone, or it belongs to another conversation."
    if wanted:
        try:
            shown = view(ws, wanted)
        except ChatError as error:
            return str(error)
        meta = shown["archived"]
        limit = max(1, min(int(args.get("max_messages") or 40), 200))
        lines = [f"{b['role']}: {_first_words(b['text'], 1500)}" for b in shown["messages"] if b["text"]][-limit:]
        head = f"Saved chat {meta.get('id')}: {meta.get('title')} ({meta.get('turns', 0)} messages from your human)"
        if meta.get("summary"):
            head += f"\nSummary: {meta['summary']}"
        return head + "\n\n" + "\n\n".join(lines) + "\n\n(Your human can pick it up again from History; you can't resume it yourself.)"
    query = str(args.get("query") or "").strip().lower()
    words = query.split()
    found = []
    for meta in _history_here(ws):
        hay = " ".join(str(meta.get(k, "")) for k in ("title", "summary", "preview")).lower()
        if words and not all(w in hay for w in words):
            try:  # a word may only appear deeper in the conversation
                body = " ".join(b["text"] for b in view(ws, meta["id"])["messages"]).lower()
            except ChatError:
                continue
            if not all(w in hay or w in body for w in words):
                continue
        found.append(meta)
    found = found[: max(1, min(int(args.get("limit") or 15), 50))]
    if not found:
        return "No saved chats match." if words else "No saved chats yet."
    rows = [f"- {m['id']} · {dt.datetime.fromtimestamp(float(m.get('archived_at') or 0)):%Y-%m-%d %H:%M} · {m.get('title')} "
            f"({m.get('turns', 0)} msgs)" + (f"\n  {m['summary'][:300]}" if m.get("summary") else f"\n  ended: {m.get('preview', '')}")
            for m in found]
    return "\n".join(rows) + "\n\nRead one in full with recall_chats(id=...)."


def tool_list() -> list[Tool]:
    return [Tool(
        "recall_chats",
        "Look through your saved chat history (chats closed with /new or new_chat). With `query`, list saved chats about it "
        "(matching titles, summaries and what was said); with nothing, list the latest; with `id`, read one chat. Use it when "
        "your human asks what happened before, or to find something said in an older chat.",
        _schema({"query": {"type": "string"}, "id": {"type": "string"}, "limit": {"type": "integer"},
                 "max_messages": {"type": "integer", "description": "with id: how many of the last messages to read"}}, []),
        _recall_chats,
    ), Tool(
        "new_chat",
        "Close this chat and start a fresh one, like /new, but first write down what must survive. Use it when your human asks "
        "for a new chat, or when this one has grown long or wandered far from its start. The old chat is saved to History "
        "(your human can reopen it); the fresh one starts empty, so put everything the next chat needs in the arguments: "
        "`summary` (what this was about, what's done, decisions), `next_steps`, `memory` (lasting facts, kept in USER.md), "
        "`about_human` (what you learned about them, for USER.md) and `lessons`. Never include secrets. It takes effect after "
        "your reply, so finish with a short goodbye.",
        _schema({
            "title": {"type": "string", "description": "a few words naming this chat, shown in History"},
            "summary": {"type": "string", "description": "what this chat was about, what's done, what was decided"},
            "next_steps": {"type": "array", "items": {"type": "string"}, "description": "what is still to do"},
            "memory": {"type": "array", "items": {"type": "string"}, "description": "lasting facts worth keeping, private until moved to MEMORY.md"},
            "about_human": {"type": "array", "items": {"type": "string"},
                            "description": "preferences or facts about your human, for USER.md"},
            "lessons": {"type": "array", "description": "reusable lessons, saved to your experience",
                        "items": _schema({"title": {"type": "string"}, "lesson": {"type": "string"},
                                          "kind": {"type": "string", "enum": ["tip", "pitfall", "success"]}},
                                         ["title", "lesson"])},
        }, ["summary"]),
        _new_chat,
    )]
