"""`mishmish dashboard`: a small web page to see and tend your mishmish, with no terminal needed.

Standard library only (http.server). It listens on 127.0.0.1 by default and every request needs the secret
token from the link printed in the terminal, so other people (and other web pages open in your browser) can't
use it. Requests with an unexpected Host header are refused, which blocks DNS-rebinding tricks.

The page can do whatever the CLI can, and shows what is really on disk. `dashboard_data` reads the files and
conversations, `dashboard_actions` does the rest, and CLI_COVERAGE below says where each command lives here:
`tests/test_dashboard_parity.py` fails when a new command has no place on the page.
"""

from __future__ import annotations

import http.client
import json
import re
import secrets
import threading
import time
import uuid
import webbrowser
from contextlib import contextmanager, nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

from . import dashboard_actions as actions
from . import dashboard_data as data
from . import chats, garden, garden_view, launcher, projects, quota_refresh, registry, sharing
from .dashboard_data import Conflict, render_session  # noqa: F401  (part of this module's public face)
from .narrate import describe, exact_command
from .work_service import STARTS, WorkRefused, WorkRequest, WorkService, WrongProject, valid_delivery
from .workspace import Workspace

SESSION_ID = "dashboard"
CHANNEL = "dashboard"
MAX_BODY = 2_000_000
MAX_IMPORT_BODY = 60_000_000  # a whole export of lessons and skills, as base64
KEPT_JOBS = 20
PORTS_TO_TRY = 10  # how far to look for a free port, or for a dashboard already running, when opened by double-click
ALWAYS_OPEN = {"/api/quit", "/api/garden", "/api/garden/hide"}  # these also work before a project is open
# and these when the project a page shows is no longer open: they are about none in particular, or name the one they mean
ABOUT_NONE = ALWAYS_OPEN | {f"/api/home{what}" for what in ("", "/inspect", "/pick-folder", "/create", "/open", "/switch")}

# Every command and option of the CLI, and where it is on the page. A new one fails the parity test until it gets a line here.
# "route" entries are checked against the server. "outside" entries say why a command has no button.
CLI_COVERAGE: dict[str, dict[str, str]] = {
    "init": {"route": "/api/home/create", "--dir": "/api/home/create", "--provider": "/api/home/create", "--model": "/api/home/create",
             "--no-auth": "signing in is a separate step on the Brains page", "--travel": "/api/home/create", "--local": "/api/home/create"},
    "launcher": {"route": "/api/launcher", "--dir": "the page always uses your Desktop"},
    "git": {"route": "/api/git/action", "--travel": "mode", "--local": "mode", "--yes": "the Apply button"},
    "auth": {"route": "/api/brains/main", "--provider": "provider"},
    "chat": {"route": "/api/chat", "--no-channels": "channels start only when you press Start"},
    "setup": {"route": "/api/channels/setup"},
    "serve": {"route": "/api/channels/start"},
    "telegram": {"route": "/api/channels/start"},
    "discord": {"route": "/api/channels/start"},
    "ask": {"route": "/api/chat", "--session": "the chat has one conversation; others can be read in Conversations"},
    "status": {"route": "/api/overview"},
    "config": {"route": "/api/config"},
    "help": {"route": "/api/help"},
    "brain": {"route": "/api/brains", "show": "/api/brains", "mode": "/api/brains/mode", "use": "/api/brains/use",
              "add": "/api/brains/add", "remove": "/api/brains/remove", "block": "/api/brains/block",
              "unblock": "/api/brains/unblock", "enable": "/api/brains/enable", "disable": "/api/brains/disable",
              "order": "/api/brains/order", "chain": "/api/brains/chain", "level": "/api/brains/level", "login": "/api/brains/login",
              "doctor": "/api/brains/doctor", "drill": "/api/brains/drill", "queue": "/api/brains/queue-clear",
              "legume": "/api/brains/legume", "resume": "/api/brains/resume", "everywhere": "/api/brains/everywhere", "rename": "/api/brains/account-rename", "usage": "/api/brains", "refresh": "/api/brains/refresh-usage",
              "accounts": "/api/brains", "list": "/api/brains", "model": "/api/brains/model", "checkins": "/api/brains/checkins",
              "--cap": "/api/brains/add", "--model": "/api/brains/add", "--account": "/api/brains/account-use", "--email": "/api/brains/login",
              "--project": "/api/brains/account-use", "--everyday": "/api/brains/model", "--strong": "/api/brains/model",
              "--chat": "/api/brains/model", "--prove": "/api/brains/doctor", "--clear": "/api/brains/queue-clear", "adopt": "/api/brains/queue-adopt",
              "preset": "/api/brains/preset", "why": "/api/brains", "results": "/api/brains/results", "price": "/api/brains/price"},
    "delegate": {"route": "/api/delegate", "list": "/api/work", "status": "/api/work/task", "resume": "/api/work/resume", "review": "/api/work/review",
                 "accept": "/api/work/accept", "check": "/api/work/check"},
    "mission": {"route": "/api/missions", "list": "/api/missions", "status": "/api/missions/one", "plan": "/api/missions/one",
                "new": "/api/missions/save", "edit": "/api/missions/save", "approve": "/api/missions/approve",
                "start": "/api/missions/run", "resume": "/api/missions/run", "pause": "/api/missions/control",
                "stop": "/api/missions/control", "decide": "/api/missions/decide", "extend": "/api/missions/extend"},
    "watch": {"route": "/api/watches", "list": "/api/watches", "status": "/api/watches/one", "new": "/api/watches/save",
              "approve": "/api/watches/change", "resume": "/api/watches/change", "pause": "/api/watches/change",
              "off": "/api/watches/change", "run": "/api/watches/run"},
    "work": {"route": "/api/work", "list": "/api/work", "status": "/api/work/task"},
    "heartbeat": {"route": "/api/settings", "--on": "/api/settings", "--off": "/api/settings", "--every": "/api/settings",
                  "--hours": "/api/settings", "--timezone": "/api/settings", "--now": "/api/heartbeat/now"},
    "privacy": {"route": "/api/privacy", "report": "/api/privacy", "copy": "/api/privacy/action", "use": "/api/privacy/action",
                "restore": "/api/privacy/action", "--set-aside": "/api/privacy/action"},
    "owner": {"route": "/api/owner", "list": "/api/channels", "link": "/api/owner", "unlink": "/api/owner"},
    "permissions": {"route": "/api/settings"},
    "doctor": {"route": "/api/chat"},
    "safety": {"route": "/api/safety", "--channel": "/api/settings", "--timeout": "/api/settings", "--codex-root": "/api/settings", "--codex-full-access": "/api/settings", "--reach": "/api/settings"},
    "rules": {"route": "/api/safety", "--remove": "/api/rules/remove", "--clear": "/api/rules/remove"},
    "skills": {"route": "/api/skills", "list": "/api/skills", "show": "/api/skill", "new": "/api/skills",
               "install": "/api/skills/install", "share": "/api/skills/share", "remove": "/api/skills/remove",
               "--description": "/api/skills", "--force": "/api/skills/install", "grow": "/api/skills/growth", "decline": "/api/skills/decline",
               "versions": "/api/skills/versions", "restore": "/api/skills/restore", "off": "/api/skills/turn", "on": "/api/skills/turn"},
    "knowledge": {"route": "/api/knowledge", "list": "/api/knowledge", "review": "/api/knowledge", "show": "/api/knowledge/item",
                  "correct": "/api/knowledge/action", "forget": "/api/knowledge/action", "trust": "/api/knowledge/action",
                  "promote": "/api/knowledge/preview", "take-back": "/api/knowledge/action", "undo": "/api/knowledge/action",
                  "context": "/api/knowledge/context", "discover": "/api/discovery"},
    "experience": {"route": "/api/lessons", "list": "/api/lessons", "search": "/api/lessons", "share": "/api/lessons/share",
                   "export": "/api/lessons/export", "import": "/api/lessons/import", "forget": "/api/lessons/forget",
                   "review": "/api/lessons/review", "learn": "/api/lessons/learn", "about": "/api/preferences",
                   "unlearn": "/api/preferences/forget", "evidence": "/api/lessons/evidence", "worked": "/api/lessons/judge",
                   "failed": "/api/lessons/judge"},
    "garden": {"route": "/api/garden", "list": "/api/garden", "moved": "/api/garden/settle", "separate": "/api/garden/settle",
               "hide": "/api/garden/hide", "show": "/api/home/open"},
    "share": {"route": "/api/sharing", "list": "/api/sharing", "send": "/api/sharing/send", "assign": "/api/sharing/assign",
              "result": "/api/sharing/result", "open": "/api/sharing/link", "close": "/api/sharing/link", "--to": "/api/sharing/preview",
              "--code": "/api/sharing/send", "--title": "/api/sharing/preview", "--text": "/api/sharing/preview", "--conflict": "/api/sharing/preview",
              "--program": "/api/sharing/assign", "--read-only": "/api/sharing/assign", "--check": "/api/sharing/assign"},
    "dashboard": {"outside": "starts this page"},
    "whatsnew": {"route": "/api/whatsnew", "--all": "/api/whatsnew"},
    "update": {"route": "/api/update", "--check": "/api/update", "--force": "/api/update/run", "--main": "/api/update/run", "--stable": "/api/update/run"},
    "mcp": {"outside": "internal: the server Codex talks to, not something people run"},
    "reset": {"route": "/api/reset", "--rebirth": "/api/reset"},
    "alias": {"route": "/api/aliases", "list": "/api/aliases", "add": "/api/aliases/add", "remove": "/api/aliases/remove",
              "--project": "/api/aliases/add", "--all": "/api/aliases/remove"},
    "voice": {"route": "/api/voice", "status": "/api/voice", "setup": "/api/voice/setup", "model": "/api/voice",
              "language": "/api/voice", "device": "/api/voice", "engine": "/api/voice", "on": "/api/voice", "off": "/api/voice",
              "remove": "/api/voice",
              "transcribe": "voice messages on Telegram and Discord are transcribed by themselves; the brain has a tool for files",
              "listen": "the page doesn't use the microphone: /voice in the terminal chat does"},
}
# The chat's slash commands, for the same reason.
CHAT_COVERAGE = {"/permissions": "/api/settings", "/doctor": "/api/chat", "/help": "/api/help", "/new": "/api/chat/new", "/history": "/api/history", "/resume": "/api/history/resume", "/status": "/api/overview", "/heartbeat": "/api/heartbeat/now",
                 "/whatsnew": "/api/whatsnew", "/delegate": "/api/delegate", "/mission": "/api/missions", "/watch": "/api/watches", "/brain": "/api/brains", "/stop": "/api/chat/stop",
                 "/legume": "/api/brains/legume", "/alias": "/api/aliases", "/voice": "/api/voice",
                 "/knowledge": "/api/knowledge",
                 "/learn": "terminal only: review suggestions before saving (/learn history)",
                 "/cancel": "/api/chat/stop", "/statusline": "/api/statusline", "/commands": "/api/config", "/learning": "/api/config", "/exit": "closing the page", "/quit": "closing the page"}


