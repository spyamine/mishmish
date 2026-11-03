"""`mishmish dashboard`: a small web page to see and tend your mishmish.

Standard library only (http.server). It listens on 127.0.0.1 by default and every request needs the secret
token from the link printed in the terminal, so other people (and other web pages open in your browser) can't
use it. Requests with an unexpected Host header are refused, which blocks DNS-rebinding tricks.

What it shows: the mishmish's growth, brain, channels and heartbeat; its memory files (editable); skills;
lessons and the hive; past conversations; and a chat box with Allow / Deny / Always buttons for
"ask before acting" requests.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .workspace import CONTEXT_FILES, Workspace

SESSION_ID = "dashboard"
CHANNEL = "dashboard"
EDITABLE_FILES = tuple(CONTEXT_FILES) + ("BOOTSTRAP.md",)
DAILY_NOTE_RE = re.compile(r"^memory/\d{4}-\d{2}-\d{2}\.md$")
MAX_BODY = 2_000_000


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
            if not waiter["event"].wait(timeout):
                return "no answer in time"
            return waiter["answer"] or safety.DENY
        finally:
            with self._lock:
                self._pending.pop(request.id, None)

    def pending(self) -> list[dict]:
        with self._lock:
            items = list(self._pending.values())
        return [{"id": w["request"].id, "headline": w["request"].headline(self.ws.name),
                 "detail": w["request"].detail, "always": w["request"].always_label} for w in items]

    def answer(self, request_id: str, answer: str) -> bool:
        from . import safety

        if answer not in (safety.ALLOW, safety.DENY, safety.ALWAYS):
            return False
        with self._lock:
            waiter = self._pending.get(request_id)
        if not waiter:
            return False
        waiter["answer"] = answer
        waiter["event"].set()
        return True


# ----------------------------------------------------------------------------- reading sessions
def _strip_experience(text: str) -> str:
    return re.sub(r"\n*<experience>.*?</experience>\s*$", "", text, flags=re.S).strip()


def render_session(messages: list[dict]) -> list[dict]:
    """Provider-native history (Claude or OpenAI style) → simple {role, text, tools} bubbles."""
    out: list[dict] = []
    for msg in messages:
        role = msg.get("role")
        if role not in ("user", "assistant"):
            continue
        content = msg.get("content")
        texts, used = [], []
        if isinstance(content, str):
            texts.append(content)
        elif isinstance(content, list):
            for block in content:
                kind = block.get("type") if isinstance(block, dict) else None
                if kind == "text" and block.get("text"):
                    texts.append(block["text"])
                elif kind == "tool_use":
                    used.append(block.get("name", "?"))
        for call in msg.get("tool_calls") or []:
            used.append((call.get("function") or {}).get("name", "?"))
        text = "\n".join(texts).strip()
        if role == "user":
            text = _strip_experience(text)
        if text or used:
            out.append({"role": role, "text": text, "tools": used})
    return out


# ----------------------------------------------------------------------------- the app
class DashboardApp:
    def __init__(self, ws: Workspace, agent=None, token: str | None = None):
        self.ws = ws
        self._agent = agent
        self._agent_error: str | None = None
        self.token = token or secrets.token_urlsafe(18)
        self.approvals = Approvals(ws)
        self.jobs: dict[str, dict] = {}
        self._jobs_lock = threading.Lock()
        self.allowed_hosts: set[str] = set()

    # ---------------------------------------------------------------- agent
    @property
    def agent(self):
        if self._agent is None and self._agent_error is None:
            try:
                from .agent import Agent

                self._agent = Agent(self.ws)
            except Exception as e:  # e.g. no API key yet
                self._agent_error = f"{type(e).__name__}: {e}"
        return self._agent

    # ---------------------------------------------------------------- views
    def overview(self) -> dict:
        from . import experience, skills
        from .channels.manager import channel_status
        from .heartbeat import checklist, describe
        from .safety import mode_for

        self.ws.reload()
        cfg = self.ws.config
        try:
            channels = channel_status(self.ws)
        except Exception:
            channels = {}
        return {
            "name": self.ws.name, "emoji": self.ws.emoji, "bootstrapping": self.ws.is_bootstrapping,
            "workspace": str(self.ws.root), "project": str(self.ws.project_root),
            "provider": cfg["provider"], "model": cfg.get("model") or "default",
            "safety": mode_for(self.ws, CHANNEL), "safety_default": mode_for(self.ws, None),
            "heartbeat": describe(self.ws), "heartbeat_enabled": bool(cfg["heartbeat"].get("enabled")),
            "heartbeat_has_checks": bool(checklist(self.ws)),
            "auto_recall": bool((cfg.get("experience") or {}).get("auto_recall", True)),
            "channels": channels, "growth": experience.xp(self.ws),
            "hive": str(experience.hive_root(self.ws)), "hive_lessons": len(experience.hive_lessons(self.ws)),
            "skills": len(skills.all_skills(self.ws)),
            "sessions": len(list(self.ws.sessions_dir.glob("*.json"))),
            "agent_error": self._agent_error,
        }

    def files(self) -> list[dict]:
        out = [{"name": n, "exists": (self.ws.root / n).is_file()} for n in EDITABLE_FILES
               if n != "BOOTSTRAP.md" or self.ws.is_bootstrapping]
        notes = sorted((self.ws.root / "memory").glob("*.md"), reverse=True)[:30]
        out += [{"name": f"memory/{p.name}", "exists": True} for p in notes]
        return out

    def _file_path(self, name: str) -> Path:
        if name not in EDITABLE_FILES and not DAILY_NOTE_RE.match(name or ""):
            raise PermissionError(f"{name!r} can't be opened from the dashboard.")
        return self.ws.root / name

    def read_file(self, name: str) -> dict:
        path = self._file_path(name)
        return {"name": name, "content": path.read_text(encoding="utf-8") if path.is_file() else ""}

    def save_file(self, name: str, content: str) -> dict:
        path = self._file_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return {"saved": name}

    def skills(self) -> list[dict]:
        from . import skills

        return [{"name": s.name, "description": s.description, "source": s.source, "files": s.files()}
                for s in skills.all_skills(self.ws)]

    def skill(self, name: str) -> dict:
        from . import skills

        s = skills.get(self.ws, name)
        return {"name": s.name, "source": s.source, "content": s.read(), "files": s.files(), "path": str(s.path)}

    def lessons(self, query: str = "") -> list[dict]:
        from . import experience

        uses = experience.stats(self.ws)["uses"]
        found = ([l for _, l in experience.search(self.ws, query, limit=50)] if query.strip()
                 else list(reversed(experience.all_lessons(self.ws))))
        return [l.as_dict(int(uses.get(l.id, 0))) for l in found]

    def sessions(self) -> list[dict]:
        items = []
        for path in sorted(self.ws.sessions_dir.glob("*.json"), key=lambda p: -p.stat().st_mtime):
            items.append({"id": path.stem, "updated": path.stat().st_mtime})
        return items

    def session(self, session_id: str) -> dict:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", session_id or ""):
            raise PermissionError("bad session id")
        path = self.ws.sessions_dir / f"{session_id}.json"
        from .agent import upgrade_session

        data = upgrade_session(json.loads(path.read_text()) if path.is_file() else {})
        active = data.get("active")
        entry = data["brains"].get(active) or {}
        if "messages" not in entry and "state" in entry:
            return {"id": session_id, "provider": active, "messages": [],
                    "note": "This conversation's history is kept by Codex, so it can't be shown here."}
        return {"id": session_id, "provider": active, "messages": render_session(entry.get("messages") or [])}

    # ---------------------------------------------------------------- actions
    def settings(self, body: dict) -> dict:
        from .safety import MODES

        updates: dict[str, Any] = {}
        if body.get("safety") in MODES:
            updates.setdefault("safety", {})["mode"] = body["safety"]
        if isinstance(body.get("heartbeat"), bool):
            updates["heartbeat"] = {"enabled": body["heartbeat"]}
        if isinstance(body.get("auto_recall"), bool):
            updates["experience"] = {"auto_recall": body["auto_recall"]}
        if updates:
            self.ws.save_config(updates)
        return self.overview()

    def chat(self, text: str) -> dict:
        text = (text or "").strip()
        if not text:
            raise ValueError("Empty message.")
        agent = self.agent
        if agent is None:
            raise RuntimeError(f"Your mishmish can't think yet ({self._agent_error}). Run `mishmish auth`.")
        job_id = uuid.uuid4().hex[:12]
        job = {"events": [], "done": False, "reply": None, "error": None}
        with self._jobs_lock:
            self.jobs[job_id] = job

        def on_event(event) -> None:
            data = dict(event.data)
            if "content" in data:
                data["content"] = str(data["content"])[:400]
            if "args" in data:
                data["args"] = json.dumps(data["args"], ensure_ascii=False)[:200]
            job["events"].append({"kind": event.kind, "data": data})

        def work() -> None:
            try:
                job["reply"] = agent.run(f"[dashboard] {text}", session_id=SESSION_ID, channel=CHANNEL,
                                         on_event=on_event, approver=self.approvals.approver)
            except Exception as e:
                job["error"] = f"{type(e).__name__}: {e}"
            finally:
                job["done"] = True

        threading.Thread(target=work, daemon=True, name=f"dashboard-chat-{job_id}").start()
        return {"job": job_id}

    def job(self, job_id: str, since: int = 0) -> dict:
        job = self.jobs.get(job_id)
        if job is None:
            raise KeyError(job_id)
        return {"events": job["events"][since:], "next": len(job["events"]), "done": job["done"],
                "reply": job["reply"], "error": job["error"], "approvals": self.approvals.pending()}

    # ---------------------------------------------------------------- routing
    def route(self, method: str, path: str, query: dict, body: dict) -> Any:
        from . import experience, skills

        q = lambda key, default="": (query.get(key) or [default])[0]  # noqa: E731
        if method == "GET":
            if path == "/api/overview":
                return self.overview()
            if path == "/api/files":
                return self.files()
            if path == "/api/file":
                return self.read_file(q("name"))
            if path == "/api/skills":
                return self.skills()
            if path == "/api/skill":
                return self.skill(q("name"))
            if path == "/api/lessons":
                return self.lessons(q("q"))
            if path == "/api/sessions":
                return self.sessions()
            if path == "/api/session":
                return self.session(q("id"))
            if path == "/api/approvals":
                return self.approvals.pending()
            if path.startswith("/api/chat/"):
                return self.job(path.rsplit("/", 1)[1], int(q("since", "0") or 0))
        if method == "POST":
            if path == "/api/file":
                return self.save_file(str(body.get("name", "")), str(body.get("content", "")))
            if path == "/api/settings":
                return self.settings(body)
            if path == "/api/chat":
                return self.chat(str(body.get("text", "")))
            if path == "/api/chat/new":
                if self.agent is not None:
                    self.agent.reset(SESSION_ID)
                return {"ok": True}
            if path.startswith("/api/approvals/"):
                return {"ok": self.approvals.answer(path.rsplit("/", 1)[1], str(body.get("answer", "")))}
            if path == "/api/skills":
                s = skills.create(self.ws, str(body.get("name", "")), str(body.get("description", "")),
                                  body.get("instructions") or None)
                return {"name": s.name}
            if path == "/api/skill":
                s = skills.get(self.ws, str(body.get("name", "")))
                if s.source != "own":
                    raise PermissionError("Hive skills are read-only here.")
                s.file.write_text(str(body.get("content", "")), encoding="utf-8")
                return {"saved": s.name}
            if path == "/api/skills/remove":
                skills.remove(self.ws, str(body.get("name", "")))
                return {"ok": True}
            if path == "/api/skills/share":
                return {"path": str(skills.share(self.ws, str(body.get("name", ""))))}
            if path == "/api/lessons":
                l = experience.record(self.ws, str(body.get("title", "")), str(body.get("lesson", "")),
                                      str(body.get("kind") or "tip"), body.get("tags"), bool(body.get("private")))
                return l.as_dict()
            if path == "/api/lessons/forget":
                experience.forget(self.ws, str(body.get("id", "")))
                return {"ok": True}
            if path == "/api/lessons/share":
                shared, skipped = experience.share(self.ws, body.get("ids") or None)
                return {"shared": shared, "skipped": skipped}
        raise KeyError(path)


# ----------------------------------------------------------------------------- HTTP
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
            if not url.path.startswith("/api/"):
                return self._send(404, {"error": "not found"})
            if not secrets.compare_digest(self.headers.get("X-Mishmish-Token") or "", app.token):
                return self._send(401, {"error": "missing or wrong token"})
            body: dict = {}
            if method == "POST":
                length = int(self.headers.get("Content-Length") or 0)
                if length > MAX_BODY:
                    return self._send(413, {"error": "too large"})
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                except json.JSONDecodeError:
                    return self._send(400, {"error": "bad JSON"})
            try:
                return self._send(200, app.route(method, url.path, query, body))
            except KeyError:
                return self._send(404, {"error": "not found"})
            except PermissionError as e:
                return self._send(403, {"error": str(e)})
            except Exception as e:
                return self._send(400, {"error": str(e) or type(e).__name__})

        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

    return Handler


def serve(app: DashboardApp, host: str = "127.0.0.1", port: int = 7766) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(app))
    real_port = server.server_address[1]
    names = {host, "127.0.0.1", "localhost", "[::1]"}
    app.allowed_hosts = {f"{n}:{real_port}" for n in names}
    return server


def run_dashboard(ws: Workspace, host: str = "127.0.0.1", port: int = 7766, open_browser: bool = True,
                  with_channels: bool = False) -> int:
    from . import garden

    app = DashboardApp(ws)
    try:
        server = serve(app, host, port)
    except OSError as e:
        print(f"✗ Can't listen on {host}:{port} ({e}). Try another port: mishmish dashboard --port 7777")
        return 1
    real_port = server.server_address[1]
    shown_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
    url = f"http://{shown_host}:{real_port}/?t={app.token}"

    if with_channels and app.agent is not None:
        from .channels.manager import MANAGER
        from .heartbeat import Heartbeat

        MANAGER.attach(app.agent)
        started = MANAGER.start_enabled()
        if ws.config["heartbeat"].get("enabled"):
            Heartbeat(app.agent).start()
            started.append("heartbeat")
        if started:
            print(garden.dim(f"  also running: {', '.join(started)}"))

    print(f"{ws.emoji} {ws.name}'s dashboard is open at:\n\n  {garden.paint(url, 'sky', bold=True)}\n")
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
