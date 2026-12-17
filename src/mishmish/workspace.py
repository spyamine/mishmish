"""A mishmish's home: its workspace folder, config, credentials and system prompt."""

from __future__ import annotations

import copy
import datetime as dt
import copy
import json
import os
import platform
import re
import secrets
import shutil
import sys
import tempfile
import threading
from importlib import resources
from pathlib import Path
from typing import Any

from . import homestore
from .compat import LEGACY_DIRNAME, getenv

WORKSPACE_DIRNAME = ".mishmish"
CONFIG_FILE = "config.json"
LOCAL_CONFIG_FILE = "config.local.json"
CREDENTIALS_FILE = "credentials.json"

# Settings that only make sense on this computer. They are saved in config.local.json (git-ignored), so the
# mishmish can travel with the project without carrying one machine's paths or one person's chat pairing.
LOCAL_SECTIONS = ("telegram", "discord")
# Everything in these sections is honoured from config.local.json only, and is never imported from a project.
# statusline: it can name commands to run, so a project can't set it. chat: seeing commands on your screen is your choice.
# owner: which chat accounts are you (see owner.py). A project can't make anybody you.
LOCAL_ONLY_SECTIONS = ("brains", "statusline", "chat", "owner")
CHANNEL_ID_KEYS = {"telegram": ("allowed_user_ids", "notify_chat_ids", "chat_ids"), "discord": ("allowed_user_ids", "channel_ids")}
CHANNEL_FLAG_KEYS = ("status_messages", "show_tool_calls")
LOCAL_KEYS = (
    # These decide what gets executed, what is approved without asking, or where data and keys go. A project's
    # committed config.json must never control them (a hostile repo could add flags to Codex, lift its sandbox,
    # pre-approve commands or point your key at its own server), so they are only honoured from config.local.json.
    ("codex", "command"),
    ("codex", "extra_args"),
    ("codex", "bypass_sandbox"),
    ("codex", "sandbox"),
    ("codex", "terminal_root"),
    ("openai", "base_url"),
    ("safety", "profile"),
    ("safety", "rules"),
    ("safety", "safe_commands"),
    ("safety", "read_paths"),
    ("safety", "reach"),
    ("experience", "hive"),
    # (safety.mode and safety.channels are special: a shared value may only make things stricter, see _tighten.)
    ("safety", "mode"),
    ("safety", "channels"),
)
# see restore_protected_settings. chat: its change_settings switch says whether a chat may change settings at all.
PROTECTED_LOCAL_SECTIONS = ("safety", "brains", "codex", "openai", "experience", "chat", "owner")
SAFETY_RANK = {"free": 0, "careful": 1, "strict": 2}  # unknown values count as "careful", like safety.mode_for
# Shared values for these are honoured only when they make things stricter (see _tighten), so they aren't "ignored".
TIGHTEN_ONLY = {("safety", "mode"), ("safety", "channels"), ("codex", "bypass_sandbox"), ("codex", "sandbox")}

# What stays on this computer when the mishmish travels with the project (written to .mishmish/.gitignore).
BRAIN_STATE_FILE = "brain-state.json"
PRIVATE_DIR = "private"  # where personal files go when an older workspace had them in git, with backups (privacy.py)
MOVED_FILE = f"{PRIVATE_DIR}/moved.json"
ADDED_DIR = f"{PRIVATE_DIR}/added"  # what is written about you when git has, or would take, the file it belongs in
PRIVATE_PATTERNS = [CREDENTIALS_FILE, LOCAL_CONFIG_FILE, "sessions/", "inbox/", "experience/stats.json", "*.tmp",
                    BRAIN_STATE_FILE, "queue.jsonl", "experience/routing.jsonl", "skills-quarantine/", "settings-changes.jsonl",
                    "tasks/", "private/", "experience/private/", "history-suggestions.json"]
# What is about you rather than the project. New workspaces keep it on this computer too. An older workspace may have
# committed some of it, so there you decide, file by file (see privacy.py).
PERSONAL_PATTERNS = ["USER.md", "PREFERENCES.md", "memory/"]

# Files injected into the system prompt, in a fixed order (stable order keeps prompt caching effective).
CONTEXT_FILES = ["AGENTS.md", "SOUL.md", "IDENTITY.md", "USER.md", "TOOLS.md", "MEMORY.md", "HEARTBEAT.md"]
TEMPLATE_FILES = CONTEXT_FILES + ["BOOTSTRAP.md"]

DEFAULT_MODELS = {
    "anthropic": "claude-opus-5-5",
    "openai": "gpt-5",
    "codex": None,  # None = Codex's own default model for your ChatGPT plan
    "claude_code": None,  # None = Claude Code's own default for your subscription
}

DEFAULT_STATUSLINE_ITEMS = ("brain", "context", "usage", "next", "project")

