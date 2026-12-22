"""Skills, experience (lessons, recall, the hive) and growth levels."""

import zipfile

import pytest

from mishmish import experience as xp
from mishmish import knowledge, safety, skills, tools
from mishmish.tools import ToolBox
from mishmish.workspace import Workspace


@pytest.fixture(autouse=True)
def hive(tmp_path, monkeypatch):
    path = tmp_path / "hive"
    monkeypatch.setenv("MISHMISH_HIVE", str(path))
    return path


# ----------------------------------------------------------------------------- skills
def test_create_and_use_skill(ws):
    tools.set_turn("terminal")
    tb = ToolBox(ws)
    res = tb.run("create_skill", {"name": "Deploy Preview", "description": "Ship a preview build to staging",
                                  "instructions": "## Steps\n1. run ./deploy.sh"})
    assert not res.is_error, res.content
    assert not (ws.root / "skills/deploy-preview").exists()  # a proposal: out of git, and unused until you looked at it
    (ws.root / "private/proposed/skills/deploy-preview/deploy.sh").write_text("echo hi", encoding="utf-8")
    assert "Ship a preview build" not in ws.system_prompt() and tb.run("use_skill", {"name": "deploy-preview"}).is_error
    shown = knowledge.preview(ws, ["proposed-skill:deploy-preview"])
    knowledge.promote(ws, ["proposed-skill:deploy-preview"], shown["code"])
    assert "deploy-preview: Ship a preview build" in ws.system_prompt()
    out = tb.run("use_skill", {"name": "deploy-preview"}).content
    assert "run ./deploy.sh" in out and "deploy.sh" in out.split("[files in this skill:")[1]


def test_skill_name_must_be_sane(ws):
    with pytest.raises(skills.SkillError):
        skills.create(ws, "!!!", "x")
    assert ToolBox(ws).run("use_skill", {"name": "nope"}).is_error


def test_install_from_another_mishmish_and_share_to_hive(ws, tmp_path, hive):
    other = Workspace.create(tmp_path / "other" / ".mishmish")
    skills.create(other, "release", "Cut a release")
    assert skills.install(ws, str(other.root)) == ["release"]
    with pytest.raises(skills.SkillError):
        skills.install(ws, str(other.root))  # already there
    assert skills.install(ws, str(other.root), overwrite=True) == ["release"]

    with pytest.raises(skills.SkillError, match="haven't let others"):
        skills.share(ws, "release")  # you can use what you installed, and looking at it comes before passing it on
    knowledge.promote(ws, ["skill:release"], knowledge.preview(ws, ["skill:release"])["code"])
    skills.share(ws, "release")
    assert (hive / "skills/release/SKILL.md").is_file()
    skills.create(other, "lint", "Lint the code")
    skills.share(other, "lint")
    names = {s.name: s.source for s in skills.all_skills(ws)}
    assert names == {"release": "own", "lint": "hive"}  # own copy wins, hive fills in
    assert skills.install(ws, "lint") == ["lint"]  # install by hive name


def test_skill_with_secret_is_not_shared(ws):
    skills.create(ws, "deploy", "Deploy", "Use key sk-abcdefghijklmnopqrstuvwxyz123")
    with pytest.raises(skills.SkillError):
        skills.share(ws, "deploy")


# ----------------------------------------------------------------------------- lessons
def test_record_and_recall(ws):
    tools.set_turn("terminal")
    tb = ToolBox(ws)
    res = tb.run("record_lesson", {"title": "Run pytest through uv", "kind": "pitfall", "tags": ["pytest", "uv"],
                                   "lesson": "Plain pytest misses the deps; use `uv run pytest`."})
    assert not res.is_error and "earns XP then" in res.content  # once you accept it
    out = tb.run("recall_lessons", {"query": "the pytest suite fails to import"}).content
    assert "Run pytest through uv" in out
    assert xp.stats(ws)["uses"]  # recall is counted
    assert "experience/stats.json" in (ws.root / ".gitignore").read_text(encoding="utf-8")  # counts stay on this computer


def test_same_title_updates_instead_of_duplicating(ws):
    xp.record(ws, "Use uv", "first")
    xp.record(ws, "use UV", "second")
    lessons = xp.own_lessons(ws)
    assert len(lessons) == 1 and lessons[0].body == "second"


def test_secrets_are_refused(ws):
    with pytest.raises(xp.ExperienceError):
        xp.record(ws, "Deploy", "export API_KEY=abcdef123456")
    assert ToolBox(ws).run("record_lesson", {"title": "t", "lesson": "token: 123456:" + "a" * 35}).is_error


def test_auto_recall_adds_matching_lessons(ws):
    tools.set_turn("terminal")
    (ws.root / "BOOTSTRAP.md").unlink()
    xp.record(ws, "Docker builds need buildx", "Use docker buildx build on this machine.", tags=["docker"])
    out = xp.auto_recall(ws, "why does the docker build fail?")
    assert "<experience>" in out and "buildx" in out
    assert xp.auto_recall(ws, "hello there") == "hello there"
    ws.save_config({"experience": {"auto_recall": False}})
    assert xp.auto_recall(ws, "docker build") == "docker build"


def test_share_import_export_and_hive_recall(ws, tmp_path, hive):
    tools.set_turn("terminal")
    xp.record(ws, "Migrations run before tests", "Run make migrate first.", tags=["db"])
    xp.record(ws, "Sam's kid is named Lea", "Personal.", private=True)
    shared, _ = xp.share(ws)
    assert len(shared) == 1 and len(list((hive / "lessons").glob("*.md"))) == 1

    other = Workspace.create(tmp_path / "other" / ".mishmish")
    assert [l.title for _, l in xp.search(other, "migrations tests")] == ["Migrations run before tests"]

    zip_path = xp.export(ws, tmp_path / "pack")
    assert zip_path.suffix == ".zip"
    with zipfile.ZipFile(zip_path) as zf:
        assert all("Lea" not in zf.read(n).decode() for n in zf.namelist())
    third = Workspace.create(tmp_path / "third" / ".mishmish")
    assert xp.import_from(third, zip_path) == (1, [])
    assert xp.import_from(third, zip_path) == (0, [])  # already known
    assert xp.import_from(third, tmp_path / "other")[0] == 0


def test_growth_levels(ws):
    assert xp.xp(ws)["level"] == "Seed"
    for i in range(5):
        xp.record(ws, f"lesson {i}", "body")
    skills.create(ws, "s1", "d")
    g = xp.xp(ws)
    assert g["xp"] == 75 and g["level"] == "Sprout" and g["next_level"] == "Seedling"
    assert "Sprout" in ws.system_prompt()


def test_safety_for_growth_tools(ws):
    assert safety.needs_approval(ws, "recall_lessons", {}, "strict") is None
    assert safety.needs_approval(ws, "record_lesson", {}, "careful") is None
    assert safety.needs_approval(ws, "share_experience", {}, "careful")
