"""The status line: one always-visible line under the chat box with the brain, how full its context is, its usage, and
whatever else you ask for (see docs/design/specs/2026-11-03-statusline-design.md).

Reading it never spends usage and never blocks the chat: a background thread gathers the pieces, and the chat box only
shows the latest text. Anything unknown shows as "–"; nothing here is allowed to raise into the chat.

Custom elements run a shell command, so they are the careful part: the command must look read-only, it only runs after
you approved that exact text on this computer (`homestore.approve_command`, never a config file), and it runs in the
background with a short timeout, one line of output, control characters stripped.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from prompt_toolkit.utils import get_cwidth

from . import garden, homestore, usage
from .safety import printable
from .tools import Tool, _schema
from .workspace import DEFAULT_STATUSLINE_ITEMS, Workspace

# name -> what it shows
ELEMENTS: dict[str, str] = {
    "brain": "the brain in use and its model",
    "context": "how full the brain's context window is",
    "usage": "the brain's usage limits (5-hour, weekly) or its spend against a cap",
    "spend": "estimated spend this month (only for brains with a monthly cap)",
    "project": "the project's folder name",
    "git": "the git branch, with * when there are uncommitted changes",
    "heartbeat": "whether scheduled check-ins are on, and how often",
    "channels": "which chat channels (Telegram, Discord) are running",
    "next": "the available fallback and whether switching requires approval",
    "safety": "the safety mode (free, careful or strict)",
    "time": "the time",
    "date": "today's weekday and date",
    "host": "this computer's name",
    "modified": "how many files have uncommitted changes (only inside a git project)",
    "elapsed": "how long this chat has been open",
}
DEFAULT_ITEMS = list(DEFAULT_STATUSLINE_ITEMS)
SEPARATOR = " · "

# words people use for each element, for the quick offline reading of /statusline (see parse_request)
SYNONYMS: dict[str, tuple[str, ...]] = {
    "brain": ("brain", "model", "engine", "llm"),
    "context": ("context", "ctx", "tokens", "window"),
    "usage": ("usage", "limit", "limits", "quota", "5-hour", "weekly", "5h", "rate"),
    "spend": ("spend", "cost", "money", "dollars", "budget", "price"),
    "project": ("project", "folder", "directory", "dir", "workspace"),
    "git": ("git", "branch"),
    "heartbeat": ("heartbeat", "beat", "checkins"),
    "channels": ("channels", "channel", "telegram", "discord"),
    "next": ("next", "fallback", "backup"),
    "safety": ("safety", "approvals"),
    "time": ("time", "clock"),
    "date": ("date", "day", "today"),
    "host": ("host", "hostname", "computer", "machine"),
    "modified": ("modified", "dirty", "uncommitted"),
    "elapsed": ("elapsed", "uptime", "duration", "session"),
}
_WORD_TO_ELEMENT = {word: name for name, words in SYNONYMS.items() for word in words}
_FILLER = {"show", "me", "the", "a", "an", "and", "only", "just", "also", "my", "i", "want", "to", "see", "please", "with",
           "in", "on", "of", "status", "line", "statusline", "bar", "it", "should", "have", "need", "can", "you", "make",
           "set", "use", "display", "put", "for", "is", "be", "like", "would", "some", "info", "information", "level",
           "mode", "left", "size", "current", "used", "remaining", "but", "too", "as", "well"}
_ADDERS = {"add", "include", "plus"}
_REMOVERS = {"no", "not", "without", "hide", "remove", "drop", "minus", "except", "skip", "dont", "don't", "stop"}

CUSTOM_REFRESH = 15.0  # seconds between runs of a custom command
CUSTOM_TIMEOUT = 2.0
CUSTOM_WIDTH = 30  # characters kept from a custom command's output
NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,19}$")
MAX_COMMAND = 300

# What a custom command may be made of: these programs only read. A command that merely looks read-only here can still
# be refused later; this is a first line of defence, and your approval is the second.
READ_ONLY_PROGRAMS = {"git", "wc", "grep", "head", "tail", "cut", "sort", "uniq", "date", "whoami", "hostname",
                      "uptime", "ls", "echo", "pwd", "basename", "dirname", "tr", "df", "du", "uname", "cat", "which"}
READ_ONLY_GIT = {"status", "diff", "log", "branch", "rev-parse", "describe", "rev-list", "shortlog"}
GIT_BRANCH_FLAGS = {"--show-current", "--list", "-l", "-a", "-r", "-v", "-vv", "--all", "--remotes"}
# Flags that write files or run another program, whichever program they belong to (checked as a prefix, as well).
NEVER_FLAGS = ("--output", "--compress-program", "--pre", "--hostname-bin", "--exec", "--ext-diff", "--textconv", "--config",
               "--git-dir", "--work-tree")
# The only long options a status line command may use. GNU programs accept any unambiguous abbreviation (sort --out=x is
# --output=x), so a list of bad names can't be complete: a long option must be on this list, spelled out in full.
SAFE_LONG_OPTIONS = {
    "oneline", "stat", "shortstat", "numstat", "short", "porcelain", "branch", "show-current", "list", "all", "remotes",
    "count", "abbrev-ref", "abbrev", "name-only", "name-status", "no-color", "color", "since", "until", "max-count", "reverse",
    "tags", "always", "long", "no-merges", "merges", "first-parent", "author", "grep", "format", "pretty", "date", "untracked-files",
    "ignore-case", "extended-regexp", "fixed-strings", "invert-match", "line-number", "files-with-matches", "quiet", "no-filename",
    "numeric-sort", "unique", "version-sort", "human-numeric-sort", "ignore-leading-blanks", "field-separator", "key",
    "delimiter", "fields", "bytes", "chars", "lines", "words", "human-readable", "utc", "universal", "iso-8601", "rfc-3339",
    "almost-all", "directory", "classify", "summarize", "total", "no-pager", "cached", "staged", "name", "dirty", "contains",
    "no-abbrev", "decorate", "graph", "skip", "ahead-behind", "version", "help-not",
}
FORBIDDEN_TEXT = ("credentials", ".env", "config.local", ".ssh", "id_rsa", "secret", "token", "password", ".aws", "keychain")
SHELL_TRICKS = (";", "&", ">", "<", "`", "$", "\n", "\r", "||")


class StatuslineError(ValueError):
    """A plain-language reason a request can't be done."""