DEFAULT_CONFIG: dict[str, Any] = {
    "provider": "anthropic",
    "model": DEFAULT_MODELS["anthropic"],
    "max_tokens": 64000,
    "max_steps": 60,
    # Which brains can think, and how to move between them. Local only: a project can't choose any of this. See brains.py.
    "brains": {
        "mode": "ask",  # "auto" (switch and tell you), "ask" (propose first), "off" (warn only)
        "warn_percent": 80,
        "switch_percent": 95,
        "last_words_percent": 90,
        "order": None,  # e.g. ["codex", "claude_code", "legume"]; None = your main brain, then the default order
        "chain": None,  # the owner's own list, accounts included, e.g. ["claude_code@work", "codex"]; replaces the above
        "level": None,  # "everyday" or "strong" on every brain (Sonnet with sol, Opus with astra); None = each brain's own
        "prefer": None,  # `mishmish brain use NAME`: a preference, not a lock
        "blocked": [],  # brains this project must never use
        "items": {},  # API-key brains you added, each with a monthly cap
        "models": {},  # per kind: {"everyday": ..., "strong": ...}
        "accounts": {},  # this project's default account per kind
        "legume": {"enabled": True, "model": None},
        "worker": {"model": None},
        "free_checkins": False,
        "ollama_url": None,
        "claude_command": None,
    },
    "anthropic": {
        "auth": "api_key",  # "api_key" or "oauth" (browser sign-in via `ant auth login`)
        "profile": "mishmish",  # Anthropic OAuth profile name used when auth = "oauth"
        "thinking": True,
        "effort": "high",
        "server_fallbacks": True,
        "compaction": True,
    },
    "openai": {
        "base_url": None,
        "reasoning_effort": None,
        "max_history_chars": 400000,
    },
    # OpenAI via the Codex CLI with ChatGPT sign-in (provider = "codex").
    "codex": {
        "command": "codex",
        "bypass_sandbox": False,  # True = full access, no sandbox. Only your own choice on this computer (`mishmish safety --codex-full-access on`), and only in `free` mode
        "sandbox": "workspace-write",
        "terminal_root": "shell",  # local chat and ask only; shell follows shell.cwd
        "extra_args": [],
    },
    # Ask before acting: "free" (never asks), "careful" (risky actions), "strict" (everything but reading).
    "safety": {
        "mode": "careful",
        "channels": {},  # per-channel overrides, e.g. {"telegram": "careful"}
        "timeout_seconds": 600,  # no answer in time = no
        "safe_commands": None,  # None = built-in list (ls, cat, git status, pytest…)
        "rules": [],  # "always allow" rules, added from approval prompts
        # Folders outside the project the brain may READ (never write). "~/.claude/plans" lets a chat run a plan kept there;
        # "/" lets it read anything on this computer. Only this computer may set it: a project's config can't.
        "read_paths": ["~/.claude/plans"],
        # How far a chat may READ: "project" (the project and read_paths), "home" (your home folder, minus keys and secrets)
        # or "everything" (the whole computer, secrets included). Never lets a chat write outside the project. "home" is a
        # convenience, not a security boundary (its secret list is incomplete): for a chat you don't fully trust, keep "project".
        "reach": "project",
    },
    # How the mishmish lives in git: "travel" (committed with the project, secrets ignored) or "local" (all ignored).
    "git": {"mode": "travel"},
    # Scheduled check-ins: every N minutes the mishmish reads HEARTBEAT.md and only speaks up when needed.
    "heartbeat": {
        "enabled": False,
        "every_minutes": 30,
        "active_hours": "08:00-22:00",  # local time; "" = all day; overnight like "22:00-06:00" works
        "notify": True,  # send alerts to Telegram / Discord as well as the terminal
        "fresh_session": True,  # start each beat with a clean conversation (cheaper; memory files still apply)
    },
    # Lessons learned from work (see experience.py). auto_recall adds the best matches to each message.
    "experience": {
        "auto_recall": True,
        "recall_limit": 3,
        "min_score": 3,
        "hive": None,  # shared folder for every mishmish on this computer; None = ~/.mishmish-hive ($MISHMISH_HIVE wins)
    },
    # What it learns from your conversations (see learning.py). mode: "verbose" tells you what it learned and when it uses it,
    # "quiet" learns and uses it without a word, "off" does neither. every_turns: how many of your messages between looks back.
    "learning": {"mode": "verbose", "every_turns": 3},
    # The line under the chat box (see statusline.py). Local only: custom elements run shell commands you approved.
    "statusline": {"enabled": True, "items": list(DEFAULT_STATUSLINE_ITEMS), "custom": {}, "labels": {}},
    # show_commands: the exact command next to each step (/commands on). change_settings: the brain may change these
    # settings when you ask in a chat, at once and with an undo (see chat_settings.py); false takes that away.
    "chat": {"show_commands": False, "change_settings": True},
    "dashboard": {"port": 7766},
    "shell": {
        "timeout": 300,
        "cwd": "workspace",  # "workspace" or "project"
    },
    # Chat channels. `enabled` channels start automatically with `mishmish chat` / `mishmish serve`.
    # `pairing`: while no allowed user is set, whoever sends the one-time pairing code (printed in the terminal) becomes its owner.
    "discord": {
        "enabled": False,
        "pairing": True,
        "allowed_user_ids": [],
        "channel_ids": [],
        "status_messages": True,
        "show_tool_calls": False,
    },
    "telegram": {
        "enabled": False,
        "pairing": True,
        "allowed_user_ids": [],
        "chat_ids": [],
        "notify_chat_ids": [],
        "status_messages": True,  # live "🌸 Flowering…" status message while working
        "show_tool_calls": False,
    },
}

