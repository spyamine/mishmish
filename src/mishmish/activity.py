"""What `mishmish serve` prints while it runs: which model is answering and what it is working on.

`Agent.watcher` calls an ActivityLog for everything a turn does. A server's output often ends up in a log file, so each
line is short, shows no hidden characters, hides what looks like a secret, and only ever shows a tool's main argument.
Your messages aren't printed, only who sent them. The brain's replies, commands, searches and tool errors are, because
they say what it is working on, and they can repeat your words. Hiding secrets here is best effort, not a guarantee, so
when the output isn't going to a live terminal, a command shows only its program and never its arguments.

While it runs, a status line shows the model, context, usage and the rest: kept at the bottom of a terminal, or printed
after each turn when the output goes to a file.
"""

from __future__ import annotations

import contextlib
import os
import re
import shlex
import shutil
import sys
import threading
import time
from typing import Any, Callable, Iterator

from . import garden, statusline
from .brain_cli import model_text
from .channels.manager import CHANNELS
from .safety import mode_for, printable

PREVIEW_CHARS = 100
LONG_PREVIEW_CHARS = 300  # for mishmish's own notes, which are worth reading whole
# Only this much is searched for secrets: more than is ever shown, and on a long text those searches could hold up the turn.
MAX_SCAN_CHARS = 1000
LONG_BLOB = "[long text with no spaces, not shown]"
TOOL_DETAIL_KEYS = ("command", "path", "file_path", "url", "query", "pattern", "channel", "files")
WHO_WIDTH = 13  # "telegram-1234"
DEFAULT_MODEL = "default model"
# Everything worth knowing about a mishmish nobody is chatting with. Your own /statusline choices shape the chat box.
SERVE_ITEMS = ["brain", "context", "usage", "spend", "next", "channels", "heartbeat", "safety", "project", "git"]
REDRAW_SECONDS = 1.0
# Programs whose second word says what they're doing, and is never a value. A list of known names, because no pattern can
# tell `git push` from `sshpass hunter2`.
SUBCOMMAND_PROGRAMS = {"apt", "brew", "bun", "cargo", "docker", "dotnet", "gh", "git", "go", "gradle", "helm", "kubectl", "make",
                       "mishmish", "mvn", "npm", "pip", "pip3", "pnpm", "poetry", "swift", "terraform", "uv", "xcodebuild", "yarn"}
SHELLS = {"bash", "sh", "zsh"}

_SECRET_WORD = r"[\w-]*(?:token|secret|password|passwd|api[_-]?key)[\w-]*"
_SECRETS = (
    re.compile(r"\b(?:sk|rk|pk)-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bxox[a-z]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{30,}"),  # a Telegram bot token
)
# A whole value: quoted parts, unquoted parts and escapes, however they are joined. A quote with no end hides the rest:
# better too much than half a password.
_VALUE = r"""(?:"(?:[^"\\]|\\.)*"?|'[^']*'?|[^\s"']+)+"""
_KEEP_FIRST = (  # the first group stays, so the line still says what ran
    re.compile(r"(?i)\b(bearer\s+)\S+"),
    re.compile(r"""(?i)\b((?:authorization|cookie)["']?\s*[:=]\s*["']?)[^"']+"""),  # the whole value, whatever its scheme
    # https://user:password@host, redis://:password@host, https://token@host. To the last @ before the path, whatever the
    # password holds. An address like https://host?by=a@b loses its host too, and that's the safe way round.
    re.compile(r"(://)[^/\s]*(?=@)"),
    re.compile(rf"""(?<![\w-])(-u\s*|--user[= ]+)(?=["']?[^\s:"']*:){_VALUE}"""),  # curl -u user:password
    re.compile(rf"(?i)((?<![\w-])--?{_SECRET_WORD}[= ]+|\b{_SECRET_WORD}[\"']?\s*[=:]\s*){_VALUE}"),
)


