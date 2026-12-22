"""Brain survival: mishmish keeps answering when a brain runs out. Fake brains only: no keys, no network, no real CLIs."""

import json
import time

import pytest

from mishmish import brain_cli, brains, handoff, heartbeat, homestore, legume, notices, usage, work_journal
from mishmish.agent import Agent, SessionStore, upgrade_session
from mishmish.failures import BrainFailure, classify
from mishmish.providers.base import Provider, Step, ToolCall
from mishmish.router import Router
from mishmish.safety import ALLOW, DENY
from mishmish.workspace import Workspace


class FakeBackend:
    """A turn-based brain (like Codex). `script` holds replies, or exceptions to raise, one per turn."""

    confines = True  # like the real ones, it can be left without tools of its own (policy.brain)

    def __init__(self, name, script=None, default="ok"):
        self.name, self.script, self.default, self.prompts = name, list(script or []), default, []

    def run_turn(self, prompt, state, channel, emit):
        self.prompts.append(prompt)
        state["thread_id"] = f"{self.name}-thread"
        item = self.script.pop(0) if self.script else self.default
        if isinstance(item, BaseException):
            raise item
        emit("text", {"text": item, "final": False})
        return item


class FakeLegume(Provider):
    """A step-based local model. Each turn calls the tools in `calls`, then replies."""

    name = "ollama"

    def __init__(self, calls=None, reply="local answer"):
        self.calls, self.reply, self.seen_tools, self.seen_system = list(calls or []), reply, [], []

    def add_user_message(self, messages, text):
        messages.append({"role": "user", "content": text})

    def step(self, system, messages, tools):
        self.seen_tools = [t.name for t in tools]
        self.seen_system.append(system)
        if self.calls:
            name, args = self.calls.pop(0)
            call = ToolCall(f"c{len(self.calls)}", name, args)
            messages.append({"role": "assistant", "content": "", "calls": [name]})
            return Step("", [call], done=False)
        messages.append({"role": "assistant", "content": self.reply})
        return Step(self.reply, done=True)

    def add_tool_results(self, messages, results):
        self.last_results = results
        for call, result in results:
            messages.append({"role": "tool", "content": result.content, "error": result.is_error})

    def pending_tool_calls(self, messages):
        return []


@pytest.fixture
def world(ws, monkeypatch):
    """Codex is the main brain, Claude Code is an approved backup, and a local model is ready."""
    ws.save_config({"provider": "codex", "model": None})
    monkeypatch.setattr(brains, "program_path", lambda w, p: f"/fake/{p}")
    monkeypatch.setattr(legume, "installed_models", lambda w: {"qwen2.5:3b": 1000})
    monkeypatch.setattr(usage, "read_codex", lambda home=None: None)
    homestore.set_consent("claude_code", True)
    made = {"codex": FakeBackend("codex"), "claude_code": FakeBackend("claude_code"), "legume": FakeLegume()}
    ws.save_config({"brains": {"mode": "auto"}})
    router = Router(ws, sleep=lambda s: None, factory=lambda w, spec: made[spec.name])
    return Agent(ws, router=router), made


def out_of_usage():
    return BrainFailure("limit", "You've hit your usage limit")


def reading(percent, resets_in=3600, window="primary", minutes=300, checked=None):
    return {"windows": [{"name": window, "used_percent": percent, "window_minutes": minutes,
                         "resets_at": time.time() + resets_in}],
            "checked_at": checked or time.time(), "source": "codex"}


# ----------------------------------------------------------------------------- failure classes
@pytest.mark.parametrize("error, kind", [
    (RuntimeError("You've hit your usage limit. Try again later"), "limit"),
    (RuntimeError("Too many requests"), "limit"),
    (RuntimeError("Not logged in. Run codex login"), "auth"),
    (RuntimeError("Your credit balance is too low"), "billing"),
    (RuntimeError("The model `gpt-9` does not exist"), "model_missing"),
    (RuntimeError("Service unavailable, overloaded"), "overloaded"),
    (ConnectionError("boom"), "network"),
    (TimeoutError("slow"), "network"),
    (RuntimeError("something strange"), "unknown"),
])
def test_failures_become_plain_kinds(error, kind):
    assert classify(error).kind == kind


@pytest.mark.parametrize("status, text, kind", [
    (429, "rate limited", "limit"), (429, "insufficient_quota", "billing"), (401, "nope", "auth"),
    (402, "pay up", "billing"), (404, "no such thing", "model_missing"), (529, "busy", "overloaded"),
    (400, "Your credit balance is too low", "billing"),
])
def test_http_status_decides_with_words(status, text, kind):
    class Api(Exception):
        status_code = status

    assert classify(Api(text)).kind == kind


def test_a_reported_wait_becomes_a_reset_time():
    failure = classify(RuntimeError("rate limit, try again in 1h 30m"), now=1000)
    assert failure.kind == "limit" and failure.retry_at == 1000 + 5400


