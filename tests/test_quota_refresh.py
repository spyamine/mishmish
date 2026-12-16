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


def test_stale_readings_refresh_in_background_but_not_more_than_every_ten_minutes(ws, monkeypatch):
    from mishmish import quota_refresh

    monkeypatch.setattr(brains, "program_path", lambda ws, kind: kind)
    calls = []
    monkeypatch.setattr(quota_refresh, "refresh", lambda ws, say: calls.append(1) or True)
    monkeypatch.setattr(quota_refresh.threading, "Thread", lambda target, args, **kw: type(
        "T", (), {"start": lambda self: target(*args)})())
    now = time.time()
    assert quota_refresh.is_stale(ws, now)  # nothing was ever checked
    assert quota_refresh.refresh_if_stale(ws) and calls == [1]
    homestore.update(lambda data: data.__setitem__("usage_refresh_at", now))
    assert not quota_refresh.is_stale(ws, now + 60)  # an attempt was just made
    assert quota_refresh.is_stale(ws, now + quota_refresh.STALE_AFTER + 1)


def test_brain_refresh_command_runs_the_local_check(ws, monkeypatch, capsys):
    from mishmish import cli, quota_refresh

    monkeypatch.setattr(cli, "_load", lambda args: ws)
    monkeypatch.setattr(quota_refresh, "refresh", lambda ws, say: say("Refreshed 0 of 0 accounts") or True)
    args = cli.build_parser().parse_args(["brain", "refresh"])
    assert cli.cmd_brain(args) == 0
    assert "Refreshed 0 of 0 accounts" in capsys.readouterr().out


def test_dashboard_flags_an_account_that_shares_another_ones_sign_in(ws, monkeypatch):
    from mishmish import dashboard_actions

    accounts.add("claude_code", "twin")
    monkeypatch.setattr(brains, "program_path", lambda ws, kind: kind)
    ws.save_config({"brains": {"enabled": ["claude_code@default", "claude_code@twin"]}})
    monkeypatch.setattr(brain_cli, "identity", lambda ws, kind, account, now=None: {"email": "me@example.com"})
    monkeypatch.setattr(dashboard_actions.quota_refresh, "refresh_if_stale", lambda ws: False)
    rows = [r for r in dashboard_actions.brains_view(ws)["inventory"] if r["kind"] == "claude_code" and r["enabled"]]
    assert rows[0].get("shares_limits_with") is None
    assert all(r["shares_limits_with"] == rows[0]["label"] for r in rows[1:])


def test_home_stays_first_and_backups_follow_by_allowance_left(ws, monkeypatch):
    for name in ("a", "b", "c"):
        accounts.add("claude_code", name)
    monkeypatch.setattr(brains, "program_path", lambda ws, kind: kind)
    homestore.set_consent("claude_code", True)
    ws.save_config({"brains": {"enabled": ["claude_code@a", "claude_code@b", "claude_code@c"], "prefer": "claude_code@a"}})
    for name, used in (("a", 95), ("b", 90), ("c", 20)):
        homestore.save_usage(f"claude_code:{name}", _reading(used))
    order = [s.account for s in brains.resolve_chain(ws) if s.kind == "claude_code"]
    assert order[0] == "a"  # home, even though it is nearly empty
    assert order.index("c") < order.index("b")  # the account with more left comes first among backups

    ws.save_config({"brains": {"project_order": ["claude_code@a", "claude_code@b", "claude_code@c"]}})
    order = [s.account for s in brains.resolve_chain(ws) if s.kind == "claude_code"]
    assert order[:3] == ["a", "b", "c"]  # a dragged order is left alone


def _reading(used, now=None):
    now = now or time.time()
    return {"checked_at": now, "source": "claude_code", "windows": [
        {"name": "seven_day", "used_percent": used, "resets_at": now + 86400, "window_minutes": 10080}]}


def test_switching_account_clears_this_projects_own_pin(ws):
    accounts.add("claude_code", "bberry")
    accounts.add("claude_code", "spyamine")
    brain_cli.chat_command(ws, "/brain account claude_code bberry project")
    assert accounts.current(ws, "claude_code") == "bberry"
    reply = brain_cli.chat_command(ws, "/brain account claude_code spyamine")
    assert "cleared" in reply
    assert accounts.current(ws, "claude_code") == "spyamine"


def test_launch_moves_off_an_exhausted_home_to_the_account_with_most_left(ws, monkeypatch):
    from mishmish import quota_refresh

    accounts.add("claude_code", "bberry")
    accounts.add("claude_code", "spyamine")
    accounts.set_current("claude_code", "bberry")
    monkeypatch.setattr(brains, "program_path", lambda ws, kind: kind if kind == "claude_code" else None)
    monkeypatch.setattr(quota_refresh, "is_stale", lambda ws: False)
    monkeypatch.setattr(brain_cli, "login_ok", lambda ws, spec: True)
    homestore.save_usage("claude_code:bberry", _reading(99))
    homestore.save_usage("claude_code:spyamine", _reading(34))
    homestore.save_usage("claude_code:default", _reading(80))
    brain_cli.use(ws, "claude_code")
    line = quota_refresh.rehome_if_exhausted(ws)
    assert "spyamine" in line and accounts.current(ws, "claude_code") == "spyamine"
    assert quota_refresh.rehome_if_exhausted(ws) is None  # home now has plenty left


def test_launch_switch_wins_over_an_account_pinned_as_home(ws, monkeypatch):
    from mishmish import quota_refresh

    for name in ("a", "c"):
        accounts.add("claude_code", name)
    monkeypatch.setattr(brains, "program_path", lambda ws, kind: kind if kind == "claude_code" else None)
    monkeypatch.setattr(quota_refresh, "is_stale", lambda ws: False)
    monkeypatch.setattr(brain_cli, "login_ok", lambda ws, spec: True)
    homestore.set_consent("claude_code", True)
    ws.save_config({"brains": {"enabled": ["claude_code@a", "claude_code@c"], "prefer": "claude_code@a"}})
    homestore.save_usage("claude_code:a", _reading(98))
    homestore.save_usage("claude_code:c", _reading(10))
    assert "Switched" in quota_refresh.rehome_if_exhausted(ws)
    assert brains.resolve_chain(ws)[0].account == "c"


def test_account_is_re_read_after_a_turn_but_not_in_a_burst(ws, monkeypatch):
    from types import SimpleNamespace

    from mishmish import quota_refresh

    spec = SimpleNamespace(kind="claude_code", account="default", is_local=False)
    monkeypatch.setattr(brains, "program_path", lambda ws, kind: kind)
    now = time.time()
    reading = {"windows": [{"name": "five_hour", "used_percent": 40, "window_minutes": 300, "resets_at": now + 3600}],
               "checked_at": now, "source": "claude_code"}
    calls = []
    monkeypatch.setattr(claude_quota, "refresh_quota", lambda command, env: calls.append(1) or reading)
    homestore.save_usage("claude_code:default", {**reading, "checked_at": now - 300})
    assert quota_refresh.refresh_account_after_turn(ws, spec) is True
    assert quota_refresh.refresh_account_after_turn(ws, spec) is False  # just read: a quick second turn skips it
    assert len(calls) == 1
    assert quota_refresh.refresh_account_after_turn(ws, None) is False