# ----------------------------------------------------------------------------- settings
def settings(ws: Workspace) -> dict:
    cfg = ws.config.get("statusline") if isinstance(ws.config.get("statusline"), dict) else {}
    items = [i for i in (cfg.get("items") or []) if isinstance(i, str)]
    custom = {k: v for k, v in (cfg.get("custom") or {}).items() if isinstance(v, dict) and isinstance(v.get("command"), str)}
    labels = {k: v for k, v in (cfg.get("labels") or {}).items() if isinstance(k, str) and isinstance(v, str)}
    return {"enabled": cfg.get("enabled") is not False, "items": items if items else list(DEFAULT_ITEMS), "custom": custom,
            "labels": labels}


def known(ws: Workspace) -> list[str]:
    conf = settings(ws)
    return [*ELEMENTS, *conf["custom"], *conf["labels"]]


def check_command(command: str) -> str:
    """The command, cleaned up, or StatuslineError saying why it can't be a status line element."""
    command = (command or "").strip()
    if not command:
        raise StatuslineError("A custom element needs a command.")
    if len(command) > MAX_COMMAND:
        raise StatuslineError(f"That command is too long (over {MAX_COMMAND} characters).")
    if any(trick in command for trick in SHELL_TRICKS):
        raise StatuslineError("A status line command can't chain commands, redirect, or use substitutions. Plain pipes are fine.")
    if not (command.isascii() and command.isprintable()):
        raise StatuslineError("A status line command can only use plain printable ASCII characters.")
    if "\\" in command:
        raise StatuslineError("A status line command can't use backslashes.")
    for part in command.split("|"):
        try:
            tokens = shlex.split(part)
        except ValueError:
            raise StatuslineError("I couldn't read that command (unbalanced quotes).") from None
        if not tokens:
            raise StatuslineError("There is an empty step in that command.")
        # What shlex makes of it, not the raw text: cat cred"entials".json is credentials.json
        if any(word in " ".join(tokens).lower() for word in FORBIDDEN_TEXT) or any(w in command.lower() for w in FORBIDDEN_TEXT):
            raise StatuslineError("A status line command can't touch anything that looks like a secret.")
        program = tokens[0]
        if "/" in program or program not in READ_ONLY_PROGRAMS:  # a bare name only: ./ls or bin/git would run a file from the project
            raise StatuslineError(f"'{program}' isn't on the read-only list for the status line "
                                  f"({', '.join(sorted(READ_ONLY_PROGRAMS))}).")
        for token in tokens[1:]:
            if _outside_project(program, token):
                raise StatuslineError(f"'{token[:40]}' points outside the project. Use paths inside it.")
        _check_flags(program, tokens[1:])
    return command


def _outside_project(program: str, token: str) -> bool:
    """Does this argument point outside the project? Option values count (-f/etc/x, --file=../x), except what is plainly
    a delimiter or a date format."""
    if token.startswith("+"):
        return False  # a date format, like +%H/%M
    if token.startswith("-"):
        if program == "cut" and token.startswith("-d"):
            return False  # a delimiter, like -d/
        return "/" in token or "~" in token or ".." in token
    return token.startswith(("/", "~")) or token == ".." or "../" in token or token.endswith("/..")


def check_operands(command: str, cwd) -> None:
    """When it runs: anything that names a real file must really be inside the project (a symlink in the project can
    point anywhere) and must not resolve to something that looks like a secret."""
    root = Path(cwd).resolve()
    for part in command.split("|"):
        for token in shlex.split(part)[1:]:
            if token.startswith(("-", "+")):
                continue
            candidate = Path(cwd) / token
            if candidate.exists() or candidate.is_symlink():
                real = candidate.resolve()
                if real != root and root not in real.parents:
                    raise StatuslineError(f"'{token[:40]}' leads outside the project (it is a link).")
                if any(word in str(real).lower() for word in FORBIDDEN_TEXT):
                    raise StatuslineError(f"'{token[:40]}' leads to something that looks like a secret.")


