"""Heartbeat: checklist parsing, active hours, quiet vs alert beats, delivery, scheduler and CLI."""

import datetime as dt
import sqlite3
import threading
import time
from contextlib import closing

import pytest

from mishmish import heartbeat as hb
from mishmish import notices, schedule, tasks
from mishmish.cli import main
from mishmish.watches import Watches, heartbeat_schedule, overdue
from mishmish.workspace import Workspace

from test_missions import without_watches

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
    ("HEARTBEAT_OK", True), ("  `HEARTBEAT_OK`  ", True), ("**HEARTBEAT_OK**.", True), ("", False),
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


@pytest.fixture
def phone(ws, monkeypatch):
    """Two Telegram chats and a Discord webhook get alerts. `phone.down` are the ones that can't be reached."""
    class Phone:
        sent, down = [], set()

    def send(secret, person, text):
        if person in Phone.down:
            raise RuntimeError("no connection")
        Phone.sent.append((person, text))

    Phone.sent, Phone.down = [], set()
    for channel in ("telegram", "webhook"):
        monkeypatch.setitem(notices.SENDERS, channel, send)
    ws.save_credentials(telegram_bot_token="T", discord_webhook_url="https://example.invalid/hook")
    ws.save_config({"telegram": {"notify_chat_ids": [42, 43]}})
    return Phone


def watching(ws, **settings):
    ws.save_config({"heartbeat": {"enabled": True, "timezone": "Europe/Paris", **settings}})
    add_checks(ws, "check the disk")


def state(ws):
    return Watches(ws).state("heartbeat")


def test_quiet_beat_sends_nothing(ws, phone):
    watching(ws)
    agent = FakeAgent(ws)
    result = hb.beat(agent, now=NOON)
    assert result.outcome == "healthy" and phone.sent == []
    prompt, session, channel = agent.runs[0]
    assert session == "heartbeat" and channel == "heartbeat"
    assert "Friday 2026-10-30 12:00 Europe/Paris" in prompt and "HEARTBEAT_OK" in prompt
    assert agent.resets == ["heartbeat"]  # fresh session per beat


def test_alert_is_delivered(ws, phone):
    watching(ws, fresh_session=False)
    agent = FakeAgent(ws, reply="Tests are failing: 2 errors.")
    result = hb.beat(agent, now=NOON)
    assert result.outcome == "unhealthy" and result.message == "Tests are failing: 2 errors."
    assert phone.sent == [(who, f"🌿 {ws.name}: Tests are failing: 2 errors.") for who in ("42", "43", ws.name)]
    assert result.delivered_to == ("telegram", "discord")
    assert agent.resets == []
    hb.beat(FakeAgent(ws, reply="And now 3 errors."), now=NOON)
    assert len(phone.sent) == 6  # what a check-in says is the message itself, so each one is passed on


def test_a_long_alert_arrives_whole_and_goes_on_where_it_stopped(ws, monkeypatch):
    ws.save_credentials(discord_webhook_url="https://example.invalid/hook")
    sent, broken = [], [False, True, False, False]

    def send(url, name, text):
        if broken.pop(0):
            raise RuntimeError("no connection")
        sent.append(text)

    monkeypatch.setitem(notices.SENDERS, "webhook", send)
    watching(ws)
    long = "x" * 4500
    assert hb.beat(FakeAgent(ws, reply=long), now=NOON).delivered_to == ()
    assert notices.flush(ws, now=time.time() + 61) == ("discord",)
    assert "".join(sent) == f"🌿 {ws.name}: {long}" and len(sent) == 3


def test_alert_without_notify(ws, phone):
    watching(ws, notify=False)
    result = hb.beat(FakeAgent(ws, reply="Problem!"), now=NOON)
    assert result.outcome == "unhealthy" and result.delivered_to == () and phone.sent == []


def test_force_ignores_switch_and_hours_but_needs_checks(ws):
    agent = FakeAgent(ws)
    assert hb.beat(agent, now=dt.datetime(2026, 1, 1, 3, 0), force=True).outcome == "skipped"
    add_checks(ws, "check the disk")
    assert hb.beat(agent, now=dt.datetime(2026, 1, 1, 3, 0), force=True).outcome == "healthy"


