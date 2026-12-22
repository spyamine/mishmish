"""Presets: what may not answer is left out first, then the rest is ranked. Private lets nothing think outside this computer."""

import time

import pytest

from mishmish import (brain_cli, brains, chats, delegate, handoff, history_review, homestore, learning, legume, presets, quota_refresh, tools,
                      usage, voice)
from mishmish.agent import Agent
from mishmish.router import Router
from mishmish.safety import ALLOW, DENY

from test_brain_survival import FakeBackend, FakeLegume, out_of_usage, reading

LOCAL = {"qwen2.5:3b": 1000, "qwen3:30b-a3b": 1000}


@pytest.fixture
def team(ws, monkeypatch):
    """Codex first, Claude Code as an approved backup, one paid API brain, a bigger local model and the caretaker."""
    ws.save_config({"provider": "codex", "model": None})
    monkeypatch.setattr(brains, "program_path", lambda w, p: f"/fake/{p}")
    monkeypatch.setattr(legume, "installed_models", lambda w: dict(LOCAL))
    monkeypatch.setattr(legume, "models_here", lambda w: set(LOCAL))
    monkeypatch.setattr(legume, "free_memory_gb", lambda: 64)
    monkeypatch.setattr(usage, "read_codex", lambda home=None: None)
    monkeypatch.setattr(presets.urllib.request, "getproxies", dict)
    homestore.set_consent("claude_code", True)
    ws.save_config({"brains": {"mode": "auto", "worker": {"model": "qwen3:30b-a3b"}, "items": {"openai": {"cap_usd": 20}}}})
    made = {name: FakeBackend(name) for name in ("codex", "claude_code")}
    made |= {name: FakeLegume(reply=f"{name} here") for name in ("openai", "anthropic", "worker", "legume")}
    asked = []

    def factory(w, spec):
        asked.append(spec.name)
        return made[spec.name]

    agent = Agent(ws, router=Router(ws, sleep=lambda s: None, factory=factory))
    agent.asked = asked
    return agent, made


def names(ws):
    return [s.name for s in brains.resolve_chain(ws)]


def goes_to(ws):
    ws.reload()
    spec = Router(ws).expected()
    return spec.name if spec else None


def preset(ws, name, **more):
    ws.save_config({"brains": {"preset": name, **more}})


# ----------------------------------------------------------------------------- filter, then rank
USUAL = ["codex", "claude_code", "openai", "worker", "legume"]


@pytest.mark.parametrize("name, order", [
    ("off", USUAL), ("auto", USUAL), ("nonsense", ["worker", "legume"]), ({"x": 1}, ["worker", "legume"]),
    ("best", ["codex", "claude_code", "openai", "worker", "legume"]),
    ("economy", ["worker", "codex", "claude_code", "openai", "legume"]),
    ("private", ["worker", "legume"]),
])
def test_each_preset_orders_the_same_brains(team, ws, name, order):
    before = brains.resolve_chain(ws)
    preset(ws, name)
    assert names(ws) == order and names(ws) == order  # and always the same
    if name in ("off", "auto"):
        assert brains.resolve_chain(ws) == before


@pytest.mark.parametrize("name, codex_model", [("best", "strong"), ("economy", "everyday"), ("auto", None)])
def test_best_and_economy_choose_the_model_unless_you_did(team, ws, name, codex_model):
    ws.save_config({"brains": {"models": {"codex": {"everyday": "small", "strong": "big"}}}})
    preset(ws, name)
    assert brains.resolve_chain(ws)[names(ws).index("codex")].model == ("big" if codex_model == "strong" else "small")
    ws.save_config({"brains": {"models": {"codex": {"chat": "strong" if name == "economy" else "everyday"}}}})
    assert brains.resolve_chain(ws)[names(ws).index("codex")].model == ("big" if name == "economy" else "small")
    ws.save_config({"brains": {"level": "strong"}})
    assert brains.resolve_chain(ws)[names(ws).index("codex")].model == "big"


def out(key, kind="limit"):
    homestore.set_cooldown(key, time.time() + 3600, kind, "out")


