"""From one project to another: only what you looked at, only when you say so, and never what surrounds it."""

import json
import shutil
import threading
from pathlib import Path

import pytest

from mishmish import experience, homestore, knowledge, registry, sharing, skills, snapshot, tasks
from mishmish.cli import main
from mishmish.dashboard import DashboardApp
from mishmish.missions import Missions
from mishmish.work_service import WorkRequest
from mishmish.workspace import Workspace

LESSON = "Run the tests with uv run pytest."


def tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def everything(*roots) -> str:
    return "\n".join(name + data.decode("utf-8", "replace") for root in roots for name, data in tree(root).items())


@pytest.fixture
def pair(tmp_path, ws):
    made = []
    for name, marker in (("orchard", "MARKER-ORCHARD"), ("bakery", "MARKER-BAKERY")):
        each = Workspace.create(tmp_path / name / ".mishmish")
        (each.root / "USER.md").write_text(f"{marker} user\n", encoding="utf-8")
        experience.record(each, f"{marker} private", f"{marker} words", private=True)
        experience.record(each, f"{marker} other", f"{marker} not chosen")
        registry.seen(each)
        made.append(each)
    return made


def lesson(ws, title="Tests need uv", body=LESSON):
    return f"lesson:{experience.record(ws, title, body).id}"


def send(a, b, item, **more):
    to = b if isinstance(b, str) else registry.identity(b)
    return sharing.send(a, to, item, sharing.preview(a, to, item, **more)["code"], **more)


def arrived(ws, title="Tests need uv"):
    return [each for each in experience.own_lessons(ws) if each.title == title]


# ----------------------------------------------------------------------------- one lesson
def test_one_lesson_goes_over_and_nothing_else_does(pair):
    a, b = pair
    item, before = lesson(a), tree(b.root)
    a_before = tree(a.root)
    shown = sharing.preview(a, registry.identity(b), item)
    assert shown["text"] == LESSON and shown["to"]["title"] == "bakery" and shown["conflict"] is None
    assert tree(b.root) == before and "links" not in homestore.projects_book()  # looking, or saying no, changes nothing
    receipt = sharing.send(a, registry.identity(b), item, shown["code"])
    assert [(each.body, each.private, each.pending) for each in arrived(b)] == [(LESSON, True, True)]
    found = everything(b.root)
    assert "MARKER-ORCHARD" not in found and "orchard" not in found and str(a.project_root) not in found
    assert tree(a.root) == a_before
    assert "MARKER" not in json.dumps([shown, receipt, homestore.projects_book()]) and LESSON not in json.dumps(homestore.projects_book())
    assert set(tree(b.root)) - set(before) <= {f"experience/private/{arrived(b)[0].id}.md", knowledge.ORIGINS}


def test_it_waits_for_review_there_and_remembers_where_it_came_from(pair):
    a, b = pair
    receipt = send(a, b, lesson(a))
    new = arrived(b)[0]
    found = knowledge.find(b, f"lesson:{new.id}")
    assert found.trust == knowledge.UNREVIEWED and found.visibility == knowledge.OWNER and found.author == "import"
    assert found.origin == f"transfer {receipt['id']}"
    assert not knowledge.lesson_readable(b, new)
    knowledge.promote(b, [found.id], knowledge.preview(b, [found.id])["code"])
    assert knowledge.lesson_readable(b, arrived(b)[0])


def test_a_code_stands_for_one_text_one_place_and_one_time(pair, tmp_path):
    a, b = pair
    item, to = lesson(a), registry.identity(b)
    code = sharing.preview(a, to, item)["code"]
    before = tree(b.root)
    c = Workspace.create(tmp_path / "third" / ".mishmish")
    for attempt in (lambda: sharing.send(a, to, item, "0" * 10), lambda: sharing.send(a, to, item, code, text="Something else."),
                    lambda: sharing.send(a, registry.identity(c), item, code)):
        with pytest.raises(sharing.SharingError):
            attempt()
    assert tree(b.root) == before
    results = []

    def click():
        try:
            results.append(sharing.send(a, to, item, code))
        except sharing.SharingError as error:
            results.append(error)

    clicks = [threading.Thread(target=click) for _ in range(4)]
    [each.start() for each in clicks], [each.join() for each in clicks]
    assert sum(isinstance(each, dict) for each in results) == 1 and len(arrived(b)) == 1


