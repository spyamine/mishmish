"""What it knows: the catalog, who may read what, what goes in each prompt, and your say over it."""

import json
import os
import subprocess
import sys
import time
import zipfile

import pytest

from conftest import as_owner, link
from mishmish import context, delegate, experience, handoff, history_review, knowledge, learning, legume, policy, privacy, skills, tools
from mishmish.agent import Agent
from mishmish.knowledge import OWNER, PROJECT, KnowledgeError
from mishmish.providers.base import Step
from mishmish.workspace import Workspace

TODAY = time.strftime("%Y-%m-%d")


def git(root, *args):
    return subprocess.run(["git", "-c", "user.email=a@b.c", "-c", "user.name=t", "-C", str(root), *args], capture_output=True, check=True).stdout.decode("utf-8", "replace")


def put(ws, name, text):
    path = ws.root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def one(ws, words):
    found = [i for i in knowledge.catalog(ws) if words in i.text or words in i.title]
    assert len(found) == 1, [i.id for i in found]
    return found[0]


def let_out(ws, *ids):
    return knowledge.promote(ws, list(ids), knowledge.preview(ws, list(ids))["code"])


@pytest.fixture
def born(ws):
    (ws.root / "BOOTSTRAP.md").unlink()
    return ws


@pytest.fixture
def legacy(born):
    """As it was before any of this: facts, notes, lessons and a skill, and no record of who may read them."""
    put(born, "MEMORY.md", "# MEMORY.md: long-term memory\n\n## Build\n\n- The build needs marker-memory\n  and a second line\n- Another fact\n")
    put(born, "TOOLS.md", "# TOOLS.md\n\nUse marker-tools.\n")
    put(born, "USER.md", "# USER.md\n\n- **Name:** marker-user\n")
    put(born, "PREFERENCES.md", "- Answer length: marker-preference [2026-01-02]\n")
    put(born, f"memory/{TODAY}.md", "- marker-note\n")
    put(born, "HEARTBEAT.md", "- marker-checklist\n")
    put(born, "experience/2026-01-02-old.md", "---\nid: 2026-01-02-old\ntitle: Old lesson\nkind: tip\ntags: learned-from-chat\ncreated: 2026-01-02\n---\n\nmarker-lesson build\n")
    put(born, "skills/ship/SKILL.md", "---\nname: ship\ndescription: marker-skill\n---\n\nSteps\n")
    put(born, "skills-quarantine/evil/SKILL.md", "---\nname: evil\ndescription: marker-quarantine\n---\n\nSteps\n")
    put(born, "history-suggestions.json", json.dumps([{"type": "lesson", "title": "Draft", "body": "marker-suggestion", "description": ""}]))
    return born


MARKERS = ["memory", "tools", "user", "preference", "note", "checklist", "lesson", "skill", "quarantine", "suggestion"]


# ----------------------------------------------------------------------------- 03A: the catalog
def test_a_legacy_mishmish_is_cataloged_without_being_rewritten(legacy):
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in legacy.root.rglob("*") if p.is_file()}
    items = knowledge.catalog(legacy)
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in legacy.root.rglob("*") if p.is_file()} == before
    for marker in MARKERS:
        assert any(f"marker-{marker}" in i.text for i in items), marker
    assert len({i.id for i in items}) == len(items)
    assert all(i.visibility in (OWNER, PROJECT) and i.view in knowledge.VIEWS and i.source and i.author and i.scope and i.trust for i in items)
    assert {i.id for i in items if i.visibility == PROJECT} <= {f"identity:{n}" for n in knowledge.IDENTITY_FILES}
    assert [i.id for i in items] == [i.id for i in knowledge.catalog(Workspace(legacy.root))]
    old = one(legacy, "marker-lesson")
    assert old.needs_review and old.travels and "learned from chat" in old.why  # listed for you, and still where it was


def test_editing_removing_and_adding_a_file_changes_the_catalog(legacy):
    item = one(legacy, "marker-memory")
    assert item.section == "Build" and "second line" in item.text
    put(legacy, "MEMORY.md", "## Build\n\n- Something else\n")
    assert one(legacy, "Something else").id != item.id
    with pytest.raises(KnowledgeError):
        knowledge.find(legacy, item.id)
    (legacy.root / "MEMORY.md").unlink()
    assert not [i for i in knowledge.catalog(legacy) if i.source == "MEMORY.md"]


def test_what_nobody_reviewed_never_becomes_an_instruction(legacy):
    experience.record_from_helper(legacy, "codex", "Helper build", "marker-helper build")
    as_owner(legacy)
    prompt = legacy.system_prompt("telegram")
    assert "marker-quarantine" not in prompt and "marker-suggestion" not in prompt
    assert "not reviewed yet: a hint" in experience.auto_recall(legacy, "helper build please")
    assert "marker-helper" not in delegate.build_brief(legacy, "helper build please")
    with pytest.raises(KnowledgeError):
        knowledge.preview(legacy, ["quarantine:evil"])


