"""Browser sign-in through each vendor's official CLI (the mishmish never sees or stores these tokens).

- Claude: `ant auth login` (Anthropic CLI) signs in to a Claude Console account and stores an OAuth
  profile in ~/.config/anthropic/. The Anthropic SDK reads and refreshes it. Usage is billed to that
  Console account like API usage; there's just no key to copy.
- Claude subscription: `claude auth login` (Claude Code). The mishmish then runs `claude -p` as its brain, so your
  subscription is used through Anthropic's own client (see providers/claude_code.py).
- OpenAI: `codex login` (OpenAI Codex CLI) signs in with your ChatGPT account. The mishmish then runs
  `codex exec` as its brain, so your ChatGPT plan is used through OpenAI's own client.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ANT_INSTALL = """The Anthropic CLI (`ant`) is needed for Claude browser sign-in. Install it:
  macOS:        brew install anthropics/tap/ant
  Linux / WSL:  download a release from https://github.com/anthropics/anthropic-cli/releases
                and put the `ant` binary on your PATH
  With Go:      go install github.com/anthropics/anthropic-cli/v2/cmd/ant@latest
Then run `mishmish auth` again."""

CODEX_INSTALL = """The OpenAI Codex CLI (`codex`) is needed for ChatGPT sign-in.
Run `mishmish auth` and choose ChatGPT: it can install Codex for you (it asks first).
Or install it yourself:
  macOS / Linux:  curl -fsSL https://chatgpt.com/codex/install.sh | sh
  Windows:        powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 | iex"
  With Node.js:   npm install -g @openai/codex"""


# In `-p` mode these beat the login in the account's folder, so real runs remove them. Checks must too, or they describe a
# login that no real run would use: with one set, `claude auth status` says signed in, even for an empty folder, with no email.
SCRUBBED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_PROFILE")


CLAUDE_INSTALL = """Claude Code (`claude`) is needed to use your Claude subscription. Install it:
  macOS / Linux / WSL:  curl -fsSL https://claude.ai/install.sh | bash
  With Node.js:         npm install -g @anthropic-ai/claude-code
Then run `mishmish brain add claude_code`."""


# ----------------------------------------------------------------------------- Anthropic
def anthropic_config_dir() -> Path:
    env = os.environ.get("ANTHROPIC_CONFIG_DIR")
    if env:
        return Path(env)
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Anthropic"
    return Path.home() / ".config" / "anthropic"


def anthropic_profile_exists(profile: str) -> bool:
    return (anthropic_config_dir() / "credentials" / f"{profile}.json").is_file()


def ant_path() -> str | None:
    return shutil.which("ant")


def anthropic_login(profile: str, no_browser: bool = False, run=None) -> bool:
    """Run `ant auth login` interactively. Returns True when the profile exists afterwards."""
    ant = ant_path()
    if not ant:
        print(ANT_INSTALL)
        return False
    cmd = [ant, "auth", "login", "--profile", profile]
    if no_browser:
        cmd.append("--no-browser")
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    (run or subprocess.run)(cmd, env=env)
    return anthropic_profile_exists(profile)


# ----------------------------------------------------------------------------- OpenAI Codex
def codex_path(command: str = "codex") -> str | None:
    return shutil.which(command)


def codex_logged_in(command: str = "codex", env: dict | None = None) -> bool:
    exe = codex_path(command)
    if not exe:
        return False
    try:
        proc = subprocess.run([exe, "login", "status"], capture_output=True, text=True, timeout=30,
                              env={**os.environ, **env} if env else None)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def codex_login(command: str = "codex", device_auth: bool = False, env: dict | None = None, run=None) -> bool:
    """Run `codex login` interactively (browser, or device code for headless machines)."""
    exe = codex_path(command)
    if not exe:
        print(CODEX_INSTALL)
        return False
    cmd = [exe, "login"] + (["--device-auth"] if device_auth else [])
    full_env = {**os.environ, **env} if env else None
    (run or subprocess.run)(cmd, env=full_env)
    return codex_logged_in(command, env)


# ----------------------------------------------------------------------------- Claude Code
def claude_env(account_env: dict | None = None) -> dict:
    """The environment for every `claude` we start: the account's folder, and no other login that could beat it."""
    env = {k: v for k, v in os.environ.items() if k not in SCRUBBED_ENV}
    env.update(account_env or {})
    return env


def claude_logged_in(command: str = "claude", env: dict | None = None) -> bool:
    exe = shutil.which(command)
    if not exe:
        return False
    try:
        proc = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, timeout=30,
                              env=claude_env(env), stdin=subprocess.DEVNULL)
        return bool(json.loads(proc.stdout).get("loggedIn"))
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def check_email(email: str) -> None:
    """It goes on a command line, so it must look like an address and never like an option."""
    if not re.fullmatch(r"[^\s@-][^\s@]*@[^\s@]+\.[^\s@]+", email):
        raise ValueError(f"{email} doesn't look like an email address.")


def claude_login(command: str = "claude", env: dict | None = None, run=None, email: str | None = None) -> bool:
    """Run `claude auth login` interactively. It uses Claude's own browser flow and stores its own tokens.

    `email` only fills in the sign-in page. A browser already signed in can still choose its own account.
    """
    if email:
        check_email(email)
    exe = shutil.which(command)
    if not exe:
        print(CLAUDE_INSTALL)
        return False
    (run or subprocess.run)([exe, "auth", "login"] + (["--email", email] if email else []), env=claude_env(env))
    return claude_logged_in(command, env)


def sign_out(kind: str, exe: str, env: dict) -> bool | None:
    """Run the vendor's own sign-out for one account. True = signed out, False = still signed in, None = can't tell."""
    full = claude_env(env)
    logout, status = ([exe, "logout"], [exe, "login", "status"]) if kind == "codex" else ([exe, "auth", "logout"], [exe, "auth", "status"])
    try:
        subprocess.run(logout, capture_output=True, text=True, timeout=30, env=full, stdin=subprocess.DEVNULL)
        proc = subprocess.run(status, capture_output=True, text=True, timeout=30, env=full, stdin=subprocess.DEVNULL)
        return proc.returncode != 0 if kind == "codex" else not json.loads(proc.stdout).get("loggedIn")
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return None


def is_headless() -> bool:
    return sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