def test_what_names_you_or_this_computer_is_taken_out(pair):
    a, b = pair
    item = lesson(a, "Tidy", f"Look in {a.project_root}/src and {Path.home()}/x, ask me@example.com. The orchard way.")
    shown = sharing.preview(a, registry.identity(b), item)
    assert str(a.project_root) not in shown["text"] and str(Path.home()) not in shown["text"] and "me@example.com" not in shown["text"]
    assert len(shown["removed"]) == 3 and shown["mentions"] == ["orchard"]
    mine = sharing.preview(a, registry.identity(b), item, title="Tidy up", text="My words. password: hunter2222")
    assert "hunter2222" not in mine["text"] and mine["title"] == "Tidy up"
    sharing.send(a, registry.identity(b), item, mine["code"], title="Tidy up", text="My words. password: hunter2222")
    assert "hunter2222" not in everything(b.root) and arrived(b, "Tidy up")


def test_only_what_you_let_others_read_can_go(pair):
    a, b = pair
    private = next(each for each in experience.own_lessons(a) if each.private)
    waits = experience.record_learned(a, "Found out", "By itself.")
    for item in (f"lesson:{private.id}", f"lesson:{waits.id}", "lesson:none", "fact:x", ""):
        with pytest.raises((sharing.SharingError, knowledge.KnowledgeError)):
            sharing.preview(a, registry.identity(b), item)
    offered = {each["id"] for each in sharing.view(a)["items"]}
    assert f"lesson:{private.id}" not in offered and f"lesson:{waits.id}" not in offered and offered


# ----------------------------------------------------------------------------- when something is there already
def test_a_lesson_with_that_name_is_never_overwritten_by_itself(pair):
    a, b = pair
    item, to = lesson(a), registry.identity(b)
    lesson(b, body="Bakery's own way.")
    shown = sharing.preview(a, to, item)
    assert shown["conflict"]["title"] == "Tests need uv" and shown["choices"] == ["both", "replace"]
    with pytest.raises(sharing.SharingError, match="Choose"):
        sharing.send(a, to, item, shown["code"])
    send(a, b, item, conflict="both")
    assert [each.body for each in arrived(b)] == ["Bakery's own way."] and arrived(b, "Tests need uv (2)")
    send(a, b, item, conflict="replace")
    assert sorted(each.body for each in arrived(b)) == ["Bakery's own way.", LESSON]  # until you review it there
    new = next(each for each in arrived(b) if each.pending)
    experience.review(b, new.id)
    assert [each.body for each in arrived(b)] == [LESSON]


def test_the_same_text_or_a_forgotten_one_is_not_sent(pair):
    a, b = pair
    item = lesson(a)
    there = lesson(b)
    with pytest.raises(sharing.SharingError, match="already"):
        send(a, b, item)
    knowledge.forget(b, there)
    with pytest.raises(sharing.SharingError, match="forget"):
        send(a, b, item)


# ----------------------------------------------------------------------------- links
def test_closing_a_link_stops_what_comes_and_explains_what_went(pair):
    a, b = pair
    first = lesson(a)
    send(a, b, first)
    said = sharing.set_link(a, registry.identity(b), False)
    assert "1 " in said and "stays" in said and len(arrived(b)) == 1
    second, before = lesson(a, "Another"), tree(b.root)
    with pytest.raises(sharing.SharingError, match="closed"):
        send(a, b, second)
    with pytest.raises(sharing.SharingError, match="closed"):
        sharing.assign(a, registry.identity(b), sharing.WorkOrder("Do it", "codex"), "0" * 10, "d" * 32)
    with pytest.raises(experience.ExperienceError, match="closed"):
        experience.import_from(b, a.root)
    assert tree(b.root) == before
    send(b, a, lesson(b, "Back"))  # the other way is a link of its own
    sharing.set_link(a, registry.identity(b), True)
    send(a, b, second)
    rows = sharing.view(a)["receipts"]
    assert {row["kind"] for row in rows} == {"lesson"} and all(row["there"] for row in rows if row["way"] == "sent")


