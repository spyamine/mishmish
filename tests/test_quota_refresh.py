import datetime as dt
import time

from mishmish import accounts, brain_cli, brains, homestore, usage
from mishmish.dashboard import DashboardApp
from mishmish.providers import claude_quota, codex_backend


def test_refresh_reports_fresh_and_retained_readings(ws, monkeypatch):
    accounts.add("claude_code", "work")
    monkeypatch.setattr(brains, "program_path", lambda ws, kind: kind)
    now = time.time()
    recent = usage.codex_app_server_reading({"rateLimitsByLimitId": {"codex": {
        "primary": {"usedPercent": 20, "windowDurationMins": 300, "resetsAt": now + 3600}}}})
    old = {**recent, "checked_at": now - 300, "source": "claude_code"}
    homestore.save_usage("claude_code:work", old)
    monkeypatch.setattr(codex_backend, "refresh_quota", lambda command, env: recent)
    monkeypatch.setattr(claude_quota, "refresh_quota", lambda command, env: None)
    monkeypatch.setattr(usage, "read_codex", lambda home: old)

    app = DashboardApp(ws, agent=object())
    result = app.chat("Can you refresh the usage stats?")["reply"]
    assert "Refreshed 1 of 3 accounts at" in result
    assert "Claude Code (work) — 5-hour 80% left · checked" in result
    assert "refresh unavailable" in result
    assert homestore.read()["usage_refresh_at"] >= now
    assert homestore.usage("claude_code:work")["checked_at"] == old["checked_at"]

    result = brain_cli.chat_command(ws, "/brain usage")
    assert "Codex (default) — 5-hour 80% left · checked" in result
    assert homestore.usage("codex:default")["checked_at"] == recent["checked_at"]
    assert app.chat("How much quota do I have left?")["reply"] == result


def test_claude_usage_response_is_already_in_percent():
    result = {"rate_limits_available": True, "subscription_type": "pro", "rate_limits": {
        "five_hour": {"utilization": 17, "utilization_precise": 16.3, "resets_at": "2027-01-01T01:00:00Z"},
        "seven_day": {"utilization": 100, "resets_at": None},
        "seven_day_opus": None,
        "extra_usage": {"utilization": 50},
    }}
    reading = claude_quota.quota_reading(result)
    assert [(w["name"], w["used_percent"]) for w in reading["windows"]] == [("five_hour", 16.3), ("seven_day", 100)]
    assert reading["windows"][0]["resets_at"] == dt.datetime(2027, 1, 1, 1, tzinfo=dt.timezone.utc).timestamp()
    assert reading["windows"][1]["resets_at"] is None
    assert claude_quota.quota_reading({**result, "rate_limits_available": False}) is None
