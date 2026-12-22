"""Talk to your mishmish on Telegram, using long polling (no public URL or open port needed).

Setup: message @BotFather in Telegram, send /newbot, copy the token, then run `mishmish setup telegram`
(or let your mishmish walk you through it during onboarding).

The mishmish answers private chats, and in groups: messages that mention it or reply to it,
plus every message in `telegram.chat_ids`.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .. import garden, mission_view, owner, policy, quota_refresh, safety
from ..compat import getenv
from ..agent import Agent, Event
from ..help import chat_help
from ..narrate import describe
from ..net import HTTPError, http_download, http_json
from ..pairing import NOT_A_CODE, PAIRED, Pairing, reply_for

API = getenv("TELEGRAM_API", "https://api.telegram.org")
MAX_LEN = 4096


def split_message(text: str, limit: int = MAX_LEN) -> list[str]:
    from .discord_bot import split_message as _split

    return _split(text, limit)


class TelegramAPI:
    def __init__(self, token: str):
        self.token = token

    def call(self, method: str, http_timeout: float = 30, **params: Any) -> Any:
        payload = {k: v for k, v in params.items() if v is not None}
        data = http_json("POST", f"{API}/bot{self.token}/{method}", payload, timeout=http_timeout)
        if not data or not data.get("ok"):
            raise RuntimeError(f"Telegram {method} failed: {data}")
        return data["result"]

    def download(self, file_id: str) -> bytes:
        info = self.call("getFile", file_id=file_id)
        return http_download(f"{API}/file/bot{self.token}/{info['file_path']}")


class TelegramBot:
    def __init__(self, agent: Agent, token: str, api: TelegramAPI | None = None):
        self.agent = agent
        self.ws = agent.ws
        self.api = api or TelegramAPI(token)
        self.me: dict = {}
        self.stop_event = threading.Event()
        self.pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="mishmish-telegram")
        self._approvals: dict[str, dict] = {}
        self._approvals_lock = threading.Lock()
        self.pairing = Pairing("telegram")
        self._hinted: dict[int, float] = {}  # user id -> when they last got "I'm waiting to be paired"

    @property
    def cfg(self) -> dict:
        return self.ws.config["telegram"]  # read live: pairing can change it at runtime

    # ---------------------------------------------------------------- access control
    def _authorize(self, msg: dict) -> bool:
        user = msg.get("from") or {}
        if user.get("is_bot") or self.cfg.get("locked"):  # locked: the project's channel settings aren't imported yet
            return False
        allowed = {int(x) for x in self.cfg.get("allowed_user_ids") or []}
        if allowed:
            return int(user.get("id", 0)) in allowed
        if self.cfg.get("pairing", True) and msg["chat"]["type"] == "private":
            self._try_pairing(msg)  # the message is the pairing attempt: it never reaches the brain
        return False  # no owner yet (or pairing is off): nobody gets in

    def _try_pairing(self, msg: dict) -> None:
        outcome = self.pairing.attempt(msg.get("text") or msg.get("caption") or "")
        if outcome == PAIRED:
            self._pair(msg)
            return
        user_id, now = int(msg["from"]["id"]), time.time()
        if outcome == NOT_A_CODE and now - self._hinted.get(user_id, 0) < 60:
            return  # don't answer a flood of messages one by one
        self._hinted[user_id] = now
        self.api.call("sendMessage", chat_id=msg["chat"]["id"], text=reply_for(outcome))

    def _pair(self, msg: dict) -> None:
        user, chat = msg["from"], msg["chat"]
        self.ws.save_config({
            "telegram": {
                "allowed_user_ids": [int(user["id"])],
                "notify_chat_ids": sorted({*self.cfg.get("notify_chat_ids", []), int(chat["id"])}),
                "pairing": False,
            },
            "owner": {"accounts": {"telegram": {str(int(user["id"])): owner.YOU}}},  # they had the code this computer showed
        })
        name = user.get("first_name") or user.get("username") or user["id"]
        print(f"\n[telegram] paired with {name} (user id {user['id']}). Only they can talk to me there now.")
        self.api.call("sendMessage", chat_id=chat["id"], text=f"🌱 Paired! I'm {self.ws.name}, and I'll only listen to you here. Let's grow something.")

    def _addressed(self, msg: dict) -> bool:
        chat = msg["chat"]
        if chat["type"] == "private" or int(chat["id"]) in {int(x) for x in self.cfg.get("chat_ids") or []}:
            return True
        username = self.me.get("username", "")
        text = msg.get("text") or msg.get("caption") or ""
        reply_to = (msg.get("reply_to_message") or {}).get("from") or {}
        return (username and f"@{username}".lower() in text.lower()) or reply_to.get("id") == self.me.get("id")

    # ---------------------------------------------------------------- message handling
    def _shared(self, msg: dict) -> bool:
        return policy.is_shared(self.ws, "telegram", (msg.get("from") or {}).get("id"), msg["chat"]["type"] == "private")

    def _save_attachments(self, msg: dict) -> list[str]:
        return [shown for shown, _, _ in self._download_attachments(msg)]

    def _download_attachments(self, msg: dict) -> list[tuple[str, Any, bool]]:
        """Each attachment as (what to show the brain, the saved path or None, whether it's speech)."""
        found = []
        if msg.get("document"):
            doc = msg["document"]
            found.append((doc["file_id"], doc.get("file_name") or f"{doc['file_unique_id']}", False))
        if msg.get("photo"):
            photo = msg["photo"][-1]  # largest size
            found.append((photo["file_id"], f"photo_{photo['file_unique_id']}.jpg", False))
        if msg.get("voice"):
            voice = msg["voice"]
            found.append((voice["file_id"], f"voice_{voice['file_unique_id']}.ogg", True))
        if msg.get("audio"):
            audio = msg["audio"]
            found.append((audio["file_id"], audio.get("file_name") or f"audio_{audio['file_unique_id']}.mp3", True))
        if msg.get("video_note"):  # the round video messages: their sound is speech too
            note = msg["video_note"]
            found.append((note["file_id"], f"videonote_{note['file_unique_id']}.mp4", True))
        saved = []
        inbox = self.ws.root / "inbox"
        if self._shared(msg):  # a shared chat's files get a folder of their own, the only one its turns may open
            inbox = inbox / policy.inbox_name(f"telegram-{msg['chat']['id']}")
        for file_id, name, speech in found:
            try:
                inbox.mkdir(parents=True, exist_ok=True)
                path = inbox / re.sub(r"[^A-Za-z0-9_.-]", "_", name)
                path.write_bytes(self.api.download(file_id))
                saved.append((path.relative_to(self.ws.root).as_posix(), path, speech))
            except Exception as e:
                saved.append((f"(failed to download {name}: {e})", None, False))
        return saved

    def _transcribe(self, chat_id: int, path) -> str | None:
        """Speech becomes text before the brain sees it: the chat is shown what was heard (and any one-time setup)."""
        from .. import voice

        done = threading.Event()
        threading.Thread(target=self._keep_typing, args=(chat_id, done), daemon=True).start()
        try:
            return voice.for_chat(path, lambda line: self.api.call("sendMessage", chat_id=chat_id, text=line), self.ws)
        finally:
            done.set()

    def _keep_typing(self, chat_id: int, done: threading.Event) -> None:
        while not done.is_set():
            try:
                self.api.call("sendChatAction", chat_id=chat_id, action="typing", http_timeout=10)
            except Exception:
                pass
            done.wait(4.5)

    def handle(self, msg: dict) -> None:
        chat_id = msg["chat"]["id"]
        if not self._addressed(msg) or not self._authorize(msg):
            return
        text = (msg.get("text") or msg.get("caption") or "").strip()
        username = self.me.get("username")
        if username:
            text = re.sub(rf"@{re.escape(username)}\b", "", text, flags=re.I).strip()
        if msg.get("text") and text.lower() in safety.SHELL_OK_WORDS and self._approve_shell_turn(msg):
            return
        command = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
        if command == "/help":
            self.api.call("sendMessage", chat_id=chat_id, text=chat_help(self.ws.name, self.ws.emoji))
            return
        if command == "/new":
            self.agent.new_chat(f"telegram-{chat_id}")
            self.api.call("sendMessage", chat_id=chat_id, text="🌱 Fresh soil: new conversation started (I still remember you).")
            return
        if command in ("/brain", "/legume") or quota_refresh.chat_request(text):
            from ..brain_cli import chat_command

            reply = chat_command(self.ws, text, private=msg["chat"]["type"] == "private",
                                 send=lambda line: self.api.call("sendMessage", chat_id=chat_id, text=line),
                                 shared=self._shared(msg),
                                 asker={"channel": "telegram", "session": f"telegram-{chat_id}", "person": (msg.get("from") or {}).get("id"),
                                        "private": msg["chat"]["type"] == "private"})
            for chunk in split_message(reply):
                self.api.call("sendMessage", chat_id=chat_id, text=chunk)
            return
        if command == "/knowledge":
            from .. import knowledge

            reply = knowledge.command(self.ws, text, "telegram", (msg.get("from") or {}).get("id"), msg["chat"]["type"] == "private")
            for chunk in split_message(reply):
                self.api.call("sendMessage", chat_id=chat_id, text=chunk)
            return
        if command == "/whatsnew":
            from ..whatsnew import command_text

            for chunk in split_message(command_text(text.split()[-1].lower() == "all")):
                self.api.call("sendMessage", chat_id=chat_id, text=chunk)
            return
        if command == "/stop":
            reply = self.agent.request_stop(f"telegram-{chat_id}", "telegram", private=msg["chat"]["type"] == "private",
                                            person=(msg.get("from") or {}).get("id"), delivery=msg.get("message_id"))
            self.api.call("sendMessage", chat_id=chat_id, text=reply)
            return
        if command == "/voice":
            from .. import voice

            reply = voice.chat_command(self.ws, text, shared=self._shared(msg))
            if len(text.split()) == 1:
                reply = "🎙 Send me a voice message: I'll show you what I heard, then answer it.\n\n" + reply
            self.api.call("sendMessage", chat_id=chat_id, text=reply)
            return
        program, task = None, ""
        private = msg["chat"]["type"] == "private"
        asking = {"private": private, "person": (msg.get("from") or {}).get("id")}
        if command == "/delegate":
            parts = text.split(None, 2)
            program = parts[1] if len(parts) > 1 else ""
            task = parts[2] if len(parts) > 2 else ""
            if program in ("list", "status", "stop", "steer", "approve", "accept"):
                for chunk in split_message(self.agent.delegate_command(program, task, f"telegram-{chat_id}", "telegram", request_id=msg.get("message_id"), **asking)):
                    self.api.call("sendMessage", chat_id=chat_id, text=chunk)
                return
            if not task:
                self.api.call("sendMessage", chat_id=chat_id, text="Usage: /delegate codex|claude_code TASK · /delegate review codex|claude_code TASK · /delegate list · /delegate status ID · /delegate resume ID [worker]")
                return
        handoff = None  # what carries the command out, when it isn't /delegate
        if command == "/mission":
            parts = [*text.split(None, 2), "", ""]
            handoff, program, task = self.agent.mission_command, parts[1] or "list", parts[2]
            if program not in mission_view.RUNS:
                for chunk in split_message(handoff(program, task, f"telegram-{chat_id}", "telegram", request_id=msg.get("message_id"), **asking)):
                    self.api.call("sendMessage", chat_id=chat_id, text=chunk)
                return
        if command == "/watch":
            parts = [*text.split(None, 2), "", ""]
            for chunk in split_message(self.agent.watch_command(parts[1] or "list", parts[2], f"telegram-{chat_id}", "telegram", request_id=msg.get("message_id"), **asking)):
                self.api.call("sendMessage", chat_id=chat_id, text=chunk)
            return
        if command == "/start" and len(text.split()) == 1:
            text = "(The user just opened our Telegram chat. Say hi briefly.)"

        files = self._download_attachments(msg)
        for shown, path, speech in files:
            heard = self._transcribe(chat_id, path) if speech and path is not None else None
            if heard:
                from ..voice import as_message

                text = (text + "\n" if text else "") + as_message(heard)
        if files:
            text += "\n" + "\n".join(f"[attachment saved to {shown}]" for shown, _, _ in files)
            text = text.strip()
        if not text:
            return

        user = msg.get("from") or {}
        where = "private chat" if msg["chat"]["type"] == "private" else f"group {msg['chat'].get('title', chat_id)}"
        prompt = f"[Telegram, {where}] {user.get('first_name', '')} (id {user.get('id')}): {text}"

        busy = self.agent.busy_with(f"telegram-{chat_id}")
        if busy:
            self.api.call("sendMessage", chat_id=chat_id, text=busy)
            return
        if program and self.agent.is_running(f"telegram-{chat_id}"):
            self.api.call("sendMessage", chat_id=chat_id, text="This chat is already running a turn. Use /delegate status ID or /stop.")
            return
        if not program and self.agent.steer(f"telegram-{chat_id}", prompt):  # add to the current turn
            self.api.call("sendMessage", chat_id=chat_id, text="↪ Noted. I'll read this at my next step.")
            return

        status = None
        if self.cfg.get("status_messages", True):
            status = garden.ChatStatus(
                send=lambda t: self.api.call("sendMessage", chat_id=chat_id, text=t)["message_id"],
                edit=lambda mid, t: self.api.call("editMessageText", chat_id=chat_id, message_id=mid, text=t),
                delete=lambda mid: self.api.call("deleteMessage", chat_id=chat_id, message_id=mid),
            )

        def on_event(event: Event) -> None:
            if event.kind == "brain":
                self.api.call("sendMessage", chat_id=chat_id, text=event.data["text"])
                return
            if event.kind == "text" and status and not event.data.get("final"):
                status.announce(event.data["text"])  # what it's about to do; only the reply gets a message of its own
                return
            if event.kind != "tool_call":
                return
            if status:
                status.tool(event.data["name"], describe(event.data["name"], event.data.get("args")))
            if self.cfg.get("show_tool_calls"):
                args = json.dumps(event.data["args"], ensure_ascii=False)[:180]
                self.api.call("sendMessage", chat_id=chat_id, text=f"⚙ {event.data['name']} {args}")

        done = threading.Event()
        threading.Thread(target=self._keep_typing, args=(chat_id, done), daemon=True).start()
        if status:
            status.start()
        try:
            approver = self.approver_for(chat_id, int(user.get("id", 0)))
            if program:
                reply = (handoff or self.agent.delegate_command)(program, task, f"telegram-{chat_id}", "telegram", on_event, approver,
                                                    request_id=msg.get("message_id"), **asking)
            else:
                reply = self.agent.run(prompt, f"telegram-{chat_id}", "telegram", on_event, approver=approver, **asking)
        except Exception as e:
            reply = f"🥀 {garden.pun('oops')} {type(e).__name__}: {e}"
        finally:
            done.set()
            if status:
                status.finish()
        for chunk in split_message(reply or "(no reply)"):
            self.api.call("sendMessage", chat_id=chat_id, text=chunk)

    # ---------------------------------------------------------------- ask before acting
    def _approve_shell_turn(self, msg: dict) -> bool:
        reply_id = (msg.get("reply_to_message") or {}).get("message_id")
        with self._approvals_lock:
            pending_shell = [pending for pending in self._approvals.values()
                             if pending["shell"] and not pending["event"].is_set()
                             and pending["chat_id"] == msg["chat"]["id"]
                             and pending["user_id"] == (msg.get("from") or {}).get("id")
                             and (reply_id is None or reply_id == pending.get("message_id"))]
            if len(pending_shell) != 1:
                return False
            pending = pending_shell[0]
            pending["answer"] = safety.ALLOW_SHELL_TURN
            pending["event"].set()
            return True

    def approver_for(self, chat_id: int, user_id: int):
        """Ask with buttons, or accept a typed 'ok' for the turn's shell commands."""

        def approve(request) -> str:
            timeout = float(self.ws.config["safety"].get("timeout_seconds") or 600)
            shell = request.tool == "bash"
            pending = {"event": threading.Event(), "answer": None, "chat_id": chat_id, "user_id": user_id,
                       "shell": shell, "choices": request.choices}
            text = f"✋ {request.headline(self.ws.name)}:\n\n{request.detail}\n\nAllow?"
            if shell:
                text += " Reply ok to allow shell commands for this task."
            rows = [[
                {"text": "✅ Allow", "callback_data": f"ok:{request.id}"},
                {"text": "❌ Deny", "callback_data": f"no:{request.id}"},
            ]]
            if request.choices:
                text = f"✋ {request.headline(self.ws.name)}:\n\n{request.detail}"
                rows = [[{"text": label[:60], "callback_data": f"pick{i}:{request.id}"}]
                        for i, (_, label) in enumerate(request.choices)]
                rows.append([{"text": "❌ None of these", "callback_data": f"no:{request.id}"}])
            elif request.offer_always:
                rows.append([{"text": f"♾️ Always: {request.always_label}"[:60], "callback_data": f"always:{request.id}"}])
            keyboard = {"inline_keyboard": rows}
            with self._approvals_lock:
                self._approvals[request.id] = pending
            try:
                sent = self.api.call("sendMessage", chat_id=chat_id, text=text, reply_markup=keyboard)
                with self._approvals_lock:
                    pending["message_id"] = sent["message_id"]
                pending["event"].wait(timeout)
            finally:
                with self._approvals_lock:
                    self._approvals.pop(request.id, None)
            answer = pending["answer"]
            if answer in (None, safety.ALLOW_SHELL_TURN):
                label = "✅ Shell allowed for this task" if answer else "⏰ No answer, so I didn't do it."
                try:
                    self.api.call("editMessageText", chat_id=chat_id, message_id=sent["message_id"], text=f"{text}\n\n{label}")
                except (OSError, RuntimeError) as e:
                    print(f"[telegram] error updating an approval: {type(e).__name__}: {e}")
            return answer or "timed out"

        return safety.shell_approval_for_turn(approve)

    def handle_callback(self, cq: dict) -> None:
        action, _, request_id = (cq.get("data") or "").partition(":")
        user_id = int((cq.get("from") or {}).get("id", 0))
        with self._approvals_lock:
            pending = self._approvals.get(request_id)
        if pending is None:
            self.api.call("answerCallbackQuery", callback_query_id=cq["id"], text="This request has expired.")
            return
        allowed = {pending["user_id"], *map(int, self.cfg.get("allowed_user_ids") or [])}
        asked_in, here = pending["chat_id"], ((cq.get("message") or {}).get("chat") or {}).get("id", pending["chat_id"])
        if user_id not in allowed or here != asked_in:
            self.api.call("answerCallbackQuery", callback_query_id=cq["id"], text="This isn't yours to approve.")
            return
        answer, label = {"ok": (safety.ALLOW, "✅ Allowed"), "always": (safety.ALWAYS, "♾️ Always allowed"),
                         }.get(action, (safety.DENY, "❌ Denied"))
        choices = pending.get("choices") or []
        if choices and action.startswith("pick") and action[4:].isdigit() and int(action[4:]) < len(choices):
            answer, label = choices[int(action[4:])][0], f"✅ {choices[int(action[4:])][1]}"
        with self._approvals_lock:
            available = request_id in self._approvals and not pending["event"].is_set()
            if available:
                pending["answer"] = answer
                pending["event"].set()
        if not available:
            self.api.call("answerCallbackQuery", callback_query_id=cq["id"], text="This request has expired.")
            return
        self.api.call("answerCallbackQuery", callback_query_id=cq["id"], text=label)
        message = cq.get("message") or {}
        if message.get("message_id"):
            self.api.call("editMessageText", chat_id=message["chat"]["id"], message_id=message["message_id"],
                          text=f"{message.get('text', '')}\n\n{label}")

    def _safe_callback(self, cq: dict) -> None:
        try:
            self.handle_callback(cq)
        except Exception as e:
            print(f"[telegram] error handling a button: {type(e).__name__}: {e}")

    def _safe_handle(self, msg: dict) -> None:
        try:
            self.handle(msg)
        except Exception as e:
            print(f"[telegram] error handling message: {type(e).__name__}: {e}")

    # ---------------------------------------------------------------- polling loop
    def run(self) -> None:
        self.me = self.api.call("getMe")
        try:  # shows /help and /new in Telegram's command menu
            self.api.call("setMyCommands", commands=[
                {"command": "help", "description": "What I can do"},
                {"command": "new", "description": "Start a fresh conversation"},
                {"command": "brain", "description": "Which brain I'm using, and how switching works"},
                {"command": "delegate", "description": "Hand a coding job to Codex or Claude Code"},
                {"command": "mission", "description": "Follow, pause or resume a mission"},
                {"command": "stop", "description": "Stop what I'm doing"},
                {"command": "voice", "description": "Voice messages: status, model, language, on/off"},
                {"command": "whatsnew", "description": "What changed in mishmish"},
            ])
        except Exception:
            pass
        print(f"[telegram] {self.ws.name} is online as @{self.me.get('username')}")
        if self.cfg.get("pairing", True) and not self.cfg.get("locked") and not self.cfg.get("allowed_user_ids"):
            self.pairing.ensure()
        offset = None
        backoff = 1.0
        while not self.stop_event.is_set():
            try:
                updates = self.api.call(
                    "getUpdates", http_timeout=70, timeout=50, offset=offset, allowed_updates=["message", "callback_query"]
                )
            except HTTPError as e:
                if e.status == 409:
                    print("[telegram] another instance is polling this bot (or a webhook is set). Retrying…")
                elif e.status == 401:
                    print("[telegram] invalid bot token; stopping.")
                    return
                time.sleep(min(backoff, 30))
                backoff *= 2
                continue
            except Exception:
                time.sleep(min(backoff, 30))
                backoff *= 2
                continue
            backoff = 1.0
            for update in updates:
                offset = update["update_id"] + 1
                if "message" in update:
                    self.pool.submit(self._safe_handle, update["message"])
                elif "callback_query" in update:
                    self.pool.submit(self._safe_callback, update["callback_query"])

    def stop(self) -> None:
        self.stop_event.set()


def run_telegram(agent: Agent, token: str) -> None:
    TelegramBot(agent, token).run()
