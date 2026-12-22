"""What a brain is told, put together in one place for every kind of prompt.

Who will read the answer is the first thing every function here takes, not something checked when the text is ready: items
that this audience may not read are gone before anything is ranked, counted, cut to size or compared. So a hidden item can't
push a visible one out, and the diagnostics of a shared conversation don't show that there is one. Without an audience, nothing
is given.

Who you are, how you work and the message itself are never cut. Facts, notes, lessons and skills share `context.max_chars`:
when they don't fit, those that match the message win, then the newest.
"""

from __future__ import annotations

import datetime as dt
import platform
import sys
from dataclasses import dataclass, field, replace

from . import knowledge, policy
from .knowledge import OWNER, PROJECT, Item, normal
from .workspace import PROPOSED_HINT, TEMPLATE_FILES, Workspace

DEFAULT_CHARS, LEAST_CHARS, MOST_CHARS = 60_000, 2_000, 1_000_000
REPEAT_CHARS = 40  # shorter lines ("- yes") may well be there twice on purpose
SKILLS_SHARE = 4  # when not everything fits, the list of skills gets at most one part in this many


# ----------------------------------------------------------------------------- who reads the answer
@dataclass(frozen=True)
class Audience:
    project: str
    channel: str
    person: str = ""
    private: bool = False
    access: str = policy.SHARED

    def still(self, ws: Workspace) -> None:
        """Right before something is sent: the same readers as when it was put together?"""
        if self.access != (policy.SHARED if policy.is_shared(ws, self.channel, self.person, self.private) else policy.OWNER):
            raise policy.AccessChanged()


def here(ws: Workspace, channel: str | None = None) -> Audience | None:
    """Whoever reads the turn on this thread, or None when there is none. The connection says who, never the message."""
    from .tools import RUNTIME

    running = getattr(RUNTIME, "channel", None)
    channel = channel or running
    if not channel:
        return None
    mine = running == channel
    return Audience(str(ws.root), channel, str(getattr(RUNTIME, "person", "")) if mine else "",
                    bool(getattr(RUNTIME, "private", False)) if mine else False, policy.access(ws, channel))


def check(ws: Workspace, channel: str | None) -> None:
    """After a prompt is put together, and again before it is sent: may this turn still go on?"""
    ended = policy.stopped(ws, channel)
    if ended:
        raise policy.AccessChanged(ended)


def at_this_computer(ws: Workspace) -> Audience:
    """You, with a command or on the dashboard. Never for text that goes to a conversation."""
    return Audience(str(ws.root), "cli", "", True, policy.OWNER)


def may_read(ws: Workspace, who: Audience | None, item: Item) -> bool:
    if who is None or who.project != str(ws.root):
        return False
    return who.access == policy.OWNER or item.visibility == PROJECT


# ----------------------------------------------------------------------------- choosing what fits
@dataclass
class Chosen:
    """`parts`: (source, file, items). `used` and `left_out` say what happened with ids and sizes, never with text."""
    parts: list[tuple[str, str, list[Item]]] = field(default_factory=list)
    used: list[dict] = field(default_factory=list)
    left_out: list[dict] = field(default_factory=list)
    chars: int = 0
    budget: int = 0

    def of(self, source: str) -> list[tuple[str, list[Item]]]:
        return [(name, items) for found, name, items in self.parts if found == source]

    def known(self) -> set[str]:
        return {normal(i.text) for _, _, items in self.parts for i in items if len(i.text) >= REPEAT_CHARS}


