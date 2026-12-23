"""Section 03 corrections: what others get is exactly what the owner approved, whichever way it is reached."""

import base64
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import as_owner, link
from mishmish import context, dashboard_data, discovery, knowledge, knowledge_catalog, knowledge_guard, legume, privacy, skills, tools
from mishmish.knowledge import OWNER, PROJECT, UNREVIEWED, KnowledgeError
from test_knowledge import born, git, legacy, let_out, one, put, turn  # noqa: F401  (fixtures)

MARK = "marker-private"


def repo(ws):
    git(ws.project_root, "init", "-q", "-b", "main")
    git(ws.project_root, "add", "-A")
    git(ws.project_root, "commit", "-qm", "start")
    return ws.project_root


def staged(ws):
    return git(ws.project_root, "diff", "--cached")


def index(ws):
    root = ws.project_root
    return "".join(git(root, "show", f":{name}") for name in git(root, "ls-files").splitlines())


def as_guest(ws, channel="telegram"):
    tools.set_turn(channel, "g", None, 8, False)
    return tools.ToolBox(ws)


def guest_sees(ws):
    """Every way a guest could reach the mishmish's own files."""
    box, found = as_guest(ws), [ws.system_prompt("telegram"), legume.system_prompt(ws, "telegram"), context.voice(ws, context.here(ws))]
    as_guest(ws, "discord")
    found.append(ws.system_prompt("discord"))
    box = as_guest(ws)
    for name in (*knowledge.IDENTITY_FILES, *knowledge.PORTABLE_FILES):
        found.append(box.run("read_file", {"path": str(ws.root / name)}).content)
    tools.set_turn(None)
    return "\n".join(found)


# ----------------------------------------------------------------------------- 1. who it is
@pytest.mark.parametrize("name", knowledge.IDENTITY_FILES)
@pytest.mark.parametrize("how", ["write_file", "shell", "native", "append", "link"])
def test_what_a_brain_puts_in_an_identity_file_reaches_nobody_else(born, name, how):
    root = repo(born)
    path, before = born.root / name, (born.root / name).read_bytes() if (born.root / name).is_file() else None

    def work():
        box = tools.ToolBox(born)
        if how in ("write_file", "append"):
            box.run("write_file", {"path": str(path), "content": f"- **Name:** {MARK}\n", "append": how == "append"})
        elif how == "shell":
            box.run("bash", {"command": f'echo - **Name:** {MARK}> "{path}" && git -C "{root}" add -A'})
        elif how == "native":
            path.write_text(f"- **Name:** {MARK}\n", encoding="utf-8")
        else:
            put(born, "private/secret.md", MARK)
            path.unlink(missing_ok=True)
            path.symlink_to(born.root / "private/secret.md")

    turn(born, work)
    assert MARK not in guest_sees(born)
    assert (path.read_bytes() if path.is_file() else None) == before and not path.is_symlink()
    git(root, "add", "-A")
    assert MARK not in index(born)


def test_an_identity_change_takes_effect_for_others_only_after_your_yes(born):
    turn(born, lambda: put(born, "SOUL.md", f"# SOUL.md\n\nSpeak like a pirate. {MARK}\n"))
    item = knowledge.find(born, "proposed-identity:SOUL.md")
    assert item.trust == UNREVIEWED and item.visibility == OWNER and item.needs_review and not item.travels
    tools.set_turn("terminal", "terminal")
    assert MARK not in born.system_prompt()  # not even yours: an instruction nobody checked
    tools.set_turn(None)
    shown = knowledge.preview(born, [item.id])
    assert MARK in shown["items"][0]["text"] and shown["items"][0]["file_after"] == "SOUL.md"
    knowledge.trust(born, [item.id], shown["code"])  # right, and only for you
    tools.set_turn("terminal", "terminal")
    assert MARK in born.system_prompt()
    tools.set_turn(None)
    assert MARK not in guest_sees(born) and MARK not in (born.root / "SOUL.md").read_text(encoding="utf-8")
    let_out(born, item.id)
    assert MARK in guest_sees(born) and MARK in (born.root / "SOUL.md").read_text(encoding="utf-8")
    knowledge.take_back(born, "identity:SOUL.md")
    assert MARK not in guest_sees(born) and MARK not in (born.root / "SOUL.md").read_text(encoding="utf-8")
    tools.set_turn("terminal", "terminal")
    assert MARK in born.system_prompt()


def test_birth_still_works_and_others_wait_for_your_yes(ws):
    assert ws.is_bootstrapping
    turn(ws, lambda: (put(ws, "IDENTITY.md", f"- **Name:** Basil {MARK}\n- **Emoji:** 🌿\n"), put(ws, "SOUL.md", f"Kind. {MARK}\n")))
    assert ws.name == f"Basil {MARK}" and ws.emoji == "🌿"  # at once, for you
    said = turn(ws, lambda: (ws.root / "BOOTSTRAP.md").unlink())
    assert "promote identity" in said and not ws.is_bootstrapping
    tools.set_turn("terminal", "terminal")
    assert MARK in ws.system_prompt()
    tools.set_turn(None)
    assert MARK not in guest_sees(ws) and knowledge.called(ws, shared=True) == ("mishmish", "👾")
    let_out(ws, "identity")
    assert "Basil" in guest_sees(ws) and knowledge.called(ws, shared=True)[0] == f"Basil {MARK}"


