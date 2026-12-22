"""What a lesson was good for: being recalled proves nothing, a checked result counts once, and your word comes last."""

import time

import pytest

from mishmish import delegate, evidence, experience, knowledge, tasks, tools, work_view
from mishmish.tools import ToolBox

from test_delegation import Helper, world  # noqa: F401
from test_verification import act, repo, request, start  # noqa: F401

TITLE, BODY = "Tracked file says good", "Write the word good in tracked.txt."


@pytest.fixture
def lesson(repo):  # noqa: F811
    repo.save_config({"experience": {"auto_recall": True}})
    return experience.record(repo, TITLE, BODY, "tip", ["tracked"])


class Follows(Helper):
    """Writes the given contents in turn, and says which lessons it followed."""

    def __init__(self, *contents, says=""):
        super().__init__()
        self.contents, self.says, self.prompts = list(contents), says, []

    def run_turn(self, prompt, state, channel, emit):
        self.prompts.append(prompt)
        (self.cwd / "tracked.txt").write_text(self.contents.pop(0) + "\n", encoding="utf-8")
        return f"Finished.\n\n## What I used\n{self.says}\n\n## What I learned\n- [tip] New thing: do it."


def used(lesson, how="I wrote the word."):
    return f"- {lesson.id}: {how}"


def run(ws, lesson, *contents, goal="Make the tracked file good", **more):
    worker = Follows(*contents, says=used(lesson))
    service = tasks.Tasks(ws)
    from mishmish.work_service import WorkService

    service = WorkService(ws)
    job = service.accept(request(ws, "start", goal=goal, program="codex", checks=more.pop("checks", None) or (_check(),)))
    service.dispatch(job, helper_factory=lambda *_: worker)
    return service, job.task_id, worker


def _check():
    from test_verification import CHECK

    return CHECK


# ----------------------------------------------------------------------------- recalled isn't used
def test_ten_recalls_are_zero_verified_uses(repo, lesson):
    tools.set_turn("terminal")
    for _ in range(10):
        ToolBox(repo).run("recall_lessons", {"query": "tracked file"})
    found = evidence.standing(repo, lesson)
    assert experience.stats(repo)["uses"][lesson.id] == 10
    assert (found["verified"], found["uses"]) == (0, [])


def test_a_lesson_the_worker_was_given_but_did_not_name_is_not_used(repo, lesson):
    service, task_id, worker = run(repo, lesson, "good")
    other = experience.record(repo, "Tracked files are small", "Keep tracked files short.")
    worker = Follows("good", says="- nothing-like-that: x")
    job = service.accept(request(repo, "start", goal="Make the tracked file good again", program="codex", checks=(_check(),)))
    service.dispatch(job, helper_factory=lambda *_: worker)
    assert other.id in worker.prompts[0]
    assert evidence.standing(repo, other)["verified"] == 0 and evidence.standing(repo, other)["given"] == 1


def test_a_worker_cannot_name_a_lesson_it_was_never_given(repo, lesson):
    unrelated = experience.record(repo, "Docker needs buildx", "Use buildx.")
    worker = Follows("good", says=used(unrelated))
    from mishmish.work_service import WorkService

    service = WorkService(repo)
    job = service.accept(request(repo, "start", goal="Make the tracked file good", program="codex", checks=(_check(),)))
    service.dispatch(job, helper_factory=lambda *_: worker)
    assert evidence.standing(repo, unrelated)["uses"] == []


# ----------------------------------------------------------------------------- one checked success counts once
def test_one_checked_success_counts_once_and_says_what_was_done(repo, lesson):
    service, task_id, worker = run(repo, lesson, "good")
    found = evidence.standing(repo, lesson)
    assert found["verified"] == 1 and found["state"] == "worked"
    use = found["uses"][0]
    assert (use["task"], use["result"], use["how"], use["current"]) == (task_id, "worked", "I wrote the word.", True)
    assert use["version"] == evidence.version(repo, lesson) and use["at"] <= time.time()

    act(service, repo, "check", task_id)  # checked again, and accepted: still the same one success
    act(service, repo, "accept", task_id)
    assert evidence.standing(repo, lesson)["verified"] == 1


def test_the_used_section_does_not_reach_the_report_or_the_lessons(repo, lesson):
    service, task_id, _ = run(repo, lesson, "good")
    assert work_view.details(service.store, task_id)["report"] == "Finished."
    assert delegate.parse_lessons("## What I learned\n- A: b\n\n## What I used\n- 2026-01-01-x: c") == [("tip", "A", "b")]
    assert delegate.parse_lessons("## What I used\n- 2026-01-01-x: c\n## What I learned\n- A: b") == [("tip", "A", "b")]