def preview(value: Any, limit: int = PREVIEW_CHARS) -> str:
    """One short line that is safe to print: secrets are hidden first, so cutting the text can't leave half of one."""
    text = ", ".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value)
    text = " ".join(text.split())
    if len(text) > MAX_SCAN_CHARS:
        # The cut word goes too: half a secret no longer looks like one, but it still is. With no space to cut back to,
        # nothing here can tell which part of it is safe to keep, so none of it is shown.
        text = text[:MAX_SCAN_CHARS].rpartition(" ")[0] or LONG_BLOB
    for pattern in _SECRETS:
        text = pattern.sub("[hidden]", text)
    for pattern in _KEEP_FIRST:
        text = pattern.sub(r"\1[hidden]", text)
    text = printable(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def session_label(session_id: str) -> str:
    """`telegram-123456789` becomes `telegram-6789`: short, and still tells two chats apart."""
    match = re.fullmatch(r"([a-z_]+)-(-?\d+)", session_id)
    return f"{match[1]}-{match[2][-4:]}" if match else session_id


def _sender(text: str) -> str:
    """Who a message is from, read from its `[Telegram, private chat] Sam (id 42): ...` opening. Never any of the message."""
    match = re.match(r"\[[^\]\n]*\]\s*([^\n]{1,60}?) \(id -?\d+\):", text)
    name = preview(match[1], 40) if match else ""
    return f"from {name}" if name else ""


def short_command(command: Any) -> str:
    """What a command runs, without its arguments: `mysql -phunter2 db` is `mysql`, `git push origin main` is `git push`."""
    try:
        words = list(command) if isinstance(command, (list, tuple)) else shlex.split(str(command)[:MAX_SCAN_CHARS])
    except ValueError:  # e.g. a quote with no end
        return "a command"
    while words and re.match(r"\w+=", str(words[0])):  # TOKEN=abc mysql
        words.pop(0)
    program = str(words[0]).rsplit("/", 1)[-1] if words else ""
    if not re.fullmatch(r"[\w.+-]{1,40}", program):
        return "a command"
    if program in SHELLS and len(words) > 2 and words[1] in ("-c", "-lc"):  # how Codex runs everything
        return short_command(words[2])
    second = str(words[1]) if len(words) > 1 else ""
    return f"{program} {second}" if program in SUBCOMMAND_PROGRAMS and re.fullmatch(r"[a-z][a-z-]{0,30}", second) else program


def _tool_detail(args: Any, short_commands: bool = False) -> str:
    """Only the argument that says what the tool is doing. Anything else could hold a value you pasted."""
    if isinstance(args, dict):
        for key in TOOL_DETAIL_KEYS:
            if args.get(key):
                return short_command(args[key]) if short_commands and key == "command" else preview(args[key])
    return ""


def _duration(seconds: float) -> str:
    seconds = round(seconds)
    return f"{seconds}s" if seconds < 60 else f"{seconds // 60}m {seconds % 60:02d}s"


class ActivityLog:
    """Use as `agent.watcher`. Turns run at the same time in different threads, so each line is written in one piece."""

    def __init__(self, write: Callable[[str], None] | None = None, clock: Callable[[], float] = time.monotonic,
                 short_commands: bool = False):
        self._write = write or self._write_stdout
        self._clock = clock
        self.short_commands = short_commands  # on for output that may be kept: see the top of this file
        self.after_turn: Callable[[], None] | None = None
        self.models: dict[str, str] = {}  # brain -> the model it last said it uses
        self._lock = threading.Lock()
        self._turns: dict[str, dict] = {}

    def _write_stdout(self, line: str) -> None:
        with self._lock:
            try:
                sys.stdout.write(line + "\n")
            except UnicodeEncodeError:  # e.g. a Windows console that has no flowers
                encoding = sys.stdout.encoding or "ascii"
                sys.stdout.write(line.encode(encoding, "replace").decode(encoding) + "\n")
            sys.stdout.flush()

    def say(self, who: str, text: str) -> None:
        stamp = garden.dim(time.strftime("%H:%M:%S"))
        self._write(f"{stamp}  {garden.paint(f'{who:<{WHO_WIDTH}}', 'sky')}  {text}")

    def __call__(self, session_id: str, event) -> None:
        handler = getattr(self, f"_on_{event.kind}", None)
        if handler:
            turn = self._turns.setdefault(session_id, self._new_turn())
            handler(session_label(session_id), session_id, turn, event.data)

    def _new_turn(self) -> dict:
        return {"started": self._clock(), "channel": "", "tools": 0, "brain": "", "model": "", "last_text": ""}

    def _on_turn_start(self, who: str, session_id: str, turn: dict, data: dict) -> None:
        turn.update(self._new_turn(), channel=data.get("channel", ""))
        if turn["channel"] == "heartbeat":
            text = "scheduled check-in"
        else:
            text = preview(data.get("doing") or " ".join(f"message {_sender(data.get('text', ''))}".split()))
        self.say(who, f"{garden.paint('›', 'marigold')} {text}")

    def _on_model(self, who: str, session_id: str, turn: dict, data: dict) -> None:
        brain, model = data.get("brain") or turn["brain"], preview(data.get("model") or DEFAULT_MODEL)
        if model != DEFAULT_MODEL:
            self.models[brain] = model
        if (brain, model) != (turn["brain"], turn["model"]):  # a retry on the same model isn't news
            turn.update(brain=brain, model=model)
            self.say(who, f"🧠 {garden.paint(f'{brain} · {model}', 'sky', bold=True)}")

    def _on_tool_call(self, who: str, session_id: str, turn: dict, data: dict) -> None:
        turn["tools"] += 1
        name = str(data.get("name") or "tool")
        verb, glyph, color = garden.tool_verb(name.lower())  # Claude Code calls it `Bash`
        detail = _tool_detail(data.get("args"), self.short_commands)
        self.say(who, f"{garden.paint(glyph, color)} {verb} · {preview(name, 40)}" + (f"  {garden.dim(detail)}" if detail else ""))

    def _on_tool_result(self, who: str, session_id: str, turn: dict, data: dict) -> None:
        if data.get("is_error"):
            name = preview(data.get("name") or "tool", 40)
            self.say(who, f"{garden.paint('✗', 'poppy')} {name} failed: {garden.dim(preview(data.get('content', '')))}")

    def _on_text(self, who: str, session_id: str, turn: dict, data: dict) -> None:
        text = str(data.get("text") or "")
        if text and not data.get("final"):  # the final text is shown when the turn ends
            turn["last_text"] = text
            self.say(who, f"💬 {preview(text)}")

    def _on_brain(self, who: str, session_id: str, turn: dict, data: dict) -> None:
        self.say(who, preview(data.get("text", ""), LONG_PREVIEW_CHARS))

    def _on_steer(self, who: str, session_id: str, turn: dict, data: dict) -> None:
        self.say(who, " ".join(f"{garden.paint('↪', 'sky')} read a new message {_sender(data.get('text', ''))}".split()))

    def _on_waiting(self, who: str, session_id: str, turn: dict, data: dict) -> None:
        self.say(who, f"✋ {preview(data.get('text', ''), LONG_PREVIEW_CHARS)}: waiting for your answer")

    def _on_answered(self, who: str, session_id: str, turn: dict, data: dict) -> None:
        self.say(who, f"✋ your answer: {preview(data.get('answer', ''))}")

    def _on_failure(self, who: str, session_id: str, turn: dict, data: dict) -> None:
        brain, kind = data.get("brain") or turn["brain"], data.get("failure") or "unknown"
        self.say(who, f"🥀 {brain} failed ({kind}): {garden.dim(preview(data.get('text', '')))}")
        turn["model"] = ""  # whatever answers next is worth naming, even if it's the same model again

    def _on_turn_end(self, who: str, session_id: str, turn: dict, data: dict) -> None:
        self._turns.pop(session_id, None)
        spent = _duration(self._clock() - turn["started"])
        if self.after_turn:
            self.after_turn()
        if data.get("error"):
            self.say(who, f"🥀 stopped after {spent}: {preview(data['error'])}")
            return
        tools = turn["tools"]
        summary = f"done in {spent}" + (f" · {tools} tool{'s' if tools != 1 else ''}" if tools else "")
        reply = str(data.get("reply") or "")
        # A check-in reports through the heartbeat's own line, and a reply shown a moment ago needn't appear twice.
        shown = "" if turn["channel"] == "heartbeat" or not reply or reply == turn["last_text"] else f"  {garden.dim(preview(reply))}"
        self.say(who, f"{garden.paint('✿', 'leaf')} {summary}{shown}")


# ----------------------------------------------------------------------------- the status line
def serving_bar(ws, activity: ActivityLog) -> statusline.StatusBar:
    """The chat's status line, with everything on, and two pieces that mean something else when nobody is at the terminal."""

    def items(ws) -> list[str]:
        return [*SERVE_ITEMS, *(name for name in statusline.settings(ws)["items"] if name not in SERVE_ITEMS and name != "time")]

    def piece_brain(ws, spec):
        real = activity.models.get(spec.label) if spec else None
        if real and model_text(ws, spec) == DEFAULT_MODEL:  # it told us what "default" means, on its last turn
            return f"{spec.label} · {real}", "sky"
        return statusline.piece_brain(ws, spec)

    def piece_safety(ws, spec):
        """Each channel has its own mode here. The chat's piece reads the terminal's, which nothing here uses."""
        names = [name for name in CHANNELS if ws.config[name].get("enabled")]
        names += ["heartbeat"] if ws.config["heartbeat"].get("enabled") else []
        modes = {name: mode_for(ws, name) for name in names}
        if not modes:
            return None
        color = "leaf" if set(modes.values()) == {"free"} else "marigold"
        if len(set(modes.values())) == 1:
            return f"safety: {next(iter(modes.values()))}", color
        return "safety: " + ", ".join(f"{name} {mode}" for name, mode in modes.items()), color

    return statusline.StatusBar(ws, items=items, pieces={"brain": piece_brain, "safety": piece_safety})


class StatusScreen:
    """Stands in for stdout, so anything printed by any thread lands above the status line and never on top of it."""

    def __init__(self, stream, rows: Callable[[int], list[str]]):
        self.stream = stream
        self.rows = rows
        self._lock = threading.RLock()
        self._partial = ""  # print() sends the text and its line ending separately
        self._drawn: list[str] = []

    def _put(self, text: str) -> None:
        try:
            self.stream.write(text)
        except UnicodeEncodeError:  # e.g. a Windows console that has no flowers
            encoding = getattr(self.stream, "encoding", None) or "ascii"
            self.stream.write(text.encode(encoding, "replace").decode(encoding))

    def _erase(self) -> None:
        if self._drawn:
            self._put("\r\033[K" + "\033[1A\033[K" * (len(self._drawn) - 1))
            self._drawn = []

    def _draw(self) -> None:
        columns = shutil.get_terminal_size((80, 24)).columns
        self._drawn = self.rows(columns - 1)  # the last column would wrap on some terminals
        self._put("\n".join(self._drawn))

    def write(self, text: str) -> int:
        with self._lock:
            self._partial += text
            if "\n" in self._partial:
                complete, _, self._partial = self._partial.rpartition("\n")
                self._erase()
                self._put(complete + "\n")
                self._draw()
                self.stream.flush()
        return len(text)

    def redraw(self) -> None:
        with self._lock:
            self._erase()
            self._draw()
            self.stream.flush()

    def close(self) -> None:
        with self._lock:
            self._erase()
            self.stream.flush()

    def flush(self) -> None:
        with self._lock:
            self.stream.flush()

    def __getattr__(self, name: str):
        return getattr(self.stream, name)  # isatty, encoding and so on


def is_live_terminal(stream) -> bool:
    return bool(getattr(stream, "isatty", lambda: False)()) and os.environ.get("TERM") != "dumb"


@contextlib.contextmanager
def showing_status(bar: statusline.StatusBar, activity: ActivityLog) -> Iterator[None]:
    """Keep the status line at the bottom of a terminal. Output going to a file can't, so it gets one line after each turn."""
    real_stdout = sys.stdout
    bar.start()
    if not is_live_terminal(real_stdout):
        def print_status() -> None:  # not in the turn's thread: its reply hasn't been sent yet
            bar.refresh()
            text = statusline.SEPARATOR.join(text for text, _ in bar.parts())
            if text and statusline.settings(bar.ws)["enabled"]:
                activity.say("status", text)

        activity.after_turn = lambda: threading.Thread(target=print_status, daemon=True, name="mishmish-status").start()
        try:
            yield
        finally:
            bar.stop()
        return
    screen = StatusScreen(real_stdout, bar.rows)
    done = threading.Event()

    def keep_drawing() -> None:
        while not done.wait(REDRAW_SECONDS):
            with contextlib.suppress(Exception):  # the status line must never take the mishmish down
                screen.redraw()

    sys.stdout = screen
    screen.redraw()
    threading.Thread(target=keep_drawing, daemon=True, name="mishmish-status").start()
    try:
        yield
    finally:
        done.set()
        bar.stop()
        sys.stdout = real_stdout
        screen.close()