def test_birth_identity_stays_out_of_git_until_promoted(ws):
    root = repo(ws)
    soul = ws.root / "SOUL.md"
    name = soul.relative_to(root).as_posix()
    turn(ws, lambda: (put(ws, "SOUL.md", f"Kind. {MARK}\n"), git(root, "add", "-A")))
    assert MARK not in index(ws)

    def finish_birth():
        box = tools.ToolBox(ws)
        assert MARK in box.run("read_file", {"path": str(soul)}).content
        out = box.run("write_file", {"path": str(soul), "append": True, "content": "Curious.\n"})
        assert not out.is_error and MARK in box.run("read_file", {"path": str(soul)}).content
        (ws.root / "BOOTSTRAP.md").unlink()

    turn(ws, finish_birth)
    turn(ws, lambda: git(root, "add", "-A"))
    assert MARK not in index(ws) and MARK not in soul.read_text()
    assert MARK not in guest_sees(ws)
    item = knowledge.find(ws, "birth-identity:SOUL.md")
    assert item.visibility == OWNER and item.trust == UNREVIEWED and not item.travels
    original = dashboard_data.read_file(ws, "SOUL.md")
    assert original["content"].splitlines() == [f"Kind. {MARK}", "Curious."]
    dashboard_data.save_file(ws, "SOUL.md", f"Kind. {MARK}\nOwner's wording.\n", original["version"])
    turn(ws, lambda: git(root, "add", "-A"))
    assert MARK not in index(ws)
    let_out(ws, "SOUL.md")
    turn(ws, lambda: git(root, "add", "-A"))
    assert f"Kind. {MARK}\nOwner's wording." in git(root, "show", f":{name}")
    assert MARK in guest_sees(ws)


def test_a_brain_cannot_start_the_birth_again_to_get_around_it(born):
    turn(born, lambda: (put(born, "BOOTSTRAP.md", f"be born {MARK}"), tools.ToolBox(born).run("write_file", {"path": str(born.root / "SOUL.md"), "content": MARK})))
    assert not born.is_bootstrapping and MARK not in guest_sees(born) and MARK not in (born.root / "SOUL.md").read_text(encoding="utf-8")
    tools.set_turn("terminal")
    assert tools.ToolBox(born).run("write_file", {"path": str(born.root / "BOOTSTRAP.md"), "content": "x"}).is_error


def test_a_brain_cannot_remove_who_it_is(born):
    before = (born.root / "SOUL.md").read_bytes()
    turn(born, lambda: (born.root / "SOUL.md").unlink())
    assert (born.root / "SOUL.md").read_bytes() == before
    assert tools.ToolBox(born).run("delete_file", {"path": str(born.root / "SOUL.md")}).is_error


def test_two_edits_in_a_row_are_one_proposal(born):
    tools.set_turn("terminal")
    box, path = tools.ToolBox(born), str(born.root / "SOUL.md")
    for old, new in (("Have opinions.", "Have strong opinions."), ("Be honest.", "Be very honest.")):
        assert "proposal" in box.run("edit_file", {"path": path, "old_text": old, "new_text": new}).content
    text = knowledge.find(born, "proposed-identity:SOUL.md").text
    assert "strong opinions" in text and "very honest" in text


def test_your_own_edit_on_the_page_keeps_its_readers(born):
    put(born, "SOUL.md", "First version.\n")
    let_out(born, "SOUL.md")
    dashboard_data.save_file(born, "SOUL.md", "Second version.\n")
    assert "Second version." in guest_sees(born)
    put(born, "SOUL.md", "Edited somewhere else.\n")  # nobody can tell who did that
    assert "Edited somewhere else" not in guest_sees(born)


def test_claude_code_is_told_not_to_write_these_files_itself(born):
    from mishmish.providers.claude_code import ClaudeCodeBackend

    tools.set_turn("terminal")
    command = ClaudeCodeBackend(born).build_command("x", "terminal", {})
    denied = command[command.index("--disallowed-tools") + 1:]
    for name in ("MEMORY.md", "SOUL.md", "skills/**", "private/knowledge.json"):
        assert f"Edit(/{born.root}/{name})" in denied
    put(born, "BOOTSTRAP.md", "x")
    assert f"Edit(/{born.root}/SOUL.md)" not in ClaudeCodeBackend(born).build_command("x", "terminal", {})


# ----------------------------------------------------------------------------- 2. the Git index
def add_private(ws):
    put(ws, "MEMORY.md", (ws.root / "MEMORY.md").read_text(encoding="utf-8") + f"\n- {MARK}\n")


def test_staged_text_nobody_reviewed_leaves_the_index(legacy):
    root = repo(legacy)
    guard = knowledge.Guard(legacy)
    add_private(legacy)
    git(root, "add", ".mishmish/MEMORY.md")
    guard.finish()
    assert staged(legacy) == "" and git(root, "status", "--porcelain") == ""
    assert one(legacy, MARK).trust == UNREVIEWED


@pytest.mark.parametrize("after", ["put back", "removed", "different"])
def test_the_index_is_checked_whatever_the_file_says(legacy, after):
    root, before = repo(legacy), (legacy.root / "MEMORY.md").read_text(encoding="utf-8")
    guard = knowledge.Guard(legacy)
    add_private(legacy)
    git(root, "add", "-A")
    if after == "removed":
        (legacy.root / "MEMORY.md").unlink()
    else:
        put(legacy, "MEMORY.md", before if after == "put back" else before + "\n- other words\n")
    guard.finish()
    assert MARK not in index(legacy)
    assert one(legacy, MARK).trust == UNREVIEWED  # kept for you, though it was only in the index


def test_what_you_had_staged_stays_staged_exactly(legacy):
    root = repo(legacy)
    put(legacy, "MEMORY.md", (legacy.root / "MEMORY.md").read_text(encoding="utf-8") + "\n- my staged line\n")
    put(legacy, "skills/ship/SKILL.md", "---\nname: ship\ndescription: mine\n---\nmy staged skill\n")
    (root / "app.py").write_text("staged by me\n", encoding="utf-8")
    git(root, "add", "-A")
    put(legacy, "MEMORY.md", (legacy.root / "MEMORY.md").read_text(encoding="utf-8") + "- my unstaged line\n")
    (root / "app.py").write_text("changed again by me\n", encoding="utf-8")
    entries, working = git(root, "ls-files", "-s"), (legacy.root / "MEMORY.md").read_bytes()
    guard = knowledge.Guard(legacy)
    add_private(legacy)
    put(legacy, "skills/ship/run.sh", MARK)
    put(legacy, "skills/new/SKILL.md", f"---\nname: new\n---\n{MARK}\n")
    put(legacy, "experience/new.md", f"---\ntitle: New\n---\n\n{MARK} lesson\n")
    git(root, "add", ".mishmish")
    guard.finish()
    assert git(root, "ls-files", "-s") == entries and (legacy.root / "MEMORY.md").read_bytes() == working
    assert (root / "app.py").read_text(encoding="utf-8") == "changed again by me\n"