@pytest.mark.parametrize("name, setup, first", [
    ("economy", lambda ws, mp: None, "worker"),
    ("economy", lambda ws, mp: mp.setattr(legume, "installed_models", lambda w: None), "codex"),  # local outage
    ("best", lambda ws, mp: out("codex:default"), "claude_code"),  # exhausted quota
    ("best", lambda ws, mp: homestore.save_usage("codex:default", reading(97)), "claude_code"),  # nearly
    ("best", lambda ws, mp: (out("codex:default"), homestore.set_consent("claude_code", False)), "openai"),  # no consent
    ("economy", lambda ws, mp: (mp.setattr(legume, "installed_models", lambda w: None), mp.setattr(brains, "program_path", lambda w, p: None)), "openai"),
    ("private", lambda ws, mp: None, "worker"),
    ("private", lambda ws, mp: mp.setattr(legume, "free_memory_gb", lambda: 0), "legume"),
    ("private", lambda ws, mp: ws.save_config({"brains": {"prefer": "codex"}}), "worker"),  # what you put first doesn't outrank it
])
def test_the_next_brain_is_the_first_that_may_and_can(team, ws, monkeypatch, name, setup, first):
    preset(ws, name)
    setup(ws, monkeypatch)
    assert goes_to(ws) == first


def test_an_unknown_price_comes_after_a_known_one_and_is_not_zero(team, ws):
    ws.save_config({"brains": {"items": {"openai": {"cap_usd": 20}, "anthropic": {"cap_usd": 20, "price": {"input": 3, "output": 15}}}}})
    preset(ws, "economy")
    assert presets.price(ws, "openai") is None and presets.price(ws, "anthropic") == 18
    assert names(ws) == ["worker", "codex", "claude_code", "anthropic", "openai", "legume"]
    ws.save_config({"brains": {"items": {"openai": {"price": {"input": 1, "output": 2}}}}})
    assert names(ws)[3:5] == ["openai", "anthropic"]
    ws.save_config({"brains": {"items": {"openai": {"price": {"input": 1, "output": None}}}}})
    assert presets.price(ws, "openai") is None


def test_you_can_say_what_a_paid_brain_costs_everywhere_the_same(team, ws, monkeypatch, capsys):
    from mishmish import dashboard_actions as actions
    from mishmish.cli import main

    monkeypatch.chdir(ws.root.parent)
    monkeypatch.setattr(brain_cli, "identity", lambda *a, **k: {})
    ws.save_config({"brains": {"items": {"anthropic": {"cap_usd": 5}}}})
    preset(ws, "economy")
    assert names(ws)[-3:] == ["anthropic", "openai", "legume"] and "mishmish brain price openai" in brain_cli.why_text(ws)
    assert main(["brain", "price", "openai", "1.25", "10"]) == 0 and "$1.25" in capsys.readouterr().out
    ws.reload()
    assert presets.price(ws, "openai") == 11.25 and names(ws)[-3:] == ["openai", "anthropic", "legume"]
    assert brains._cap(brains.settings(ws)["items"]["openai"]) == 20  # the cap stays
    shown = actions.brain_action(ws, "price", {"name": "anthropic", "input": 1, "output": 2})["brains"]
    assert next(k for k in shown["known"] if k["name"] == "anthropic")["price"] == {"input": 1.0, "output": 2.0}
    assert names(ws)[-3:] == ["anthropic", "openai", "legume"]
    assert "$1.25" in brain_cli.chat_command(ws, "/brain price")
    brain_cli.chat_command(ws, "/brain price openai off")
    assert presets.price(ws, "openai") is None
    for wrong in (["codex", "1", "2"], ["openai", "x", "2"], ["openai", "-1", "2"], ["openai", "nan", "2"], ["openai", "1"]):
        with pytest.raises(ValueError):
            brain_cli.set_price(ws, *wrong)
    monkeypatch.setenv("MISHMISH_TURN", "1")
    with pytest.raises(ValueError, match="Only you"):
        brain_cli.set_price(ws, "openai", "0", "0")


@pytest.mark.parametrize("placed", [{"chain": ["openai", "codex", "worker", "legume"]}, {"project_order": ["openai", "codex", "worker", "claude_code"]},
                                    {"order": ["openai", "codex", "worker"]}])
def test_an_order_you_gave_is_only_filtered(team, ws, placed):
    ws.save_config({"brains": placed})
    yours = names(ws)
    for name in ("best", "economy"):
        preset(ws, name)
        assert names(ws) == yours
    preset(ws, "private")
    assert names(ws) == ["worker", "legume"]