def _check_flags(program: str, args: list[str]) -> None:
    """A program on the list can still write or run things through its flags (sort -o, rg --pre, git diff --output)."""
    def refuse(why: str):
        raise StatuslineError(f"'{program} {' '.join(args)[:40]}' isn't allowed in the status line: {why}.")

    for token in args:
        if token.startswith(NEVER_FLAGS):
            refuse("that flag writes files or runs another program")
        if token.startswith("--") and token != "--" and token[2:].split("=", 1)[0] not in SAFE_LONG_OPTIONS:
            refuse("that long option isn't on the status line's safe list (spell it out in full)")
    short = [t for t in args if t.startswith("-") and not t.startswith("--")]
    if program == "sort" and any("o" in t[1:] for t in short):
        refuse("-o writes a file")
    if program == "tail" and (any("f" in t[1:] or "F" in t[1:] for t in short) or "--follow" in args):
        refuse("following a file never ends")
    if program == "sort" and any(t in ("-T", "--temporary-directory") or t.startswith(("-T", "--temporary")) for t in args):
        refuse("it writes temporary files somewhere you choose")
    if program == "date" and (any(t.startswith("-s") or t.startswith("--set") for t in args)
                              or any(not t.startswith("+") for t in args if not t.startswith("-"))):
        refuse("date may only be given a +FORMAT")
    positional = [t for t in args if not t.startswith("-")]
    if program == "hostname" and positional:
        refuse("it would rename this computer")
    if program == "uniq" and any(not t.isdigit() for t in positional):
        refuse("a second file name is where uniq writes")
    if program == "grep" and any(c in t[1:] for t in short for c in "rRd"):  # also clusters like -ri
        refuse("searching folders is too slow for a status line, and could read what you didn't mean")
    if program == "git":
        sub = args[0] if args else ""
        if sub not in READ_ONLY_GIT:  # the subcommand comes first: no `git -c core.pager=... log`
            refuse(f"only these git commands, with no options before them: {', '.join(sorted(READ_ONLY_GIT))}")
        if "--no-index" in args:
            refuse("it reads files outside the repository")
        if sub == "branch" and any(t not in GIT_BRANCH_FLAGS for t in args[1:]):
            refuse("git branch can only list branches here")
    return command


def save(ws: Workspace, enabled: bool | None = None, items: list[str] | None = None, custom: dict | None = None,
         labels: dict | None = None) -> None:
    update: dict[str, Any] = {}
    if enabled is not None:
        update["enabled"] = bool(enabled)
    if items is not None:
        update["items"] = list(items)
    if update:
        ws.save_config({"statusline": update})
    if custom is not None:  # replaced, not merged, so removals stick
        ws.save_config({"statusline": {"custom": None}})
        ws.save_config({"statusline": {"custom": custom}})
    if labels is not None:
        ws.save_config({"statusline": {"labels": None}})
        ws.save_config({"statusline": {"labels": labels}})


def propose(ws: Workspace, name: str, command: str) -> str:
    """Save a custom element as a proposal. It doesn't run until you approve it (approve())."""
    name = check_name(ws, name)
    if name in settings(ws)["labels"]:
        raise StatuslineError(f"'{name}' is already a label: pick another name.")
    command = check_command(command)
    custom = dict(settings(ws)["custom"])
    custom[name] = {"command": command}
    save(ws, custom=custom)
    return command


def check_name(ws: Workspace, name: str) -> str:
    name = (name or "").strip().lower()
    if not NAME_RE.match(name):
        raise StatuslineError("Name it with lowercase letters, digits, - or _ (up to 20 characters), starting with a letter.")
    if name in ELEMENTS:
        raise StatuslineError(f"'{name}' is already a built-in element: pick another name.")
    return name


def set_label(ws: Workspace, name: str, text: str) -> str:
    """Add (or change) a label: fixed words you want on the line. It runs nothing, so it needs no approval."""
    name = check_name(ws, name)
    if name in settings(ws)["custom"]:
        raise StatuslineError(f"'{name}' is already a command element: pick another name.")
    text = " ".join((text or "").split())
    if not text:
        raise StatuslineError("A label needs some text to show.")
    if len(text) > CUSTOM_WIDTH or not text.isprintable():
        raise StatuslineError(f"A label is plain text of up to {CUSTOM_WIDTH} characters.")
    conf = settings(ws)
    save(ws, labels={**conf["labels"], name: text})
    if name not in conf["items"]:
        save(ws, items=[*conf["items"], name])
    return text


def remove_label(ws: Workspace, name: str) -> None:
    conf = settings(ws)
    if name not in conf["labels"]:
        raise StatuslineError(f"There's no label called '{name}'.")
    save(ws, items=[i for i in conf["items"] if i != name] or list(DEFAULT_ITEMS),
         labels={k: v for k, v in conf["labels"].items() if k != name})


def is_approved(item: dict) -> bool:
    return homestore.command_approved(str(item.get("command") or ""))


def pending(ws: Workspace) -> dict[str, str]:
    """Custom elements waiting for your yes: name -> exact command."""
    return {n: v["command"] for n, v in settings(ws)["custom"].items() if not is_approved(v)}


_SHOWN: dict[str, str] = {}  # name -> id of the command you were last shown for it (this chat only)


def display(command: str) -> str:
    """A command as it is safe to print: the text itself if it passes the rules, otherwise a visible, escaped version
    marked as not allowed (a hand-edited config could hold escape codes meant to redraw your screen)."""
    try:
        return check_command(command)
    except StatuslineError as e:
        return f"{ascii(command)[:80]}  (not allowed: {e})"


def _shown(name: str, command: str) -> None:
    _SHOWN[name] = homestore._command_id(command)


def approve(ws: Workspace, name: str, command: str | None = None) -> str:
    """Approve what is saved for `name`. If `command` is given it must be exactly what is saved now: you approve the
    text you were shown, not whatever the name points to by the time you press the button."""
    item = settings(ws)["custom"].get(name)
    if not item:
        raise StatuslineError(f"There's no custom element called '{name}'.")
    if command is not None and command.strip() != item["command"].strip():
        raise StatuslineError(f"'{name}' changed since you looked at it. Look again and approve what it says now.")
    approved = check_command(item["command"])  # the same rules, whatever the config says
    homestore.approve_command(approved)
    items = settings(ws)["items"]
    if name not in items:
        save(ws, items=[*items, name])
    return approved


