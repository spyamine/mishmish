"""Telling the owner about tracked work, wherever it was started from.

A notice goes to the private chats of accounts linked to the owner. It only informs: an answer comes back as a command
in that chat and goes through WorkService like any other. Each notice is sent to each account at most once, and the link
and the reason for sending are both checked again just before it leaves.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from . import handoff, owner
from .net import http_json
from .workspace import Workspace

LIMIT = 1900  # fits one message in either app


def _telegram(token: str, person: str, text: str) -> None:
    http_json("POST", f"https://api.telegram.org/bot{token}/sendMessage", {"chat_id": int(person), "text": text})  # their private chat


def _discord(token: str, person: str, text: str) -> None:
    auth = {"Authorization": f"Bot {token}"}
    room = http_json("POST", "https://discord.com/api/v10/users/@me/channels", {"recipient_id": person}, headers=auth)
    http_json("POST", f"https://discord.com/api/v10/channels/{room['id']}/messages", {"content": text}, headers=auth)


SENDERS = {"telegram": _telegram, "discord": _discord}


def recipients(ws: Workspace) -> list[tuple[str, str]]:
    """(channel, account) for every private chat that is the owner's right now."""
    return [(account["channel"], account["id"]) for account in owner.accounts(ws)
            if ws.config[account["channel"]].get("enabled") and owner.is_you(ws, account["channel"], account["id"])
            and ws.credential(f"{account['channel']}_bot_token")]


def deliver(ws: Workspace, key: str, text: str, wanted: Callable[[], bool] = lambda: True) -> None:
    """Send `text` once per account for `key`. A send that fails can be tried again. It never raises."""
    from .tasks import Tasks

    store = Tasks(ws)
    for channel, person in recipients(Workspace(ws.root)):
        try:
            fresh = Workspace(ws.root)
            if not wanted() or (channel, person) not in recipients(fresh):
                continue
            with store._db() as db:
                if not db.execute("INSERT OR IGNORE INTO work_notices VALUES (?, ?, ?, ?)",
                                  (key, channel, person, time.time())).rowcount:
                    continue
            try:
                SENDERS[channel](fresh.credential(f"{channel}_bot_token"), person, text[:LIMIT])
            except Exception:
                with store._db() as db:
                    db.execute("DELETE FROM work_notices WHERE approval = ? AND channel = ? AND person = ?", (key, channel, person))
        except Exception:
            pass  # a notice that can't be sent must not stop the work; the request is still listed


def approval_requested(ws: Workspace, task: str, number: int, approval_id: str) -> threading.Thread | None:
    """Ask the owner's linked chats about one pending approval, without holding up the worker."""
    from .tasks import Tasks

    store = Tasks(ws)

    def pending():
        with store._db() as db:
            if not store.active_attempt(db, task, number):
                return None
            return db.execute("""SELECT summary FROM work_approvals WHERE id = ? AND task = ? AND attempt = ?
                                 AND state = 'pending' AND expires > ?""", (approval_id, task, number, time.time())).fetchone()

    try:
        row = pending()
        if row is None or not recipients(Workspace(ws.root)):
            return None
        command = f"/delegate approve {task} {number} {approval_id} yes|no"
        head = f"Task {task} · attempt {number} needs your approval.\n"
        text = head + handoff.redacted(ws, row["summary"], LIMIT - len(head) - len(command) - 1) + "\n" + command
    except Exception:
        return None
    thread = threading.Thread(target=deliver, args=(ws, approval_id, text, lambda: pending() is not None))
    thread.start()
    return thread