def test_the_brain_you_put_first_and_the_account_you_chose_stay(team, ws):
    from mishmish import accounts

    accounts.add("claude_code", "work")
    ws.save_config({"brains": {"prefer": "claude_code", "accounts": {"claude_code": "work"}}})
    preset(ws, "economy")
    assert names(ws)[0] == "claude_code"
    assert {s.account for s in brains.resolve_chain(ws) if s.name == "claude_code"} == {"work"}  # never a second account


@pytest.mark.parametrize("mode", ["ask", "off"])
def test_without_automatic_switching_the_first_brain_stays_home(team, ws, mode):
    preset(ws, "economy", mode=mode)
    assert names(ws) == ["codex", "worker", "claude_code", "openai", "legume"] and goes_to(ws) == "codex"


def test_asking_first_still_holds_with_a_preset(team, ws):
    agent, made = team
    preset(ws, "best", mode="ask")
    out("codex:default")
    asked = []
    assert "worker here" in agent.run("hello", approver=lambda r: asked.append(r) or DENY)
    assert len(asked) == 1 and made["claude_code"].prompts == []


def test_a_brain_that_cannot_be_confined_does_not_answer_in_a_group(team, ws):
    agent, made = team
    preset(ws, "best")
    for name in ("codex", "claude_code"):
        made[name].confines = False
    ws.save_config({"telegram": {"allowed_user_ids": [1]}})
    turn_to = agent.run("hello", session_id="telegram-9", channel="telegram")
    assert made["codex"].prompts == made["claude_code"].prompts == [] and "here" in turn_to


# ----------------------------------------------------------------------------- handing over
def test_a_switch_between_vendors_hands_over_once_with_each_preset(team, ws):
    agent, made = team
    preset(ws, "best")
    made["codex"].script = ["first answer", out_of_usage()]
    agent.run("remember the blue door")
    assert agent.run("and now?") == "ok"
    [prompt] = made["claude_code"].prompts
    assert "<handoff>" in prompt and "blue door" in prompt and len(made["codex"].prompts) == 2


# ----------------------------------------------------------------------------- private
@pytest.fixture
def tripwire(monkeypatch):
    """Anything that would leave this computer is written down, and doesn't happen."""
    import socket
    import subprocess

    tried = []

    def no(what):
        def refuse(*args, **kwargs):
            tried.append((what, str(args[:1])[:200]))
            raise OSError("nothing may leave")
        return refuse

    monkeypatch.setattr(socket.socket, "connect", no("socket"))
    monkeypatch.setattr(socket, "create_connection", no("socket"))
    real = subprocess.Popen.__init__

    def popen(self, args, *more, **kwargs):
        if any(str(part).startswith("/fake/") for part in (args if isinstance(args, (list, tuple)) else [args])):
            tried.append(("program", str(args)[:200]))
            raise OSError("nothing may leave")
        return real(self, args, *more, **kwargs)

    monkeypatch.setattr(subprocess.Popen, "__init__", popen)
    return tried