def test_a_copy_of_either_project_has_no_links(pair, tmp_path):
    a, b = pair
    item = lesson(a)
    send(a, b, item)
    shutil.copytree(a.project_root, tmp_path / "copy")
    copy = Workspace(tmp_path / "copy" / ".mishmish")
    with pytest.raises(sharing.SharingError):
        sharing.preview(copy, registry.identity(b), item)
    shutil.rmtree(b.project_root)
    Workspace.create(b.root)
    with pytest.raises(sharing.SharingError):  # another project is at that place now
        sharing.preview(a, next(iter(homestore.projects_book()["links"])).split(">")[1], lesson(a, "New"))


def test_the_hive_is_one_more_destination(pair):
    a, b = pair
    item = lesson(a)
    shown = sharing.preview(a, sharing.HIVE, item)
    assert "Every project" in shown["after"]
    sharing.send(a, sharing.HIVE, item, shown["code"])
    assert [each.title for each in experience.hive_lessons(b)] == ["Tests need uv"]
    assert [row["kind"] for row in sharing.view(a)["receipts"]] == ["lesson"]
    sharing.set_link(a, sharing.HIVE, False)
    assert experience.share(a)[0] == [] and len(experience.hive_lessons(b)) == 1
    with pytest.raises(skills.SkillError, match="closed"):
        skills.create(a, "deploy", "How to deploy", "Steps.")
        skills.share(a, "deploy")
    sharing.set_link(a, sharing.HIVE, True)
    assert experience.share(a)[0]  # the old command goes on as before, and leaves a receipt
    assert len(sharing.view(a)["receipts"]) > 1


# ----------------------------------------------------------------------------- skills
def test_a_skill_waits_there_and_is_not_used_before_you_trust_it(pair):
    a, b = pair
    skills.create(a, "deploy", "How to deploy", "Run it.")
    (a.root / "skills/deploy/run.sh").write_text("echo hi\n", encoding="utf-8")
    knowledge.promote(a, ["skill:deploy"], knowledge.preview(a, ["skill:deploy"])["code"])
    shown = sharing.preview(a, registry.identity(b), "skill:deploy")
    assert "echo hi" in shown["text"] and shown["editable"] is False
    sharing.send(a, registry.identity(b), "skill:deploy", shown["code"])
    assert "deploy" not in [each.name for each in skills.usable(b)]
    found = knowledge.find(b, "proposed-skill:deploy")
    assert found.trust == knowledge.UNREVIEWED and not (b.root / "skills/deploy").exists()
    with pytest.raises(sharing.SharingError, match="waits"):
        sharing.preview(a, registry.identity(b), "skill:deploy")


def test_a_skill_with_a_secret_or_a_link_out_stays(pair, tmp_path):
    a, b = pair
    skills.create(a, "deploy", "How to deploy", "Run it.")
    (a.root / "skills/deploy/run.sh").write_text("password: hunter2222\n", encoding="utf-8")
    ledger = knowledge.find(a, "skill:deploy")
    knowledge.approve(a, ledger)
    with pytest.raises(sharing.SharingError, match="secret"):
        sharing.preview(a, registry.identity(b), "skill:deploy")
    (a.root / "skills/deploy/run.sh").unlink()
    (a.root / "skills/deploy/run.sh").symlink_to(a.root / "USER.md")
    knowledge.approve(a, knowledge.find(a, "skill:deploy"))
    with pytest.raises(sharing.SharingError, match="link"):
        sharing.preview(a, registry.identity(b), "skill:deploy")


# ----------------------------------------------------------------------------- work for another project
def order(**more):
    return sharing.WorkOrder("Read the menu and list what is missing", "codex", review=True, **more)