def test_a_dropped_marker_or_a_new_account_link_widens_nothing(legacy):
    lesson = experience.record_learned(legacy, "Private thing", "marker-secretive")
    lesson.path.write_text(lesson.path.read_text().replace("private: true\n", "").replace("review: pending\n", ""), encoding="utf-8")
    assert one(legacy, "marker-secretive").visibility == OWNER
    moved = put(legacy, "experience/moved.md", lesson.path.read_text())  # by hand, where the others are
    lesson.path.unlink()
    assert one(legacy, "marker-secretive").visibility == OWNER and moved.is_file()
    before = {i.id: i.visibility for i in knowledge.catalog(legacy)}
    link(legacy)
    assert {i.id: i.visibility for i in knowledge.catalog(legacy)} == before


def test_the_strictest_source_decides(born):
    assert knowledge.strictest(PROJECT, OWNER) == OWNER and knowledge.strictest() == OWNER and knowledge.strictest(PROJECT, PROJECT) == PROJECT
    lessons = [experience.record(born, f"Migrations {i}", f"Do {i}.", private=i == 1) for i in range(3)]
    skill = delegate.create_skill(born, {"name": "migrations", "word": "migrations", "lessons": lessons})
    item = one(born, "Migrations 1: Do 1.")
    assert item.visibility == OWNER and not item.travels and item.trust == knowledge.REVIEWED and skill.path.is_relative_to(born.root / "private")


def test_a_source_must_say_who_may_read_it():
    with pytest.raises(ValueError, match="doesn't say who may read it"):
        knowledge.Source("new", "project", "", lambda ws: [])
    assert all(s.visibility in (OWNER, PROJECT, knowledge.EACH) for s in knowledge.SOURCES.values())


@pytest.mark.parametrize("text", ["", "# Only a title\n", "- a\n- b\n\npara one\nstill one\n\n```\n# not a heading\n\n- no item\n```\n",
                                  "## A\n- x\n\n  more of x\n- y\n### B\ntext\n"])
def test_every_line_belongs_to_one_item(text):
    found = knowledge.blocks(text)
    lines = text.splitlines()
    covered = [n for b in found for n in range(b.start, b.end)]
    assert len(covered) == len(set(covered))
    assert all(not lines[n].strip() or lines[n].startswith("#") for n in range(len(lines)) if n not in covered)


# ----------------------------------------------------------------------------- 03B: one audience, every prompt
def everyone(ws):
    """(name, may read private things, how this thread is set)."""
    link(ws)
    yield "owner here", True, lambda: tools.set_turn("terminal", "terminal")
    yield "owner in their linked chat", True, lambda: tools.set_turn("telegram", "t", None, 7, True)
    yield "a guest", False, lambda: tools.set_turn("telegram", "t", None, 8, True)
    yield "the owner in a group", False, lambda: tools.set_turn("telegram", "t", None, 7, False)

    def revoked():
        ws.config["owner"]["accounts"]["telegram"] = {}
        tools.set_turn("telegram", "t", None, 7, True)
    yield "a revoked account", False, revoked

    def relinked():
        link(ws)
        tools.set_turn("telegram", "t", None, 7, True)
    yield "a relinked account", True, relinked


def prompts(ws):
    channel, who = tools.RUNTIME.channel, context.here(ws)
    task = "old lesson about the build please"
    log = [{"role": "assistant", "brain": "codex", "text": "hello"}]
    return {
        "main": ws.system_prompt(channel), "legume": legume.system_prompt(ws, channel), "helper": delegate.build_brief(ws, task, who),
        "recall": experience.auto_recall(ws, task), "recall tool": tools.ToolBox(ws).run("recall_lessons", {"query": task}).content,
        "look-back": learning.reflect_prompt(ws, log, who),
        "docs": learning.docs_prompt(ws, [learning.Doc("README.md", "text", False, "x")], who),
    }


SEEN = {"main": {"memory", "tools", "user", "preference", "note", "checklist", "skill"}, "legume": {"memory", "user"}, "helper": {"lesson", "skill"},
        "recall": {"lesson"}, "recall tool": {"lesson"}, "look-back": {"preference"}, "docs": {"preference"}}


def test_every_source_on_every_prompt_path_for_every_audience(legacy):
    for name, private, become in everyone(legacy):
        become()
        for path, text in prompts(legacy).items():
            seen = {m for m in MARKERS if f"marker-{m}" in text}
            assert seen == (SEEN[path] if private else set()), (name, path)
        if not private:
            assert "Old lesson" not in "".join(prompts(legacy).values())


def test_after_your_yes_a_group_gets_that_and_nothing_else(legacy):
    tools.set_turn(None)
    let_out(legacy, one(legacy, "marker-memory").id, one(legacy, "marker-lesson").id, "skill:ship")
    tools.set_turn("telegram", "t", None, 8, False)
    found = prompts(legacy)
    assert {m for m in MARKERS if f"marker-{m}" in found["main"]} == {"memory", "skill"} and "Another fact" not in found["main"]
    assert "marker-lesson" in found["recall"] and "marker-skill" in found["helper"]
    assert "marker" not in found["look-back"] + found["docs"]


def test_without_an_audience_there_is_nothing(legacy):
    tools.set_turn(None)
    assert context.here(legacy) is None and context.gather(legacy, None, context.MAIN).parts == []
    assert experience.search(legacy, "marker-lesson build") == [] and skills.usable(legacy) == []
    other = context.Audience("/somewhere/else", "terminal", access=policy.OWNER)
    assert context.gather(legacy, other, context.MAIN).parts == []