def remove_custom(ws: Workspace, name: str) -> None:
    custom = dict(settings(ws)["custom"])
    item = custom.pop(name, None)
    if item is None:
        raise StatuslineError(f"There's no custom element called '{name}'.")
    homestore.revoke_command(str(item.get("command") or ""))
    save(ws, items=[i for i in settings(ws)["items"] if i != name] or list(DEFAULT_ITEMS), custom=custom)


def set_items(ws: Workspace, items: list[str]) -> list[str]:
    names = known(ws)
    bad = [i for i in items if i not in names]
    if bad:
        raise StatuslineError(f"I don't know the element {', '.join(bad)}. Known: {', '.join(names)}.")
    ordered = list(dict.fromkeys(items))
    if not ordered:
        raise StatuslineError("Pick at least one element (or turn the status line off).")
    save(ws, items=ordered)
    return ordered


def reset(ws: Workspace) -> None:
    for name in list(settings(ws)["custom"]):
        remove_custom(ws, name)
    save(ws, labels={})
    save(ws, enabled=True, items=list(DEFAULT_ITEMS))


# ----------------------------------------------------------------------------- reading a request without a brain
def parse_request(text: str, current: list[str], custom: list[str] = ()) -> list[str] | None:
    """The element list a plain request means ("brain, context and git", "add the time", "no usage"), or None when
    some of it isn't understood and a brain should read it instead."""
    words = re.findall(r"[a-z0-9]+(?:[-'][a-z0-9]+)*", text.lower())
    if not words:
        return None
    adding = words[0] in _ADDERS
    positives: list[str] = []
    negatives: list[str] = []
    negate = False
    for word in words:
        if word in _REMOVERS:
            negate = True
            continue
        name = word if word in custom else _WORD_TO_ELEMENT.get(word)
        if name:
            (negatives if negate else positives).append(name)
            negate = False
        elif word in _FILLER or word in _ADDERS:
            continue
        else:
            return None
    if not positives and not negatives:
        return None
    if positives and not adding:
        out = [p for p in positives if p not in negatives]
    else:
        out = [*current, *positives]
        out = [i for i in out if i not in negatives]
    out = list(dict.fromkeys(out))
    return out or None


# ----------------------------------------------------------------------------- the pieces
Piece = tuple[str, "str | None"]  # (text, brand color or None)


def _level(percent: float | None) -> str:
    if percent is None:
        return "ink"
    return "leaf" if percent < 60 else "marigold" if percent < 85 else "poppy"


def _tokens(n: float) -> str:
    n = int(n)
    return f"{n / 1_000_000:.1f}M" if n >= 1_000_000 else f"{round(n / 1000)}k" if n >= 1000 else str(n)


_SHORT = {"5-hour": "5h", "weekly": "wk"}
_COMPACT = {"context": " (", "brain": SEPARATOR, "usage": SEPARATOR}


def fit_cells(text: str, width: int) -> str:
    if get_cwidth(text) <= width:
        return text
    if width < 1:
        return ""
    end = 0
    remaining = width - get_cwidth("…")
    for char in text:
        remaining -= get_cwidth(char)
        if remaining < 0:
            break
        end += 1
    return text[:end] + "…"


def _brain(ws: Workspace):
    from .brain_cli import active_brain

    return active_brain(ws)


def piece_brain(ws: Workspace, spec) -> Piece:
    from .brain_cli import model_text, shown_name

    return (f"{shown_name(ws, spec)} · {model_text(ws, spec)}", "sky") if spec else ("no brain", "poppy")


def piece_context(ws: Workspace, spec) -> Piece:
    if spec is None:
        return "ctx –", None
    if spec.role == "legume" and not spec.model:
        from .legume import legume_model

        spec = replace(spec, model=legume_model(ws, spec))
    entry = homestore.context(spec.context_key)
    if spec.kind == "codex":  # Codex's own log beats an earlier note
        fresh = usage.read_codex_context(usage.codex_home(_codex_env(spec)))
        if fresh:
            entry = fresh
    if not entry or not entry.get("used"):
        return "ctx –", None
    used, window = int(entry["used"]), entry.get("window")
    if not window:
        return f"ctx {_tokens(used)}", None
    percent = min(used * 100 / window, 100)
    return f"ctx {percent:.0f}% ({_tokens(used)}/{_tokens(window)})", _level(percent)


def _codex_env(spec) -> dict | None:
    from . import accounts

    return accounts.env_for(spec.kind, spec.account) or None


def piece_usage(ws: Workspace, spec) -> Piece:
    if spec is None:
        return "usage –", None
    if spec.cap_usd is not None:
        spent = homestore.spend(spec.key)
        return f"${spent:.2f}/${spec.cap_usd:g}", _level(spent * 100 / spec.cap_usd if spec.cap_usd else None)
    if spec.is_local:
        return "local", "leaf"
    if spec.kind == "codex":
        reading = usage.codex_account_reading(spec.account, usage.codex_home(_codex_env(spec)))
    else:
        reading = homestore.usage(spec.key)
    now = time.time()
    if usage.claude_block(reading, now, model=spec.model):
        return " · ".join(usage.quota_parts(reading, now, model=spec.model)), "poppy"
    windows = usage.live_windows(reading, now, model=spec.model)
    if not windows:
        return "usage –", None
    parts = []
    for window in windows:
        label = usage.window_label(window)
        parts.append(f"{_SHORT.get(label, label)} {usage.percent_left(window['used_percent'])}% left")
    return " · ".join(parts), _level(max(w["used_percent"] for w in windows))


