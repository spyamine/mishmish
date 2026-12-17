"""What the mishmish writes about you by itself never lands in a file git has or would take. Older files stay as they are and
are still read, once. Temporary repositories only."""

import json
import shutil
import subprocess

import pytest

from mishmish import chats, cli, dashboard_data, experience, gitsetup, history_review, learning, legume, privacy, tools
from mishmish.workspace import PRIVATE_PATTERNS, Workspace

from test_delegation import world  # noqa: F401  (a fixture)
from test_privacy_migration import git

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

MARK = "NEW-PRIVATE"
CLOSING = {"title": "t", "summary": f"{MARK}-summary", "next_steps": [f"{MARK}-step"], "memory": [f"{MARK}-fact"],
           "about_human": [f"{MARK}-trait"], "lessons": [{"title": f"{MARK}-lesson", "lesson": "x"}]}


@pytest.fixture
def old(ws):
    """The reported case: USER.md, PREFERENCES.md and today's note are all in git already."""
    git(ws.project_root, "init", "-q")
    (ws.root / ".gitignore").write_text("\n".join(PRIVATE_PATTERNS) + "\n", encoding="utf-8")
    (ws.root / "BOOTSTRAP.md").unlink()
    (ws.root / "USER.md").write_text("- **Name:** OLD-PERSON\n", encoding="utf-8")
    (ws.root / "PREFERENCES.md").write_text("# mine\n\n- Answer length: OLD-LONG [2026-01-01]\n- Tabs: OLD-TABS [2026-01-01]\n", encoding="utf-8")
    ws.daily_note_path().write_text("OLD-NOTE\n", encoding="utf-8")
    git(ws.project_root, "add", "-A")
    git(ws.project_root, "commit", "-qm", "with the mishmish")
    tools.set_turn("terminal", "terminal")
    return ws


def in_git(ws):
    """All that git has, would show, or would take at the next commit."""
    git(ws.project_root, "add", "-AN")  # only so that new files show in the diff
    return git(ws.project_root, "diff") + git(ws.project_root, "diff", "--cached")


def write_everything(ws):
    chats.carry_over(ws, CLOSING)
    learning.add_preference(ws, "Answer length", f"{MARK}-short")
    learning.add_preference(ws, "Editor", f"{MARK}-vim")
    legume._note(ws, {"text": f"{MARK}-note"})


WRITTEN = [f"{MARK}-{x}" for x in ("summary", "step", "fact", "trait", "short", "vim", "note")]


# ----------------------------------------------------------------------------- the reported case
def test_nothing_new_shows_up_in_git(old):
    before = {name: (old.root / name).read_bytes() for name in ("USER.md", "PREFERENCES.md")} | {"note": old.daily_note_path().read_bytes()}
    index, head = git(old.project_root, "ls-files", "-s"), git(old.project_root, "rev-parse", "HEAD")
    write_everything(old)
    assert git(old.project_root, "diff") == "" and git(old.project_root, "ls-files", "-s") == index
    assert git(old.project_root, "rev-parse", "HEAD") == head
    assert before == {name: (old.root / name).read_bytes() for name in ("USER.md", "PREFERENCES.md")} | {"note": old.daily_note_path().read_bytes()}
    assert MARK not in in_git(old)


def test_old_and_new_are_both_read_once(old):
    write_everything(old)
    prompt = old.system_prompt("terminal")
    for text in ("OLD-PERSON", "OLD-NOTE", "OLD-TABS", *WRITTEN):
        assert prompt.count(text) == 1, text
    assert "OLD-LONG" not in prompt  # the newer detail took its place
    assert f"{MARK}-trait" in legume.system_prompt(old, "terminal") and "OLD-PERSON" in legume.system_prompt(old, "terminal")
    tools.set_turn("telegram", "telegram--100", None, 8, False)
    assert MARK not in old.system_prompt("telegram") + legume.system_prompt(old, "telegram")


def test_a_brain_is_told_where_new_notes_go(old):
    prompt = old.system_prompt("terminal")
    note = old.daily_note_path().name
    assert f"todays_daily_note: private/added/memory/{note}" in prompt and "private/added/USER.md" in prompt