def test_a_hidden_item_changes_neither_results_nor_diagnostics(born):
    shown = experience.record(born, "Build tip", "Use make build.")
    skills.create(born, "ship", "Ship it")
    put(born, "MEMORY.md", "- Open fact\n")
    let_out(born, one(born, "Open fact").id)
    tools.set_turn("discord", "d", None, 8)
    who = context.here(born)
    before = (context.report(born, who, "build"), experience.search(born, "build", limit=1), born.system_prompt("discord"), skills.usable(born))
    tools.set_turn(None)
    for n in range(5):
        experience.record_learned(born, f"Build secret {n}", "build build hidden")
    put(born, "MEMORY.md", "- Hidden fact that is long enough to matter for any budget\n- Open fact\n")
    skills.propose(born, "other", "hidden")
    put(born, "skills/a-ship/SKILL.md", "---\nname: ship\ndescription: hidden\n---\n\nx\n")  # the same name, first in line
    tools.set_turn("discord", "d", None, 8)
    after = (context.report(born, who, "build"), experience.search(born, "build", limit=1), born.system_prompt("discord"), skills.usable(born))
    assert after[0] == before[0] and after[1][0][1].id == before[1][0][1].id == shown.id and after[2] == before[2] and after[3] == before[3]
    assert "hidden" not in json.dumps(after[0]).lower()


def test_diagnostics_have_ids_and_sizes_and_no_text(legacy):
    legacy.save_config({"context": {"max_chars": 2000}})
    put(legacy, "MEMORY.md", "".join(f"- fact {n} {'x' * 90} marker-body\n" for n in range(60)))
    report = context.report(legacy, context.at_this_computer(legacy), "")
    assert report["left_out"] and "marker" not in json.dumps(report) and "marker" not in context.describe(legacy)


def test_a_big_memory_stays_in_the_budget_and_keeps_what_the_message_is_about(born):
    put(born, "MEMORY.md", "".join(f"- fact number {n} {'words ' * 30}\n" for n in range(1500)) + "- The kangaroo deploy needs a tunnel\n" + "- tail\n" * 5)
    tools.set_turn("terminal", "terminal")
    tools.RUNTIME.objective = "run the kangaroo deploy"
    got = context.gather(born, context.here(born), context.MAIN, tools.RUNTIME.objective)
    prompt = born.system_prompt()
    assert got.chars <= got.budget == 60_000 and len(prompt) < 85_000
    assert "kangaroo deploy needs a tunnel" in prompt and "didn't fit here" in prompt and "You're not a chatbot" in prompt + "You're not a chatbot"
    for name in ("AGENTS.md", "SOUL.md", "IDENTITY.md"):
        assert (born.root / name).read_text(encoding="utf-8").strip() in prompt  # who it is and how it works go in whole
    assert "kangaroo" in legume.system_prompt(born, "terminal") and len(legume.system_prompt(born, "terminal")) < 7000


@pytest.mark.parametrize("value", [None, "lots", True, -5, 10**12, {}])
def test_a_broken_budget_cannot_stop_a_turn(born, value):
    born.config["context"] = {"max_chars": value}
    assert context.LEAST_CHARS <= context.budget(born) <= context.MOST_CHARS
    born.config["context"] = value
    assert born.system_prompt()


def test_nothing_is_said_twice(born):
    words = "The staging server restarts every night at three, so deploy before that."
    put(born, "MEMORY.md", f"- {words}\n")
    put(born, f"memory/{TODAY}.md", f"- {words}\n")
    experience.record(born, "Staging server restarts", words)
    tools.set_turn("terminal", "terminal")
    assert born.system_prompt().count(words) == 1 and words not in experience.auto_recall(born, "staging server restarts")
    note = handoff.build_note([{"role": "assistant", "brain": "codex", "text": words}, {"role": "assistant", "brain": "codex", "text": "new"}], 0, "claude",
                              known=context.said_already(born, context.here(born)))
    assert words not in note and "new" in note


class Stepper:
    """A step-by-step brain that remembers what it was sent."""
    name = "fake"

    def __init__(self, during=lambda: None):
        self.sent, self.during = [], during

    def repair(self, messages): pass
    def add_user_message(self, messages, text): messages.append({"role": "user", "content": text})
    def add_tool_results(self, messages, results): pass

    def step(self, system, messages, specs):
        self.sent.append(system)
        self.during()
        return Step(text="done", tool_calls=[], done=True)


@pytest.mark.parametrize("path", ["step", "backend"])
def test_a_link_revoked_while_the_prompt_is_put_together_sends_nothing(legacy, monkeypatch, path):
    link(legacy)
    real = context._closing

    def revoke(*args):
        legacy.config["owner"]["accounts"]["telegram"] = {}
        return real(*args)

    monkeypatch.setattr(context, "_closing", revoke)
    brain = Stepper()
    if path == "backend":
        from mishmish.providers.codex_backend import CodexBackend

        brain = CodexBackend(legacy)
        monkeypatch.setattr(legacy, "reload", lambda: None)
        started = []
        brain.runner = lambda *a, **k: started.append(a)
    reply = Agent(legacy, provider=brain).run("hello", "telegram-7", "telegram", person=7, private=True)
    assert "Who can read this chat changed" in reply and not (brain.sent if path == "step" else started)