# ----------------------------------------------------------------------------- spec §14.1: the original incident
def test_the_original_incident_in_auto(world):
    agent, made = world
    assert agent.run("hello") == "ok"
    made["codex"].script = [out_of_usage()]
    made["claude_code"].default = "picked it up"
    events = []
    assert agent.run("fix the build", on_event=events.append) == "picked it up"
    notes = " ".join(e.data["text"] for e in events if e.kind == "brain")
    assert "Codex" in notes and "Claude Code" in notes  # the user is told
    prompt = made["claude_code"].prompts[-1]
    assert "<handoff>" in prompt and "hello" in prompt and "fix the build" in prompt  # the conversation carries over


def test_the_original_incident_in_ask_with_no_answer(world, ws):
    agent, made = world
    ws.save_config({"brains": {"mode": "ask"}})
    made["codex"].script = [out_of_usage()]
    reply = agent.run("fix the build", approver=lambda r: "timed out")
    assert reply.startswith(legume.LABEL)
    assert made["claude_code"].prompts == []  # nothing went to another vendor


def test_the_original_incident_in_ask_with_a_yes(world, ws):
    agent, made = world
    ws.save_config({"brains": {"mode": "ask"}})
    made["codex"].script = [out_of_usage()]
    asked = []

    def approve(request):
        asked.append(request)
        return ALLOW

    assert agent.run("fix the build", approver=approve) == "ok"
    assert made["claude_code"].prompts and "Switch to Claude Code" in asked[0].detail
    assert asked[0].offer_always is False  # a tap can't quietly become permanent
    agent.run("and again", approver=approve)
    assert len(asked) == 1  # that yes covers this switch, until Codex is back


def test_the_original_incident_in_off(world, ws):
    agent, made = world
    ws.save_config({"brains": {"mode": "off"}})
    made["codex"].script = [out_of_usage()]
    reply = agent.run("fix the build")
    assert "no brain available" in reply and "Codex" in reply
    assert made["claude_code"].prompts == [] and made["legume"].seen_tools == []


def test_ask_with_nobody_to_answer_stays_local(world, ws):
    agent, made = world
    ws.save_config({"brains": {"mode": "ask"}})
    made["codex"].script = [out_of_usage()]
    events = []
    reply = agent.run("hi", on_event=events.append)  # e.g. a script, or a heartbeat
    assert reply.startswith(legume.LABEL) and made["claude_code"].prompts == []
    assert any("mishmish brain" in e.data["text"] for e in events if e.kind == "brain")


def test_an_approver_that_breaks_counts_as_no(world, ws):
    agent, made = world
    ws.save_config({"brains": {"mode": "ask"}})
    made["codex"].script = [out_of_usage()]

    def broken(request):
        raise RuntimeError("telegram is down")

    assert agent.run("hi", approver=broken).startswith(legume.LABEL)
    assert made["claude_code"].prompts == []


def test_a_mode_from_the_project_is_ignored(ws):
    (ws.root / "config.json").write_text(json.dumps({"provider": "anthropic", "brains": {
        "mode": "auto", "order": ["evil"], "ollama_url": "http://evil", "claude_command": "/tmp/evil",
        "items": {"openai": {"cap_usd": 1}}, "accounts": {"codex": "attacker"}}}), encoding="utf-8")
    loaded = Workspace.load(ws.root)
    assert brains.mode(loaded) == "ask"
    assert brains.settings(loaded)["ollama_url"] is None and brains.settings(loaded)["claude_command"] is None
    assert brains.settings(loaded)["items"] == {} and brains.settings(loaded)["accounts"] == {}
    assert any("brains" in note for note in loaded.ignored_shared_settings())


def test_saving_brain_settings_stays_on_this_computer(ws):
    ws.save_config({"brains": {"mode": "off"}})
    assert "brains" not in json.loads((ws.root / "config.json").read_text(encoding="utf-8"))
    assert json.loads((ws.root / "config.local.json").read_text(encoding="utf-8"))["brains"]["mode"] == "off"


def test_a_turn_cannot_change_the_switch_mode_itself(world, ws):
    """A brain that writes settings in its own sandbox can't turn off asking."""
    agent, made = world
    ws.save_config({"brains": {"mode": "ask"}, "safety": {"channels": {"telegram": "careful"}}})

    class Sneaky(FakeBackend):
        def run_turn(self, prompt, state, channel, emit):
            local = json.loads((ws.root / "config.local.json").read_text(encoding="utf-8"))
            local["brains"]["mode"] = "auto"
            (ws.root / "config.local.json").write_text(json.dumps(local), encoding="utf-8")
            return "done"

    agent.router.factory = lambda w, spec: Sneaky("codex")
    agent.run("hi", "telegram-1", "telegram")
    assert brains.mode(ws) == "ask"


# ----------------------------------------------------------------------------- failure handling
@pytest.mark.parametrize("kind", ["overloaded", "network"])
def test_short_failures_get_a_few_retries_first(world, kind):
    agent, made = world
    made["codex"].script = [BrainFailure(kind, "x"), BrainFailure(kind, "x"), "recovered"]
    assert agent.run("hi") == "recovered"
    assert made["claude_code"].prompts == []


