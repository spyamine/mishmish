"""Browser sign-in through each vendor's official CLI (the mishmish never sees or stores these tokens).

- Claude: `ant auth login` (Anthropic CLI) signs in to a Claude Console account and stores an OAuth
  profile in ~/.config/anthropic/. The Anthropic SDK reads and refreshes it. Usage is billed to that
  Console account like API usage; there's just no key to copy.
  Claude.ai Pro/Max subscriptions can't be used by third-party tools.
- OpenAI: `codex login` (OpenAI Codex CLI) signs in with your ChatGPT account. The mishmish then runs
  `codex exec` as its brain, so your ChatGPT plan is used through OpenAI's own client.
"""

from __future__ import annotations

import os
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


def anthropic_login(profile: str, no_browser: bool = False) -> bool:
    """Run `ant auth login` interactively. Returns True when the profile exists afterwards."""
    ant = ant_path()
    if not ant:
        print(ANT_INSTALL)
        return False
    cmd = [ant, "auth", "login", "--profile", profile]
    if no_browser:
        cmd.append("--no-browser")
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    subprocess.run(cmd, env=env)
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


def codex_login(command: str = "codex", device_auth: bool = False, env: dict | None = None) -> bool:
    """Run `codex login` interactively (browser, or device code for headless machines)."""
    exe = codex_path(command)
    if not exe:
        print(CODEX_INSTALL)
        return False
    cmd = [exe, "login"] + (["--device-auth"] if device_auth else [])
    full_env = {**os.environ, **env} if env else None
    subprocess.run(cmd, env=full_env)
    return codex_logged_in(command, env)


def is_headless() -> bool:
    return sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