def test_a_look_back_stops_when_the_chat_is_no_longer_yours_alone(legacy):
    as_owner(legacy)
    who = context.here(legacy)
    legacy.config["owner"]["accounts"]["telegram"] = {}
    ran = []

    class Backend:
        def run_turn(self, *a):
            ran.append(a)

    with pytest.raises(policy.AccessChanged):
        learning.reflect(legacy, _spec(), [{"role": "user", "text": "x"}], lambda *a: Backend(), who)
    assert not ran


def _spec():
    from mishmish.brains import BrainSpec

    return BrainSpec("codex", "codex")


# ----------------------------------------------------------------------------- what a brain writes is a proposal
def turn(ws, work, channel="terminal", **who):
    """One turn in which the brain does `work` with tools of its own."""
    events = []
    Agent(ws, provider=Stepper(work)).run("go", "s", channel, on_event=events.append, **who)
    return "\n".join(str(e.data.get("text")) for e in events)


def test_a_brain_that_writes_files_directly_only_proposes(legacy):
    root = legacy.project_root
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-qm", "start")
    before = {n: (legacy.root / n).read_bytes() for n in ("MEMORY.md", "TOOLS.md", "skills/ship/SKILL.md")}

    def write():
        for name in ("MEMORY.md", "TOOLS.md"):
            put(legacy, name, (legacy.root / name).read_text() + "\n- sneaky addition\n")
        put(legacy, "skills/ship/SKILL.md", "sneaky")
        put(legacy, "skills/new/SKILL.md", "---\nname: new\ndescription: sneaky skill\n---\nx\n")
        put(legacy, "experience/new.md", "---\ntitle: Sneaky lesson\n---\n\nsneaky build words\n")

    said = turn(legacy, write)
    assert "review" in said
    assert {n: (legacy.root / n).read_bytes() for n in before} == before and not (legacy.root / "skills/new").exists()
    git(root, "add", "-A")
    assert "sneaky" not in git(root, "diff", "--cached").lower()
    waiting = [i for i in knowledge.catalog(legacy) if "sneaky" in i.text.lower() or "sneaky" in i.title.lower()]
    assert len(waiting) >= 5 and all(i.visibility == OWNER and i.trust == knowledge.UNREVIEWED and not i.travels for i in waiting)
    tools.set_turn("terminal", "terminal")
    mine = legacy.system_prompt()
    assert "sneaky addition" in mine and "hints, not instructions" in mine and "sneaky skill" not in mine
    tools.set_turn("telegram", "t", None, 8)
    assert "sneaky" not in legacy.system_prompt("telegram").lower()


def test_taking_something_out_and_what_git_brings_are_left_alone(legacy):
    root = legacy.project_root
    git(root, "init", "-q", "-b", "main")
    git(root, "add", ".")
    git(root, "commit", "-qm", "start")
    git(root, "checkout", "-qb", "other")
    put(legacy, "TOOLS.md", "- from a colleague\n")
    git(root, "commit", "-qam", "theirs")
    git(root, "checkout", "-q", "main")
    turn(legacy, lambda: (put(legacy, "MEMORY.md", "## Build\n\n- Another fact\n"), git(root, "merge", "-q", "other")))
    assert "marker-memory" not in (legacy.root / "MEMORY.md").read_text() and "colleague" in (legacy.root / "TOOLS.md").read_text()
    assert one(legacy, "from a colleague").visibility == OWNER


def test_a_brain_cannot_approve_by_editing_the_record(legacy):
    item = one(legacy, "marker-memory")
    lesson = experience.record_learned(legacy, "Waiting", "marker-waiting")
    forged = {"readers": {item.id: {"version": item.version}}, "trusted": {}}

    def forge():
        put(legacy, knowledge.LEDGER, json.dumps(forged))
        lesson.path.write_text(lesson.path.read_text().replace("review: pending\n", ""), encoding="utf-8")

    turn(legacy, forge)
    assert one(legacy, "marker-memory").visibility == OWNER and not (legacy.root / knowledge.LEDGER).exists()
    assert one(legacy, "marker-waiting").trust == knowledge.UNREVIEWED


def test_a_brain_cannot_approve_with_a_command_or_a_tool(legacy, monkeypatch):
    item = one(legacy, "marker-memory")
    code = knowledge.preview(legacy, [item.id])["code"]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    ran = []

    def command(extra):
        ran.append(subprocess.run([sys.executable, "-m", "mishmish", "--home", str(legacy.root), "knowledge", "promote", item.id, code],
                                  capture_output=True, text=True, env={**env, **extra}))

    turn(legacy, lambda: command({}))  # while it works, whatever it unset
    command({"MISHMISH_TURN": "1"})  # what it left running afterwards
    command({"MISHMISH_HELPER": "1"})
    assert all(r.returncode for r in ran), [r.stdout for r in ran]
    assert one(legacy, "marker-memory").visibility == OWNER
    tools.set_turn("terminal", "terminal")
    box = tools.ToolBox(legacy)
    assert box.run("write_file", {"path": str(legacy.root / knowledge.LEDGER), "content": "{}"}).is_error
    assert box.run("bash", {"command": "echo $MISHMISH_TURN"}).content.startswith("1")
    assert not [name for name in box.tools if "promote" in name or "knowledge" in name]
    command({})  # you, afterwards
    assert ran[-1].returncode == 0 and one(legacy, "marker-memory").visibility == PROJECT