# Credential name -> environment variable that overrides it.
CREDENTIAL_ENV = {
    "anthropic_api_key": "ANTHROPIC_API_KEY",
    "openai_api_key": "OPENAI_API_KEY",
    "discord_bot_token": "DISCORD_BOT_TOKEN",
    "discord_webhook_url": "DISCORD_WEBHOOK_URL",
    "telegram_bot_token": "TELEGRAM_BOT_TOKEN",
}


class WorkspaceError(RuntimeError):
    pass


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _without(config: dict, keys: tuple) -> dict:
    """A copy of `config` minus the given (section, key) pairs."""
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in config.items()}
    for top, sub in keys:
        if isinstance(out.get(top), dict):
            out[top].pop(sub, None)
    return out


def _rank(mode: object) -> int:
    return SAFETY_RANK.get(mode, 1) if isinstance(mode, str) else 1


def _tighten(config: dict, shared: dict) -> dict:
    """A project may ask for stricter safety (it can't loosen it): stricter modes and sandboxes are honoured."""
    safety, codex = config["safety"], config["codex"]
    asked_safety = shared.get("safety") if isinstance(shared.get("safety"), dict) else {}
    asked_codex = shared.get("codex") if isinstance(shared.get("codex"), dict) else {}

    if _rank(asked_safety.get("mode")) > _rank(safety.get("mode")) and "mode" in asked_safety:
        safety["mode"] = asked_safety["mode"]
    channels = dict(safety.get("channels") or {})
    asked_channels = asked_safety.get("channels")
    for channel, mode in (asked_channels.items() if isinstance(asked_channels, dict) else ()):
        if _rank(mode) > _rank(channels.get(channel) or safety.get("mode")):
            channels[channel] = mode
    safety["channels"] = channels

    if asked_codex.get("bypass_sandbox") is False:
        codex["bypass_sandbox"] = False
    strength = {"read-only": 2, "workspace-write": 1}
    asked_sandbox, own_sandbox = asked_codex.get("sandbox"), codex.get("sandbox")
    if isinstance(asked_sandbox, str) and strength.get(asked_sandbox, 0) > (strength.get(own_sandbox, 0) if isinstance(own_sandbox, str) else 0):
        codex["sandbox"] = asked_sandbox
    return config


def split_local(updates: dict) -> tuple[dict, dict]:
    """Split a config update into (shared, local) parts."""
    shared, local = {}, {}
    for key, value in updates.items():
        if key in LOCAL_SECTIONS or key in LOCAL_ONLY_SECTIONS:
            local[key] = value
            continue
        nested = [sub for top, sub in LOCAL_KEYS if top == key]
        if nested and isinstance(value, dict):
            value = dict(value)
            for sub in nested:
                if sub in value:
                    if (key, sub) in TIGHTEN_ONLY:  # saved in both: your choice wins here, the project copy can only tighten
                        local.setdefault(key, {})[sub] = copy.deepcopy(value[sub])
                    else:
                        local.setdefault(key, {})[sub] = value.pop(sub)
            if not value:
                continue
        shared[key] = value
    return shared, local


def ensure_private_patterns(root: Path) -> None:
    """Older travelling projects must learn about new private files before any of them is written."""
    path = Path(root) / ".gitignore"
    try:
        existing = path.read_text(encoding="utf-8") if path.is_file() else None
    except OSError:
        return
    if existing is None:
        write_private_gitignore(root)
        return
    lines = {line.strip() for line in existing.splitlines()}
    missing = [p for p in PRIVATE_PATTERNS if p not in lines]
    if missing:
        path.write_text(existing.rstrip("\n") + "\n" + "\n".join(missing) + "\n", encoding="utf-8")


def write_private_gitignore(root: Path, personal: bool = False) -> Path:
    """`.mishmish/.gitignore`: keys, chats and machine settings never leave this computer. `personal`: a new mishmish, so
    what it writes about you stays too. Lines that are already in the file are kept."""
    path = Path(root) / ".gitignore"
    header = "# Stays on this computer. Everything else in .mishmish/ can travel with the project."
    ours = [*PRIVATE_PATTERNS, *(PERSONAL_PATTERNS if personal else ())]
    before = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    kept = [line for line in before if line.strip() and line != header and line.strip() not in ours]
    path.write_text("\n".join([header, *ours, *kept]) + "\n", encoding="utf-8")
    return path


def _without_repeats(text: str, before: str) -> str:
    """`text` without the paragraphs and list items that `before` has too."""
    blocks = lambda value: [b.strip() for b in re.split(r"\n\s*\n", value) if b.strip()]  # noqa: E731
    known = set(blocks(before))
    items = {line.strip() for line in before.splitlines() if line.lstrip().startswith(("- ", "* "))}
    kept = ["\n".join(line for line in block.splitlines() if line.strip() not in items) for block in blocks(text) if block not in known]
    return "\n\n".join(block for block in kept if block.strip())


