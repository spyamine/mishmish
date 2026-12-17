"""Looking around a project, for PROJECT.md (purpose, structure, commands, conventions) and DECISIONS.md (dated choices).

No brain takes part, so nothing can be made up: every line is copied from a file in the project, and names it. It only reads.
You see the exact change first, and nothing is written before you accept that change. Accepting means you checked it. Others
read it when you say so, in a step of its own (knowledge.promote).

It stays out of what git ignores, keys and logins, links, caches, your home folder and `discovery.exclude`. Looking again
changes only what changed: a line you wrote or edited stays, and one you removed doesn't come back.
"""

from __future__ import annotations

import datetime as dt
import difflib
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import gitsetup, knowledge
from .experience import has_secret
from .knowledge import DISCOVERY, KnowledgeError, normal
from .learning import AGENT_FILES, SKIP_DIRS
from .workspace import Workspace

FILES = ("PROJECT.md", "DECISIONS.md")
MAX_FILES, MAX_BYTES, MAX_LINES, LINE_CHARS = 5000, 400_000, 25, 300
TEXT = (".md", ".mdx", ".txt", ".rst", "")


@dataclass(frozen=True)
class Found:
    file: str  # PROJECT.md or DECISIONS.md
    section: str
    text: str  # one list item, with the file it comes from


# ----------------------------------------------------------------------------- what it may read
def _excluded(ws: Workspace) -> list[str]:
    section = ws.config.get("discovery")
    value = section.get("exclude") if isinstance(section, dict) else None
    return [str(v).strip().strip("/") for v in value if str(v).strip().strip("/")] if isinstance(value, list) else []


def files(ws: Workspace) -> list[str]:
    """Paths in the project that may be read, shortest first."""
    from .legume import SECRET_FOLDERS, SECRET_NAMES

    root = ws.project_root.resolve()
    try:
        if root == Path.home().resolve() or root == Path(root.anchor):
            return []  # a mishmish set up in your home folder must not go through everything in it
    except (OSError, RuntimeError):
        return []
    names = _git_files(root)
    if names is None:
        names = []
        for folder, dirs, inside in os.walk(root):
            here = Path(folder)
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and (not d.startswith(".") or d == ".github") and not (here / d).is_symlink())
            names += [(here / name).relative_to(root).as_posix() for name in sorted(inside)]
            if len(names) > MAX_FILES * 2:
                break
    home, rules, found = ws.root.resolve(), _excluded(ws), []
    for name in names:
        path, parts = root / name, name.split("/")
        if any(part.casefold() in SECRET_FOLDERS or part in SKIP_DIRS for part in parts) or SECRET_NAMES.match(parts[-1]):
            continue
        if any(fnmatch.fnmatch("/".join(parts[:n]), rule) for rule in rules for n in range(1, len(parts) + 1)):
            continue
        if any(p.is_symlink() for p in (path, *path.parents) if p != root and p.is_relative_to(root)) or path.is_relative_to(home):
            continue
        if parts[0] in (".mishmish", ".minion") or parts[-1] == ".DS_Store" or not path.is_file():
            continue
        found.append(name)
    return sorted(found, key=lambda name: (name.count("/"), name))[:MAX_FILES]


def _git_files(root: Path) -> list[str] | None:
    """What git has or would take, or None where there is no git. Then nothing says what to leave out but our own rules."""
    if gitsetup.git_root(root) is None or not shutil.which("git"):
        return None
    try:
        proc = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    return [n for n in proc.stdout.decode("utf-8", "replace").split("\0") if n] if proc.returncode == 0 else []


def _read(ws: Workspace, name: str) -> str:
    path = ws.project_root.resolve() / name
    try:
        if path.stat().st_size > MAX_BYTES:
            return ""
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


