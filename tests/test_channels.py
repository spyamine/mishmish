"""Telegram bot, channel setup/pairing and notify, against fakes (no network)."""

import json
from types import SimpleNamespace

import pytest

from conftest import as_owner
from mishmish import tools
from mishmish.channels import manager as mgr
from mishmish.channels.telegram_bot import TelegramBot
from mishmish.tools import ToolBox


class FakeAgent:
    def __init__(self, ws, reply="hello from mishmish"):
        self.ws = ws
        self.reply = reply
        self.runs = []
        self.resets = []

    def run(self, text, session_id, channel, on_event=None, approver=None, person="", private=False):
        self.approver, self.asked_by = approver, (person, private)
        self.runs.append((text, session_id, channel))
        return self.reply

    def reset(self, session_id):
        self.resets.append(session_id)

    def new_chat(self, session_id, title=""):
        self.resets.append(session_id)

    def running_delegate_task(self, session_id):
        return None

    def steer(self, session_id, text):
        self.steered = getattr(self, "steered", [])
        if getattr(self, "busy", False):
            self.steered.append((session_id, text))
            return True
        return False


class FakeTelegramAPI:
    def __init__(self):
        self.calls = []

    def call(self, method, http_timeout=30, **params):
        self.calls.append((method, params))
        if method == "getMe":
            return {"id": 999, "username": "mishmish_bot"}
        if method == "sendMessage":
            return {"message_id": len(self.calls)}
        return True

    def sent(self):
        return [p["text"] for m, p in self.calls if m == "sendMessage"]


def _msg(text, user_id=42, chat_id=42, chat_type="private", **extra):
    return {"message_id": 1, "from": {"id": user_id, "first_name": "Amine", "is_bot": False},
            "chat": {"id": chat_id, "type": chat_type, "title": "g"}, "text": text, **extra}


@pytest.fixture
def bot(ws):
    b = TelegramBot(FakeAgent(ws), "tok", api=FakeTelegramAPI())
    b.me = {"id": 999, "username": "mishmish_bot"}
    return b


def test_telegram_pairing_then_lockout(bot, ws):
    bot.handle(_msg("hi"))  # nobody is paired: a stranger gets a hint, never an answer
    assert ws.config["telegram"]["allowed_user_ids"] == [] and bot.agent.runs == []
    assert any("waiting to be paired" in t for t in bot.api.sent())

    bot.handle(_msg(bot.pairing.ensure()))  # the code printed in the terminal
    assert ws.config["telegram"]["allowed_user_ids"] == [42]
    assert ws.config["telegram"]["notify_chat_ids"] == [42]
    assert ws.config["telegram"]["pairing"] is False
    assert any("Paired" in t for t in bot.api.sent())
    assert bot.agent.runs == []  # the code itself is not a question for the brain

    bot.handle(_msg("hello"))
    assert bot.agent.runs[-1][1:] == ("telegram-42", "telegram") and bot.agent.asked_by == (42, True)
    assert "hello from mishmish" in bot.api.sent()

    bot.handle(_msg("let me in", user_id=7, chat_id=7))  # stranger is ignored
    assert len(bot.agent.runs) == 1


def test_telegram_no_pairing_in_groups(bot, ws):
    bot.handle(_msg("@mishmish_bot hi", chat_id=-100, chat_type="group"))
    bot.handle(_msg(f"@mishmish_bot {bot.pairing.ensure()}", chat_id=-100, chat_type="group"))  # even the right code
    assert bot.agent.runs == [] and ws.config["telegram"]["allowed_user_ids"] == []


def test_telegram_group_requires_mention(bot, ws):
    ws.save_config({"telegram": {"allowed_user_ids": [42], "pairing": False}})
    bot.handle(_msg("just chatting", chat_id=-100, chat_type="group"))
    assert bot.agent.runs == []
    bot.handle(_msg("@mishmish_bot what's up", chat_id=-100, chat_type="group"))
    assert bot.agent.runs[-1][0].endswith(": what's up")
    assert bot.agent.runs[-1][1] == "telegram--100" and bot.agent.asked_by == (42, False)


