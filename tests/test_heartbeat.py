"""Heartbeat: checklist parsing, active hours, quiet vs alert beats, delivery, scheduler and CLI."""

import datetime as dt

import pytest

from mishmish import heartbeat as hb
from mishmish.cli import main
from mishmish.workspace import Workspace

NOON = dt.datetime(2026, 10, 30, 12, 0)  # a Friday


class FakeAgent:
    def __init__(self, ws, reply="HEARTBEAT_OK", error=None):
        self.ws, self.reply, self.error = ws, reply, error
        self.runs, self.resets = [], []

    def run(self, text, session_id="terminal", channel="terminal", on_event=None, approver=None):
        if self.error:
            raise self.error
        self.runs.append((text, session_id, channel))
        return self.reply

    def reset(self, session_id):
        self.resets.append(session_id)


def add_checks(ws, *lines):
    path = ws.ensure_heartbeat_file()
    path.write_text(path.read_text(encoding="utf-8") + "\n" + "\n".join(f"- {line}" for line in lines) + "\n", encoding="utf-8")


def test_new_mishmish_has_an_empty_checklist(ws):
    assert (ws.root / "HEARTBEAT.md").is_file()
    assert hb.checklist(ws) == ""  # only comments and a heading
    assert '<workspace_file name="HEARTBEAT.md">' in ws.system_prompt()
    add_checks(ws, "Run pytest -q and tell me if it fails.")
    assert hb.checklist(ws) == "- Run pytest -q and tell me if it fails."


def test_older_mishmish_gets_the_file(ws):
    (ws.root / "HEARTBEAT.md").unlink()
    assert hb.checklist(ws) == ""
    assert ws.ensure_heartbeat_file().is_file()


@pytest.mark.parametrize("spec,time,expected", [
    ("08:00-22:00", "07:59", False), ("08:00-22:00", "08:00", True), ("08:00-22:00", "21:59", True),
    ("08:00-22:00", "22:00", False), ("22:00-06:00", "23:30", True), ("22:00-06:00", "05:00", True),
    ("22:00-06:00", "12:00", False), ("", "03:00", True), (None, "03:00", True),
])
def test_active_hours(spec, time, expected):
    h, m = map(int, time.split(":"))
    assert hb.in_active_hours(spec, dt.datetime(2026, 1, 1, h, m)) is expected


def test_bad_active_hours():
    with pytest.raises(ValueError):
        hb.parse_active_hours("morning")


@pytest.mark.parametrize("reply,ok", [
    ("HEARTBEAT_OK", True), ("  `HEARTBEAT_OK`  ", True), ("**HEARTBEAT_OK**.", True), ("", True),
    ("HEARTBEAT_OK, but also the disk is 95% full and the tests fail", False),
    ("Tests are failing: 2 errors in test_cart.py", False),
])
def test_is_ok(reply, ok):
    assert hb.is_ok(reply) is ok


def test_beat_skips_without_cost(ws):
    agent = FakeAgent(ws)
    assert hb.beat(agent, now=NOON).message == "heartbeat is off"
    ws.save_config({"heartbeat": {"enabled": True}})
    assert hb.beat(agent, now=NOON).message == "HEARTBEAT.md has no checks yet"
    add_checks(ws, "check the disk")
    assert hb.beat(agent, now=dt.datetime(2026, 10, 30, 23, 0)).message == "outside active hours"
    assert agent.runs == []  # never called the model


def test_quiet_beat_sends_nothing(ws):
    ws.save_config({"heartbeat": {"enabled": True}})
    add_checks(ws, "check the disk")
    agent, sent = FakeAgent(ws), []
    result = hb.beat(agent, now=NOON, send=lambda w, m: sent.append(m) or ("telegram",))
    assert result.status == "ok" and sent == []
    prompt, session, channel = agent.runs[0]
    assert session == "heartbeat" and channel == "heartbeat"
    assert "Friday 2026-10-30 12:00" in prompt and "HEARTBEAT_OK" in prompt
    assert agent.resets == ["heartbeat"]  # fresh session per beat


