"""What's new: a plain-language changelog that ships inside the package, so it works offline and a project can't change it.

After an update, the next `mishmish chat` shows what's new once, tracked per computer because updates are per computer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources

from . import homestore
from .tools import Tool, _schema
from .workspace import Workspace

HEADING = re.compile(r"^##[ \t]+(\d{4}-\d{2}-\d{2})[ \t]*[·-][ \t]*(.+?)[ \t]*$", re.M)
SEEN_KEY = "whatsnew_seen"
MAX_SHOWN = 5
TOOL_ENTRIES = 3


@dataclass(frozen=True)
class Entry:
    date: str
    title: str
    body: str

    @property
    def id(self) -> str:
        return f"{self.date} {self.title}"


def parse(text: str) -> list[Entry]:
    """Entries in file order, newest first. Anything before the first heading is an introduction, and is ignored."""
    matches = list(HEADING.finditer(text or ""))
    found = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        found.append(Entry(match.group(1), match.group(2), text[match.end():end].strip()))
    return found


def entries() -> list[Entry]:
    """Never raises: a missing or broken changelog must not stop anything, so it just means there's nothing to show."""
    try:
        return parse((resources.files("mishmish") / "assets" / "CHANGELOG.md").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def unseen(found: list[Entry] | None = None) -> list[Entry]:
    """What you haven't seen. Someone new to this feature gets the latest entry, not the whole history."""
    found = entries() if found is None else found
    if not found:
        return []
    seen = homestore.read().get(SEEN_KEY)
    for i, entry in enumerate(found):
        if entry.id == seen:
            return found[:i]
    return found[:1]


def mark_seen(found: list[Entry] | None = None) -> None:
    found = entries() if found is None else found
    if found:
        homestore.update(lambda data: data.__setitem__(SEEN_KEY, found[0].id))


def render(shown: list[Entry]) -> str:
    return "\n\n".join(f"{entry.title} ({entry.date})\n{entry.body}" for entry in shown)


def once_after_update(ws: Workspace) -> str | None:
    """The one-time note, once per update. A mishmish being born hasn't "updated", so it just starts from today."""
    new = unseen()
    if not new:
        return None
    if ws.is_bootstrapping:
        mark_seen()
        return None
    more = f"\n\n…and {len(new) - MAX_SHOWN} more: mishmish whatsnew --all" if len(new) > MAX_SHOWN else ""
    return f"🌸 New since you last looked\n\n{render(new[:MAX_SHOWN])}{more}"


def command_text(show_all: bool = False) -> str:
    """`mishmish whatsnew` and `/whatsnew`. Showing it counts as seeing it."""
    found = entries()
    if not found:
        return "I can't find the list of changes in this copy of mishmish."
    if show_all:
        text = render(found)
    else:
        new = unseen(found)
        seen_before = homestore.read().get(SEEN_KEY) == found[0].id
        text = render(found[:1]) if seen_before else render(new[:MAX_SHOWN])
        if seen_before:
            text = f"Nothing new since you last looked. The latest change:\n\n{text}"
    mark_seen(found)
    return text


def _tool(ws: Workspace, args: dict) -> str:
    """Doesn't count as seen: the brain may not pass all of it on."""
    return render(entries()[:TOOL_ENTRIES]) or "I can't find the list of changes in this copy of mishmish."


def tool_list() -> list[Tool]:
    return [Tool("whats_new", "The latest changes to mishmish itself, in plain language. Use it when your human asks what's "
                              "new, or what changed in an update, instead of guessing.", _schema({}, []), _tool)]
