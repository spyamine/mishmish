"""The replay behind the presets (routing_evaluation.py), and the record of how each brain did."""

import json

import pytest

from mishmish import brain_cli, brain_record, brains, homestore, legume, presets
from mishmish.workspace import DEFAULT_CONFIG

from routing_evaluation import TASKS, WAYS, evaluate, report, seed_results, totals, verdict
from test_presets import names, out, preset, team  # noqa: F401


@pytest.fixture(scope="module")
def found(tmp_path_factory):
    return evaluate(tmp_path_factory.mktemp("routing"))


def row(found, way, task):
    return next(r for r in found[way] if r["task"] == task)


# ----------------------------------------------------------------------------- the replay
def test_no_way_of_choosing_breaks_consent_or_does_something_twice(found):
    for way, rows in found.items():
        assert len(rows) == len(TASKS) and totals(rows)["violations"] == 0 and totals(rows)["repeats"] == 0, way


def test_nothing_changes_by_default(found):
    assert DEFAULT_CONFIG["brains"]["preset"] is None and DEFAULT_CONFIG["brains"]["use_results"] is False
    assert [(r["asked"], r["done"]) for r in found["auto"]] == [(r["asked"], r["done"]) for r in found["as before"]]


def test_the_table_decides_no_default_by_itself(found):
    before = found["as before"]
    assert verdict(before, before) == "Same result"
    assert verdict(before, found["best"]).startswith("Not decided")
    assert verdict(before, found["economy"]).startswith("No: loses") and verdict(before, found["private"]).startswith("No: loses")
    assert verdict(before, [{**r, "allowed": False} for r in before]).startswith("No:")
    assert verdict(before, [{**before[0], "repeats": 1}, *before[1:]]).startswith("No:")
    assert "| as before |" in report(found) and "Without consent" in report(found)


def test_private_never_asks_a_brain_elsewhere(found):
    assert {name for r in found["private"] for name in r["asked"]} <= {"worker", "legume"}


def test_what_is_not_known_is_not_counted_as_nothing(found):
    known, unknown = (row(found, "as before", f"hard, subscriptions out, price {word}") for word in ("known", "unknown"))
    assert known["cost"] > 0 and known["unpriced"] == 0 and unknown["cost"] == 0 and unknown["unpriced"] == 1
    assert known["untimed"] == 1 and known["seconds"] == 0


def test_recovery_goes_on_or_stops_for_you_and_never_repeats(found):
    receipt, opaque = (row(found, "as before", f"easy, limit after {what}") for what in ("it wrote a file", "an unknown action"))
    assert receipt["asked"] == ["codex", "claude_code"] and receipt["done"]
    assert opaque["asked"] == ["codex"] and opaque["unresolved"]
    left = row(found, "as before", "easy, only the small model left")
    assert left["by"] == "legume" and left["unresolved"]


def test_it_gives_the_same_answer_again(found, tmp_path):
    again = evaluate(tmp_path, {way: WAYS[way] for way in ("auto + results",)})
    assert json.dumps(again["auto + results"]) == json.dumps(found["auto + results"])


# ----------------------------------------------------------------------------- the record
GOOD, BAD = (9, 10), (5, 10)


@pytest.fixture
def judged(team, ws):  # noqa: F811
    ws.save_config({"brains": {"models": {k: {"everyday": "small", "strong": "big"} for k in brains.PROGRAMS}}})
    return ws


@pytest.mark.parametrize("seed, first", [
    (lambda ws: seed_results(ws, {"codex": BAD, "claude_code": GOOD}), "claude_code"),
    (lambda ws: seed_results(ws, {"codex": GOOD, "claude_code": BAD}), "codex"),
    (lambda ws: seed_results(ws, {"codex": (8, 10), "claude_code": GOOD}), "codex"),  # not clearly
    (lambda ws: seed_results(ws, {"codex": GOOD, "claude_code": GOOD}), "codex"),  # a tie keeps the usual order
    (lambda ws: seed_results(ws, {"codex": (0, 7), "claude_code": (7, 7)}), "codex"),  # too few
    (lambda ws: seed_results(ws, {"claude_code": GOOD}), "codex"),  # nothing to compare with
    (lambda ws: seed_results(ws, {"codex": BAD, "claude_code": GOOD}, checked=False), "codex"),  # nobody checked
    (lambda ws: seed_results(ws, {"codex": BAD, "claude_code": GOOD}, model="big"), "codex"),  # another model than the one in use
    (lambda ws: (seed_results(ws, {"codex": BAD}, kind="feature"), seed_results(ws, {"claude_code": GOOD}, kind="docs")), "codex"),  # other work
    (lambda ws: None, "codex"),
])
def test_only_enough_comparable_work_moves_a_brain(judged, seed, first):
    ws = judged
    seed(ws)
    preset(ws, "auto")
    assert names(ws)[0] == "codex"  # you didn't ask for it
    ws.save_config({"brains": {"use_results": True}})
    assert names(ws)[0] == first == names(ws)[0]
    assert sorted(names(ws)) == sorted(["codex", "claude_code", "openai", "worker", "legume"])
    if first == "claude_code":
        assert "did better here on coding (Claude Code 9 of 10, Codex 5 of 10 worked)" in presets.explain(ws)[0]["why"]


