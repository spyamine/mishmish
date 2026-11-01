"""A minion's home: its workspace folder, config, credentials and system prompt."""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
import platform
import re
import shutil
import sys
import threading
from importlib import resources
from pathlib import Path
from typing import Any

WORKSPACE_DIRNAME = ".minion"
CONFIG_FILE = "config.json"
LOCAL_CONFIG_FILE = "config.local.json"
CREDENTIALS_FILE = "credentials.json"

# Settings that only make sense on this computer. They are saved in config.local.json (git-ignored), so the
# minion can travel with the project without carrying one machine's paths or one person's chat pairing.
LOCAL_SECTIONS = ("telegram", "discord")
LOCAL_KEYS = (("codex", "command"),)

# What stays on this computer when the minion travels with the project (written to .minion/.gitignore).
PRIVATE_PATTERNS = [CREDENTIALS_FILE, LOCAL_CONFIG_FILE, "sessions/", "inbox/", "experience/stats.json", "*.tmp"]

# Files injected into the system prompt, in a fixed order (stable order keeps prompt caching effective).
CONTEXT_FILES = ["AGENTS.md", "SOUL.md", "IDENTITY.md", "USER.md", "TOOLS.md", "MEMORY.md", "HEARTBEAT.md"]
TEMPLATE_FILES = CONTEXT_FILES + ["BOOTSTRAP.md"]

DEFAULT_MODELS = {
    "anthropic": "claude-opus-5-5",
    "openai": "gpt-5",
    "codex": None,  # None = Codex's own default model for your ChatGPT plan
}

DEFAULT_CONFIG: dict[str, Any] = {
    "provider": "anthropic",
    "model": DEFAULT_MODELS["anthropic"],
    "max_tokens": 64000,
    "max_steps": 60,
    "anthropic": {
        "auth": "api_key",  # "api_key" or "oauth" (browser sign-in via `ant auth login`)
        "profile": "minion",  # Anthropic OAuth profile name used when auth = "oauth"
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
        "bypass_sandbox": True,  # full access, like the built-in tools; False -> use `sandbox`
        "sandbox": "workspace-write",
        "extra_args": [],
    },
    # Ask before acting: "free" (never asks), "careful" (risky actions), "strict" (everything but reading).
    "safety": {
        "mode": "free",
        "channels": {},  # per-channel overrides, e.g. {"telegram": "careful"}
        "timeout_seconds": 600,  # no answer in time = no
        "safe_commands": None,  # None = built-in list (ls, cat, git status, pytest…)
        "rules": [],  # "always allow" rules, added from approval prompts
    },
    # How the minion lives in git: "travel" (committed with the project, secrets ignored) or "local" (all ignored).
    "git": {"mode": "travel"},
    # Scheduled check-ins: every N minutes the minion reads HEARTBEAT.md and only speaks up when needed.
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
        "hive": None,  # shared folder for every minion on this computer; None = ~/.minion-hive ($MINION_HIVE wins)
    },
    "dashboard": {"port": 7766},
    "shell": {
        "timeout": 300,
        "cwd": "workspace",  # "workspace" or "project"
    },
    # Chat channels. `enabled` channels start automatically with `minion chat` / `minion serve`.
    # `pairing`: while no allowed user is set, the first person to message the bot becomes its owner.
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


def split_local(updates: dict) -> tuple[dict, dict]:
    """Split a config update into (shared, local) parts."""
    shared, local = {}, {}
    for key, value in updates.items():
        if key in LOCAL_SECTIONS:
            local[key] = value
            continue
        nested = [sub for top, sub in LOCAL_KEYS if top == key]
        if nested and isinstance(value, dict):
            value = dict(value)
            for sub in nested:
                if sub in value:
                    local.setdefault(key, {})[sub] = value.pop(sub)
            if not value:
                continue
        shared[key] = value
    return shared, local


def write_private_gitignore(root: Path) -> Path:
    """`.minion/.gitignore`: keys, chats and machine settings never leave this computer."""
    path = Path(root) / ".gitignore"
    header = "# Stays on this computer. Everything else in .minion/ can travel with the project.\n"
    path.write_text(header + "\n".join(PRIVATE_PATTERNS) + "\n")
    return path


def find_workspace(start: Path | None = None) -> Path | None:
    """Locate a workspace: $MINION_HOME, else the nearest `.minion/` walking up from `start`."""
    env = os.environ.get("MINION_HOME")
    if env:
        return Path(env).expanduser().resolve()
    here = (start or Path.cwd()).resolve()
    for folder in [here, *here.parents]:
        candidate = folder / WORKSPACE_DIRNAME
        if (candidate / CONFIG_FILE).is_file():
            return candidate
    return None


