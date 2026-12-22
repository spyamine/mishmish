"""Changing mishmish's own settings by talking to it (2026-12-09 spec, sections 7 and 8).

The owner asked for changes to take effect right away, in any chat with them: terminal, dashboard, Telegram, Discord. So
each change applies at once and says what it did, with an undo. Two limits stay:

- Only the settings in ALLOWED can change. Which program runs, where traffic and keys go, who may talk to the bot, and
  the safety rules would hand over the computer rather than the brain, so a web page or file the brain read can never
  change those this way. A setting added to mishmish later is refused until someone adds it here on purpose.
- Nothing changes during a scheduled check-in (nobody asked), from a helper, or from legume mode (its own short tool list).

Every change is recorded in settings-changes.jsonl, which stays on this computer: the dashboard lists it with Undo, and
the agent's protected-settings guard keeps what was recorded here (see bless_recorded).
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, Callable

from .tools import RUNTIME, Tool, _schema
from .workspace import Workspace

TOOL_NAMES = ("change_settings", "show_settings", "undo_settings_change")
CHANGES_FILE = "settings-changes.jsonl"
KEEP = 200  # changes kept in the file


# ----------------------------------------------------------------------------- what may change, and how it's checked
def _bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if str(value).strip().lower() in ("true", "false"):
        return str(value).strip().lower() == "true"
    raise ValueError("expects true or false")


def _number(low: float, high: float | None = None, whole: bool = False) -> Callable[[Any], Any]:
    def check(value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("expects a number")
        try:
            number = int(str(value)) if whole else float(str(value))
        except ValueError:
            raise ValueError("expects " + ("a whole number" if whole else "a number")) from None
        if number < low or (high is not None and number > high):
            raise ValueError(f"expects a number from {low:g}" + (f" to {high:g}" if high is not None else " up"))
        return number
    return check


def _text(value: Any) -> str:
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        raise ValueError("expects some text")
    return str(value)


def _one_of(*choices: str) -> Callable[[Any], str]:
    def check(value: Any) -> str:
        if str(value).strip().lower() not in choices:
            raise ValueError(f"expects one of: {', '.join(choices)}")
        return str(value).strip().lower()
    return check


def _only_off(value: Any) -> bool:
    if _bool(value) is not False:
        raise ValueError("can only be switched off from a chat. Switch it on with mishmish config chat.change_settings "
                         "true or on the dashboard")
    return False


def _allowed() -> dict[str, Callable[[Any], Any]]:
    from . import brains, learning, schedule

    rules: dict[str, Callable[[Any], Any]] = {
        "brains.chain": lambda v: v,  # checked by brain_cli.set_chain
        "brains.level": _one_of("everyday", "strong", "off"),
        "brains.mode": _one_of(*brains.MODES),
        "brains.warn_percent": _number(1, 100), "brains.switch_percent": _number(1, 100),
        "brains.last_words_percent": _number(1, 100), "brains.free_checkins": _bool, "brains.legume.enabled": _bool,
        "max_steps": _number(1, whole=True),
        "heartbeat.enabled": _bool, "heartbeat.every_minutes": _number(1, whole=True), "heartbeat.active_hours": _text,
        "heartbeat.timezone": lambda v: schedule.zone(str(v)).name if v else "", "heartbeat.max_minutes": _number(1, whole=True),
        "heartbeat.notify": _bool, "heartbeat.fresh_session": _bool,
        "experience.auto_recall": _bool, "experience.recall_limit": _number(0, whole=True), "experience.min_score": _number(0),
        "learning.mode": _one_of(*learning.MODES), "learning.every_turns": _number(1, whole=True),
        "statusline.enabled": _bool, "statusline.items": lambda v: v,  # checked by statusline.set_items
        "chat.show_commands": _bool, "chat.change_settings": _only_off,
        "shell.timeout": _number(1, whole=True),
        "anthropic.thinking": _bool, "anthropic.effort": _text, "anthropic.server_fallbacks": _bool,
        "anthropic.compaction": _bool, "openai.reasoning_effort": _text, "openai.max_history_chars": _number(1000, whole=True),
        "telegram.status_messages": _bool, "telegram.show_tool_calls": _bool,
        "discord.status_messages": _bool, "discord.show_tool_calls": _bool,
    }
    for kind in ("codex", "claude_code"):
        rules[f"brains.account.{kind}"] = _text
    for kind in brains.KINDS:
        if kind != "ollama":
            rules[f"brains.models.{kind}.everyday"] = _text
            rules[f"brains.models.{kind}.strong"] = _text
            rules[f"brains.models.{kind}.chat"] = _one_of("everyday", "strong")
    return rules


def allowed_settings() -> list[str]:
    return sorted(_allowed())


# ----------------------------------------------------------------------------- reading and writing one setting
def enabled(ws: Workspace) -> bool:
    chat = ws.config.get("chat")
    return not (isinstance(chat, dict) and chat.get("change_settings") is False)


def _nested(key: str, value: Any) -> dict:
    node: Any = value
    for part in reversed(key.split(".")):
        node = {part: node}
    return node


def _current(ws: Workspace, setting: str) -> Any:
    from . import accounts, brains

    if setting == "brains.chain":
        return brains.chain_setting(ws)
    if setting == "brains.level":
        return brains.level(ws)
    if setting.startswith("brains.account."):
        return accounts.current(ws, setting.rsplit(".", 1)[1])
    node: Any = ws.config
    for part in setting.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node


def _write(ws: Workspace, setting: str, value: Any) -> None:
    """Puts a value back exactly (undo), replacing rather than merging lists and dicts."""
    from . import brain_cli

    if setting.startswith("brains.account."):
        brain_cli.use_account(ws, setting.rsplit(".", 1)[1], str(value), project_only=False)
        return
    ws.save_config(_nested(setting, None))
    if value is not None:
        ws.save_config(_nested(setting, value))


def _apply(ws: Workspace, setting: str, value: Any) -> None:
    """The same setters the commands and the dashboard use, so the checks are the same everywhere."""
    from . import brain_cli, statusline

    if setting == "brains.chain":
        entries = value.split() if isinstance(value, str) else value
        if entries in ("off", ["off"], None, []):
            brain_cli.clear_chain(ws)
        elif isinstance(entries, list):
            brain_cli.set_chain(ws, [str(e) for e in entries])
        else:
            raise ValueError("expects a list of brains, e.g. [\"g-account\", \"bberry\", \"codex\"], or \"off\"")
    elif setting == "brains.level":
        brain_cli.set_level(ws, value)
    elif setting == "brains.mode":
        brain_cli.set_mode(ws, value)
    elif setting.startswith("brains.account."):
        brain_cli.use_account(ws, setting.rsplit(".", 1)[1], value, project_only=False)
    elif setting == "statusline.items":
        if not isinstance(value, list):
            raise ValueError("expects a list of elements, e.g. [\"brain\", \"usage\"]")
        try:
            statusline.set_items(ws, [str(v) for v in value])
        except statusline.StatuslineError as e:
            raise ValueError(str(e)) from None
    else:
        ws.save_config(_nested(setting, value))


def _shown(value: Any) -> str:
    if value is None or value == []:
        return "not set"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    if isinstance(value, bool):
        return "on" if value else "off"
    return str(value)


def _refusal(ws: Workspace, setting: str) -> str | None:
    if RUNTIME.channel == "heartbeat":
        return "✗ Settings don't change during a scheduled check-in: nobody asked for it there."
    if not enabled(ws):
        return ("✗ Changing settings from the chat is off. Your human can switch it on with mishmish config "
                "chat.change_settings true, or on the dashboard.")
    if setting not in _allowed():
        if _current(ws, setting) is None and not _exists(ws, setting):
            return f"✗ There's no setting called {setting} that I can change. show_settings lists them."
        return (f"✗ I can't change {setting} from a chat: it decides what runs, where your data goes, who can talk to "
                f"me or what is allowed. Change it with mishmish config {setting} VALUE or on the dashboard.")
    return None


def _exists(ws: Workspace, setting: str) -> bool:
    node: Any = ws.config
    for part in setting.split("."):
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


def _record(ws: Workspace, entry: dict) -> None:
    path = ws.root / CHANGES_FILE
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    lines = (lines + [json.dumps(entry, ensure_ascii=False)])[-KEEP:]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _entries(ws: Workspace) -> list[dict]:
    path = ws.root / CHANGES_FILE
    found = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict) and isinstance(item.get("setting"), str):
                found.append(item)
    except OSError:
        pass
    return found


# ----------------------------------------------------------------------------- the actions
def change(ws: Workspace, setting: str, value: Any, everywhere: bool = False) -> str:
    """Apply one change at once. Returns one line for the brain to pass on."""
    setting = str(setting).strip()
    refused = _refusal(ws, setting)
    if refused:
        return refused
    try:
        value = _allowed()[setting](value)
        before = _current(ws, setting)
        _apply(ws, setting, value)
    except ValueError as e:
        return f"✗ {setting} {e}" if str(e).startswith("expects") or str(e).startswith("can only") else f"✗ {e}"
    after = _current(ws, setting)
    _record(ws, {"id": uuid.uuid4().hex[:8], "time": time.time(), "session": getattr(RUNTIME, "session", None),
                 "setting": setting, "before": before, "after": after})
    line = f"✓ {setting}: {_shown(before)} → {_shown(after)}. Say undo to put it back."
    if everywhere and setting.startswith("brains."):
        line += " " + _share(ws, setting, after)
    return line


def _share(ws: Workspace, setting: str, value: Any) -> str:
    """Only the setting that just changed goes to this computer's shared brain settings. brain_cli.everywhere copies the
    whole section, and the guard never looks at the shared file: a hand edit it would undo at the end of the turn (a
    brain slipping in claude_command, say) would survive there."""
    from . import homestore
    from .workspace import _deep_merge

    if setting.startswith("brains.account."):
        return "That account is now the one in use in every project on this computer."  # use_account did it already
    homestore.set_computer_brains(_deep_merge(homestore.computer_brains(), _nested(setting.split(".", 1)[1], value)))
    return "Every project on this computer uses it too, unless one sets its own."


def recent(ws: Workspace, limit: int = 10) -> list[dict]:
    """The latest changes, newest first, without the undos themselves. Only settings in ALLOWED: the file sits in the
    project's folder, where a brain can write, so a line about anything else was not made here and is never shown."""
    allowed = _allowed()
    entries = [e for e in _entries(ws) if e["setting"] in allowed]
    undone = {e.get("undo_of") for e in entries if e.get("undo_of")}
    return [dict(e, undone=e.get("id") in undone) for e in reversed(entries) if not e.get("undo_of")][:limit]