def test_work_for_another_project_is_a_plan_there_that_waits_for_you(pair):
    a, b = pair
    to, before = registry.identity(b), tree(a.root)
    shown = sharing.preview_work(a, to, order())
    receipt = sharing.assign(a, to, order(), shown["code"], "d" * 32)
    assert sharing.assign(a, to, order(), shown["code"], "d" * 32)["id"] == receipt["id"]  # the same click, twice
    request = WorkRequest("list", b.root, "cli", "", True)
    found = Missions(b).listed(request)
    assert len(found) == 1
    plan = Missions(b).get(receipt["item"])
    assert plan["state"] == "draft" and not plan["approved"] and plan["limits"]["attempts"] == 2
    assert tasks.Tasks(b).summaries() == [] and snapshot.of(b)["work"]["running"] == 0
    assert tree(a.root) == before and "orchard" not in json.dumps(plan)
    row = sharing.view(a)["receipts"][0]
    assert row["kind"] == "work" and row["state"] == "draft" and "menu" not in json.dumps(homestore.projects_book())


def test_only_the_summary_you_approve_comes_back(pair, monkeypatch):
    a, b = pair
    to = registry.identity(b)
    receipt = sharing.assign(a, to, order(), sharing.preview_work(a, to, order())["code"], "d" * 32)
    with pytest.raises(sharing.SharingError, match="done"):
        sharing.preview_result(a, receipt["id"])
    monkeypatch.setattr(sharing, "_report", lambda ws, mission: f"Two things are missing. See {b.project_root}/menu.md")
    shown = sharing.preview_result(a, receipt["id"])
    assert str(b.project_root) not in shown["text"]
    with pytest.raises(sharing.SharingError):
        sharing.bring_back(a, receipt["id"], "0" * 10)
    assert not sharing.view(a)["receipts"][0]["summary"]
    sharing.bring_back(a, receipt["id"], shown["code"])
    assert "Two things" in sharing.view(a)["receipts"][0]["summary"] and "MARKER-BAKERY" not in everything(a.root)
    with pytest.raises(sharing.SharingError):
        sharing.preview_result(b, receipt["id"])  # it is A's to ask for


# ----------------------------------------------------------------------------- who may
def test_no_brain_can_share_between_projects(pair, monkeypatch):
    a, b = pair
    item, to = lesson(a), registry.identity(b)
    code, before = sharing.preview(a, to, item)["code"], tree(b.root)
    monkeypatch.setenv("MISHMISH_TURN", "1")
    for attempt in (lambda: sharing.view(a), lambda: sharing.preview(a, to, item), lambda: sharing.send(a, to, item, code),
                    lambda: sharing.set_link(a, to, True), lambda: sharing.preview_work(a, to, order())):
        with pytest.raises(PermissionError):
            attempt()
    assert tree(b.root) == before


def test_the_page_and_the_command_do_the_same(pair, capsys):
    a, b = pair
    item, to = lesson(a), registry.identity(b)
    app = DashboardApp(None, token="x")
    app.open_project(lambda: a)
    assert to in [each["id"] for each in app.route("GET", "/api/sharing", {}, {})["projects"]]
    shown = app.route("POST", "/api/sharing/preview", {}, {"to": to, "item": item})
    app.route("POST", "/api/sharing/send", {}, {"to": to, "item": item, "code": shown["code"]})
    assert arrived(b)
    home = ["--home", str(a.root), "share"]
    assert main([*home, "close", "--to", to[:8]]) == 0 and main([*home, "send", item, "--to", to[:8]]) == 1
    assert main([*home, "open", "--to", to[:8]]) == 0
    other = lesson(a, "By command")
    capsys.readouterr()
    assert main([*home, "send", other, "--to", to[:8]]) == 0
    out = capsys.readouterr().out
    assert not arrived(b, "By command") and "--code" in out  # first it shows
    assert main([*home, "send", other, "--to", to[:8], "--code", out.split("--code ")[1].split()[0]]) == 0
    assert arrived(b, "By command") and main([*home]) == 0


def test_the_tags_are_shown_and_cleaned_too(pair):
    a, b = pair
    item = f"lesson:{experience.record(a, 'Tagged', 'Words.', tags=['orchard', 'python']).id}"
    shown = sharing.preview(a, registry.identity(b), item)
    assert shown["tags"] == ["orchard", "python"] and shown["mentions"] == ["orchard"]
    sharing.send(a, registry.identity(b), item, shown["code"])
    assert arrived(b, "Tagged")[0].tags == ["orchard", "python"]