def piece_spend(ws: Workspace, spec) -> Piece | None:
    if spec is None or spec.cap_usd is None:
        return None
    return f"${homestore.spend(spec.key):.2f} this month", "marigold"


def piece_project(ws: Workspace, spec) -> Piece:
    return ws.project_root.name or str(ws.project_root), "ink"


def piece_git(ws: Workspace, spec) -> Piece | None:
    try:
        if git_config_is_risky(ws.project_root):
            return None
        run = lambda *args: subprocess.run(["git", *args[:1], *(["--ignore-submodules=all"] if args[0] == "status" else []), *args[1:]], cwd=ws.project_root, capture_output=True, text=True,  # noqa: E731
                                           timeout=2, stdin=subprocess.DEVNULL, env=_safe_env(ws.project_root))
        branch = run("symbolic-ref", "--short", "HEAD")  # also works before the first commit
        if branch.returncode != 0:
            branch = run("rev-parse", "--short", "HEAD")  # a detached HEAD: show the commit
        if branch.returncode != 0 or not branch.stdout.strip():
            return None
        dirty = bool(run("status", "--porcelain").stdout.strip())
        return f"⎇ {branch.stdout.strip()}{'*' if dirty else ''}", "marigold" if dirty else "leaf"
    except (OSError, subprocess.SubprocessError):
        return None


def piece_heartbeat(ws: Workspace, spec) -> Piece:
    beat = ws.config["heartbeat"]
    return (f"♥ {beat.get('every_minutes', 30)}m", "leaf") if beat.get("enabled") else ("♥ off", "ink")


def piece_channels(ws: Workspace, spec) -> Piece | None:
    from .channels.manager import MANAGER, channel_status

    parts = [f"{name} {'on' if st['running'] else 'ready'}" for name, st in channel_status(ws, MANAGER).items() if st["enabled"]]
    return (" ".join(parts), "sky") if parts else None


def piece_next(ws: Workspace, spec) -> Piece | None:
    from .brain_cli import shown_name
    from .router import Router

    state, target = Router(ws).fallback(spec)
    if target:
        prefix = "Ask" if state == "ask" else "next"
        return f"{prefix}: {shown_name(ws, target)}", "marigold" if state == "ask" else "ink"
    return ("Fallback off" if state == "off" else "No fallback"), "ink"


def piece_safety(ws: Workspace, spec) -> Piece:
    from .safety import mode_for

    mode = mode_for(ws, "terminal")
    return f"safety: {mode}", "leaf" if mode == "free" else "marigold"


def piece_time(ws: Workspace, spec) -> Piece:
    return time.strftime("%H:%M"), "ink"


def piece_date(ws: Workspace, spec) -> Piece:
    return time.strftime("%a %d %b"), "ink"


def piece_host(ws: Workspace, spec) -> Piece:
    import socket

    return socket.gethostname().split(".")[0] or "–", "ink"


def piece_modified(ws: Workspace, spec) -> Piece | None:
    try:
        if git_config_is_risky(ws.project_root):
            return None
        done = subprocess.run(["git", "status", "--porcelain", "--ignore-submodules=all"], cwd=ws.project_root, capture_output=True,
                              text=True, timeout=2, stdin=subprocess.DEVNULL, env=_safe_env(ws.project_root))
        if done.returncode != 0:
            return None
        count = len([ln for ln in done.stdout.splitlines() if ln.strip()])
        return (f"{count} changed", "marigold") if count else ("clean", "leaf")
    except (OSError, subprocess.SubprocessError):
        return None


_OPENED = time.monotonic()


def piece_elapsed(ws: Workspace, spec) -> Piece:
    seconds = int(time.monotonic() - _OPENED)
    hours, rest = divmod(seconds, 3600)
    return (f"{hours}h{rest // 60:02d}m" if hours else f"{rest // 60}m"), "ink"


PIECES: dict[str, Callable[[Workspace, Any], "Piece | None"]] = {
    "brain": piece_brain, "context": piece_context, "usage": piece_usage, "spend": piece_spend, "project": piece_project,
    "git": piece_git, "heartbeat": piece_heartbeat, "channels": piece_channels, "next": piece_next, "safety": piece_safety,
    "time": piece_time, "date": piece_date, "host": piece_host, "modified": piece_modified, "elapsed": piece_elapsed,
}


_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b.")


def clean_output(text: str) -> str:
    """One short plain line: escape codes (which could redraw your screen) and extra lines are dropped."""
    lines = (_ANSI.sub("", ln) for ln in (text or "").splitlines())
    first = next((ln for ln in lines if ln.strip()), "")
    first = "".join(ch for ch in first if ch.isprintable()).strip()
    return first if len(first) <= CUSTOM_WIDTH else first[: CUSTOM_WIDTH - 1] + "…"


# git settings that make git run a program, overridden for every git run here (belt and braces: the real guard is
# git_config_is_risky below, which refuses repositories whose own config holds anything unfamiliar).
GIT_NEUTRAL = {"core.fsmonitor": "false", "core.hooksPath": "/dev/null", "diff.external": "", "core.pager": "cat",
               "core.attributesFile": "/dev/null",
               # a nested repository (submodule) has its own config this check never reads: don't let git go into it
               "submodule.recurse": "false", "diff.ignoreSubmodules": "all", "status.submoduleSummary": "false",
               "status.ignoreSubmodules": "all"}