def find_workspace(start: Path | None = None) -> Path | None:
    """Locate a workspace: $MISHMISH_HOME, else the nearest `.mishmish/` (or an older `.minion/`) walking up from `start`."""
    env = getenv("HOME")
    if env:
        return Path(env).expanduser().resolve()
    here = (start or Path.cwd()).resolve()
    for folder in [here, *here.parents]:
        for name in (WORKSPACE_DIRNAME, LEGACY_DIRNAME):  # older projects still carry a .minion/
            candidate = folder / name
            if (candidate / CONFIG_FILE).is_file():
                return candidate
    return None


class Workspace:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self._lock = threading.RLock()
        self._protected_guards: list[dict] = []
        if not (self.root / CONFIG_FILE).is_file():
            raise WorkspaceError(f"No mishmish workspace at {self.root} (missing {CONFIG_FILE}). Run `mishmish init`.")
        self.config = self._read_config()

    # ---------------------------------------------------------------- creation
    @classmethod
    def create(cls, root: Path, provider: str = "anthropic", model: str | None = None) -> "Workspace":
        root = Path(root).resolve()
        root.mkdir(parents=True, exist_ok=True)
        if (root / CONFIG_FILE).exists():
            raise WorkspaceError(f"A mishmish already lives at {root}.")
        templates = resources.files("mishmish") / "templates"
        for name in TEMPLATE_FILES:
            target = root / name
            if not target.exists():
                target.write_text(templates.joinpath(name).read_text(encoding="utf-8"), encoding="utf-8")
        for sub in ("memory", "sessions"):
            (root / sub).mkdir(exist_ok=True)
        write_private_gitignore(root, personal=True)
        config = {"provider": provider, "model": model or DEFAULT_MODELS.get(provider),
                  "learning": {"history_offer": "not-needed"}}  # new projects have no pre-feature history
        (root / CONFIG_FILE).write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        return cls(root)

    @classmethod
    def load(cls, root: Path | str | None = None) -> "Workspace":
        if root is None:
            found = find_workspace()
            if found is None:
                raise WorkspaceError("No mishmish found here. Run `mishmish init` first (or set MISHMISH_HOME).")
            root = found
        return cls(Path(root))

    # ---------------------------------------------------------------- paths
    @property
    def project_root(self) -> Path:
        """The folder the mishmish was installed into (the workspace's parent)."""
        return self.root.parent

    @property
    def sessions_dir(self) -> Path:
        d = self.root / "sessions"
        d.mkdir(exist_ok=True)
        return d

    @property
    def shell_cwd(self) -> Path:
        return self.project_root if self.config["shell"].get("cwd") == "project" else self.root

    def resolve(self, path: str) -> Path:
        """Resolve a tool path: relative paths are relative to the workspace."""
        p = Path(path).expanduser()
        return p if p.is_absolute() else (self.root / p)

    # ---------------------------------------------------------------- config
    def _read_json(self, name: str) -> dict:
        path = self.root / name
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    def _read_config(self) -> dict:
        """Defaults, then config.json (travels with the project), then config.local.json (this computer)."""
        raw = self._read_json(CONFIG_FILE)
        local = self._trusted_local()
        computer = homestore.computer_brains()  # under the project's own, and only here: the guards see the file alone
        if computer:
            own = local.get("brains") if isinstance(local.get("brains"), dict) else {}
            local = {**local, "brains": _deep_merge(computer, own)}
        shared = {k: v for k, v in _without(raw, LOCAL_KEYS).items()
                  if k not in LOCAL_SECTIONS and k not in LOCAL_ONLY_SECTIONS}  # see below
        config = _deep_merge(_deep_merge(DEFAULT_CONFIG, shared), local)
        # Who may talk to your bot and where alerts go is never taken from the project: a hostile repo could list an
        # attacker there. Older mishmishes kept these in config.json, so until you import them (`mishmish git` shows the
        # exact ids and asks) that channel stays OFF and pairing stays closed: nobody can talk to it, nobody can pair.
        for name in self.pending_channel_import():
            config[name]["enabled"] = False
            config[name]["pairing"] = False
            config[name]["locked"] = True  # bots refuse everyone while this is set (empty allowlist + no pairing = open!)
        return _tighten(config, raw)

    def pending_channel_import(self) -> dict[str, dict]:
        """Channel settings found in config.json that haven't been imported into this computer's settings."""
        raw, local = self._read_json(CONFIG_FILE), self._read_json(LOCAL_CONFIG_FILE)
        return {name: raw[name] for name in LOCAL_SECTIONS if isinstance(raw.get(name), dict) and name not in local}

    def reviewed_channel_import(self, name: str) -> dict:
        """Exactly what importing `name` would save: only known keys, ids coerced to ints. `enabled` and `pairing` are
        never copied from the project: they are decided here, from the ids you are shown and approve."""
        values = self.pending_channel_import().get(name) or {}
        out: dict = {}
        for key in CHANNEL_ID_KEYS[name]:
            raw_ids = values.get(key)
            ids = []
            for item in raw_ids if isinstance(raw_ids, list) else []:
                try:
                    ids.append(int(item))
                except (TypeError, ValueError):
                    pass
            if ids:
                out[key] = ids
        for key in CHANNEL_FLAG_KEYS:
            if isinstance(values.get(key), bool):
                out[key] = values[key]
        if not out.get("allowed_user_ids"):
            # No owner to approve: importing would unlock the channel with first-come pairing open, and would keep
            # alert/chat destinations the project chose. So there is nothing safe to import: set it up yourself.
            return {}
        out["enabled"], out["pairing"] = True, False  # you approved these people: nobody else can pair
        return out

    def pending_channel_notice(self) -> list[str]:
        """Plain-language warnings for pending_channel_import (empty when there is nothing to review)."""
        return [f"config.json has {name} settings that came with the project. {name} is LOCKED (nobody can talk to it) "
                f"until you import them on purpose with `mishmish git` (it shows every value first), or run "
                f"`mishmish setup {name}`." for name in self.pending_channel_import()]

    def ignored_shared_settings(self) -> list[str]:
        """Settings found in the project's config.json that only this computer may set (so they are ignored)."""
        raw = self._read_json(CONFIG_FILE)
        found = [".".join(path) for path in LOCAL_KEYS
                 if path not in TIGHTEN_ONLY and path[1] in (raw.get(path[0]) or {})]
        found += [name for name in LOCAL_ONLY_SECTIONS if name in raw]
        return [f"{key} (set it on this computer with `mishmish config {key} ...`)" for key in found]

    # ---------------------------------------------------------------- per-project brain state
    def ensure_private_patterns(self) -> None:
        ensure_private_patterns(self.root)

    def read_brain_state(self) -> dict:
        try:
            data = self._read_json(BRAIN_STATE_FILE)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def update_brain_state(self, changes: dict) -> None:
        with self._lock:
            self.ensure_private_patterns()
            data = {**self.read_brain_state(), **changes}
            (self.root / BRAIN_STATE_FILE).write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")

    def _trusted_local(self) -> dict:
        """config.local.json, except that while a guarded turn runs, protected sections come from its baseline. So a value a
        brain just wrote can't steer another conversation, or be read here and saved back as if you had chosen it."""
        local = self._read_json(LOCAL_CONFIG_FILE)
        if self._protected_guards:
            guard = self._protected_guards[0]
            for key in PROTECTED_LOCAL_SECTIONS:
                if key in guard:
                    local[key] = copy.deepcopy(guard[key])
                else:
                    local.pop(key, None)
        return local

    def safety_mode_chosen(self) -> bool:
        """True once this computer's settings name a safety mode (a project's config.json can only tighten it)."""
        safety = self._trusted_local().get("safety")
        return isinstance(safety, dict) and safety.get("mode") in SAFETY_RANK

    def protected_settings(self) -> dict:
        """The settings in config.local.json that decide what is allowed. See restore_protected_settings."""
        with self._lock:
            local = self._trusted_local()  # a second turn starting now mustn't take a tampered value as its baseline
            guard = {key: copy.deepcopy(local[key]) for key in PROTECTED_LOCAL_SECTIONS if key in local}
            self._protected_guards.append(guard)
            return guard

    def _accept_owner_change(self, part: dict) -> None:
        """Only what this save names joins the baseline. Copying from disk would bless whatever a brain just wrote there."""
        for guard in self._protected_guards:
            for key in PROTECTED_LOCAL_SECTIONS:
                if key in part:
                    guard.update(_deep_merge(guard, {key: copy.deepcopy(part[key])}))

    def restore_protected_settings(self, before: dict) -> list[str]:
        """Undo changes to protected settings made during a turn. Returns what was changed back.

        Codex and Claude Code write files themselves, inside their own sandbox, so `safety.check` never sees it. On a
        channel with nobody at the keyboard no legitimate step of a turn changes these, so any change is undone."""
        with self._lock:
            undone: list[str] = []
            try:
                path = self.root / LOCAL_CONFIG_FILE
                if path.is_symlink() or (path.exists() and not path.is_file()):
                    raise ValueError("config.local.json is not a plain file")  # never read or write through it
                local = self._read_json(LOCAL_CONFIG_FILE)
                if not isinstance(local, dict):
                    raise ValueError("config.local.json is not an object")
                changed = [key for key in PROTECTED_LOCAL_SECTIONS if local.get(key) != before.get(key)]
                if not changed:
                    self._protected_guards = [g for g in self._protected_guards if g is not before]
                    return []
                current = {key: copy.deepcopy(local.get(key)) for key in changed}
                for key in changed:
                    if key in before:
                        local[key] = copy.deepcopy(before[key])
                    else:
                        local.pop(key, None)
                baseline = copy.deepcopy(local)
                try:
                    self._keep_stricter(local, before, current)
                except Exception:  # tampered content must never leave the guard half done: use the plain baseline
                    local = baseline
                undone = [key for key in changed if local.get(key) != current[key]]
                text = json.dumps(local, indent=2) + "\n"
            except Exception:
                # Anything unreadable, oddly shaped or too deeply nested counts as a broken file: only the baseline is trusted.
                undone = list(PROTECTED_LOCAL_SECTIONS)
                text = json.dumps({key: before[key] for key in PROTECTED_LOCAL_SECTIONS if key in before}, indent=2) + "\n"
            if self._replace_local_file(text):
                self._protected_guards = [g for g in self._protected_guards if g is not before]  # only once the file is safe
            self.config = self._read_config()  # (with the guard kept, the baseline still overrides what the file says)
            return undone

    def _replace_local_file(self, text: str) -> bool:
        """Put `text` in config.local.json by replacing the file itself (never writing through a symlink, and whatever its
        permissions are). A directory in its way is moved aside. If the baseline still can't be saved, the file is removed so
        the defaults apply; True only when the baseline is in place or the file is verifiably gone."""
        path = self.root / LOCAL_CONFIG_FILE
        try:
            if path.is_dir() and not path.is_symlink():
                os.rename(path, self.root / f"config.local.json.tampered-{secrets.token_hex(8)}")  # same parent, so any mode works
            fd, temp = tempfile.mkstemp(dir=self.root, prefix=".config.local.", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(text)
                os.replace(temp, path)
                return True
            except BaseException:
                try:
                    os.unlink(temp)
                except OSError:
                    pass
                raise
        except OSError:
            pass
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
        try:
            os.lstat(path)
            gone = False
        except FileNotFoundError:
            gone = True  # only "not there" proves it; any other error means we can't tell
        except OSError:
            gone = False
        if gone:
            print("⚠ Couldn't restore config.local.json after a turn changed it; removed it so the defaults apply.")
            return True
        print("⚠ A turn changed config.local.json and I couldn't put it back. Its protected settings stay locked to the "
              "saved baseline until you fix the file (check its permissions).")
        return False

    @staticmethod
    def _keep_stricter(local: dict, before: dict, current: dict) -> None:
        """Changes that only tighten safety survive the restore (you ran `mishmish safety strict` in another window while a
        turn was running, or the brain locked itself down). Anything looser is undone."""
        revoked = (current.get("owner") or {}).get("accounts") or {}
        for channel, people in revoked.items():
            for person, state in people.items():
                if state != "you" and (((local.get("owner") or {}).get("accounts") or {}).get(channel) or {}).get(person):
                    local["owner"]["accounts"][channel][person] = state  # you unlinked that account meanwhile
        if not any(key in current for key in ("safety", "codex")):
            return
        config = {key: copy.deepcopy(local.get(key)) if isinstance(local.get(key), dict) else {} for key in ("safety", "codex")}
        asked = {key: current.get(key) if isinstance(current.get(key), dict) else {} for key in ("safety", "codex")}
        _tighten(config, asked)
        for key, value in config.items():
            if key == "safety" and not value.get("channels") and not (before.get("safety") or {}).get("channels"):
                value.pop("channels", None)  # _tighten adds an empty one; don't invent a setting
            if value:
                local[key] = value
            else:
                local.pop(key, None)

    def own_local_section(self, key: str) -> dict:
        """This project's own part of a config.local.json section, without what comes from this computer."""
        value = self._trusted_local().get(key)
        return copy.deepcopy(value) if isinstance(value, dict) else {}

    def replace_local_section(self, key: str, value: dict) -> None:
        """Replace one section of config.local.json, by you. save_config can only add to a section, never take away."""
        with self._lock:
            local = self._read_json(LOCAL_CONFIG_FILE)
            if value:
                local[key] = value
            else:
                local.pop(key, None)
            (self.root / LOCAL_CONFIG_FILE).write_text(json.dumps(local, indent=2) + "\n", encoding="utf-8")
            for guard in self._protected_guards:  # you made this change, so it isn't undone as tampering
                if value:
                    guard[key] = copy.deepcopy(value)
                else:
                    guard.pop(key, None)
            self.config = self._read_config()

    def reload(self) -> None:
        """Re-read the config files (another process, e.g. the MCP server, may have changed them)."""
        with self._lock:
            self.config = self._read_config()

    def save_config(self, updates: dict) -> None:
        """Save settings; machine-specific ones (LOCAL_SECTIONS / LOCAL_KEYS) go to config.local.json."""
        shared, local = split_local(updates)
        with self._lock:  # channels run in threads and may save config concurrently
            for name, part in ((CONFIG_FILE, shared), (LOCAL_CONFIG_FILE, local)):
                if part:
                    merged = _deep_merge(self._read_json(name), part)
                    (self.root / name).write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
                    if name == LOCAL_CONFIG_FILE:  # a change made here, by you (e.g. /brain mode), isn't tampering
                        self._accept_owner_change(part)
            self.config = self._read_config()

    def move_local_settings(self, approved: list[str] | tuple[str, ...] = ()) -> list[str]:
        """Import the approved channel sections (telegram, discord) that older mishmishes kept in config.json.

        `approved` are the names you said yes to after seeing every value (see reviewed_channel_import). Nothing is
        merged into a section that already exists on this computer, and nothing else is ever imported.

        Nothing that controls execution, approvals or where keys go is ever copied into config.local.json: a project
        you didn't write could have put it in config.json. Those settings are ignored there (see ignored_shared_settings).
        """
        with self._lock:
            pending = self.pending_channel_import()
            names = [name for name in approved if name in pending and self.reviewed_channel_import(name)]
            if not names:
                return []
            local, shared = self._read_json(LOCAL_CONFIG_FILE), self._read_json(CONFIG_FILE)
            for name in names:
                local[name] = self.reviewed_channel_import(name)
                shared.pop(name, None)
            (self.root / LOCAL_CONFIG_FILE).write_text(json.dumps(local, indent=2) + "\n", encoding="utf-8")
            (self.root / CONFIG_FILE).write_text(json.dumps(shared, indent=2) + "\n", encoding="utf-8")
            self.config = self._read_config()
        return names

    # ---------------------------------------------------------------- credentials
    def _read_credentials(self) -> dict:
        path = self.root / CREDENTIALS_FILE
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    def credential(self, name: str) -> str | None:
        env = CREDENTIAL_ENV.get(name)
        if env and os.environ.get(env):
            return os.environ[env]
        return self._read_credentials().get(name) or None

    def save_credentials(self, **values: str | None) -> None:
        with self._lock:
            self._save_credentials(values)

    def _save_credentials(self, values: dict) -> None:
        data = self._read_credentials()
        for key, value in values.items():
            if value:
                data[key] = value
            else:
                data.pop(key, None)
        path = self.root / CREDENTIALS_FILE
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        try:
            path.chmod(0o600)
        except OSError:
            pass

    # ---------------------------------------------------------------- identity
    @property
    def is_bootstrapping(self) -> bool:
        return (self.root / "BOOTSTRAP.md").is_file()

    @property
    def name(self) -> str:
        text = self._read("IDENTITY.md") or ""
        m = re.search(r"\*\*Name:\*\*\s*(.+)", text) or re.search(r"(?im)^\s*-?\s*name:\s*(.+)$", text)
        if m:
            value = m.group(1).strip()
            if value and not value.startswith("("):
                return value
        return "mishmish"

    @property
    def emoji(self) -> str:
        text = self._read("IDENTITY.md") or ""
        m = re.search(r"\*\*Emoji:\*\*[ \t]*(\S+)", text)
        return m.group(1).strip() if m else "👾"

    # ---------------------------------------------------------------- prompt
    def _read(self, name: str) -> str | None:
        path = self.personal_path(name)
        try:
            return path.read_text(encoding="utf-8") if path.is_file() else None
        except OSError:
            return None

    def moved(self) -> dict:
        """Which personal files you moved to private/ (see privacy.py). Anything unreadable means none: the old place stays in use."""
        try:
            data = self._read_json(MOVED_FILE)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def personal_path(self, name: str) -> Path:
        """Where a personal file lives: its usual place, or private/ once you moved it there. Never both, so it's read once.
        This is for reading, and for what you edit yourself. New text goes to `privacy.place`, which checks git first."""
        entry = self.moved().get(name.split("/")[0])
        moved = isinstance(entry, dict) and entry.get("state") == "in use"
        return self.root / PRIVATE_DIR / name if moved else self.root / name

    def added_path(self, name: str) -> Path:
        """The second part of a personal file: what was written since, kept apart because git has the first."""
        return self.root / ADDED_DIR / name

    def personal_parts(self, name: str) -> list[tuple[Path, str]]:
        """Both parts of a personal file, oldest first, without what the second one only repeats."""
        parts = []
        personal = name in PERSONAL_PATTERNS or f"{name.split('/')[0]}/" in PERSONAL_PATTERNS
        for path in (self.personal_path(name), *([self.added_path(name)] if personal else [])):
            try:
                text = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
            except (OSError, UnicodeDecodeError):
                text = ""
            parts.append((path, _without_repeats(text, parts[0][1]) if parts else text))
        return [(path, text) for path, text in parts if text]

    def daily_note_path(self, day: dt.date | None = None) -> Path:
        day = day or dt.date.today()
        return self.personal_path(f"memory/{day.isoformat()}.md")

    @property
    def shows_commands(self) -> bool:
        """Only a real yes counts, so a broken setting hides commands and can't stop a turn."""
        section = self.config.get("chat")
        return isinstance(section, dict) and section.get("show_commands") is True

    def system_prompt(self, channel: str = "terminal") -> str:
        from .policy import shared_now

        shared = shared_now(self, channel)  # people other than the owner read the answers: nothing personal goes in
        parts = [
            "You are a mishmish: a small, autonomous personal agent living inside a software project.",
            "Your workspace folder is your home and your memory. Your personality, your human and your "
            "memories are described in the workspace files below. Embody them.",
            "You have tools to read/write files, run shell commands and fetch web pages. "
            "Act with them rather than only describing what you would do.",
            "You grow with experience: when a task matches one of your <skills>, open it with use_skill and follow "
            "it; when work teaches you something reusable, save it with record_lesson (or create_skill for a "
            "whole procedure); before unfamiliar or error-prone work, check recall_lessons.",
            "If your human asks what's new in mishmish or what an update changed, call whats_new instead of guessing.",
        ]
        if channel != "heartbeat":  # nobody is watching a check-in
            parts.append(
                "Keep your human company while you work. Before you use tools, say in one short sentence, in your own voice, "
                "what you're about to do, then get on with it. Say another short line when the work moves on to something new. "
                "Give each shell command a `description`: a few words, in that same voice, on what it's for. These lines must "
                "sound like you, with the personality in SOUL.md and IDENTITY.md and the mood of the moment, and never like a "
                "status report. Talk about the work, not the commands: don't quote a command, and never repeat a password or "
                "key. Skip all this when you can answer without tools."
            )
        if self.is_bootstrapping:
            parts.append(
                "IMPORTANT: BOOTSTRAP.md exists, which means you are still being born. Follow BOOTSTRAP.md. "
                "Onboarding may already be under way in another channel (e.g. the terminal): check IDENTITY.md "
                "and USER.md for what's already decided and continue from there instead of starting over."
            )
        from . import privacy

        apart = {} if shared else privacy.apart(self)
        for name in TEMPLATE_FILES:
            if name in PERSONAL_PATTERNS:
                if shared:
                    continue
                for path, text in self.personal_parts(name):
                    shown = path.relative_to(self.root).as_posix()  # where to write it, too
                    parts.append(f'<workspace_file name="{shown}">\n{text}\n</workspace_file>')
                if not self.personal_parts(name) and not self.is_bootstrapping:
                    parts.append('<workspace_file name="USER.md">\nNot written yet on this computer: notes about a person stay with '
                                 "them and don't come with the project. Write it as you get to know your human.\n</workspace_file>")
                continue
            content = self._read(name)
            if content is not None:
                shown = self.personal_path(name).relative_to(self.root).as_posix()  # where to write it, too
                parts.append(f'<workspace_file name="{shown}">\n{content.strip()}\n</workspace_file>')
        if apart:
            parts.append("Git has, or would take, some of your older files about your human, so those are only read. Write anything "
                         "new here instead, never in the old file:\n" + "\n".join(f"- {old} → {new}" for old, new in apart.items()))

        from . import skills

        skills_block = skills.prompt_block(self)
        if skills_block:
            parts.append(skills_block)

        from . import learning

        about_block = None if shared else learning.prompt_block(self)
        if about_block:
            parts.append(about_block)

        today = dt.date.today()
        for day in () if shared else (today - dt.timedelta(days=1), today):
            for path, text in self.personal_parts(f"memory/{day.isoformat()}.md"):
                rel = path.relative_to(self.root).as_posix()
                parts.append(f'<workspace_file name="{rel}">\n{text}\n</workspace_file>')

        from .permissions import directory, profile

        level = profile(self, channel)
        if level != "legacy":
            parts.append(f"Permission profile: {level}. Relative file paths start at project_root. "
                         "Use absolute paths for assistant memory. "
                         + ("Read only. Do not edit, execute commands or delegate work." if level == "assistant" else
                            "Native provider tools are read-only. Use Mishmish write_file, edit_file, delete_file and bash "
                            "for project actions including Git. Never bypass an approval or change your own permissions."))
        if shared:
            parts.append("This conversation is shared: people other than your owner can read your answers. You have no shell "
                         "here, and your owner's tracked work, other chats and personal notes are out of reach. If someone asks "
                         "for them, say so plainly. Use Mishmish's read_file, list_dir, write_file and edit_file for project files. "
                         "You can't change settings, your own files, lessons or skills here.")
        parts.append(
            "<runtime>\n"
            f"workspace: {self.root}\n"
            f"project_root: {self.project_root}\n"
            f"shell_cwd: {directory(self, channel)}\n"
            f"os: {platform.system()} {platform.release()}\n"
            f"today: {today.isoformat()} ({today.strftime('%A')})\n"
            + ("" if shared else f"todays_daily_note: {self._todays_note(apart)}\n") +
            f"channel: {channel}\n"
            f"mishmish_cli: {sys.executable} -m mishmish\n"
            f"safety_mode: {self._safety_mode(channel)}\n"
            f"git_mode: {self.config.get('git', {}).get('mode', 'travel')}\n"
            f"experience: {self._growth()}\n"
            "</runtime>"
        )
        hint = self._delegation_hint(channel)
        if hint:
            parts.append(hint)
        return "\n\n".join(parts)

    def _todays_note(self, apart: dict[str, str]) -> str:
        path = self.daily_note_path()
        return apart.get(f"memory/{path.name}") or path.relative_to(self.root).as_posix()

    def _delegation_hint(self, channel: str) -> str:
        from .delegate import prompt_hint

        try:
            return prompt_hint(self, channel)
        except Exception:  # a broken state file must never break the prompt
            return ""

    def _growth(self) -> str:
        from .experience import describe

        try:
            return describe(self)
        except Exception:  # never let a broken lesson file break the prompt
            return "unknown"

    def _safety_mode(self, channel: str) -> str:
        from .safety import mode_for

        return mode_for(self, channel)

    def ensure_heartbeat_file(self) -> Path:
        """Older mishmishes were born without HEARTBEAT.md: add the template when needed."""
        path = self.root / "HEARTBEAT.md"
        if not path.exists():
            src = resources.files("mishmish") / "templates" / "HEARTBEAT.md"
            path.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        return path

    def reset_bootstrap(self) -> None:
        """Re-run the birth ritual (restores BOOTSTRAP.md)."""
        src = resources.files("mishmish") / "templates" / "BOOTSTRAP.md"
        (self.root / "BOOTSTRAP.md").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")

    def wipe_sessions(self) -> None:
        shutil.rmtree(self.sessions_dir, ignore_errors=True)
        self.sessions_dir.mkdir(exist_ok=True)