def test_retries_and_the_same_goal_again_do_not_add_up(repo, lesson):
    service, task_id, worker = run(repo, lesson, "bad")
    assert evidence.standing(repo, lesson)["state"] == "failed"
    service.submit(request(repo, "resume", task_id=task_id, program="codex"), helper_factory=lambda *_: Follows("good", says=used(lesson)))
    found = evidence.standing(repo, lesson)
    assert (found["verified"], found["failed"], len(found["uses"])) == (1, 0, 2)  # the last attempt speaks for the task

    run(repo, lesson, "good", goal="make  the tracked file GOOD")
    assert evidence.standing(repo, lesson)["verified"] == 1  # the same goal, asked again
    run(repo, lesson, "good", goal="Repair the tracked file")
    assert evidence.standing(repo, lesson)["verified"] == 2


def test_without_a_check_it_stays_unsure_until_you_accept(repo, lesson):
    worker = Follows("anything", says=used(lesson))
    from mishmish.work_service import WorkService

    service = WorkService(repo)
    job = service.accept(request(repo, "start", goal="Make the tracked file good", program="codex"))
    service.dispatch(job, helper_factory=lambda *_: worker)
    found = evidence.standing(repo, lesson)
    assert (found["verified"], found["unsure"], found["state"]) == (0, 1, "unsure")
    act(service, repo, "accept", job.task_id)
    assert evidence.standing(repo, lesson)["verified"] == 1


def test_a_check_that_fails_later_takes_the_success_back(repo, lesson):
    service, task_id, _ = run(repo, lesson, "good")
    (service.store.worktree(task_id) / "tracked.txt").write_text("broken\n", encoding="utf-8")
    act(service, repo, "check", task_id)
    assert evidence.standing(repo, lesson)["state"] == "failed"


# ----------------------------------------------------------------------------- contradictions, old texts and your word
def test_success_and_failure_in_different_work_are_a_contradiction(repo, lesson):
    run(repo, lesson, "good")
    run(repo, lesson, "bad", goal="Something else with the tracked file")
    found = evidence.standing(repo, lesson)
    assert found["state"] == "mixed" and (found["verified"], found["failed"]) == (1, 1)
    assert "didn't always work" in experience._format([lesson], ws=repo)


def test_your_correction_outranks_older_evidence_and_erases_none(repo, lesson):
    run(repo, lesson, "good")
    evidence.judge(repo, lesson.id, "failed", "It only worked by luck")
    found = evidence.standing(repo, lesson)
    assert found["state"] == "failed" and found["verified"] == 0
    assert [u["result"] for u in found["uses"] if u["task"]] == ["worked"] and found["uses"][-1]["superseded"]
    assert found["uses"][0]["note"] == "It only worked by luck"

    evidence.judge(repo, lesson.id, "worked")  # you changed your mind: also only added
    found = evidence.standing(repo, lesson)
    assert found["state"] == "worked" and found["verified"] >= 1 and len(found["verdicts"]) == 2


def test_you_can_correct_one_use(repo, lesson):
    run(repo, lesson, "good")
    use = evidence.standing(repo, lesson)["uses"][0]["id"]
    evidence.judge(repo, use, "failed", "Wrong file")
    found = evidence.standing(repo, lesson)
    assert found["uses"][0]["result"] == "failed" and found["uses"][0]["by"] == "you" and found["verified"] == 0


def test_a_corrected_text_starts_again_and_keeps_its_history(repo, lesson):
    run(repo, lesson, "good")
    knowledge.correct(repo, f"lesson:{lesson.id}", "Write good, in small letters.")
    lesson = experience.get(repo, lesson.id)
    found = evidence.standing(repo, lesson)
    assert (found["verified"], found["state"]) == (0, "old text")
    assert len(found["uses"]) == 1 and found["uses"][0]["current"] is False


def test_a_success_from_long_ago_is_marked(repo, lesson, monkeypatch):
    run(repo, lesson, "good")
    later = time.time() + evidence.STALE_DAYS * 86400 + 60
    monkeypatch.setattr(evidence.time, "time", lambda: later)
    assert evidence.standing(repo, lesson)["state"] == "long ago"


def test_saying_it_ten_times_a_day_counts_once(repo, lesson):
    for _ in range(10):
        evidence.judge(repo, lesson.id, "worked")
    assert evidence.standing(repo, lesson)["verified"] == 1