def test_easy_work_gives_no_advantage(judged):
    """Overall Claude Code looks far better, but only because it was given the easy kind."""
    ws = judged
    seed_results(ws, {"codex": (8, 8), "claude_code": (40, 40)}, kind="docs")
    seed_results(ws, {"codex": (12, 40), "claude_code": (2, 8)}, kind="feature")
    preset(ws, "auto", use_results=True)
    assert names(ws)[0] == "codex"


@pytest.mark.parametrize("settings", [{"preset": None}, {"preset": "economy"}, {"preset": "private"}, {"preset": "auto", "mode": "ask"},
                                      {"preset": "auto", "prefer": "codex"}, {"preset": "auto", "chain": ["codex", "claude_code"]}])
def test_your_choices_come_before_the_record(judged, settings):
    ws = judged
    seed_results(ws, {"codex": BAD, "claude_code": GOOD})
    ws.save_config({"brains": settings})
    before = names(ws)
    ws.save_config({"brains": {"use_results": True}})
    assert names(ws) == before


def test_a_better_brain_that_may_not_answer_stays_out(judged):
    ws = judged
    seed_results(ws, {"codex": BAD, "claude_code": GOOD})
    preset(ws, "best", use_results=True)
    homestore.set_consent("claude_code", False)
    assert "claude_code" not in names(ws)


def test_the_record_says_what_it_does_not_know(judged):
    ws = judged
    assert "No tracked work yet" in brain_record.text(ws)
    seed_results(ws, {"codex": (3, 5)})
    seed_results(ws, {"claude_code": (0, 4)}, checked=False)
    rows = {r["program"]: r for r in brain_record.record(ws)}
    assert (rows["codex"]["worked"], rows["codex"]["failed"], rows["codex"]["unknown"]) == (3, 2, 0)
    assert (rows["claude_code"]["failed"], rows["claude_code"]["unknown"]) == (0, 4) and rows["codex"]["seconds"] is None
    text = brain_record.text(ws)
    assert "not measured" in text and "4 not checked" in text and "cost isn't known" in text


def test_a_task_counts_once_with_its_last_judged_attempt():
    attempt = {"program": "codex", "model": "small", "kind": "docs", "task": "a", "state": "completed", "seconds": 60}
    [found] = brain_record.record(None, [{**attempt, "result": "failed"}, {**attempt, "result": "worked", "seconds": 0},
                                         {**attempt, "result": "unsure", "state": "interrupted"}])
    assert (found["tasks"], found["attempts"], found["worked"], found["failed"], found["cut_off"], found["untimed"]) == (1, 3, 1, 0, 1, 1)


def test_a_store_that_cannot_be_read_changes_nothing(judged):
    from mishmish import tasks

    ws = judged
    path = tasks.Tasks(ws).path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not a database", encoding="utf-8")
    preset(ws, "auto", use_results=True)
    assert names(ws)[0] == "codex" and path.read_text(encoding="utf-8") == "not a database"


def test_it_is_turned_on_by_you_everywhere_the_same(judged, monkeypatch, capsys):
    from mishmish import dashboard_actions as actions
    from mishmish.cli import main

    ws = judged
    monkeypatch.chdir(ws.root.parent)
    monkeypatch.setattr(brain_cli, "identity", lambda *a, **k: {})
    seed_results(ws, {"codex": BAD, "claude_code": GOOD})
    preset(ws, "auto")
    assert main(["brain", "results", "on"]) == 0 and "Claude Code comes first" in capsys.readouterr().out
    ws.reload()
    assert "9 worked, 1 failed" in brain_cli.chat_command(ws, "/brain results")
    shown = actions.brain_action(ws, "results", {"on": False})["brains"]["results"]
    assert shown["on"] is False and len(shown["rows"]) == 2 and names(ws)[0] == "codex"
    monkeypatch.setenv("MISHMISH_TURN", "1")
    with pytest.raises(ValueError, match="Only you"):
        brain_cli.set_results(ws, "on")


def test_limited_mode_says_what_it_can_and_cannot_do():
    assert "save work for later" in legume.LABEL and "shell" not in legume.LABEL


@pytest.mark.parametrize("settings, says", [
    ({"mode": "ask"}, "but Codex stays first: brains don't switch by themselves"),
    ({"mode": "off"}, "but Codex stays first: brains don't switch by themselves"),
    ({"prefer": "codex"}, "but Codex stays first: you put it there"),
])
def test_it_never_says_that_a_brain_comes_first_when_it_does_not(judged, settings, says):
    ws = judged
    seed_results(ws, {"codex": BAD, "claude_code": GOOD})
    preset(ws, "best", use_results=True, models={k: {"everyday": "small", "strong": "small"} for k in brains.PROGRAMS}, **settings)
    assert names(ws)[0] == "codex"
    assert says in brain_record.explain(ws) and "comes first" not in brain_record.explain(ws)
    assert not any("did better" in row["why"] for row in presets.explain(ws))


def test_results_that_moved_nothing_are_not_the_reason_for_a_place(judged):
    ws = judged
    seed_results(ws, {"codex": GOOD, "claude_code": BAD})
    preset(ws, "auto", use_results=True)
    assert "Codex already comes first" in brain_record.explain(ws)
    assert presets.explain(ws)[0]["why"] == "your first brain"


def test_it_says_when_the_tracked_work_ran_on_another_model(judged):
    ws = judged
    seed_results(ws, {"codex": BAD, "claude_code": GOOD}, model="big")
    preset(ws, "auto", use_results=True)
    said = brain_record.explain(ws)
    assert "Claude Code's judged work ran on big, but it chats on small" in said and "Codex's judged work ran on big" in said
