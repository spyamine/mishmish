"""Detect the computer's setup and install the OpenAI Codex CLI (with the user's permission).

Order of preference:
1. OpenAI's official standalone installer (macOS/Linux: install.sh, Windows: install.ps1).
   It needs no Node.js and no admin rights: it installs into your home folder
   (~/.local/bin/codex, or %LOCALAPPDATA%\\Programs\\OpenAI\\Codex\\bin on Windows) and adds that to PATH.
2. Homebrew (macOS): brew install --cask codex
3. npm (any OS with Node.js): npm install -g @openai/codex
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

INSTALL_SH = "https://chatgpt.com/codex/install.sh"
INSTALL_PS1 = "https://chatgpt.com/codex/install.ps1"


@dataclass
class SystemInfo:
    os: str  # "macos" | "linux" | "windows"
    arch: str
    wsl: bool = False
    tools: dict[str, str | None] = field(default_factory=dict)

    @property
    def label(self) -> str:
        names = {"macos": "macOS", "linux": "Linux", "windows": "Windows"}
        arch = {"arm64": "Apple Silicon", "aarch64": "ARM64", "x86_64": "x64", "amd64": "x64"}.get(self.arch.lower(), self.arch)
        return f"{names.get(self.os, self.os)}{' (WSL)' if self.wsl else ''} · {arch}"

    def has(self, tool: str) -> bool:
        return bool(self.tools.get(tool))


def detect_system(which: Callable[[str], str | None] = shutil.which) -> SystemInfo:
    system = platform.system().lower()
    os_name = {"darwin": "macos", "windows": "windows"}.get(system, "linux")
    wsl = os_name == "linux" and "microsoft" in platform.release().lower()
    tools = {name: which(name) for name in ("curl", "wget", "sh", "powershell", "pwsh", "brew", "npm", "node", "codex")}
    return SystemInfo(os=os_name, arch=platform.machine() or "unknown", wsl=wsl, tools=tools)


@dataclass
class InstallMethod:
    name: str
    command: list[str]
    explanation: str
    env: dict[str, str] = field(default_factory=dict)

    @property
    def display(self) -> str:
        if self.command[:2] == ["sh", "-c"]:
            return self.command[-1]
        if "-Command" in self.command:
            return f'{self.command[0]} -ExecutionPolicy Bypass -Command "{self.command[-1]}"'
        return " ".join(self.command)


def install_methods(info: SystemInfo) -> list[InstallMethod]:
    """Possible ways to install Codex on this machine, best first."""
    methods: list[InstallMethod] = []
    quiet = {"CODEX_NON_INTERACTIVE": "1"}  # skip the installer's own "Start Codex now?" prompt
    if info.os in ("macos", "linux"):
        if info.has("curl") and info.has("sh"):
            methods.append(InstallMethod(
                "OpenAI's official installer",
                ["sh", "-c", f"curl -fsSL {INSTALL_SH} | sh"],
                "Downloads Codex from OpenAI into ~/.local/bin (no Node.js, no admin rights) and adds it to your PATH.",
                quiet,
            ))
        elif info.has("wget") and info.has("sh"):
            methods.append(InstallMethod(
                "OpenAI's official installer",
                ["sh", "-c", f"wget -qO- {INSTALL_SH} | sh"],
                "Downloads Codex from OpenAI into ~/.local/bin (no Node.js, no admin rights) and adds it to your PATH.",
                quiet,
            ))
    if info.os == "windows":
        shell = "powershell" if info.has("powershell") else ("pwsh" if info.has("pwsh") else None)
        if shell:
            methods.append(InstallMethod(
                "OpenAI's official installer",
                [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", f"irm {INSTALL_PS1} | iex"],
                "Downloads Codex from OpenAI into your user folder (no Node.js, no admin rights) and adds it to your PATH.",
                quiet,
            ))
    if info.os == "macos" and info.has("brew"):
        methods.append(InstallMethod("Homebrew", ["brew", "install", "--cask", "codex"], "Installs Codex with Homebrew."))
    if info.has("npm"):
        methods.append(InstallMethod("npm", ["npm", "install", "-g", "@openai/codex"], "Installs Codex with Node.js's npm."))
    return methods


def candidate_paths(info: SystemInfo) -> list[Path]:
    """Places Codex may land after installing, even if this terminal's PATH isn't refreshed yet."""
    home = Path.home()
    exe = "codex.exe" if info.os == "windows" else "codex"
    paths = []
    if os.environ.get("CODEX_INSTALL_DIR"):
        paths.append(Path(os.environ["CODEX_INSTALL_DIR"]) / exe)
    if info.os == "windows":
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        paths.append(local / "Programs" / "OpenAI" / "Codex" / "bin" / exe)
        paths.append(Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") / "npm" / "codex.cmd")
    else:
        paths += [home / ".local" / "bin" / exe, Path("/opt/homebrew/bin") / exe, Path("/usr/local/bin") / exe]
    return paths


def find_codex(info: SystemInfo, which: Callable[[str], str | None] = shutil.which) -> str | None:
    found = which("codex")
    if found:
        return found
    for path in candidate_paths(info):
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    if info.has("npm"):  # npm's global bin folder may not be on PATH
        try:
            prefix = subprocess.run(["npm", "prefix", "-g"], capture_output=True, text=True, timeout=30).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            prefix = ""
        if prefix:
            for path in (Path(prefix) / "bin" / "codex", Path(prefix) / "codex.cmd"):
                if path.is_file():
                    return str(path)
    return None


def install_codex(
    ask: Callable[[str], bool],
    info: SystemInfo | None = None,
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    out: Callable[[str], None] = print,
) -> str | None:
    """Offer to install Codex, asking before each attempt. Returns the path to `codex`, or None."""
    info = info or detect_system()
    existing = find_codex(info)
    if existing:
        return existing

    tools = ", ".join(f"{t}: {'yes' if info.has(t) else 'no'}" for t in ("npm", "brew") if info.os == "macos" or t != "brew")
    out("\nThe ChatGPT sign-in needs OpenAI's Codex CLI, which isn't installed yet.")
    out(f"Detected: {info.label} · {tools}")
    methods = install_methods(info)
    if not methods:
        out(manual_instructions(info))
        return None

    for i, method in enumerate(methods):
        out(f"\n{'Option' if i == 0 else 'Alternative'}: {method.name}")
        out(f"  {method.explanation}")
        out(f"  Command: {method.display}")
        if not ask("Install Codex this way now?"):
            continue
        env = {**os.environ, **method.env}
        try:
            result = run(method.command, env=env)
            ok = result.returncode == 0
        except OSError as e:
            out(f"  ✗ Could not run it: {e}")
            ok = False
        path = find_codex(info) if ok else None
        if path:
            out(f"✓ Codex installed: {path}")
            return path
        out("  ✗ That didn't work." + (" Let's try another way." if i + 1 < len(methods) else ""))

    out("\n" + manual_instructions(info))
    return None


def manual_instructions(info: SystemInfo) -> str:
    if info.os == "windows":
        how = f'  powershell -ExecutionPolicy ByPass -c "irm {INSTALL_PS1} | iex"\n  or: npm install -g @openai/codex'
    elif info.os == "macos":
        how = f"  curl -fsSL {INSTALL_SH} | sh\n  or: brew install --cask codex\n  or: npm install -g @openai/codex"
    else:
        how = f"  curl -fsSL {INSTALL_SH} | sh\n  or: npm install -g @openai/codex"
    return f"To install Codex yourself, run one of:\n{how}\nThen run `mishmish auth` again."