def test_saying_it_on_other_days_is_not_more_work(repo, lesson, monkeypatch):
    days = iter(range(1, 4))

    class Days(evidence.dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, next(days))

    monkeypatch.setattr(evidence.dt, "date", Days)
    for _ in range(3):
        evidence.judge(repo, lesson.id, "worked")
    found = evidence.standing(repo, lesson)
    assert (found["verified"], len(found["uses"]), len(found["verdicts"])) == (1, 3, 3)  # each is in the history
    assert evidence.confirmed(repo) == {f"lesson:{lesson.id}": 1}


def test_only_you_judge_a_lesson(repo, lesson, monkeypatch):
    monkeypatch.setenv("MISHMISH_TURN", "1")
    with pytest.raises(evidence.EvidenceError, match="Only"):
        evidence.judge(repo, lesson.id, "worked")


def test_a_brain_can_say_it_used_one_and_that_proves_nothing(repo, lesson):
    tools.set_turn("terminal", "terminal")
    box = ToolBox(repo)
    for _ in range(3):
        assert not box.run("lesson_applied", {"id": lesson.id, "how": "I followed it."}).is_error
    found = evidence.standing(repo, lesson)
    assert (found["verified"], found["unsure"]) == (0, 1)
    assert box.run("lesson_applied", {"id": "no-such-lesson", "how": "x"}).is_error
    evidence.judge(repo, found["uses"][0]["id"], "worked")
    assert evidence.standing(repo, lesson)["verified"] == 1


def test_a_shared_conversation_cannot_add_evidence(repo, lesson):
    repo.save_config({"telegram": {"allowed_user_ids": [7, 8]}})
    tools.set_turn("telegram", "telegram-1", None, 8, False)
    assert ToolBox(repo).run("lesson_applied", {"id": lesson.id, "how": "x"}).is_error
    assert evidence.standing(repo, lesson)["uses"] == []


def test_a_forgotten_lesson_leaves_no_words_in_the_evidence(repo, lesson):
    run(repo, lesson, "good")
    knowledge.forget(repo, f"lesson:{lesson.id}")
    with tasks.Tasks(repo)._db() as db:
        rows = db.execute("SELECT how, item FROM lesson_uses").fetchall()
    assert rows and all(row["how"] in (None, "") for row in rows if row["item"] == f"lesson:{lesson.id}")


def test_being_recalled_does_not_move_a_lesson_up_and_a_success_does(repo):
    tools.set_turn("terminal")
    a = experience.record(repo, "Tracked thing alpha", "One way.")
    b = experience.record(repo, "Tracked thing beta", "Another way.")
    data = experience.stats(repo)
    data["uses"][a.id] = 500
    experience._save_stats(repo, data)
    scores = {l.id: s for s, l in experience.search(repo, "tracked thing")}
    assert scores[a.id] == scores[b.id]
    evidence.judge(repo, b.id, "worked")
    assert experience.search(repo, "tracked thing")[0][1].id == b.id
    evidence.judge(repo, b.id, "failed")
    assert experience.search(repo, "tracked thing")[0][1].id == a.id


def test_looking_at_evidence_creates_no_store(ws):
    lesson = experience.record(ws, "Alone", "Nobody used it.")
    assert evidence.standing(ws, lesson)["state"] == "never used"
    assert not (ws.root / "tasks").exists()


def test_the_page_and_the_command_show_it(repo, lesson, capsys):
    from mishmish import cli
    from mishmish.dashboard import DashboardApp

    run(repo, lesson, "good")
    app = DashboardApp(repo)
    row = next(r for r in app.route("GET", "/api/lessons", {}, {}) if r["id"] == lesson.id)
    assert row["standing"]["verified"] == 1 and "1" in row["standing"]["words"]
    shown = app.route("GET", "/api/lessons/evidence", {"id": [lesson.id]}, {})
    assert shown["uses"][0]["how"] == "I wrote the word."
    app.route("POST", "/api/lessons/judge", {}, {"id": shown["uses"][0]["id"], "verdict": "failed", "note": "No"})
    assert app.route("GET", "/api/lessons/evidence", {"id": [lesson.id]}, {})["state"] == "failed"
    assert cli.main(["--home", str(repo.root), "experience", "evidence"]) == 0
    assert TITLE in capsys.readouterr().out
    assert cli.main(["--home", str(repo.root), "experience", "worked", lesson.id, "I", "tried"]) == 0
    assert cli.main(["--home", str(repo.root), "experience", "evidence", lesson.id]) == 0
    assert "I tried" in capsys.readouterr().out