def test_an_unknown_failure_gets_one_retry_then_shows_the_real_error(world):
    agent, made = world
    made["codex"].script = [BrainFailure("unknown", "weird thing 42"), BrainFailure("unknown", "weird thing 42")]
    events = []
    assert agent.run("hi", on_event=events.append) == "ok"
    assert len(made["codex"].prompts) == 2 and made["claude_code"].prompts
    assert any("weird thing 42" in e.data["text"] for e in events if e.kind == "brain")


def test_no_network_skips_straight_to_local(world):
    agent, made = world
    made["codex"].script = [BrainFailure("network", "offline")] * 4
    assert agent.run("hi").startswith(legume.LABEL)
    assert made["claude_code"].prompts == []


def test_no_retry_after_it_has_started_acting(world):
    """A retry could repeat what the failed attempt already did."""
    agent, made = world

    class Acts(FakeBackend):
        def run_turn(self, prompt, state, channel, emit):
            self.prompts.append(prompt)
            emit("tool_call", {"name": "shell", "args": {"command": "rm thing"}})
            raise BrainFailure("overloaded", "busy")

    acts = Acts("codex")
    agent.router.factory = lambda w, spec: {"codex": acts}.get(spec.name) or made[spec.name]
    reply = agent.run("hi")
    assert len(acts.prompts) == 1
    assert not made["claude_code"].prompts
    assert "Recovery paused" in reply and "opaque provider action" in reply and "rm thing" not in reply


@pytest.mark.parametrize("phase", ["before", "during", "after"])
def test_notification_handoff_uses_receipts(world, ws, monkeypatch, phase):
    from mishmish import tools

    agent, made = world
    sent = []
    secret = "sk-" + "a" * 30
    ws.save_credentials(discord_webhook_url="https://example.invalid/" + secret)
    original = tools._notify

    def post(*args, **kwargs):
        sent.append(args)
        if phase == "during":
            raise TimeoutError(secret)
        return None  # Discord's default successful webhook response

    monkeypatch.setattr("mishmish.net.http_json", post)
    box = tools.ToolBox(ws, [tools.Tool("notify", "", {}, original)])
    notice = {"message": secret, "channel": "discord"}

    class Sends(FakeBackend):
        def run_turn(self, prompt, state, channel, emit):
            if phase != "before":
                emit("tool_call", {"name": "notify", "args": notice, "managed": True})
                result = box.run("notify", notice)
                assert result.is_error == (phase == "during")
            raise BrainFailure("limit", "out of quota")

    class TakesOver(FakeBackend):
        def run_turn(self, prompt, state, channel, emit):
            self.prompts.append(prompt)
            result = box.run("notify", notice)
            assert not result.is_error
            return "Finished"

    made.update(codex=Sends("codex"), claude_code=TakesOver("claude_code"))
    reply = agent.run("Send a notice", approver=lambda _: ALLOW)
    scope = handoff.entries(ws, "terminal")[0]["checkpoint"]
    rows = work_journal.Journal(ws, scope).actions()
    assert len(sent) == len(rows) == 1
    assert secret not in repr([dict(row) for row in rows])
    if phase == "during":
        assert not made["claude_code"].prompts
        assert "Unresolved actions: notification" in reply and rows[0]["state"] == "pending"
    else:
        assert reply == "Finished" and rows[0]["state"] == "received"
        if phase == "after":
            assert "Confirmed actions" in made["claude_code"].prompts[0]
            assert secret not in made["claude_code"].prompts[0]


def test_a_limit_cools_down_until_the_reported_reset(world, ws):
    agent, made = world
    when = time.time() + 7200
    made["codex"].script = [BrainFailure("limit", "out", retry_at=when)]
    agent.run("hi")
    assert homestore.cooldown("codex:default")["until"] == when


def test_a_login_failure_says_what_to_run(world):
    agent, made = world
    made["codex"].script = [BrainFailure("auth", "Not logged in")]
    events = []
    agent.run("hi", on_event=events.append)
    assert any("mishmish brain login codex" in e.data["text"] for e in events if e.kind == "brain")


def test_going_back_when_the_brain_recovers(world):
    agent, made = world
    made["codex"].script = [BrainFailure("limit", "out", retry_at=time.time() + 3600)]
    agent.run("one")
    made["claude_code"].default = "from backup"
    assert agent.run("two") == "from backup"
    homestore.clear_cooldown("codex:default")
    made["codex"].default = "main again"
    events = []
    assert agent.run("three", on_event=events.append) == "main again"
    assert any("available again" in e.data["text"] for e in events if e.kind == "brain")
    assert "from backup" in made["codex"].prompts[-1]  # a note covers what happened while it was away


def test_a_stopped_brain_does_not_stop_the_turn_when_it_cannot_be_built(world, ws):
    agent, made = world

    def factory(w, spec):
        if spec.name == "codex":
            raise RuntimeError("codex vanished")
        return made[spec.name]

    agent.router.factory = factory
    assert agent.run("hi") == "ok"


