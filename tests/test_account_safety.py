"""Accounts: deleting one really signs it out, names can't escape, and you can see who you signed in as."""

from __future__ import annotations

import sys

import pytest

from mishmish import accounts, auth, brain_cli, brains, dashboard_actions, homestore
from mishmish.brains import BrainSpec
from mishmish.cli import _brain_login, build_parser, cmd_brain

# Like the macOS Keychain, this stores logins outside the account's folder, so deleting the folder doesn't remove them.
FAKE_CLAUDE = """#!{python}
import json, os, pathlib, sys
store = pathlib.Path({store!r})
store.mkdir(exist_ok=True)
login = store / os.environ.get("CLAUDE_CONFIG_DIR", "default").replace("/", "_")
args = sys.argv[1:]
if args[:2] == ["auth", "logout"]:
    if {logout_works!r}:
        login.unlink(missing_ok=True)
elif args[:2] == ["auth", "login"]:
    email = args[args.index("--email") + 1] if "--email" in args else {browser_email!r}
    login.write_text({browser_email!r} if {ignores_hint!r} else email)
elif args[:2] == ["auth", "status"]:
    out = {{"loggedIn": True, "email": login.read_text(), "subscriptionType": "pro"}} if login.exists() else {{"loggedIn": False}}
    print(json.dumps(out))
"""


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    def make(logout_works=True, browser_email="browser@example.test", ignores_hint=False):
        store = tmp_path / "keychain"
        path = tmp_path / "fake-claude"
        path.write_text(FAKE_CLAUDE.format(python=sys.executable, store=str(store), logout_works=logout_works,
                                           browser_email=browser_email, ignores_hint=ignores_hint))
        path.chmod(0o755)
        monkeypatch.setenv("MISHMISH_CLAUDE_COMMAND", str(path))
        monkeypatch.setattr(brains, "program_path", lambda w, k: str(path) if k == "claude_code" else None)
        monkeypatch.setattr(brains, "claude_command", lambda w: str(path))
        brain_cli._identities.clear()
        return store

    return make


def _login(ws, account, email=None):
    return _brain_login(ws, "claude_code", account, email)


# ----------------------------------------------------------------------------- 1. deleting really signs out
def test_deleting_an_account_removes_the_login_kept_outside_its_folder(ws, fake_claude):
    keychain = fake_claude()
    accounts.add("claude_code", "work")
    assert _login(ws, "work") == 0
    assert len(list(keychain.iterdir())) == 1
    accounts.remove(ws, "claude_code", "work")
    assert list(keychain.iterdir()) == []
    assert "work" not in accounts.all_accounts("claude_code")


def test_an_account_that_stays_signed_in_is_not_deleted(ws, fake_claude):
    fake_claude(logout_works=False)
    path = accounts.add("claude_code", "work")
    assert _login(ws, "work") == 0
    with pytest.raises(ValueError, match="Nothing was deleted"):
        accounts.remove(ws, "claude_code", "work")
    assert path.is_dir()


def test_deleting_says_so_when_the_program_is_gone_and_the_login_may_remain(ws, monkeypatch):
    monkeypatch.setattr(brains, "program_path", lambda w, k: None)
    accounts.add("claude_code", "work")
    assert "may still" in accounts.remove(ws, "claude_code", "work")
    assert "work" not in accounts.all_accounts("claude_code")


def test_an_api_key_in_the_environment_does_not_look_like_a_login(tmp_path, monkeypatch):
    fake = tmp_path / "claude-env"
    fake.write_text(f'#!{sys.executable}\nimport json, os\nprint(json.dumps({{"loggedIn": bool(os.environ.get("ANTHROPIC_API_KEY"))}}))\n')
    fake.chmod(0o755)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert auth.sign_out("claude_code", str(fake), {"CLAUDE_CONFIG_DIR": str(tmp_path)}) is True


def test_the_dashboard_delete_uses_the_same_sign_out(ws, fake_claude):
    keychain = fake_claude()
    accounts.add("claude_code", "work")
    assert _login(ws, "work") == 0
    result = dashboard_actions.brain_action(ws, "account-remove", {"name": "claude_code", "account": "work"})
    assert result["message"].startswith("Deleted account work")
    assert list(keychain.iterdir()) == []
    assert [a["name"] for a in result["brains"]["accounts"]["claude_code"]] == ["default"]