def test_text_repeated_in_both_places_is_read_once(old):
    path = privacy.place(old, "USER.md")
    path.write_text("- **Name:** OLD-PERSON\n\nNEW-LINE\n", encoding="utf-8")
    prompt = old.system_prompt("terminal")
    assert prompt.count("OLD-PERSON") == 1 and prompt.count("NEW-LINE") == 1


def test_forgetting_works_on_an_old_preference_too(old):
    assert learning.forget_preference(old, "tabs")
    assert [p.trait for p in learning.preferences(old)] == ["Answer length"] and "OLD-TABS" not in old.system_prompt("terminal")
    assert learning.add_preference(old, "Tabs", f"{MARK}-again")
    assert {p.trait: p.detail for p in learning.preferences(old)}["Tabs"] == f"{MARK}-again"
    assert git(old.project_root, "diff") == ""


# ----------------------------------------------------------------------------- how it is checked
def test_an_ignored_file_that_git_already_has_is_not_private(old):
    with (old.root / ".gitignore").open("a", encoding="utf-8") as handle:
        handle.write("USER.md\nPREFERENCES.md\nmemory/\n")
    git(old.project_root, "commit", "-qam", "ignored, and still tracked")
    write_everything(old)
    assert git(old.project_root, "diff") == ""


def test_a_file_git_does_not_have_yet_but_would_take_is_not_private(old):
    git(old.project_root, "rm", "-rq", "--cached", ".mishmish/USER.md", ".mishmish/PREFERENCES.md", ".mishmish/memory")
    write_everything(old)
    git(old.project_root, "add", "-A")
    assert MARK not in git(old.project_root, "diff", "--cached")


def test_new_workspaces_keep_the_usual_places(ws):
    git(ws.project_root, "init", "-q")
    for name in ("USER.md", "PREFERENCES.md", "memory/2026-12-17.md"):
        assert privacy.place(ws, name) == ws.root / name
    write_everything(ws)
    assert not (ws.root / "private" / "added").exists() and MARK not in in_git(ws)


def test_an_older_one_without_git_is_ready_for_the_day_it_gets_it(ws):
    (ws.root / ".gitignore").write_text("credentials.json\n", encoding="utf-8")
    write_everything(ws)
    git(ws.project_root, "init", "-q")
    assert MARK not in in_git(ws)


@pytest.mark.parametrize("break_it", ["tracked", "rule", "link", "git"])
def test_with_no_private_place_nothing_is_written(old, monkeypatch, tmp_path, break_it):
    if break_it == "tracked":
        for name in ("USER.md", "PREFERENCES.md", f"memory/{old.daily_note_path().name}"):
            path = old.root / "private" / "added" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n", encoding="utf-8")
        git(old.project_root, "add", "-f", ".mishmish/private")
    elif break_it == "rule":
        with (old.root / ".gitignore").open("a", encoding="utf-8") as handle:
            handle.write("!private/\n")
    elif break_it == "link":
        (tmp_path / "elsewhere").mkdir()
        (old.root / "private").symlink_to(tmp_path / "elsewhere")
    else:
        monkeypatch.setattr(gitsetup, "_git", lambda root, *a: subprocess.CompletedProcess(a, 128, "", "dubious ownership"))
    with pytest.raises(chats.ChatError, match="private"):
        chats.carry_over(old, CLOSING)
    with pytest.raises(privacy.NotPrivate):
        learning.add_preference(old, "Editor", f"{MARK}-vim")
    learned = learning.save(old, f"## Preferences\n- Editor: {MARK}-vim\n")
    assert not learned.preferences and "private" in learning.announcement(old, learned)
    monkeypatch.undo()
    assert MARK not in in_git(old) and MARK not in "".join(p.read_text(errors="replace") for p in tmp_path.rglob("*") if p.is_file())


def test_a_private_lesson_is_not_written_where_git_would_take_it(old):
    with (old.root / ".gitignore").open("a", encoding="utf-8") as handle:
        handle.write("!experience/private/\n")
    with pytest.raises(experience.ExperienceError):
        experience.record_learned(old, f"{MARK}-lesson", "x")
    assert MARK not in in_git(old)