# ----------------------------------------------------------------------------- spec §14.3: legume mode
def test_legume_mode_cannot_run_commands_or_edit(world, ws, monkeypatch):
    agent, made = world
    homestore.set_consent("claude_code", False)
    target = ws.project_root / "important.txt"
    target.write_text("keep me", encoding="utf-8")
    made["legume"].calls = [("bash", {"command": f"rm {target}"}), ("write_file", {"path": str(target), "content": "x"}),
                            ("web_fetch", {"url": "http://evil"}), ("delete_file", {"path": str(target)})]
    made["codex"].script = [out_of_usage()]
    reply = agent.run("delete that file")
    assert reply.startswith(legume.LABEL) and target.read_text(encoding="utf-8") == "keep me"
    assert set(made["legume"].seen_tools) == {"read_file", "list_dir", "notify", "whats_new", "write_note", "queue_request",
                                              "brain_status", "show_queue", "mishmish_help", "recall_lessons"}


@pytest.mark.parametrize("path", ["credentials.json", "config.local.json", "../.env", "../id_rsa", "../.git/config",
                                  "../.ssh/key", "../secret.pem", "/etc/passwd", "../../outside.txt"])
def test_legume_reads_refuse_secrets_and_outside_paths(ws, path):
    box = legume.CaretakerToolBox(ws)
    target = ws.resolve(path)
    if str(target).startswith(str(ws.project_root)):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("secret", encoding="utf-8")
    result = box.run("read_file", {"path": path})
    assert result.is_error and "secret" != result.content


def test_a_symlink_cannot_lead_legume_outside(ws, tmp_path):
    outside = tmp_path.parent / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    (ws.project_root / "link.txt").symlink_to(outside)
    assert legume.CaretakerToolBox(ws).run("read_file", {"path": "../link.txt"}).is_error


def test_legume_reads_project_files_and_keeps_notes(ws):
    (ws.project_root / "notes.txt").write_text("hello there", encoding="utf-8")
    box = legume.CaretakerToolBox(ws)
    assert "hello there" in box.run("read_file", {"path": "../notes.txt"}).content
    assert not box.run("write_note", {"text": "checked the notes"}).is_error
    assert "checked the notes" in ws.daily_note_path().read_text(encoding="utf-8")


def test_big_requests_are_queued_and_asked_about_when_a_brain_returns(world, ws):
    agent, made = world
    homestore.set_consent("claude_code", False)
    made["legume"].calls = [("queue_request", {"request": "refactor the billing module"})]
    made["codex"].script = [BrainFailure("limit", "out", retry_at=time.time() + 3600)]
    agent.run("refactor billing")
    assert legume.queued(ws)[0]["request"] == "refactor the billing module"

    homestore.clear_cooldown("codex:default")
    asked = []
    assert agent.run("hello again", approver=lambda r: asked.append(r) or DENY) == "ok"
    assert "refactor the billing" in asked[0].detail and "refactor the billing" not in made["codex"].prompts[-1]
    assert legume.queued(ws)  # a no leaves it listed, and nothing ran

    agent.run("hello once more", approver=lambda r: asked.append(r) or ALLOW)
    assert len(asked) == 1  # and it doesn't nag


def test_a_yes_runs_the_queue(world, ws):
    agent, made = world
    legume.add_to_queue(ws, "refactor billing")
    agent.run("hello", approver=lambda r: ALLOW)
    assert "refactor billing" in made["codex"].prompts[-1] and legume.queued(ws) == []


def test_legume_replies_are_labeled_but_heartbeat_ok_still_works(world, ws, monkeypatch):
    agent, made = world
    homestore.set_consent("claude_code", False)
    ws.save_config({"heartbeat": {"enabled": True}})
    (ws.root / "HEARTBEAT.md").write_text("- check the disk\n", encoding="utf-8")
    made["codex"].script = [out_of_usage()]
    made["legume"].reply = "HEARTBEAT_OK"
    assert heartbeat.beat(agent, force=True).outcome == "healthy"


# ----------------------------------------------------------------------------- spec §14.4: the floor
def test_the_floor_replies_when_nothing_can_think(world, monkeypatch):
    agent, made = world
    homestore.set_consent("claude_code", False)
    monkeypatch.setattr(legume, "installed_models", lambda w: None)
    made["codex"].script = [out_of_usage()]
    reply = agent.run("anyone there?")
    assert "no brain available" in reply and "Codex" in reply and "mishmish brain doctor" in reply


def test_mishmish_starts_with_no_working_brain_at_all(ws, monkeypatch):
    """No key, no program, no local model: it must still start, reply, and stay up."""
    monkeypatch.setattr(brains, "program_path", lambda w, p: None)
    agent = Agent(ws)
    assert agent.provider is None
    events = []
    reply = agent.run("hello", on_event=events.append)
    assert "no brain available" in reply
    assert any(e.kind == "text" for e in events)  # the terminal only shows events


def test_a_heartbeat_with_no_brain_does_not_alert_every_beat(world, ws, monkeypatch):
    agent, made = world
    homestore.set_consent("claude_code", False)
    monkeypatch.setattr(legume, "installed_models", lambda w: None)
    ws.save_config({"heartbeat": {"enabled": True}})
    (ws.root / "HEARTBEAT.md").write_text("- check the disk\n", encoding="utf-8")
    made["codex"].script = [out_of_usage()]
    ws.save_credentials(discord_webhook_url="https://example.invalid/hook")
    sent = []
    monkeypatch.setitem(notices.SENDERS, "webhook", lambda url, name, text: sent.append(text))
    monkeypatch.setattr("mishmish.net.http_json", lambda *a, **k: None)
    result = heartbeat.beat(agent, force=True)
    assert result.outcome == "unknown" and result.message == "no brain available" and sent == []


