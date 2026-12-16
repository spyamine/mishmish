"""Accounts: deleting one really signs it out, names can't escape, and you can see who you signed in as."""

from __future__ import annotations

import sys

import pytest

from mishmish import accounts, auth, brain_cli, brains, cli, dashboard_actions, homestore, projects
from mishmish.brains import BrainSpec
from mishmish.cli import _brain_login, build_parser, cmd_brain
from mishmish.router import Router, Turn
from mishmish.safety import DENY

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
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        out = {{"loggedIn": True}}  # seen on the real 2.1.318: true even for an empty folder, and with no email
    print(json.dumps(out))
"""


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    def make(logout_works=True, browser_email="browser@example.test", ignores_hint=False):
        store = tmp_path / "keychain"
        path = tmp_path / "fake-claude"
        path.write_text(FAKE_CLAUDE.format(python=sys.executable, store=str(store), logout_works=logout_works,
                                           browser_email=browser_email, ignores_hint=ignores_hint), encoding="utf-8")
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
    fake.write_text(f'#!{sys.executable}\nimport json, os\nprint(json.dumps({{"loggedIn": bool(os.environ.get("ANTHROPIC_API_KEY"))}}))\n', encoding="utf-8")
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


# ----------------------------------------------------------------------------- what the checks say matches what runs do
SHELL_LOGINS = ["ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"]


@pytest.mark.parametrize("var", SHELL_LOGINS)
def test_a_login_in_the_shell_does_not_make_an_empty_account_look_signed_in(ws, fake_claude, monkeypatch, var):
    """A real turn removes these, so the empty account would fail. The checks must say so."""
    fake_claude()
    accounts.add("claude_code", "work")
    monkeypatch.setenv(var, "fake")
    assert auth.claude_logged_in(brains.claude_command(ws), accounts.env_for("claude_code", "work")) is False
    assert brain_cli.login_ok(ws, BrainSpec("claude_code", "claude_code", account="work")) is False


@pytest.mark.parametrize("var", SHELL_LOGINS)
def test_a_login_in_the_shell_does_not_hide_who_is_signed_in(ws, fake_claude, monkeypatch, var):
    fake_claude()
    accounts.add("claude_code", "work")
    assert _login(ws, "work", "work@example.test") == 0
    monkeypatch.setenv(var, "fake")
    brain_cli.forget_identities()
    assert brain_cli.identity(ws, "claude_code", "work")["email"] == "work@example.test"


@pytest.mark.parametrize("var", SHELL_LOGINS)
def test_a_login_in_the_shell_does_not_block_deleting_an_account(ws, fake_claude, monkeypatch, var):
    keychain = fake_claude()
    accounts.add("claude_code", "work")
    assert _login(ws, "work", "work@example.test") == 0
    monkeypatch.setenv(var, "fake")
    assert "signed it out" in accounts.remove(ws, "claude_code", "work")
    assert list(keychain.iterdir()) == []


def test_signing_in_hides_a_login_in_the_shell_from_the_vendor(ws, fake_claude, monkeypatch):
    fake_claude()
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "fake")
    seen = {}
    auth.claude_login(brains.claude_command(ws), run=lambda cmd, env=None: seen.update(env or {"inherited": "yes"}))
    assert "inherited" not in seen and "CLAUDE_CODE_OAUTH_TOKEN" not in seen


# ----------------------------------------------------------------------------- checks ask about the account in use
def _choose(ws, provider="claude_code"):
    return dashboard_actions.set_main_brain(ws, {"provider": provider})


def test_the_dashboard_accepts_a_brain_whose_chosen_account_works_when_the_normal_login_is_out(ws, fake_claude):
    fake_claude()
    accounts.add("claude_code", "work")
    assert _login(ws, "work", "work@example.test") == 0
    accounts.set_current("claude_code", "work")
    assert "main brain" in _choose(ws)["message"]


def test_the_dashboard_refuses_a_brain_whose_chosen_account_is_out_and_names_it(ws, fake_claude):
    fake_claude()
    assert _login(ws, "default", "me@example.test") == 0
    accounts.add("claude_code", "work")
    accounts.set_current("claude_code", "work")
    with pytest.raises(ValueError, match="--account work"):
        _choose(ws)


def test_the_dashboard_asks_codex_about_the_chosen_account_too(ws, monkeypatch):
    work = accounts.add("codex", "work")
    accounts.set_current("codex", "work")
    monkeypatch.setattr(brains, "program_path", lambda w, p: f"/bin/{p}")
    asked = []
    monkeypatch.setattr(auth, "codex_logged_in", lambda command="codex", env=None: asked.append(env) or True)
    _choose(ws, "codex")
    assert asked == [{"CODEX_HOME": str(work)}]


def test_mishmish_auth_signs_in_the_account_in_use_and_leaves_the_normal_login_alone(ws, fake_claude, monkeypatch):
    fake_claude()
    accounts.add("claude_code", "work")
    accounts.set_current("claude_code", "work")
    monkeypatch.setattr(cli, "_ask", lambda *a, **k: "")
    assert cli._auth_flow(ws, "claude_code") is True
    assert brain_cli.identity(ws, "claude_code", "work")["email"] == "browser@example.test"
    assert brain_cli.identity(ws, "claude_code", "default") == {}


def test_mishmish_auth_asks_codex_about_the_account_in_use(ws, monkeypatch):
    work = accounts.add("codex", "work")
    accounts.set_current("codex", "work")
    seen = []
    monkeypatch.setattr(auth, "codex_path", lambda command="codex": "/bin/codex")
    monkeypatch.setattr(auth, "codex_logged_in", lambda command="codex", env=None: False)
    monkeypatch.setattr(auth, "codex_login", lambda command="codex", device_auth=False, env=None, run=None: seen.append(env) or True)
    monkeypatch.setattr(cli, "_ask", lambda *a, **k: "")
    assert cli._auth_flow(ws, "codex") is True
    assert seen == [{"CODEX_HOME": str(work)}]


def test_a_new_project_sees_the_login_of_the_account_this_computer_uses(ws, fake_claude, tmp_path, monkeypatch):
    fake_claude()
    accounts.add("claude_code", "work")
    assert _login(ws, "work", "work@example.test") == 0
    accounts.set_current("claude_code", "work")
    on_path = tmp_path / "on-path"
    on_path.mkdir()
    (on_path / "claude").symlink_to(brains.claude_command(ws))
    monkeypatch.setenv("PATH", str(on_path))
    assert projects.best_brain() == "claude_code"


# ----------------------------------------------------------------------------- the offer when an account runs out
def _out_of(ws, account="default"):
    """What the owner sees when an account runs out: (accounts to tap, what the request says, messages)."""
    said, asked = [], []

    def tap(request):
        asked.append(request)
        return DENY

    Router(ws).offer_accounts(BrainSpec("claude_code", "claude_code", account=account), Turn("s", "terminal", tap, said.append))
    return [value for value, _ in asked[0].choices] if asked else [], asked[0].detail if asked else "", " ".join(said)


def test_a_different_signed_in_account_is_offered(ws, fake_claude):
    fake_claude()
    assert _login(ws, "default", "me@example.test") == 0
    accounts.add("claude_code", "work")
    assert _login(ws, "work", "work@example.test") == 0
    assert _out_of(ws)[0] == ["work"]


def test_a_signed_out_account_is_not_offered_but_you_learn_how_to_sign_in(ws, fake_claude):
    fake_claude()
    assert _login(ws, "default", "me@example.test") == 0
    accounts.add("claude_code", "work")
    choices, _, said = _out_of(ws)
    assert choices == [] and "mishmish brain login claude_code --account work" in said


def test_an_account_with_the_same_email_is_not_offered_because_it_shares_the_limits(ws, fake_claude):
    fake_claude()
    assert _login(ws, "default", "me@example.test") == 0
    accounts.add("claude_code", "personal")
    assert _login(ws, "personal", "ME@example.test") == 0
    choices, _, said = _out_of(ws)
    assert choices == [] and "personal" in said and "same email" in said


def test_the_offer_also_says_why_the_other_accounts_were_left_out(ws, fake_claude):
    fake_claude()
    assert _login(ws, "default", "me@example.test") == 0
    accounts.add("claude_code", "work")
    assert _login(ws, "work", "work@example.test") == 0
    accounts.add("claude_code", "spare")
    choices, detail, _ = _out_of(ws)
    assert choices == ["work"] and "--account spare" in detail


def test_an_account_it_cannot_check_is_still_offered(ws, monkeypatch):
    """Only you decide, so not knowing is no reason to hide one."""
    accounts.add("claude_code", "work")
    monkeypatch.setattr(brains, "program_path", lambda w, k: None)
    assert _out_of(ws)[0] == ["work"]


# ----------------------------------------------------------------------------- 6. setup offers another account, once
def _setup(ws, monkeypatch, answers):
    """`mishmish auth` for Claude Code, at a terminal, answering its questions in order."""
    answers = iter(answers)
    monkeypatch.setattr(cli, "_ask", lambda *a, **k: next(answers))
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    assert cli._auth_flow(ws, "claude_code") is True
    assert next(answers, None) is None, "a question was left unasked"


def test_setup_offers_another_account_and_signs_it_in_without_switching(ws, fake_claude, monkeypatch):
    fake_claude()
    _setup(ws, monkeypatch, ["", "y", "work", "work@example.test", ""])  # default model, yes, name, email, browser ready
    assert brain_cli.identity(ws, "claude_code", "work")["email"] == "work@example.test"
    assert accounts.current(ws, "claude_code") == accounts.DEFAULT


def test_setup_does_not_ask_again_after_a_no(ws, fake_claude, monkeypatch):
    fake_claude()
    _setup(ws, monkeypatch, ["", "n"])
    _setup(ws, monkeypatch, [""])  # only the model question this time
    assert accounts.all_accounts("claude_code") == [accounts.DEFAULT]


def test_no_offer_for_an_api_key_brain(ws):
    ws.save_config({"provider": "anthropic"})
    assert brain_cli.second_account_offer(ws) is None


def test_no_offer_while_the_normal_login_is_signed_out(ws, fake_claude):
    fake_claude()
    ws.save_config({"provider": "claude_code"})
    assert brain_cli.second_account_offer(ws) is None


def test_no_offer_once_there_is_a_second_account(ws, fake_claude):
    fake_claude()
    ws.save_config({"provider": "claude_code"})
    assert _login(ws, accounts.DEFAULT, "me@example.test") == 0
    assert brain_cli.second_account_offer(ws)["email"] == "me@example.test"
    accounts.add("claude_code", "work")
    assert brain_cli.second_account_offer(ws) is None


def test_the_dashboard_offers_another_account_until_not_now(ws, fake_claude):
    fake_claude()
    ws.save_config({"provider": "claude_code"})
    assert _login(ws, accounts.DEFAULT, "me@example.test") == 0
    assert dashboard_actions.brains_view(ws)["account_offer"]["kind"] == "claude_code"
    assert dashboard_actions.brain_action(ws, "account-offer-later", {})["account_offer"] is None
    assert brain_cli.second_account_offer(ws) is None  # the terminal won't ask either


def test_signing_in_another_account_waits_until_the_browser_is_ready(ws, fake_claude, monkeypatch, capsys):
    fake_claude()
    assert _login(ws, "default", "me@example.test") == 0
    accounts.add("claude_code", "work")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)

    def stop(prompt=""):
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", stop)
    assert _login(ws, "work", "work@example.test") == 1
    said = capsys.readouterr().out
    assert "work@example.test" in said and "me@example.test" in said  # which one it must be, and which not
    assert brain_cli.identity(ws, "claude_code", "work") == {}  # the browser never opened


def test_brain_use_accepts_an_account_name_and_explains_an_unknown_one(ws, fake_claude):
    fake_claude()
    accounts.add("claude_code", "spare")
    _login(ws, "spare")
    assert "first" in brain_cli.use(ws, "spare").lower()
    with pytest.raises(ValueError, match="brain or an account called nobody"):
        brain_cli.use(ws, "nobody")
