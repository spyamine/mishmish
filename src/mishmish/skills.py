"""Skills: reusable know-how a mishmish can pick up, write itself, and share.

A skill is a folder with a `SKILL.md` file (plus any scripts or templates it needs):

    .mishmish/skills/deploy-preview/
    ├── SKILL.md          ← frontmatter (name, description) + step-by-step instructions
    └── deploy.sh         ← optional helpers the instructions refer to

Only the name and description of each skill go into the prompt. The mishmish opens the full instructions
(`use_skill`) when a task matches, so a mishmish can know many skills without a bloated prompt.

Skills are looked up in three places, the first one winning on a name clash:
1. `.mishmish/skills/`   this mishmish's skills (they travel with the project, like the rest of the mishmish)
2. the hive's `skills/` folder, shared by every mishmish on this computer (see experience.py)
3. `builtin_skills/`     skills that come with mishmish, so every mishmish in every project has them (voice messages…)
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .workspace import Workspace

SKILL_FILE = "SKILL.md"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
MAX_INDEX = 60  # skills listed in the prompt; more than that are still reachable through use_skill

TEMPLATE = """---
name: {name}
description: {description}
---

# {title}

## When to use
{description}

## Steps
1. …

## Check
How to tell it worked.
"""


class SkillError(ValueError):
    pass


@dataclass
class Skill:
    name: str
    description: str
    path: Path  # the skill's folder
    source: str  # "own", "hive" or "built-in"

    @property
    def file(self) -> Path:
        return self.path / SKILL_FILE

    def read(self) -> str:
        return self.file.read_text(encoding="utf-8", errors="replace")

    def files(self) -> list[str]:
        return sorted(p.relative_to(self.path).as_posix() for p in self.path.rglob("*")
                      if p.is_file() and p.name != SKILL_FILE and not p.name.startswith(".") and "__pycache__" not in p.parts)


# ----------------------------------------------------------------------------- frontmatter
def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Tiny `key: value` frontmatter reader (no YAML dependency). Returns (fields, body)."""
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?", text, re.S)
    if not m:
        return {}, text
    fields: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith((" ", "\t", "#")):
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip().strip('"').strip("'")
    return fields, text[m.end():]


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:64]
    if not slug or not NAME_RE.match(slug):
        raise SkillError(f"'{name}' can't be a skill name: use letters, numbers and dashes.")
    return slug


# ----------------------------------------------------------------------------- discovery
def own_dir(ws: Workspace) -> Path:
    return ws.root / "skills"


def hive_dir(ws: Workspace) -> Path:
    from .experience import hive_root

    return hive_root(ws) / "skills"


def builtin_dir() -> Path:
    return Path(__file__).with_name("builtin_skills")