def test_private_makes_no_outbound_processing_calls(team, ws, tripwire, monkeypatch, tmp_path):
    agent, made = team
    preset(ws, "private")
    helped = []
    agent.helper_factory = agent.learning_factory = lambda w, spec, stop: helped.append(spec.name)
    ws.save_config({"learning": {"mode": "verbose", "every_turns": 1}})
    (ws.root / "BOOTSTRAP.md").unlink(missing_ok=True)
    assert agent.run("I always prefer tabs. Fix the build.") == "worker here"
    agent.wait_for_learning()
    out_reply = agent.run("again", channel="heartbeat", session_id="heartbeat")
    assert "here" in out_reply
    # helpers, tracked work and one-off jobs
    for program in brains.PROGRAMS:
        with pytest.raises(delegate.DelegationError, match="Private"):
            delegate.helper_spec(ws, program)
        assert "Private" in agent.delegate(program, "do it", approver=lambda r: ALLOW)
        assert "Private" in agent.delegate_command(program, "do it")
    # learning
    assert learning.main_spec(ws) is None and "Private" in learning.no_brain(ws)
    said = []
    history_review.review(ws, ask=lambda q: "y", say=said.append, factory=agent.learning_factory)
    assert "Private" in said[0]
    # voice
    recording = tmp_path / "a.wav"
    recording.write_bytes(b"x")
    monkeypatch.setattr(voice, "settings", lambda: {**voice.DEFAULTS, "engine": "openai"})
    monkeypatch.setattr(voice, "openai_key", lambda w=None: "sk-test")
    monkeypatch.setattr(voice, "_transcribe_openai", lambda *a: helped.append("voice"))
    with pytest.raises(voice.VoiceError, match="Private"):
        voice.transcribe(recording, ws)
    # what looks at accounts by itself
    assert not quota_refresh.refresh_if_stale(ws) and quota_refresh.rehome_if_exhausted(ws) is None
    agent.router.sweep_logins(force=True)
    # and when the local one fails
    for name in ("worker", "legume"):
        made[name].step = lambda *a: (_ for _ in ()).throw(ConnectionError("gone"))
    reply = agent.run("hello?")
    assert "Private is on" in reply and "didn't answer" in reply and "ready" not in reply and "Last error: gone" in reply
    assert helped == [] and tripwire == [] and set(agent.asked) <= {"worker", "legume"}
    assert made["codex"].prompts == made["claude_code"].prompts == []


@pytest.mark.parametrize("kind", ["codex", "claude_code", "anthropic", "openai"])
def test_no_brain_can_be_made_for_another_place_while_private(team, ws, kind):
    spec = brains._spec(ws, kind, kind, "main")
    preset(ws, "private")
    with pytest.raises(PermissionError, match="Private"):
        brains.build_provider(ws, spec)
    assert brains.health(ws, spec).status == "off"


def test_work_accepted_before_private_does_not_start_after(team, ws):
    """The worker was chosen an hour ago, by something that read the settings then."""
    from mishmish.workspace import Workspace

    earlier = Workspace(ws.root)
    spec = delegate.helper_spec(earlier, "codex")
    preset(ws, "private")
    built = []
    result = delegate.run_helper(earlier, "codex", "x", "terminal", lambda k, d: None, factory=lambda *a: built.append(a), spec=spec)
    assert not result.ok and "Private" in result.error and built == [] and not result.launched


@pytest.mark.parametrize("url, fine", [
    ("http://127.0.0.1:11434", True), ("http://localhost:11434", True), ("http://[::1]:11434", True), ("http://127.0.0.1.evil.example:11434", False),
    ("http://192.168.1.4:11434", False), ("https://ollama.com", False), ("http://0.0.0.0@evil.example", False), ("nonsense", False)])
def test_only_an_address_on_this_computer_counts_as_local(team, ws, monkeypatch, url, fine):
    monkeypatch.delenv("MISHMISH_OLLAMA_URL")
    preset(ws, "private", ollama_url=url)
    assert bool(names(ws)) is fine


def test_a_proxy_in_between_is_not_local(team, ws, monkeypatch):
    preset(ws, "private")
    monkeypatch.setattr(presets.urllib.request, "getproxies", lambda: {"http": "http://proxy.example:8080"})
    monkeypatch.setattr(presets.urllib.request, "proxy_bypass", lambda host: False)
    assert names(ws) == [] and "NO_PROXY" in presets.nobody(ws)


@pytest.mark.parametrize("model", ["gpt-oss:120b-cloud", "kimi-k2:cloud"])
def test_a_model_on_ollamas_servers_is_not_local(team, ws, model):
    ws.save_config({"brains": {"worker": {"model": model}}})
    preset(ws, "private")
    assert names(ws) == ["legume"]


@pytest.mark.parametrize("here", [{"qwen2.5:3b"}, None])
def test_a_renamed_cloud_model_is_found_and_not_knowing_is_a_no(team, ws, monkeypatch, here):
    preset(ws, "private")
    monkeypatch.setattr(legume, "models_here", lambda w: here)
    with pytest.raises(PermissionError, match="Ollama"):
        brains.build_provider(ws, brains.resolve_chain(ws)[0])


def test_with_nothing_local_it_says_why_and_sends_nothing(team, ws, monkeypatch):
    agent, made = team
    monkeypatch.setattr(legume, "installed_models", lambda w: None)
    preset(ws, "private")
    reply = agent.run("hello")
    assert "Private is on" in reply and "Ollama server isn't running" in reply and "brain add legume" in reply and agent.asked == []
    ws.save_config({"brains": {"chain": ["codex"]}})
    assert "Your list has no model" in agent.run("hello") and agent.asked == []