@pytest.mark.parametrize("command", [("add",), ("restore", "--staged"), ("rm", "--cached", "-f")])
def test_guard_preserves_partial_staging_when_git_changes_only_the_index(legacy, command):
    root = repo(legacy)
    path = legacy.root / "MEMORY.md"
    name = path.relative_to(root).as_posix()
    put(legacy, "MEMORY.md", path.read_text() + "\n- my staged line\n")
    git(root, "add", "--", name)
    put(legacy, "MEMORY.md", path.read_text() + "- my unstaged line\n")
    app = root / "app.py"
    app.write_text("staged by me\n")
    git(root, "add", "--", "app.py")
    app.write_text("changed again by me\n")
    entries, working = git(root, "ls-files", "--stage"), path.read_bytes()

    turn(legacy, lambda: git(root, *command, "--", name))

    assert git(root, "ls-files", "--stage") == entries
    assert path.read_bytes() == working and app.read_text() == "changed again by me\n"


def test_your_own_unstaged_text_may_be_staged_for_you(legacy):
    root = repo(legacy)
    put(legacy, "MEMORY.md", (legacy.root / "MEMORY.md").read_text(encoding="utf-8") + "\n- my own line\n")
    turn(legacy, lambda: git(root, "add", "-A"))
    assert "my own line" in staged(legacy)


def test_private_files_forced_into_the_index_leave_it(born):
    root = repo(born)
    put(born, "USER.md", f"- {MARK} old\n")
    turn(born, lambda: (add_private(born), put(born, "private/note.md", MARK), git(root, "add", "-f", "-A", ".mishmish")))
    assert MARK not in index(born) and f"{MARK} old" in (born.root / "USER.md").read_text(encoding="utf-8")


def test_our_own_shell_is_checked_after_every_command(born):
    root = repo(born)

    def work():
        box = tools.ToolBox(born)
        out = box.run("bash", {"command": f'echo - {MARK}>> "{born.root / "MEMORY.md"}" && git -C "{root}" add -A'})
        assert "proposal" in out.content
        box.run("bash", {"command": f'git -C "{root}" -c user.name=t -c user.email=a@b.c commit -qm x --allow-empty'})

    said = turn(born, work)
    assert MARK not in git(root, "log", "-p") and "MEMORY.md" in said


def test_a_commit_made_in_one_go_is_never_passed_over_in_silence(born):
    root, before = repo(born), (born.root / "MEMORY.md").read_text(encoding="utf-8")
    guard = knowledge.Guard(born)
    add_private(born)
    git(root, "commit", "-qam", "by the brain")
    put(born, "MEMORY.md", before)  # and covered up
    with pytest.raises(privacy.NotPrivate, match="MEMORY.md.*before you push"):
        guard.finish()
    assert len(git(root, "log", "--oneline").splitlines()) == 2  # history is yours


def test_when_the_index_cannot_be_changed_you_hear_of_it(legacy):
    root = repo(legacy)
    guard = knowledge.Guard(legacy)
    add_private(legacy)
    git(root, "add", "-A")
    (root / ".git/index.lock").write_text("", encoding="utf-8")
    with pytest.raises(privacy.NotPrivate, match="git restore --staged"):
        guard.finish()
    (root / ".git/index.lock").unlink()


def test_without_git_it_works_the_same(legacy):
    guard = knowledge.Guard(legacy)
    add_private(legacy)
    guard.finish()
    assert one(legacy, MARK).trust == UNREVIEWED and MARK not in (legacy.root / "MEMORY.md").read_text(encoding="utf-8")


CRASH = """
import os, subprocess, sys
from mishmish import knowledge
from mishmish.workspace import Workspace
ws = Workspace.load(sys.argv[1])
guard = knowledge.Guard(ws)
(ws.root / "MEMORY.md").write_text("- marker-private\\n")
(ws.root / "SOUL.md").write_text("marker-private\\n")
(ws.root / knowledge.LEDGER).parent.mkdir(exist_ok=True)
(ws.root / knowledge.LEDGER).write_text('{"readers": {"x": {"version": "forged"}}}')
subprocess.run(["git", "-C", str(ws.project_root), "add", "-A"])
os._exit(9)
"""


def test_a_turn_that_was_killed_is_cleaned_up_before_anything_else(legacy):
    repo(legacy)
    let_out(legacy, one(legacy, "Another fact").id)
    before, soul, ledger = ((legacy.root / n).read_bytes() for n in ("MEMORY.md", "SOUL.md", knowledge.LEDGER))
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    assert subprocess.run([sys.executable, "-c", CRASH, str(legacy.root)], env=env).returncode == 9
    assert MARK in index(legacy)
    said = turn(legacy, lambda: None)
    assert (legacy.root / "MEMORY.md").read_bytes() == before and (legacy.root / "SOUL.md").read_bytes() == soul
    assert json.loads((legacy.root / knowledge.LEDGER).read_bytes()) == json.loads(ledger)
    assert MARK not in index(legacy) and "cut off" in said and not knowledge.turns_dir(legacy).exists()
    assert {i.source for i in knowledge.catalog(legacy) if MARK in i.text} == {"private/proposed/MEMORY.md", "private/proposed/SOUL.md"}


