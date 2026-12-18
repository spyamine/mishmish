"""Local, per-project trust. Profiles never change a remote channel's grants."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import tempfile
from pathlib import Path

PROFILES = ("assistant", "developer", "autonomous", "legacy")
LOCAL = ("terminal", "cli", "dashboard")
PROJECT_TOOLS = ("read_file", "list_dir", "write_file", "edit_file", "delete_file", "bash")


def selected(ws):
    value = ws.config["safety"].get("profile", "legacy")
    return value if value in PROFILES else "assistant"


def profile(ws, channel):
    if channel not in (*LOCAL, "scheduled"):  # scheduled work gets the same ceiling as work you start here
        return "legacy"
    value = selected(ws)
    cfg = ws.config["safety"]
    if value != "legacy" and ("strict" in (cfg.get("mode"), (cfg.get("channels") or {}).get(channel))
                              or ws.config["codex"].get("sandbox") == "read-only"):
        return "assistant"
    return value


def directory(ws, channel):
    return ws.shell_cwd if profile(ws, channel) == "legacy" else ws.project_root


def set_profile(ws, name):
    if name not in PROFILES:
        raise ValueError("Choose assistant, developer, autonomous or legacy.")
    ws.save_config({"safety": {"profile": name}})


def probe(ws):
    """Check the actual filesystem, without staging or changing any existing file."""
    try:
        with tempfile.NamedTemporaryFile(dir=ws.project_root, prefix=".mish-check-") as f:
            f.write(b"ok")
            f.flush()
    except OSError as exc:
        return str(exc)
    return None


def report(ws, channel="terminal", doctor=False, brief=False):
    from . import safety
    from .providers.codex_backend import CodexBackend

    name = profile(ws, channel)
    title = name if name == selected(ws) else f"{name} (requested {selected(ws)}, limited by strict or read-only settings)"
    lines = [f"Permissions · {title} · {safety.mode_for(ws, channel)}", f"Project · {ws.project_root}"]
    if name == "legacy":
        lines.append(f"Shell · {ws.shell_cwd}")
        if doctor or CodexBackend(ws).working_directory(channel) != ws.shell_cwd:
            lines.append(f"Codex directory · {CodexBackend(ws).working_directory(channel)}")
        lines.append("Older settings apply (mishmish safety). Choose /permissions assistant, developer or autonomous to make it simpler.")
    elif name == "assistant":
        lines.append("Project files read-only · Mishmish shell disabled")
    else:
        error = probe(ws)
        lines.append(f"Project write failed · {error}" if error else "Project writes verified · tests, builds and Git commits enabled")
        lines.append("Dependency installs " + ("allowed" if name == "autonomous" else "ask") +
                     " · pushes, deletes and other commands ask")
    from . import owner, policy

    if not brief:
        lines += ["Who may do what:", *(f"  {line}" for line in policy.summary(ws))]
    if owner.notice(ws):
        lines.append(owner.notice(ws))
    if doctor:
        from . import brains, gitsetup

        repo = gitsetup.git_root(ws.project_root)
        lines += [f"Assistant folder · {ws.root}", f"Git · {shutil.which('git') or 'missing'} · "
                  + (f"repository {repo}" if repo else "no Git repository")]
        if repo:
            metadata = repo / ".git"
            if metadata.is_dir():
                lines.append("Git metadata · " + ("writable" if os.access(metadata, os.W_OK) else "read-only"))
                if (metadata / "index.lock").exists():
                    lines.append("Git index locked · another Git operation may be running")
        for spec in brains.resolve_chain(ws):
            lines.append(f"{spec.project_entry} · {brains.describe_health(spec, brains.health(ws, spec))}")
        lines.append("Profile commands run on this computer. Network access depends on the host and provider.")
    return "\n".join(lines)


def command(ws, text, channel="terminal", busy=False):
    parts = text.split()
    if not parts or parts[0] not in ("/permissions", "/doctor"):
        return None
    if len(parts) > 1:
        if len(parts) != 2 or parts[0] != "/permissions" or parts[1] not in PROFILES:
            return "Usage: /permissions [assistant|developer|autonomous] or /doctor"
        if channel not in LOCAL or busy:
            return "Change permissions from an idle local chat."
        set_profile(ws, parts[1])
    result = report(ws, channel, parts[0] == "/doctor")
    if parts == ["/permissions"]:
        result += "\nSwitch with /permissions assistant | developer | autonomous"
    return result


def prepare(ws, channel, name, args):
    """Use absolute paths before both the approval check and the operation."""
    if name not in PROJECT_TOOLS or profile(ws, channel) == "legacy":
        return args
    if name == "bash" and not isinstance(args.get("command"), str):
        raise ValueError("Expected a shell command")
    key = "cwd" if name == "bash" else "path"
    if key not in args and name not in ("bash", "list_dir"):
        raise ValueError("Missing file path")
    path = Path(args.get(key) or ".").expanduser()
    return {**args, key: str(ws.project_root / path)}


def routine(command, level):
    # Only plain commands. Even ordinary builds can run arbitrary project code, hence explicit trust.
    if re.search(r"[;&|<>$`\r\n\\(){}]", command):
        return False
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    if not words or (os.name == "nt" and any(c in command for c in "%!^")):
        return False
    if words in (["pytest"], ["python", "-m", "pytest"], ["python3", "-m", "pytest"],
                 ["make", "test"], ["make", "build"], ["go", "test", "./..."],
                 ["cargo", "test"], ["cargo", "build"], ["git", "status"], ["git", "diff"],
                 ["git", "diff", "--cached"], ["git", "diff", "--stat"]):
        return True
    if words[0] in ("npm", "pnpm", "yarn", "bun"):
        if words[1:] in (["test"], ["run", "test"], ["run", "build"], ["run", "lint"], ["run", "typecheck"]):
            return True
        if level == "autonomous" and words[1:] in (["ci"], ["install"]):
            return True
    if level == "autonomous" and words in (["pip", "install", "-r", "requirements.txt"], ["uv", "sync"]):
        return True
    if words[:2] == ["git", "add"]:
        paths = words[3:] if words[2:3] == ["--"] else words[2:]
        return bool(paths) and all(re.fullmatch(r"[\w.][\w./-]*", p) and ".." not in Path(p).parts for p in paths)
    return len(words) == 4 and words[:3] == ["git", "commit", "-m"]


def review(ws, channel, tool, args):
    """Return allow, deny or ask for project tools, independent of old saved allow rules."""
    level = profile(ws, channel)
    if level == "legacy" or tool not in PROJECT_TOOLS:
        return None
    shell = tool == "bash"
    path = (ws.project_root / Path(args.get("cwd" if shell else "path") or ".").expanduser()).resolve()
    if level == "assistant" and tool not in ("read_file", "list_dir"):
        return "deny"
    if not path.is_relative_to(ws.project_root):
        return "ask"
    if tool in ("read_file", "list_dir"):
        return "allow"
    if shell:
        return "allow" if path == ws.project_root and routine(str(args.get("command", "")), level) else "ask"
    if path.is_relative_to(ws.root) and path.name.casefold() in ("config.json", "config.local.json", "credentials.json"):
        return "deny"
    git_metadata = any(p.casefold() == ".git" for p in path.relative_to(ws.project_root).parts)
    if tool == "delete_file" or git_metadata or (path.is_file() and os.stat(path).st_nlink > 1):
        return "ask"
    return "allow"