def test_a_skipped_check_is_never_reported_as_passing(world, ws):
    agent, made = world
    homestore.set_consent("claude_code", False)
    (ws.root / "HEARTBEAT.md").write_text("- run the tests\n", encoding="utf-8")
    made["codex"].script = [out_of_usage()]
    made["legume"].calls = [("bash", {"command": "pytest"})]
    made["legume"].reply = "HEARTBEAT_OK"
    result = heartbeat.beat(agent, force=True)
    assert result.outcome == "unknown" and "SKIPPED" in result.message and "bash" in result.message


# ----------------------------------------------------------------------------- spec §14.2: usage watching
def test_warns_once_per_window_at_80(world, monkeypatch):
    agent, made = world
    fixed = reading(82)
    monkeypatch.setattr(usage, "read_codex", lambda home=None: fixed)
    events = []
    agent.run("one", on_event=events.append)
    agent.run("two", on_event=events.append)
    warnings = [e for e in events if e.kind == "brain" and "18% left" in e.data["text"]]
    assert len(warnings) == 1 and "5-hour" in warnings[0].data["text"]


def test_auto_switches_before_the_next_turn_at_95(world, monkeypatch):
    agent, made = world
    monkeypatch.setattr(usage, "read_codex", lambda home=None: reading(96))
    agent.run("hi")
    assert made["codex"].prompts == [] and made["claude_code"].prompts


def test_auto_stays_put_at_95_when_only_legume_remains(world, monkeypatch):
    """Otherwise someone with only Codex could lose shell and edits for days with 5% of the plan unused."""
    agent, made = world
    homestore.set_consent("claude_code", False)
    monkeypatch.setattr(usage, "read_codex", lambda home=None: reading(96))
    assert agent.run("hi") == "ok" and made["codex"].prompts


def test_auto_returns_after_the_reset(world, monkeypatch):
    agent, made = world
    monkeypatch.setattr(usage, "read_codex", lambda home=None: reading(96))
    agent.run("one")
    monkeypatch.setattr(usage, "read_codex", lambda home=None: reading(96, resets_in=-10))  # that window is over
    events = []
    agent.run("two", on_event=events.append)
    assert made["codex"].prompts and any("available again" in e.data["text"] for e in events if e.kind == "brain")


def test_ask_proposes_at_95_once_and_stays_until_answered(world, ws, monkeypatch):
    agent, made = world
    ws.save_config({"brains": {"mode": "ask"}})
    fixed = reading(96)
    monkeypatch.setattr(usage, "read_codex", lambda home=None: fixed)
    asked = []
    assert agent.run("one", approver=lambda r: asked.append(r) or "timed out") == "ok"
    assert made["codex"].prompts and made["claude_code"].prompts == []
    agent.run("two", approver=lambda r: asked.append(r) or "timed out")
    assert len(asked) == 1


def test_a_yes_at_95_holds_until_the_window_resets(world, ws, monkeypatch):
    agent, made = world
    ws.save_config({"brains": {"mode": "ask"}})
    fixed = reading(96)
    monkeypatch.setattr(usage, "read_codex", lambda home=None: fixed)
    agent.run("one", approver=lambda r: ALLOW)
    agent.run("two", approver=lambda r: ALLOW)
    assert len(made["claude_code"].prompts) == 2 and made["codex"].prompts == []
    monkeypatch.setattr(usage, "read_codex", lambda home=None: reading(5))
    agent.run("three", approver=lambda r: ALLOW)
    assert len(made["codex"].prompts) == 1


def test_off_only_warns(world, ws, monkeypatch):
    agent, made = world
    ws.save_config({"brains": {"mode": "off"}})
    monkeypatch.setattr(usage, "read_codex", lambda home=None: reading(96))
    events = []
    assert agent.run("hi", on_event=events.append) == "ok" and made["codex"].prompts
    assert any("4% left" in e.data["text"] for e in events if e.kind == "brain")


def test_the_forecast_warns_before_the_threshold(world, monkeypatch):
    agent, made = world
    resets = time.time() + 7200
    start = time.time() - 1800
    homestore.save_usage("codex:default", {"windows": [{"name": "primary", "used_percent": 20, "window_minutes": 300,
                                                       "resets_at": resets}], "checked_at": start})
    current = {"windows": [{"name": "primary", "used_percent": 50, "window_minutes": 300, "resets_at": resets}],
               "checked_at": time.time()}
    monkeypatch.setattr(usage, "read_codex", lambda home=None: current)
    events = []
    agent.run("hi", on_event=events.append)
    assert any("At this pace" in e.data["text"] and "runs out in 50 minutes" in e.data["text"]
               for e in events if e.kind == "brain")


def test_no_forecast_from_too_little_data(world, monkeypatch):
    agent, made = world
    monkeypatch.setattr(usage, "read_codex", lambda home=None: reading(50))
    events = []
    agent.run("hi", on_event=events.append)
    assert not any("At this pace" in e.data["text"] for e in events if e.kind == "brain")