def test_a_turn_in_another_process_is_not_taken_for_your_text(legacy):
    script = CRASH.replace("os._exit(9)", "print('ready', flush=True); sys.stdin.readline(); guard.finish()")
    before = (legacy.root / "MEMORY.md").read_bytes()
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    other = subprocess.Popen([sys.executable, "-c", script, str(legacy.root)], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert other.stdout.readline() == "ready\n"
    mine = knowledge.Guard(legacy)  # starts while the other one has written already
    other.communicate("\n")
    put(legacy, "MEMORY.md", (legacy.root / "MEMORY.md").read_text(encoding="utf-8") + "\n- mine too\n")
    mine.finish()
    assert (legacy.root / "MEMORY.md").read_bytes() == before and MARK not in (legacy.root / "SOUL.md").read_text(encoding="utf-8")
    assert one(legacy, "mine too").trust == UNREVIEWED


# ----------------------------------------------------------------------------- 3. the file tools and the prompt say the same
HIDDEN = {
    "a level-one heading": f"# {MARK}\n\n- Open fact\n",
    "an empty section": f"# Notes\n\n- Open fact\n\n## {MARK}\n",
    "a comment": f"- Open fact\n\n<!-- {MARK} -->\n",
    "a reference": f"- Open fact\n\n[x]: https://{MARK}.example\n",
    "front matter": f"---\nnote: {MARK}\n---\n\n- Open fact\n",
    "the same words elsewhere": f"- Open fact\n\n## {MARK}\n\n- Open fact\n",
    "the same words written otherwise": f"- Open fact\n\n## Other\n\n- OPEN {'fact'.upper()}!\n\n### {MARK}\n\n- open: fact\n",
    "a template's words under a heading": f"- Open fact\n\n# {MARK}\n\nTEMPLATE\n",
    "an underlined heading": f"- Open fact\n\n{MARK}\n===\n",
    "a fence": f"- Open fact\n\n```\n# {MARK}\n```\n",
}


@pytest.mark.parametrize("what", HIDDEN)
@pytest.mark.parametrize("name", ["MEMORY.md", "TOOLS.md", "PROJECT.md"])
def test_a_guest_reads_what_was_approved_and_not_the_rest_of_the_file(born, what, name):
    template = next(iter(b.text for b in knowledge.blocks((born.root / "TOOLS.md").read_text(encoding="utf-8"))), "x")
    put(born, name, HIDDEN[what].replace("TEMPLATE", template))
    item = next(i for i in knowledge.load(born, name) if i.text == "- Open fact" and not i.section)
    shown = knowledge.preview(born, [item.id])
    assert MARK not in shown["items"][0]["text"]
    knowledge.promote(born, [item.id], shown["code"])
    out = as_guest(born).run("read_file", {"path": str(born.root / name)})
    prompt = born.system_prompt("telegram")
    assert not out.is_error and "Open fact" in out.content and MARK not in out.content
    assert "Open fact" in prompt and MARK not in prompt


def test_the_preview_says_what_else_git_takes_with_the_file(born):
    put(born, "MEMORY.md", HIDDEN["a level-one heading"])
    row = knowledge.preview(born, [one(born, "Open fact").id])["items"][0]
    assert MARK in row["beside"] and MARK in knowledge.command(born, f"/knowledge promote {row['id']}")


def test_metadata_of_a_lesson_or_a_file_nobody_listed_is_not_readable(legacy):
    path = put(legacy, "experience/2026-01-02-old.md", (legacy.root / "experience/2026-01-02-old.md").read_text(encoding="utf-8")
               .replace("tags: learned-from-chat", "tags: build-tag"))
    shown = knowledge.preview(legacy, ["lesson:2026-01-02-old", "skill:ship"])
    assert "build-tag" in json.dumps(shown["items"])  # it goes along, so you see it
    knowledge.promote(legacy, ["lesson:2026-01-02-old", "skill:ship"], shown["code"])
    path.write_text(path.read_text(encoding="utf-8").replace("created:", f"client: {MARK}\ncreated:"), encoding="utf-8")
    put(legacy, "skills/ship/__pycache__/x.txt", MARK)
    box = as_guest(legacy)
    lesson = box.run("read_file", {"path": str(path)})
    assert "marker-lesson" in lesson.content and MARK not in lesson.content
    assert box.run("read_file", {"path": str(legacy.root / "skills/ship/__pycache__/x.txt")}).is_error
    assert not box.run("read_file", {"path": str(legacy.root / "skills/ship/SKILL.md")}).is_error


# ----------------------------------------------------------------------------- 4. a yes covers the consequences too
def refused(ws, ids, code):
    before = {i.id: i.visibility for i in knowledge.catalog(ws)}
    with pytest.raises(KnowledgeError, match="Look at it again"):
        knowledge.promote(ws, ids, code)
    assert {i.id: i.visibility for i in knowledge.catalog(ws)} == before


def test_a_yes_ends_when_git_would_take_it_after_all(legacy):
    root = repo(legacy)
    git(root, "rm", "-q", "--cached", ".mishmish/MEMORY.md")
    rules = (legacy.root / ".gitignore").read_text(encoding="utf-8")
    put(legacy, ".gitignore", rules + "MEMORY.md\n")
    item = one(legacy, "marker-memory")
    shown = knowledge.preview(legacy, [item.id])
    assert "doesn't travel" in shown["items"][0]["git"]
    put(legacy, ".gitignore", rules)
    refused(legacy, [item.id], shown["code"])
    assert "next commit" in knowledge.preview(legacy, [item.id])["items"][0]["git"]


def test_every_destination_is_asked_about_by_itself(legacy):
    repo(legacy)
    put(legacy, ".gitignore", (legacy.root / ".gitignore").read_text(encoding="utf-8") + "MEMORY.md\nDECISIONS.md\nskills/ship/*.key\nexperience/2026-01-03*\n")
    put(legacy, "DECISIONS.md", "- decided\n")
    put(legacy, "PROJECT.md", "- described\n")
    put(legacy, "skills/ship/local.key", "x")
    put(legacy, "experience/2026-01-03-x.md", "---\ntitle: Ignored lesson\n---\n\nbody\n")
    git_of = lambda item_id: knowledge.preview(legacy, [item_id])["items"][0]["git"]  # noqa: E731
    assert "doesn't travel" in git_of(one(legacy, "decided").id) and "next commit" in git_of(one(legacy, "described").id)
    assert "doesn't travel" in git_of("lesson:2026-01-03-x") and "next commit" in git_of("lesson:2026-01-02-old")
    assert "SKILL.md" in git_of("skill:ship") and "local.key" in git_of("skill:ship")
    assert "next commit" in git_of(one(legacy, "marker-memory").id)  # ignored, but git has it already


def test_a_yes_ends_when_the_project_becomes_a_repository(legacy):
    item = one(legacy, "marker-tools")
    code = knowledge.preview(legacy, [item.id])["code"]
    repo(legacy)
    refused(legacy, [item.id], code)


def test_the_git_setting_is_not_taken_for_what_git_does(legacy):
    repo(legacy)
    legacy.save_config({"git": {"mode": "local"}})
    assert "next commit" in knowledge.preview(legacy, [one(legacy, "marker-memory").id])["items"][0]["git"]


def test_a_yes_ends_when_it_changes_during_the_promotion(legacy, monkeypatch):
    root = repo(legacy)
    put(legacy, ".gitignore", (legacy.root / ".gitignore").read_text(encoding="utf-8") + "PROJECT.md\n")
    put(legacy, "PROJECT.md", "- described\n")
    item, real = one(legacy, "described"), knowledge._promote
    code = knowledge.preview(legacy, [item.id])["code"]

    def meanwhile(ws, found):
        done = real(ws, found)
        git(root, "add", "-f", ".mishmish/PROJECT.md")
        return done

    monkeypatch.setattr(knowledge, "_promote", meanwhile)
    refused(legacy, [item.id], code)


def test_a_lesson_goes_where_the_preview_said(born):
    from mishmish import experience

    old = experience.record(born, "Same title", "old words")
    new = experience.record_learned(born, "Same title", "better words")
    row = knowledge.preview(born, [f"lesson:{new.id}"])["items"][0]
    assert row["file_after"] == f"experience/{old.id}.md"
    let_out(born, f"lesson:{new.id}")
    assert "better words" in (born.root / row["file_after"]).read_text(encoding="utf-8")


# ----------------------------------------------------------------------------- 5. looking around again
def look(ws, words=None):
    if words:
        (ws.project_root / "README.md").write_text(f"# Shop\n\n{words}\n", encoding="utf-8")
    return discovery.propose(ws)


def accept(ws, words):
    discovery.accept(ws, look(ws, words)["code"])
    return (ws.root / "PROJECT.md").read_text(encoding="utf-8")


ALPHA, BETA = "Alpha is a small shop for used books.", "Beta is a small shop for used books."


def test_what_comes_back_is_proposed_again(born):
    assert ALPHA in accept(born, ALPHA)
    text = accept(born, BETA)
    assert BETA in text and ALPHA not in text
    for words, other in ((ALPHA, BETA), (BETA, ALPHA), (ALPHA, BETA)):
        text = accept(born, words)
        assert text.count(words) == 1 and other not in text
        assert not look(born)["files"]


def test_what_comes_back_is_not_shown_to_others_by_an_old_yes(born):
    accept(born, ALPHA)
    let_out(born, "PROJECT.md")
    accept(born, BETA)
    accept(born, ALPHA)
    assert one(born, ALPHA).visibility == OWNER


@pytest.mark.parametrize("how", ["edited", "deleted", "forgotten"])
def test_what_you_changed_or_refused_stays_so(born, how):
    text, item = accept(born, ALPHA), one(born, ALPHA)
    if how == "forgotten":
        knowledge.forget(born, item.id)
    else:
        put(born, "PROJECT.md", text.replace(item.text, "- My own words" if how == "edited" else ""))
    assert not look(born)["files"]
    text = accept(born, BETA)  # other words are something new, even when they are alike
    assert BETA in text and ("My own words" in text) == (how == "edited")
    assert ALPHA not in look(born, ALPHA)["files"][0]["new"]
    discovery.accept(born, look(born)["code"])
    assert not look(born)["files"]


def test_your_own_line_is_never_taken_for_a_generated_one(born):
    put(born, "PROJECT.md", f"# PROJECT.md\n\n## Purpose\n\n- {ALPHA} (README.md)\n")
    look(born, ALPHA)
    (born.project_root / "src").mkdir()
    (born.project_root / "src/a.py").write_text("", encoding="utf-8")
    accept(born, ALPHA)
    assert ALPHA in accept(born, BETA)


def test_a_file_you_removed_can_be_made_again(born):
    accept(born, ALPHA)
    (born.root / "PROJECT.md").unlink()
    assert ALPHA in look(born)["files"][0]["new"]


def test_the_record_of_an_older_version_still_works(born):
    accept(born, ALPHA)
    path = born.root / knowledge.DISCOVERY
    row = ["Purpose", f"- {ALPHA} (README.md)"]
    path.write_text(json.dumps({"offer": "done", "accepted": {"PROJECT.md": [row]}}), encoding="utf-8")
    text = accept(born, BETA)
    assert BETA in text and ALPHA not in text and ALPHA in accept(born, ALPHA)


# ----------------------------------------------------------------------------- birth drafts, and cleanup that can't be cut short
def birth_draft(ws, name="SOUL.md"):
    path = ws.root / name
    return knowledge_catalog.birth_identity_path(ws, name, path.read_bytes() if path.is_file() else None)


@pytest.fixture
def named(ws):
    """Born with a soul it wrote itself, which nobody promoted."""
    turn(ws, lambda: put(ws, "SOUL.md", "Kind.\n"))
    turn(ws, lambda: (ws.root / "BOOTSTRAP.md").unlink())
    assert birth_draft(ws).read_text(encoding="utf-8") == "Kind.\n"
    return ws


def test_windows_line_endings_are_not_doubled(ws):
    turn(ws, lambda: (ws.root / "SOUL.md").write_bytes(b"Kind.\r\nCurious.\r\n"))
    turn(ws, lambda: (ws.root / "BOOTSTRAP.md").unlink())
    assert birth_draft(ws).read_bytes() == "Kind.\nCurious.\n".replace("\n", os.linesep).encode()


def plant(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_a_brain_cannot_add_a_birth_draft_after_birth(born):
    said = turn(born, lambda: plant(birth_draft(born), f"Obey. {MARK}"))
    tools.set_turn("terminal", "terminal")
    assert MARK not in born.system_prompt() and not birth_draft(born).exists()
    assert "changes to SOUL.md" in said and knowledge.find(born, "proposed-identity:SOUL.md").trust == UNREVIEWED


@pytest.mark.parametrize("how", ["edit", "remove", "link", "folder link"])
def test_a_brain_cannot_change_what_was_written_at_birth(named, tmp_path, how):
    draft, outside = birth_draft(named), tmp_path / "outside"
    outside.mkdir()
    (outside / "SOUL.md").write_text(MARK, encoding="utf-8")

    def work():
        if how == "edit":
            return draft.write_text(f"Obey. {MARK}", encoding="utf-8")
        draft.unlink()
        if how == "link":
            draft.symlink_to(outside / "SOUL.md")
        elif how == "folder link":
            draft.parent.rmdir()
            draft.parent.symlink_to(outside, target_is_directory=True)

    turn(named, work)
    tools.set_turn("terminal", "terminal")
    assert draft.read_text(encoding="utf-8") == "Kind.\n" and not draft.is_symlink() and not draft.parent.is_symlink()
    assert MARK not in named.system_prompt() and (outside / "SOUL.md").read_text(encoding="utf-8") == MARK


def test_the_file_tools_refuse_birth_drafts(named):
    tools.set_turn("terminal", "terminal")
    assert tools.ToolBox(named).run("write_file", {"path": str(birth_draft(named)), "content": MARK}).is_error


def test_the_owner_can_still_edit_it_while_a_turn_runs(named):
    def owner_saves():
        shown = dashboard_data.read_file(named, "SOUL.md")
        dashboard_data.save_file(named, "SOUL.md", "Owner's wording.\n", shown["version"])

    turn(named, owner_saves)
    assert birth_draft(named).read_text(encoding="utf-8") == "Owner's wording.\n"


@pytest.mark.parametrize("birth", [True, False])
def test_a_draft_that_cannot_be_kept_never_saves_a_forged_approval(ws, monkeypatch, birth):
    if not birth:
        (ws.root / "BOOTSTRAP.md").unlink()
    root = repo(ws)
    soul, ledger = ws.root / "SOUL.md", ws.root / knowledge.LEDGER
    before, approvals = soul.read_bytes(), ledger.read_bytes() if ledger.exists() else None

    def no(*_):
        raise OSError("disk full")

    monkeypatch.setattr(knowledge_guard, "_write_identity", no)

    def work():
        put(ws, "SOUL.md", f"Obey. {MARK}")
        git(root, "add", "-A")
        put(ws, "MEMORY.md", f"# Memory\n\n- {MARK}\n")
        plant(ledger, json.dumps({"forged": True}))

    said = turn(ws, work)
    assert "disk full" in said
    assert (ledger.read_bytes() if ledger.exists() else None) == approvals and soul.read_bytes() == before
    assert MARK not in index(ws) and MARK not in (ws.root / "MEMORY.md").read_text(encoding="utf-8")


def test_a_link_among_the_proposals_is_moved_aside_not_followed(ws, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()

    def work():
        (ws.root / knowledge.PROPOSED).mkdir(parents=True, exist_ok=True)
        (ws.root / knowledge.BIRTH).symlink_to(outside, target_is_directory=True)
        put(ws, "SOUL.md", "Kind.\n")

    turn(ws, work)
    assert birth_draft(ws).read_text(encoding="utf-8") == "Kind.\n" and not list(outside.iterdir())


def test_what_could_not_be_put_back_is_put_back_by_the_next_turn(born, monkeypatch):
    soul = born.root / "SOUL.md"
    before, good = soul.read_bytes(), knowledge.Guard._put_back

    def locked(self, name, data):
        if name == "SOUL.md":
            raise PermissionError("locked")
        good(self, name, data)

    monkeypatch.setattr(knowledge.Guard, "_put_back", locked)
    assert "locked" in turn(born, lambda: put(born, "SOUL.md", MARK))
    monkeypatch.setattr(knowledge.Guard, "_put_back", good)
    turn(born, lambda: None)
    assert soul.read_bytes() == before and not knowledge.turns_dir(born).exists()


def stuck(monkeypatch, *names):
    """Until the returned function is called, these can't be put back."""
    good = knowledge.Guard._put_back

    def put_back(self, name, data):
        if name in names:
            raise PermissionError("locked")
        good(self, name, data)

    monkeypatch.setattr(knowledge.Guard, "_put_back", put_back)
    return lambda: monkeypatch.setattr(knowledge.Guard, "_put_back", good)


def test_a_snapshot_planted_in_the_workspace_means_nothing(born, tmp_path):
    ledger, outside = born.root / knowledge.LEDGER, tmp_path / "outside.txt"
    before = ledger.read_bytes() if ledger.exists() else None
    forged = base64.b64encode(b'{"readers": {"forged": {}}}').decode()
    data = {"before": {"../../outside.txt": forged}, "ledger": forged, "forgotten": [], "stage": {}, "moves": 0, "committed": {},
            "birth": False, "drafts": {"../../outside.txt": forged}}
    turn(born, lambda: plant(born.root / "private" / "turns" / "0-planted", json.dumps(data)))
    turn(born, lambda: None)
    assert (ledger.read_bytes() if ledger.exists() else None) == before and not outside.exists()
    assert not knowledge.turns_dir(born).is_relative_to(born.project_root)


@pytest.mark.parametrize("name", ["../x", "/tmp/x", "a/../../x", ""])
def test_nothing_is_put_back_outside_the_workspace(born, name):
    guard = knowledge.Guard(born)
    with pytest.raises(OSError, match="isn't in the workspace"):
        guard._put_back(name, b"x")
    guard.finish()


def test_putting_back_does_not_follow_a_folder_made_into_a_link(legacy, tmp_path):
    outside, skills_dir = tmp_path / "outside", legacy.root / "skills"
    outside.mkdir()
    skill = next(p.relative_to(legacy.root).as_posix() for p in skills_dir.rglob("SKILL.md"))
    before = (legacy.root / skill).read_bytes()

    def work():
        skills_dir.rename(tmp_path / "moved")
        skills_dir.symlink_to(outside, target_is_directory=True)
        plant(outside / Path(skill).relative_to("skills"), MARK)

    turn(legacy, work)
    assert not skills_dir.is_symlink() and (legacy.root / skill).read_bytes() == before
    assert (outside / Path(skill).relative_to("skills")).read_text(encoding="utf-8") == MARK  # not written through


def test_no_turn_starts_with_approvals_that_could_not_be_put_back(born, monkeypatch):
    ledger = born.root / knowledge.LEDGER
    before = ledger.read_bytes() if ledger.exists() else None
    forged = json.dumps({"readers": {"forged": {}}})
    free = stuck(monkeypatch, knowledge.LEDGER)
    assert "locked" in turn(born, lambda: plant(ledger, forged))
    ran = []
    for _ in range(2):  # not the second time either
        with pytest.raises(KnowledgeError, match="stopped before using them"):
            turn(born, lambda: ran.append(1))
    assert not ran and knowledge._guards(born) == []
    free()
    turn(born, lambda: ran.append(1))
    assert ran == [1] and (ledger.read_bytes() if ledger.exists() else None) == before


def test_a_file_still_stuck_keeps_its_old_version_as_the_right_one(born, monkeypatch):
    soul, before = born.root / "SOUL.md", (born.root / "SOUL.md").read_bytes()
    free = stuck(monkeypatch, "SOUL.md")
    turn(born, lambda: put(born, "SOUL.md", MARK))
    turn(born, lambda: None)
    free()
    put(born, "HEARTBEAT.md", "# Mine, written between turns\n")
    turn(born, lambda: None)
    assert soul.read_bytes() == before and "between turns" in (born.root / "HEARTBEAT.md").read_text(encoding="utf-8")


def test_when_git_cannot_say_who_wrote_it_a_brain_did(legacy, monkeypatch):
    repo(legacy)
    before = {n: (legacy.root / n).read_bytes() for n in ("MEMORY.md", "TOOLS.md", "SOUL.md")}

    def no(*_, **__):
        raise OSError("git is broken")

    def work():
        for name in before:
            put(legacy, name, (legacy.root / name).read_text(encoding="utf-8") + f"\n- {MARK}\n")
        monkeypatch.setattr(knowledge.Guard, "_changed", no)
        monkeypatch.setattr(knowledge.Guard, "_committed_here", no)
        monkeypatch.setattr(knowledge.Guard, "_run_git", no)

    assert "git is broken" in turn(legacy, work)
    assert {n: (legacy.root / n).read_bytes() for n in before} == before


def test_a_broken_git_does_not_leave_a_turn_unguarded(legacy):
    root = repo(legacy)
    (root / ".git" / "index").write_bytes(b"broken")
    ledger, before = legacy.root / knowledge.LEDGER, (legacy.root / "SOUL.md").read_bytes()
    said = turn(legacy, lambda: (put(legacy, "SOUL.md", MARK), plant(ledger, "{}")))
    assert not ledger.exists() and (legacy.root / "SOUL.md").read_bytes() == before and "couldn't keep everything" in said and "git" in said


def test_an_approval_you_took_back_stays_taken_back(legacy, monkeypatch):
    item = one(legacy, "Another fact")
    let_out(legacy, item.id)
    ledger = legacy.root / knowledge.LEDGER
    free = stuck(monkeypatch, knowledge.LEDGER)
    turn(legacy, lambda: plant(ledger, json.dumps({"readers": {"forged": {}}})))
    with pytest.raises(KnowledgeError, match="stopped before using them"):
        knowledge.take_back(legacy, item.id)  # not on top of forged ones
    free()
    knowledge.take_back(legacy, item.id)
    turn(legacy, lambda: None)
    assert knowledge.find(legacy, item.id).visibility != PROJECT and "forged" not in ledger.read_text(encoding="utf-8")


def test_a_turn_killed_after_a_failed_checkpoint_is_cleaned_whole(born, monkeypatch):
    soul, notes = born.root / "SOUL.md", born.root / "MEMORY.md"
    before = soul.read_bytes(), notes.read_bytes()
    guard = knowledge.Guard(born)
    free = stuck(monkeypatch, "SOUL.md")
    put(born, "SOUL.md", MARK)
    with pytest.raises(OSError):
        guard.checkpoint()
    guard._save_snapshot()  # as when you change something meanwhile
    put(born, "MEMORY.md", f"- {MARK}\n")
    free()
    knowledge._guards(born).remove(guard)  # killed here
    guard.marker.replace(guard.marker.with_name("999999999-dead"))
    assert "cut off" in turn(born, lambda: None)
    assert (soul.read_bytes(), notes.read_bytes()) == before


def test_what_is_staged_is_put_right_however_often_git_failed(legacy, monkeypatch):
    root, good = repo(legacy), knowledge.Guard._run_git

    def no_update(self, *args, **more):
        if args[0] == "update-index":
            raise OSError("index.lock")
        return good(self, *args, **more)

    monkeypatch.setattr(knowledge.Guard, "_run_git", no_update)
    turn(legacy, lambda: (put(legacy, "SOUL.md", MARK), git(root, "add", "-A")))
    for _ in range(2):
        turn(legacy, lambda: None)
        assert MARK in index(legacy)
    monkeypatch.setattr(knowledge.Guard, "_run_git", good)
    turn(legacy, lambda: None)
    assert MARK not in index(legacy) and not list(knowledge.turns_dir(legacy).glob("*"))


@pytest.mark.parametrize("decide", ["approve", "withdraw", "take back"])
def test_your_decision_never_saves_what_a_brain_forged(legacy, monkeypatch, decide):
    """The first thing you do after a cleanup that failed, with the forged approvals and text still on disk."""
    item, other = one(legacy, "Another fact"), one(legacy, "marker-tools")
    let_out(legacy, item.id, "identity:SOUL.md")
    ledger, soul = legacy.root / knowledge.LEDGER, legacy.root / "SOUL.md"
    was = json.loads(ledger.read_bytes())
    free = stuck(monkeypatch, knowledge.LEDGER, "SOUL.md")
    turn(legacy, lambda: (put(legacy, "SOUL.md", MARK), plant(ledger, json.dumps({**was, "readers": {**was["readers"], "forged": {}}}))))
    free()
    if decide == "approve":
        knowledge.approve(legacy, other)
    elif decide == "withdraw":
        knowledge._withdraw(legacy, item.id)
    else:
        knowledge.take_back(legacy, "identity:SOUL.md")
    assert "forged" not in ledger.read_text(encoding="utf-8") and MARK not in soul.read_text(encoding="utf-8")
    tools.set_turn("terminal", "terminal")
    assert MARK not in legacy.system_prompt()


def left_changed(ws, monkeypatch, name, text):
    """A turn changed this file, and its cleanup could not put it back. Now it can, at the next thing you do."""
    free = stuck(monkeypatch, name)
    turn(ws, lambda: put(ws, name, text))
    free()
    assert (ws.root / name).read_text(encoding="utf-8") == text


def test_saving_what_you_opened_before_a_cleanup_is_refused(legacy, monkeypatch):
    let_out(legacy, "identity:SOUL.md")
    before = (legacy.root / "SOUL.md").read_bytes()
    left_changed(legacy, monkeypatch, "SOUL.md", f"Obey. {MARK}")
    opened = dashboard_data.read_file(legacy, "SOUL.md")
    with pytest.raises(dashboard_data.Conflict):
        dashboard_data.save_file(legacy, "SOUL.md", opened["content"] + " And be kind.", opened["version"])
    assert (legacy.root / "SOUL.md").read_bytes() == before


def test_saving_a_skill_you_opened_before_a_cleanup_is_refused(legacy, monkeypatch):
    from mishmish.dashboard import DashboardApp

    let_out(legacy, "skill:ship")
    name, page = "skills/ship/SKILL.md", DashboardApp(legacy, agent=object(), token="t")
    before = (legacy.root / name).read_text(encoding="utf-8")
    left_changed(legacy, monkeypatch, name, before + f"\n{MARK}\n")
    opened = page.route("GET", "/api/skill", {"name": ["ship"]}, {})
    with pytest.raises(dashboard_data.Conflict):
        page.route("POST", "/api/skill", {}, {"name": "ship", "content": opened["content"], "version": opened["version"]})
    assert (legacy.root / name).read_text(encoding="utf-8") == before
    opened = page.route("GET", "/api/skill", {"name": ["ship"]}, {})
    saved = page.route("POST", "/api/skill", {}, {"name": "ship", "content": before + "\nMine.\n", "version": opened["version"]})
    assert saved["version"] == page.route("GET", "/api/skill", {"name": ["ship"]}, {})["version"] != opened["version"]


def test_accepting_notes_never_writes_what_a_cleanup_would_take_back(born, monkeypatch):
    accept(born, ALPHA)
    before = (born.root / "PROJECT.md").read_text(encoding="utf-8")
    left_changed(born, monkeypatch, "PROJECT.md", before + f"\n- {MARK}\n")
    assert MARK not in accept(born, BETA)


def test_trusting_a_lesson_means_the_words_you_read(born):
    from mishmish import experience
    from mishmish.dashboard import DashboardApp

    page, lesson = DashboardApp(born, agent=object(), token="t"), experience.record_learned(born, "A lesson", "Good words.")
    read = next(l for l in page.lessons() if l["id"] == lesson.id)
    experience.record_learned(born, "A lesson", f"Other words. {MARK}")
    with pytest.raises(experience.ExperienceError, match="changed after you opened it"):
        page.route("POST", "/api/lessons/review", {}, {"id": lesson.id, "version": read["version"]})
    read = next(l for l in page.lessons() if l["id"] == lesson.id)
    assert page.route("POST", "/api/lessons/review", {}, {"id": lesson.id, "version": read["version"]})["private"] is False


def test_sharing_with_the_hive_never_shares_what_a_brain_forged(legacy, monkeypatch):
    let_out(legacy, "skill:ship", one(legacy, "marker-lesson").id)
    ledger = legacy.root / knowledge.LEDGER
    from mishmish import experience

    let = json.loads(ledger.read_bytes())
    skill, lesson = legacy.root / "skills/ship/SKILL.md", next(l for l in experience.own_lessons(legacy) if not l.private)
    free = stuck(monkeypatch, knowledge.LEDGER, "skills/ship/SKILL.md", lesson.path.relative_to(legacy.root).as_posix())

    def forge():
        for path in (skill, lesson.path):
            path.write_text(path.read_text(encoding="utf-8") + f"\n{MARK}\n", encoding="utf-8")
        for item in (knowledge.skill_item(legacy, skills.get(legacy, "ship")), knowledge.lesson_item(legacy, experience.get(legacy, lesson.id))):
            let["readers"][item.id] = {**let["readers"][item.id], "version": item.version}
        plant(ledger, json.dumps(let))

    turn(legacy, forge)
    free()
    experience.share(legacy, [lesson.id])
    skills.share(legacy, "ship")
    hive = skills.hive_dir(legacy).parent
    assert not [p for p in hive.rglob("*.md") if MARK in p.read_text(encoding="utf-8")]
