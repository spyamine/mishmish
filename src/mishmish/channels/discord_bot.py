"""Talk to your mishmish on Discord.

Two-way chat needs a bot token (a webhook can only *send* messages). Run `mishmish setup discord`
(or ask your mishmish): it validates the token and prints the invite URL for your server.

The mishmish answers in DMs, when @mentioned, and to every message in `discord.channel_ids` (config.json).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time

import discord

from .. import garden, mission_view, owner, policy, quota_refresh
from ..agent import Agent, Event
from ..help import chat_help
from ..narrate import describe
from ..pairing import NOT_A_CODE, PAIRED, Pairing, reply_for

log = logging.getLogger("mishmish.discord")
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


class MishmishBot(discord.Client):
    def __init__(self, agent: Agent):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(intents=intents)
        self.agent = agent
        self.pairing = Pairing("discord")
        self._hinted: dict[int, float] = {}  # user id -> when they last got "I'm waiting to be paired"

    @property
    def cfg(self) -> dict:
        return self.agent.ws.config["discord"]  # read live: pairing can change it at runtime

    def _authorize(self, message: discord.Message) -> bool:
        if self.cfg.get("locked"):  # the project's channel settings aren't imported yet: nobody gets in, nobody pairs
            return False
        allowed = {int(x) for x in self.cfg.get("allowed_user_ids") or []}
        return message.author.id in allowed  # no owner yet: nobody gets in (see _pairing_step)

    def _pairing_open(self) -> bool:
        cfg = self.cfg
        return bool(cfg.get("pairing", True)) and not cfg.get("locked") and not cfg.get("allowed_user_ids")

    async def _pairing_step(self, message: discord.Message) -> bool:
        """While nobody is paired, a private message is a pairing attempt. True when this message was one."""
        if message.author.bot or not isinstance(message.channel, discord.DMChannel) or not self._pairing_open():
            return False
        outcome = self.pairing.attempt(message.content or "")
        if outcome == PAIRED:
            self.agent.ws.save_config({"discord": {"allowed_user_ids": [message.author.id], "pairing": False},
                                       "owner": {"accounts": {"discord": {str(message.author.id): owner.YOU}}}})
            print(f"\n[discord] paired with {message.author} (user id {message.author.id}). Only they can talk to me there now.")
            await message.channel.send(f"🌱 Paired! I'm {self.agent.ws.name}, and I'll only listen to you here. Let's grow something.")
            return True
        now = time.time()
        if outcome == NOT_A_CODE and now - self._hinted.get(message.author.id, 0) < 60:
            return True  # don't answer a flood of messages one by one
        self._hinted[message.author.id] = now
        await message.channel.send(reply_for(outcome))
        return True

    async def on_ready(self) -> None:
        print(f"[discord] {self.agent.ws.name} is online as {self.user} (id {self.user.id})")
        if self._pairing_open():
            self.pairing.ensure()

    def _should_answer(self, message: discord.Message) -> bool:
        if message.author.bot or message.author == self.user:
            return False
        addressed = (
            isinstance(message.channel, discord.DMChannel)
            or message.channel.id in {int(x) for x in self.cfg.get("channel_ids") or []}
            or (self.user is not None and self.user.mentioned_in(message) and not message.mention_everyone)
        )
        return addressed and self._authorize(message)

    def _clean_content(self, message: discord.Message) -> str:
        text = message.content
        if self.user:
            text = text.replace(f"<@{self.user.id}>", "").replace(f"<@!{self.user.id}>", "")
        text = text.strip()
        if message.attachments:
            text += "\n" + "\n".join(f"[attachment: {a.filename} {a.url}]" for a in message.attachments)
        return text

    async def _hear(self, message: discord.Message) -> str:
        """Voice messages and audio files, written down before the brain sees them. The chat is shown what was heard."""
        from .. import voice

        audio = [a for a in message.attachments if (a.content_type or "").startswith("audio/")]
        if not audio or not voice.enabled():
            return ""
        loop = asyncio.get_running_loop()
        inbox = self.agent.ws.root / "inbox"
        inbox.mkdir(exist_ok=True)

        def send(line: str) -> None:  # from the transcribing thread, onto the bot's loop
            asyncio.run_coroutine_threadsafe(message.channel.send(line[:MAX_LEN]), loop).result(timeout=15)

        heard = []
        for attachment in audio:
            path = inbox / re.sub(r"[^A-Za-z0-9_.-]", "_", f"{attachment.id}_{attachment.filename}")
            try:
                await attachment.save(path)
            except Exception as e:
                await message.channel.send(f"🥀 I couldn't download that voice message: {e}"[:MAX_LEN])
                continue
            async with message.channel.typing():
                text = await asyncio.to_thread(voice.for_chat, path, send, self.agent.ws)
            if text:
                heard.append(voice.as_message(text))
        return "\n".join(heard)

    async def on_message(self, message: discord.Message) -> None:
        if await self._pairing_step(message):
            return
        if not self._should_answer(message):
            return
        text = self._clean_content(message)
        if not text:
            return
        if text.strip().lower() in ("/help", "!help"):
            await message.channel.send(chat_help(self.agent.ws.name, self.agent.ws.emoji))
            return
        if text.strip().lower() in ("/new", "!new"):
            self.agent.new_chat(f"discord-{message.channel.id}")
            await message.channel.send("🌱 Fresh soil: new conversation started (I still remember you).")
            return

        if text.strip().lower().split()[0] in ("/brain", "!brain", "/legume", "!legume") or quota_refresh.chat_request(text):
            from ..brain_cli import chat_command

            brain_loop = asyncio.get_running_loop()
            reply = await asyncio.to_thread(
                chat_command, self.agent.ws, text.strip(), isinstance(message.channel, discord.DMChannel),
                lambda line: asyncio.run_coroutine_threadsafe(message.channel.send(line[:MAX_LEN]), brain_loop),
                shared=policy.is_shared(self.agent.ws, "discord", message.author.id, isinstance(message.channel, discord.DMChannel)),
                asker={"channel": "discord", "session": f"discord-{message.channel.id}", "person": message.author.id,
                       "private": isinstance(message.channel, discord.DMChannel)})
            for chunk in split_message(reply):
                await message.channel.send(chunk)
            return

        lowered = text.strip().lower()
        if lowered.split()[0] in ("/knowledge", "!knowledge"):
            from .. import knowledge

            reply = await asyncio.to_thread(knowledge.command, self.agent.ws, text.strip(), "discord", message.author.id,
                                            isinstance(message.channel, discord.DMChannel))
            for chunk in split_message(reply):
                await message.channel.send(chunk)
            return
        if lowered.split()[0] in ("/whatsnew", "!whatsnew"):
            from ..whatsnew import command_text

            for chunk in split_message(command_text(lowered.split()[-1] == "all")):
                await message.channel.send(chunk)
            return
        if lowered in ("/stop", "!stop"):
            reply = await asyncio.to_thread(self.agent.request_stop, f"discord-{message.channel.id}", "discord",
                                            private=isinstance(message.channel, discord.DMChannel),
                                            person=message.author.id, delivery=message.id)
            await message.channel.send(reply)
            return
        if lowered.split()[0] in ("/voice", "!voice"):
            from .. import voice

            reply = voice.chat_command(self.agent.ws, "/voice " + " ".join(text.strip().split()[1:]),
                                       shared=policy.is_shared(self.agent.ws, "discord", message.author.id, isinstance(message.channel, discord.DMChannel)))
            if len(lowered.split()) == 1:
                reply = "🎙 Send me a voice message: I'll show you what I heard, then answer it.\n\n" + reply
            await message.channel.send(reply[:MAX_LEN])
            return
        heard = await self._hear(message)
        if heard:
            text = f"{heard}\n{text}"
        program, task = None, ""
        asking = {"private": isinstance(message.channel, discord.DMChannel), "person": message.author.id}
        if lowered.split()[0] in ("/delegate", "!delegate"):
            parts = text.strip().split(None, 2)
            program = parts[1] if len(parts) > 1 else ""
            task = parts[2] if len(parts) > 2 else ""
            if program in ("list", "status", "stop", "steer", "approve", "accept"):
                reply = await asyncio.to_thread(self.agent.delegate_command, program, task, f"discord-{message.channel.id}", "discord", request_id=message.id, **asking)
                for chunk in split_message(reply):
                    await message.channel.send(chunk)
                return
            if not task:
                await message.channel.send("Usage: /delegate codex|claude_code TASK · /delegate review codex|claude_code TASK · /delegate list · /delegate status ID · /delegate resume ID [worker]")
                return

        handoff = None  # what carries the command out, when it isn't /delegate
        if lowered.split()[0] in ("/mission", "!mission"):
            parts = [*text.strip().split(None, 2), "", ""]
            handoff, program, task = self.agent.mission_command, parts[1] or "list", parts[2]
            if program not in mission_view.RUNS:
                reply = await asyncio.to_thread(handoff, program, task, f"discord-{message.channel.id}", "discord", request_id=message.id, **asking)
                for chunk in split_message(reply):
                    await message.channel.send(chunk)
                return

        if lowered.split()[0] in ("/watch", "!watch"):
            parts = [*text.strip().split(None, 2), "", ""]
            reply = await asyncio.to_thread(self.agent.watch_command, parts[1] or "list", parts[2], f"discord-{message.channel.id}", "discord", request_id=message.id, **asking)
            for chunk in split_message(reply):
                await message.channel.send(chunk)
            return

        loop = asyncio.get_running_loop()
        channel = message.channel
        where = "a DM" if isinstance(channel, discord.DMChannel) else f"#{getattr(channel, 'name', channel.id)}"
        prompt = f"[Discord, {where}] {message.author.display_name} (id {message.author.id}): {text}"
        busy = self.agent.busy_with(f"discord-{channel.id}")
        if busy:
            await channel.send(busy)
            return
        if program and self.agent.is_running(f"discord-{channel.id}"):
            await channel.send("This chat is already running a turn. Use /delegate status ID or /stop.")
            return
        if not program and self.agent.steer(f"discord-{channel.id}", prompt):  # add to the current turn
            try:
                await message.add_reaction("👀")
            except Exception:
                await channel.send("↪ Noted. I'll read this at my next step.")
            return
        def on_loop(coro):  # run a coroutine on the bot's loop from the worker thread and wait for it
            return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=15)

        status = None
        if self.cfg.get("status_messages", True):
            status = garden.ChatStatus(
                send=lambda t: on_loop(channel.send(t)),
                edit=lambda msg, t: on_loop(msg.edit(content=t)),
                delete=lambda msg: on_loop(msg.delete()),
            )

        def on_event(event: Event) -> None:
            if event.kind == "brain":
                asyncio.run_coroutine_threadsafe(channel.send(event.data["text"]), loop)
                return
            if event.kind == "text" and status and not event.data.get("final"):
                status.announce(event.data["text"])  # what it's about to do; only the reply gets a message of its own
                return
            if event.kind != "tool_call":
                return
            if status:
                status.tool(event.data["name"], describe(event.data["name"], event.data.get("args")))
            if self.cfg.get("show_tool_calls"):
                args = json.dumps(event.data["args"], ensure_ascii=False)
                line = f"-# ⚙ {event.data['name']} {args[:180]}"
                asyncio.run_coroutine_threadsafe(channel.send(line), loop)

        allowed_ids = {message.author.id, *map(int, self.cfg.get("allowed_user_ids") or [])}

        def approve(request) -> str:
            # Ask before acting: a message with ✅ / ❌ / ♾️ buttons; waits in this worker thread.
            from .. import safety

            timeout = float(self.agent.ws.config["safety"].get("timeout_seconds") or 600)
            # Neutralise fences so the text can't break out of the quote, and say so if any of it isn't shown.
            detail = safety.printable(request.detail).replace("```", "'" * 3)
            shown = detail if len(detail) <= 1800 else detail[:1800] + "\n… (cut off: more than this would run)"
            text = f"✋ **{request.headline(self.agent.ws.name)}**:\n```\n{shown}\n```Allow?"

            async def send():
                view = ApprovalView(allowed_ids, timeout, request.always_label, request.offer_always, request.choices)
                view.message = await channel.send(text, view=view)
                return view

            view = on_loop(send())
            if not view.done.wait(timeout + 5) or view.answer is None:
                return "timed out"
            if request.choices and view.answer in {value for value, _ in request.choices}:
                return view.answer
            return view.answer if view.answer in (safety.ALLOW, safety.ALWAYS) else safety.DENY

        def run_turn() -> str:
            # Runs in a worker thread, so the status helper can wait on the event loop safely.
            if status:
                status.start()
            try:
                if program:
                    return (handoff or self.agent.delegate_command)(program, task, f"discord-{channel.id}", "discord", on_event, approve,
                                   request_id=getattr(message, "id", None), **asking)
                return self.agent.run(prompt, f"discord-{channel.id}", "discord", on_event, approver=approve, **asking)
            finally:
                if status:
                    status.finish()

        try:
            async with channel.typing():
                reply = await asyncio.to_thread(run_turn)
        except Exception as e:
            log.exception("agent turn failed")
            reply = f"🥀 {garden.pun('oops')} {type(e).__name__}: {e}"
        for chunk in split_message(reply):
            await channel.send(chunk)


class ApprovalView(discord.ui.View):
    """✅ Allow / ❌ Deny / ♾️ Always buttons for one "ask before acting" request."""

    def __init__(self, allowed_ids: set[int], timeout: float, always_label: str, offer_always: bool = True,
                 choices: list[tuple[str, str]] | None = None):
        super().__init__(timeout=timeout)
        self.allowed_ids = allowed_ids
        self.answer: str | None = None
        self.done = threading.Event()
        self.message = None
        self.always.label = f"Always: {always_label}"[:80]
        if not offer_always or choices:
            self.remove_item(self.always)
        if choices:  # pick one: a button for each, plus Deny
            self.remove_item(self.allow)
            for value, label in choices:
                button = discord.ui.Button(label=label[:80], style=discord.ButtonStyle.primary)
                button.callback = self._picker(value, label)
                self.add_item(button)

    def _picker(self, value: str, label: str):
        async def callback(interaction: discord.Interaction) -> None:
            await self._decide(interaction, value, f"✅ {label}")

        return callback

    async def _decide(self, interaction: discord.Interaction, answer: str, label: str) -> None:
        if interaction.user.id not in self.allowed_ids:
            await interaction.response.send_message("This isn't yours to approve.", ephemeral=True)
            return
        self.answer = answer
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(content=f"{interaction.message.content}\n→ {label}", view=self)
        self.done.set()
        self.stop()

    @discord.ui.button(label="Allow", emoji="✅", style=discord.ButtonStyle.success)
    async def allow(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._decide(interaction, "allow", "✅ allowed")

    @discord.ui.button(label="Deny", emoji="❌", style=discord.ButtonStyle.danger)
    async def deny(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._decide(interaction, "deny", "❌ denied")

    @discord.ui.button(label="Always", emoji="♾️", style=discord.ButtonStyle.secondary)
    async def always(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._decide(interaction, "always", "♾️ always allowed")

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(content=f"{self.message.content}\n→ ⏰ no answer, so I didn't do it", view=self)
            except Exception:
                pass
        self.done.set()


def run_discord(agent: Agent, token: str) -> None:
    """Run the bot in the foreground (blocks)."""
    MishmishBot(agent).run(token, log_handler=None)


def start_discord_in_background(agent: Agent, token: str, bot: MishmishBot | None = None) -> threading.Thread:
    """Run the bot on its own event loop in a daemon thread (used with the terminal REPL)."""
    bot = bot or MishmishBot(agent)

    def _target() -> None:
        try:
            asyncio.run(bot.start(token))
        except Exception as e:
            print(f"[discord] stopped: {type(e).__name__}: {e}")

    thread = threading.Thread(target=_target, name="mishmish-discord", daemon=True)
    thread.start()
    return thread
