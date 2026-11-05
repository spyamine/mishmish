"""Learning from conversations: preferences and lessons found by thinking back, and how loudly it says so."""

import json
import types

import pytest

from mishmish import dashboard_actions as actions
from mishmish import experience, handoff, learning
from mishmish.agent import Agent
from mishmish.brains import BrainSpec
from mishmish.channels.terminal import learning_setting
from mishmish.workspace import DEFAULT_CONFIG

REPLY = """## Preferences
- Short answers: asked twice to keep it brief
- Rejects emojis: said "no emojis"

## Lessons
- [pitfall] Run tests through uv: plain pytest misses the deps

## Say
I'm keeping your taste for short answers in mind. 🐘
"""


@pytest.fixture(autouse=True)
def born(ws):
    """A mishmish still being born (BOOTSTRAP.md) learns nothing from chats yet: the onboarding does that."""
    (ws.root / "BOOTSTRAP.md").unlink(missing_ok=True)


class Scripted:
    """Stands in for the program that thinks back."""

    def __init__(self, reply=REPLY, fail=False):
        self.reply, self.fail, self.prompts = reply, fail, []
        self.system_text = None

    def run_turn(self, prompt, state, channel, emit):
        self.prompts.append(prompt)
        if self.fail:
            raise RuntimeError("no brain")
        return self.reply


def factory(backend):
    return lambda ws, spec, stop: backend


SPEC = BrainSpec("codex", "codex")


def talk(ws, session, *pairs):
    for user, reply in pairs:
        handoff.append(ws, session, "user", user)
        handoff.append(ws, session, "assistant", reply, "codex", ["shell"])


def test_what_was_found_is_saved_and_only_new_things_count(ws):
    found = learning.save(ws, REPLY)
    assert [t for t, _ in found.preferences] == ["Short answers", "Rejects emojis"]
    assert [l.title for l in found.lessons] == ["Run tests through uv"]
    assert found.say.startswith("I'm keeping")
    again = learning.save(ws, REPLY)
    assert not again.preferences and not again.lessons  # nothing piles up
    assert [p.trait for p in learning.preferences(ws)] == ["Short answers", "Rejects emojis"]
    assert len(experience.own_lessons(ws)) == 1


def test_a_new_detail_about_a_known_trait_replaces_the_old_one(ws):
    learning.add_preference(ws, "Answer length", "short")
    assert learning.add_preference(ws, "answer length", "one line")
    assert [(p.trait, p.detail) for p in learning.preferences(ws)] == [("Answer length", "one line")]


def test_secrets_and_rambling_are_not_kept(ws):
    learning.save(ws, "## Preferences\n- Key: sk-abcdefghijklmnopqrstuvwxyz123456\nrambling with no shape\n"
                      "## Lessons\n- Token: password = hunter2hunter2\n")
    text = (ws.root / "PREFERENCES.md").read_text()
    assert "sk-abc" not in text and "rambling" not in text
    assert not experience.own_lessons(ws)


def test_the_brain_is_told_what_is_known_and_the_mode_says_how_loud(ws):
    learning.save(ws, REPLY)
    block = learning.prompt_block(ws)
    assert "Short answers" in block and "say so in one short line" in block
    ws.save_config({"learning": {"mode": "quiet"}})
    assert "don't mention" in learning.prompt_block(ws) and "don't mention" in learning.recall_note(ws)
    ws.save_config({"learning": {"mode": "off"}})
    assert learning.prompt_block(ws) is None
    assert "Short answers" not in ws.system_prompt()


def test_what_it_knows_is_in_the_system_prompt_and_recalls_say_to_announce(ws):
    learning.save(ws, REPLY)
    assert "Short answers" in ws.system_prompt()
    text = experience.auto_recall(ws, "run tests through uv please")
    assert "<experience>" in text and "say so in one short line" in text


@pytest.mark.parametrize("bad", ["loud", None, 3, ["quiet"]])
def test_a_broken_mode_means_the_default(ws, bad):
    ws.config["learning"] = {"mode": bad}
    assert learning.mode(ws) == "verbose"
    ws.config["learning"] = "nonsense"
    assert learning.mode(ws) == "verbose" and learning.every_turns(ws) == learning.DEFAULT_EVERY_TURNS


def test_when_it_looks_back(ws):
    a = [{"role": "user", "text": "fix the build"}, {"role": "assistant", "text": "done"}]
    assert not learning.due(ws, a)
    assert not learning.due(ws, a[:1])  # no reply yet: nothing to look back on
    said = [{"role": "user", "text": "From now on keep answers short"}, {"role": "assistant", "text": "ok"}]
    assert learning.due(ws, said)  # said outright: don't wait
    assert learning.due(ws, a * 3)  # or enough turns
    ws.save_config({"learning": {"every_turns": 1}})
    assert learning.due(ws, a)


def test_the_announcement_comes_in_its_own_voice_then_lists_what_was_saved(ws):
    found = learning.save(ws, REPLY)
    text = learning.announcement(ws, found)
    assert text.startswith("🌱 I'm keeping your taste") and "Short answers" in text and "Run tests through uv" in text
    ws.save_config({"learning": {"mode": "quiet"}})
    assert learning.announcement(ws, found) is None
    ws.save_config({"learning": {"mode": "verbose"}})
    assert learning.announcement(ws, learning.Learned()) is None  # nothing new: nothing said