# ----------------------------------------------------------------------------- approvals
class Approvals:
    """Ask-before-acting requests waiting for a click in the dashboard."""

    def __init__(self, ws: Workspace):
        self.ws = ws
        self._pending: dict[str, dict] = {}
        self._lock = threading.Lock()

    def approver(self, request) -> str:
        from . import safety

        waiter = {"request": request, "event": threading.Event(), "answer": None, "since": time.time()}
        with self._lock:
            self._pending[request.id] = waiter
        timeout = int(self.ws.config["safety"].get("timeout_seconds") or 600)
        try:
            waiter["event"].wait(timeout)
            with self._lock:  # either your answer came first or the end of the wait did, and `answer` says the same
                self._pending.pop(request.id, None)
                return waiter["answer"] or ("no answer in time" if not waiter["event"].is_set() else safety.DENY)
        finally:
            with self._lock:
                self._pending.pop(request.id, None)

    def pending(self) -> list[dict]:
        with self._lock:
            items = list(self._pending.values())
        return [{"id": w["request"].id, "headline": w["request"].headline(self.ws.name), "detail": w["request"].detail,
                 "always": w["request"].always_label if w["request"].offer_always and not w["request"].choices else None,
                 "choices": [{"value": value, "label": label} for value, label in w["request"].choices]} for w in items]

    def answer(self, request_id: str, answer: str) -> bool:
        from . import safety

        with self._lock:
            waiter = self._pending.get(request_id)
            if not waiter:
                return False
            request = waiter["request"]
            if request.choices:
                allowed = {value for value, _ in request.choices} | {safety.DENY}
            else:
                allowed = {safety.ALLOW, safety.DENY} | ({safety.ALWAYS} if request.offer_always else set())
            if answer not in allowed:
                return False
            del self._pending[request_id]  # the first answer decides: a second click finds no question
            waiter["answer"] = answer
            waiter["event"].set()
            return True


def _sent(body: dict) -> dict:
    """What a page says about one thing to send. Words that weren't changed aren't sent back."""
    own = {name: str(body[name]) for name in ("title", "text") if body.get(name) is not None}
    return {"to": str(body.get("to") or ""), "item_id": str(body.get("item") or ""), "conflict": str(body.get("conflict") or ""), **own}


# ----------------------------------------------------------------------------- one open project
class Room:
    """What belongs to one open project: its brain, jobs, questions and checks. They go on while you look at another one."""

    def __init__(self, ws: Workspace | None, agent=None):
        self.ws, self.agent, self.agent_error = ws, agent, None
        self.name = registry.name(ws) if ws is not None else ""
        self.approvals = Approvals(ws)
        self.jobs: dict[str, dict] = {}
        self.current_job: str | None = None
        self.tasks: dict[str, dict] = {}
        self.heartbeat = None

    def running_job(self) -> dict | None:
        job = self.jobs.get(self.current_job or "")
        return job if job and not job["done"] else None

    def busy(self) -> bool:
        return bool(self.running_job() or self.agent is not None and getattr(self.agent, "is_running", lambda _: False)(SESSION_ID))


def _of_the_room(name: str) -> property:
    return property(lambda self: getattr(self._room, name), lambda self, value: setattr(self._room, name, value))