# ----------------------------------------------------------------------------- 2. names can't escape
@pytest.mark.parametrize("kind", ["..", "../..", "codex/..", "anthropic", ""])
def test_a_bad_brain_name_cannot_delete_anything(ws, kind):
    accounts.add("codex", "work")
    with pytest.raises(ValueError):
        accounts.remove(ws, kind, "accounts")
    assert (homestore.home() / "accounts" / "codex" / "work").is_dir()


@pytest.mark.parametrize("name", ["../../x", "a/b", ".."])
def test_a_bad_account_name_never_becomes_a_folder(name):
    with pytest.raises(ValueError):
        accounts.env_for("claude_code", name)
    with pytest.raises(ValueError):
        accounts.folder("claude_code", name)


def test_a_project_setting_cannot_point_a_brain_outside_its_folder(ws):
    ws.save_config({"brains": {"accounts": {"claude_code": "../../../somewhere"}}})
    assert accounts.current(ws, "claude_code") == accounts.DEFAULT


def test_only_real_brains_have_accounts_to_choose(ws):
    assert accounts.all_accounts("..") == [accounts.DEFAULT]
    with pytest.raises(ValueError):
        brain_cli.use_account(ws, "..", "accounts", False)


def test_signing_in_to_an_account_that_does_not_exist_is_refused(ws, fake_claude):
    keychain = fake_claude()
    with pytest.raises(ValueError, match="No claude_code account called wrok"):
        _login(ws, "wrok")
    with pytest.raises(ValueError, match="No claude_code account"):
        _login(ws, "../../x")
    assert not keychain.exists()


def test_a_chat_cannot_sign_in_to_a_path(ws):
    reply = brain_cli.chat_command(ws, "/brain login codex ../../x", private=True, send=lambda t: None)
    assert "No codex account" in reply


# ----------------------------------------------------------------------------- 3. the one in use on this computer
def test_the_account_this_computer_uses_cannot_be_deleted_from_a_project_that_overrides_it(ws):
    accounts.add("claude_code", "work")
    accounts.add("claude_code", "proj")
    accounts.set_current("claude_code", "work")
    brain_cli.use_account(ws, "claude_code", "proj", project_only=True)
    with pytest.raises(ValueError, match="in use on this computer"):
        accounts.remove(ws, "claude_code", "work")
    assert "work" in accounts.all_accounts("claude_code")


def test_the_message_names_the_setting_that_keeps_the_account_in_use(ws):
    accounts.add("claude_code", "proj")
    brain_cli.use_account(ws, "claude_code", "proj", project_only=True)
    with pytest.raises(ValueError, match="in use in this project.*--project"):
        accounts.remove(ws, "claude_code", "proj")


# ----------------------------------------------------------------------------- 4. who did I just sign in as?
def test_signing_in_shows_the_email(ws, fake_claude, capsys):
    fake_claude(browser_email="me@example.test")
    accounts.add("claude_code", "work")
    assert _login(ws, "work") == 0
    assert "Signed in as me@example.test" in capsys.readouterr().out


def test_a_second_account_with_the_same_email_gets_a_warning(ws, fake_claude, capsys):
    fake_claude(browser_email="Same@example.test")
    accounts.add("claude_code", "a")
    accounts.add("claude_code", "b")
    assert _login(ws, "a") == 0
    assert "same email" not in capsys.readouterr().out
    assert _login(ws, "b") == 0  # still signed in, so not a failure: you may want to keep it
    out = capsys.readouterr().out
    assert "same email as a," in out and "--account b" in out


def test_the_email_is_passed_to_the_sign_in_page(ws, fake_claude, capsys):
    fake_claude()
    accounts.add("claude_code", "work")
    assert _login(ws, "work", "wanted@example.test") == 0
    assert "Signed in as wanted@example.test" in capsys.readouterr().out


def test_signing_in_as_someone_else_than_you_asked_is_called_out(ws, fake_claude, capsys):
    fake_claude(browser_email="browser@example.test", ignores_hint=True)
    accounts.add("claude_code", "work")
    assert _login(ws, "work", "wanted@example.test") == 0
    out = capsys.readouterr().out
    assert "wanted@example.test" in out and "browser@example.test" in out and "⚠" in out


def test_comparing_emails_sees_a_login_changed_a_moment_ago(ws, fake_claude):
    fake_claude(browser_email="me@example.test")
    accounts.add("claude_code", "work")
    brain_cli._identities[("claude_code", "work")] = (9e12, {"email": "old@example.test"})
    lines = brain_cli.sign_in_report(ws, "claude_code", "work")
    assert lines == []  # really signed out, whatever the old reading said


