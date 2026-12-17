"""What the mishmish works out by itself from your conversations stays on this computer until you have read and promoted it."""

import subprocess
import zipfile

import pytest

from conftest import as_owner, link
from mishmish import chats, cli, delegate, experience, learning, safety, skills, tools
from mishmish import dashboard_actions as actions
from mishmish.workspace import Workspace

from test_delegation import world  # noqa: F401  (a fixture)

REPLY = "## Lessons\n- [tip] Deploy through staging: the customer Acme insists on it\n\n## Say\nGot it."


@pytest.fixture(autouse=True)
def born(ws):
    (ws.root / "BOOTSTRAP.md").unlink(missing_ok=True)


def by_looking_back(ws):
    return learning.save(ws, REPLY).lessons[0]


def by_tool(ws):
    tools.set_turn("terminal", "terminal")
    result = tools.ToolBox(ws).run("record_lesson", {"title": "Deploy through staging", "lesson": "the customer Acme insists on it"})
    assert not result.is_error and "experience review" in result.content
    return experience.own_lessons(ws)[0]


def by_closing_a_chat(ws):
    tools.set_turn("terminal", "terminal")
    chats._new_chat(ws, {"summary": "s", "lessons": [{"title": "Deploy through staging", "lesson": "the customer Acme insists on it"}]})
    return experience.own_lessons(ws)[0]


WAYS = [by_looking_back, by_tool, by_closing_a_chat]


@pytest.mark.parametrize("learn", WAYS)
def test_it_is_private_and_travels_nowhere_until_you_promote_it(ws, tmp_path, learn):
    subprocess.run(["git", "init", "-q"], cwd=ws.project_root, check=True)
    lesson = learn(ws)
    assert lesson.private and experience.unreviewed(lesson) and lesson.path.parent == experience.private_dir(ws)

    def staged():
        subprocess.run(["git", "add", "-A"], cwd=ws.project_root, check=True)
        return subprocess.run(["git", "grep", "--cached", "-l", "Acme"], cwd=ws.project_root, capture_output=True, text=True).stdout

    def exported():
        with zipfile.ZipFile(experience.export(ws, tmp_path / "pack.zip")) as archive:
            return any("Acme" in archive.read(name).decode("utf-8") for name in archive.namelist())

    assert staged() == "" and not exported()
    assert experience.share(ws) == ([], []) and experience.share(ws, [lesson.id])[0] == []
    promoted = experience.review(ws, lesson.id)
    assert promoted.id == lesson.id and not promoted.private and not experience.unreviewed(promoted)
    assert "Acme" not in "".join(p.read_text(encoding="utf-8") for p in experience.private_dir(ws).glob("*.md"))
    assert staged() and exported() and experience.share(ws)[0] == [lesson.id]


@pytest.mark.parametrize("learn", WAYS)
def test_you_recall_it_as_a_hint_and_a_group_does_not(ws, learn):
    learn(ws)
    as_owner(ws)
    mine = experience.auto_recall(ws, "deploy through staging")
    assert "Acme" in mine and "not reviewed yet" in mine
    tools.set_turn("telegram", "telegram--100", None, 7, private=False)
    assert "Acme" not in experience.auto_recall(ws, "deploy through staging")


def test_lessons_from_the_projects_files_wait_too(ws):
    """The same prompt carries your preferences, and CLAUDE.local.md is nobody else's."""
    (ws.project_root / "CLAUDE.local.md").write_text("x", encoding="utf-8")
    from test_learning import SPEC, Scripted, factory

    learning.learn_from_docs(ws, SPEC, factory=factory(Scripted(REPLY)))
    assert [experience.unreviewed(lesson) for lesson in experience.own_lessons(ws)] == [True]


def test_what_you_already_have_stays_as_it_is(ws):
    mine = experience.record(ws, "Deploy through staging", "my own words")
    before = mine.path.read_text(encoding="utf-8")
    assert "review" not in before.split("---")[1]
    assert not learning.save(ws, REPLY).lessons  # known already
    again = experience.record_learned(ws, "Deploy through staging", "new words, from a private chat")
    assert mine.path.read_text(encoding="utf-8") == before and experience.unreviewed(again)
    experience.record_learned(ws, "Deploy through staging", "newer words")
    assert len(experience.own_lessons(ws)) == 2  # a suggestion is updated, not piled up
    kept = experience.review(ws, again.id)  # you promoted the new words, so they replace the old ones
    assert kept.id == mine.id and [(x.id, x.body, x.private) for x in experience.own_lessons(ws)] == [(mine.id, "newer words", False)]


def test_what_you_marked_private_is_never_offered_for_promotion(ws):
    experience.record(ws, "About me", "old", private=True)
    lesson = experience.record_learned(ws, "About me", "new")
    assert lesson.private and lesson.body == "new" and not experience.unreviewed(lesson)
    flagged = experience.record_learned(ws, "Also about me", "x", private=True)
    assert flagged.private and not experience.unreviewed(flagged)


def test_your_own_words_are_yours_even_if_it_had_suggested_the_same(ws):
    experience.record_learned(ws, "Use uv", "a guess")
    mine = experience.record(ws, "Use uv", "written by me")
    assert not mine.private and not experience.unreviewed(mine) and [x.body for x in experience.own_lessons(ws)] == ["written by me"]


def test_a_private_remark_never_replaces_a_lesson_you_promoted(ws):
    mine = experience.record(ws, "Use uv", "for everyone")
    experience.record_learned(ws, "Use uv", "only Sam wants this", private=True)
    assert experience.get(ws, mine.id).body == "for everyone" and not experience.get(ws, mine.id).private
    assert len(experience.own_lessons(ws)) == 2


def test_a_file_waiting_for_review_is_private_whatever_else_it_says(ws):
    path = by_looking_back(ws).path
    path.write_text(path.read_text(encoding="utf-8").replace("private: true\n", ""), encoding="utf-8")
    [lesson] = experience.own_lessons(ws)
    assert lesson.private and experience.is_private_file(path) and experience.share(ws) == ([], [])


def test_it_cannot_become_a_skill_or_steer_a_helper_first(ws):
    for n in range(4):
        experience.record_learned(ws, f"Migrations step {n}", "for Acme")
    assert delegate.suggest_skill(ws) is None and "Acme" not in delegate.build_brief(ws, "migrations step")


def test_a_group_is_never_shown_lessons_as_a_skill_to_save(world, ws):
    agent, _, _, _ = world
    link(ws)
    for n in range(4):
        experience.record(ws, f"Migrations step {n}", "for Acme", private=True)
    asked = []
    agent.delegate("claude_code", "x", "telegram--100", "telegram", approver=lambda r: asked.append(r.detail) or safety.ALLOW,
                   person=7, private=False)
    assert not any("Acme" in text for text in asked) and skills.all_skills(ws) == []


def test_you_are_told_and_can_review_it_anywhere(ws, capsys):
    found = learning.save(ws, REPLY)
    assert "mishmish experience review" in learning.announcement(ws, found) and "mishmish experience review" in learning.summary(found)
    assert any(item["tab"] == "experience" and "1 lesson" in item["text"] for item in actions.attention(ws))
    run = lambda *args: cli.main(["--home", str(ws.root), "experience", "review", *args])  # noqa: E731
    assert run() == 0
    shown = capsys.readouterr().out
    assert "Acme" in shown and "travel" in shown
    assert run(found.lessons[0].id) == 0 and not experience.own_lessons(Workspace.load(ws.root))[0].private