def _load_dir(folder: Path, source: str, only: str = "*") -> list[Skill]:
    found = []
    if not folder.is_dir():
        return found
    for skill_file in sorted(folder.glob(f"{only}/{SKILL_FILE}")):
        try:
            fields, body = parse_frontmatter(skill_file.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        name = fields.get("name") or skill_file.parent.name
        desc = fields.get("description") or next((l.strip("# ").strip() for l in body.splitlines() if l.strip()), "")
        found.append(Skill(name, desc[:300], skill_file.parent, source))
    return found


def all_skills(ws: Workspace) -> list[Skill]:
    """This mishmish's skills first, then hive skills it doesn't already have, then the ones that come with mishmish."""
    found = _load_dir(own_dir(ws), "own")
    for extra in (_load_dir(hive_dir(ws), "hive"), _load_dir(builtin_dir(), "built-in")):
        names = {s.name for s in found}
        found += [s for s in extra if s.name not in names]
    return found


def known_to_you(ws: Workspace) -> list[Skill]:
    """Every skill you have: also the ones only you may use, and the ones you turned off. Not a proposal you haven't read yet."""
    from . import context

    found = usable(ws, context.at_this_computer(ws), with_off=True)
    names = {s.name for s in found}
    return found + [s for s in all_skills(ws) if s.name not in names]


def get(ws: Workspace, name: str) -> Skill:
    for skill in known_to_you(ws):
        if skill.name == name or skill.path.name == name:
            return skill
    known = ", ".join(s.name for s in known_to_you(ws)) or "none yet"
    raise SkillError(f"No skill named '{name}'. Known skills: {known}.")


def everything(ws: Workspace) -> list[Skill]:
    """Also what waits for your review, and the same name more than once: in the order in which one of them is used."""
    from .knowledge import PROPOSED_SKILLS

    return [*_load_dir(ws.root / PROPOSED_SKILLS, "own"), *_load_dir(own_dir(ws), "own"), *_load_dir(hive_dir(ws), "hive"),
            *_load_dir(builtin_dir(), "built-in")]


def usable(ws: Workspace, who=None, with_off: bool = False) -> list[Skill]:
    """What `who` (context.Audience; None: whoever reads the turn on this thread) may open. What others may not read is gone before
    names are compared, so it can't hide one they may use. A proposal counts once you trusted it, and only for you."""
    from . import context, knowledge
    from .skill_growth import turned_off

    who, book, found = who or context.here(ws), knowledge.Ledger(ws), {}
    off = set() if with_off else turned_off(ws)
    for skill in everything(ws) if who else ():
        if skill.path.name in off:
            continue
        item = knowledge.judged_skill(ws, skill, book)
        if context.may_read(ws, who, item) and item.trust != knowledge.UNREVIEWED:
            found.setdefault(skill.name, skill)
    return list(found.values())


def prompt_block(ws: Workspace, ids: set[str]) -> str | None:
    """Names and descriptions of the skills that context.py chose, by their ids there."""
    from .knowledge import skill_id

    chosen: dict[str, Skill] = {}
    for skill in everything(ws):
        if skill_id(ws, skill) in ids:
            chosen.setdefault(skill.name, skill)
    if not chosen:
        return None
    skills = list(chosen.values())
    lines = [f"- {s.name}{' (hive)' if s.source == 'hive' else ''}: {s.description}" for s in skills[:MAX_INDEX]]
    # Built-in skills are last, so a project with many skills of its own may push them past MAX_INDEX: still reachable by name.
    if len(skills) > MAX_INDEX:
        lines.append(f"- … and {len(skills) - MAX_INDEX} more (`mishmish skills` lists them all)")
    return ("<skills>\nSkills you know. When a task matches one, call use_skill with its name first and follow it.\n"
            + "\n".join(lines) + "\n</skills>")


# ----------------------------------------------------------------------------- changes
def _write(ws: Workspace, root: Path, name: str, description: str, body: str | None) -> Skill:
    slug = slugify(name)
    folder = root / slug
    if any((place / slug / SKILL_FILE).exists() for place in (root, own_dir(ws))):
        raise SkillError(f"A skill named '{slug}' already exists.")
    description = " ".join(description.split()) or "(describe when to use this skill)"
    if body:
        content = f"---\nname: {slug}\ndescription: {description}\n---\n\n{body.strip()}\n"
    else:
        content = TEMPLATE.format(name=slug, description=description, title=slug.replace("-", " ").capitalize())
    folder.mkdir(parents=True, exist_ok=True)
    (folder / SKILL_FILE).write_text(content, encoding="utf-8")
    return Skill(slug, description, folder, "own")


def create(ws: Workspace, name: str, description: str, body: str | None = None, *, readers: bool = True) -> Skill:
    """A skill you wrote or said yes to. `readers`: others may read it too. Without that, it doesn't travel either."""
    from . import knowledge, skill_growth

    knowledge.refuse_while_busy(ws)
    skill_growth.name_is_free(ws, slugify(name))
    if not readers:
        skill = propose(ws, name, description, body)
    else:
        skill = _write(ws, own_dir(ws), name, description, body)
        knowledge.owner_wrote(ws, f"skills/{skill.name}")
    knowledge.approve(ws, knowledge.skill_item(ws, skill), readers=readers)
    return skill


def propose(ws: Workspace, name: str, description: str, body: str | None = None) -> Skill:
    """A skill a brain wrote. It waits for you, out of git, and isn't used before."""
    from . import knowledge, privacy

    root = ws.root / knowledge.PROPOSED_SKILLS
    privacy.keep_here(ws, root / slugify(name) / SKILL_FILE)
    return _write(ws, root, name, description, body)


def remove(ws: Workspace, name: str) -> Path:
    from . import knowledge, skill_growth

    knowledge.settle(ws)  # later, it would bring the skill back
    skill = get(ws, name)
    if skill.source == "built-in":
        raise SkillError(f"'{name}' comes with mishmish, so it can't be removed. A skill of your own with the same name replaces it.")
    if skill.source != "own":
        raise SkillError(f"'{name}' lives in the hive, not in this mishmish. Remove it there: {skill.path}")
    shutil.rmtree(skill.path)
    skill_growth.name_is_free(ws, skill.path.name)
    return skill.path


def _skill_folders(root: Path) -> list[Path]:
    if (root / SKILL_FILE).is_file():
        return [root]
    return sorted({p.parent for p in root.rglob(SKILL_FILE) if ".git" not in p.parts})


def _copy_skill(src: Path, dest_root: Path, overwrite: bool) -> str:
    fields, _ = parse_frontmatter((src / SKILL_FILE).read_text(encoding="utf-8", errors="replace"))
    name = slugify(fields.get("name") or src.name)
    dest = dest_root / name
    if dest.exists():
        if not overwrite:
            raise SkillError(f"'{name}' is already installed (use --force to replace it).")
        shutil.rmtree(dest)
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
    return name


def install(ws: Workspace, source: str, overwrite: bool = False) -> list[str]:
    """Install skills from a folder, another mishmish, a git URL, or the hive (by name). You can use them at once. Others can
    read them when you say so (see knowledge.py)."""
    from . import knowledge, skill_growth

    knowledge.refuse_while_busy(ws)
    for name in skill_growth._said(ws)["off"]:
        skill_growth.name_is_free(ws, name)
    if overwrite:  # which ones it replaces is known only once it has been fetched
        for skill in _load_dir(own_dir(ws), "own"):
            skill_growth.keep(ws, skill, "before an install that may replace it")
    names = _install(ws, source, overwrite)
    knowledge.owner_wrote(ws, *(f"skills/{name}" for name in names))
    for name in names:
        knowledge.note_origin(ws, f"skill:{name}", "import", "installed", "owner")
    return names


def _install(ws: Workspace, source: str, overwrite: bool) -> list[str]:
    dest_root = own_dir(ws)
    dest_root.mkdir(parents=True, exist_ok=True)

    if re.match(r"^(https?://|git@|ssh://)", source) or source.endswith(".git"):
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(["git", "clone", "--depth", "1", source, tmp], capture_output=True, text=True)
            if proc.returncode != 0:
                raise SkillError(f"git clone failed: {proc.stderr.strip()[-300:]}")
            return _install_from(Path(tmp), dest_root, overwrite)

    path = Path(source).expanduser()
    if path.exists():
        from . import registry, sharing

        if sharing.closed(sharing.owner_of(path), registry.identity(ws)):
            raise SkillError("You closed the way from that project to this one (mishmish share open, in that project).")
        if (path / "skills").is_dir() and not (path / SKILL_FILE).exists():
            path = path / "skills"  # another mishmish's workspace
        return _install_from(path, dest_root, overwrite)

    for known in (hive_dir(ws) / source, builtin_dir() / source):
        if NAME_RE.match(source) and (known / SKILL_FILE).is_file():
            return [_copy_skill(known, dest_root, overwrite)]
    raise SkillError(f"Couldn't find '{source}': not a folder, git URL, hive skill or built-in skill.")


def _install_from(root: Path, dest_root: Path, overwrite: bool) -> list[str]:
    folders = _skill_folders(root)
    if not folders:
        raise SkillError(f"No {SKILL_FILE} found in {root}.")
    return [_copy_skill(folder, dest_root, overwrite) for folder in folders]


def share(ws: Workspace, name: str, overwrite: bool = True, *, receipt: bool = True) -> Path:
    """Publish one of this mishmish's skills to the hive so other mishmishes can use it."""
    from . import knowledge, registry, sharing

    if sharing.closed(registry.identity(ws), sharing.HIVE):
        raise SkillError("You closed the way from this project to the hive (mishmish share open --to hive).")

    knowledge.settle(ws)  # what leaves the project is what you approved, not what an unfinished turn left
    skill = get(ws, name)
    from .skill_growth import turned_off

    if skill.path.name in turned_off(ws):
        raise SkillError(f"You turned '{name}' off. Turn it on before sharing it.")
    if skill.source != "own":
        raise SkillError(f"'{name}' is already in the hive." if skill.source == "hive" else f"'{name}' already comes with every mishmish.")
    from .experience import scrub

    if not knowledge.skill_readable(ws, skill):
        raise SkillError(f"You haven't let others read '{name}' as it is now. Look at it first: mishmish knowledge promote {knowledge.skill_id(ws, skill)}")
    if scrub(skill.read()) != skill.read():
        raise SkillError(f"'{name}' looks like it contains a secret (key or token). Remove it before sharing.")
    dest_root = hive_dir(ws)
    dest_root.mkdir(parents=True, exist_ok=True)
    path = dest_root / _copy_skill(skill.path, dest_root, overwrite)
    if receipt:
        sharing.record(registry.identity(ws), sharing.HIVE, "skill", f"skill:{skill.path.name}", knowledge.skill_item(ws, skill).version)
    return path


# ----------------------------------------------------------------------------- tools
def _use_skill(ws: Workspace, args: dict) -> str:
    name, known = str(args["name"]), usable(ws)
    skill = next((s for s in known if name in (s.name, s.path.name)), None)
    if skill is None:
        raise SkillError(f"No skill named '{name}'. Known skills: {', '.join(s.name for s in known) or 'none yet'}.")
    extra = skill.files()
    footer = f"\n\n[skill folder: {skill.path}]"
    if extra:
        footer += "\n[files in this skill: " + ", ".join(extra[:30]) + "]"
    return skill.read().strip() + footer


def _create_skill(ws: Workspace, args: dict) -> str:
    from . import knowledge

    skill = propose(ws, str(args["name"]), str(args.get("description") or ""), args.get("instructions"))
    knowledge.note_origin(ws, knowledge.skill_id(ws, skill), "mishmish")
    return (f"Proposed the skill '{skill.name}' in {skill.file}. Add helper scripts to {skill.path}/ if it needs any. It isn't used before "
            "your human reviews it (/knowledge review, or the Knowledge page).")


def tools():
    from .tools import Tool, _schema

    return [
        Tool(
            "use_skill",
            "Open one of your skills (listed in <skills>) and get its full instructions and folder path. "
            "Call it before starting a task that matches a skill.",
            _schema({"name": {"type": "string"}}, ["name"]),
            _use_skill,
        ),
        Tool(
            "create_skill",
            "Propose a reusable procedure as a new skill, so you (and other mishmishes, once shared) can do it again reliably. "
            "Your human reviews it before it is used. Use for multi-step procedures that will recur, not one-off facts "
            "(those go in MEMORY.md) or lessons (record_lesson). `instructions` is Markdown: when to use, steps, "
            "how to check it worked. Never include secrets.",
            _schema(
                {
                    "name": {"type": "string", "description": "short kebab-case name, e.g. deploy-preview"},
                    "description": {"type": "string", "description": "one line: what it does and when to use it"},
                    "instructions": {"type": "string"},
                },
                ["name", "description", "instructions"],
            ),
            _create_skill,
        ),
    ]