def test_alert_is_delivered(ws):
    ws.save_config({"heartbeat": {"enabled": True, "fresh_session": False}})
    add_checks(ws, "run the tests")
    agent, sent = FakeAgent(ws, reply="Tests are failing: 2 errors."), []
    result = hb.beat(agent, now=NOON, send=lambda w, m: sent.append(m) or ("telegram", "discord"))
    assert result.status == "alert" and result.message == "Tests are failing: 2 errors."
    assert sent == ["Tests are failing: 2 errors."]
    assert result.delivered_to == ("telegram", "discord")
    assert agent.resets == []


def test_alert_without_notify(ws):
    ws.save_config({"heartbeat": {"enabled": True, "notify": False}})
    add_checks(ws, "run the tests")
    result = hb.beat(FakeAgent(ws, reply="Problem!"), now=NOON, send=lambda w, m: pytest.fail("must not send"))
    assert result.status == "alert" and result.delivered_to == ()


def test_force_ignores_switch_and_hours_but_needs_checks(ws):
    agent = FakeAgent(ws)
    assert hb.beat(agent, now=dt.datetime(2026, 1, 1, 3, 0), force=True).status == "skipped"
    add_checks(ws, "check the disk")
    assert hb.beat(agent, now=dt.datetime(2026, 1, 1, 3, 0), force=True).status == "ok"


def test_errors_are_reported(ws):
    add_checks(ws, "check the disk")
    result = hb.beat(FakeAgent(ws, error=RuntimeError("brain offline")), force=True)
    assert result.status == "error" and "brain offline" in result.message


def test_deliver_uses_notification_channels(ws, monkeypatch):
    posted = []
    monkeypatch.setattr("mishmish.net.http_json", lambda method, url, payload=None, **kw: posted.append((url, payload)))
    assert hb.deliver(ws, "hi") == ()  # nothing set up: nothing sent, no error
    ws.save_credentials(telegram_bot_token="T")
    ws.save_config({"telegram": {"notify_chat_ids": [42]}})
    assert hb.deliver(ws, "disk is full") == ("telegram",)
    assert posted[0][1] == {"chat_id": 42, "text": "🌿 mishmish: disk is full"}


def test_scheduler_tick_reports_only_real_beats(ws):
    seen = []
    pulse = hb.Heartbeat(FakeAgent(ws, reply="Alert!"), on_result=seen.append, clock=lambda: NOON)
    assert pulse.tick().status == "skipped" and seen == []  # off: nothing reported
    ws.save_config({"heartbeat": {"enabled": True, "notify": False, "every_minutes": 0}})
    add_checks(ws, "x")
    assert pulse.tick().status == "alert" and [r.status for r in seen] == ["alert"]
    assert pulse.interval_seconds() == 60  # clamped to the 1-minute minimum


def test_cli_heartbeat(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MISHMISH_HOME", raising=False)
    assert main(["init", "--no-auth"]) == 0
    assert main(["heartbeat", "--on", "--every", "15", "--hours", "07:30-23:00"]) == 0
    cfg = Workspace.load().config["heartbeat"]
    assert cfg["enabled"] is True and cfg["every_minutes"] == 15 and cfg["active_hours"] == "07:30-23:00"
    out = capsys.readouterr().out
    assert "on · every 15 min · 07:30-23:00 · 0 checks" in out
    assert main(["heartbeat", "--hours", "all", "--off"]) == 0
    cfg = Workspace.load().config["heartbeat"]
    assert cfg["enabled"] is False and cfg["active_hours"] == ""
    assert main(["heartbeat", "--hours", "lunchtime"]) == 1
    assert main(["status"]) == 0
    assert "heartbeat:  off" in capsys.readouterr().out