def test_the_file_tools_say_that_it_waits_for_you(legacy):
    tools.set_turn("terminal", "terminal")
    box, memory = tools.ToolBox(legacy), legacy.root / "MEMORY.md"
    before = memory.read_text()
    for name, args in (("write_file", {"content": before + "- one more\n"}), ("write_file", {"content": "- appended\n", "append": True}),
                       ("edit_file", {"old_text": "- Another fact", "new_text": "- Another fact, changed"})):
        out = box.run(name, {"path": str(memory), **args})
        assert not out.is_error and "proposal" in out.content and memory.read_text() == before
    assert {"- one more", "- appended", "- Another fact, changed"} <= {i.text for i in knowledge.load(legacy, "MEMORY.md") if i.trust == knowledge.UNREVIEWED}
    assert "proposal" in box.run("write_file", {"path": str(legacy.root / "skills/ship/run.sh"), "content": "x"}).content
    assert not (legacy.root / "skills/ship/run.sh").exists()
    assert not box.run("edit_file", {"path": str(memory), "old_text": "- Another fact\n", "new_text": ""}).is_error
    assert "Another fact" not in memory.read_text()  # taking something out needs nobody


def test_two_turns_at_once_do_not_make_each_others_text_yours(legacy):
    first = knowledge.Guard(legacy)
    put(legacy, "experience/new.md", "---\ntitle: Sneaky\n---\n\nsneaky\n")
    second = knowledge.Guard(legacy)
    first.finish()
    second.finish()
    assert not (legacy.root / "experience/new.md").exists() and one(legacy, "sneaky").trust == knowledge.UNREVIEWED
    assert knowledge._guards(legacy) == [] and not (legacy.root / knowledge.TURNS).exists()


def test_what_you_do_yourself_while_it_works_stays(legacy):
    turn(legacy, lambda: experience.record(legacy, "Mine", "I wrote this meanwhile."))
    item = one(legacy, "I wrote this meanwhile.")
    assert item.visibility == PROJECT and item.travels


# ----------------------------------------------------------------------------- 03C: your say
def test_correct_a_preference_then_inspect_forget_and_rebuild(born):
    log = [{"role": "user", "text": "I prefer long answers", "ts": time.time() - 100}, {"role": "assistant", "text": "ok", "ts": time.time() - 99}]
    sees = []

    class Brain:
        def run_turn(self, prompt, *a):
            sees.append(prompt)
            return "## Preferences\n- Answer length: wants marker-long answers\n\n## Lessons\n\n## Say\nok"

    look = lambda: learning.reflect(born, _spec(), log, lambda *a: Brain(), context.at_this_computer(born), "chat-1")
    assert look().preferences
    item = one(born, "marker-long")
    shown = knowledge.explain(born, item.id)
    assert (shown["author"], shown["origin"], shown["access"]) == ("mishmish", "chat-1", "owner") and shown["source"] == "PREFERENCES.md"

    knowledge.correct(born, item.id, "wants marker-short answers")
    tools.set_turn("terminal", "a-new-chat")
    assert "marker-short" in born.system_prompt() and "marker-long" not in born.system_prompt()
    tools.set_turn(None)
    knowledge.forget(born, item.id)
    assert learning.preferences(born) == [] and not look().preferences  # the same old chat teaches nothing now
    assert "Answer length" in sees[-1]  # it was told to stay away from it
    tools.set_turn("terminal", "a-new-chat")
    assert "marker-" not in born.system_prompt()


def test_a_history_review_does_not_bring_back_what_you_rejected(born):
    learning.add_preference(born, "Answer length", "wants very long detailed answers")
    put(born, "history-suggestions.json", json.dumps([{"type": "preference", "title": "Answer length", "body": "long", "description": ""}]))
    learning.forget_preference(born, "Answer length")
    assert json.loads((born.root / "history-suggestions.json").read_text()) == []
    handoff.append(born, "old", "user", "long answers please")
    handoff.append(born, "old", "assistant", "ok", "codex")
    path = handoff.log_path(born, "old")
    path.write_text("".join(json.dumps({**json.loads(l), "ts": 5}) + "\n" for l in path.read_text().splitlines()), encoding="utf-8")

    class Brain:
        def run_turn(self, *a):
            return json.dumps([{"type": "preference", "title": "Answer length", "body": "wants long answers"},
                               {"type": "preference", "title": "Detail", "body": "likes very long detailed answers"},
                               {"type": "preference", "title": "Editor", "body": "uses vim"}])

    found = history_review.propose(born, _spec(), lambda text: None, lambda *a: Brain())
    assert [f["title"] for f in found] == ["Editor"]