def test_a_brain_made_before_private_is_not_used_after(team, ws, monkeypatch):
    """The router keeps what it built. The model can move to another computer, or be found out to run on one."""
    agent, made = team
    preset(ws, "economy")
    agent.run("hello")
    monkeypatch.setattr(legume, "models_here", lambda w: set())
    preset(ws, "private")
    before = len(made["worker"].seen_system)
    assert "Private is on" in agent.run("secret") and len(made["worker"].seen_system) == before
    assert not homestore.cooldown(brains._spec(ws, "worker", "ollama", "worker").key)


def test_a_message_sent_in_private_stays_so_when_it_is_turned_off_meanwhile(team, ws):
    agent, made = team
    preset(ws, "private")

    def fails(*args):
        brain_cli.set_preset(ws, "off")  # you, on the page, while it works
        raise ConnectionError("gone")

    made["worker"].step = made["legume"].step = fails
    reply = agent.run("the red key")
    assert made["codex"].prompts == made["claude_code"].prompts == [] and "nothing was sent" in reply
    assert all(entry.get("private") for entry in handoff.entries(ws, "terminal"))
    agent.run("hello")
    assert "red key" not in made["codex"].prompts[-1]


@pytest.mark.parametrize("moved", [True, False])
def test_a_local_brain_that_moved_away_forgets_what_it_heard_in_private(team, ws, monkeypatch, moved):
    agent, made = team
    heard = []
    step = made["worker"].step
    made["worker"].step = lambda system, messages, tools: heard.append(str(messages)) or step(system, messages, tools)
    preset(ws, "private")
    agent.run("the red key")
    if moved:
        monkeypatch.setenv("MISHMISH_OLLAMA_URL", "http://192.168.1.4:11434")
    preset(ws, "economy")
    agent.run("hello again")
    assert len(heard) == 2 and ("red key" in heard[-1]) is not moved


# ----------------------------------------------------------------------------- leaving private
def test_what_was_said_in_private_is_not_handed_on(team, ws):
    agent, made = team
    agent.run("open talk about the garden")
    preset(ws, "private")
    agent.run("my secret is the red key")
    agent.run("and another private thing")
    preset(ws, "off")
    agent.run("what did I say?")
    prompt = made["codex"].prompts[-1]
    assert "red key" not in prompt and "another private" not in prompt and prompt.count("while Private was on") == 1
    # nor is it learned from, reviewed, or looked up later
    everything = str(learning.pending(ws, "terminal", 0)) + str(learning.history(ws)) + str(history_review.windows(ws))
    assert "garden" in everything and "red key" not in everything
    assert "red key" in str(handoff.entries(ws, "terminal"))  # it's still yours to read
    assert chats.archive(ws, "terminal", "A chat")
    tools.set_turn("terminal", "terminal")
    assert chats._recall_chats(ws, {"query": "red key"}) == "No saved chats match."
    preset(ws, "private")
    assert "A chat" in chats._recall_chats(ws, {"query": "red key"})


def test_a_request_saved_in_private_waits_for_your_yes(team, ws):
    preset(ws, "private")
    tools.set_turn("terminal", "terminal")
    legume.add_to_queue(ws, "tell nobody about the red key")
    assert legume.held(ws, legume.queued(ws)[0]) is None
    preset(ws, "off")
    assert "Private" in legume.held(ws, legume.queued(ws)[0])


# ----------------------------------------------------------------------------- choosing and explaining it
def test_only_you_choose_it(team, ws, monkeypatch):
    from mishmish import chat_settings

    assert not any("preset" in setting for setting in chat_settings.allowed_settings())
    brain_cli.set_preset(ws, "private")
    monkeypatch.setenv("MISHMISH_TURN", "1")
    with pytest.raises(ValueError, match="Only you"):
        brain_cli.set_preset(ws, "off")
    assert presets.private(ws)


def test_off_here_holds_when_this_computer_has_another(team, ws):
    homestore.set_computer_brains({"preset": "private"})
    ws.reload()
    assert presets.private(ws)
    brain_cli.set_preset(ws, "off")
    assert presets.chosen(ws) is None and names(ws) == USUAL