def test_a_closed_way_also_stops_installing_skills_from_that_folder(pair):
    a, b = pair
    skills.create(a, "deploy", "How to deploy", "Steps.")
    sharing.set_link(a, registry.identity(b), False)
    before = tree(b.root)
    for source in (a.root, a.root / "skills", a.root / "skills" / "deploy", a.project_root):
        with pytest.raises(skills.SkillError, match="closed"):
            skills.install(b, str(source))
    with pytest.raises(experience.ExperienceError, match="closed"):
        experience.import_from(b, a.project_root)
    assert tree(b.root) == before
    sharing.set_link(a, registry.identity(b), True)
    assert skills.install(b, str(a.root / "skills" / "deploy")) == ["deploy"]


def test_no_prompt_or_log_there_has_the_other_project_s_words(pair, caplog, capsys):
    a, b = pair
    app = DashboardApp(None, token="x")
    caplog.set_level(0)
    send(a, b, lesson(a))
    for ws, marker in ((b, "MARKER-ORCHARD"), (a, "MARKER-BAKERY")):
        app.open_project(lambda ws=ws: ws)
        assert marker not in app.route("GET", "/api/knowledge/context", {}, {})["text"]
        assert marker not in json.dumps(app.route("GET", "/api/sharing", {}, {}))
    said = capsys.readouterr()
    assert "MARKER" not in caplog.text + said.out + said.err


def open_skill(ws, folder, name, words):
    path = ws.root / "skills" / folder
    path.mkdir(parents=True)
    (path / "SKILL.md").write_text(f"---\nname: {name}\ndescription: How\n---\n\n{words}\n", encoding="utf-8")
    knowledge.approve(ws, knowledge.find(ws, f"skill:{folder}"))
    return f"skill:{folder}"


def test_the_hive_gets_the_very_skill_you_looked_at(pair):
    a, _ = pair
    open_skill(a, "aaa", "deploy", "The first one.")
    second = open_skill(a, "bbb", "deploy", "The second one.")
    shown = sharing.preview(a, sharing.HIVE, second)
    assert "The second one." in shown["text"]
    sharing.send(a, sharing.HIVE, second, shown["code"])
    assert "The second one." in (skills.hive_dir(a) / "deploy" / "SKILL.md").read_text(encoding="utf-8")


def test_nothing_in_the_hive_is_replaced_without_your_choice(pair):
    a, b = pair
    send(a, sharing.HIVE, open_skill(a, "deploy", "deploy", "Orchard's way."))
    mine, there = open_skill(b, "deploy", "deploy", "Bakery's way."), skills.hive_dir(a) / "deploy" / "SKILL.md"
    shown = sharing.preview(b, sharing.HIVE, mine)
    assert "Orchard's way." in shown["conflict"]["text"] and shown["choices"] == ["replace"]
    with pytest.raises(sharing.SharingError, match="Choose"):
        sharing.send(b, sharing.HIVE, mine, shown["code"])
    code = sharing.preview(b, sharing.HIVE, mine, conflict="replace")["code"]
    (there.parent / "extra.sh").write_text("echo changed since\n", encoding="utf-8")
    with pytest.raises(sharing.SharingError, match="looked at"):
        sharing.send(b, sharing.HIVE, mine, code, conflict="replace")
    assert "Orchard's way." in there.read_text(encoding="utf-8")
    send(b, sharing.HIVE, mine, conflict="replace")
    assert "Bakery's way." in there.read_text(encoding="utf-8") and not (there.parent / "extra.sh").exists()


def test_a_lesson_changed_in_the_hive_is_not_replaced_unseen(pair):
    a, _ = pair
    item = lesson(a)
    send(a, sharing.HIVE, item)
    with pytest.raises(sharing.SharingError, match="already"):
        sharing.preview(a, sharing.HIVE, item)
    path = experience.hive_lessons_dir(a) / f"{item.split(':')[1]}.md"
    path.write_text(path.read_text(encoding="utf-8").replace(LESSON, "Somebody's correction."), encoding="utf-8")
    assert sharing.preview(a, sharing.HIVE, item)["conflict"]["text"] == "Somebody's correction."
    with pytest.raises(sharing.SharingError, match="Choose"):
        send(a, sharing.HIVE, item)
    assert "Somebody's correction." in path.read_text(encoding="utf-8")