# ----------------------------------------------------------------------------- what it looks for
def _one_line(text: str) -> str:
    text = re.sub(r"<[^>]+>|!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return " ".join(re.sub(r"[*_]{1,3}(\S(?:.*?\S)?)[*_]{1,3}", r"\1", text).split()).strip()


def _first_paragraph(text: str) -> str:
    """The first one that is a sentence, not a heading, badge, list or code."""
    if text.startswith("---\n"):
        text = text.split("\n---", 1)[-1].split("\n", 1)[-1]
    for block in knowledge.blocks(text):
        raw = block.text.strip()
        if raw[:1] in "`~|<>=-*+#" or re.match(r"\d+[.)]\s", raw):
            continue
        line = _one_line(raw)
        if len(line) >= 20 and " " in line and "shields.io" not in raw:
            return line
    return ""


def _toml(text: str, section: str) -> dict[str, str]:
    """`key = "value"` lines of one table. Enough for what is asked here, without a parser (Python 3.10 has none)."""
    match = re.search(rf"^\[{re.escape(section)}\]\s*\n(.*?)(?=^\[|\Z)", text, re.S | re.M)
    return dict(re.findall(r'^([\w.-]+)\s*=\s*"([^"\n]*)"', match.group(1), re.M)) if match else {}


def _json(text: str) -> dict:
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _purpose(ws: Workspace, names: list[str]) -> list[str]:
    found = []
    for name in (n for n in names if "/" not in n):
        text = ""
        if re.fullmatch(r"readme(\.(md|rst|txt|mdx))?", name, re.I):
            text = _first_paragraph(_read(ws, name))
        elif name == "package.json":
            text = _one_line(str(_json(_read(ws, name)).get("description") or ""))
        elif name == "pyproject.toml":
            text = _one_line(_toml(_read(ws, name), "project").get("description", ""))
        elif re.search(r"brief|overview|scope", name, re.I) and Path(name).suffix.lower() in TEXT:
            text = _first_paragraph(_read(ws, name))
        if text:
            found.append(f"{_short(text)} ({name})")
    return found


def _short(text: str) -> str:
    return text if len(text) <= LINE_CHARS else text[:LINE_CHARS].rsplit(" ", 1)[0] + "…"


def _structure(names: list[str]) -> list[str]:
    folders: dict[str, Counter] = {}
    for name in names:
        if "/" in name and not name.startswith("."):
            folders.setdefault(name.split("/")[0], Counter())[Path(name).suffix.lower() or "no ending"] += 1
    return [f"`{folder}/`: mostly {' and '.join(kind for kind, _ in sorted(kinds.items(), key=lambda k: (-k[1], k[0]))[:2])} files"
            for folder, kinds in sorted(folders.items())]


_SHELL = re.compile(r"^```(?:sh|bash|shell|zsh|console)\s*\n(.*?)^```", re.S | re.M)


def _commands(ws: Workspace, names: list[str]) -> list[str]:
    found, top = [], set(n for n in names if "/" not in n)
    if "package.json" in top:
        runner = "pnpm" if "pnpm-lock.yaml" in top else "yarn" if "yarn.lock" in top else "bun run" if {"bun.lockb", "bun.lock"} & top else "npm run"
        scripts = _json(_read(ws, "package.json")).get("scripts")
        for key, value in (scripts if isinstance(scripts, dict) else {}).items():
            if isinstance(value, str) and re.fullmatch(r"[\w:.-]+", str(key)) and "`" not in value:
                found.append(f"`{runner} {key}` runs `{' '.join(value.split())}` (package.json)")
    if "pyproject.toml" in top:
        text = _read(ws, "pyproject.toml")
        found += [f"`{key}` starts `{value}` once it is installed (pyproject.toml)" for key, value in _toml(text, "project.scripts").items()]
    for name in ("Makefile", "makefile", "GNUmakefile"):
        if name in top:
            targets = re.findall(r"^([A-Za-z][\w-]*)\s*:(?!=)", _read(ws, name), re.M)
            found += [f"`make {target}` ({name})" for target in dict.fromkeys(targets)]
    for name in names:
        if re.fullmatch(r"(readme|contributing|developing|development)\.md", name, re.I):
            for block in _SHELL.findall(_read(ws, name)):
                lines = [line.strip() for line in block.splitlines()]
                prompts = [line[2:].strip() for line in lines if line.startswith("$ ")]
                for line in prompts or lines:
                    if line and not line.startswith("#") and not line.endswith("\\") and "`" not in line and not re.search(r"<\w[^>]*>|<<", line):
                        line = re.sub(r"\s+#.*$", "", line)
                        found.append(f"`{line}` ({name})")
        elif re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", name):
            for line in re.findall(r"^\s*(?:-\s+)?run:\s+([^|>\s].*)$", _read(ws, name), re.M):
                if "${{" not in line and "`" not in line:
                    found.append(f"`{line.strip()}` (run by {name})")
    unique: dict[str, str] = {}
    for line in found:
        unique.setdefault(line.split("`")[1], line)
    return list(unique.values())


CONFIGS = (  # (file, what must be in it, what that says)
    (".editorconfig", "", "Editors follow .editorconfig for spaces and line endings"),
    ("pyproject.toml", "[tool.ruff", "Python code is checked with Ruff"), ("ruff.toml", "", "Python code is checked with Ruff"),
    ("pyproject.toml", "[tool.black", "Python code is formatted with Black"), ("pyproject.toml", "[tool.mypy", "Types are checked with mypy"),
    ("pyproject.toml", "[tool.pytest", "Tests are written for pytest"), ("pytest.ini", "", "Tests are written for pytest"),
    ("tsconfig.json", '"strict": true', "TypeScript is in strict mode"), (".pre-commit-config.yaml", "", "Checks run before each commit (pre-commit)"),
    ("eslint.config.js", "", "JavaScript is checked with ESLint"), (".eslintrc.json", "", "JavaScript is checked with ESLint"),
    (".prettierrc", "", "Code is formatted with Prettier"), (".prettierrc.json", "", "Code is formatted with Prettier"),
    (".swiftlint.yml", "", "Swift code is checked with SwiftLint"), ("rustfmt.toml", "", "Rust code is formatted with rustfmt"),
)


def _conventions(ws: Workspace, names: list[str]) -> list[str]:
    have = set(names)
    found = [f"{says} ({name})" for name, needs, says in CONFIGS if name in have and (not needs or needs in _read(ws, name))]
    found += [f"Rules for coding agents are written in {name}" for name in AGENT_FILES if name in have]
    return found + [f"How to contribute is written in {name}" for name in names if re.fullmatch(r"contributing(\.\w+)?", name, re.I)]


_DATE = re.compile(r"(?<!\d)(\d{4}-\d\d-\d\d)(?!\d)")
_NOT_DECIDED = re.compile(r"proposed|draft|rejected|superseded|deprecated|withdrawn|pending", re.I)
_STATUS = re.compile(r"^(?:#+\s*status\s*\n+\s*|[-*\s]*\**status\**\s*:\**\s*)(.+)$", re.I | re.M)


def _date(text: str) -> str:
    for match in _DATE.finditer(text):
        try:
            return dt.date.fromisoformat(match.group(1)).isoformat()
        except ValueError:
            continue
    return ""


def _decisions(ws: Workspace, names: list[str]) -> list[str]:
    """Only what a file itself calls a decision and dates. An undated or open one is left out."""
    found = []
    for name in names:
        if Path(name).suffix.lower() not in TEXT[:-1]:
            continue
        record = bool(re.search(r"(^|/)(adrs?|decisions?)/|(^|/)[^/]*decision[^/]*$", name, re.I))
        text = _read(ws, name)
        if not text or not record and not re.search(r"\b(decision|decided)\b", text, re.I):
            continue
        when = _date("\n".join(re.findall(r"^[-*\s]*\**date\**\s*:.*$", text, re.I | re.M))) or _date(Path(name).name)
        status = _STATUS.search(text)
        section = re.search(r"^#+\s*decision(?: outcome)?\s*\n+(.+?)(?=\n\s*\n|\n#|\Z)", text, re.S | re.I | re.M)
        title = re.search(r"^#\s+(.+)$", text, re.M)
        if record and section and when and not (status and _NOT_DECIDED.search(status.group(1))):
            head = re.sub(r"^(adr[- ]?)?\d+\s*[.:\u2013-]\s*", "", _one_line(title.group(1)), flags=re.I) if title else ""
            found.append((when, f"{head}: {_one_line(section.group(1))}" if head else _one_line(section.group(1)), name))
            continue
        for block in knowledge.blocks(text):
            line = _one_line(re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", block.text))
            dated = re.match(r"(\d{4}-\d\d-\d\d)\s*[:\u2013\u2014-]\s*(.+)", line)
            said = re.match(r"(?:decision|decided)\s*:\s*(.+)", line, re.I)
            if said and _date(line) and not when:
                found.append((_date(line), said.group(1), name))
            elif said and when:
                found.append((when, said.group(1), name))
            elif record and dated and _date(dated.group(1)) and not _NOT_DECIDED.match(dated.group(2)):
                found.append((_date(dated.group(1)), dated.group(2), name))
    return [f"{when}: {_short(what)} ({name})" for when, what, name in sorted(dict.fromkeys(found))]


def survey(ws: Workspace) -> list[Found]:
    """Everything it found. Changes nothing."""
    names = files(ws)
    sections = (("PROJECT.md", "Purpose", _purpose(ws, names)), ("PROJECT.md", "Structure", _structure(names)),
                ("PROJECT.md", "Commands", _commands(ws, names)), ("PROJECT.md", "Conventions", _conventions(ws, names)),
                ("DECISIONS.md", "", _decisions(ws, names)))
    limit = {"DECISIONS.md": 100}
    return [Found(file, section, f"- {line}") for file, section, lines in sections
            for line in [l for l in lines if not _sensitive(l)][:limit.get(file, MAX_LINES)]]


def _sensitive(line: str) -> bool:
    return has_secret(line) or bool(re.search(r"(?i)(passw(or)?d|secret|token|api[_-]?key)\w*\s*[=:]\s*\S|://[^/\s:@]+:[^/\s@]+@", line))


# ----------------------------------------------------------------------------- the change, for you to look at
def state(ws: Workspace) -> dict:
    return knowledge._read(ws, DISCOVERY)


def _save(ws: Workspace, **changes) -> None:
    knowledge._write(ws, DISCOVERY, {**state(ws), **changes})


def offered(ws: Workspace) -> bool:
    """Right after birth, until you take it or skip it."""
    section = ws.config.get("discovery")
    due = isinstance(section, dict) and section.get("offer") == "due" and not state(ws).get("offer")
    return due and not ws.is_bootstrapping and not any((ws.root / name).is_file() for name in FILES)


def _merge(text: str, found: list[Found], accepted: list[list[str]], suppressed: list[list[str]], forgotten) -> tuple[str, list, list]:
    before = {tuple(row) for row in accepted}
    blocked = {tuple(row) for row in suppressed}
    there = {(b.section, b.text) for b in knowledge.blocks(text)}
    blocked.update(before - there)
    seen = {(item.section, item.text) for item in found}
    for block in reversed(knowledge.blocks(text)):
        if (block.section, block.text) in before - seen:
            text = knowledge._cut(text, block)
    active = before & there & seen
    for item in found:
        row = (item.section, item.text)
        if row not in there and row not in blocked and not forgotten(item.text):
            text = knowledge._insert(text, item.section, item.text)
            there.add(row)
            active.add(row)
    return text, sorted(active), sorted(blocked)


def propose(ws: Workspace) -> dict:
    """The new text of each file, the difference, and a code that stands for exactly this change."""
    knowledge.settle(ws)  # first, so this is about the files as they will be
    found, saved, out = survey(ws), state(ws), []
    accepted, suppressed = (saved.get(key) or {} for key in ("accepted", "suppressed"))
    forgotten = {knowledge.normal(str(entry.get("text", ""))) for entry in
                 knowledge._read(ws, knowledge.FORGOTTEN).get("items", []) if isinstance(entry, dict)}
    for name in FILES:
        mine, old = [f for f in found if f.file == name], knowledge._text(ws.root / name)
        if not mine and not old:
            continue
        head = (Path(__file__).parent / "templates" / name).read_text(encoding="utf-8")
        new, active, blocked = _merge(old or head, mine, accepted.get(name, []) if (ws.root / name).exists() else [],
                                      suppressed.get(name, []), lambda line: knowledge.normal(line[:600]) in forgotten)
        if new == (old or head):
            continue
        diff = "\n".join(difflib.unified_diff(old.splitlines(), new.splitlines(), f"{name} now" if old else "nothing yet", f"{name} after", lineterm="", n=1))
        out.append({"name": name, "old": old, "new": new, "diff": diff, "active": active, "blocked": blocked})
    code = hashlib.sha256(json.dumps(out).encode("utf-8")).hexdigest()[:10] if out else ""
    return {"files": out, "code": code, "offer": state(ws).get("offer") or "", "found": [[f.file, f.section, f.text] for f in found]}


def accept(ws: Workspace, code: str) -> str:
    """Write exactly the change you looked at."""
    with knowledge._lock:
        return _accept(ws, code)


def _accept(ws: Workspace, code: str) -> str:
    knowledge.refuse_while_busy(ws)
    draft = propose(ws)
    if not draft["files"]:
        raise KnowledgeError("There is nothing new to write.")
    if code != draft["code"]:
        raise KnowledgeError("The project or these files changed since you looked, so nothing was written. Look again: /knowledge discover")
    names = [f["name"] for f in draft["files"]]
    with knowledge._Change(ws, f"wrote {' and '.join(names)}"):
        saved = state(ws)
        accepted, suppressed = (dict(saved.get(key) or {}) for key in ("accepted", "suppressed"))
        for file in draft["files"]:
            name = file["name"]
            before = {(b.section, b.text) for b in knowledge.blocks(file["old"])}
            active = set(file["active"])
            removed = set(map(tuple, accepted.get(name, []))) - active
            knowledge._withdraw(ws, *(i.id for i in knowledge.load(ws, name) if (i.section, i.text) in removed))
            (ws.root / name).write_text(file["new"], encoding="utf-8")
            accepted[name], suppressed[name] = file["active"], file["blocked"]
            checked = [i for i in knowledge.load(ws, name) if i.travels and (i.section, i.text) in active - before]
            knowledge.approve(ws, *checked, readers=False)
            for item in checked:
                if item.author == "unknown":
                    knowledge.note_origin(ws, item.id, "mishmish", "looking around the project, and you accepted it")
        _save(ws, offer="done", accepted=accepted, suppressed=suppressed)
    return (f"Wrote {' and '.join(names)}. Your own conversations use {'it' if len(names) == 1 else 'them'} from now on. "
            f"To let groups read {'it' if len(names) == 1 else 'them'} too: /knowledge promote {' '.join(names)}")


def skip(ws: Workspace) -> str:
    knowledge.refuse_while_busy(ws)
    _save(ws, offer="skipped")
    return "Skipped. Nothing was written. Whenever you like: /knowledge discover"


OFFER = ("I can look around this project and propose notes on what it is, how it's built and what was decided. It only reads, and you "
         "see everything before it's written: /knowledge discover (or /knowledge discover skip)")


def command(ws: Workspace, rest: str) -> str:
    from .safety import printable

    words = rest.split()
    if words[:1] == ["skip"]:
        return skip(ws)
    if words[:1] == ["accept"]:
        return accept(ws, words[1] if len(words) > 1 else "")
    draft = propose(ws)
    if not draft["files"]:
        return "I looked around: nothing new to write." if state(ws).get("accepted") else "I looked around, and found nothing I could write down with a file to back it."
    shown = "\n\n".join(printable(f["diff"]) for f in draft["files"])
    return (f"{shown}\n\nNothing is written yet. These files go with the project, in git too when it takes this mishmish's folder. Groups don't "
            f"get them before you say so.\nWrite exactly this: /knowledge discover accept {draft['code']}\nLeave it: /knowledge discover skip")
