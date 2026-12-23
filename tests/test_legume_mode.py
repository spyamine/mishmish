"""Legume mode: setting it up for this computer, what it can answer, and finishing queued work once a brain is back."""

import time
import types

import pytest

from mishmish import brain_cli, brains, handoff, homestore, legume
from mishmish import dashboard_actions as actions
from mishmish.agent import Agent
from tests.test_brain_survival import FakeBackend, FakeLegume, out_of_usage, world  # noqa: F401  (a fixture)


def computer(ram, gpu=None, disk=200.0, vram=None):
    return legume.Machine(ram, disk, gpu, vram, 8, "Linux")


def chatted(ws):
    handoff.append(ws, "terminal", "user", "hello")
    handoff.append(ws, "terminal", "assistant", "hi", "codex")


@pytest.fixture(autouse=True)
def born(ws, monkeypatch):
    (ws.root / "BOOTSTRAP.md").unlink(missing_ok=True)
    monkeypatch.setattr(legume, "machine", lambda fresh=False: computer(16, "Apple silicon"))


# ----------------------------------------------------------------------------- the best model for this computer
@pytest.mark.parametrize("m, best", [
    (computer(4), "qwen2.5:1.5b"),
    (computer(8), "qwen3:4b"),
    (computer(15.7), "qwen3:8b"),  # a "16 GB" computer reports a little less
    (computer(32, "Apple silicon"), "qwen3:14b"),
    (computer(32), "qwen3:8b"),  # no graphics chip: the large one would be too slow
    (computer(32, vram=12), "qwen3:14b"),  # a big enough graphics card makes up for it
    (computer(32, "Apple silicon", disk=6), "qwen3:4b"),  # not enough disk for the bigger downloads
    (computer(2), None),
    (computer(None), None),
])
def test_it_proposes_the_biggest_model_this_computer_carries(m, best):
    found = legume.recommended(m)
    assert (found.name if found else None) == best


def test_the_choices_say_what_fits_and_what_is_in_use(ws, monkeypatch):
    lines = legume.choice_lines(ws, computer(8), {"qwen3:4b": 1})
    assert "8 GB of memory" in lines[0] and "qwen3:4b" in lines[1]
    assert any("qwen3:4b" in l and "recommended" in l and "in use" in l for l in lines)
    assert any("qwen3:14b" in l and "needs about 32 GB" in l for l in lines)


def test_the_best_downloaded_model_is_used_and_the_old_one_still_counts(ws):
    spec = next(s for s in brains.resolve_chain(ws) if s.role == "legume")
    assert legume.legume_model(ws, spec, {"qwen2.5:3b": 1, "llama:7b": 1}) == "qwen2.5:3b"
    assert legume.legume_model(ws, spec, {"qwen2.5:3b": 1, "qwen3:8b": 1}) == "qwen3:8b"
    assert legume.legume_model(ws, spec, {"llama:7b": 1}) is None  # not one it knows: you choose it yourself


def test_a_better_model_is_offered_once_to_someone_who_already_used_mishmish(ws):
    m, have = computer(16, "Apple silicon"), {"qwen2.5:3b": 1}
    assert legume.upgrade_offer(ws, m, have) is None  # brand new: nothing to update from
    chatted(ws)
    assert legume.upgrade_offer(ws, m, have).name == "qwen3:8b"
    legume.mark_offered(ws, "qwen3:8b")
    assert legume.upgrade_offer(ws, m, have) is None
    assert legume.upgrade_offer(ws, computer(32, "Apple silicon"), have).name == "qwen3:14b"  # a new computer: a new offer


def test_a_model_you_picked_yourself_is_never_second_guessed(ws):
    chatted(ws)
    ws.save_config({"brains": {"legume": {"model": "llama3.2:3b"}}})
    assert legume.better_choice(ws, computer(16, "Apple silicon"), {}) is None
    ws.save_config({"brains": {"legume": {"model": None, "enabled": False}}})
    assert legume.better_choice(ws, computer(16, "Apple silicon"), {}) is None  # turned off: left off


