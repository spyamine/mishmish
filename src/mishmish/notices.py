"""Telling someone something, whatever it is about: a check, an approval or a mission.

Each message is written down once per recipient before it is sent, so a retry goes only to those it hasn't reached, also after
a restart. Whether the recipient may still see it, and whether there is still a reason to send it, are both looked at again just
before it leaves. A crash in the middle of a send can repeat it: a message twice is better than one that is lost.

A notice only informs. An answer comes back as a command and goes through the same rules as any other.
"""

from __future__ import annotations

import os
import threading
import time

from . import handoff, net, owner, registry
from .workspace import Workspace

OWNER, ALERTS = "owner", "alerts"  # the owner's linked private chats, or the places set up for alerts
LIMIT = 1900  # a notice of ours fits one message in any app
SIZES = {"telegram": 4096, "discord": 2000, "webhook": 2000}
RETRY_AFTER = (60, 300, 900, 3600)  # seconds, and then every hour
GIVE_UP = 24 * 3600
HELD = 600  # a send that takes longer than this was cut off
TABLE = """CREATE TABLE work_messages (
    key TEXT NOT NULL, channel TEXT NOT NULL, person TEXT NOT NULL, audience TEXT NOT NULL, kind TEXT NOT NULL,
    text TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'waiting', part INTEGER NOT NULL DEFAULT 0, tries INTEGER NOT NULL DEFAULT 0,
    next_at REAL NOT NULL, error TEXT NOT NULL DEFAULT '', holder INTEGER, held_at REAL, created_at REAL NOT NULL, sent_at REAL,
    PRIMARY KEY (key, channel, person))"""


def _telegram(token: str, person: str, text: str) -> None:
    chat = int(person) if person.lstrip("-").isdigit() else person
    net.http_json("POST", f"https://api.telegram.org/bot{token}/sendMessage", {"chat_id": chat, "text": text})


def _discord(token: str, person: str, text: str) -> None:
    auth = {"Authorization": f"Bot {token}"}
    room = net.http_json("POST", "https://discord.com/api/v10/users/@me/channels", {"recipient_id": person}, headers=auth)
    net.http_json("POST", f"https://discord.com/api/v10/channels/{room['id']}/messages", {"content": text}, headers=auth)


def _webhook(url: str, name: str, text: str) -> None:
    net.http_json("POST", url, {"content": text, "username": name})


SENDERS = {"telegram": _telegram, "discord": _discord, "webhook": _webhook}
SECRETS = {"telegram": "telegram_bot_token", "discord": "discord_bot_token", "webhook": "discord_webhook_url"}


def recipients(ws: Workspace, audience: str = OWNER) -> list[tuple[str, str]]:
    """(channel, person) for everyone who gets such a message right now."""
    if audience == ALERTS:
        chats = ws.config["telegram"].get("notify_chat_ids") or [] if ws.credential(SECRETS["telegram"]) else []
        return [("telegram", str(chat)) for chat in chats] + ([("webhook", "")] if ws.credential(SECRETS["webhook"]) else [])
    return [(account["channel"], account["id"]) for account in owner.accounts(ws)
            if ws.config[account["channel"]].get("enabled") and owner.is_you(ws, account["channel"], account["id"])
            and ws.credential(SECRETS[account["channel"]])]


# ----------------------------------------------------------------------------- is there still a reason to send it?
def _approval_pending(store, db, key: str) -> bool:
    row = db.execute("SELECT task, attempt FROM work_approvals WHERE id = ? AND state = 'pending' AND expires > ?",
                     (key, time.time())).fetchone()
    return row is not None and store.active_attempt(db, row["task"], row["attempt"])


def _mission_stands(store, db, key: str) -> bool:
    """Is the mission still where the message says?"""
    from .missions import Missions

    _, mission, _, state = key.split(":")
    return Missions(store.ws)._read(db, mission)["state"] == state


def _check_stands(store, db, key: str) -> bool:
    """Is this still the last thing to know about the check? What a check-in had to say stands by itself, whatever the next one finds."""
    from .watches import HEARTBEAT, UNHEALTHY

    _, watch, run = key.split(":")
    state = db.execute("SELECT message FROM watch_state WHERE watch = ?", (watch,)).fetchone()
    if state and state["message"] == key:
        return True
    return watch == HEARTBEAT and db.execute("SELECT 1 FROM watch_runs WHERE id = ? AND outcome = ?", (run, UNHEALTHY)).fetchone() is not None


WANTED = {"approval": _approval_pending, "mission": _mission_stands, "watch": _check_stands}


def _kind(row) -> str:
    return row["kind"] or ("watch" if row["key"].startswith("watch:") else "")