# ----------------------------------------------------------------------------- the app
class DashboardApp:
    """Everything here is about one room: the one a request names, or else the one opened last. A thread that a request starts
    stays in its room (`_begin`), so what comes late never shows up in another project."""

    ws, _agent, _agent_error = _of_the_room("ws"), _of_the_room("agent"), _of_the_room("agent_error")
    approvals, jobs, current_job = _of_the_room("approvals"), _of_the_room("jobs"), _of_the_room("current_job")
    tasks, heartbeat = _of_the_room("tasks"), _of_the_room("heartbeat")

    def __init__(self, ws: Workspace | None, agent=None, token: str | None = None):
        self._last = Room(ws, agent)
        self._rooms: list[Room] = [self._last]
        self._here = threading.local()
        self.token = token or secrets.token_urlsafe(18)
        self._jobs_lock = threading.Lock()
        self._work_lock = threading.RLock()  # work starts in the project it was meant for, once, with nothing else running
        self.allowed_hosts: set[str] = set()
        self.url: str | None = None
        self.server: ThreadingHTTPServer | None = None

    # ---------------------------------------------------------------- rooms
    @property
    def _room(self) -> Room:
        return getattr(self._here, "room", None) or self._last

    @contextmanager
    def _inside(self, room: Room):
        before, self._here.room = getattr(self._here, "room", None), room
        try:
            yield
        finally:
            self._here.room = before

    def at(self, name: str, lenient: bool = False):
        """Do something in the project a page shows. Its folder may hold another one by now, and then nothing is done."""
        room = next((room for room in self._rooms if room.ws is not None and room.name == name), None)
        if room is None or registry.name(room.ws) != name:
            if lenient:
                return self._inside(self._last)
            raise Conflict("This page is about a project that isn't open here any more. Reload it.")
        return self._inside(room)

    def _show(self, room: Room) -> None:
        self._last = room
        if getattr(self._here, "room", None) is not None:
            self._here.room = room  # the rest of this request is about it too

    def _begin(self, work: Callable[[], None], name: str) -> None:
        room = self._room

        def run() -> None:
            with self._inside(room):
                work()

        threading.Thread(target=run, daemon=True, name=name).start()

    # ---------------------------------------------------------------- agent
    @property
    def agent(self):
        if self._agent is None:  # tried again each time: signing in on the page is how this gets fixed
            try:
                from .agent import Agent

                self._agent = Agent(self.ws)
                self._agent_error = None
            except Exception as e:  # e.g. no API key yet
                self._agent_error = f"{type(e).__name__}: {e}"
        return self._agent

    # ---------------------------------------------------------------- which project
    def _project(self) -> dict | None:
        if self.ws is None:
            return None
        return {"path": str(self.ws.root), "folder": str(self.ws.project_root), "name": self.ws.name, "emoji": self.ws.emoji,
                "id": self._room.name}

    def home(self) -> dict:
        return {"project": self._project(), "recent": projects.recent(), "default_folder": str(projects.default_folder()),
                "can_choose": projects.can_choose()}

    def open_project(self, find: Callable[[], Workspace]) -> dict:
        """Show another project. What runs in the one shown now goes on, with its questions, and coming back finds it."""
        with self._work_lock:
            ws = find()
            projects.remember(ws)
            name = registry.name(ws)
            room = next((room for room in self._rooms if room.ws is not None and room.ws.root == ws.root and room.name == name), None)
            if room is None:
                self._rooms = [other for other in self._rooms if other.ws is not None and other.ws.root != ws.root] + [room := Room(ws)]
            self._show(room)
        return {"project": self._project()}

    def _running_job(self) -> dict | None:
        return self._room.running_job()

    def _refuse_if_busy(self) -> None:
        if self._room.busy():
            raise ValueError("Your mishmish is busy. Wait for it, or press Stop.")

    def switch_project(self) -> dict:
        """Back to the page that opens or creates one. The open ones stay as they are."""
        self._show(Room(None))
        return {"ok": True}

    def garden(self) -> dict:
        rooms = {room.name: {"busy": room.busy(), "questions": len(room.approvals.pending())} for room in list(self._rooms) if room.ws is not None}
        found = garden_view.overview(rooms, self._room.name)
        return {**found, "key": self._room.name, "question": registry.question(self.ws) if self.ws is not None and not found["error"] else None}

    def settle(self, choice: str, key: str) -> dict:
        """Say which project the open folder is. `key` is the folder the page asked about: another one may be shown by now."""
        with self._work_lock:
            if not key or key != self._room.name:
                raise Conflict("This question was about another folder. Reload the page.")
            self._refuse_if_busy()
            said = registry.settle(self.ws, choice)
            room = Room(Workspace(self.ws.root))
            self._rooms = [other for other in self._rooms if other is not self._room] + [room]
            self._show(room)
        return {"message": said, "project": self._project()}

    def assign(self, body: dict) -> dict:
        """Without a code: what would be asked of the other project."""
        order = sharing.WorkOrder(str(body.get("goal") or ""), str(body.get("program") or ""), body.get("review") is True,
                                  tuple(line.strip() for line in str(body.get("check") or "").splitlines() if line.strip()))
        to = str(body.get("to") or "")
        if not body.get("code"):
            return sharing.preview_work(self.ws, to, order)
        return sharing.assign(self.ws, to, order, str(body["code"]), str(body.get("delivery") or ""), CHANNEL)

    def hide(self, body: dict) -> dict:
        garden_view.check()
        registry.hide(str(body.get("id") or ""), body.get("hidden") is not False)
        return {"ok": True}

    def quit(self) -> dict:
        if self.server is not None:  # from another thread: shutting down waits for the request being handled, which is this one
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        return {"ok": True}

    # ---------------------------------------------------------------- views
    def overview(self) -> dict:
        from . import experience, learning, skills
        from .brain_cli import active_brain, model_text
        from .channels.manager import channel_status, of
        from .heartbeat import checklist, describe
        from .schedule import computer_zone
        from .watches import CHECKS, heartbeat_lines, working
        from .safety import mode_for

        cfg = self.ws.config
        try:
            channels = channel_status(self.ws, of(self.ws))
        except Exception:
            channels = {}
        active = active_brain(self.ws)
        beat = cfg["heartbeat"]
        return {
            "name": self.ws.name, "emoji": self.ws.emoji, "bootstrapping": self.ws.is_bootstrapping,
            "workspace": str(self.ws.root), "project": str(self.ws.project_root),
            "show_commands": self.ws.shows_commands, "learning_mode": learning.mode(self.ws),
            "preferences": len(learning.preferences(self.ws)),
            "provider": active.kind if active else None, "brain": active.label if active else "None (all blocked)",
            "model": model_text(self.ws, active) if active else "-",
            "safety": mode_for(self.ws, CHANNEL), "safety_default": mode_for(self.ws, None),
            "heartbeat": describe(self.ws), "heartbeat_enabled": bool(beat.get("enabled")),
            "heartbeat_running": self.heartbeat is not None, "checks_by": working(self.ws, CHECKS), "heartbeat_every": beat.get("every_minutes", 30),
            "heartbeat_hours": beat.get("active_hours") or "", "heartbeat_timezone": beat.get("timezone") or "",
            "computer_timezone": computer_zone().name, "heartbeat_state": heartbeat_lines(self.ws),
            "heartbeat_has_checks": bool(checklist(self.ws)),
            "auto_recall": bool((cfg.get("experience") or {}).get("auto_recall", True)),
            "channels": channels, "growth": experience.growth(self.ws),
            "hive": str(experience.hive_root(self.ws)), "hive_lessons": len(experience.hive_lessons(self.ws)),
            "skills": len(skills.known_to_you(self.ws)),
            "sessions": len(data.session_ids(self.ws)), "hidden_files": data.hidden_count(self.ws),
            "attention": actions.attention(self.ws), "agent_error": self._agent_error,
        }

    def live(self) -> dict:
        """What the page polls: small, and enough to know when anything needs another look."""
        job = self._running_job()
        return {"stamp": data.stamp(self.ws), "approvals": self.approvals.pending(), "project": str(self.ws.root), "project_id": self._room.name,
                "job": self.current_job if job else None, "task": (job.get("task") or job.get("mission")) if job else None}

    def files(self) -> list[dict]:
        return data.list_files(self.ws)

    def read_file(self, name: str) -> dict:
        return data.read_file(self.ws, name)

    def save_file(self, name: str, content: str, version: str | None = None) -> dict:
        return data.save_file(self.ws, name, content, version)

    def skills(self) -> list[dict]:
        from . import evidence, skill_growth, skills

        off, book = skill_growth.turned_off(self.ws), evidence.Book(self.ws)
        return [{"name": s.name, "description": s.description, "source": s.source, "files": s.files(), "off": s.path.name in off,
                 "standing": {key: value for key, value in evidence.standing(self.ws, s, book).items() if key in ("state", "words")}}
                for s in skills.known_to_you(self.ws)]

    def skill(self, name: str) -> dict:
        from . import skills

        s = skills.get(self.ws, name)
        return {"name": s.name, "source": s.source, "content": s.read(), "files": s.files(), "path": str(s.path),
                "version": data._version(s.file.read_bytes())}

    def lessons(self, query: str = "") -> list[dict]:
        from . import context, evidence, experience, knowledge

        uses, book = experience.stats(self.ws)["uses"], evidence.Book(self.ws)
        brief = ("state", "words", "verified", "failed", "unsure")
        found = ([l for _, l in experience.search(self.ws, query, limit=50, who=context.at_this_computer(self.ws))] if query.strip()
                 else list(reversed(experience.all_lessons(self.ws))))
        return [{**l.as_dict(int(uses.get(l.id, 0))), "unreviewed": experience.unreviewed(l),
                 "standing": {key: value for key, value in evidence.standing(self.ws, l, book).items() if key in brief},
                 "version": knowledge.lesson_item(self.ws, l).version if experience.unreviewed(l) else None} for l in found]

    def _is_running(self, session_id: str) -> bool:
        return bool(self._agent is not None and getattr(self._agent, "is_running", lambda _: False)(session_id))

    def sessions(self) -> list[dict]:
        items = [{**data.session_summary(self.ws, i), "running": self._is_running(i)} for i in data.session_ids(self.ws)]
        return sorted(items, key=lambda item: -item["updated"])

    def session(self, session_id: str) -> dict:
        return data.transcript(self.ws, session_id)

    def clear_session(self, session_id: str) -> dict:
        from .agent import SessionStore

        if session_id not in data.session_ids(self.ws):
            raise KeyError(session_id)
        if self._is_running(session_id):
            raise ValueError("That conversation is running right now.")
        SessionStore(self.ws).reset(session_id)
        return {"ok": True}

    # ---------------------------------------------------------------- actions
    def settings(self, body: dict) -> dict:
        if "profile" in body and self._is_running(SESSION_ID):
            raise ValueError("Wait for the current task to finish before changing permissions.")
        actions.settings_updates(self.ws, body)
        return self.overview()  # it lists each channel's mode, so a tightened pin shows up there

    def _start_job(self, work: Callable[[Callable], str], **about: str) -> str:
        job_id = uuid.uuid4().hex[:12]
        job = {"events": [], "done": False, "reply": None, "error": None, **about}
        with self._jobs_lock:
            for old in [key for key, value in self.jobs.items() if value["done"]][:-KEPT_JOBS]:
                del self.jobs[old]
            self.jobs[job_id] = job
            self.current_job = job_id
        ws = self.ws  # events can come from a brain's own threads, which are in no room

        def on_event(event) -> None:
            data_ = dict(event.data)
            if "content" in data_:
                data_["content"] = str(data_["content"])[:400]
            if event.kind == "tool_call":
                args = data_.pop("args", None)  # the page gets words, and the command only for someone who asked
                data_.update(verb=garden.tool_verb(data_.get("name"))[0], doing=describe(data_.get("name"), args))
                if ws and ws.shows_commands:
                    data_["command"] = exact_command(data_.get("name"), args)
            job["events"].append({"kind": event.kind, "data": data_})

        def run() -> None:
            try:
                job["reply"] = work(on_event)
            except Exception as e:
                job["error"] = f"{type(e).__name__}: {e}"
            finally:
                job["done"] = True

        self._begin(run, f"dashboard-chat-{job_id}")
        return job_id

    def _thinking_agent(self):
        agent = self.agent
        if agent is None:
            raise RuntimeError(f"Your mishmish can't think yet ({self._agent_error}). Choose a brain on the Brains page.")
        return agent

    def chat(self, text: str) -> dict:
        text = (text or "").strip()
        if not text:
            raise ValueError("Empty message.")
        from . import local_controls, permissions

        job = self.jobs.get(self.current_job or "")
        busy = self._is_running(SESSION_ID) or bool(job and not job["done"])
        if busy and (local_controls.switch_request(text) or text.lower().startswith("/brain ")):
            return {"reply": local_controls.BUSY}
        reply = permissions.command(self.ws, text, CHANNEL, busy)
        if reply is not None:
            return {"reply": reply}
        quota_action = quota_refresh.chat_request(text)
        if quota_action:
            return {"reply": quota_refresh.chat_reply(self.ws, quota_action)}
        job = self._running_job()
        if job and job.get("task"):  # a tracked worker can't read notes, and the next message would silently wait for it
            return {"reply": f"Task {job['task']} is running. Follow it on the Work page, or press Stop."}
        if job and job.get("mission"):
            return {"reply": f"Mission {job['mission']} is running. Follow or pause it on the Work page, or press Stop."}
        agent = self._thinking_agent()
        if agent.steer(SESSION_ID, text):  # it's working: it reads this at its next step, as in the terminal
            return {"job": self.current_job, "steered": True}
        return {"job": self._start_job(lambda on_event: agent.run(
            f"[dashboard] {text}", session_id=SESSION_ID, channel=CHANNEL, on_event=on_event, approver=self.approvals.approver))}

    def delegate(self, program: str, task: str) -> dict:
        from .brains import PROGRAMS

        if program not in PROGRAMS:
            raise ValueError(f"Choose one of: {', '.join(PROGRAMS)}.")
        if not task.strip():
            raise ValueError("Say what you want done.")
        agent = self._thinking_agent()
        if agent.is_running(SESSION_ID):
            raise ValueError("Your mishmish is busy. Wait for it, or press Stop.")
        return {"job": self._start_job(lambda on_event: agent.delegate(
            program, task.strip(), SESSION_ID, CHANNEL, on_event, self.approvals.approver))}

    # ---------------------------------------------------------------- tracked work (the same tasks as /delegate)
    def _work_request(self, operation: str, body: dict) -> WorkRequest:
        """Who is asking is fixed here: whoever has this page's secret link is the owner, in private."""
        project = str(body.get("project") or "")
        if not project:
            raise Conflict("Say which project this is for.")
        return WorkRequest(operation, Path(project), CHANNEL, SESSION_ID, True, task_id=str(body.get("id") or ""),
                           goal=str(body.get("goal") or "").strip(), program=str(body.get("program") or ""),
                           delivery=str(body.get("delivery") or ""), attempt=body.get("reviewed", 0),
                           checks=tuple(line.strip() for line in str(body.get("check") or "").splitlines() if line.strip()),
                           project_id=self._meant_for(project))

    def _meant_for(self, project: str) -> str:
        """The folder a page names stands for the project open here. Naming another folder registers nothing."""
        return registry.identity(self.ws) if Path(project).resolve() == self.ws.root else "another"

    @staticmethod
    def _work(ask: Callable[[], Any]) -> Any:
        try:
            return ask()
        except WrongProject as error:
            raise Conflict(str(error)) from None
        except WorkRefused as error:
            raise PermissionError(str(error)) from None

    def work(self, body: dict) -> dict:
        service = WorkService(self.ws)
        found = self._work(lambda: service.view(self._work_request("list", body))).tasks
        base = service.trackable()
        return {"tasks": found, "can_track": base is not None, "base": base, "folder": str(self.ws.project_root)}

    def work_task(self, body: dict) -> dict:
        return self._work(lambda: WorkService(self.ws).view(self._work_request("status", body))).task

    def control_work(self, operation: str, body: dict) -> dict:
        request = self._work_request(operation, body)
        from dataclasses import replace

        request = replace(request, attempt=body.get("attempt"), approval_id=str(body.get("approval") or ""))
        if not valid_delivery(request.delivery):
            raise ValueError("Reload the page to send a new delivery ID.")
        return {"reply": self._work(lambda: WorkService(self.ws).control(request)).text()}

    def decide_work(self, operation: str, body: dict) -> dict:
        """Accept a finished task's result, or run its checks again."""
        from dataclasses import replace

        with self._work_lock:
            request = replace(self._work_request(operation, body), attempt=body.get("attempt"))
            service = WorkService(self.ws)
            self._work(lambda: service.authorize(request))
            if operation == "accept":
                return {"reply": self._work(lambda: service.decide(request)).text()}
            if type(request.attempt) is not int:
                raise ValueError("Reload the page: it doesn't say which attempt to check.")
            self._refuse_if_busy()
            agent = self._thinking_agent()
            return {"job": self._start_job(lambda on_event: agent.delegate_command(
                "check", f"{request.task_id} {request.attempt}", SESSION_ID, CHANNEL, on_event), task=request.task_id)}

    def start_work(self, operation: str, body: dict) -> dict:
        """Answers as soon as the work is on record, so a lost answer or a closed page never loses it."""
        with self._work_lock:
            request = self._work_request(operation, body)
            service = WorkService(self.ws)
            self._work(lambda: service.authorize(request))
            if not valid_delivery(request.delivery):
                raise ValueError("This request has no delivery ID, so it could run twice. Reload the page and try again.")
            for job_id, job in self.jobs.items():
                if job.get("delivery") == request.delivery:
                    return {"job": job_id, "task": job["task"], "duplicate": True}
            self._refuse_if_busy()
            if operation in STARTS:
                if not request.goal:
                    raise ValueError("Say what you want done.")
                if operation == "start" and service.trackable() is None:
                    raise ValueError("Tracked work needs a Git project with a first commit. You can choose to only read it, or one-off: "
                                     "it works directly in this folder.")
            agent = self._thinking_agent()
            accepted = self._work(lambda: service.accept(request))
            if accepted.duplicate:
                return {"job": None, "task": accepted.task_id, "duplicate": True}
            job_id = self._start_job(lambda on_event: agent.run_accepted(accepted, on_event),
                                     task=accepted.task_id, delivery=request.delivery)
            return {"job": job_id, "task": accepted.task_id, "duplicate": False}

    # ---------------------------------------------------------------- missions (the same ones as /mission)
    def missions(self, body: dict) -> dict:
        from .missions import Missions

        return {"missions": self._work(lambda: Missions(self.ws).listed(self._work_request("status", body)))}

    def mission(self, body: dict) -> dict:
        from . import mission_view

        request = self._work_request("status", body)
        return self._work(lambda: mission_view.overview(self.ws, request, request.task_id))

    def change_mission(self, operation: str, body: dict) -> dict:
        """Everything that answers at once. Running one is `run_mission`."""
        from .budgets import AMOUNTS
        from .missions import Missions

        request, missions = self._work_request("status", body), Missions(self.ws)
        mission = request.task_id
        if not valid_delivery(request.delivery):
            raise ValueError("Reload the page to send a new delivery ID.")

        def change() -> str:
            if operation == "save":
                if not mission:
                    return missions.define(request, body.get("plan"))
                missions.edit(request, mission, body.get("plan"), body.get("version"))
            elif operation == "approve":
                missions.approve(request, mission, str(body.get("token") or ""))
            elif operation == "control":
                missions.control(request, mission, str(body.get("operation") or ""))
            elif operation == "decide":
                if type(body.get("yes")) is not bool:
                    raise ValueError("Answer yes or no.")
                missions.decide(request, mission, str(body.get("step") or ""), body["yes"])
            else:
                missions.extend(request, mission, deadline=body.get("deadline") or None,
                                **{name: body[name] for name in AMOUNTS if body.get(name)})
            return mission

        return {"id": self._work(change)}

    # ---------------------------------------------------------------- scheduled checks (the same ones as /watch)
    def watches(self, body: dict) -> dict:
        from . import watch_view

        return self._work(lambda: watch_view.overview(self.ws, self._work_request("status", body)))

    def watch(self, body: dict) -> dict:
        from . import watch_view

        request = self._work_request("status", body)
        return self._work(lambda: watch_view.one(self.ws, request, request.task_id))

    def change_watch(self, operation: str, body: dict) -> dict:
        from . import watch_view
        from .watches import CHANGES, Watches

        request = self._work_request("status", body)
        if not valid_delivery(request.delivery):
            raise ValueError("Reload the page to send a new delivery ID.")
        if operation == "save":
            return {"id": self._work(lambda: Watches(self.ws).define(request, body.get("check")))}
        if operation == "run":
            self._work(lambda: watch_view.authorize(self.ws, request, "approve", owner_only=True))
            agent = self._thinking_agent() if watch_view.needs_brain(self.ws, request.task_id) else None

            def run(say) -> bool:
                say(watch_view.run_now(self.ws, request, request.task_id, agent))
                return True
            return self.task("Checking now", run)
        wanted = str(body.get("operation") or "")
        if wanted not in CHANGES:
            raise ValueError(f"Choose one of: {', '.join(CHANGES)}.")
        self._work(lambda: watch_view.change(self.ws, request, request.task_id, wanted))
        return {"id": request.task_id}

    def run_mission(self, body: dict) -> dict:
        """Start or resume. It shows as work in the chat, and how it went is on the Work page."""
        with self._work_lock:
            found = self.mission(body)
            if not found["approved"]:
                raise ValueError("Read the plan and approve it first. Nothing was started.")
            if found["state"] in ("running", "completed"):
                raise ValueError(f"This mission is {'already running' if found['state'] == 'running' else 'complete'}.")
            self._refuse_if_busy()
            agent = self._thinking_agent()
            return {"job": self._start_job(lambda on_event: agent.mission_command(
                "resume", found["id"], SESSION_ID, CHANNEL, on_event), mission=found["id"])}

    def finish_queue(self) -> dict:
        """Finish what legume mode saved, as a chat message: you approve the list on the page before anything runs."""
        from . import legume

        legume.check_can_run(self.ws)
        self.ws.update_brain_state({"queue_asked": 0})
        return self.chat(legume.FINISH_PROMPT)

    def stop_chat(self) -> dict:
        if self._agent is not None and self._agent.busy_with(SESSION_ID):
            return {"reply": self._agent.request_stop(SESSION_ID, CHANNEL)}
        return {"stopped": bool(self._agent is not None and self._agent.cancel(SESSION_ID))}

    def job(self, job_id: str, since: int = 0) -> dict:
        job = self.jobs.get(job_id)
        if job is None:
            raise KeyError(job_id)
        return {"events": job["events"][since:], "next": len(job["events"]), "done": job["done"],
                "reply": job["reply"], "error": job["error"], "approvals": self.approvals.pending()}

    def task(self, title: str, work: Callable[[Callable[[str], None]], bool]) -> dict:
        """Something slow with no chat around it: its messages appear on the page as they come."""
        task_id = uuid.uuid4().hex[:12]
        state: dict = {"title": title, "lines": [], "done": False, "ok": None}
        self.tasks[task_id] = state

        def run() -> None:
            try:
                state["ok"] = bool(work(state["lines"].append))
            except Exception as e:
                state["lines"].append(f"✗ {e}")
                state["ok"] = False
            finally:
                state["done"] = True

        self._begin(run, f"dashboard-task-{task_id}")
        return {"task": task_id}

    def task_state(self, task_id: str, since: int = 0) -> dict:
        state = self.tasks.get(task_id)
        if state is None:
            raise KeyError(task_id)
        return {"title": state["title"], "lines": state["lines"][since:], "next": len(state["lines"]), "done": state["done"], "ok": state["ok"]}

    def start_channel(self, name: str) -> dict:
        from .channels.manager import CHANNELS, MANAGER, of

        if name not in CHANNELS:
            raise ValueError("Choose telegram or discord.")
        if of(self.ws) is not MANAGER and any(MANAGER.is_running(other) for other in CHANNELS):
            raise ValueError(f"The bots of {MANAGER.agent.ws.project_root.name} run in this dashboard. Stop them first, or use `mishmish serve` there.")
        MANAGER.attach(self._thinking_agent())
        return {"message": MANAGER.start(name), "channels": actions.channels_view(self.ws)}

    def stop_channel(self, name: str) -> dict:
        from .channels.manager import of

        return {"message": of(self.ws).stop(name), "channels": actions.channels_view(self.ws)}

    def start_heartbeat(self) -> dict:
        from .runtime import Runtime

        if self.heartbeat is None:
            try:
                agent = self._thinking_agent()
            except RuntimeError:
                agent = None  # a check that only reads a file needs no brain, and the others say what is missing
            self.heartbeat = Runtime(self.ws, agent, "dashboard").start()
        return self.overview()

    def stop_heartbeat(self) -> dict:
        if self.heartbeat is not None:
            self.heartbeat.stop()
            self.heartbeat = None
        return self.overview()

    def reset(self, body: dict) -> dict:
        if self._is_running(SESSION_ID):
            raise ValueError("Your mishmish is busy. Wait for it, or press Stop.")
        return actions.reset_conversations(self.ws, bool(body.get("rebirth")))

    def drill(self, say: Callable[[str], None]) -> bool:
        from .brain_cli import drill

        say("This pretends your main brain died. Each backup gets one very small real message, which uses a little allowance.")
        return drill(self.ws, say)

    # ---------------------------------------------------------------- routing
    def routes(self) -> dict[tuple[str, str], Callable[[Callable, dict], Any]]:
        """Every fixed address, in one table, so the parity test can check CLI_COVERAGE against what really exists."""
        from . import context, discovery, experience, knowledge, skill_growth, skills
        from .whatsnew import mark_seen

        ws = self.ws

        def own_skill(body: dict):
            with knowledge._lock:
                s = skills.get(ws, str(body.get("name", "")))
                if s.source != "own":
                    raise PermissionError("Hive skills are read-only here. Install one to change your own copy.")
                knowledge.refuse_while_busy(ws)  # before comparing: it may put back another text than the one you opened
                s = skills.get(ws, s.path.name)
                if body.get("version") is not None and body["version"] != data._version(s.file.read_bytes()):
                    raise Conflict(f"{s.name} changed after you opened it. Reload it before saving.")
                others = knowledge.skill_readable(ws, s)
                read = (knowledge.Ledger(ws).judged(knowledge.skill_item(ws, s)).trust == knowledge.REVIEWED
                        or knowledge._skill_files(s.path) == [s.file])
                skill_growth.keep(ws, s, "before you edited it")
                s.file.write_text(str(body.get("content", "")), encoding="utf-8")
                if s.path.parent == skills.own_dir(ws):
                    knowledge.owner_wrote(ws, f"skills/{s.path.name}")
                if read:  # you wrote exactly what they will read
                    knowledge.approve(ws, knowledge.skill_item(ws, s), readers=others)
                return {"saved": s.name, "version": data._version(s.file.read_bytes()), "message": "Skill saved" if read else
                        "Skill saved. You haven't reviewed its other files yet: they are under What it knows."}

        def new_chat(body: dict):
            if self.agent is not None:
                if self._is_running(SESSION_ID):
                    raise ValueError("It's still working. Press Stop first.")
                return {"ok": True, "saved": bool(self.agent.new_chat(SESSION_ID))}
            return {"ok": True, "saved": False}

        def resume_chat(body: dict):
            if self.agent is None:
                raise RuntimeError("Your mishmish can't think yet. Choose a brain on the Brains page.")
            try:
                return {"ok": True, "title": self.agent.resume_chat(str(body.get("id", "")), SESSION_ID).get("title")}
            except chats.ChatError as error:
                raise ValueError(str(error))

        def delete_chat(body: dict):
            try:
                chats.delete(ws, str(body.get("id", "")))
            except chats.ChatError as error:
                raise ValueError(str(error))
            return {"ok": True}

        def view_chat(id_: str):
            try:
                return chats.view(ws, id_)
            except chats.ChatError as error:
                raise KeyError(str(error))

        def forget(body: dict):
            experience.forget(ws, str(body.get("id", "")))
            return {"ok": True}

        def lesson_evidence(name: str):
            from . import evidence

            return evidence.standing(ws, evidence._find(ws, name))

        def judge_lesson(body: dict):
            from . import evidence

            return {"message": evidence.judge(ws, str(body.get("id", "")), str(body.get("verdict", "")), str(body.get("note") or ""))}

        def share_lessons(body: dict):
            shared, skipped = experience.share(ws, body.get("ids") or None)
            return {"shared": shared, "skipped": skipped}

        def with_off(names: list[str], key: str) -> dict:
            off = skill_growth.turned_off(ws)
            off = [name for name in names if name in off]
            return {key: names[0] if key == "name" else names, **({"off": off} if off else {})}

        def remove_skill(body: dict):
            skills.remove(ws, str(body.get("name", "")))
            return {"ok": True}

        def save(body: dict):
            version = body.get("version")
            return self.save_file(str(body.get("name", "")), str(body.get("content", "")), None if version is None else str(version))

        def make_launcher() -> dict:
            try:
                return {"path": str(launcher.create()), "exists": True}
            except launcher.LauncherError as e:
                raise ValueError(str(e)) from None

        table: dict[tuple[str, str], Callable[[Callable, dict], Any]] = {
            ("GET", "/api/home"): lambda q, b: self.home(),
            ("GET", "/api/home/inspect"): lambda q, b: projects.inspect(q("path")),
            ("POST", "/api/home/pick-folder"): lambda q, b: {"path": projects.choose_folder()},
            ("POST", "/api/home/create"): lambda q, b: self.open_project(lambda: projects.create(str(b.get("path") or ""), b.get("provider") or None, b.get("model") or None, b.get("git_mode"), b.get("trust_project"))),
            ("POST", "/api/home/open"): lambda q, b: self.open_project(lambda: projects.open_folder(str(b.get("path") or ""))),
            ("POST", "/api/home/switch"): lambda q, b: self.switch_project(),
            ("GET", "/api/sharing"): lambda q, b: sharing.view(ws),
            ("POST", "/api/sharing/preview"): lambda q, b: sharing.preview(ws, **_sent(b)),
            ("POST", "/api/sharing/send"): lambda q, b: sharing.send(ws, code=str(b.get("code") or ""), **_sent(b)),
            ("POST", "/api/sharing/link"): lambda q, b: {"message": sharing.set_link(ws, str(b.get("to") or ""), b.get("open") is True)},
            ("POST", "/api/sharing/assign"): lambda q, b: self.assign(b),
            ("POST", "/api/sharing/result"): lambda q, b: (sharing.bring_back(ws, str(b.get("id") or ""), str(b["code"])) if b.get("code") else
                                                           sharing.preview_result(ws, str(b.get("id") or ""))),
            ("GET", "/api/garden"): lambda q, b: self.garden(),
            ("POST", "/api/garden/settle"): lambda q, b: self.settle(str(b.get("choice") or ""), str(b.get("key") or "")),
            ("POST", "/api/garden/hide"): lambda q, b: self.hide(b),
            ("POST", "/api/quit"): lambda q, b: self.quit(),
            ("GET", "/api/launcher"): lambda q, b: launcher.view(),
            ("POST", "/api/launcher"): lambda q, b: make_launcher(),
            ("GET", "/api/aliases"): lambda q, b: actions.aliases_view(ws),
            ("POST", "/api/aliases/add"): lambda q, b: actions.aliases_action(ws, "add", b),
            ("POST", "/api/aliases/remove"): lambda q, b: actions.aliases_action(ws, "remove", b),
            ("GET", "/api/voice"): lambda q, b: actions.voice_view(ws),
            ("POST", "/api/voice"): lambda q, b: actions.voice_set(ws, b),
            ("POST", "/api/voice/setup"): lambda q, b: self.task("Setting up voice", lambda say: actions.voice_setup_task(ws, say)),
            ("GET", "/api/live"): lambda q, b: self.live(),
            ("GET", "/api/overview"): lambda q, b: self.overview(),
            ("GET", "/api/files"): lambda q, b: self.files(),
            ("GET", "/api/file"): lambda q, b: self.read_file(q("name")),
            ("GET", "/api/skills"): lambda q, b: self.skills(),
            ("GET", "/api/skill"): lambda q, b: self.skill(q("name")),
            ("GET", "/api/lessons"): lambda q, b: self.lessons(q("q")),
            ("GET", "/api/knowledge"): lambda q, b: actions.knowledge_view(ws, q("view"), q("q")),
            ("GET", "/api/knowledge/item"): lambda q, b: knowledge.explain(ws, q("id")),
            ("GET", "/api/knowledge/preview"): lambda q, b: knowledge.preview(ws, q("ids").split()),
            ("GET", "/api/knowledge/context"): lambda q, b: {"text": context.describe(ws)},
            ("POST", "/api/knowledge/action"): lambda q, b: actions.knowledge_action(ws, b),
            ("GET", "/api/discovery"): lambda q, b: {k: v for k, v in discovery.propose(ws).items() if k != "found"},
            ("POST", "/api/discovery/action"): lambda q, b: actions.discovery_action(ws, b),
            ("GET", "/api/lessons/export"): lambda q, b: actions.export_lessons(ws),
            ("GET", "/api/sessions"): lambda q, b: self.sessions(),
            ("GET", "/api/session"): lambda q, b: self.session(q("id")),
            ("GET", "/api/history"): lambda q, b: chats.history(ws),
            ("GET", "/api/history/view"): lambda q, b: view_chat(q("id")),
            ("POST", "/api/history/resume"): lambda q, b: resume_chat(b),
            ("POST", "/api/history/delete"): lambda q, b: delete_chat(b),
            ("GET", "/api/approvals"): lambda q, b: self.approvals.pending(),
            ("GET", "/api/brains"): lambda q, b: actions.brains_view(ws),
            ("POST", "/api/brains/refresh-usage"): lambda q, b: self.task("Refreshing usage", lambda say: quota_refresh.refresh(ws, say)),
            ("GET", "/api/brains/local-plan"): lambda q, b: actions.local_plan(ws, q("role", "legume")),
            ("GET", "/api/brains/legume"): lambda q, b: actions.legume_view(ws),
            ("POST", "/api/brains/legume"): lambda q, b: self.task("Setting up legume mode", lambda say: actions.choose_legume_task(ws, str(b.get("model") or ""), bool(b.get("install")), say)),
            ("POST", "/api/brains/queue-run"): lambda q, b: self.finish_queue(),
            ("GET", "/api/channels"): lambda q, b: actions.channels_view(ws),
            ("GET", "/api/safety"): lambda q, b: actions.safety_view(ws),
            ("GET", "/api/config"): lambda q, b: actions.config_view(ws),
            ("GET", "/api/statusline"): lambda q, b: actions.statusline_view(ws),
            ("GET", "/api/privacy"): lambda q, b: actions.privacy_view(ws),
            ("POST", "/api/privacy/action"): lambda q, b: actions.privacy_action(ws, b),
            ("GET", "/api/git"): lambda q, b: actions.git_view(ws, q("mode") or None),
            ("GET", "/api/update"): lambda q, b: actions.update_view(q("check") == "1"),  # looking online only when you ask
            ("GET", "/api/whatsnew"): lambda q, b: actions.whatsnew_view(),
            ("GET", "/api/help"): lambda q, b: actions.help_view(),
            ("POST", "/api/file"): lambda q, b: save(b),
            ("POST", "/api/settings"): lambda q, b: self.settings(b),
            ("POST", "/api/config"): lambda q, b: actions.set_config(ws, str(b.get("key", "")), b.get("value")),
            ("POST", "/api/statusline"): lambda q, b: actions.statusline_action(ws, b),
            ("POST", "/api/chat"): lambda q, b: self.chat(str(b.get("text", ""))),
            ("POST", "/api/chat/new"): lambda q, b: new_chat(b),
            ("POST", "/api/chat/stop"): lambda q, b: self.stop_chat(),
            ("POST", "/api/delegate"): lambda q, b: self.delegate(str(b.get("program", "")), str(b.get("task", ""))),
            ("GET", "/api/missions"): lambda q, b: self.missions({"project": q("project")}),
            ("GET", "/api/missions/one"): lambda q, b: self.mission({"project": q("project"), "id": q("id")}),
            ("POST", "/api/missions/save"): lambda q, b: self.change_mission("save", b),
            ("POST", "/api/missions/approve"): lambda q, b: self.change_mission("approve", b),
            ("POST", "/api/missions/control"): lambda q, b: self.change_mission("control", b),
            ("POST", "/api/missions/decide"): lambda q, b: self.change_mission("decide", b),
            ("POST", "/api/missions/extend"): lambda q, b: self.change_mission("extend", b),
            ("POST", "/api/missions/run"): lambda q, b: self.run_mission(b),
            ("GET", "/api/watches"): lambda q, b: self.watches({"project": q("project")}),
            ("GET", "/api/watches/one"): lambda q, b: self.watch({"project": q("project"), "id": q("id")}),
            ("POST", "/api/watches/save"): lambda q, b: self.change_watch("save", b),
            ("POST", "/api/watches/change"): lambda q, b: self.change_watch("change", b),
            ("POST", "/api/watches/run"): lambda q, b: self.change_watch("run", b),
            ("GET", "/api/work"): lambda q, b: self.work({"project": q("project")}),
            ("GET", "/api/work/task"): lambda q, b: self.work_task({"project": q("project"), "id": q("id")}),
            ("POST", "/api/work"): lambda q, b: self.start_work("start", b),
            ("POST", "/api/work/review"): lambda q, b: self.start_work("review", b),
            ("POST", "/api/work/resume"): lambda q, b: self.start_work("resume", b),
            ("POST", "/api/work/stop"): lambda q, b: self.control_work("stop", b),
            ("POST", "/api/work/steer"): lambda q, b: self.control_work("steer", b),
            ("POST", "/api/work/approve"): lambda q, b: self.control_work("approve", b),
            ("POST", "/api/work/accept"): lambda q, b: self.decide_work("accept", b),
            ("POST", "/api/work/check"): lambda q, b: self.decide_work("check", b),
            ("POST", "/api/session/clear"): lambda q, b: self.clear_session(str(b.get("id", ""))),
            ("POST", "/api/reset"): lambda q, b: self.reset(b),
            ("POST", "/api/skills"): lambda q, b: with_off([skills.create(ws, str(b.get("name", "")), str(b.get("description", "")), b.get("instructions") or None).name], "name"),
            ("POST", "/api/skill"): lambda q, b: own_skill(b),
            ("POST", "/api/skills/remove"): lambda q, b: remove_skill(b),
            ("GET", "/api/skills/growth"): lambda q, b: {"drafts": skill_growth.drafts(ws)},
            ("POST", "/api/skills/grow"): lambda q, b: with_off([skill_growth.accept(ws, str(b.get("lesson", "")), str(b.get("code", "")))], "name"),
            ("POST", "/api/skills/decline"): lambda q, b: (skill_growth.decline(ws, str(b.get("lesson", ""))), {"ok": True})[1],
            ("GET", "/api/skills/versions"): lambda q, b: {"versions": [{**v, "text": skill_growth.text(ws, q("name"), v["version"])} for v in skill_growth.versions(ws, q("name"))]},
            ("POST", "/api/skills/restore"): lambda q, b: {"message": skill_growth.restore(ws, str(b.get("name", "")), str(b.get("version", "")))},
            ("POST", "/api/skills/turn"): lambda q, b: {"message": skill_growth.turn(ws, str(b.get("name", "")), bool(b.get("on")))},
            ("POST", "/api/skills/share"): lambda q, b: {"path": str(skills.share(ws, str(b.get("name", ""))))},
            ("POST", "/api/skills/install"): lambda q, b: with_off(skills.install(ws, str(b.get("source", "")).strip(), overwrite=bool(b.get("force"))), "installed"),
            ("POST", "/api/lessons"): lambda q, b: experience.record(ws, str(b.get("title", "")), str(b.get("lesson", "")), str(b.get("kind") or "tip"), b.get("tags"), bool(b.get("private"))).as_dict(),
            ("POST", "/api/lessons/forget"): lambda q, b: forget(b),
            ("GET", "/api/lessons/evidence"): lambda q, b: lesson_evidence(q("id")),
            ("POST", "/api/lessons/judge"): lambda q, b: judge_lesson(b),
            ("POST", "/api/lessons/learn"): lambda q, b: self.task("Reading your project docs and past chats", lambda say: actions.learn_task(ws, say)),
            ("GET", "/api/preferences"): lambda q, b: actions.preferences_view(ws),
            ("POST", "/api/preferences/forget"): lambda q, b: actions.forget_preference(ws, str(b.get("trait", ""))),
            ("POST", "/api/lessons/share"): lambda q, b: share_lessons(b),
            ("POST", "/api/lessons/review"): lambda q, b: experience.review(ws, str(b.get("id", "")), b.get("version")).as_dict(),
            ("POST", "/api/lessons/import"): lambda q, b: actions.import_lessons(ws, b),
            ("POST", "/api/brains/main"): lambda q, b: actions.set_main_brain(ws, b),
            ("POST", "/api/brains/login"): lambda q, b: self.task("Signing in", lambda say: actions.login_task(ws, str(b.get("name", "")), b.get("account"), say, str(b.get("email") or "").strip() or None)),
            ("POST", "/api/brains/install-codex"): lambda q, b: self.task("Installing Codex", lambda say: actions.install_codex_task(ws, say)),
            ("POST", "/api/brains/doctor"): lambda q, b: self.task("Checking every brain", lambda say: actions.doctor_task(ws, bool(b.get("prove")), say)),
            ("POST", "/api/brains/drill"): lambda q, b: self.task("Testing the backups", self.drill),
            ("POST", "/api/brains/add-local"): lambda q, b: self.task("Setting up a local brain", lambda say: actions.add_local_task(ws, str(b.get("role", "")), b.get("model") or None, say)),
            ("POST", "/api/heartbeat/now"): lambda q, b: self.task("Checking in now", lambda say: actions.beat_task(self._thinking_agent(), say)),
            ("POST", "/api/heartbeat/start"): lambda q, b: self.start_heartbeat(),
            ("POST", "/api/heartbeat/stop"): lambda q, b: self.stop_heartbeat(),
            ("POST", "/api/rules/remove"): lambda q, b: actions.remove_rule(ws, b.get("index")),
            ("POST", "/api/channels/setup"): lambda q, b: actions.setup_channel(ws, b),
            ("POST", "/api/owner"): lambda q, b: actions.review_account(ws, b),
            ("POST", "/api/channels/toggle"): lambda q, b: actions.toggle_channel(ws, b),
            ("POST", "/api/channels/start"): lambda q, b: self.start_channel(str(b.get("channel", ""))),
            ("POST", "/api/channels/stop"): lambda q, b: self.stop_channel(str(b.get("channel", ""))),
            ("POST", "/api/git/action"): lambda q, b: actions.git_action(ws, b),
            ("POST", "/api/update/run"): lambda q, b: self.task("Updating mishmish", lambda say: actions.update_task(bool(b.get("force")), say, b.get("channel") if b.get("channel") in ("main", "stable") else None)),
            ("POST", "/api/whatsnew/seen"): lambda q, b: (mark_seen(), {"ok": True})[1],
        }
        for action in ("mode", "use", "order", "chain", "level", "block", "unblock", "enable", "disable", "remove", "consent", "add", "model", "checkins",
                       "queue-clear", "queue-adopt", "account-use", "account-remove", "resume", "legume-later", "account-offer-later", "everywhere", "account-rename",
                       "settings-undo", "preset", "results", "price"):
            table[("POST", f"/api/brains/{action}")] = lambda q, b, action=action: actions.brain_action(ws, action, b)
        return table

    def route(self, method: str, path: str, query: dict, body: dict) -> Any:
        if self.ws is None and not path.startswith("/api/home") and path not in ALWAYS_OPEN:
            raise PermissionError("Open a project first.")
        if self.ws is not None and not path.startswith(("/api/home", "/api/garden")):  # those also work when its folder is gone
            if registry.name(self.ws) != self._room.name:
                raise Conflict("Another project is in this folder now, or it was moved. Open it again from the Garden.")
            self.ws.reload()  # another mishmish process, or you, may have changed the settings since the last request
        q = lambda key, default="": (query.get(key) or [default])[0]  # noqa: E731
        handler = self.routes().get((method, path))
        if handler is not None:
            return handler(q, body)
        if method == "GET" and path.startswith("/api/chat/"):
            return self.job(path.rsplit("/", 1)[1], int(q("since", "0") or 0))
        if method == "GET" and path.startswith("/api/tasks/"):
            return self.task_state(path.rsplit("/", 1)[1], int(q("since", "0") or 0))
        if method == "POST" and path.startswith("/api/approvals/"):
            return {"ok": self.approvals.answer(path.rsplit("/", 1)[1], str(body.get("answer", "")))}
        raise KeyError(path)