def _default(setting: str) -> Any:
    from .workspace import DEFAULT_CONFIG

    node: Any = DEFAULT_CONFIG
    for part in setting.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node


def _put_back(ws: Workspace, setting: str, value: Any) -> None:
    """An undo is checked like a new change, since the line it reads may not be one change() wrote."""
    rule = _allowed()[setting]
    if value is None:  # "not set" means the default, which must itself be a value the chat could choose
        if _default(setting) is not None:
            rule(_default(setting))
        if setting in ("brains.chain", "brains.level"):
            _apply(ws, setting, "off")
        else:
            _write(ws, setting, None)
        return
    _apply(ws, setting, rule(value))


def undo(ws: Workspace, change_id: str | None = None) -> str:
    """Put back what one change replaced: the given one, or the latest that hasn't been undone."""
    candidates = [e for e in recent(ws, KEEP) if not e["undone"] and (change_id is None or e.get("id") == change_id)]
    if not candidates:
        return "✗ Nothing to undo." if change_id is None else f"✗ No change called {change_id} to undo."
    entry = candidates[0]
    try:
        _put_back(ws, entry["setting"], entry["before"])
    except ValueError as e:
        why = f"it {e}" if str(e).startswith(("expects", "can only")) else str(e).rstrip(".")
        return f"✗ I can't put {entry['setting']} back to {_shown(entry['before'])}: {why}."
    _record(ws, {"id": uuid.uuid4().hex[:8], "time": time.time(), "session": getattr(RUNTIME, "session", None),
                 "setting": entry["setting"], "before": entry["after"], "after": entry["before"], "undo_of": entry["id"]})
    return f"↩ {entry['setting']} is back to {_shown(entry['before'])}."