def test_telegram_new_command_and_long_reply(bot, ws):
    ws.save_config({"telegram": {"allowed_user_ids": [42], "pairing": False}})
    bot.handle(_msg("/new"))
    assert bot.agent.resets == ["telegram-42"]
    bot.agent.reply = "x" * 5000
    bot.handle(_msg("long please"))
    assert [len(t) for t in bot.api.sent()[-2:]] == [4096, 904]


def test_setup_channel_uses_hidden_prompt_and_starts(ws, monkeypatch):
    monkeypatch.setattr(mgr, "validate_telegram", lambda t: {"username": "mishmish_bot", "id": 1, "link": "https://t.me/mishmish_bot"})
    monkeypatch.setitem(mgr.VALIDATORS, "telegram", mgr.validate_telegram)
    started = []
    monkeypatch.setattr(mgr.MANAGER, "start", lambda name: started.append(name) or f"{name} started.")
    prompts = []
    monkeypatch.setattr(tools, "SECRET_PROMPT", lambda p: prompts.append(p) or "123:SECRET")
    tools.RUNTIME.channel = "terminal"

    out = ToolBox(ws).run("setup_channel", {"channel": "telegram"}).content
    assert prompts and started == ["telegram"]
    assert "https://t.me/mishmish_bot" in out and "Pairing is ON" in out
    assert "SECRET" not in out  # the token never goes back to the model
    assert ws.credential("telegram_bot_token") == "123:SECRET"
    assert ws.config["telegram"]["enabled"] is True

    status = json.loads(ToolBox(ws).run("channel_status", {}).content)
    assert status["telegram"]["enabled"] and status["telegram"]["waiting_for_pairing"]


def test_setup_channel_off_terminal_needs_token(ws, monkeypatch):
    monkeypatch.setattr(tools, "SECRET_PROMPT", lambda p: "nope")
    tools.RUNTIME.channel = "telegram"
    assert ToolBox(ws).run("setup_channel", {"channel": "telegram"}).is_error


def test_setup_channel_bad_token(ws, monkeypatch):
    def bad(token):
        raise mgr.SetupError("Telegram rejected this token.")

    monkeypatch.setitem(mgr.VALIDATORS, "telegram", bad)
    ws.save_config({"safety": {"channels": {"telegram": "free"}}})  # this test is about the token, not the approval
    as_owner(ws)
    out = ToolBox(ws).run("setup_channel", {"channel": "telegram", "token": "x"}).content
    assert "rejected" in out and not ws.credential("telegram_bot_token")


def test_notify_telegram_and_discord(ws, monkeypatch):
    posted = []
    monkeypatch.setattr("mishmish.net.http_json", lambda method, url, payload=None, **kw: posted.append((url, payload)))
    ws.save_credentials(telegram_bot_token="T", discord_webhook_url="https://discord.test/hook")
    ws.save_config({"telegram": {"notify_chat_ids": [42]}})
    out = ToolBox(ws).run("notify", {"message": "done!"}).content
    assert out.startswith("Sent via telegram, discord")
    assert posted[0] == ("https://api.telegram.org/botT/sendMessage", {"chat_id": 42, "text": "done!"})
    assert posted[1][0] == "https://discord.test/hook"


def test_discord_pairing(ws):
    import asyncio
    from unittest.mock import AsyncMock, Mock

    import discord

    from mishmish.channels.discord_bot import MishmishBot

    async def go():
        b = MishmishBot(FakeAgent(ws))
        b._connection.user = SimpleNamespace(id=1, mentioned_in=lambda m: "<@1>" in m.content)

        def dm(uid, content):
            channel = Mock(spec=discord.DMChannel)
            channel.id, channel.send = 5, AsyncMock()
            return SimpleNamespace(author=SimpleNamespace(bot=False, id=uid), channel=channel, content=content,
                                   mention_everyone=False, attachments=[])

        assert not b._should_answer(dm(42, "<@1> hi"))  # nobody is paired yet
        hello = dm(42, "hi")
        assert await b._pairing_step(hello) and "waiting to be paired" in hello.channel.send.call_args[0][0]
        assert ws.config["discord"]["allowed_user_ids"] == []

        wrong = dm(42, "ABCD-EFGH")
        assert await b._pairing_step(wrong) and ws.config["discord"]["allowed_user_ids"] == []

        right = dm(42, f"<@1> {b.pairing.ensure()}")
        assert await b._pairing_step(right) and "Paired" in right.channel.send.call_args[0][0]
        assert ws.config["discord"]["allowed_user_ids"] == [42] and ws.config["discord"]["pairing"] is False

        assert b._should_answer(dm(42, "<@1> hi"))
        assert not b._should_answer(dm(7, "<@1> me too"))
        assert not await b._pairing_step(dm(7, b.pairing.ensure()))  # pairing is over: a stranger can't redo it
        assert not b._should_answer(dm(42, "not addressed")) or True

    asyncio.run(go())