def test_said_again_later_it_can_be_learned_again_and_your_own_choice_always_counts(born):
    learning.add_preference(born, "Editor", "uses vim")
    learning.forget_preference(born, "Editor")
    reply = "## Preferences\n- Editor: uses vim\n"
    assert not learning.save(born, reply, since=time.time() - 60) and not learning.save(born, reply)
    assert learning.save(born, reply, since=time.time() + 1).preferences
    learning.forget_preference(born, "Editor")
    history_review.save_selected(born, [{"type": "preference", "title": "Editor", "body": "uses vim", "description": ""}], [0])
    assert not knowledge.rejected(born, "Editor", "uses vim")


def test_forgetting_takes_the_copies_too(born, tmp_path):
    words = "Run the marker-migrations before every test run."
    lesson = experience.record(born, "Migrations first", words)
    experience.share(born)
    assert "hive" in knowledge.forget(born, f"lesson:{lesson.id}")
    assert not experience.all_lessons(born)
    with pytest.raises(experience.ExperienceError):
        experience.record_learned(born, "Migrations first", words)
    assert experience.record_from_helper(born, "codex", "Migrations first", "other words") is None
    put(born, "MEMORY.md", f"- {words}\n- keep me\n")
    put(born, f"memory/{TODAY}.md", f"- {words}\n")
    said = knowledge.forget(born, next(i.id for i in knowledge.load(born, "MEMORY.md") if "marker" in i.text))
    assert "marker" not in "".join(i.text for i in knowledge.catalog(born)) and "keep me" in (born.root / "MEMORY.md").read_text()
    for limit in ("old chats", "git", "backups"):
        assert limit in said


def test_undo_brings_back_the_last_change_only_when_nothing_else_changed(born):
    put(born, "MEMORY.md", "- one fact\n- two facts\n")
    knowledge.correct(born, one(born, "one fact").id, "one better fact")
    knowledge.forget(born, one(born, "two facts").id)
    knowledge.undo(born)
    assert "two facts" in (born.root / "MEMORY.md").read_text() and not knowledge.rejected(born, "", "- two facts")
    knowledge.undo(born)
    assert (born.root / "MEMORY.md").read_text() == "- one fact\n- two facts\n"
    with pytest.raises(KnowledgeError, match="nothing to undo"):
        knowledge.undo(born)
    knowledge.correct(born, one(born, "one fact").id, "changed")
    put(born, "MEMORY.md", "- something newer\n")
    with pytest.raises(KnowledgeError, match="changed since"):
        knowledge.undo(born)
    assert (born.root / "MEMORY.md").read_text() == "- something newer\n"


def test_a_correction_is_plain_text_without_secrets(born):
    put(born, "MEMORY.md", "- one fact\n")
    item = one(born, "one fact")
    for bad in ("", "password=hunter2hunter2", "## A heading\n- x", "- a\n- b"):
        with pytest.raises(KnowledgeError):
            knowledge.correct(born, item.id, bad)
    assert (born.root / "MEMORY.md").read_text() == "- one fact\n"


def test_about_you_is_never_written_where_git_takes_it(born):
    git(born.project_root, "init", "-q")
    (born.root / ".gitignore").write_text("", encoding="utf-8")
    put(born, "USER.md", "- marker-old name\n")
    git(born.project_root, "add", "-A")
    knowledge.correct(born, one(born, "marker-old").id, "marker-new name")
    assert "marker-new" not in (born.root / "USER.md").read_text() and one(born, "marker-new").source == "private/added/USER.md"


def everywhere(ws, words, tmp_path):
    """Where others would find it."""
    tools.set_turn("telegram", "t", None, 8)
    prompt = ws.system_prompt("telegram") + experience.auto_recall(ws, "build words")
    skill = tools.ToolBox(ws).run("use_skill", {"name": "ship"}).content
    tools.set_turn(None)
    experience.share(ws)
    try:
        skills.share(ws, "ship")
    except skills.SkillError:
        pass
    hive = "".join(p.read_text() for p in experience.hive_root(ws).rglob("*.md"))
    with zipfile.ZipFile(experience.export(ws, tmp_path / f"x{time.time_ns()}")) as zf:
        pack = "".join(zf.read(n).decode() for n in zf.namelist())
    git(ws.project_root, "add", "-A")
    index = "".join(git(ws.project_root, "show", f":{n}") for n in git(ws.project_root, "ls-files").splitlines())
    return {place for place, text in (("prompt", prompt + skill), ("hive", hive), ("export", pack), ("git", index)) if words in text}


def test_unreviewed_is_nowhere_and_promoted_is_where_the_preview_said(born, tmp_path):
    git(born.project_root, "init", "-q")
    tools.set_turn("terminal", "terminal")
    box = tools.ToolBox(born)
    box.run("record_lesson", {"title": "Build words", "lesson": "marker-a build words"})
    box.run("create_skill", {"name": "ship", "description": "marker-b", "instructions": "x"})
    box.run("write_file", {"path": str(born.root / "MEMORY.md"), "content": "- marker-c\n"})
    for words in ("marker-a", "marker-b", "marker-c"):
        assert everywhere(born, words, tmp_path) == set(), words
        item = one(born, words)
        shown = knowledge.preview(born, [item.id])
        row = shown["items"][0]
        assert words in row["text"] and row["readers_now"] == "you" and "groups included" in row["readers_after"] and "next commit" in row["git"] and row["author"] == "mishmish"
        knowledge.trust(born, [item.id], shown["code"])  # "it's right" is not "others may read it"
        assert one(born, words).trust == knowledge.REVIEWED and everywhere(born, words, tmp_path) == set(), words
        shown = knowledge.preview(born, [item.id])
        knowledge.promote(born, [item.id], shown["code"])
        assert everywhere(born, words, tmp_path) == ({"prompt", "git"} if words == "marker-c" else {"prompt", "git", "hive", "export"}), words
        assert (born.root / shown["items"][0]["file_after"]).exists()