def show(ws: Workspace) -> str:
    from . import accounts, brain_cli, brains

    chain = brains.resolve_chain(ws)
    wanted = brains.chain_setting(ws)
    lines = [
        "Brains: " + ("your list: " if wanted else "the automatic chain: ")
        + ", ".join(brain_cli.shown_name(ws, s) for s in chain),
        f"Level: {brains.level(ws) or 'each brain uses its own chat model'}",
        f"Switching: {'auto (your list)' if wanted else brains.mode(ws)}",
        "Models: " + "; ".join(f"{brain_cli.shown_name(ws, s)} everyday {s.everyday_model or 'default'}, strong "
                               f"{s.strong_model or 'default'}" for s in chain if not s.is_local),
        "Accounts in use: " + ", ".join(f"{k} {accounts.current(ws, k)}" for k in accounts.ENV_VAR),
        f"Learning: {_current(ws, 'learning.mode')} · status line: {_shown(_current(ws, 'statusline.items'))}"
        f" · check-ins: {_shown(_current(ws, 'heartbeat.enabled'))}",
        "Changing settings from the chat: " + ("on" if enabled(ws) else "off"),
    ]
    return "\n".join(lines)


def bless_recorded(ws: Workspace, session: str | None, since: float, baseline: dict) -> None:
    """Changes recorded through change_settings during this turn are the owner's, so the protected-settings guard keeps
    them. The record sits in the project's folder, where a brain can write, so a line is believed only as far as
    change() itself could have written it: the option was on when the turn began (`baseline` is the guard's copy from
    then), the setting is in ALLOWED, and what's on disk now is exactly the value the line names, one that setting's
    check accepts unchanged. A brain gains nothing by forging one that it couldn't get from the tool. Never raises."""
    if (baseline.get("chat") or {}).get("change_settings") is False:
        return
    try:
        from .workspace import LOCAL_CONFIG_FILE

        local = ws._read_json(LOCAL_CONFIG_FILE)
    except (OSError, ValueError):
        return
    for entry in _entries(ws):
        setting = entry.get("setting")
        try:
            fresh = float(entry.get("time") or 0) >= since
        except (TypeError, ValueError):
            continue
        if entry.get("session") != session or not fresh or not _could_write(setting) or setting.startswith("brains.account."):
            continue  # the account in use lives in this computer's shared settings, which the guard doesn't touch
        value = _lookup(local, setting)
        if entry.get("after") == value and _could_write(setting, value):
            ws._accept_owner_change(_nested(setting, value))