# A repository's own .git/config can name programs git will run: filter.*, diff.*.textconv, core.fsmonitor, gpg.program,
# credential.*, remote.*.uploadpack, core.gitProxy, include.path (pulls in another file) and more. A list of bad keys can't
# be complete, so it is the other way round: git is run only in a repository whose local config has nothing but these.
BENIGN_GIT_CONFIG = re.compile(
    r"^(core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|symlinks|autocrlf|safecrlf"
    r"|eol|quotepath)"
    r"|remote\..+\.(url|fetch|pushurl|tagopt|prune)"
    r"|branch\..+\.(remote|merge|rebase|description|pushremote)"
    r"|user\.(name|email|signingkey)"
    r"|init\.defaultbranch"
    r"|(pull|push)\.(default|rebase|ff|autosetupremote)"
    r"|(commit|tag)\.(gpgsign|template|verbose)"
    r"|submodule\.[^.]+\.(url|active)"
    r"|diff\.(renames|algorithm))$", re.I)


def _safe_env(root=None) -> dict:
    """The environment for anything run here: PATH only has absolute folders outside the project (a project's own bin
    folder could hold a program named like a trusted one), git is told not to run what a repository's config names, and
    it takes no index locks that would get in the way of your own git."""
    project = Path(root).resolve() if root else None

    def outside(folder: str) -> bool:
        if not os.path.isabs(folder):
            return False
        try:
            real = Path(folder).resolve()
        except OSError:
            return False
        return project is None or (real != project and project not in real.parents)

    path = os.pathsep.join(d for d in os.environ.get("PATH", "").split(os.pathsep) if outside(d))
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_EXTERNAL_DIFF", "GIT_ASKPASS", "GIT_SSH", "GIT_SSH_COMMAND")}
    fallback = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32") if os.name == "nt" else "/usr/bin:/bin"
    env.update({"PATH": path or fallback, "GIT_OPTIONAL_LOCKS": "0", "GIT_PAGER": "cat",
                "GIT_CONFIG_COUNT": str(len(GIT_NEUTRAL))})
    for i, (key, value) in enumerate(GIT_NEUTRAL.items()):
        env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = key, value
    return env


def git_config_is_risky(root) -> bool:
    """True unless this repository's own config holds nothing but harmless keys (reading config runs nothing). It fails
    closed: a timeout, an odd exit code or an unreadable answer counts as risky. Only "git isn't installed" and "this
    isn't a repository" are safe, because then there is nothing for git to run."""
    try:
        found = subprocess.run(["git", "config", "--local", "--name-only", "--list"], cwd=root, capture_output=True, text=True,
                               timeout=2, stdin=subprocess.DEVNULL, env=_safe_env(root))
    except FileNotFoundError:
        return False
    except (OSError, subprocess.SubprocessError):
        return True
    if found.returncode != 0:
        err = found.stderr.lower()
        return not ("not a git repository" in err or "inside a git repository" in err)
    return any(not BENIGN_GIT_CONFIG.match(key.strip()) for key in found.stdout.splitlines() if key.strip())


def _argv(stage: list[str]) -> list[str]:
    """The program and its arguments, with git told never to use external diff or text conversion programs."""
    if stage[0] == "git" and len(stage) > 1 and stage[1] in ("diff", "log"):
        return [stage[0], stage[1], "--no-ext-diff", "--no-textconv", "--ignore-submodules=all", *stage[2:]]
    if stage[0] == "git" and len(stage) > 1 and stage[1] == "status":
        return [stage[0], stage[1], "--ignore-submodules=all", *stage[2:]]
    return stage


def execute(command: str, cwd, timeout: float = CUSTOM_TIMEOUT) -> str:
    """Run a checked command as a pipeline of programs, with no shell: no expansion, globbing or substitution."""
    stages = [_argv(shlex.split(part)) for part in command.split("|")]
    if any(stage[0] == "git" for stage in stages) and git_config_is_risky(cwd):
        raise StatuslineError("This repository's own git config names programs to run, so git isn't run here.")
    check_operands(command, cwd)
    env, procs, previous = _safe_env(cwd), [], None
    try:
        for argv in stages:
            proc = subprocess.Popen(argv, stdin=previous.stdout if previous else subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, cwd=cwd, env=env)
            if previous:
                previous.stdout.close()  # so an earlier stage gets SIGPIPE when a later one stops reading
            procs.append(proc)
            previous = proc
        out, _ = procs[-1].communicate(timeout=timeout)
        return out.decode("utf-8", errors="replace")
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.kill()
            proc.wait()


def run_custom(ws: Workspace, command: str, run: Callable[..., str] | None = None) -> str:
    """One run of an approved custom command: its first line, or "–" if anything goes wrong."""
    try:
        check_command(command)
        return clean_output((run or execute)(command, ws.project_root)) or "–"
    except (StatuslineError, OSError, subprocess.SubprocessError, ValueError):
        return "–"