def test_the_payloads_telegram_and_discord_get(ws, monkeypatch):
    posted = []
    monkeypatch.setattr("mishmish.net.http_json", lambda method, url, payload=None, **kw: posted.append(payload))
    watching(ws)
    assert hb.beat(FakeAgent(ws, reply="hi"), now=NOON).delivered_to == ()  # nothing set up: nothing sent, no error
    ws.save_credentials(telegram_bot_token="T", discord_webhook_url="https://example.invalid/hook")
    ws.save_config({"telegram": {"notify_chat_ids": [42]}})
    hb.beat(FakeAgent(ws, reply="disk is full"), now=NOON)
    text = f"🌿 {ws.name}: disk is full"
    assert posted == [{"chat_id": 42, "text": text}, {"content": text, "username": ws.name}]


# ----------------------------------------------------------------------------- what counts as a pass
class Late(FakeAgent):
    """Works until it is told to stop."""
    def run(self, *args, **kwargs):
        self.ended = threading.Event()
        assert self.ended.wait(10)
        return "HEARTBEAT_OK"

    def cancel(self, session):
        self.ended.set()


def inconclusive(ws):
    no_brain, blocked, skipped = FakeAgent(ws, "no brain"), FakeAgent(ws), FakeAgent(ws, "SKIPPED: run the tests\n- SKIPPED: disk")
    no_brain.answers, blocked.answers = {"floor": True}, {"legume": True, "blocked": ["bash"]}
    skipped.answers = {"legume": True, "blocked": []}
    for agent in (no_brain, blocked, skipped):
        agent.last_turns, run = {}, agent.run
        agent.run = lambda *a, agent=agent, run=run, **k: (agent.last_turns.update(heartbeat=agent.answers), run(*a, **k))[1]
    return {"empty": FakeAgent(ws, "  "), "crash": FakeAgent(ws, error=RuntimeError("brain offline")), "no brain": no_brain,
            "blocked tools": blocked, "skipped by legume": skipped, "too slow": Late(ws)}


@pytest.mark.parametrize("why,said", [("empty", "no answer"), ("crash", "brain offline"), ("no brain", "no brain"),
                                      ("blocked tools", "bash"), ("skipped by legume", "SKIPPED"), ("too slow", "longer than")])
def test_what_could_not_be_checked_is_never_a_success(ws, phone, why, said):
    watching(ws)
    assert hb.beat(FakeAgent(ws), now=NOON).outcome == "healthy"
    before = state(ws)["last_success"]
    if why == "too slow":
        ws.save_config({"heartbeat": {"max_minutes": 0.001}})
    result = hb.beat(inconclusive(ws)[why], now=NOON + dt.timedelta(hours=1))
    assert result.outcome == "unknown" and said in result.message
    found = state(ws)
    assert found["last_success"] == found["last_confirmed"] == before and found["last_attempt"] == before_plus(before, 1)
    assert found["outcome"] == "unknown" and said in found["reason"] and found["evidence"] == ""


def before_plus(moment, hours):
    return pytest.approx(moment + hours * 3600, abs=5)


def test_you_hear_once_that_it_cannot_check_and_once_that_it_can_again(ws, phone):
    watching(ws)
    ws.save_config({"telegram": {"notify_chat_ids": [42]}})
    ws.save_credentials(discord_webhook_url="")
    for hours in range(3):
        hb.beat(FakeAgent(ws, ""), now=NOON + dt.timedelta(hours=hours))
    assert len(phone.sent) == 1 and "don't know if all is well" in phone.sent[0][1]
    for hours in range(3, 5):
        assert hb.beat(FakeAgent(ws), now=NOON + dt.timedelta(hours=hours)).outcome == "healthy"
    assert len(phone.sent) == 2 and "work again" in phone.sent[1][1]
    assert state(ws)["last_success"] == pytest.approx(PARIS.instant(NOON) + 4 * 3600, abs=5)


def test_quiet_hours_are_skipped_not_missed(ws):
    watching(ws)
    hb.beat(FakeAgent(ws), now=dt.datetime(2026, 10, 30, 21, 50))
    late, agent = dt.datetime(2026, 10, 30, 23, 0), FakeAgent(ws)
    assert hb.beat(agent, now=late).outcome == "skipped" and agent.runs == []
    found, plan = state(ws), heartbeat_schedule(ws)
    assert found["outcome"] == "healthy" and found["skipped"] == "outside active hours"
    morning = PARIS.instant(dt.datetime(2026, 10, 31, 8, 0))
    assert not overdue(plan, found, morning) and overdue(plan, found, morning + 3600)
    hb.beat(FakeAgent(ws, ""), now=dt.datetime(2026, 10, 31, 8, 30))
    assert overdue(plan, state(ws), morning + 3600)  # it tried, and still doesn't know


