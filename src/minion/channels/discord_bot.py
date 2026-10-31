"""Talk to your minion on Discord.

Two-way chat needs a bot token (a webhook can only *send* messages). Setup:
  1. https://discord.com/developers/applications -> New Application -> Bot -> copy the token.
  2. On the Bot page enable "Message Content Intent".
  3. OAuth2 -> URL Generator: scope `bot`, permissions: View Channels, Send Messages, Read Message History.
     Open the URL to invite the bot to your server.

The minion answers in DMs, when @mentioned, and to every message in `discord.channel_ids` (config.json).
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading

import discord

from ..agent import Agent, Event

log = logging.getLogger("minion.discord")
MAX_LEN = 2000


def split_message(text: str, limit: int = MAX_LEN) -> list[str]:
    """Split text into Discord-sized chunks, preferring line breaks."""
    chunks: list[str] = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")
    if text.strip():
        chunks.append(text)
    return chunks or ["(no reply)"]


class MinionBot(discord.Client):
    def __init__(self, agent: Agent):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents)
        self.agent = agent
        cfg = agent.ws.config["discord"]
        self.allowed_users = {int(x) for x in cfg.get("allowed_user_ids") or []}
        self.channel_ids = {int(x) for x in cfg.get("channel_ids") or []}
        self.show_tool_calls = bool(cfg.get("show_tool_calls"))

    async def on_ready(self) -> None:
        print(f"[discord] {self.agent.ws.name} is online as {self.user} (id {self.user.id})")

    def _should_answer(self, message: discord.Message) -> bool:
        if message.author.bot or message.author == self.user:
            return False
        if self.allowed_users and message.author.id not in self.allowed_users:
            return False
        if isinstance(message.channel, discord.DMChannel):
            return True
        if message.channel.id in self.channel_ids:
            return True
        return self.user is not None and self.user.mentioned_in(message) and not message.mention_everyone

    def _clean_content(self, message: discord.Message) -> str:
        text = message.content
        if self.user:
            text = text.replace(f"<@{self.user.id}>", "").replace(f"<@!{self.user.id}>", "")
        text = text.strip()
        if message.attachments:
            text += "\n" + "\n".join(f"[attachment: {a.filename} {a.url}]" for a in message.attachments)
        return text

    async def on_message(self, message: discord.Message) -> None:
        if not self._should_answer(message):
            return
        text = self._clean_content(message)
        if not text:
            return
        if text.strip().lower() in ("/new", "!new"):
            self.agent.reset(f"discord-{message.channel.id}")
            await message.channel.send("🧹 Fresh conversation started.")
            return

        loop = asyncio.get_running_loop()
        channel = message.channel

        def on_event(event: Event) -> None:
            if event.kind == "tool_call" and self.show_tool_calls:
                args = json.dumps(event.data["args"], ensure_ascii=False)
                line = f"-# ⚙ {event.data['name']} {args[:180]}"
                asyncio.run_coroutine_threadsafe(channel.send(line), loop)

        where = "a DM" if isinstance(channel, discord.DMChannel) else f"#{getattr(channel, 'name', channel.id)}"
        prompt = f"[Discord, {where}] {message.author.display_name} (id {message.author.id}): {text}"
        try:
            async with channel.typing():
                reply = await asyncio.to_thread(
                    self.agent.run, prompt, f"discord-{channel.id}", "discord", on_event
                )
        except Exception as e:
            log.exception("agent turn failed")
            reply = f"⚠️ {type(e).__name__}: {e}"
        for chunk in split_message(reply):
            await channel.send(chunk)


def run_discord(agent: Agent, token: str) -> None:
    """Run the bot in the foreground (blocks)."""
    MinionBot(agent).run(token, log_handler=None)


def start_discord_in_background(agent: Agent, token: str) -> threading.Thread:
    """Run the bot on its own event loop in a daemon thread (used with the terminal REPL)."""

    def _target() -> None:
        try:
            asyncio.run(MinionBot(agent).start(token))
        except Exception as e:
            print(f"[discord] stopped: {type(e).__name__}: {e}")

    thread = threading.Thread(target=_target, name="minion-discord", daemon=True)
    thread.start()
    return thread
