"""The agent loop: model <-> tools, with per-channel sessions persisted in the workspace.

Which brain runs each turn is the router's job (router.py). The agent runs it, and when it fails, asks for the next one.
A provider passed in by hand is simply used as it is, with failures raised to the caller.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from . import tools  # first: loading it also loads the tool modules that import it back
from . import brains, chats, delegate, handoff, learning, legume, mission_view, policy, tasks, usage, work_service
from .brains import PROGRAMS, BrainSpec
from .brains import resolve_chain as brains_resolve
from .failures import classify
from .providers import Provider
from .router import Brain, Router, Turn, one_shot_request
from .safety import ALLOW, ALWAYS, DENY, is_plain, mode_for
from .tools import ToolBox
from .mission_runner import MissionRunner
from .work_service import WorkRequest, WorkService
from .workspace import Workspace


@dataclass
class Event:
    kind: str  # "text" | "tool_call" | "tool_result" | "error" | "steer" | "brain", and "model" for the watcher only
    data: dict[str, Any]


EventHandler = Callable[[Event], None]

# What the model is told when you add a message while it is still working.
STEER_NOTE = ("[Your human sent this while you were working. Read it now and take it into account from here on; "
              "if it changes the plan, change course.]\n")
MAX_QUESTION_CHARS = 1500  # chat approval prompts cut off longer text, and you must see everything you approve
STOPPED = "[Stopped: you asked me to stop. Say 'continue' to let me keep going.]"


class SessionStore:
    """One JSON file per conversation (e.g. `terminal`, `discord-<channel id>`).

    Each brain keeps its own native history in that file, so a brain coming back continues where it left off. Files
    from older versions held one provider's history at the top level, and they load as that brain's.
    """

    def __init__(self, ws: Workspace):
        self.ws = ws

    def _path(self, session_id: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session_id)
        return self.ws.sessions_dir / f"{safe}.json"

    def _read(self, session_id: str) -> dict:
        path = self._path(session_id)
        try:
            data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except json.JSONDecodeError:
            return upgrade_session({})
        return upgrade_session(data if isinstance(data, dict) else {})

    def _write(self, session_id: str, data: dict) -> None:
        path = self._path(session_id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)

    def load(self, session_id: str, provider: str) -> list[dict]:
        return list((self._read(session_id)["brains"].get(provider) or {}).get("messages") or [])

    def save(self, session_id: str, provider: str, messages: list[dict]) -> None:
        data = self._read(session_id)
        data["brains"].setdefault(provider, {})["messages"] = messages
        data["active"] = provider
        self._write(session_id, data)

    def reset(self, session_id: str) -> None:
        self._path(session_id).unlink(missing_ok=True)
        handoff.reset(self.ws, session_id)

    def exists(self, session_id: str) -> bool:
        return self._path(session_id).is_file()

    def load_state(self, session_id: str, provider: str) -> dict:
        return dict((self._read(session_id)["brains"].get(provider) or {}).get("state") or {})

    def save_state(self, session_id: str, provider: str, state: dict) -> None:
        data = self._read(session_id)
        data["brains"].setdefault(provider, {})["state"] = state
        data["active"] = provider
        self._write(session_id, data)

    def meta(self, session_id: str) -> dict:
        return dict(self._read(session_id).get("meta") or {})

    def update_meta(self, session_id: str, **changes: Any) -> None:
        data = self._read(session_id)
        data["meta"] = {**(data.get("meta") or {}), **changes}
        self._write(session_id, data)


def upgrade_session(data: dict) -> dict:
    """The current shape of a session file, whichever version wrote it."""
    if isinstance(data.get("brains"), dict):
        data.setdefault("meta", {})
        return data
    brains: dict = {}
    if data.get("provider"):
        entry = {key: data[key] for key in ("messages", "state") if key in data}
        brains[data["provider"]] = entry
    return {"v": 2, "brains": brains, "active": data.get("provider"), "meta": {}}


class Agent:
    def __init__(self, workspace: Workspace, provider: Provider | None = None, toolbox: ToolBox | None = None,
                 router: Router | None = None):
        self.ws = workspace
        self._fixed = provider
        self.router = None if provider is not None else (router or Router(workspace))
        self.toolbox = toolbox or ToolBox(workspace)
        self.sessions = SessionStore(workspace)
        self.last_turns: dict[str, dict] = {}  # how each session's latest turn went, e.g. for the heartbeat
        self.helper_factory = None  # how helpers are built (tests replace this)
        self.learning_factory = None  # how the brain that thinks back is built (tests replace this)
        self._thinking: list[threading.Thread] = []
        self._reading_docs = threading.Lock()
        self.watcher: Callable[[str, Event], None] | None = None  # sees what each turn does (`mishmish serve` prints it)
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        # Live steering: messages sent while a turn runs are read by the model at its next step.
        self._steer_guard = threading.Lock()
        self._running: set[str] = set()
        self._delegate_tasks: dict[str, str] = {}
        self._delegate_attempts: dict[str, int] = {}
        self._missions: dict[str, str] = {}  # the mission each conversation is carrying out
        self._readers: dict[str, tuple] = {}  # who each running turn is for: channel, person, private, shared
        self._steering: dict[str, list[str]] = {}
        self._cancelled: set[str] = set()

    @property
    def provider(self):
        """The provider given by hand, or else the main brain's (None when it can't be built right now)."""
        return self._fixed if self.router is None else self.router.main_provider()

    # ---------------------------------------------------------------- watching (see activity.py)
    def _notify(self, session_id: str, kind: str, **data: Any) -> None:
        """Nothing about showing what happens may stop it from happening."""
        if self.watcher is None:
            return
        try:
            self.watcher(session_id, Event(kind, data))
        except Exception:
            pass

    def _watched(self, session_id: str, on_event: EventHandler | None, on_status: EventHandler | None = None) -> EventHandler:
        def emit(event: Event) -> None:
            if event.kind in {"routing", "delegation"}:
                if on_status:
                    try:
                        on_status(event)
                    except Exception:
                        pass  # status display must not interrupt a run
                return
            self._notify(session_id, event.kind, **event.data)
            if on_event and event.kind != "model":  # channels show their own status: this one is for the watcher
                on_event(event)

        return emit

    def _watched_approver(self, session_id: str, approver):
        """A turn waiting for your answer looks stuck unless it says so."""
        if approver is None or self.watcher is None:
            return approver

        def ask(request) -> str:
            self._notify(session_id, "waiting", text=request.headline(self.ws.name))
            answer = approver(request)
            self._notify(session_id, "answered", answer=answer)
            return answer

        return ask

    def _watched_turn(self, session_id: str, channel: str, work: Callable[[], str], text: str = "", doing: str = "") -> str:
        self._notify(session_id, "turn_start", channel=channel, text=text, doing=doing)
        try:
            reply = work()
        except Exception as error:
            self._notify(session_id, "turn_end", error=f"{type(error).__name__}: {error}")
            raise
        self._notify(session_id, "turn_end", reply=reply)
        return reply

    def _notify_model(self, session_id: str, spec: BrainSpec, provider: Any = None) -> None:
        from .brain_cli import model_text

        if not spec.model and spec.kind == "claude_code":
            return  # it names the model it really uses as soon as it starts
        model = spec.model or getattr(provider, "model", None) or model_text(self.ws, spec)
        self._notify(session_id, "model", brain=spec.label, model=model)

    # ---------------------------------------------------------------- steering (talk to it while it works)
    def is_running(self, session_id: str) -> bool:
        with self._steer_guard:
            return session_id in self._running

    def running_delegate_task(self, session_id: str) -> str | None:
        with self._steer_guard:
            return self._delegate_tasks.get(session_id)

    def busy_with(self, session_id: str) -> str | None:
        """What to answer while this conversation runs work that can't read notes. None when it doesn't."""
        with self._steer_guard:
            mission, task = self._missions.get(session_id), self._delegate_tasks.get(session_id)
        if mission:
            return f"Mission {mission} is running. Use /mission status {mission}, /mission pause {mission} or /stop."
        return f"Task {task} is running. Use /delegate status {task} or /stop." if task else None

    def steer(self, session_id: str, text: str) -> bool:
        """Hand a message to the turn that is running right now. False = nothing is running: send it normally."""
        readers = self._readers.get(session_id)
        if readers and policy.is_shared(self.ws, *readers[:3]) != readers[3]:
            return False  # who can read this chat changed, so it belongs to the next turn, in a conversation of its own
        with self._steer_guard:
            if session_id not in self._running or session_id in self._delegate_tasks or session_id in self._missions:
                return False
            self._steering.setdefault(session_id, []).append(text)
            return True

    def cancel(self, session_id: str) -> bool:
        """Ask the running turn to stop after its current step (a tool call already started is not killed)."""
        with self._steer_guard:
            if session_id not in self._running:
                return False
            self._cancelled.add(session_id)
            return True

    def request_stop(self, session_id: str, channel: str, *, private=True, person="", delivery="") -> str:
        with self._steer_guard:
            task_id = self._delegate_tasks.get(session_id)
            number = self._delegate_attempts.get(session_id)
            mission = self._missions.get(session_id)
        if mission:
            return mission_view.command(self.ws, WorkRequest("stop", self.ws.root, channel, session_id, private,
                                                             person=str(person or "")), "stop", mission)
        if not task_id:
            return "✋ Stopping." if self.cancel(session_id) else "Nothing is running."
        if number is None:
            return "The worker is being prepared. Check its status for the attempt number."
        request = WorkRequest("stop", self.ws.root, channel, session_id, private, task_id=task_id,
                              person=str(person or ""), delivery=str(delivery or ""), attempt=number)
        try:
            return WorkService(self.ws).control(request).text()
        except (work_service.WorkRefused, tasks.TaskError) as error:
            return str(error)

    def _take_steering(self, session_id: str, finishing: bool = False) -> list[str]:
        """Messages that arrived since the last step. With finishing=True an empty answer also ends the 'running'
        state in the same breath, so a message can't slip in between 'nothing left' and 'done'."""
        with self._steer_guard:
            items = self._steering.pop(session_id, [])
            if finishing and not items:
                self._running.discard(session_id)
            return items

    def _was_cancelled(self, session_id: str) -> bool:
        with self._steer_guard:
            return session_id in self._cancelled

    def _lock(self, session_id: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(session_id, threading.Lock())

    def reset(self, session_id: str) -> None:
        with self._lock(session_id):
            self.sessions.reset(session_id)

    def new_chat(self, session_id: str, title: str = "") -> str | None:
        """`/new`: the old chat moves to History (its id is returned, or None if it was empty) and the next one starts clean."""
        with self._lock(session_id):
            archived = chats.archive(self.ws, session_id, title)
            self.sessions.reset(session_id)
            return archived

    def resume_chat(self, archive_id: str, session_id: str) -> dict:
        """Pick a saved chat up again as this session's live conversation; the one being left is saved first."""
        if self.is_running(session_id):
            raise ValueError("It's working right now. Stop it first.")
        with self._lock(session_id):
            return chats.resume(self.ws, archive_id, session_id)

    def _start_requested_chat(self, session_id: str, emit: EventHandler) -> None:
        """The brain asked (new_chat tool) for a fresh chat: it takes effect now, after its reply."""
        request = chats.take_request(self.ws, session_id)
        if request is None:
            return
        archived = chats.archive(self.ws, session_id, str(request.get("title") or ""), str(request.get("summary") or ""))
        self.sessions.reset(session_id)
        emit(Event("brain", {"text": "🌱 Fresh chat started. The old one is saved in History" if archived
                             else "🌱 Fresh chat started."}))

    # ---------------------------------------------------------------- who can read a conversation (see policy.access)
    def _open_conversation(self, session_id: str, channel: str, emit: EventHandler) -> None:
        """Go on with this conversation only if the people who can read it now are those it was kept for. Otherwise it moves
        to History as it is, and an empty one starts: no thread, message, note or proposal of it reaches the next prompt."""
        self._check_access(channel)  # before the old conversation is touched: work saved earlier may not be for this one any more
        now = tools.RUNTIME.access = policy.access(self.ws, channel)
        with self._steer_guard:
            self._readers[session_id] = (channel, tools.RUNTIME.person, tools.RUNTIME.private, now == policy.SHARED)
        before = chats.access(self.ws, session_id)
        if before == now:
            return
        if before or (now == policy.SHARED and chats.recorded(self.ws, session_id)):  # nothing says who could read it: private
            chats.archive(self.ws, session_id)
            self.sessions.reset(session_id)
            emit(Event("brain", {"text": "🌱 Who can read this chat changed, so a fresh one started. The owner has the old one in History."}))
        if now == policy.SHARED:  # also what a turn that never ended may have left
            chats.take_request(self.ws, session_id)
            delegate.drop_proposal(self.ws, session_id)
        self.sessions.update_meta(session_id, access=now)

    def _check_access(self, channel: str) -> None:
        """Before anything goes to a brain: settings can change while a turn runs."""
        ended = policy.stopped(self.ws, channel)
        if ended:
            raise policy.AccessChanged(ended)

    def _for_its_readers(self, channel: str, emit: EventHandler, work: Callable[[], str]) -> str:
        """The answer, unless people who weren't there when the turn started would read it. What was written about you
        meanwhile is kept out of git."""
        from . import knowledge, privacy

        try:
            guard = knowledge.Guard(self.ws)
        except OSError:
            guard = None
        try:
            notes = privacy.Watch(self.ws)
        except OSError:
            notes = None
        try:
            reply = work()
            self._check_access(channel)
            return reply
        except policy.AccessChanged as changed:
            emit(Event("text", {"text": str(changed), "final": True}))
            return str(changed)
        finally:
            self._keep_proposals(guard, channel, emit)
            self._keep_notes_private(notes, channel, emit)

    def _keep_proposals(self, guard, channel: str, emit: EventHandler) -> None:
        """What a brain added to files that travel waits for you (see knowledge.Guard)."""
        if guard is None:
            return
        try:
            held = guard.finish()
            said = f"🌿 Only you can see this until you review it: {', '.join(held)}. Look at it with /knowledge review" if held else ""
        except Exception as error:
            said = f"⚠ I couldn't keep everything new apart for your review: {error} See: /knowledge review"
        if said and not policy.shared_now(self.ws, channel):
            emit(Event("brain", {"text": said}))

    def _keep_notes_private(self, notes, channel: str, emit: EventHandler) -> None:
        if notes is None:
            return
        try:
            moved = notes.finish()
            said = f"🔒 Git has these, so I kept what's new about you on this computer: {', '.join(moved)}" if moved else ""
        except Exception as error:  # it must not cost you the answer, but you must hear of it
            said = f"⚠ New notes about you may show up in git: {error} See: mishmish privacy"
        if said and not policy.shared_now(self.ws, channel):
            emit(Event("brain", {"text": said}))

    def _with_experience(self, text: str) -> str:
        """Add lessons from past work that match this message (see experience.auto_recall)."""
        from .experience import auto_recall

        try:
            return auto_recall(self.ws, text)
        except Exception:  # experience must never stop the mishmish from answering
            return text

    def _run_backend_turn(self, brain: Brain, user_text: str, session_id: str, channel: str, emit: EventHandler) -> str:
        """Backends like Codex run the whole tool loop themselves; we only keep their thread id."""
        self._check_access(channel)
        key = brain.spec.session_key
        state = self.sessions.load_state(session_id, key)
        level = policy.grants(self.ws, channel)
        if state.get("permission_profile", "legacy") != level:
            state.pop("thread_id", None)  # never resume a provider thread with the old tool grants
        state["permission_profile"] = level
        state["session"] = session_id  # lets the brain's own tools leave a proposal for this conversation
        guarded = mode_for(self.ws, channel) != "free"  # the terminal too: a sandboxed brain could still edit config.local.json
        protected = self.ws.protected_settings() if guarded else None
        started = time.time()
        try:
            reply = brain.provider.run_turn(user_text, state, channel, lambda kind, data: emit(Event(kind, data)))
        finally:
            self.sessions.save_state(session_id, key, state)
            if protected is not None:
                from . import chat_settings

                try:  # what the owner asked for in this chat stays
                    chat_settings.bless_recorded(self.ws, session_id, started, protected)
                finally:  # and nothing, not even a broken record, keeps the guard from putting the rest back
                    undone = self.ws.restore_protected_settings(protected)
                if undone:
                    emit(Event("brain", {"text": f"⚠ This turn tried to change protected settings ({', '.join(undone)}). "
                                                 "I changed them back. Use `mishmish config` if you meant it."}))
        return reply

    def run(
        self,
        user_text: str,
        session_id: str = "terminal",
        channel: str = "terminal",
        on_event: EventHandler | None = None,
        approver=None,
        *,
        on_status: EventHandler | None = None,
        person: object = "",
        private: bool = False,
    ) -> str:
        """Run one user turn to completion and return the mishmish's final reply.

        `approver` answers "ask before acting" requests for this turn (see safety.py); None = nobody to ask.
        `person` is the chat account that wrote, and `private` whether only they can read the answer. On a chat channel,
        not saying means the conversation is shared (see policy.py).
        """
        emit = self._watched(session_id, on_event, on_status)
        approver = self._watched_approver(session_id, approver)
        with self._lock(session_id):
            tools.set_turn(channel, session_id, approver, person, private)
            tools.RUNTIME.objective = user_text
            with self._steer_guard:
                self._running.add(session_id)
                self._cancelled.discard(session_id)

            def work() -> str:
                if self.router is None:
                    self._open_conversation(session_id, channel, emit)
                    brain = Brain(BrainSpec(self._fixed.name, self._fixed.name), self._fixed, self.toolbox,
                                  self.ws.system_prompt)
                    reply = self._run_on(brain, self._with_experience(user_text), session_id, channel, emit)
                else:
                    from . import brain_cli, permissions

                    self.ws.reload()
                    self._open_conversation(session_id, channel, emit)
                    request = brain_cli.best_request(user_text) if channel in permissions.LOCAL else None
                    required = None
                    message = user_text
                    if request:
                        kind, message = request
                        try:
                            if message and permissions.profile(self.ws, channel) in ("developer", "autonomous"):
                                problem = permissions.probe(self.ws)
                                if problem:
                                    raise ValueError(f"Project write check failed: {problem}")
                            spec, left = brain_cli.prefer_best(self.ws, kind)
                            required = spec.project_entry
                            notice = f"{required} selected · {left}% left in its tightest quota window."
                        except (ValueError, OSError) as exc:
                            notice, message = f"No task started. {exc}", ""
                        if not message or self._was_cancelled(session_id):
                            self.last_turns[session_id] = {"brain": required, "started": False}
                            emit(Event("text", {"text": notice, "final": True}))
                            return notice
                        self._say(notice, channel, emit)
                    reply = self._run_routed(message, session_id, channel, emit, approver, required=required)
                self._start_requested_chat(session_id, emit)
                return reply

            try:
                return self._watched_turn(session_id, channel, lambda: self._for_its_readers(channel, emit, work), text=user_text)
            finally:
                with self._steer_guard:
                    self._running.discard(session_id)
                    self._readers.pop(session_id, None)
                    self._cancelled.discard(session_id)
                    self._steering.pop(session_id, None)

    def _offer_accounts(self, turn: Turn) -> None:
        """Doesn't hold up the reply: on chat channels the question arrives beside it. The terminal asks in place."""
        spec = turn.out_account
        if spec is None or brains.chain_setting(self.ws):  # the owner's list already says which account comes next
            return
        if turn.channel == "terminal" or turn.approver is None:
            self.router.offer_accounts(spec, turn)
        else:
            threading.Thread(target=self.router.offer_accounts, args=(spec, turn), daemon=True).start()

    # ---------------------------------------------------------------- choosing and changing brains
    def _say(self, text: str, channel: str, emit: EventHandler) -> None:
        """Tell the user about a brain. A heartbeat has nobody watching, so it goes out as a notification too."""
        emit(Event("brain", {"text": text}))
        if channel == "heartbeat":
            try:
                tools.send_notification(self.ws, f"{self.ws.name}: {text}")
            except Exception:
                pass

    def _run_routed(self, raw_text: str, session_id: str, channel: str, emit: EventHandler, approver,
                    required: str | None = None) -> str:
        from . import presets

        with presets.whole_turn(self.ws):
            return self._run_turn(raw_text, session_id, channel, emit, approver, required)

    def _run_turn(self, raw_text: str, session_id: str, channel: str, emit: EventHandler, approver, required: str | None) -> str:
        turn = Turn(session_id, channel, approver, lambda text: self._say(text, channel, emit))
        turn.required = required
        text = self._with_experience(raw_text)
        scope = "turn-" + uuid4().hex
        journal = handoff.Journal(self.ws, scope)
        handoff.append(self.ws, session_id, "user", raw_text, status="pending", checkpoint=scope)
        used: list[str] = []

        def tracked(event: Event) -> None:
            if event.kind == "provider_interrupted":
                journal.begin("provider exit without outcome", observation=True)
                return
            if event.kind == "tool_call":
                used.append(event.data.get("name", "tool"))
                turn.partial = True  # once it has acted, repeating the message could repeat the action
                journal.observed(event.data)
            emit(event)

        before = getattr(tools.RUNTIME, "checkpoint", ""), getattr(tools.RUNTIME, "recovering", False)
        tools.RUNTIME.checkpoint, tools.RUNTIME.recovering = scope, False
        try:
            return self._try_brains(turn, text, raw_text, session_id, channel, emit, approver, required, used, tracked, journal)
        except BaseException:
            turn.partial = True  # how far it got is unknown: a saved request waits for review, never for a retry
            raise
        finally:
            if session_id in self.last_turns:
                self.last_turns[session_id]["partial"] = turn.partial
            tools.RUNTIME.checkpoint, tools.RUNTIME.recovering = before
            legume.release(self.ws, turn.saved, interrupted=turn.partial)  # what a brain answered is off the list by now

    def _try_brains(self, turn: Turn, text: str, raw_text: str, session_id: str, channel: str, emit: EventHandler, approver,
                    required: str | None, used: list[str], tracked: EventHandler, journal: handoff.Journal) -> str:
        confirmed = ""
        while True:
            brain = self._choose(turn)
            if brain is None:
                if channel == "terminal":
                    emit(Event("routing", {"spec": None}))
                if required:
                    self.last_turns[session_id] = {"brain": required, "failed": True}
                    reply = f"{required} could not complete the task. No other account was used."
                    if turn.failure:
                        reply += f" {turn.failure}"
                    handoff.append(self.ws, session_id, "assistant", reply, required, used, "failed")
                    emit(Event("text", {"text": reply, "final": True}))
                    return reply
                reply = self._floor(turn, session_id, emit)
                self._offer_accounts(turn)
                return reply
            spec = brain.spec
            manual_queue = text.strip() in (legume.FINISH_PROMPT, f"[dashboard] {legume.FINISH_PROMPT}")
            prompt = self._with_queue(brain, self._with_handoff(brain, text, session_id, turn, confirmed), turn, manual_queue)
            resume = turn.attempts.get(spec.session_key, 0) > 0
            try:
                reply = self._run_on(brain, prompt, session_id, channel, tracked, resume=resume)
            except policy.AccessChanged:
                raise  # no other brain may go on with it either
            except Exception as error:
                failure = classify(error)
                confirmed, unresolved = journal.evidence(self.ws.project_root.resolve())
                if unresolved:
                    turn.partial = True
                self._notify(session_id, "failure", brain=spec.label, failure=failure.kind, text=str(failure))
                if self.router.on_failure(brain, failure, turn) == "next":
                    tools.RUNTIME.recovering = True
                    reply = handoff.redacted(self.ws, str(failure), 1000)
                    if unresolved:
                        reply = f"{handoff.REVIEW_REQUIRED}\nUnresolved actions: {unresolved}"
                    handoff.append(self.ws, session_id, "assistant", reply, spec.session_key, used, "failed")
                    if unresolved:
                        self.last_turns[session_id] = {"brain": spec.session_key, "failed": True}
                        emit(Event("text", {"text": reply, "final": True}))
                        return reply
                continue
            if turn.partial and not self._was_cancelled(session_id):
                journal.observed_return()
            if self._was_cancelled(session_id):
                turn.partial = True  # you stopped it: what was saved goes back on the list
            elif brain.spec.is_real:
                legume.settle(self.ws, turn.saved)
                turn.saved = []
            reply = self._finish(brain, reply, session_id, channel, used, turn)
            self._keep_for_later(brain, raw_text, session_id, channel, used, turn, emit)
            self._offer_accounts(turn)
            self._look_back(brain, session_id, channel, emit)
            return self._after_proposal(brain, reply, session_id, channel, emit, approver, turn)

    def _keep_for_later(self, brain: Brain, raw_text: str, session_id: str, channel: str, used: list[str], turn: Turn,
                        emit: EventHandler) -> None:
        """Legume mode answered work it can't do: a real brain ran out on it, or it reached for a tool it doesn't have.
        Unless it queued the job itself, save it, so it is finished when a real brain gets its allowance back."""
        if not brain.is_legume or channel == "heartbeat" or "queue_request" in used:
            return
        if getattr(tools.RUNTIME, "limit", None):
            return  # it came from the queue, and goes back there as it was
        if turn.failure is None and not getattr(brain.toolbox, "blocked", None):
            return  # just a chat while the brains are out
        note = "(A real brain started this and ran out partway: check what is already done first.) " if turn.partial else ""
        try:
            legume.add_to_queue(self.ws, note + raw_text, session_id, channel)
        except OSError:
            return
        emit(Event("brain", {"text": "📋 Saved to finish when a real brain is back."}))

    # ---------------------------------------------------------------- learning from the conversation
    def _look_back(self, brain: Brain, session_id: str, channel: str, emit: EventHandler) -> None:
        """Every few messages, or when you say something about yourself, think back over the chat in the background.
        The reply has already been written, and nothing here can hold it up or break it."""
        try:
            spec = brain.spec
            if policy.shared_now(self.ws, channel):
                return  # what a guest says isn't who you are, and what is learned is announced here
            if (channel == "heartbeat" or not spec.is_real or spec.kind not in PROGRAMS or delegate.is_helper()
                    or self.ws.is_bootstrapping or learning.mode(self.ws) == "off"):
                return
            fresh, total = learning.pending(self.ws, session_id, int(self.sessions.meta(session_id).get("learned_upto", 0)))
            if not learning.due(self.ws, fresh):
                return
            self.sessions.update_meta(session_id, learned_upto=total)
            from . import context

            readers = channel, tools.RUNTIME.person, tools.RUNTIME.private
            who = context.here(self.ws, channel)

            def tell(event: Event) -> None:  # by then, this may no longer be a chat only you read
                if not policy.is_shared(self.ws, *readers):
                    emit(event)

            thread = threading.Thread(target=self._think_back, args=(spec, fresh, channel, tell, who, session_id), daemon=True)
            self._thinking = [t for t in self._thinking if t.is_alive()] + [thread]
            thread.start()
        except Exception:
            pass

    def _think_back(self, spec: BrainSpec, fresh: list[dict], channel: str, emit: EventHandler, who=None, session_id: str = "") -> None:
        try:
            learned = learning.reflect(self.ws, spec, fresh, self.learning_factory, who, session_id)
            text = learning.announcement(self.ws, learned)
            if text:
                emit(Event("brain", {"text": text}))
        except Exception:
            pass  # learning is a bonus: a brain that can't be reached right now just means nothing is learned this time
        # Then the project's own files (CLAUDE.md, AGENTS.md, README, docs/…), when one is new or has changed since it was
        # read: a couple of batches at a time, and never by two look-backs at once.
        if not self._reading_docs.acquire(blocking=False):
            return
        try:
            learned = learning.learn_from_docs(self.ws, spec, factory=self.learning_factory, limit=learning.LIVE_DOC_BATCHES, who=who)
            text = learning.announcement(self.ws, learned)
            if text:
                emit(Event("brain", {"text": text}))
        except Exception:
            pass
        finally:
            self._reading_docs.release()

    def wait_for_learning(self, timeout: float = 60) -> None:
        for thread in list(self._thinking):
            thread.join(timeout)

    def _choose(self, turn: Turn) -> Brain | None:
        try:
            return self.router.choose(turn)
        except Exception as error:  # nothing about choosing a brain may take the mishmish down
            turn.failure = classify(error)
            return None

    # ---------------------------------------------------------------- handing a job to another program
    def delegate_command(self, action: str, text: str, session_id: str = "terminal", channel: str = "terminal",
                         on_event: EventHandler | None = None, approver=None, *, private: bool = True, person: object = "",
                         request_id: str | int | None = None, on_status: EventHandler | None = None) -> str:
        """Explicit delegation creates a trackable task in an owner's terminal or private chat."""
        operation = action if action in (*tasks.COMMANDS, "once") else "start"
        request = WorkRequest(operation, self.ws.root, channel, session_id, private, delivery=str(request_id or ""),
                              person=str(person or ""))
        try:
            WorkService(self.ws).authorize(request)  # who may ask comes before what they asked
            return self.do_work(work_service.read_command(request, action, text), on_event, approver, on_status=on_status).text()
        except (work_service.WorkRefused, tasks.TaskError, delegate.DelegationError) as error:
            return str(error)

    def mission_command(self, action: str, text: str, session_id: str = "terminal", channel: str = "terminal",
                        on_event: EventHandler | None = None, approver=None, *, private: bool = True, person: object = "",
                        request_id: str | int | None = None, on_status: EventHandler | None = None) -> str:
        """`/mission ...` from any interface. Starting or resuming returns when nothing more can be done without the owner."""
        request = WorkRequest("status", self.ws.root, channel, session_id, private, person=str(person or ""),
                              delivery=str(request_id or ""))
        if action not in mission_view.RUNS:
            return mission_view.command(self.ws, request, action, text)
        try:
            mission = mission_view.target(self.ws, request, action, text)
            with self._lock(session_id):
                return self._run_mission(request, mission, on_event, on_status)
        except (work_service.WorkRefused, tasks.TaskError, delegate.DelegationError) as error:
            return str(error)

    def watch_command(self, action: str, text: str = "", session_id: str = "terminal", channel: str = "terminal", *, private: bool = True,
                      person: object = "", request_id: str | int | None = None) -> str:
        """`/watch ...` from any interface."""
        from . import watch_view

        return watch_view.command(self.ws, WorkRequest("status", self.ws.root, channel, session_id, private, person=str(person or ""),
                                                       delivery=str(request_id or "")), action, text, self)

    def _run_mission(self, request: WorkRequest, mission: str, on_event: EventHandler | None, on_status: EventHandler | None) -> str:
        tools.set_turn(request.origin, request.actor, None, request.person, request.private)
        tools.RUNTIME.access = policy.access(self.ws, request.origin)
        emit = self._watched(request.actor, on_event, on_status)

        def work() -> str:
            with self._steer_guard:
                self._running.add(request.actor)
                self._missions[request.actor] = mission
                self._cancelled.discard(request.actor)
            try:
                MissionRunner(self.ws, helper_factory=self.helper_factory,
                              read_usage=self.router.read_usage if self.router else None,
                              stop_check=lambda: self._was_cancelled(request.actor)).run(
                                  request, mission, lambda kind, data: emit(Event(kind, data)))
                return mission_view.text(mission_view.overview(self.ws, request, mission))
            finally:
                with self._steer_guard:
                    self._running.discard(request.actor)
                    self._missions.pop(request.actor, None)
                    self._cancelled.discard(request.actor)
                    self._steering.pop(request.actor, None)
        return self._watched_turn(request.actor, request.origin, lambda: self._for_its_readers(request.origin, emit, work),
                                  doing=f"carrying out mission {mission}")

    def do_work(self, request: WorkRequest, on_event: EventHandler | None = None, approver=None, *,
                on_status: EventHandler | None = None) -> work_service.WorkResult:
        """One work request from any interface, run to its end. What can't be done is raised."""
        return WorkService(self.ws).handle(
            request, lock=self._lock(request.actor),
            tracked=lambda accepted: self._run_accepted(accepted, on_event, on_status),
            once=lambda job: self.delegate(job.program, job.goal, job.actor, job.origin, on_event, approver, on_status=on_status,
                                           person=job.person, private=job.private),
            checking=self._check_again)

    def _check_again(self, request: WorkRequest) -> work_service.WorkResult:
        """A check can take a while, so it shows as running and Stop reaches it, like the work it checks."""
        tools.set_turn(request.origin, request.actor, None, request.person, request.private)
        tools.RUNTIME.access = policy.access(self.ws, request.origin)
        with self._steer_guard:
            self._running.add(request.actor)
            self._delegate_tasks[request.actor] = request.task_id
            self._delegate_attempts[request.actor] = request.attempt
            self._cancelled.discard(request.actor)
        try:
            found: list[work_service.WorkResult] = []

            def decide() -> str:
                found.append(WorkService(self.ws).decide(request, stop_check=lambda: self._was_cancelled(request.actor)))
                return ""

            changed = self._for_its_readers(request.origin, lambda event: None, decide)
            return work_service.WorkResult(reply=changed) if changed else found[0]
        finally:
            with self._steer_guard:
                self._running.discard(request.actor)
                self._delegate_tasks.pop(request.actor, None)
                self._delegate_attempts.pop(request.actor, None)
                self._cancelled.discard(request.actor)

    def run_accepted(self, accepted: work_service.Accepted, on_event: EventHandler | None = None,
                     on_status: EventHandler | None = None) -> str:
        """Run work that was accepted a moment ago, e.g. by a web request that has already been answered."""
        with self._lock(accepted.request.actor):
            try:
                self.ws.reload()
                WorkService(self.ws).authorize(accepted.request)  # what was allowed then may not be now
                return self._run_accepted(accepted, on_event, on_status)
            except (tasks.TaskError, work_service.WorkRefused) as error:  # e.g. the terminal resumed it first
                return str(error)

    def _run_accepted(self, accepted: work_service.Accepted, on_event: EventHandler | None,
                      on_status: EventHandler | None) -> str:
        request = accepted.request
        tools.set_turn(request.origin, request.actor, None, request.person, request.private)
        tools.RUNTIME.access = policy.access(self.ws, request.origin)
        emit = self._watched(request.actor, on_event, on_status)

        def claimed(number):
            with self._steer_guard:
                self._delegate_attempts[request.actor] = number

        def work():
            with self._steer_guard:
                self._running.add(request.actor)
                self._delegate_tasks[request.actor] = accepted.task_id
                self._cancelled.discard(request.actor)
            try:
                return WorkService(self.ws).dispatch(
                    accepted, helper_factory=self.helper_factory, read_usage=self.router.read_usage if self.router else None,
                    emit=lambda kind, data: emit(Event(kind, data)), cancelled=lambda: self._was_cancelled(request.actor),
                    claimed=claimed)
            finally:
                with self._steer_guard:
                    self._running.discard(request.actor)
                    self._delegate_tasks.pop(request.actor, None)
                    self._delegate_attempts.pop(request.actor, None)
                    self._cancelled.discard(request.actor)
                    self._steering.pop(request.actor, None)
        return self._watched_turn(request.actor, request.origin,
                                  lambda: self._for_its_readers(request.origin, self._watched(request.actor, on_event), work),
                                  doing=f"delegating task {accepted.task_id}")

    def delegate(self, program: str, task: str, session_id: str = "terminal", channel: str = "terminal",
                 on_event: EventHandler | None = None, approver=None, *, on_status: EventHandler | None = None,
                 person: object = "", private: bool = False) -> str:
        """`/delegate`: the owner asked, so there's no second question. The result goes to the main brain as its next turn."""
        emit = self._watched(session_id, on_event, on_status)
        approver = self._watched_approver(session_id, approver)
        from .permissions import profile

        if profile(self.ws, channel) == "assistant":
            return "Delegation is disabled in the assistant profile."
        if channel == "heartbeat":
            return "A check-in can't delegate: nobody is here to ask."
        if delegate.is_helper():
            return "A helper can't delegate."
        with self._lock(session_id):
            tools.set_turn(channel, session_id, approver, person, private)
            tools.RUNTIME.objective = task
            with self._steer_guard:
                self._cancelled.discard(session_id)

            def work() -> str:
                self._open_conversation(session_id, channel, emit)
                try:
                    return self._run_helper_then_report(program, task, session_id, channel, emit, approver)
                except delegate.DelegationError as error:
                    return str(error)

            try:
                # In a chat, this word is whatever came after /delegate, so only a real program's name is repeated.
                who = program if program in PROGRAMS else "a helper"
                return self._watched_turn(session_id, channel, lambda: self._for_its_readers(channel, emit, work),
                                          doing=f"handing a job to {who}")
            finally:
                with self._steer_guard:
                    self._running.discard(session_id)
                    self._readers.pop(session_id, None)
                    self._cancelled.discard(session_id)
                    self._steering.pop(session_id, None)

    def _after_proposal(self, brain: Brain, reply: str, session_id: str, channel: str, emit: EventHandler, approver,
                        turn: Turn) -> str:
        """A brain may propose handing a job over. Everything is decided here, in the main process, for one route that
        works from every channel, outlasts tool timeouts and runs outside the calling brain's sandbox."""
        proposal = delegate.take_proposal(self.ws, session_id)
        from .permissions import profile

        if not proposal or not brain.spec.is_real or profile(self.ws, channel) == "assistant":
            return reply
        program, task = str(proposal["program"]), str(proposal["task"])
        if approver is None or channel == "heartbeat":
            turn.emit("🤝 A delegation was proposed, but nobody can approve it here, so it didn't run.")
            return reply
        try:
            target = delegate.helper_spec(self.ws, program)
        except delegate.DelegationError as error:
            turn.emit(f"🤝 {error}")
            return reply
        declined = list(self.sessions.meta(session_id).get("declined_delegations") or [])
        stamp = f"{program}:{delegate.task_kind(task)}"
        consented = any(s.kind == program for s in brains_resolve(self.ws))
        if stamp in declined or program == brain.spec.kind or not consented:
            return reply
        current_pct = delegate._percent(self.ws, brain.spec, self.router.read_usage)
        target_pct = delegate._percent(self.ws, target, self.router.read_usage)
        if not delegate.worth_asking(current_pct, target_pct):
            return reply
        detail = delegate.proposal_detail(self.ws, proposal, brain.spec, target, current_pct, target_pct)
        request = one_shot_request(f"handing this job to {target.label}", detail, "the task and remaining usage suggest it")
        try:
            answer = approver(request)
        except Exception:
            answer = "failed"
        if answer not in (ALLOW, ALWAYS):
            self.sessions.update_meta(session_id, declined_delegations=[*declined, stamp])
            return reply
        emit(Event("text", {"text": reply, "final": False}))  # the brain's own message shouldn't be lost behind the helper's
        try:
            return self._run_helper_then_report(program, task, session_id, channel, emit, approver)
        except delegate.DelegationError as error:
            turn.emit(f"🤝 {error}")
            return reply

    def _run_helper_then_report(self, program: str, task: str, session_id: str, channel: str, emit: EventHandler,
                                approver) -> str:
        self._check_access(channel)
        spec = delegate.helper_spec(self.ws, program)
        with self._steer_guard:  # stays "running", so `stop` reaches the helper and notes wait for the main brain
            self._running.add(session_id)
        say = lambda text: self._say(text, channel, emit)
        say(f"🤝 {spec.label} is on it. Say /stop to end it. Anything you send meanwhile goes to me when it's done.")
        self._notify_model(session_id, spec)
        outcome = "interrupted"
        worker = brains.key_label(spec.session_key)
        if channel == "terminal":
            emit(Event("delegation", {"worker": worker, "state": "running"}))
        try:
            result = delegate.run_helper(self.ws, program, task, channel, lambda kind, data: emit(Event(kind, data)),
                                         lambda: self._was_cancelled(session_id), self.router.read_usage if self.router else None,
                                         self.helper_factory)
            if result.stopped:
                outcome = "stopped"
            elif result.ok:
                outcome = "completed"
            elif result.failure_kind == "limit":
                outcome = "waiting for quota"
        finally:
            if channel == "terminal":
                emit(Event("delegation", {"worker": worker, "state": outcome}))
        handoff.append(self.ws, session_id, "helper", task, f"helper:{program}", result.used_tools,
                        "ok" if result.ok else "failed")
        if result.stopped:
            say(f"✋ Stopped {spec.label}.")
            return f"✋ I stopped {spec.label}. It may have partly finished, so check before repeating anything."
        minutes = max(round(result.seconds / 60), 1)
        say(f"🤝 {spec.label} {'finished' if result.ok else 'failed'} after about {minutes} min." + self._usage_change(result))
        self._learn_from(result, say, approver)
        note = delegate.result_note(result)
        with self._steer_guard:
            self._cancelled.discard(session_id)
        if self.router is None:
            brain = Brain(BrainSpec(self._fixed.name, self._fixed.name), self._fixed, self.toolbox, self.ws.system_prompt)
            return self._run_on(brain, note, session_id, channel, emit)
        reply = self._run_routed(note, session_id, channel, emit, approver)
        if (self.last_turns.get(session_id) or {}).get("floor") and result.reply:
            return f"{delegate._strip_section(result.reply)}\n\n{reply}"  # with no brain to report to, you still get its report
        return reply

    @staticmethod
    def _usage_change(result) -> str:
        if result.before is None or result.after is None:
            return ""
        return f" Its remaining quota went from {usage.percent_left(result.before)}% to {usage.percent_left(result.after)}%."

    def _learn_from(self, result, say: Callable[[str], None], approver) -> None:
        """Delegated work keeps growing the mishmish. Nothing here can stop the report from reaching you."""
        try:
            saved = delegate.learn(self.ws, result)
            if saved:
                say(f"🌱 Learned {len(saved)} lesson{'s' if len(saved) != 1 else ''} from the helper. They stay private until "
                    "you review them: `mishmish experience review`.")
            if policy.shared_now(self.ws, getattr(tools.RUNTIME, "channel", None)):
                return  # the question shows your lessons, and a skill is followed everywhere
            suggestion = delegate.suggest_skill(self.ws)
            if not suggestion:
                return
            from . import skill_growth

            question = f"{skill_growth.describe(suggestion)}\n\nSave it as a skill?"
            if approver is None or len(question) > MAX_QUESTION_CHARS or not is_plain(question, max_lines=60):
                # Too long to show in full here means it isn't offered here: a skill is followed as instructions.
                say(f"💡 “{suggestion['title']}” worked {len(suggestion['examples'])} times and could become a skill. Read it first: "
                    "the Skills page, or `mishmish skills grow`.")
                return
            request = one_shot_request(f"saving a skill called {suggestion['name']}", question, "the lesson it is made of proved itself")
            answer = approver(request)
            if answer in (ALLOW, ALWAYS):
                name = skill_growth.accept(self.ws, suggestion["lesson"], suggestion["code"])
                off = skill_growth.still_off(self.ws, [name])
                say(f"🌿 Saved the skill {name}. " + (off[0] if off else "Only you use it so far."))
            elif answer == DENY:  # no answer in time isn't a no
                skill_growth.decline(self.ws, suggestion["lesson"])
        except Exception:
            pass

    def _with_handoff(self, brain: Brain, text: str, session_id: str, turn: Turn, confirmed: str = "") -> str:
        key = brain.spec.session_key
        meta = self.sessions.meta(session_id)
        seen = int((meta.get("seen") or {}).get(key, 0))
        state = self.sessions.load_state(session_id, key)
        if state.get("thread_id") and state.get("permission_profile", "legacy") != policy.grants(self.ws, turn.channel):
            seen = 0
            key = ""  # the new provider thread also needs this account's own earlier messages
        if self._drop_private_history(brain, session_id, key, meta):
            seen, key = 0, ""
        words = meta.get("last_words") if isinstance(meta.get("last_words"), dict) else {}
        from . import context

        note = handoff.build_note(handoff.for_a_brain(self.ws, handoff.entries(self.ws, session_id)), seen, key, brain.spec.is_local,
                                  words.get("text") if words.get("brain") != key else None, turn.partial,
                                  context.said_already(self.ws, context.here(self.ws, turn.channel)), confirmed=confirmed,
                                  redact=lambda value: handoff.redacted(self.ws, value, handoff.LOG_CHARS))
        if brain.is_legume and turn.channel == "heartbeat":
            text += legume.HEARTBEAT_NOTE
        return f"{note}\n\n{text}" if note else text

    def _drop_private_history(self, brain: Brain, session_id: str, key: str, meta: dict) -> bool:
        """A brain on this computer keeps its own copy of the chat. If it has moved elsewhere since, what it heard in Private can't go along."""
        from . import presets

        heard = set(meta.get("heard_private") or ())
        if presets.private(self.ws):
            if key not in heard:
                self.sessions.update_meta(session_id, heard_private=sorted({*heard, key}))
            return False
        if key not in heard or not presets.outside(self.ws, self.router._resolved(brain.spec), ask=True):
            return False
        self.sessions.save_state(session_id, key, {})
        self.sessions.save(session_id, key, [])
        self.sessions.update_meta(session_id, heard_private=sorted(heard - {key}))
        return True

    def _with_queue(self, brain: Brain, text: str, turn: Turn, manual=False) -> str:
        """Requests saved while no real brain could do them. They may be stale, so nothing runs without asking."""
        if not brain.spec.is_real:
            return text
        if turn.saved:  # you said yes, and the brain before this one couldn't
            return self._with_saved(turn.saved, text)
        if getattr(tools.RUNTIME, "limit", None):
            return text  # this turn is the queue being finished
        if turn.saved:  # approved already, and now another brain takes the turn over
            return self._with_saved(turn.saved, text)
        if not manual and legume.resume_mode(self.ws) == "off":
            return text
        items = legume.queued_for_turn(self.ws)  # a group never hears what was asked elsewhere, and can't ask with your rights
        if not items:
            return text
        state = self.ws.read_brain_state()
        if state.get("queue_asked") == len(items):
            return text
        self.ws.update_brain_state({"queue_asked": len(items)})
        later, items = len(items) - 1, items[:1]  # one reply can only vouch for one request
        why = [legume.held(self.ws, item) for item in items]
        listing = "\n".join(f"{i}. {item['request']}" + (f"\n   (your yes is needed: {reason})" if reason else "")
                            for i, (item, reason) in enumerate(zip(items, why), 1))
        if turn.approver is None or len(listing) > MAX_QUESTION_CHARS or not is_plain(listing):  # you must see all you approve
            turn.emit(f"📋 {len(items)} queued request(s) are waiting. See them with `mishmish brain queue`.")
            return text
        request = one_shot_request("running requests queued earlier", listing, "they may be out of date by now, and a yes lets them use "
                                   "what this chat may do now")
        expires = time.time() + float(self.ws.config["safety"].get("timeout_seconds") or 600)
        facts = {"requests": items}
        request.grant = policy.grant(self.ws, "run_saved_requests", facts, expires)
        here = tools.RUNTIME
        identity = (here.channel, here.person, here.private)
        allowed = policy.rights(Workspace(self.ws.root), *identity)
        try:
            answer = turn.approver(request)
        except Exception:
            return text
        if answer not in (ALLOW, ALWAYS):
            return text
        def still_allowed():
            fresh = Workspace(self.ws.root)
            return (time.time() < expires and request.grant == policy.grant(self.ws, "run_saved_requests", facts, expires)
                    and policy.rights(fresh, *identity) <= allowed and not policy.stopped(fresh, turn.channel))

        turn.saved = legume.claim(self.ws, items, authorize=still_allowed,
                                  consent=(request.id, request.grant, json.dumps(sorted(allowed))))
        self.ws.update_brain_state({"queue_asked": 0})
        if not turn.saved:
            return text
        tools.RUNTIME.task, tools.RUNTIME.attempt = turn.saved[0]["queue_id"], str(turn.saved[0]["attempt"])
        if later:
            turn.emit(f"📋 {later} more saved request(s) wait. I'll ask about the next one with your next message.")
        return self._with_saved(turn.saved, text)

    @staticmethod
    def _with_saved(items: list[dict], text: str) -> str:
        listing = "\n".join(f"{i}. {item['request']}" + (" (started before, and stopped partway: check what is already done first)"
                                                         if item.get("interrupted") else "") for i, item in enumerate(items, 1))
        return f"[Your human approved these requests, queued earlier. Handle them too:]\n{listing}\n\n{text}"

    def _floor(self, turn: Turn, session_id: str, emit: EventHandler) -> str:
        failure = str(turn.failure) if turn.failure is not None else None
        reply = legume.floor_message(self.ws, failure)
        handoff.append(self.ws, session_id, "assistant", reply, "floor")
        self.last_turns[session_id] = {"brain": "floor", "floor": True, "legume": False, "blocked": []}
        emit(Event("text", {"text": reply, "final": True}))
        return reply

    def _finish(self, brain: Brain, reply: str, session_id: str, channel: str, used: list[str], turn: Turn) -> str:
        spec = brain.spec
        handoff.append(self.ws, session_id, "assistant", reply, spec.session_key, used)
        log_size = len(handoff.entries(self.ws, session_id))
        seen = dict(self.sessions.meta(session_id).get("seen") or {})
        seen[spec.session_key] = log_size
        self.sessions.update_meta(session_id, seen=seen)
        blocked = list(getattr(brain.toolbox, "blocked", []))
        self.last_turns[session_id] = {"brain": spec.session_key, "floor": False, "legume": brain.is_legume, "blocked": blocked,
                                       "stopped": self._was_cancelled(session_id)}
        if channel != "heartbeat":
            self._leave_last_words(brain, session_id, channel)
            if brain.is_legume and reply:
                return legume.LABEL + reply
        return reply

    def _leave_last_words(self, brain: Brain, session_id: str, channel: str) -> None:
        """While it can still think, the brain writes a short note for whoever comes next. A missing note blocks nothing."""
        try:
            if self._was_cancelled(session_id) or not self.router.wants_last_words(brain.spec, session_id):
                return
            self._notify(session_id, "brain", text="📝 Leaving a note for whichever brain comes next.")
            note = self._run_on(brain, handoff.LAST_WORDS_PROMPT, session_id, channel, lambda e: None)
            if note:
                self.sessions.update_meta(session_id, last_words={"brain": brain.spec.session_key, "text": note})
        except Exception:
            pass

    # ---------------------------------------------------------------- running one brain
    def _inject_steering(self, provider, notes: list[str], messages: list[dict], emit: EventHandler) -> None:
        for note in notes:
            provider.add_user_message(messages, STEER_NOTE + note)
            emit(Event("steer", {"text": note}))

    def _run_on(self, brain: Brain, user_text: str, session_id: str, channel: str, emit: EventHandler,
                resume: bool = False) -> str:
        provider, key = brain.provider, brain.spec.session_key
        if channel == "terminal":
            emit(Event("routing", {"spec": brain.spec}))
        self._notify_model(session_id, brain.spec, provider)
        if hasattr(provider, "run_turn"):
            # Codex runs its own loop, so it can't be nudged mid-run: what you add is sent as the very next turn.
            reply = self._run_backend_turn(brain, user_text, session_id, channel, emit)
            while not self._was_cancelled(session_id):
                notes = self._take_steering(session_id, finishing=True)
                if not notes:
                    break
                for note in notes:
                    emit(Event("steer", {"text": note}))
                reply = self._run_backend_turn(brain, STEER_NOTE + "\n".join(notes), session_id, channel, emit) or reply
            return reply
        messages = self.sessions.load(session_id, key)
        provider.repair(messages)
        if not (resume and messages and messages[-1].get("role") == "user"):  # a retry already has this message
            provider.add_user_message(messages, user_text)
        self.sessions.save(session_id, key, messages)

        replies: list[str] = []
        max_steps = int(self.ws.config.get("max_steps", 60))
        for _ in range(max_steps):
            if self._was_cancelled(session_id):
                replies.append(STOPPED)
                emit(Event("text", {"text": STOPPED, "final": True}))
                break
            # Anything you typed while it was working is read now, before the next model call.
            self._inject_steering(provider, self._take_steering(session_id), messages, emit)
            self._check_access(channel)
            # The prompt is rebuilt every step so edits to memory files take effect immediately.
            prompt = brain.prompt(channel)
            self._check_access(channel)  # it can change while the prompt is put together, too
            step = provider.step(prompt, messages, brain.toolbox.specs)
            self.sessions.save(session_id, key, messages)
            if step.text:
                replies.append(step.text)
                emit(Event("text", {"text": step.text, "final": step.done}))
            if step.done:
                late = self._take_steering(session_id, finishing=True)  # a message that came in while it was answering
                if not late:
                    break
                self._inject_steering(provider, late, messages, emit)
                self.sessions.save(session_id, key, messages)
                continue  # it keeps going to answer the new message
            if not step.tool_calls:
                continue
            results = []
            for call in step.tool_calls:
                emit(Event("tool_call", {"name": call.name, "args": call.args, "managed": True}))
                result = brain.toolbox.run(call.name, call.args)
                emit(Event("tool_result", {"name": call.name, "content": result.content, "is_error": result.is_error}))
                results.append((call, result))
            provider.add_tool_results(messages, results)
            self.sessions.save(session_id, key, messages)
        else:
            provider.repair(messages)
            self.sessions.save(session_id, key, messages)
            replies.append(f"[Stopped after {max_steps} steps. Say 'continue' to let me keep going.]")
            emit(Event("text", {"text": replies[-1], "final": True}))

        return replies[-1] if replies else ""