def test_the_offer_sets_up_the_best_model_when_you_say_yes(ws, monkeypatch):
    chatted(ws)
    monkeypatch.setattr(legume, "installed_models", lambda w: {})
    calls = []
    monkeypatch.setattr(brain_cli, "add_local", lambda w, role, model, say, confirm, **k: calls.append(model) or 0)
    said = []
    brain_cli.offer_better_legume(ws, lambda q: "yes", said.append)
    assert calls == ["qwen3:8b"] and "isn't set up yet" in said[0]
    brain_cli.offer_better_legume(ws, lambda q: "yes", said.append)
    assert calls == ["qwen3:8b"]  # asked once


def test_saying_later_keeps_nothing_but_the_answer(ws, monkeypatch):
    chatted(ws)
    monkeypatch.setattr(legume, "installed_models", lambda w: {})
    said = []
    brain_cli.offer_better_legume(ws, lambda q: "later", said.append)
    assert "/legume" in said[-1] and legume.upgrade_offer(ws) is None


# ----------------------------------------------------------------------------- installing Ollama and the model
def test_ollama_is_installed_and_started_when_you_agree(ws, monkeypatch):
    state = {"installed": False, "running": False}
    monkeypatch.setattr(legume.shutil, "which", lambda name: "/bin/ollama" if state["installed"] else None)
    from mishmish import brain_cli as cli_module

    monkeypatch.setattr(cli_module.shutil, "which", lambda name: "/bin/ollama" if state["installed"] else None)
    monkeypatch.setattr(legume, "installer", lambda: legume.Installer(["install-it"], "with a test"))
    monkeypatch.setattr(legume, "installed_models", lambda w: ({"qwen3:8b": 1} if state["running"] else None))
    monkeypatch.setattr(legume, "start_server", lambda w: state.update(running=True) or True)
    monkeypatch.setattr(legume, "tool_call_test", lambda w, m: (True, "passed"))
    ran, asked, said = [], [], []

    def install(command):
        ran.append(command)
        state["installed"] = True
        return 0

    assert brain_cli.add_local(ws, "legume", None, said.append, lambda q: asked.append(q) or True, install=install) == 0
    assert ran == [["install-it"]] and "Install it now with a test?" in asked[0]
    assert ws.config["brains"]["legume"]["model"] == "qwen3:8b"


def test_nothing_is_installed_without_a_yes_or_an_installer(ws, monkeypatch):
    monkeypatch.setattr(legume, "installed_models", lambda w: None)
    monkeypatch.setattr(brain_cli.shutil, "which", lambda name: None)
    monkeypatch.setattr(legume, "installer", lambda: legume.Installer(["install-it"], "with a test"))
    ran, said = [], []
    assert brain_cli.add_local(ws, "legume", None, said.append, lambda q: False, install=ran.append) == 1
    assert not ran and "Nothing was changed" in said[-1]
    said.clear()
    assert brain_cli.add_local(ws, "legume", None, said.append, lambda q: True) == 1  # a chat can't install software
    assert "ollama.com/download" in said[-1]


def test_ollama_that_is_installed_but_stopped_is_started(ws, monkeypatch):
    started = []
    up = {"on": False}
    monkeypatch.setattr(legume, "installed_models", lambda w: {} if up["on"] else None)
    monkeypatch.setattr(legume.shutil, "which", lambda name: "/bin/ollama")
    assert legume.start_server(ws, wait=1, popen=lambda cmd, **k: (started.append(cmd), up.update(on=True)), sleep=lambda s: None)
    assert started == [["/bin/ollama", "serve"]]