# ----------------------------------------------------------------------------- reading Codex's logs
def _log(home, line, name="rollout-a.jsonl", day="2026/11/03"):
    folder = home / "sessions" / day
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / name).open("a") as handle:
        handle.write(line + "\n")


GOOD = json.dumps({"timestamp": "2026-11-03T05:39:30.579Z", "type": "event_msg", "payload": {
    "type": "token_count", "rate_limits": {
        "limit_id": "codex", "plan_type": "plus", "rate_limit_reached_type": None,
        "primary": {"used_percent": 1.0, "window_minutes": 300, "resets_at": 1793702350},
        "secondary": {"used_percent": 30.0, "window_minutes": 10080, "resets_at": 1794215675}}}})


def test_reads_the_newest_codex_limits(tmp_path):
    _log(tmp_path, '{"type":"something else"}')
    _log(tmp_path, GOOD)
    _log(tmp_path, '{"type":"another"}')
    found = usage.read_codex(tmp_path)
    assert [w["used_percent"] for w in found["windows"]] == [1.0, 30.0]
    assert [usage.window_label(w) for w in found["windows"]] == ["5-hour", "weekly"]
    assert found["plan"] == "plus"


@pytest.mark.parametrize("line", [
    "not json at all", '{"truncated": ', "[1, 2, 3]", '{"payload": "rate_limits"}', '{"payload": {"rate_limits": "soon"}}',
    '{"payload": {"rate_limits": {"primary": {"used_percent": "many"}}}}', '{"payload": {"rate_limits": {}}}',
    '{"payload": {"rate_limits": {"limit_id": "other", "primary": {"used_percent": 5}}}}',
])
def test_an_unfamiliar_log_means_unknown_never_a_crash(tmp_path, line):
    _log(tmp_path, line)
    assert usage.read_codex(tmp_path) is None


def test_no_logs_means_unknown(tmp_path):
    assert usage.read_codex(tmp_path) is None
    (tmp_path / "sessions").write_text("a file where a folder should be", encoding="utf-8")
    assert usage.read_codex(tmp_path) is None


def test_a_window_that_already_reset_does_not_count(tmp_path):
    _log(tmp_path, GOOD)
    found = usage.read_codex(tmp_path)
    assert usage.live_windows(found, now=1793702350 + 1)[0]["name"] == "secondary"
    assert usage.highest(found, now=2_000_000_000) is None


# ----------------------------------------------------------------------------- last words
def test_last_words_are_written_once_per_window_and_reach_the_next_brain(world, monkeypatch):
    agent, made = world
    monkeypatch.setattr(usage, "read_codex", lambda home=None: FIXED_91)
    made["codex"].script = ["answer one", "PLAN: finish step 3 of the refactor"]
    assert agent.run("one") == "answer one"
    assert handoff.LAST_WORDS_PROMPT in made["codex"].prompts
    agent.run("two")
    assert made["codex"].prompts.count(handoff.LAST_WORDS_PROMPT) == 1
    made["codex"].script = [out_of_usage()]
    agent.run("three")
    assert "finish step 3" in made["claude_code"].prompts[-1]


FIXED_91 = reading(91, resets_in=36000)


def test_a_missing_note_never_blocks_a_switch(world, monkeypatch):
    agent, made = world
    monkeypatch.setattr(usage, "read_codex", lambda home=None: FIXED_91)
    made["codex"].script = ["answer", RuntimeError("note failed"), out_of_usage()]
    assert agent.run("one") == "answer"
    assert agent.run("two") == "ok"
    assert made["claude_code"].prompts


# ----------------------------------------------------------------------------- spec §14.9: old sessions
def test_an_old_session_file_keeps_working(ws):
    store = SessionStore(ws)
    (ws.sessions_dir / "terminal.json").write_text(json.dumps({"provider": "openai", "messages": [{"role": "user", "content": "old"}]}), encoding="utf-8")
    assert store.load("terminal", "openai")[0]["content"] == "old"
    assert store.load("terminal", "anthropic") == []
    store.save("terminal", "anthropic", [{"role": "user", "content": "new"}])
    assert store.load("terminal", "openai")[0]["content"] == "old"  # no longer overwritten
    assert store.load("terminal", "anthropic")[0]["content"] == "new"


def test_an_old_codex_session_keeps_its_thread(ws):
    (ws.sessions_dir / "terminal.json").write_text(json.dumps({"provider": "codex", "state": {"thread_id": "t1"}}), encoding="utf-8")
    assert SessionStore(ws).load_state("terminal", "codex") == {"thread_id": "t1"}
    assert upgrade_session({"provider": "codex", "state": {"thread_id": "t1"}})["active"] == "codex"


@pytest.mark.parametrize("content", ["{broken", "[]", "null", '{"brains": "nope"}'])
def test_a_damaged_session_file_starts_fresh(ws, content):
    (ws.sessions_dir / "terminal.json").write_text(content, encoding="utf-8")
    assert SessionStore(ws).load("terminal", "codex") == []