class Workspace:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self._lock = threading.RLock()
        if not (self.root / CONFIG_FILE).is_file():
            raise WorkspaceError(f"No minion workspace at {self.root} (missing {CONFIG_FILE}). Run `minion init`.")
        self.config = self._read_config()

    # ---------------------------------------------------------------- creation
    @classmethod
    def create(cls, root: Path, provider: str = "anthropic", model: str | None = None) -> "Workspace":
        root = Path(root).resolve()
        root.mkdir(parents=True, exist_ok=True)
        if (root / CONFIG_FILE).exists():
            raise WorkspaceError(f"A minion already lives at {root}.")
        templates = resources.files("minion") / "templates"
        for name in TEMPLATE_FILES:
            target = root / name
            if not target.exists():
                target.write_text(templates.joinpath(name).read_text(encoding="utf-8"), encoding="utf-8")
        for sub in ("memory", "sessions"):
            (root / sub).mkdir(exist_ok=True)
        write_private_gitignore(root)
        config = {"provider": provider, "model": model or DEFAULT_MODELS.get(provider)}
        (root / CONFIG_FILE).write_text(json.dumps(config, indent=2) + "\n")
        return cls(root)

    @classmethod
    def load(cls, root: Path | str | None = None) -> "Workspace":
        if root is None:
            found = find_workspace()
            if found is None:
                raise WorkspaceError("No minion found here. Run `minion init` first (or set MINION_HOME).")
            root = found
        return cls(Path(root))

    # ---------------------------------------------------------------- paths
    @property
    def project_root(self) -> Path:
        """The folder the minion was installed into (the workspace's parent)."""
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
        return json.loads(path.read_text()) if path.is_file() else {}

    def _read_config(self) -> dict:
        """Defaults, then config.json (travels with the project), then config.local.json (this computer)."""
        return _deep_merge(_deep_merge(DEFAULT_CONFIG, self._read_json(CONFIG_FILE)), self._read_json(LOCAL_CONFIG_FILE))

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
                    (self.root / name).write_text(json.dumps(merged, indent=2) + "\n")
            self.config = self._read_config()

    def move_local_settings(self) -> list[str]:
        """Move machine-specific settings out of config.json (older minions kept everything there)."""
        with self._lock:
            shared = self._read_json(CONFIG_FILE)
            keep, local = split_local(shared)
            if not local:
                return []
            merged_local = _deep_merge(local, self._read_json(LOCAL_CONFIG_FILE))  # existing local values win
            (self.root / LOCAL_CONFIG_FILE).write_text(json.dumps(merged_local, indent=2) + "\n")
            (self.root / CONFIG_FILE).write_text(json.dumps(keep, indent=2) + "\n")
            self.config = self._read_config()
        moved = [k for k in local if k in LOCAL_SECTIONS]
        moved += [".".join(path) for path in LOCAL_KEYS if path[1] in (local.get(path[0]) or {})]
        return moved

    # ---------------------------------------------------------------- credentials
    def _read_credentials(self) -> dict:
        path = self.root / CREDENTIALS_FILE
        return json.loads(path.read_text()) if path.is_file() else {}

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
        path.write_text(json.dumps(data, indent=2) + "\n")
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
        return "minion"

    @property
    def emoji(self) -> str:
        text = self._read("IDENTITY.md") or ""
        m = re.search(r"\*\*Emoji:\*\*[ \t]*(\S+)", text)
        return m.group(1).strip() if m else "👾"

    # ---------------------------------------------------------------- prompt
    def _read(self, name: str) -> str | None:
        path = self.root / name
        try:
            return path.read_text(encoding="utf-8") if path.is_file() else None
        except OSError:
            return None

    def daily_note_path(self, day: dt.date | None = None) -> Path:
        day = day or dt.date.today()
        return self.root / "memory" / f"{day.isoformat()}.md"

    def system_prompt(self, channel: str = "terminal") -> str:
        parts = [
            "You are a minion: a small, autonomous personal agent living inside a software project.",
            "Your workspace folder is your home and your memory. Your personality, your human and your "
            "memories are described in the workspace files below. Embody them.",
            "You have tools to read/write files, run shell commands and fetch web pages. "
            "Act with them rather than only describing what you would do.",
            "You grow with experience: when a task matches one of your <skills>, open it with use_skill and follow "
            "it; when work teaches you something reusable, save it with record_lesson (or create_skill for a "
            "whole procedure); before unfamiliar or error-prone work, check recall_lessons.",
        ]
        if self.is_bootstrapping:
            parts.append(
                "IMPORTANT: BOOTSTRAP.md exists, which means you are still being born. Follow BOOTSTRAP.md. "
                "Onboarding may already be under way in another channel (e.g. the terminal): check IDENTITY.md "
                "and USER.md for what's already decided and continue from there instead of starting over."
            )
        for name in TEMPLATE_FILES:
            content = self._read(name)
            if content is not None:
                parts.append(f'<workspace_file name="{name}">\n{content.strip()}\n</workspace_file>')

        from . import skills

        skills_block = skills.prompt_block(self)
        if skills_block:
            parts.append(skills_block)

        today = dt.date.today()
        for day in (today - dt.timedelta(days=1), today):
            note = self.daily_note_path(day)
            if note.is_file():
                rel = note.relative_to(self.root)
                parts.append(f'<workspace_file name="{rel}">\n{note.read_text(encoding="utf-8").strip()}\n</workspace_file>')

        parts.append(
            "<runtime>\n"
            f"workspace: {self.root}\n"
            f"project_root: {self.project_root}\n"
            f"shell_cwd: {self.shell_cwd}\n"
            f"os: {platform.system()} {platform.release()}\n"
            f"today: {today.isoformat()} ({today.strftime('%A')})\n"
            f"todays_daily_note: memory/{today.isoformat()}.md\n"
            f"channel: {channel}\n"
            f"minion_cli: {sys.executable} -m minion\n"
            f"safety_mode: {self._safety_mode(channel)}\n"
            f"git_mode: {self.config.get('git', {}).get('mode', 'travel')}\n"
            f"experience: {self._growth()}\n"
            "</runtime>"
        )
        return "\n\n".join(parts)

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
        """Older minions were born without HEARTBEAT.md: add the template when needed."""
        path = self.root / "HEARTBEAT.md"
        if not path.exists():
            src = resources.files("minion") / "templates" / "HEARTBEAT.md"
            path.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        return path

    def reset_bootstrap(self) -> None:
        """Re-run the birth ritual (restores BOOTSTRAP.md)."""
        src = resources.files("minion") / "templates" / "BOOTSTRAP.md"
        (self.root / "BOOTSTRAP.md").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")

    def wipe_sessions(self) -> None:
        shutil.rmtree(self.sessions_dir, ignore_errors=True)
        self.sessions_dir.mkdir(exist_ok=True)