def test_choosing_by_number_or_name(ws, monkeypatch):
    picked = []
    monkeypatch.setattr(brain_cli, "add_local", lambda w, role, model, say, confirm, **k: picked.append(model) or 0)
    brain_cli.choose_legume(ws, "2", print)
    brain_cli.choose_legume(ws, "llama3.2:3b", print)
    brain_cli.choose_legume(ws, "best", print)
    assert picked == ["qwen3:4b", "llama3.2:3b", None]
    said = []
    assert brain_cli.choose_legume(ws, "9", said.append) == 1 and "from 1 to 4" in said[0]
    brain_cli.choose_legume(ws, "off", said.append)
    assert not any(s.role == "legume" for s in brains.resolve_chain(ws))


def test_the_chat_commands(ws, monkeypatch):
    monkeypatch.setattr(legume, "installed_models", lambda w: None)
    text = brain_cli.chat_command(ws, "/brain legume")
    assert "This computer" in text and "qwen3:8b" in text and "/legume N" in text
    assert brain_cli.chat_command(ws, "/legume") == text  # the shortcut
    assert "by itself" in brain_cli.chat_command(ws, "/brain resume auto") and legume.resume_mode(ws) == "auto"
    assert "Choose ask" in brain_cli.chat_command(ws, "/brain resume never")
    assert "Nothing is queued" in brain_cli.chat_command(ws, "/brain queue run")
    legume.add_to_queue(ws, "deploy")
    ws.update_brain_state({"queue_asked": 1})
    assert "any message" in brain_cli.chat_command(ws, "/brain queue run")
    assert ws.read_brain_state()["queue_asked"] == 0
    assert "/brain legume" in brain_cli.CHAT_USAGE


# ----------------------------------------------------------------------------- what it can answer while it stands in
def test_it_can_say_which_brains_are_out_and_when_they_return(world, ws):
    agent, made = world
    made["codex"].script = [out_of_usage()]
    homestore.set_consent("claude_code", False)
    made["legume"].calls = [("brain_status", {})]
    agent.run("when is codex back?")
    status = made["legume"].last_results[0][1].content
    assert "Codex: out until" in status and "waiting for a real brain" in status.lower()
    made["legume"].calls = [("mishmish_help", {"topic": "brains"})]
    agent.run("how do brains work?")
    assert "never going dead" in made["legume"].last_results[0][1].content
    assert "brain_status" in made["legume"].seen_system[0]


# ----------------------------------------------------------------------------- finishing the job later
def test_work_a_brain_ran_out_on_is_saved_for_when_one_is_back(world, ws):
    agent, made = world
    homestore.set_consent("claude_code", False)
    made["codex"].script = [out_of_usage()]
    said = []
    agent.run("refactor the parser", session_id="terminal", on_event=lambda e: said.append(e.data.get("text", "")))
    items = legume.queued(ws)
    assert [i["request"] for i in items] == ["refactor the parser"] and items[0]["session"] == "terminal"
    assert any("Saved to finish" in s for s in said)


def test_a_job_legume_queued_itself_is_not_saved_twice(world, ws):
    agent, made = world
    homestore.set_consent("claude_code", False)
    made["codex"].script = [out_of_usage()]
    made["legume"].calls = [("queue_request", {"request": "refactor the parser"})]
    agent.run("refactor the parser", session_id="terminal")
    assert len(legume.queued(ws)) == 1


def test_a_plain_chat_while_the_brains_are_out_is_not_queued(world, ws, monkeypatch):
    agent, made = world
    homestore.set_consent("claude_code", False)
    homestore.set_cooldown("codex:default", time.time() + 3600, "limit", "out")
    agent.run("hello there")
    assert not legume.queued(ws)


class Watched:
    """Enough of an agent for the watcher."""

    def __init__(self, ws, ready=True):
        self.ws, self.runs, self._running = ws, [], set()
        spec = brains.BrainSpec("codex", "codex")
        self.router = types.SimpleNamespace(expected=lambda: spec if ready else None)

    def run(self, text, session_id, channel, approver, person="", private=False):
        self.runs.append((text, session_id, channel, approver))
        return "done"


@pytest.fixture
def healthy(monkeypatch):
    monkeypatch.setattr(legume, "brain_health", lambda ws, spec, now=None: brains.Health("ready"))