# ----------------------------------------------------------------------------- the bar
class StatusBar:
    """Gathers the pieces in the background; `line()` only reads what was gathered, so drawing it is instant."""

    def __init__(self, ws: Workspace, interval: float = 3.0, run: Callable[..., str] | None = None,
                 clock: Callable[[], float] = time.monotonic, items: Callable[[Workspace], list[str]] | None = None,
                 pieces: dict[str, Callable[[Workspace, Any], "Piece | None"]] | None = None,
                 brain: Callable[[Workspace], Any] = _brain):
        self.ws = ws
        self._items = items or (lambda ws: settings(ws)["items"])  # `mishmish serve` shows more than the chat does
        self._makers = {**PIECES, **(pieces or {})}
        self._brain = brain
        self.interval = interval
        self._run = run
        self._clock = clock
        self._lock = threading.Lock()
        self._pieces: dict[str, Piece | None] = {}
        self._custom: dict[str, tuple[float, str]] = {}  # name -> (when run, text)
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> "StatusBar":
        if self._thread is None:
            self.refresh()
            self._thread = threading.Thread(target=self._loop, daemon=True, name="mishmish-statusline")
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def request_refresh(self, quota: bool = False) -> None:
        """Redraw soon. With quota=True (a turn just ended) the active account's usage is re-read first, off-thread."""
        if quota:
            threading.Thread(target=self._refresh_quota, daemon=True, name="mishmish-quota").start()
        self._wake.set()

    def _refresh_quota(self) -> None:
        from . import quota_refresh

        try:
            spec = self._brain(self.ws)
        except Exception:  # noqa: BLE001
            return
        if quota_refresh.refresh_account_after_turn(self.ws, spec):
            self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(self.interval)
            self._wake.clear()
            if self._stop.is_set():
                return
            self.refresh()

    def refresh(self) -> None:
        """Gather what the current settings ask for. Never raises."""
        try:
            conf = settings(self.ws)
            if not conf["enabled"]:
                return
            spec = None
            try:
                spec = self._brain(self.ws)
            except Exception:  # noqa: BLE001  (a broken brain setup must not break the chat)
                pass
            gathered: dict[str, Piece | None] = {}
            for name in self._items(self.ws):
                if name in self._makers:
                    try:
                        gathered[name] = self._makers[name](self.ws, spec)
                    except Exception:  # noqa: BLE001
                        gathered[name] = ("–", None)
                elif name in conf["custom"]:
                    gathered[name] = self._custom_piece(name, conf["custom"][name])
                elif name in conf["labels"]:
                    gathered[name] = clean_output(conf["labels"][name]), "ink"
            with self._lock:
                self._pieces = gathered
        except Exception:  # noqa: BLE001
            pass

    def _custom_piece(self, name: str, item: dict) -> Piece | None:
        if not is_approved(item):
            return f"{name}: needs /statusline approve {name}", "marigold"
        now = self._clock()
        last = self._custom.get(name)
        if last is None or now - last[0] >= CUSTOM_REFRESH:
            self._custom[name] = (now, run_custom(self.ws, item["command"], self._run))
        return f"{name} {self._custom[name][1]}", "ink"  # named, so a bare "0" still says what it counts

    def _named_parts(self) -> dict[str, Piece]:
        with self._lock:
            return {name: piece for name in self._items(self.ws) if (piece := self._pieces.get(name)) and piece[0]}

    def parts(self) -> list[Piece]:
        return list(self._named_parts().values())

    def line(self, width: int, color: bool | None = None) -> str:
        """Fit one row, shortening built-in labels before dropping important fields."""
        if width <= 2 or not settings(self.ws)["enabled"]:
            return ""
        parts = {name: (printable(" ".join(text.split())), shade) for name, (text, shade) in self._named_parts().items()}
        if not parts:
            return ""

        def fits() -> bool:
            return 2 + get_cwidth(SEPARATOR.join(text for text, _ in parts.values())) <= width

        for name in ("context", "brain", "project", "usage"):
            if fits():
                break
            if name not in parts:
                continue
            if name == "project" and len(parts) > 1:
                del parts[name]
            elif name in _COMPACT:
                text, shade = parts[name]
                parts[name] = text.partition(_COMPACT[name])[0], shade

        drop_order = [name for name in reversed(parts) if name not in {"brain", "next"}]
        for name in (*drop_order, "next"):
            if len(parts) <= 1 or fits():
                break
            parts.pop(name, None)
        sep = garden.dim(SEPARATOR, color)
        return "  " + sep.join(garden.paint(fit_cells(text, width - 2), c or "ink", enabled=color) for text, c in parts.values())


    def rows(self, width: int, color: bool | None = None) -> list[str]:
        """The whole bar, on as many lines as it takes. Nothing falls off, for places with room to spare."""
        if width <= 2 or not settings(self.ws)["enabled"]:
            return []
        rows: list[list[tuple[str, str | None]]] = []
        for text, piece_color in self.parts():
            text = fit_cells(text, width - 2)
            if rows and 2 + get_cwidth(SEPARATOR.join(t for t, _ in rows[-1]) + SEPARATOR + text) <= width:
                rows[-1].append((text, piece_color))
            else:
                rows.append([(text, piece_color)])
        sep = garden.dim(SEPARATOR, color)
        return ["  " + sep.join(garden.paint(t, c or "ink", enabled=color) for t, c in row) for row in rows]


# ----------------------------------------------------------------------------- the /statusline command
def describe(ws: Workspace) -> str:
    conf = settings(ws)
    lines = []
    shown = ", ".join(conf["items"]) if conf["enabled"] else "off"
    lines.append(f"Status line: {shown}")
    lines.append("")
    lines.append("Elements you can use:")
    for name, what in ELEMENTS.items():
        mark = "✓" if name in conf["items"] else " "
        lines.append(f"  {mark} {name:<10} {what}")
    for name, item in conf["custom"].items():
        _shown(name, item["command"])
        state = "✓" if name in conf["items"] and is_approved(item) else " "
        note = "" if is_approved(item) else f"   ← waiting for you: /statusline approve {name}"
        lines.append(f"  {state} {name:<10} custom: {display(item['command'])}{note}")
    for name, text in conf["labels"].items():
        lines.append(f"  {'✓' if name in conf['items'] else ' '} {name:<10} label: {ascii(text)[1:-1]}")
    lines += ["", "Change it by describing it:  /statusline brain, context and my git branch",
              "  /statusline add the time     /statusline no usage     /statusline show how many files changed",
              "  /statusline label NAME some words (fixed text, runs nothing)",
              "  /statusline on | off | reset | approve NAME | remove NAME"]
    return "\n".join(lines)


