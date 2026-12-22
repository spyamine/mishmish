"""Channel setup (validate tokens, save config) and in-process channel lifecycle."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from .. import registry
from ..net import HTTPError, http_json
from ..workspace import Workspace

if TYPE_CHECKING:
    from ..agent import Agent

CHANNELS = ("telegram", "discord")
TOKEN_CREDENTIAL = {"telegram": "telegram_bot_token", "discord": "discord_bot_token"}
DISCORD_API = "https://discord.com/api/v10"
# View Channels (1024) + Send Messages (2048) + Read Message History (65536)
DISCORD_PERMISSIONS = 68608


class SetupError(RuntimeError):
    pass


# ----------------------------------------------------------------------------- validation
def validate_telegram(token: str) -> dict:
    from . import telegram_bot

    try:
        data = http_json("POST", f"{telegram_bot.API}/bot{token}/getMe", {})
    except HTTPError as e:
        raise SetupError("Telegram rejected this token. Copy it again from @BotFather.") from e
    me = data["result"]
    return {"username": me.get("username"), "id": me.get("id"), "link": f"https://t.me/{me.get('username')}"}


def validate_discord(token: str) -> dict:
    headers = {"Authorization": f"Bot {token}"}
    try:
        me = http_json("GET", f"{DISCORD_API}/users/@me", headers=headers)
    except HTTPError as e:
        raise SetupError("Discord rejected this token. Reset and copy it again on the Bot page.") from e
    app_id = me["id"]
    try:
        app_id = http_json("GET", f"{DISCORD_API}/oauth2/applications/@me", headers=headers)["id"]
    except Exception:
        pass
    invite = f"https://discord.com/oauth2/authorize?client_id={app_id}&scope=bot&permissions={DISCORD_PERMISSIONS}"
    return {"username": me.get("username"), "id": me["id"], "invite_url": invite}


VALIDATORS = {"telegram": validate_telegram, "discord": validate_discord}


def configure_channel(ws: Workspace, channel: str, token: str, webhook_url: str | None = None) -> dict:
    """Validate a bot token, store it, and enable the channel (with pairing if no owner is set yet)."""
    if channel not in CHANNELS:
        raise SetupError(f"Unknown channel {channel!r}; choose telegram or discord.")
    token = token.strip()
    info = VALIDATORS[channel](token)
    ws.save_credentials(**{TOKEN_CREDENTIAL[channel]: token})
    if webhook_url:
        ws.save_credentials(discord_webhook_url=webhook_url.strip())
    has_owner = bool(ws.config[channel].get("allowed_user_ids"))
    ws.save_config({channel: {"enabled": True, "pairing": not has_owner}})
    info["pairing"] = not has_owner
    return info


def channel_status(ws: Workspace, manager: "ChannelManager | None" = None) -> dict:
    out = {}
    for name in CHANNELS:
        cfg = ws.config[name]
        out[name] = {
            "token_set": bool(ws.credential(TOKEN_CREDENTIAL[name])),
            "enabled": bool(cfg.get("enabled")),
            "running": bool(manager and manager.is_running(name)),
            "paired_user_ids": cfg.get("allowed_user_ids") or [],
            "waiting_for_pairing": bool(cfg.get("pairing")) and not cfg.get("allowed_user_ids"),
        }
    out["discord"]["webhook_set"] = bool(ws.credential("discord_webhook_url"))
    return out


# ----------------------------------------------------------------------------- lifecycle
class ChannelManager:
    """Runs chat channels in background threads next to the terminal REPL."""

    def __init__(self) -> None:
        self.agent: "Agent | None" = None
        self.threads: dict[str, threading.Thread] = {}
        self.bots: dict[str, object] = {}

    def attach(self, agent: "Agent") -> None:
        self.agent = agent

    def is_running(self, name: str) -> bool:
        thread = self.threads.get(name)
        return bool(thread and thread.is_alive())

    def start(self, name: str) -> str:
        if self.agent is None:
            # e.g. inside the MCP server used by Codex: the main mishmish process starts enabled
            # channels after each reply, so it goes live right after this turn.
            return f"{name} will go live as soon as this reply finishes."
        if self.is_running(name):
            return f"{name} is already running."
        unsettled = registry.refusal(self.agent.ws)
        if unsettled:  # the project it was copied from may be answering the same bot
            return f"{name} wasn't started. {unsettled}"
        token = self.agent.ws.credential(TOKEN_CREDENTIAL[name])
        if not token:
            return f"No {name} bot token configured."
        if name == "telegram":
            from .telegram_bot import TelegramBot

            bot = TelegramBot(self.agent, token)
            self.bots[name] = bot

            def _run() -> None:
                try:
                    bot.run()
                except Exception as e:
                    print(f"[telegram] stopped: {type(e).__name__}: {e}")

            thread = threading.Thread(target=_run, name="mishmish-telegram", daemon=True)
            thread.start()
        else:
            from .discord_bot import MishmishBot, start_discord_in_background

            bot = MishmishBot(self.agent)
            self.bots[name] = bot
            thread = start_discord_in_background(self.agent, token, bot)
        self.threads[name] = thread
        return f"{name} started."

    def pairing_code(self, name: str) -> dict | None:
        """The live pairing code of a running bot that has no owner yet, for the dashboard (never for a chat or the brain)."""
        bot = self.bots.get(name)
        pairing = getattr(bot, "pairing", None)
        if pairing is None or not self.is_running(name):
            return None
        cfg = self.agent.ws.config[name] if self.agent else {}
        if not cfg.get("pairing", True) or cfg.get("locked") or cfg.get("allowed_user_ids"):
            return None
        pairing.ensure()  # a fresh one if the last expired
        live = pairing.current()
        return {"code": live[0], "seconds_left": live[1]} if live else None

    def can_stop(self, name: str) -> bool:
        return self.is_running(name) and callable(getattr(self.bots.get(name), "stop", None))

    def stop(self, name: str) -> str:
        if not self.can_stop(name):
            return f"{name} can't be stopped from here. Restart mishmish to stop it."
        self.bots[name].stop()
        self.threads[name].join(timeout=5)
        return f"{name} stopped." if not self.is_running(name) else f"{name} is stopping."

    def start_enabled(self) -> list[str]:
        started = []
        if self.agent is None:
            return started
        for name in CHANNELS if registry.identity(self.agent.ws) else ():
            if self.agent.ws.config[name].get("enabled") and self.agent.ws.credential(TOKEN_CREDENTIAL[name]):
                self.start(name)
                started.append(name)
        return started


MANAGER = ChannelManager()


def of(ws: Workspace) -> ChannelManager:
    """The bots of this project. One program runs those of one project, so for another one there are none."""
    agent = MANAGER.agent
    return MANAGER if agent is None or agent.ws.root == ws.root else ChannelManager()