def test_a_project_cannot_choose_it_for_you(team, ws):
    import json

    preset(ws, "private")
    path = ws.root / "config.json"
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "brains": {"preset": "off"}}), encoding="utf-8")
    ws.reload()
    assert presets.private(ws)


def test_it_explains_every_brain(team, ws):
    from mishmish import accounts

    accounts.add("codex", "work")
    preset(ws, "economy")
    why = {row["entry"]: row for row in presets.explain(ws)}
    assert why["worker"]["why"] == "costs nothing" and "price isn't known" in why["openai"]["why"]
    assert why["codex@work"]["place"] is None and "only you change accounts" in why["codex@work"]["why"]
    homestore.set_consent("claude_code", False)
    ws.save_config({"brains": {"blocked": ["openai"]}})
    why = {row["entry"]: row["why"] for row in presets.explain(ws)}
    assert "blocked" in why["openai"] and "haven't said" in why["claude_code@default"]
    preset(ws, "private")
    assert "thinks outside this computer" in {r["entry"]: r["why"] for r in presets.explain(ws)}["codex@default"]


def test_the_commands_and_the_page_say_the_same(team, ws, monkeypatch, capsys):
    from mishmish import dashboard_actions as actions
    from mishmish.cli import main

    monkeypatch.chdir(ws.root.parent)
    monkeypatch.setattr(brain_cli, "identity", lambda *a, **k: {})
    assert main(["brain", "preset", "economy"]) == 0 and "Preset: economy" in capsys.readouterr().out
    ws.reload()
    assert "costs nothing" in brain_cli.chat_command(ws, "/brain why") and "economy" in brain_cli.chat_command(ws, "/brain preset")
    assert main(["brain", "why"]) == 0 and "Local worker" in capsys.readouterr().out
    shown = actions.brain_action(ws, "preset", {"preset": "private"})
    assert "Telegram" in shown["message"] and shown["brains"]["preset"] == "private"
    assert [row["entry"] for row in shown["brains"]["why"] if row["place"]] == ["worker", "legume"]
    with pytest.raises(ValueError):
        brain_cli.set_preset(ws, "secret")


def test_a_brain_cannot_change_it_for_every_project_or_with_config(team, ws, monkeypatch, capsys):
    from mishmish.cli import main

    monkeypatch.chdir(ws.root.parent)
    homestore.set_computer_brains({"preset": "private"})
    brain_cli.set_preset(ws, "off")
    monkeypatch.setenv("MISHMISH_TURN", "1")
    with pytest.raises(ValueError, match="Only you"):
        brain_cli.everywhere(ws)
    for key, value in (("brains.preset", "off"), ("brains.preset.x", "1"), ("brains", "{}"), ("brains.use_results", "true")):
        assert main(["config", key, value]) == 1 and "Only you" in capsys.readouterr().out
    monkeypatch.delenv("MISHMISH_TURN")
    assert "Private stays on in the others" in brain_cli.everywhere(ws)
    ws.reload()
    assert homestore.computer_brains()["preset"] == "private" and presets.chosen(ws) is None  # here it's off, as you said


def test_best_account_is_not_looked_up_in_private(team, ws):
    preset(ws, "private")
    with pytest.raises(ValueError, match="Private"):
        brain_cli.prefer_best(ws, "codex")


@pytest.mark.parametrize("model, fine", [("home", True), ("Home", True), ("home:latest", True), ("alias", False), ("alias:latest", False), ("ALIAS", False),
                                         ("not-there", False), ("home:7b", False)])
def test_a_model_is_matched_by_the_name_ollama_uses(ws, monkeypatch, model, fine):
    """`alias` runs elsewhere under a name of your own. Ollama lists it as alias:latest."""
    monkeypatch.setattr(presets.urllib.request, "getproxies", dict)
    monkeypatch.setattr(legume, "http_json", lambda *a, **k: {"models": [{"name": "home:latest"}, {"name": "alias:latest", "remote_host": "https://ollama.com"}]})
    ws.save_config({"brains": {"preset": "private", "worker": {"model": model}}})
    spec = next(s for s in brains.usual_chain(ws) if s.role == "worker")
    assert (presets.refusal(ws, spec, ask=True) is None) is fine