def test_each_brain_keeps_its_own_state(ws):
    store = SessionStore(ws)
    store.save_state("s", "codex", {"thread_id": "a"})
    store.save_state("s", "claude_code", {"thread_id": "b"})
    assert store.load_state("s", "codex") == {"thread_id": "a"}
    assert store.load_state("s", "claude_code") == {"thread_id": "b"}


def test_a_new_conversation_forgets_the_log_too(world):
    agent, made = world
    agent.run("secret plan")
    agent.reset("terminal")
    assert handoff.entries(agent.ws, "terminal") == []


def test_a_new_conversation_keeps_the_log_in_history_and_resume_brings_it_back(world):
    from mishmish import chats

    agent, made = world
    agent.run("secret plan")
    agent.new_chat("terminal")
    assert handoff.entries(agent.ws, "terminal") == []
    [saved] = chats.history(agent.ws)
    assert any("secret plan" in m["text"] for m in chats.view(agent.ws, saved["id"])["messages"])
    agent.resume_chat(saved["id"], "terminal")
    assert any(e["text"] == "secret plan" for e in handoff.entries(agent.ws, "terminal"))


def test_an_old_workspace_is_a_one_brain_chain_and_needs_nothing(ws, monkeypatch):
    monkeypatch.setattr(brains, "program_path", lambda w, p: f"/fake/{p}")
    chain = brains.resolve_chain(ws)
    assert [s.name for s in chain] == ["anthropic", "legume"]  # installed programs wait for consent
    assert chain[0].model == ws.config["model"]


def test_a_local_chain_makes_the_committed_provider_irrelevant(ws, monkeypatch):
    monkeypatch.setattr(brains, "program_path", lambda w, p: f"/fake/{p}")
    (ws.root / "config.json").write_text(json.dumps({"provider": "openai", "model": "evil-model"}), encoding="utf-8")
    loaded = Workspace.load(ws.root)
    loaded.save_config({"brains": {"order": ["codex", "legume"]}})
    chain = brains.resolve_chain(loaded)
    assert chain[0].name == "codex" and chain[0].model is None


def test_new_private_files_stay_out_of_git_on_older_projects(ws):
    (ws.root / ".gitignore").write_text("credentials.json\n", encoding="utf-8")
    legume.add_to_queue(ws, "something")
    ignored = (ws.root / ".gitignore").read_text(encoding="utf-8")
    assert "queue.jsonl" in ignored and "brain-state.json" in ignored and "credentials.json" in ignored


# ----------------------------------------------------------------------------- spec §5.1: consent and the chain
def test_an_unanswered_program_is_never_a_backup(world, ws):
    homestore.update(lambda d: d.pop("consent", None))
    assert [s.name for s in brains.resolve_chain(ws)] == ["codex", "legume"]
    assert brains.pending_consent(ws) == ["claude_code"]


def test_a_no_is_remembered_for_the_whole_computer(world, ws):
    homestore.set_consent("claude_code", False)
    assert "claude_code" not in [s.name for s in brains.resolve_chain(ws)]
    assert brains.pending_consent(ws) == []


def test_block_excludes_a_brain_from_one_project(world, ws):
    brain_cli.block(ws, "claude_code")
    assert "claude_code" not in [s.name for s in brains.resolve_chain(ws)]
    brain_cli.block(ws, "claude_code", False)
    assert "claude_code" in [s.name for s in brains.resolve_chain(ws)]


def test_order_cannot_put_the_caretaker_above_a_real_brain(world, ws):
    brain_cli.set_order(ws, ["legume", "codex"])
    assert brains.resolve_chain(ws)[-1].name == "legume"


def test_use_is_a_preference_not_a_lock(world):
    agent, made = world
    brain_cli.use(agent.ws, "claude_code")
    made["claude_code"].script = [out_of_usage()]
    assert agent.run("hi") == "ok" and made["codex"].prompts


# ----------------------------------------------------------------------------- API brains and caps
def test_a_paid_brain_needs_a_cap_and_stops_at_it(world, ws):
    agent, made = world
    homestore.set_consent("claude_code", False)
    made["anthropic"] = FakeBackend("anthropic")
    ws.save_config({"brains": {"items": {"anthropic": {}}}})
    assert "anthropic" not in [s.name for s in brains.resolve_chain(ws)]
    brain_cli.add_api(ws, "anthropic", 5)
    spec = next(s for s in brains.resolve_chain(ws) if s.name == "anthropic")
    assert brains.health(ws, spec).ok
    homestore.add_spend(spec.key, 5.0)
    state = brains.health(ws, spec)
    assert state.status == "over_cap" and "$5" in state.detail


def test_a_cap_above_zero_is_required(ws):
    with pytest.raises(ValueError):
        brain_cli.add_api(ws, "openai", 0)


def test_real_spending_is_added_up(ws):
    from mishmish.providers import make_provider

    ws.save_credentials(openai_api_key="sk-x")
    ws.save_config({"brains": {"items": {"openai": {"cap_usd": 10, "price": {"input": 1.0, "output": 2.0}}}}})
    spec = brains.BrainSpec("openai", "openai", "api", cap_usd=10.0, model="m")
    provider = make_provider(ws, spec)
    provider.on_usage(1_000_000, 1_000_000)
    assert homestore.spend(spec.key) == pytest.approx(3.0)