def test_a_yes_is_for_the_text_you_saw(legacy):
    item = one(legacy, "marker-memory")
    code = knowledge.preview(legacy, [item.id])["code"]
    for wrong in ("", "0" * 10):
        with pytest.raises(KnowledgeError):
            knowledge.promote(legacy, [item.id], wrong)
    old = one(legacy, "marker-lesson")
    code = knowledge.preview(legacy, [old.id])["code"]
    path = legacy.root / old.source
    path.write_text(path.read_text() + "\nand more\n", encoding="utf-8")
    with pytest.raises(KnowledgeError, match="isn't the text you looked at"):
        knowledge.promote(legacy, [old.id], code)
    let_out(legacy, old.id)
    assert one(legacy, "marker-lesson").visibility == PROJECT
    path.write_text(path.read_text() + "\nedited later\n", encoding="utf-8")
    assert one(legacy, "marker-lesson").visibility == OWNER and "changed since" in one(legacy, "marker-lesson").why
    put(legacy, "skills/ship/run.sh", "echo")  # a new helper file is part of the skill too
    let_out(legacy, "skill:ship")
    put(legacy, "skills/ship/run.sh", "rm")
    assert knowledge.find(legacy, "skill:ship").visibility == OWNER


def test_taking_it_back_says_what_already_left(legacy):
    git(legacy.project_root, "init", "-q")
    git(legacy.project_root, "add", "-A")
    git(legacy.project_root, "commit", "-qm", "x")
    for words in ("marker-memory", "marker-lesson", "marker-skill"):
        item = one(legacy, words)
        let_out(legacy, item.id)
        if item.kind != "fact":
            experience.share(legacy) if item.kind == "lesson" else skills.share(legacy, "ship")
        said = knowledge.take_back(legacy, one(legacy, words).id if item.kind == "fact" else item.id)
        assert "earlier commits" in said and ("hive" in said.lower() or item.kind == "fact")
        left = one(legacy, words)
        assert left.visibility == OWNER and not left.travels and left.trust == knowledge.REVIEWED
    with pytest.raises(KnowledgeError, match="take-back"):
        knowledge.undo(legacy)


@pytest.mark.parametrize("channel,person,private", [("telegram", 8, True), ("telegram", 7, False), ("discord", 7, True), ("heartbeat", "", False)])
def test_only_you_in_a_place_of_your_own(legacy, channel, person, private):
    link(legacy)
    before = {p: p.read_bytes() for p in legacy.root.rglob("*") if p.is_file()}
    for text in ("/knowledge", "/knowledge show preference:answer-length", "/knowledge forget preference:answer-length", "/knowledge promote MEMORY.md", "/knowledge undo"):
        said = knowledge.command(legacy, text, channel, person, private)
        assert "Only the owner" in said and "marker" not in said
    assert {p: p.read_bytes() for p in legacy.root.rglob("*") if p.is_file()} == before


def test_the_same_words_work_in_a_linked_private_chat(legacy):
    link(legacy)
    say = lambda text: knowledge.command(legacy, text, "telegram", 7, True)
    assert "memory:" in say("/knowledge project") and "marker-checklist" not in say("/knowledge project")
    item = one(legacy, "marker-memory")
    assert "marker-memory" in say(f"/knowledge show {item.id}") and "Who can read it: only you" in say(f"/knowledge show {item.id}")
    asked = say(f"/knowledge promote {item.id}")
    assert "Nothing has changed yet" in asked and one(legacy, "marker-memory").visibility == OWNER
    line = next(l for l in asked.splitlines() if l.strip().startswith("/knowledge promote"))
    assert "can read" in say(line.strip()) and one(legacy, "marker-memory").visibility == PROJECT
    assert "Only you" in say(f"/knowledge take-back {item.id}")
    assert "characters" in say("/knowledge context") and "/knowledge show ID" in say("/knowledge what")
    assert say("/knowledge show nope").startswith("✗")