def test_when_a_brain_is_back_it_says_so_once_and_asks_on_the_next_message(ws, healthy):
    legume.add_to_queue(ws, "deploy", "terminal", "terminal")
    told = []
    watcher = legume.Comeback(Watched(ws), told.append)
    assert watcher.check() == "told" and "is back" in told[0] and "1 request" in told[0]
    assert watcher.check() is None and len(told) == 1
    assert legume.queued(ws)  # nothing ran without you


def test_it_can_finish_the_queue_by_itself_where_it_was_asked(ws, healthy):
    ws.save_config({"brains": {"legume": {"resume": "auto"}}})
    legume.add_to_queue(ws, "deploy", "terminal", "terminal")
    legume.add_to_queue(ws, "write the report", "telegram:42", "telegram")
    agent, told = Watched(ws), []
    assert legume.Comeback(agent, told.append).check() == "finished"
    assert {(s, c) for _, s, c, _ in agent.runs} == {("terminal", "terminal"), ("telegram:42", "telegram")}
    assert all(approver is None for *_, approver in agent.runs)  # risky steps still need you
    assert "deploy" in agent.runs[0][0] and not legume.queued(ws) and "Finished" in told[0]


def test_it_waits_while_nothing_is_back_or_it_is_busy_or_you_said_off(ws, healthy):
    legume.add_to_queue(ws, "deploy")
    assert legume.Comeback(Watched(ws, ready=False), print).check() is None
    ws.save_config({"brains": {"legume": {"resume": "auto"}}})
    busy = Watched(ws)
    busy._running.add("terminal")
    assert legume.Comeback(busy, print).check() is None and not busy.runs
    ws.save_config({"brains": {"legume": {"resume": "off"}}})
    assert legume.Comeback(Watched(ws), print).check() is None and legume.queued(ws)


def test_work_that_fails_again_goes_back_in_the_queue(ws, healthy):
    ws.save_config({"brains": {"legume": {"resume": "auto"}}})
    legume.add_to_queue(ws, "deploy", "terminal", "terminal")
    agent, told = Watched(ws), []
    agent.run = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("out again"))
    legume.Comeback(agent, told.append).check()
    assert [i["request"] for i in legume.queued(ws)] == ["deploy"] and "Couldn't finish" in told[0]


# ----------------------------------------------------------------------------- the dashboard
def test_the_page_shows_this_computer_and_its_choices(ws, monkeypatch):
    monkeypatch.setattr(legume, "installed_models", lambda w: None)
    view = actions.legume_view(ws)
    assert view["machine"]["summary"].startswith("about 16 GB") and view["resume"] == "ask"
    assert [o["name"] for o in view["options"] if o["recommended"]] == ["qwen3:8b"]
    assert view["offer"] is None  # brand new
    chatted(ws)
    assert actions.legume_view(ws)["offer"]["name"] == "qwen3:8b"
    assert any("better legume model" in item["text"] for item in actions.attention(ws))
    actions.brain_action(ws, "legume-later", {})
    assert actions.legume_view(ws)["offer"] is None
    assert "by itself" in actions.brain_action(ws, "resume", {"mode": "auto"})["message"]


def test_the_page_never_installs_ollama_unless_you_ticked_it(ws, monkeypatch):
    monkeypatch.setattr(legume, "installed_models", lambda w: None)
    monkeypatch.setattr(brain_cli.shutil, "which", lambda name: None)
    monkeypatch.setattr(legume, "installer", lambda: legume.Installer(["false"], "with a test"))
    said = []
    assert actions.choose_legume_task(ws, "best", False, said.append) is False
    assert any("ollama.com/download" in line for line in said)


def test_you_are_told_how_many_requests_wait(world, ws):
    agent, *_ = world
    for request in ("deploy", "write the report", "check the dates"):
        legume.add_to_queue(ws, request, "terminal", "terminal")
    events = []
    agent.run("hi", on_event=events.append)  # nobody here can answer a question, so it only says so
    assert "3 queued request(s)" in "".join(str(e.data.get("text")) for e in events)