def _lookup(node: Any, setting: str) -> Any:
    for part in setting.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node


_UNSET = object()


def _could_write(setting: Any, value: Any = _UNSET) -> bool:
    """Whether change() could have left this value in config.local.json (with no value: whether it may change at all)."""
    rules = _allowed()
    if setting not in rules:
        return False
    if value is _UNSET:
        return True
    if value is None:
        return setting in ("brains.chain", "brains.level")  # "off"
    if setting in ("brains.chain", "statusline.items"):
        return isinstance(value, list) and all(isinstance(v, str) for v in value)
    try:
        checked = rules[setting](value)
    except (ValueError, TypeError):
        return False
    return checked == value and type(checked) is type(value)  # change() stores what the check returns: "90" isn't 90


# ----------------------------------------------------------------------------- the tools
def _change_tool(ws: Workspace, args: dict) -> str:
    changes = args.get("changes")
    if not isinstance(changes, list) or not changes:
        return "Give changes: a list of {setting, value}."
    lines = [change(ws, str(c.get("setting") or ""), c.get("value"), bool(args.get("everywhere")))
             for c in changes if isinstance(c, dict)]
    return "\n".join(lines)


def _undo_tool(ws: Workspace, args: dict) -> str:
    if RUNTIME.channel == "heartbeat" or not enabled(ws):
        return _refusal(ws, "brains.mode") or "✗ Not now."
    return undo(ws, str(args["id"]) if args.get("id") else None)


def tool_list() -> list[Tool]:
    return [
        Tool("change_settings",
             "Change your own settings when your human asks, in plain words or with a command. Each change takes effect at "
             "once: pass on the line it returns, which says how to undo it. `changes` is a list of {setting, value}. "
             "brains.chain is the list of brains to use in order, accounts included, e.g. [\"g-account\", \"bberry\", "
             "\"codex\"] (an account name, kind@account, or a kind for its account in use) or \"off\"; brains.level is "
             "everyday (Sonnet, sol) or strong (Opus, astra) on every brain; brains.account.claude_code picks the account "
             "in use. Set `everywhere` to true when they want it in every project. Settings you can change: "
             + ", ".join(allowed_settings()) + ". Anything else (which program runs, where data goes, who may talk to "
             "you, safety) is refused: tell them where to change it instead.",
             _schema({"changes": {"type": "array", "items": _schema({"setting": {"type": "string"}, "value": {}},
                                                                     ["setting", "value"])},
                      "everywhere": {"type": "boolean", "description": "also use the brain settings in every project"}},
                     ["changes"]),
             _change_tool),
        Tool("show_settings", "Your current settings that matter most: the brains and their order, the level, switching, "
                              "models, accounts. Use it before answering what you're using, instead of guessing.",
             _schema({}, []), lambda ws, args: show(ws)),
        Tool("undo_settings_change", "Undo the latest settings change (or the one with this `id`), when your human asks.",
             _schema({"id": {"type": "string"}}, []), _undo_tool),
    ]
