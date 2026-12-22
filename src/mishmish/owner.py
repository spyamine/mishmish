"""Which chat accounts are you.

Whoever sits at this computer is the owner. A chat account is only that: an account. Being allowed to talk to the mishmish
(`allowed_user_ids`) doesn't make it yours, so an account counts as you once it is linked, here on this computer: by the
one-time pairing code this computer showed, or by your own yes (`mishmish owner`, or the Channels page). Links are kept in
config.local.json. They never come from the project, and no chat or brain can make one.
"""

from __future__ import annotations

from .execution import SCHEDULED
from .workspace import LOCAL_CONFIG_FILE, LOCAL_SECTIONS as CHANNELS, Workspace

LOCAL = ("terminal", "cli", "dashboard")  # you, at this computer
YOU, OTHER, UNREVIEWED = "you", "someone else", "not reviewed"


def _id(value: object) -> str:
    try:
        return str(int(str(value)))
    except (TypeError, ValueError):
        return ""


def _states(config: object, channel: str) -> dict:
    found: object = config
    for key in ("owner", "accounts", channel):
        found = found.get(key) if isinstance(found, dict) else None
    return found if isinstance(found, dict) else {}


def _allowed(ws: Workspace, channel: str) -> list[str]:
    ids = [_id(value) for value in ws.config[channel].get("allowed_user_ids") or []]
    return [i for i in dict.fromkeys(ids) if i]


def _on_disk(ws: Workspace) -> dict:
    """What the file says now. While a turn runs, `ws.config` holds the links from its start."""
    try:
        data = ws._read_json(LOCAL_CONFIG_FILE)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _bound(ws: Workspace) -> bool:
    """Were these links made for this very project? A copied folder has a copy of them, which counts for nothing."""
    from . import registry

    project = registry.identity(ws)
    section = _on_disk(ws).get("owner")
    return bool(project) and (section.get("project") if isinstance(section, dict) else None) in (None, project)


def bind(ws: Workspace, project: str, only_new: bool = False) -> None:
    """Say which project the links that are there belong to."""
    section = _on_disk(ws).get("owner")
    if project and isinstance(section, dict) and section and not (only_new and section.get("project")):
        ws.save_config({"owner": {"project": project}})


def forget_links(ws: Workspace) -> None:
    ws.replace_local_section("owner", {})


def accounts(ws: Workspace) -> list[dict]:
    """Every chat account that may talk to this mishmish, and whose you said it is."""
    found, bound = [], _bound(ws)
    for channel in CHANNELS:
        states = _states(ws.config, channel)
        for person in _allowed(ws, channel):
            state = states.get(person) if bound else None
            found.append({"channel": channel, "id": person, "state": state if state in (YOU, OTHER) else UNREVIEWED})
    return found


def unreviewed(ws: Workspace) -> list[dict]:
    return [account for account in accounts(ws) if account["state"] == UNREVIEWED]


def is_you(ws: Workspace, channel: str | None, person: object) -> bool:
    """Is this person the owner? A link someone just revoked stops counting at once, even for a turn already running."""
    if channel in LOCAL or (channel == SCHEDULED and not person):  # scheduled work is set up by you, for you
        return True
    person = _id(person)
    if channel not in CHANNELS or not person or person not in _allowed(ws, channel):
        return False
    return (_states(ws.config, channel).get(person) == YOU and _states(_on_disk(ws), channel).get(person) == YOU
            and _bound(ws))


def _save(ws: Workspace, channel: str, person: object, state: str) -> str:
    person = _id(person)
    if channel not in CHANNELS or not person:
        raise ValueError("Use: telegram or discord, then the account's number.")
    if person not in _allowed(ws, channel):
        raise ValueError(f"{channel} account {person} can't talk to this mishmish, so there is nothing to link.")
    from . import registry

    refused = registry.refusal(ws)
    if refused:
        raise ValueError(refused)
    ws.save_config({"owner": {"project": registry.identity(ws), "accounts": {channel: {person: state}}}})
    return person


def link(ws: Workspace, channel: str, person: object) -> str:
    person = _save(ws, channel, person, YOU)
    return f"{channel} account {person} is you. In its private chat it can see and manage your work."


def unlink(ws: Workspace, channel: str, person: object) -> str:
    person = _save(ws, channel, person, OTHER)
    return (f"{channel} account {person} is someone else. It can still chat, and can't see your work or private files. "
            f"To stop it chatting too, remove it from {channel}.allowed_user_ids.")


def notice(ws: Workspace) -> str | None:
    waiting = unreviewed(ws)
    if not waiting:
        return None
    names = ", ".join(f"{a['channel']} {a['id']}" for a in waiting)
    return (f"Is this you? {names}. Until you say so, {'it' if len(waiting) == 1 else 'they'} can chat but can't use the shell "
            "or see your work. Review: mishmish owner")


def how_to_link(channel: str, person: object) -> str:
    person = _id(person)
    command = f"mishmish owner link {channel} {person}" if person else "mishmish owner"
    return f"This account isn't linked to the owner. If it is yours, run this on the computer where mishmish lives: {command}"