def test_reflecting_runs_a_restricted_brain_over_only_the_chat(ws):
    backend = Scripted()
    items = [{"role": "user", "text": "keep it short"}, {"role": "assistant", "text": "ok", "tools": ["shell"]}]
    found = learning.reflect(ws, SPEC, items, factory(backend))
    assert found and "keep it short" in backend.prompts[0]
    assert "Use no tools" in backend.system_text("x")
    assert learning.reflect(ws, SPEC, [{"role": "assistant", "text": "hi"}], factory(backend)) == learning.Learned()


def test_a_turn_that_is_due_learns_in_the_background_and_says_so(ws):
    talk(ws, "terminal", ("I prefer short answers", "ok"))
    agent = Agent(ws, provider=object())
    agent.learning_factory = factory(Scripted())
    said = []
    agent._look_back(types.SimpleNamespace(spec=SPEC), "terminal", "terminal", lambda e: said.append(e.data["text"]))
    agent.wait_for_learning()
    assert len(said) == 1 and "Short answers" in said[0]
    assert agent.sessions.meta("terminal")["learned_upto"] == 2
    agent._look_back(types.SimpleNamespace(spec=SPEC), "terminal", "terminal", lambda e: said.append("again"))
    agent.wait_for_learning()
    assert len(said) == 1  # the same words are never read twice


@pytest.mark.parametrize("setup", ["off", "heartbeat", "api", "helper"])
def test_it_stays_out_of_the_way_when_it_should(ws, monkeypatch, setup):
    talk(ws, "terminal", ("I prefer short answers", "ok"))
    agent = Agent(ws, provider=object())
    backend = Scripted()
    agent.learning_factory = factory(backend)
    spec, channel = SPEC, "terminal"
    if setup == "off":
        ws.save_config({"learning": {"mode": "off"}})
    elif setup == "heartbeat":
        channel = "heartbeat"
    elif setup == "api":
        spec = BrainSpec("anthropic", "anthropic")
    else:
        monkeypatch.setenv("MISHMISH_HELPER", "1")
    agent._look_back(types.SimpleNamespace(spec=spec), "terminal", channel, lambda e: None)
    agent.wait_for_learning()
    assert not backend.prompts


def test_a_brain_that_cannot_be_reached_costs_nothing(ws):
    talk(ws, "terminal", ("I prefer short answers", "ok"))
    agent = Agent(ws, provider=object())
    agent.learning_factory = factory(Scripted(fail=True))
    said = []
    agent._look_back(types.SimpleNamespace(spec=SPEC), "terminal", "terminal", lambda e: said.append(e))
    agent.wait_for_learning()
    assert not said and not learning.preferences(ws)


def test_a_log_that_started_over_is_read_from_its_new_start(ws):
    talk(ws, "terminal", ("a", "b"), ("c", "d"))
    fresh, total = learning.pending(ws, "terminal", 99)
    assert total == 4 and len(fresh) == 4


def test_old_chats_are_read_in_windows_newest_last(ws):
    for i in range(20):
        talk(ws, "terminal", (f"question {i}", f"answer {i}"))
    windows = learning.history(ws)
    assert len(windows) == 3 and windows[-1][1][-1]["text"] == "answer 19"
    assert sum(1 for _, w in windows for e in w if e["role"] == "user") == 20


def test_catching_up_reads_every_window_and_adds_up(ws):
    talk(ws, "terminal", ("keep it short", "ok"))
    backend = Scripted()
    found = learning.learn_from_history(ws, SPEC, factory=factory(backend))
    assert len(backend.prompts) == 1 and len(found.preferences) == 2
    assert "Short answers" in learning.summary(found)
    assert learning.summary(learning.Learned()).startswith("Nothing new")


def test_the_terminal_command(ws):
    assert "verbose" in learning_setting(ws, "/learning")
    assert "quiet" in learning_setting(ws, "/learning quiet") and learning.mode(ws) == "quiet"
    assert "Say /learning" in learning_setting(ws, "/learning loud") and learning.mode(ws) == "quiet"
    learning_setting(ws, "/learning off")
    assert ws.config["learning"]["mode"] == "off"


def test_the_dashboard_shows_and_forgets_what_it_knows(ws):
    learning.save(ws, REPLY)
    assert [p["trait"] for p in actions.preferences_view(ws)] == ["Short answers", "Rejects emojis"]
    actions.forget_preference(ws, "short answers")
    assert [p["trait"] for p in actions.preferences_view(ws)] == ["Rejects emojis"]
    with pytest.raises(ValueError):
        actions.forget_preference(ws, "nothing")


def test_catching_up_from_the_dashboard(ws, monkeypatch):
    said = []
    monkeypatch.setattr(learning, "main_spec", lambda w: None)
    assert actions.learn_task(ws, said.append) is False and "Codex or Claude Code" in said[0]
    monkeypatch.setattr(learning, "main_spec", lambda w: SPEC)
    said.clear()
    assert actions.learn_task(ws, said.append) is True and "no past chats" in said[0]
    talk(ws, "terminal", ("keep it short", "ok"))
    assert actions.learn_task(ws, said.append, factory(Scripted())) is True
    assert any("Short answers" in line for line in said)


def test_the_setting_has_a_default_the_page_can_show():
    assert DEFAULT_CONFIG["learning"] == {"mode": "verbose", "every_turns": 3}


def test_a_mishmish_still_being_born_does_not_look_back(ws):
    (ws.root / "BOOTSTRAP.md").write_text("be born")
    talk(ws, "terminal", ("I prefer short answers", "ok"))
    agent = Agent(ws, provider=object())
    backend = Scripted()
    agent.learning_factory = factory(backend)
    agent._look_back(types.SimpleNamespace(spec=SPEC), "terminal", "terminal", lambda e: None)
    agent.wait_for_learning()
    assert not backend.prompts