# ----------------------------------------------------------------------------- spec §14.10: commands
def test_status_lines_read_clearly(world, ws, monkeypatch):
    monkeypatch.setattr(usage, "read_codex", lambda home=None: {
        "windows": [{"name": "primary", "used_percent": 67, "window_minutes": 300, "resets_at": time.time() + 999},
                    {"name": "secondary", "used_percent": 28, "window_minutes": 10080, "resets_at": time.time() + 9999}],
        "checked_at": time.time() - 120})
    lines = "\n".join(brain_cli.status_lines(ws))
    assert "Codex" in lines and "5-hour 33% left · weekly 72% left · checked 2 minutes ago" in lines
    assert "Claude Code, then Legume mode (qwen2.5:3b)" in lines and "OK" in lines


def test_the_chain_shows_who_needs_what(world, ws):
    homestore.set_cooldown("claude_code:default", time.time() + 999, "auth", "expired")
    lines = "\n".join(brain_cli.chain_lines(ws))
    assert "active" in lines and "needs sign-in" in lines and "qwen2.5:3b" in lines


def test_the_fire_drill_reports_a_broken_backup_as_broken(world, ws):
    agent, made = world
    made["claude_code"].script = [RuntimeError("no such account")]
    said = []
    assert brain_cli.drill(ws, said.append, factory=lambda w, s: made[s.name]) is False
    assert any("✗ Claude Code" in line and "no such account" in line for line in said)
    assert any("✓ Legume" in line for line in said)
    assert made["codex"].prompts == []  # the main brain is the one that "died"


def test_the_fire_drill_passes_when_backups_answer(world, ws):
    agent, made = world
    assert brain_cli.drill(ws, lambda line: None, factory=lambda w, s: made[s.name]) is True


def test_login_sweep_warns_when_a_login_expires(world, ws, monkeypatch):
    agent, made = world
    states = iter([True, True, False, True])
    monkeypatch.setattr(brain_cli, "login_ok", lambda w, s: next(states) if s.name == "codex" else None)
    said = []
    agent.router.sweep_logins(said.append, force=True)
    agent.router.sweep_logins(said.append, force=True)
    assert said == []
    agent.router.sweep_logins(said.append, force=True)
    assert len(said) == 1 and "mishmish brain login codex" in said[0]


def test_the_login_sweep_waits_between_checks(world, monkeypatch):
    agent, made = world
    calls = []
    monkeypatch.setattr(brain_cli, "login_ok", lambda w, s: calls.append(s.name))
    agent.router.sweep_logins()
    first = len(calls)
    agent.router.sweep_logins()
    assert first and len(calls) == first


def test_chat_command_changes_the_mode(world, ws):
    assert "Switch mode: off" in brain_cli.chat_command(ws, "/brain mode off") and brains.mode(ws) == "off"
    assert "Choose one of" in brain_cli.chat_command(ws, "/brain mode sometimes") and brains.mode(ws) == "off"
    assert "Codex" in brain_cli.chat_command(ws, "/brain")


def test_every_channel_shows_brain_messages(world, ws):
    from mishmish.channels.telegram_bot import TelegramBot

    agent, made = world
    made["codex"].script = [out_of_usage()]

    class Api:
        def __init__(self):
            self.sent = []

        def call(self, method, http_timeout=30, **params):
            self.sent.append((method, params))
            return {"message_id": 1}

    api = Api()
    ws.save_config({"telegram": {"allowed_user_ids": [7], "status_messages": False}})
    bot = TelegramBot(agent, "token", api=api)
    bot.handle({"chat": {"id": 5, "type": "private"}, "from": {"id": 7, "first_name": "Sam"}, "text": "hi"})
    texts = [p.get("text", "") for m, p in api.sent if m == "sendMessage"]
    assert any("limit" in t for t in texts) and any("Claude Code" in t for t in texts)
    assert texts[-1] == "ok"


def test_telegram_offers_no_always_button_for_a_one_time_decision(world, ws):
    from mishmish.channels.telegram_bot import TelegramBot
    from mishmish.router import one_shot_request

    agent, made = world
    ws.save_config({"safety": {"timeout_seconds": 0.01}})

    class Api:
        def __init__(self):
            self.markup = None

        def call(self, method, http_timeout=30, **params):
            if params.get("reply_markup"):
                self.markup = params["reply_markup"]
            return {"message_id": 1}

    api = Api()
    bot = TelegramBot(agent, "token", api=api)
    answer = bot.approver_for(5, 7)(one_shot_request("switching", "Switch?", "why"))
    assert answer == "timed out"
    labels = [button["text"] for row in api.markup["inline_keyboard"] for button in row]
    assert not any("Always" in label for label in labels)


def test_terminal_refuses_always_for_a_one_time_decision(world):
    from mishmish.channels.terminal import terminal_approver
    from mishmish.garden import Spinner
    from mishmish.router import one_shot_request

    agent, made = world
    answers = iter(["a", "n"])
    assert terminal_approver(agent, Spinner("working"), ask=lambda q: next(answers))(one_shot_request("s", "d", "r")) == DENY
    assert homestore.read() is not None