# ----------------------------------------------------------------------------- the one way out
def enqueue(db, ws: Workspace, key: str, text: str, audience: str = OWNER, kind: str = "") -> int:
    """Write a message down for everyone who gets it, in the transaction that made it necessary. The same key is never sent twice."""
    now = time.time()
    return sum(db.execute("""INSERT OR IGNORE INTO work_messages (key, channel, person, audience, kind, text, next_at, created_at)
                             VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", (key, channel, person, audience, kind, text, now, now)).rowcount
               for channel, person in recipients(Workspace(ws.root), audience))


def _due(db, now: float, key: str | None) -> list:
    from .tasks import _alive

    def leaving(row) -> bool:
        return row["state"] == "sending" and _alive(row["holder"]) and row["held_at"] >= now - HELD

    def about(row) -> tuple:
        return row["key"].rpartition(":")[0], row["channel"], row["person"]

    rows = db.execute("SELECT * FROM work_messages WHERE state IN ('waiting', 'sending') ORDER BY rowid").fetchall()
    # What another process is sending about the same check arrives first, or "fine again" could come before what was wrong.
    busy = {about(row) for row in rows if leaving(row) and _kind(row) == "watch"}
    return [row for row in rows if (key is None or row["key"] == key) and not leaving(row) and about(row) not in busy
            and (row["state"] == "sending" or row["next_at"] <= now)]


def _refused(store, ws: Workspace, row) -> str:
    """Why this message must not leave any more, or ""."""
    if (row["channel"], row["person"]) not in recipients(ws, row["audience"]):
        return "They may no longer get it."
    if _kind(row) in WANTED:
        with store._db() as db:
            if not WANTED[_kind(row)](store, db, row["key"]):
                return "Something newer was found before it could be sent." if _kind(row) == "watch" else "There was no reason to send it any more."
    return ""


def flush(ws: Workspace, key: str | None = None, now: float | None = None) -> tuple[str, ...]:
    """Send what is due, of `key` only if given. Returns the channels it reached. It never raises."""
    from .tasks import Tasks

    store, reached = Tasks(ws), []
    if not store.path.is_file() or registry.refusal(ws):  # a copied folder has a copy of what another project had to say
        return ()
    moment = time.time() if now is None else now
    try:
        with store._db() as db:
            due = _due(db, moment, key)
        for row in due:
            if _send(store, ws, row, moment):
                reached.append("discord" if row["channel"] == "webhook" else row["channel"])
    except Exception:
        pass  # what can't be sent must not stop the work it is about. It stays written down.
    return tuple(dict.fromkeys(reached))


def _send(store, ws: Workspace, row, now: float) -> bool:
    this = (row["key"], row["channel"], row["person"])

    def update(what: str, *values) -> int:
        with store._db() as db:
            return db.execute(f"UPDATE work_messages SET {what} WHERE key = ? AND channel = ? AND person = ?", (*values, *this)).rowcount

    with store._db() as db:
        if not db.execute("""UPDATE work_messages SET state = 'sending', holder = ?, held_at = ? WHERE key = ? AND channel = ?
                             AND person = ? AND state = ? AND held_at IS ?""",
                          (os.getpid(), now, *this, row["state"], row["held_at"])).rowcount:
            return False  # someone else is sending it
    size = SIZES[row["channel"]]
    parts = [row["text"][start:start + size] for start in range(0, len(row["text"]), size)]
    try:
        for number in range(row["part"], len(parts)):  # a long one goes on where it stopped
            fresh = Workspace(ws.root)
            refused = _refused(store, fresh, row)
            if refused:
                update("state = 'dropped', text = '', error = ?", refused)
                return False
            SENDERS[row["channel"]](fresh.credential(SECRETS[row["channel"]]), row["person"] or fresh.name, parts[number])
            update("part = ?", number + 1)
    except Exception as error:
        wait = RETRY_AFTER[min(row["tries"], len(RETRY_AFTER) - 1)]
        over = now + wait > row["created_at"] + GIVE_UP
        update("state = ?, tries = tries + 1, next_at = ?, error = ?", "failed" if over else "waiting", now + wait,
               handoff.redacted(ws, f"{type(error).__name__}: {error}", 200))
        return False
    update("state = 'sent', text = '', error = '', sent_at = ?", now)
    return True


def deliver(ws: Workspace, key: str, text: str, audience: str = OWNER, kind: str = "") -> tuple[str, ...]:
    """Write it down and send it. It never raises."""
    from .tasks import Tasks

    try:
        with Tasks(ws)._db() as db:
            enqueue(db, ws, key, text, audience, kind)
    except Exception:
        return ()
    return flush(ws, key)


def in_background(ws: Workspace, key: str) -> threading.Thread:
    thread = threading.Thread(target=flush, args=(ws, key), name="mishmish-notice")
    thread.start()
    return thread


def status(db, key: str) -> list[dict]:
    """How far a message got, for each recipient."""
    return [dict(row) for row in db.execute("""SELECT channel, person, state, tries, next_at, error, sent_at FROM work_messages
                                               WHERE key = ? ORDER BY rowid""", (key,))]


def approval_requested(ws: Workspace, task: str, number: int, approval_id: str) -> threading.Thread | None:
    """Ask the owner's linked chats about one pending approval, without holding up the worker."""
    from .tasks import Tasks

    store = Tasks(ws)
    try:
        with store._db() as db:
            if not _approval_pending(store, db, approval_id):
                return None
            row = db.execute("SELECT summary FROM work_approvals WHERE id = ? AND task = ? AND attempt = ?",
                             (approval_id, task, number)).fetchone()
            if row is None:
                return None
            command = f"/delegate approve {task} {number} {approval_id} yes|no"
            head = f"Task {task} · attempt {number} needs your approval.\n"
            text = head + handoff.redacted(ws, row["summary"], LIMIT - len(head) - len(command) - 1) + "\n" + command
            if not enqueue(db, ws, approval_id, text, kind="approval"):
                return None
    except Exception:
        return None
    return in_background(ws, approval_id)