def test_suggestions_waiting_for_you_stay_here_too(old):
    (old.root / ".gitignore").write_text("credentials.json\n", encoding="utf-8")
    old.ensure_private_patterns()
    assert gitsetup.is_ignored(old.project_root, ".mishmish/history-suggestions.json")
    history_review.save_selected(old, [{"type": "preference", "title": "Editor", "body": f"{MARK}-vim"}], [0])
    assert MARK not in in_git(old)


# ----------------------------------------------------------------------------- what a brain writes with its own tools
def test_the_file_tools_point_to_the_private_place(old):
    box = tools.ToolBox(old)
    for args in ({"path": "USER.md", "content": MARK}, {"path": str(old.root / "USER.md"), "content": MARK, "append": True}):
        result = box.run("write_file", args)
        assert result.is_error and "private/added/USER.md" in result.content
    assert box.run("edit_file", {"path": "USER.md", "old_text": "OLD-PERSON", "new_text": MARK}).is_error
    assert not box.run("write_file", {"path": "private/added/USER.md", "content": MARK}).is_error
    assert git(old.project_root, "diff") == ""


def test_what_a_brain_writes_past_them_is_moved_after_the_turn(world, old):
    agent, main, _, _ = world
    note = old.daily_note_path()
    original = {p: p.read_bytes() for p in (old.root / "USER.md", note)}

    def writes(prompt, state, channel, emit):  # as Claude Code or Codex would, without asking us
        with (old.root / "USER.md").open("a", encoding="utf-8") as handle:
            handle.write(f"- likes {MARK}-tea\n")
        note.write_text(f"OLD-NOTE\n- {MARK}-did\n", encoding="utf-8")
        (old.root / "memory" / "plan.md").write_text(f"{MARK}-plan\n", encoding="utf-8")
        return "ok"

    main.run_turn = writes
    events = []
    agent.run("remember I like tea", on_event=events.append)
    assert {p: p.read_bytes() for p in original} == original and MARK not in in_git(old)
    prompt = old.system_prompt("terminal")
    assert prompt.count(f"{MARK}-tea") == 1 and prompt.count(f"{MARK}-did") == 1
    assert (old.root / "private" / "added" / "memory" / "plan.md").read_text(encoding="utf-8") == f"{MARK}-plan\n"
    assert any("private/added/USER.md" in str(e.data.get("text")) for e in events)
    assert any(f"{MARK}-tea" in p.read_text(encoding="utf-8") for p in (old.root / "private" / "backups").rglob("USER.md"))


def test_what_git_itself_brought_is_left_alone(world, old):
    agent, main, _, _ = world

    def pulls(prompt, state, channel, emit):
        (old.root / "USER.md").write_text("from a colleague's commit\n", encoding="utf-8")
        git(old.project_root, "commit", "-qam", "theirs")
        return "ok"

    main.run_turn = pulls
    agent.run("git pull please")
    assert (old.root / "USER.md").read_text(encoding="utf-8") == "from a colleague's commit\n"
    assert not (old.root / "private" / "added" / "USER.md").exists()


# ----------------------------------------------------------------------------- moving the old files, and back
def test_moving_and_going_back_keep_what_was_learned_since(old, capsys):
    write_everything(old)
    assert cli.main(["--home", str(old.root), "privacy"]) == 0 and "private/added/" in capsys.readouterr().out
    for name in ("USER.md", "PREFERENCES.md", "memory"):
        privacy.copy(old, name)
        privacy.use(old, name)
    learning.add_preference(old, "Answer length", f"{MARK}-shortest")
    prompt = old.system_prompt("terminal")
    for text in ("OLD-PERSON", "OLD-NOTE", "OLD-TABS", f"{MARK}-shortest", f"{MARK}-trait", f"{MARK}-note"):
        assert prompt.count(text) == 1, text
    for name in ("USER.md", "PREFERENCES.md", "memory"):
        privacy.restore(old, name)
    again = old.system_prompt("terminal")
    for text in ("OLD-PERSON", "OLD-NOTE", "OLD-TABS", f"{MARK}-shortest", f"{MARK}-trait", f"{MARK}-note"):
        assert again.count(text) == 1, text
    assert git(old.project_root, "diff", "--name-only").split() == [".mishmish/.gitignore"] and MARK not in in_git(old)