# ----------------------------------------------------------------------------- one way out, tracked for each recipient
def test_only_the_one_it_did_not_reach_is_tried_again_also_after_a_restart(ws, phone):
    watching(ws)
    phone.down = {"43"}
    assert hb.beat(FakeAgent(ws, "Disk full"), now=NOON).delivered_to == ("telegram", "discord")
    assert [who for who, _ in phone.sent] == ["42", ws.name]
    assert {row["person"]: row["state"] for row in state(ws)["delivery"]} == {"42": "sent", "43": "waiting", "": "sent"}
    phone.down = set()
    again = Workspace(ws.root)  # another process, later
    assert notices.flush(again, now=time.time() + 5) == ()  # not yet
    assert notices.flush(again, now=time.time() + 61) == ("telegram",)
    assert [who for who, _ in phone.sent] == ["42", ws.name, "43"]
    assert notices.flush(again, now=time.time() + 9999) == ()


def test_a_send_cut_off_by_a_crash_is_taken_up_again(ws, phone):
    watching(ws)
    phone.down = {"42", "43", ws.name}
    hb.beat(FakeAgent(ws, "Disk full"), now=NOON)
    phone.down = set()
    with Watches(ws).store._db() as db:
        db.execute("UPDATE work_messages SET state = 'sending', holder = 99999999, held_at = ?", (time.time(),))
    assert set(notices.flush(ws)) == {"telegram", "discord"} and len(phone.sent) == 3


def test_who_may_no_longer_get_it_does_not_and_it_is_given_up_after_a_day(ws, phone):
    watching(ws)
    phone.down = {"42", "43", ws.name}
    hb.beat(FakeAgent(ws, "Disk full"), now=NOON)
    phone.down = {ws.name}
    ws.save_config({"telegram": {"notify_chat_ids": [43]}})
    notices.flush(ws, now=time.time() + 61)
    assert [who for who, _ in phone.sent] == ["43"]
    notices.flush(ws, now=time.time() + 25 * 3600)
    found = {row["person"]: row["state"] for row in state(ws)["delivery"]}
    assert found == {"42": "dropped", "43": "sent", "": "failed"}
    with Watches(ws).store._db() as db:  # the words aren't kept once they arrived
        assert dict(db.execute("SELECT person, text = '' FROM work_messages").fetchall()) == {"42": 1, "43": 1, "": 0}


def test_an_older_store_is_upgraded_and_keeps_what_was_announced(ws):
    store = tasks.Tasks(ws)
    store.create("Read", strategy="review")
    with closing(sqlite3.connect(store.path)) as db, db:
        without_watches(db)
        db.execute("INSERT INTO work_notices VALUES ('aaaaaaaaaa', 'telegram', '7', 5)")
        db.execute("PRAGMA user_version = 8")
    watching(ws)
    assert hb.beat(FakeAgent(ws), now=NOON).outcome == "healthy"
    assert (store.root / "tasks.sqlite3.v8.bak").is_file()
    with store._db() as db:
        assert [row["state"] for row in notices.status(db, "aaaaaaaaaa")] == ["sent"]


def test_a_store_it_cannot_open_is_said_and_runs_nothing(ws):
    watching(ws)
    store = tasks.Tasks(ws)
    store.create("Read", strategy="review")
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("PRAGMA user_version = 99")
    agent = FakeAgent(ws)
    result = hb.beat(agent, now=NOON)
    assert result.outcome == "unknown" and "newer Mishmish" in result.message and agent.runs == []


# ----------------------------------------------------------------------------- clocks
PARIS = schedule.zone("Europe/Paris")


def test_active_hours_and_the_next_time_across_a_clock_change():
    plan = schedule.Schedule(PARIS, 60, "02:00-04:00")
    spring = PARIS.instant(dt.datetime(2026, 3, 29, 0, 30))  # at 02:00 it becomes 03:00
    due = plan.next(spring)
    assert PARIS.at(due).strftime("%H:%M") == "03:00" and due - spring == 90 * 60
    assert schedule.in_active_hours("02:00-04:00", PARIS.at(due))
    autumn = PARIS.instant(dt.datetime(2026, 10, 25, 2, 30))  # 02:30 comes twice
    again = plan.next(autumn)
    assert PARIS.at(again).strftime("%H:%M") == "02:30" and again - autumn == 3600