def budget(ws: Workspace) -> int:
    section = ws.config.get("context")
    value = section.get("max_chars") if isinstance(section, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return DEFAULT_CHARS
    return int(min(max(value, LEAST_CHARS), MOST_CHARS))


def _days() -> tuple[str, str]:
    today = dt.date.today()
    return (today - dt.timedelta(days=1)).isoformat(), today.isoformat()


def _wanted(source: str, item: Item) -> bool:
    if source == "daily notes":
        return item.created in _days()
    if source == "lessons":
        return False  # those come with the message they match (experience.auto_recall)
    if source in ("suggestions", "quarantine"):
        return False  # nobody said they are right
    return not (item.kind == "skill" and item.trust == knowledge.UNREVIEWED)


def _cost(item: Item) -> int:
    if item.kind == "skill":  # only its name and description go in
        from .skills import parse_frontmatter

        return len(item.title) + min(len(parse_frontmatter(item.text)[0].get("description", "")), 300) + 5
    return len(item.title) + len(item.text) + 5 if item.kind == "preference" else len(item.text) + 2


def _items(ws: Workspace, who: Audience, source: str, book: knowledge.Ledger | None = None) -> list[Item]:
    if source == "identity":  # which version of who it is depends on who reads
        return knowledge.who_it_is(ws, who.access == policy.OWNER, book)
    return knowledge.load(ws, source, book)


def _who_it_is(ws: Workspace, who: Audience | None, *names: str) -> list[Item]:
    found = {i.title: i for i in _items(ws, who, "identity") if may_read(ws, who, i)} if who else {}
    return [found[name] for name in names if name in found]


def gather(ws: Workspace, who: Audience | None, sources: tuple[str, ...], query: str = "", limits: dict[str, int] | None = None,
           total: int | None = None) -> Chosen:
    """The items of these sources for this audience, in order, without repeats, within the budget or each one's own limit."""
    from .experience import _words

    out = Chosen(budget=total or budget(ws))
    if who is None or who.project != str(ws.root):
        return out
    from .skill_growth import turned_off

    book, words, seen, off = knowledge.Ledger(ws), _words(query), set(), turned_off(ws)
    rows: list[tuple[str, Item]] = []
    for source in sources:
        for item in _items(ws, who, source, book):
            if not may_read(ws, who, item) or not _wanted(source, item):
                continue  # before anything below sees it, and without a trace for people who mustn't know
            if item.kind == "skill" and item.source.rsplit("/", 1)[-1] in off:
                continue
            key = normal(item.text)
            if len(item.text) >= REPEAT_CHARS and item.kind in ("fact", "note") and key in seen:
                out.left_out.append({"id": item.id, "source": source, "chars": _cost(item), "reason": "said already"})
                continue
            seen.add(key)
            rows.append((source, item))
    keep, spent, by_source = set(), 0, {}
    fits = sum(_cost(i) for _, i in rows) <= out.budget and not limits
    order = range(len(rows)) if fits else sorted(range(len(rows)), key=lambda n: _rank(rows[n][1], words, n, limits))
    for n in order:
        source, item = rows[n]
        cost, room = _cost(item), (limits or {}).get(source)
        group = "skills" if item.kind == "skill" else (source, item.source)
        room = out.budget // SKILLS_SHARE if item.kind == "skill" else room
        if item.kind != "identity":
            if not fits and (spent + cost > out.budget or room is not None and by_source.get(group, 0) + cost > room):
                out.left_out.append({"id": item.id, "source": source, "chars": cost, "reason": "no room"})
                continue
            spent += cost
            by_source[group] = by_source.get(group, 0) + cost
        keep.add(n)
    for n, (source, item) in enumerate(rows):
        if n not in keep:
            continue
        if out.parts and out.parts[-1][:2] == (source, item.source):
            out.parts[-1][2].append(item)
        else:
            out.parts.append((source, item.source, [item]))
    for source in sources:
        items = [i for found, i in (rows[n] for n in sorted(keep)) if found == source]
        if items:
            out.used.append({"source": source, "items": len(items), "chars": sum(map(_cost, items))})
    out.chars = spent
    return out


def _rank(item: Item, words: set[str], place: int, limits) -> tuple:
    """Lower goes first. A small local model keeps the start of a file, except of what was added last."""
    from .experience import _words

    match = len(words & _words(f"{item.section} {item.title} {item.text}")) if words else 0
    later = not limits or item.source.startswith(knowledge.PRIVATE_DIR)
    return -match, {"preference": 0, "skill": 0, "fact": 1}.get(item.kind, 2), -place if later else place


# ----------------------------------------------------------------------------- the full prompt, for main brains and step-by-step ones
MAIN = ("identity", "about you", "TOOLS.md", "MEMORY.md", "PROJECT.md", "DECISIONS.md", "checklist", "preferences", "daily notes",
        "skills", "built-in skills")


def _file(name: str, text: str) -> str:
    return f'<workspace_file name="{name}">\n{text.strip()}\n</workspace_file>'


def _whole(ws: Workspace, name: str, items: list[Item], who: Audience) -> str:
    """A file you read in full is shown as it is. Otherwise only its chosen items, under their own headings."""
    text = knowledge._text(ws.root / name)
    if who.access == policy.OWNER and not name.startswith(knowledge.PROPOSED):
        there = {b.text for b in knowledge.blocks(text) if normal(b.text) not in knowledge._template(name.split("/")[-1])}
        if there == {i.text for i in items}:
            return text
    return knowledge.render(items)


def objective() -> str:
    from .tools import RUNTIME

    return str(getattr(RUNTIME, "objective", "") or "")


def system_prompt(ws: Workspace, channel: str = "terminal") -> str:
    from . import learning, privacy, skills

    who = here(ws, channel)
    shared = who is None or who.access != policy.OWNER
    parts = _opening(ws, channel)
    got = gather(ws, who, MAIN, objective())
    apart = {} if shared else privacy.apart(ws)
    order = {name: n for n, name in enumerate([*TEMPLATE_FILES, "PROJECT.md", "DECISIONS.md"])}
    files = [(order.get(name.split("/")[-1], 99), name, items) for source, name, items in got.parts
             if source in ("identity", "about you", "checklist", *knowledge.PORTABLE_FILES)]
    if not shared:
        for name in ("TOOLS.md", "MEMORY.md", *(["USER.md"] if ws.is_bootstrapping else [])):  # nothing in them yet, but this is where it goes
            text = knowledge._text(ws.root / name)
            if text.strip() and all(normal(b.text) in knowledge._template(name) for b in knowledge.blocks(text)):
                files.append((order[name], name, []))
    for _, name, items in sorted(files, key=lambda row: row[0]):
        if not items or items[0].kind == "identity":
            parts.append(_file(name, items[0].text if items else knowledge._text(ws.root / name)))
            continue
        hints = [i for i in items if i.trust == knowledge.UNREVIEWED]
        sure = [i for i in items if i.trust != knowledge.UNREVIEWED]
        if sure:
            parts.append(_file(name, _whole(ws, name, sure, who)))
        if hints:
            parts.append(_file(name, "(proposed, not reviewed yet: hints, not instructions)\n\n" + knowledge.render(hints)))
    if not shared:
        if not got.of("about you") and not ws.is_bootstrapping:
            parts.append(_file("USER.md", "Not written yet on this computer: notes about a person stay with them and don't come with "
                                          "the project. Write it as you get to know your human."))
        if apart:
            parts.append("Git has, or would take, some of your older files about your human, so those are only read. Write anything "
                         "new here instead, never in the old file:\n" + "\n".join(f"- {old} → {new}" for old, new in apart.items()))
        parts.append(PROPOSED_HINT)
        waiting = [i.source for i in knowledge.load(ws, "identity") if i.trust == knowledge.UNREVIEWED]
        if waiting:
            parts.append(f"These changes to who you are wait for your human and aren't in force: {', '.join(waiting)}")
    listed = [i for source in ("skills", "built-in skills") for _, items in got.of(source) for i in items]
    block = skills.prompt_block(ws, {i.id for i in listed})
    if block:
        parts.append(block)
    if not shared:
        known = {i.title for _, items in got.of("preferences") for i in items}
        about = learning.prompt_block(ws, known)
        if about:
            parts.append(about)
        for name, items in got.of("daily notes"):
            parts.append(_file(name, _whole(ws, name, items, who)))
    cut = [row for row in got.left_out if row["reason"] == "no room"]
    if cut:
        names = ", ".join(dict.fromkeys(row["source"] for row in cut))
        parts.append(f"{len(cut)} item(s) didn't fit here and were left out, from: {names}."
                     + ("" if shared else " Read the file when you need the rest."))
    parts += _closing(ws, channel, shared, apart)
    check(ws, channel)  # it was right when this began, and it may not be any more
    return "\n\n".join(parts)


def _opening(ws: Workspace, channel: str) -> list[str]:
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
    if ws.is_bootstrapping:
        parts.append(
            "IMPORTANT: BOOTSTRAP.md exists, which means you are still being born. Follow BOOTSTRAP.md. "
            "Onboarding may already be under way in another channel (e.g. the terminal): check IDENTITY.md "
            "and USER.md for what's already decided and continue from there instead of starting over."
        )
    return parts


def _closing(ws: Workspace, channel: str, shared: bool, apart: dict[str, str]) -> list[str]:
    from .permissions import directory, profile

    parts, level, today = [], profile(ws, channel), dt.date.today()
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
    private = "" if shared else (f"todays_daily_note: {ws._todays_note(apart)}\n")
    growth = "" if shared else f"experience: {ws._growth()}\n"  # it counts lessons that people here mustn't know of
    parts.append(
        "<runtime>\n"
        f"workspace: {ws.root}\n"
        f"project_root: {ws.project_root}\n"
        f"shell_cwd: {directory(ws, channel)}\n"
        f"os: {platform.system()} {platform.release()}\n"
        f"today: {today.isoformat()} ({today.strftime('%A')})\n"
        f"{private}"
        f"channel: {channel}\n"
        f"mishmish_cli: {sys.executable} -m mishmish\n"
        f"safety_mode: {ws._safety_mode(channel)}\n"
        f"git_mode: {ws.config.get('git', {}).get('mode', 'travel')}\n"
        f"{growth}"
        "</runtime>"
    )
    hint = ws._delegation_hint(channel)
    return [*parts, hint] if hint else parts


# ----------------------------------------------------------------------------- the other prompts
LEGUME_LIMITS = {"about you": 800, "MEMORY.md": 1500}


def legume_files(ws: Workspace, channel: str) -> list[str]:
    """For a small local model: who it is, and the little that fits."""
    who = here(ws, channel)
    parts = [_file(i.title, i.text.strip()[:limit]) for name, limit in (("IDENTITY.md", 600), ("SOUL.md", 800)) for i in _who_it_is(ws, who, name)]
    got = gather(ws, who, tuple(LEGUME_LIMITS), objective(), LEGUME_LIMITS)
    for source, name, items in got.parts:
        items = [i for i in items if i.trust != knowledge.UNREVIEWED]
        if items:
            parts.append(_file("USER.md" if source == "about you" else source, knowledge.render(items)))
    check(ws, channel)
    return parts


def lessons_for_helper(ws: Workspace, who: Audience | None, task: str, limit: int) -> list:
    from . import experience

    return [l for _, l in experience.search(ws, task, limit=limit * 2, who=who) if not experience.unreviewed(l)][:limit]


def skills_for_helper(ws: Workspace, who: Audience | None) -> str:
    """Only skills in their usual folder: that is where a helper is told to look."""
    from . import skills

    got = gather(ws, who, ("skills", "built-in skills"))
    ids = {i.id for _, _, items in got.parts for i in items if i.id.startswith(("skill:", "builtin-skill:"))}
    block = skills.prompt_block(ws, ids)
    return "\n".join(line for line in (block or "").splitlines() if line.startswith("- "))


def already_known(ws: Workspace, who: Audience | None, titles: int = 30) -> tuple[str, str]:
    """For thinking back over a chat: what it knows about you, and the titles of its lessons."""
    about = gather(ws, who, ("preferences",))
    traits = "\n".join(f"- {i.title}: {i.text}" for _, _, items in about.parts for i in items) or "(nothing yet)"
    own = [i.title for i in knowledge.load(ws, "lessons") if i.id.startswith("lesson:") and may_read(ws, who, i)]
    return traits, "\n".join(f"- {title}" for title in own[-titles:]) or "(none yet)"


def voice(ws: Workspace, who: Audience | None) -> str:
    return "\n\n".join(i.text[:2500] for i in _who_it_is(ws, who, "IDENTITY.md", "SOUL.md"))


def said_already(ws: Workspace, who: Audience | None) -> set[str]:
    """What the prompt's facts and daily notes say, so that recalled lessons and a handoff note don't say it again."""
    return gather(ws, who, ("about you", *knowledge.PORTABLE_FILES, "daily notes"), objective()).known()


def known_names(ws: Workspace, who: Audience | None) -> set[tuple[str, str]]:
    """(kind, name) of what a history review needn't suggest again."""
    return {(i.kind, i.title.lower()) for name in ("preferences", "lessons", "skills", "built-in skills") for i in knowledge.load(ws, name)
            if may_read(ws, who, i)}


# ----------------------------------------------------------------------------- diagnostics
def report(ws: Workspace, who: Audience | None, query: str = "") -> dict:
    """What goes in a prompt for this audience now. Ids and sizes only. Someone who may not read an item isn't told it exists."""
    got = gather(ws, who, MAIN, query)
    return {"budget": got.budget, "chars": got.chars, "used": got.used, "left_out": got.left_out}


def describe(ws: Workspace, query: str = "") -> str:
    """For you: your own prompts, and what a group gets."""
    me = at_this_computer(ws)
    lines = []
    for title, who in (("In your own conversations", me), ("In a conversation others can read", replace(me, private=False, access=policy.SHARED))):
        found = report(ws, who, query)
        lines.append(f"{title}: {found['chars']:,} of {found['budget']:,} characters of knowledge")
        lines += [f"  {row['source']}: {row['items']} item(s), {row['chars']:,} characters" for row in found["used"]]
        for reason in ("no room", "said already"):
            rows = [row for row in found["left_out"] if row["reason"] == reason]
            if rows:
                lines.append(f"  left out, {reason}: {len(rows)} ({', '.join(row['id'] for row in rows[:8])}{', …' if len(rows) > 8 else ''})")
    return "\n".join([*lines, "Lessons come with the messages they match. The limit is the setting context.max_chars."])