# ----------------------------------------------------------------------------- HTTP
REOPEN_HEADER = "X-Mishmish-Reopen"


def reopen_running(port: int, host: str = "127.0.0.1") -> bool:
    """Is one of ours already listening here? If so, it opens the page itself and there's nothing more to do."""
    try:
        conn = http.client.HTTPConnection(host, port, timeout=2)
        conn.request("POST", "/reopen", headers={REOPEN_HEADER: "1"})
        res = conn.getresponse()
        answer = json.loads(res.read() or b"{}") if res.status == 200 else {}
        conn.close()
        return answer == {"mishmish": True}
    except (OSError, ValueError, http.client.HTTPException):
        return False


def make_handler(app: DashboardApp):
    class Handler(BaseHTTPRequestHandler):
        server_version = "mishmish-dashboard"

        def log_message(self, fmt, *args) -> None:  # keep the terminal quiet
            pass

        def _send(self, status: int, payload: Any, ctype: str = "application/json") -> None:
            raw = payload if isinstance(payload, bytes) else (
                payload.encode() if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False).encode())
            self.send_response(status)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(raw)

        def _host_ok(self) -> bool:
            return not app.allowed_hosts or (self.headers.get("Host") or "") in app.allowed_hosts

        def _handle(self, method: str) -> None:
            if not self._host_ok():
                return self._send(403, {"error": "unexpected host"})
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if url.path in ("/", "/index.html"):
                if not secrets.compare_digest((query.get("t") or [""])[0], app.token):
                    return self._send(403, LOCKED_PAGE, "text/html")
                return self._send(200, PAGE, "text/html")
            if url.path == "/logo.png":
                from .garden import LOGO_PNG

                try:
                    return self._send(200, Path(LOGO_PNG).read_bytes(), "image/png")
                except OSError:
                    return self._send(404, {"error": "no logo"})
            if url.path == "/reopen" and method == "POST":
                # A second double-click asks this one to show itself, so the private link never has to be stored on disk.
                # The custom header keeps other web pages out: a browser won't send it across sites without asking us first.
                if not self.headers.get(REOPEN_HEADER):
                    return self._send(403, {"error": "not allowed"})
                if app.url:
                    webbrowser.open(app.url)
                return self._send(200, {"mishmish": True})
            if not url.path.startswith("/api/"):
                return self._send(404, {"error": "not found"})
            if not secrets.compare_digest(self.headers.get("X-Mishmish-Token") or "", app.token):
                return self._send(401, {"error": "missing or wrong token"})
            body: dict = {}
            if method == "POST":
                length = int(self.headers.get("Content-Length") or 0)
                if length > (MAX_IMPORT_BODY if url.path == "/api/lessons/import" else MAX_BODY):
                    return self._send(413, {"error": "too large"})
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                except json.JSONDecodeError:
                    return self._send(400, {"error": "bad JSON"})
            shown = unquote(self.headers.get("X-Mishmish-Project") or "")
            try:
                with app.at(shown, lenient=url.path in ABOUT_NONE) if shown else nullcontext():
                    return self._send(200, app.route(method, url.path, query, body))
            except KeyError:
                return self._send(404, {"error": "not found"})
            except PermissionError as e:
                return self._send(403, {"error": str(e)})
            except Conflict as e:
                return self._send(409, {"error": str(e)})
            except Exception as e:
                return self._send(400, {"error": str(e) or type(e).__name__})

        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

    return Handler