def test_a_time_of_day_that_is_skipped_or_repeated_happens_once():
    daily = schedule.Schedule(PARIS, at="02:30")
    first = daily.next(PARIS.instant(dt.datetime(2026, 3, 28, 12, 0)))
    assert PARIS.at(first).strftime("%d %H:%M") == "29 03:30"
    assert PARIS.at(daily.next(first)).strftime("%d %H:%M") == "30 02:30"
    once = daily.next(PARIS.instant(dt.datetime(2026, 10, 24, 12, 0)))
    assert PARIS.at(once).strftime("%d %H:%M %z") == "25 02:30 +0200"
    assert PARIS.at(daily.next(once)).strftime("%d %H:%M") == "26 02:30"


def test_days_and_overnight_hours():
    friday = schedule.Schedule(PARIS, at="16:00", days=("fri",))
    assert PARIS.at(friday.next(PARIS.instant(dt.datetime(2026, 10, 30, 16, 0)))).strftime("%m-%d") == "11-06"
    night = schedule.Schedule(PARIS, 30, "22:00-06:00")
    assert PARIS.at(night.next(PARIS.instant(dt.datetime(2026, 10, 30, 5, 45)))).strftime("%d %H:%M") == "30 22:00"
    assert PARIS.at(night.next(PARIS.instant(dt.datetime(2026, 10, 30, 23, 45)))).strftime("%d %H:%M") == "31 00:15"


def test_the_timezone_is_the_computers_until_you_name_one(ws, monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    assert schedule.zone_of(ws).name == "Asia/Tokyo"
    ws.save_config({"heartbeat": {"timezone": "Europe/Paris"}})
    assert schedule.zone_of(ws).name == "Europe/Paris"
    for bad in ("Mars/Olympus", "../../etc/passwd"):
        with pytest.raises(ValueError, match="timezone"):
            schedule.zone(bad)
    ws.save_config({"heartbeat": {"timezone": "Mars/Olympus", "enabled": True}})
    add_checks(ws, "x")
    agent = FakeAgent(ws)
    assert hb.beat(agent, now=NOON).outcome == "unknown" and agent.runs == [] and "Mars" in hb.describe(ws)


def test_scheduler_tick_reports_only_real_beats(ws):
    seen = []
    pulse = hb.Heartbeat(FakeAgent(ws, reply="Alert!"), on_result=seen.append, clock=lambda: NOON)
    assert pulse.tick().outcome == "skipped" and seen == []  # off: nothing reported
    ws.save_config({"heartbeat": {"enabled": True, "notify": False, "every_minutes": 0}})
    add_checks(ws, "x")
    assert pulse.tick().outcome == "unhealthy" and [r.outcome for r in seen] == ["unhealthy"]
    assert pulse.interval_seconds() == 60  # clamped to the 1-minute minimum


def test_cli_heartbeat(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MISHMISH_HOME", raising=False)
    assert main(["init", "--no-auth"]) == 0
    assert main(["heartbeat", "--on", "--every", "15", "--hours", "07:30-23:00", "--timezone", "Europe/Paris"]) == 0
    cfg = Workspace.load().config["heartbeat"]
    assert cfg["enabled"] is True and cfg["every_minutes"] == 15 and cfg["active_hours"] == "07:30-23:00"
    out = capsys.readouterr().out
    assert "on · every 15 min · 07:30-23:00 Europe/Paris · 0 checks" in out
    assert main(["heartbeat", "--hours", "all", "--off"]) == 0
    cfg = Workspace.load().config["heartbeat"]
    assert cfg["enabled"] is False and cfg["active_hours"] == ""
    assert main(["heartbeat", "--hours", "lunchtime"]) == 1 and main(["heartbeat", "--timezone", "Nowhere"]) == 1
    assert main(["heartbeat", "--timezone", "computer"]) == 0 and Workspace.load().config["heartbeat"]["timezone"] == ""
    assert main(["status"]) == 0
    assert "heartbeat:  off" in capsys.readouterr().out
