"""Codex auto-install: OS detection, method choice, consent, fallback and path discovery (nothing is installed)."""

import subprocess
import sys
from types import SimpleNamespace

from mishmish import cli, installer
from mishmish.installer import SystemInfo, install_codex, install_methods


def info(os_name, **tools):
    return SystemInfo(os=os_name, arch="x86_64", tools=tools)


def test_methods_per_os():
    linux = install_methods(info("linux", curl="/usr/bin/curl", sh="/bin/sh", npm="/usr/bin/npm"))
    assert [m.name for m in linux] == ["OpenAI's official installer", "npm"]
    assert linux[0].display == "curl -fsSL https://chatgpt.com/codex/install.sh | sh"
    assert linux[0].env == {"CODEX_NON_INTERACTIVE": "1"}

    mac = install_methods(info("macos", curl="c", sh="s", brew="b"))
    assert [m.name for m in mac] == ["OpenAI's official installer", "Homebrew"]
    assert mac[1].command == ["brew", "install", "--cask", "codex"]

    win = install_methods(info("windows", powershell="ps"))
    assert win[0].command[0] == "powershell" and "install.ps1" in win[0].command[-1]

    assert install_methods(info("linux", wget="w", sh="s"))[0].display.startswith("wget -qO-")
    assert install_methods(info("linux")) == []


def test_declined_runs_nothing(monkeypatch):
    monkeypatch.setattr(installer, "find_codex", lambda i, which=None: None)
    ran = []
    out = []
    path = install_codex(ask=lambda q: False, info=info("linux", curl="c", sh="s"),
                         run=lambda *a, **k: ran.append(a), out=out.append)
    assert path is None and ran == []
    assert any("install it yourself" in line.lower() or "To install Codex yourself" in line for line in out)


def test_falls_back_to_next_method(tmp_path, monkeypatch):
    state = {"installed": False}
    monkeypatch.setattr(installer, "find_codex", lambda i, which=None: "/home/u/.local/bin/codex" if state["installed"] else None)
    calls = []

    def run(cmd, env=None):
        calls.append((cmd, env.get("CODEX_NON_INTERACTIVE")))
        if cmd[0] == "npm":
            state["installed"] = True
            return SimpleNamespace(returncode=0)
        return SimpleNamespace(returncode=1)  # official installer "fails" (e.g. offline)

    path = install_codex(ask=lambda q: True, info=info("linux", curl="c", sh="s", npm="n"), run=run, out=lambda s: None)
    assert path == "/home/u/.local/bin/codex"
    assert [c[0][0] for c in calls] == ["sh", "npm"]
    assert calls[0][1] == "1"  # official installer runs non-interactively


def test_find_codex_outside_path(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_INSTALL_DIR", str(tmp_path))
    exe = tmp_path / "codex"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    assert installer.find_codex(info("linux"), which=lambda name: None) == str(exe)


def test_auth_flow_installs_codex_then_signs_in(ws, tmp_path, monkeypatch):
    """`mishmish auth` -> ChatGPT -> Codex missing -> user agrees -> installed -> sign in -> path saved."""
    fake = tmp_path / "bin" / "codex"

    def fake_install(ask):
        assert ask("Install Codex this way now?")
        fake.parent.mkdir()
        fake.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(0)\n", encoding="utf-8")  # `codex login status` -> signed in
        fake.chmod(0o755)
        return str(fake)

    monkeypatch.setattr(installer, "install_codex", fake_install)
    monkeypatch.setattr("mishmish.auth.codex_path", lambda command="codex": command if command == str(fake) and fake.exists() else None)
    answers = iter(["3", "y", "y", ""])  # ChatGPT, allow install, reuse login, default model
    monkeypatch.setattr("builtins.input", lambda p="": next(answers))
    assert cli._auth_flow(ws) is True
    assert ws.config["provider"] == "codex"
    assert ws.config["codex"]["command"] == str(fake)


def test_auth_flow_install_refused(ws, monkeypatch):
    monkeypatch.setattr("mishmish.auth.codex_path", lambda command="codex": None)
    monkeypatch.setattr(installer, "find_codex", lambda i, which=None: None)
    monkeypatch.setattr(installer, "detect_system", lambda: info("linux", curl="c", sh="s"))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not run")))
    answers = iter(["3", "n"])  # ChatGPT, refuse install
    monkeypatch.setattr("builtins.input", lambda p="": next(answers))
    assert cli._auth_flow(ws) is False
    assert ws.config["provider"] == "anthropic"  # unchanged