def test_the_page_shows_both_and_saves_new_notes_in_private(old):
    write_everything(old)
    rows = {row["name"]: row for row in dashboard_data.list_files(old)}
    assert {"USER.md", "private/added/USER.md", "private/added/PREFERENCES.md"} <= set(rows) and rows["private/added/USER.md"]["editable"]
    assert f"{MARK}-trait" in dashboard_data.read_file(old, "private/added/USER.md")["content"]
    assert dashboard_data.read_file(old, "USER.md")["in_git"] and not dashboard_data.read_file(old, "private/added/USER.md")["in_git"]
    dashboard_data.save_file(old, "memory/2026-02-02.md", f"{MARK}-typed")
    assert dashboard_data.read_file(old, "memory/2026-02-02.md")["content"] == f"{MARK}-typed"
    assert "memory/2026-02-02.md" in {row["name"] for row in dashboard_data.list_files(old)}
    assert MARK not in in_git(old)


def test_a_clone_gets_the_old_text_and_none_of_the_new(old, tmp_path):
    write_everything(old)
    git(old.project_root, "add", "-A")
    git(old.project_root, "commit", "-qm", "x", "--allow-empty")
    git(tmp_path.parent, "clone", "-q", str(old.project_root), str(tmp_path / "clone"))
    prompt = Workspace.load(tmp_path / "clone" / ".mishmish").system_prompt("terminal")
    assert "OLD-PERSON" in prompt and MARK not in prompt


def test_text_a_brain_wrote_and_staged_is_not_taken_for_gits(world, old):
    agent, main, _, _ = world
    path = (old.root / "USER.md").relative_to(old.project_root).as_posix()
    entry = git(old.project_root, "ls-files", "--stage", "--", path)

    def stages(prompt, state, channel, emit):
        with (old.root / "USER.md").open("a", encoding="utf-8") as handle:
            handle.write(f"- likes {MARK}-tea\n")
        git(old.project_root, "add", "-A")
        return "ok"

    main.run_turn = stages
    agent.run("hi")
    assert MARK not in (old.root / "USER.md").read_text(encoding="utf-8") and f"{MARK}-tea" in old.system_prompt("terminal")
    assert git(old.project_root, "ls-files", "--stage", "--", path) == entry


def test_only_files_about_you_have_a_second_part(old):
    folder = old.root / "private" / "added"
    folder.mkdir(parents=True)
    (folder / "MEMORY.md").write_text(MARK, encoding="utf-8")
    tools.set_turn("telegram", "telegram--100", None, 8, False)
    assert MARK not in legume.system_prompt(old, "telegram") + old.system_prompt("telegram")


def test_legume_mode_gets_the_newest_of_what_was_added(old):
    privacy.place(old, "USER.md").write_text("x" * 3000 + f"\n\n{MARK}-newest\n", encoding="utf-8")
    assert f"{MARK}-newest" in legume.system_prompt(old, "terminal")


def test_when_git_stops_answering_you_are_warned(old, monkeypatch):
    """No answer isn't "nothing changed": the new notes may be in git's reach."""
    watch = privacy.Watch(old)
    (old.root / "USER.md").write_text(MARK, encoding="utf-8")
    real = privacy._ask_git

    def fails(root, *args, **more):
        if "diff" in args:
            raise OSError("index.lock")
        return real(root, *args, **more)

    monkeypatch.setattr(privacy, "_ask_git", fails)
    with pytest.raises(OSError):
        watch.finish()


def test_notes_a_brain_committed_itself_are_not_passed_over_in_silence(old):
    watch = privacy.Watch(old)
    (old.root / "USER.md").write_text(MARK, encoding="utf-8")
    git(old.project_root, "commit", "-qam", "by the brain")
    with pytest.raises(privacy.NotPrivate, match="USER.md.*before you push"):
        watch.finish()


def test_notes_that_came_with_a_pull_are_left_alone(old, tmp_path):
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(old.project_root), str(other))
    (other / old.root.name / "USER.md").write_text("from a colleague", encoding="utf-8")
    git(other, "commit", "-qam", "theirs")
    watch = privacy.Watch(old)
    git(old.project_root, "pull", "-q", str(other), "HEAD")
    assert watch.finish() == [] and (old.root / "USER.md").read_text(encoding="utf-8") == "from a colleague"