def agent_request(ws: Workspace, text: str) -> str:
    """What the brain is told when the request isn't one a simple reading understands."""
    conf = settings(ws)
    return (f"My human typed /statusline {text}\n\nThey are changing the status line under the chat box. Use the "
            f"set_statusline tool to make it show what they described. Built-in elements: "
            f"{'; '.join(f'{n} ({d})' for n, d in ELEMENTS.items())}. Showing now: {', '.join(conf['items'])}. "
            "If they just want fixed words on the line (a reminder, a name), add a label: it runs nothing and needs no approval. "
            "If they want something no built-in element covers, add a custom element: a short name and ONE read-only shell "
            "command whose first output line is the text (for example `git status -s | wc -l`). It only runs after they "
            "type /statusline approve NAME, so tell them that, and show the exact command. Reply in one or two short lines.")


def command(ws: Workspace, text: str) -> tuple[str, str | None]:
    """Run a /statusline command. Returns (what to show, a request for the brain or None)."""
    body = text.strip()[len("/statusline"):].strip()
    try:
        if not body:
            return describe(ws), None
        word, _, rest = body.partition(" ")
        word, rest = word.lower(), rest.strip()
        if word in ("on", "off") and not rest:
            save(ws, enabled=word == "on")
            return f"Status line {word}.", None
        if word == "reset" and not rest:
            reset(ws)
            return "Status line back to the default: " + ", ".join(DEFAULT_ITEMS), None
        if word == "approve":
            item = settings(ws)["custom"].get(rest)
            if not item:
                raise StatuslineError(f"There's no custom element called '{rest}'.")
            check_command(item["command"])  # a command that breaks the rules is refused, not shown
            if _SHOWN.get(rest) != homestore._command_id(item["command"]):  # you haven't seen this exact text yet
                _shown(rest, item["command"])
                return (f"'{rest}' would run this every {int(CUSTOM_REFRESH)} seconds:\n    {item['command']}\n"
                        f"If that is what you want, type /statusline approve {rest} again."), None
            cmd = approve(ws, rest, command=item["command"])
            return f"Approved. '{rest}' will run `{cmd}` every {int(CUSTOM_REFRESH)} seconds, in the background.", None
        if word == "label":
            name, _, text = rest.partition(" ")
            return f"Label '{name.lower()}' now shows: {set_label(ws, name, text)}", None
        if word in ("remove", "delete") and rest in settings(ws)["labels"]:
            remove_label(ws, rest)
            return f"Removed '{rest}'.", None
        if word in ("remove", "delete") and rest in settings(ws)["custom"]:
            remove_custom(ws, rest)
            return f"Removed '{rest}'.", None
        conf = settings(ws)
        items = parse_request(body, conf["items"], [*conf["custom"], *conf["labels"]])
        if items is not None:
            return "Status line: " + ", ".join(set_items(ws, items)), None
        return "", agent_request(ws, body)
    except StatuslineError as e:
        return str(e), None


# ----------------------------------------------------------------------------- the tool a brain uses
def _tool(ws: Workspace, args: dict) -> str:
    try:
        notes = []
        for entry in args.get("custom") or []:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or "")
            propose(ws, name, str(entry.get("command") or ""))
            notes.append(f"Saved custom element '{name}', but it does NOT run yet: your human must type "
                         f"/statusline approve {name.strip().lower()}. Tell them, and show the exact command.")
        for entry in args.get("labels") or []:
            if isinstance(entry, dict):
                name = str(entry.get("name") or "")
                set_label(ws, name, str(entry.get("text") or ""))
                notes.append(f"Added the label '{name.strip().lower()}' (fixed text, nothing runs).")
        items = args.get("items")
        if isinstance(items, list) and items:
            wanted = [str(i) for i in items]
            shown = set_items(ws, wanted)
            notes.append("The status line now shows: " + ", ".join(shown) + ".")
        if args.get("enabled") is not None:
            save(ws, enabled=bool(args["enabled"]))
            notes.append("The status line is " + ("on." if args["enabled"] else "off."))
        return " ".join(notes) or "Nothing to change: give items, custom or enabled."
    except StatuslineError as e:
        return f"Could not change the status line: {e}"


def tool_list() -> list[Tool]:
    return [Tool(
        "set_statusline",
        "Change what the status line under the chat box shows. `items` is the full ordered list of element names to show "
        f"(built-in: {', '.join(ELEMENTS)}; plus any custom ones). `custom` adds elements: each has a short `name` and a "
        "read-only shell `command` (git status/diff/log/branch --list, wc, grep, head, tail, cut, sort, uniq, date, ls, cat and "
        "similar, joined by pipes only; no flags that write files or run other programs). It is only a proposal: it runs only "
        "after your human reads the exact command and approves it with /statusline approve NAME.",
        _schema({
            "items": {"type": "array", "items": {"type": "string"}, "description": "ordered element names to show"},
            "custom": {"type": "array", "items": _schema({"name": {"type": "string"}, "command": {"type": "string"}},
                                                         ["name", "command"]), "description": "new custom elements"},
            "labels": {"type": "array", "items": _schema({"name": {"type": "string"}, "text": {"type": "string"}}, ["name", "text"]),
                       "description": "fixed text to show (up to 30 characters); runs nothing, no approval needed"},
            "enabled": {"type": "boolean", "description": "turn the status line on or off"},
        }, []),
        _tool,
    )]