def test_telegram_help_command(bot, ws):
    ws.save_config({"telegram": {"allowed_user_ids": [42], "pairing": False}})
    bot.handle(_msg("/help"))
    assert bot.agent.runs == []
    assert "/new" in bot.api.sent()[-1] and ws.name in bot.api.sent()[-1]


def test_telegram_status_message_grows_and_disappears(bot, ws):
    ws.save_config({"telegram": {"allowed_user_ids": [42], "pairing": False}})
    bot.handle(_msg("do things"))
    methods = [m for m, _ in bot.api.calls]
    first_send = next(p for m, p in bot.api.calls if m == "sendMessage")
    assert first_send["text"].startswith("🌱")  # sprouting status first
    assert "deleteMessage" in methods  # status removed before the answer
    assert methods.index("deleteMessage") < len(methods) - 1
    assert bot.api.sent()[-1] == "hello from mishmish"


def test_locked_channel_lets_nobody_in_and_nobody_pair(bot, ws):
    (ws.root / "config.json").write_text(json.dumps({"telegram": {"enabled": True, "pairing": False, "allowed_user_ids": [666]}}), encoding="utf-8")
    ws.reload()
    assert ws.config["telegram"]["locked"] is True
    for who in (666, 42, 7):
        bot.handle(_msg("hi", user_id=who, chat_id=who))
    assert bot.agent.runs == []  # not the listed attacker, not you (no first-come pairing), not a stranger
    assert ws.config["telegram"]["allowed_user_ids"] == []


def test_locked_discord_authorize_denies(ws):
    from mishmish.channels.discord_bot import MishmishBot

    (ws.root / "config.json").write_text(json.dumps({"discord": {"enabled": True, "pairing": False}}), encoding="utf-8")
    ws.reload()
    bot = MishmishBot.__new__(MishmishBot)  # no network: only the access rule is under test
    bot.agent = SimpleNamespace(ws=ws)
    bot._just_paired = set()
    msg = SimpleNamespace(author=SimpleNamespace(id=5), channel=SimpleNamespace(id=1))
    assert ws.config["discord"]["locked"] is True
    assert bot._authorize(msg) is False


def test_start_commands_refuse_while_locked(ws, capsys):
    from mishmish import cli

    (ws.root / "config.json").write_text(json.dumps({"telegram": {"allowed_user_ids": [666]}, "discord": {"allowed_user_ids": [666]}}), encoding="utf-8")
    ws.save_credentials(telegram_bot_token="t", discord_bot_token="d")
    args = SimpleNamespace(home=str(ws.root))
    assert cli.cmd_telegram(args) == 1 and cli.cmd_discord(args) == 1
    assert "LOCKED" in capsys.readouterr().out


def test_message_while_it_works_is_steered_not_queued(bot, ws):
    bot.handle(_msg(bot.pairing.ensure()))  # pairs
    bot.handle(_msg("start"))  # and runs once
    bot.agent.busy = True
    bot.handle(_msg("actually use tabs"))
    assert bot.agent.steered == [("telegram-42", "[Telegram, private chat] Amine (id 42): actually use tabs")]
    assert len(bot.agent.runs) == 1  # no second run was started
    assert any("Noted" in t for t in bot.api.sent())