def serve(app: DashboardApp, host: str = "127.0.0.1", port: int = 7766) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(app))
    app.server = server
    real_port = server.server_address[1]
    names = {host, "127.0.0.1", "localhost", "[::1]"}
    app.allowed_hosts = {f"{n}:{real_port}" for n in names}
    return server


def run_dashboard(ws: Workspace | None, host: str = "127.0.0.1", port: int = 7766, open_browser: bool = True,
                  with_channels: bool = False, pick: bool = False) -> int:

    wandering = pick or ws is None  # nobody chose a port or a folder, so find what's there rather than complain
    if wandering and any(reopen_running(p) for p in range(port, port + PORTS_TO_TRY)):
        print("Your mishmish dashboard is already open. I've brought it back up.")
        return 0
    app = DashboardApp(ws)
    server = None
    for candidate in range(port, port + (PORTS_TO_TRY if wandering else 1)):
        try:
            server = serve(app, host, candidate)
            break
        except OSError as e:
            problem = e
    if server is None:
        print(f"✗ Can't listen on {host}:{port} ({problem}). Try another port: mishmish dashboard --port 7777")
        return 1
    if ws is not None:
        projects.remember(ws)
    real_port = server.server_address[1]
    shown_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
    url = f"http://{shown_host}:{real_port}/?t={app.token}"
    app.url = url

    if ws is not None and with_channels and app.agent is not None:
        from .channels.manager import MANAGER
        from .runtime import Runtime

        MANAGER.attach(app.agent)
        started = MANAGER.start_enabled()
        app.heartbeat = Runtime(ws, app.agent, "dashboard").start()  # also for a check you approve while it is open
        if ws.config["heartbeat"].get("enabled"):
            started.append("heartbeat")
        if started:
            print(garden.dim(f"  also running: {', '.join(started)}"))

    print(f"{ws.emoji + ' ' + ws.name + chr(39) + 's' if ws else '🌱 Your'} dashboard is open at:\n\n  {garden.paint(url, 'sky', bold=True)}\n")
    print(garden.dim("  This link is private: anyone with it can talk to your mishmish. Ctrl-C to stop."))
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(f"  {garden.paint('⚠', 'poppy')} Listening on {host}: other computers on your network can reach it.")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


LOCKED_PAGE = """<!doctype html><meta charset="utf-8"><title>mishmish</title>
<body style="font-family:system-ui;max-width:32rem;margin:4rem auto;padding:0 1rem;color:#3A2A26">
<h1>🌱 This garden is locked</h1><p>Open the private link printed in your terminal by
<code>mishmish dashboard</code>.</p></body>"""

PAGE = (Path(__file__).parent / "assets" / "dashboard.html").read_text(encoding="utf-8") \
    if (Path(__file__).parent / "assets" / "dashboard.html").is_file() else "<h1>dashboard.html is missing</h1>"