@pytest.mark.parametrize("email", ["--sso", "not-an-email", "a b@example.test"])
def test_a_bad_email_is_refused_before_anything_runs(email, tmp_path):
    ran = []
    with pytest.raises(ValueError):
        auth.claude_login(sys.executable, run=lambda *a, **k: ran.append(a), email=email)
    assert not ran


def test_only_claude_code_can_prefill_an_email(ws):
    with pytest.raises(ValueError, match="Only Claude Code"):
        _brain_login(ws, "codex", None, "me@example.test")
    with pytest.raises(ValueError, match="Only Claude Code"):
        dashboard_actions.login_task(ws, "codex", None, lambda line: None, "me@example.test")


def test_the_cli_takes_email(ws, fake_claude, capsys):
    fake_claude()
    args = build_parser().parse_args(["--home", str(ws.root), "brain", "add", "claude_code", "--account", "work", "--email", "wanted@example.test"])
    assert cmd_brain(args) == 0
    assert "Signed in as wanted@example.test" in capsys.readouterr().out


def test_email_without_an_account_on_add_is_refused_not_ignored(ws, fake_claude, capsys):
    fake_claude()
    args = build_parser().parse_args(["--home", str(ws.root), "brain", "add", "claude_code", "--email", "wanted@example.test"])
    assert cmd_brain(args) == 1
    assert "--account" in capsys.readouterr().out


def test_the_dashboard_reports_the_same_sign_in(ws, fake_claude):
    fake_claude(browser_email="Same@example.test")
    accounts.add("claude_code", "a")
    said = []
    assert dashboard_actions.login_task(ws, "claude_code", "a", said.append)
    assert any("Signed in as Same@example.test" in line for line in said)
    said.clear()
    assert dashboard_actions.login_task(ws, "claude_code", "b", said.append, "same@example.test")
    assert any("same email" in line for line in said)


def test_the_dashboard_shows_a_fresh_email_right_after_a_delete(ws, fake_claude):
    fake_claude(browser_email="old@example.test")
    accounts.add("claude_code", "work")
    assert _login(ws, "work") == 0
    assert brain_cli.identity(ws, "claude_code", "work")["email"] == "old@example.test"
    dashboard_actions.brain_action(ws, "account-remove", {"name": "claude_code", "account": "work"})
    accounts.add("claude_code", "work")
    assert brain_cli.identity(ws, "claude_code", "work") == {}


# ----------------------------------------------------------------------------- 5. hints name the right account
def _spec(account):
    return BrainSpec("claude_code", "claude_code", "main", account)


def test_the_login_command_names_the_account():
    assert accounts.login_command("codex") == "mishmish brain login codex"
    assert accounts.login_command("codex", "default") == "mishmish brain login codex"
    assert accounts.login_command("claude_code", "work") == "mishmish brain login claude_code --account work"


def test_the_health_hint_names_the_account():
    state = brains.Health("login", "signed out")
    assert "--account work" in brains.describe_health(_spec("work"), state)
    assert "--account" not in brains.describe_health(_spec("default"), state)


def test_a_failed_dashboard_sign_in_names_the_account(ws, monkeypatch):
    monkeypatch.setattr(auth, "claude_login", lambda *a, **k: False)
    said = []
    assert not dashboard_actions.login_task(ws, "claude_code", "work", said.append)
    assert any("mishmish brain login claude_code --account work" in line for line in said)


def test_the_router_hints_name_the_account(world_router):
    router, spec = world_router
    failure = type("F", (), {"kind": "auth", "__str__": lambda self: "signed out"})()
    assert "--account work" in router._failure_text(spec, failure)


def test_the_login_sweep_names_the_account(ws, monkeypatch):
    from mishmish.router import Router

    spec = _spec("work")
    homestore.set_login_state(spec.key, True)
    monkeypatch.setattr(brains, "resolve_chain", lambda w: [spec])
    monkeypatch.setattr(brain_cli, "login_ok", lambda w, s: False)
    said = []
    Router(ws).sweep_logins(said.append)
    assert said and "--account work" in said[0]


@pytest.fixture
def world_router(ws):
    from mishmish.router import Router

    return Router(ws), _spec("work")


def test_no_test_reads_this_computers_real_codex_usage():
    from pathlib import Path

    from mishmish import usage

    assert usage.codex_home() != Path("~/.codex").expanduser()