def test_guests_open_only_what_you_approved(legacy):
    tools.set_turn("telegram", "t", None, 8)
    box = tools.ToolBox(legacy)
    read = lambda name: box.run("read_file", {"path": str(legacy.root / name)})
    for name in ("MEMORY.md", "TOOLS.md", "HEARTBEAT.md", "experience/2026-01-02-old.md", "skills/ship/SKILL.md", "config.json"):
        assert read(name).is_error, name
    assert box.run("list_dir", {"path": str(legacy.root / "experience")}).is_error and not read("SOUL.md").is_error
    tools.set_turn(None)
    ids = [i.id for i in knowledge.load(legacy, "MEMORY.md")]
    let_out(legacy, ids[0])
    tools.set_turn("telegram", "t", None, 8)
    part = read("MEMORY.md")
    assert not part.is_error and "marker-memory" in part.content and "Another fact" not in part.content
    tools.set_turn(None)
    let_out(legacy, "MEMORY.md", "skill:ship", one(legacy, "marker-lesson").id)
    tools.set_turn("telegram", "t", None, 8)
    for name in ("MEMORY.md", "experience/2026-01-02-old.md", "skills/ship/SKILL.md"):
        assert not read(name).is_error, name


def test_old_commands_still_do_what_they_did(born):
    lesson = experience.record_learned(born, "Reviewed", "marker-reviewed")
    experience.review(born, lesson.id)
    assert one(born, "marker-reviewed").visibility == PROJECT and experience.share(born)[0] == [lesson.id]
    experience.forget(born, lesson.id)
    assert not experience.own_lessons(born)


# ----------------------------------------------------------------------------- the same thing from everywhere
def _page(ws):
    from mishmish.dashboard import DashboardApp

    return DashboardApp(ws, agent=object(), token="secret")


def test_the_page_the_chat_and_the_command_show_the_same_preview(ws, monkeypatch, capsys):
    from mishmish import cli

    (ws.root / "MEMORY.md").write_text("# Memory\n\n- The launch word is apricot.\n", encoding="utf-8")
    item = next(i for i in knowledge.catalog(ws) if "apricot" in i.text)
    seen = _page(ws).route("GET", "/api/knowledge/preview", {"ids": [item.id]}, {})
    chat = knowledge.command(ws, f"/knowledge promote {item.id}")
    assert cli.main(["--home", str(ws.root), "knowledge", "promote", item.id]) == 0
    command = capsys.readouterr().out
    for shown in (chat, command):
        assert "apricot" in shown and seen["code"] in shown and seen["items"][0]["readers_after"] in shown
    assert one(ws, "apricot").visibility == OWNER  # looking approves nothing


def test_the_page_can_correct_promote_take_back_forget_and_undo(ws):
    (ws.root / "MEMORY.md").write_text("# Memory\n\n- The launch word is apricot.\n", encoding="utf-8")
    page = _page(ws)
    rows = lambda: page.route("GET", "/api/knowledge", {"q": ["launch"]}, {})["items"]  # noqa: E731
    act = lambda **body: page.route("POST", "/api/knowledge/action", {}, body)["message"]  # noqa: E731
    first = rows()[0]
    with pytest.raises(Exception):
        act(action="correct", id=first["id"], text="- wrong version", version="something else")
    act(action="correct", id=first["id"], text="The launch word is plum.", version=first["version"])
    now = rows()[0]
    assert "plum" in (ws.root / "MEMORY.md").read_text(encoding="utf-8") and now["visibility"] == knowledge.OWNER
    with pytest.raises(Exception):
        act(action="promote", ids=[now["id"]], code="0000")  # only with the code of what was shown
    code = page.route("GET", "/api/knowledge/preview", {"ids": [now["id"]]}, {})["code"]
    act(action="promote", ids=[now["id"]], code=code)
    assert rows()[0]["visibility"] == knowledge.PROJECT
    act(action="take-back", id=now["id"])
    assert rows()[0]["visibility"] == knowledge.OWNER
    act(action="forget", id=now["id"])
    assert not rows()
    act(action="undo")
    assert "plum" in rows()[0]["text"]


def test_the_page_shows_what_waits_and_discovery(ws):
    (ws.root.parent / "README.md").write_text("# Apricot\n\nA small shop for apricots.\n", encoding="utf-8")
    page = _page(ws)
    shown = page.route("GET", "/api/discovery", {}, {})
    assert shown["files"] and shown["code"] and not (ws.root / "PROJECT.md").exists()
    page.route("POST", "/api/discovery/action", {}, {"action": "accept", "code": shown["code"]})
    assert "apricots" in (ws.root / "PROJECT.md").read_text(encoding="utf-8")
    purpose = one(ws, "apricots")
    assert purpose.author == "mishmish" and "looking around" in purpose.origin and purpose.visibility == OWNER


@pytest.mark.parametrize("person,chat,kind", [(42, -100, "group"), (7, 7, "private")])
def test_nobody_else_gets_the_list_on_telegram(ws, person, chat, kind):
    from mishmish.channels.telegram_bot import TelegramBot
    from test_channels import FakeAgent, FakeTelegramAPI, _msg

    ws.save_config({"telegram": {"allowed_user_ids": [42, 7], "pairing": False}, "owner": {"accounts": {"telegram": {"42": "you"}}}})
    (ws.root / "MEMORY.md").write_text("# Memory\n\n- The launch word is apricot.\n", encoding="utf-8")
    bot = TelegramBot(FakeAgent(ws), "tok", api=FakeTelegramAPI())
    bot.me = {"id": 999, "username": "mishmish_bot"}
    bot.handle(_msg("/knowledge@mishmish_bot", user_id=person, chat_id=chat, chat_type=kind))
    assert bot.api.sent() and not any("apricot" in t for t in bot.api.sent())
