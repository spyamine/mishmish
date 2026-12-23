"""Chat with your mishmish in the terminal, with the flower spinner and garden talk."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import getpass
import json
import queue
import sys
import threading
import time

from prompt_toolkit import PromptSession
from prompt_toolkit.application import get_app, run_in_terminal
from prompt_toolkit.completion import Completer, Completion, DummyCompleter
from prompt_toolkit.filters import Condition, has_completions, has_selection
from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.key_binding.bindings.named_commands import get_by_name
from prompt_toolkit.layout import Dimension, HSplit
from prompt_toolkit.layout.containers import VerticalAlign
from prompt_toolkit.patch_stdout import patch_stdout
from prompt_toolkit.styles import Style
from prompt_toolkit.utils import get_cwidth

from .. import garden, mission_view, quota_refresh, safety, tools
from ..agent import Agent, Event
from ..help import topic as help_topic
from ..narrate import describe, exact_command
from ..statusline import StatusBar, fit_cells

WAKE_UP_MESSAGE = "(You have just been brought to life for the first time. Follow BOOTSTRAP.md.)"
SESSION = "terminal"
ANSWERS = {"", "y", "yes", "n", "no", "a", "always", *safety.SHELL_OK_WORDS, *map(str, range(1, 10))}
CELEBRATE_AFTER = 8.0  # seconds: longer turns end with a little "in full bloom" line
BOX_LINES = 10  # the writing area grows to this and then scrolls, so a long paste can't hide what's running
ECHO_LINES = 12  # what stays in the scrollback of a long message once sent; the brain gets all of it

_CHAT_COMMANDS = {
    "/alias": "Manage names for opening mishmish",
    "/permissions": "Show project permissions",
    "/permissions assistant": "Read only",
    "/permissions developer": "Trust project edits, tests, builds and commits",
    "/permissions autonomous": "Also trust standard dependency installs",
    "/permissions legacy": "Restore previous provider settings",
    "/doctor": "Check project permissions and brains",
    "/brain use": "Switch to an account, optionally followed by a task",
    "/brain best": "Select the account with the most allowance",
    "/brain": "Show or change the active brain",
    "/brain refresh": "Refresh subscription quotas",
    "/brain usage": "Show subscription quotas",
    "/commands": "Control whether tool commands are shown",
    "/delegate": "Start or manage a tracked coding job",
    "/exit": "Quit the chat",
    "/heartbeat": "Run a heartbeat check",
    "/help": "Show chat help or a help topic",
    "/history": "List saved chats",
    "/knowledge": "See, correct or forget what mishmish knows, and who can read it",
    "/knowledge review": "See what waits for you to look at",
    "/knowledge discover": "Look around the project and propose notes on it",
    "/learn history": "Review earlier chats for lessons",
    "/learning": "Control what mishmish learns and reports",
    "/legume": "Show or change the local model",
    "/mission": "Follow, approve, start, pause or resume a mission",
    "/new": "Save this chat and start a fresh one",
    "/resume": "Continue a saved chat by number",
    "/status": "Show brain, channel and heartbeat status",
    "/statusline": "Customize the line below the composer",
    "/stop": "Stop the current run",
    "/voice": "Speak instead of typing or change voice settings",
    "/watch": "Follow, approve, pause or run your scheduled checks",
    "/whatsnew": "Show recent changes",
}


def _command_prefix(document) -> str:
    text = document.text
    if document.is_cursor_at_the_end and text.startswith("/") and "\n" not in text:
        return text
    return ""


class _ChatCompleter(Completer):
    def get_completions(self, document, complete_event):
        prefix = _command_prefix(document)
        if prefix:
            for command, description in _CHAT_COMMANDS.items():
                if command.startswith(prefix):
                    yield Completion(command, start_position=-len(prefix), display_meta=description)


_CHAT_COMPLETER = _ChatCompleter()
_COMMAND_INPUT = Condition(lambda: bool(_command_prefix(get_app().current_buffer.document)))
_BACKSPACE = get_by_name("backward-delete-char").handler


def _short(value, limit: int = 120) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = text.replace("\n", " ⏎ ")
    return text if len(text) <= limit else text[: limit - 1] + "…"


_CHAT_KEYS = KeyBindings()


# Not Ctrl-J: Enter pressed while the box isn't up arrives as the same character, and has to send.
@_CHAT_KEYS.add("escape", "enter")
def _new_line(event) -> None:
    event.current_buffer.insert_text("\n")


# Typing "/" in an empty box opens the command list right away, whatever the terminal does with the typing hook.
@_CHAT_KEYS.add("/", filter=~has_selection)
def _open_commands(event) -> None:
    buffer = event.current_buffer
    first = not buffer.text
    buffer.insert_text("/")
    if first and buffer.document.is_cursor_at_the_end:
        buffer.start_completion(select_first=False)


@_CHAT_KEYS.add("escape", filter=has_completions)
def _dismiss_commands(event) -> None:
    event.current_buffer.cancel_completion()


@_CHAT_KEYS.add("backspace", filter=_COMMAND_INPUT & ~has_selection, save_before=lambda event: not event.is_repeat)
def _widen_command_matches(event) -> None:
    buffer = event.current_buffer
    _BACKSPACE(event)
    if buffer.complete_while_typing():
        buffer.start_completion()


class _Live:
    """The writing area at the bottom of the chat (the main thread), with the run printing above it (a worker thread).

    Not input(), because to input() a pasted newline is the same as pressing Enter: each line would be sent on its own.
    prompt_toolkit asks the terminal to mark pastes, so pasted lines stay in the box until you press Enter, on every
    Python build. It also keeps the box below whatever is printed, as long as _chat() runs inside patch_stdout.
    """

    def __init__(self, session: PromptSession | None = None) -> None:
        self._session = session
        self.status: _Status | None = None  # the run in progress, if any
        self.asking = False  # a question is waiting for your answer
        self.listening = False  # /voice is recording: Enter stops it
        self.bar: StatusBar | None = None
        self.delegate_attention = ""

    @property
    def session(self) -> PromptSession:
        if self._session is None:  # not earlier: it needs a real terminal
            self._session = PromptSession()
        return self._session

    def _top(self):
        return ANSI(_you_prompt())

    def _bottom(self):
        width = self.session.app.output.get_size().columns - 1
        status = self.status
        color = "ink"
        if self.listening:
            hint, color = "Listening · Enter to finish", "poppy"
        elif self.asking:
            hint, color = "Waiting for your answer", "marigold"
        elif status:
            hint = status.line(width - 2)
        elif self.delegate_attention:
            hint, color = self.delegate_attention, "marigold"
        else:
            hint = "/ for commands"
        line = self.bar.line(width) if self.bar else ""
        hint = "  " + garden.paint(fit_cells(hint, width - 2), color) if width > 2 else ""
        return ANSI((line + "\n" if line else "") + hint)

    def read(self) -> str:
        session = self.session
        if isinstance(session.layout.container, HSplit):
            # Let the terminal reflow text against its bottom edge on resize.
            session.layout.container.align = VerticalAlign.BOTTOM
        session.layout.current_window.height = Dimension(max=BOX_LINES)
        session.app.erase_when_done = True
        text = session.prompt(
            self._top, bottom_toolbar=self._bottom, key_bindings=_CHAT_KEYS, refresh_interval=0.25, enable_suspend=True,
            completer=DummyCompleter() if self.listening else _CHAT_COMPLETER,
            complete_while_typing=False if self.listening else _COMMAND_INPUT, reserve_space_for_menu=12,
            prompt_continuation=lambda width, line, wrap: " " * width,
            style=Style.from_dict({"bottom-toolbar": "noreverse", "bottom-toolbar.text": "noreverse"}),
        )
        self._echo(text)
        return text

    def _echo(self, text: str) -> None:
        """The box empties when you send, so what you said goes into the conversation above it."""
        lines = text.strip().split("\n")
        if not lines[0]:
            return
        shown = lines[:ECHO_LINES] + ([garden.dim(f"… {len(lines) - ECHO_LINES} more lines")] if len(lines) > ECHO_LINES else [])
        self.out(_you_prompt() + "\n      ".join(shown))

    def out(self, text: str = "") -> None:
        sys.stdout.write(text + "\n")  # one write: lines from different threads can't interleave
        sys.stdout.flush()

    def secret(self, prompt: str) -> str:  # called from the run's thread
        """getpass needs the terminal to itself, or the box would swallow what you type: the box steps aside."""
        async def ask() -> str:
            return await run_in_terminal(lambda: getpass.getpass(prompt), in_executor=True)

        while True:
            app = self.session.app
            if app.is_running:
                try:
                    return asyncio.run_coroutine_threadsafe(ask(), app.loop).result()
                except (RuntimeError, AttributeError, concurrent.futures.CancelledError):
                    pass  # you pressed Enter just then, which closes the box for a moment: ask at the next one
            time.sleep(0.05)


class _Status:
    """Activity shown below the editor while a turn or delegated worker runs."""

    def __init__(self, live: _Live, mood: str = "working") -> None:
        self.live, self.mood, self._started = live, mood, 0.0
        self.route: Event | None = None
        self.worker: tuple[str, float] | None = None

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self._started if self._started else 0.0

    def start(self) -> "_Status":
        self._started = time.monotonic()
        self.live.status = self
        return self

    def stop(self) -> None:
        if self.live.status is self:
            self.live.status = None
            if self.live.bar:
                self.live.bar.request_refresh(quota=True)

    def set_mood(self, mood: str) -> None:
        self.mood = mood

    def delegation(self, data: dict) -> None:
        worker, state = data["worker"], data["state"]
        if state == "running":
            self.worker = worker, time.monotonic()
        else:
            self.worker = None
            if state in {"waiting for quota", "interrupted"}:
                task = data.get("task")
                self.live.delegate_attention = f"{worker} · {state}" + (f" · /delegate status {task}" if task else "")

    def line(self, width: int) -> str:
        worker = self.worker
        elapsed = int(time.monotonic() - worker[1] if worker else self.elapsed)
        minutes, seconds = divmod(elapsed, 60)
        duration = f"{minutes}m {seconds}s" if minutes else f"{seconds}s"
        action = "Waking" if self.mood == "waking" else "Working"
        glyph = garden.SPINNER_FRAMES[int(self.elapsed * 4) % len(garden.SPINNER_FRAMES)]
        detail = f"Delegated to {worker[0]} · running {duration}" if worker else f"{glyph} {action} {duration}"
        short = f"{worker[0]} · {duration}" if worker else f"{action} {duration}"
        suffix = " · /stop"
        if get_cwidth(detail + suffix) <= width:
            return detail + suffix
        if width <= len(suffix):
            return fit_cells(short, width)
        return fit_cells(short, width - len(suffix)) + suffix

    def print_above(self, line: str) -> None:
        self.live.out(line)

    @contextlib.contextmanager
    def paused(self):
        yield


class _Questions:
    """Answers to "Allow? y/n/a" come from the same prompt you type notes into: the next line you enter is the answer."""

    def __init__(self, live: _Live) -> None:
        self.live, self._lock, self._waiting = live, threading.Lock(), None

    def ask(self, prompt: str) -> str:  # called from the run's thread
        waiting = queue.Queue()
        with self._lock:
            self._waiting = waiting
        self.live.asking = True
        self.live.out(prompt.rstrip())
        try:
            return waiting.get()
        finally:
            self.live.asking = False
            with self._lock:
                self._waiting = None

    def offer(self, line: str) -> bool:  # called from the typing thread; True = that line was an answer
        with self._lock:
            waiting = self._waiting
        if waiting is None or line.strip().lower() not in ANSWERS:  # anything else is a note for the run
            return False
        waiting.put(line)
        return True


def _mishmish_prefix(agent: Agent) -> str:
    ws = agent.ws
    return garden.paint(f"{ws.emoji} {ws.name} ›", "sky", bold=True)


def _you_prompt() -> str:
    return garden.bold("you ›") + " "


def _is_refusal(content: str) -> bool:
    """Approval refusals are already shown by the prompt: don't show them again as an error."""
    return content.startswith(("Your human did not approve", "Nobody can approve"))


def _pick(request, ask) -> str:
    """Pick one of several answers by number. Anything else leaves things as they are."""
    from .. import safety

    for i, (_, label) in enumerate(request.choices, 1):
        print(f"     {i}) {label}")
    try:
        answer = (ask or input)("  Which one? (Enter for none) › ").strip()
    except (EOFError, KeyboardInterrupt):
        return safety.DENY
    if answer.isdigit() and 1 <= int(answer) <= len(request.choices):
        return request.choices[int(answer) - 1][0]
    return safety.DENY


def commands_setting(ws, text: str) -> str:
    """`/commands [on|off]`: whether each step in the chat also shows the exact command."""
    word = text.partition(" ")[2].strip().lower()
    if word and word not in ("on", "off"):
        return "  Say /commands on or /commands off."
    if word:
        ws.save_config({"chat": {"show_commands": word == "on"}})
    if ws.shows_commands:
        return "  Commands are showing next to each step. /commands off hides them."
    return "  Commands are hidden. /commands on shows them next to each step."


def learning_setting(ws, text: str) -> str:
    """`/learning [verbose|quiet|off]`: how much you hear about what it learns about you and the work."""
    from .. import learning

    word = text.partition(" ")[2].strip().lower()
    if word:
        try:
            learning.set_mode(ws, word)
        except ValueError:
            return "  Say /learning verbose, /learning quiet or /learning off."
    now = learning.mode(ws)
    meaning = {"verbose": "I tell you what I learn, and when I use it.", "quiet": "I learn and use it without a word.",
               "off": "I don't learn from our chats."}[now]
    return f"  Learning is {now}: {meaning} Change it with /learning verbose, quiet or off."


def listen(ws, live: "_Live | None", read=None, say=None) -> str | None:
    """`/voice`: get voice ready (saying so the first time), record until Enter, show what was heard and return it."""
    from .. import voice

    say = say or (live.out if live else print)
    read = read or (live.read if live else input)
    recorder = None
    try:
        if not voice.is_ready():
            voice.prepare(lambda line: say(garden.dim(line)), ws)  # before you speak, so you don't wait after
        recorder = voice.Recorder().start()
    except Exception as e:  # voice going wrong must never close the chat
        say(f"  {garden.paint('🥀', 'poppy')} {e if isinstance(e, voice.VoiceError) else f'{type(e).__name__}: {e}'}")
        return None
    say(f"  {garden.paint('🎙', 'poppy')} {garden.bold('Listening')} {garden.dim(f'on {recorder.device}' if recorder.device else '')}"
        f"{garden.dim(': speak, then press Enter (Ctrl-C cancels)')}")
    if live:
        live.listening = True
    try:
        read()
    except (KeyboardInterrupt, EOFError):
        recorder.cancel()
        say(garden.dim("  (cancelled: nothing was sent)"))
        return None
    finally:
        if live:
            live.listening = False
    try:
        path = recorder.stop()
        say(garden.dim("  ✍ writing down what you said…"))
        heard = voice.transcribe(path, ws, say=lambda line: say(garden.dim(line)))
    except Exception as e:
        say(f"  {garden.paint('🥀', 'poppy')} {e if isinstance(e, voice.VoiceError) else f'{type(e).__name__}: {e}'}")
        return None
    finally:
        recorder.discard()
    if not heard.text:
        say(f"  {garden.paint('🎙', 'poppy')} I couldn't make out any words. Try /voice again.")
        return None
    say(f"  {garden.paint('🎙', 'poppy')} {garden.bold('heard:')} {heard.text}")
    return heard.text


def terminal_approver(agent: Agent, spinner: "garden.Spinner", ask=None):
    """Ask before acting in the terminal and accept 'ok' for this turn's shell commands."""

    def approve(request: "safety.ApprovalRequest") -> str:
        with spinner.paused():
            print(f"\n  {garden.paint('✋', 'marigold')} {garden.bold(request.headline(agent.ws.name))}")
            print(f"     {garden.bold(safety.printable(request.detail))}")
            if request.choices:
                return _pick(request, ask)
            question = "  Allow? [y]es · [n]o"
            if request.tool == "bash":
                question += " · [ok] shell for this task"
            if request.offer_always:
                question += f" · [a]lways allow {request.always_label}"
            while True:
                try:
                    answer = (ask or input)(f"{question} › ").strip().lower()
                except (EOFError, KeyboardInterrupt):
                    answer = "n"
                if request.tool == "bash" and answer in safety.SHELL_OK_WORDS:
                    return safety.ALLOW_SHELL_TURN
                if answer in ("y", "yes"):
                    return safety.ALLOW
                if answer in ("a", "always") and request.offer_always:
                    print(garden.dim(f"  ♾️  saved: {safety.describe_rule(request.rule)} (see `mishmish rules`)"))
                    return safety.ALWAYS
                if answer in ("n", "no", ""):
                    print(garden.dim("  🚫 not allowed: the mishmish will explain or find another way"))
                    return safety.DENY
                print(garden.dim("  Please answer y, n or a."))

    return safety.shell_approval_for_turn(approve)


def _turn(agent: Agent, text: str, mood: str = "working", live: _Live | None = None,
          questions: _Questions | None = None, program: str | None = None, mission: bool = False) -> None:
    """Run one turn, or with `program`, hand it to that helper. With `live` it runs beside the prompt, so you can keep typing."""
    status = _Status(live, mood).start() if live else None
    spinner = status or garden.Spinner(mood).start()
    say = live.out if live else print

    def on_status(event: Event) -> None:
        if status is None:
            return
        if event.kind == "routing":
            status.route = event
            if live.bar:
                live.bar.request_refresh()
        elif event.kind == "delegation":
            status.delegation(event.data)

    def on_event(event: Event) -> None:
        if event.kind == "tool_call":
            name, args = event.data["name"], event.data.get("args")
            verb, glyph, color = garden.tool_verb(name)
            # Output going to a file may be kept, so a command's arguments never go there, whatever the setting says.
            command = exact_command(name, args) if agent.ws.shows_commands and garden.is_live_terminal(sys.stdout) else ""
            spinner.set_mood("working")
            spinner.print_above(f"  {garden.paint(glyph, color)} {garden.dim(f'{verb:<26}')} {describe(name, args)}"
                                + (f"  {garden.dim('$ ' + command)}" if command else ""))
        elif event.kind == "tool_result" and event.data.get("is_error") and not _is_refusal(event.data["content"]):
            label = garden.paint(f"{garden.pun('oops'):<26}", "poppy")
            spinner.print_above(f"  {garden.paint('✗', 'poppy')} {label} {garden.dim(_short(event.data['content']))}")
        elif event.kind == "text" and event.data.get("text"):
            spinner.print_above(f"\n{_mishmish_prefix(agent)} {event.data['text']}\n")
        elif event.kind == "brain":
            spinner.print_above(f"  {garden.dim(event.data['text'])}")
        elif event.kind == "steer":
            spinner.print_above(f"  {garden.paint('↪', 'sky')} {garden.dim('read your note: ' + _short(event.data['text'], 80))}")

    started = time.monotonic()
    try:
        approver = terminal_approver(agent, spinner, ask=questions.ask if questions else None)
        if program:
            run = agent.mission_command if mission else agent.delegate_command
            reply = run(program, text, SESSION, "terminal", on_event, approver, on_status=on_status)
            if reply:
                spinner.print_above(f"\n{_mishmish_prefix(agent)} {reply}\n")
        else:
            agent.run(text, session_id=SESSION, channel="terminal", on_event=on_event, approver=approver, on_status=on_status)
        _start_new_channels(agent)
    except KeyboardInterrupt:
        spinner.stop()
        say(garden.dim("  (interrupted: the garden will wait)"))
        return
    except Exception as e:  # API/network errors shouldn't kill the REPL
        spinner.stop()
        say(f"  {garden.paint('✗', 'poppy')} {garden.paint(garden.pun('oops'), 'poppy', bold=True)} "
            f"{type(e).__name__}: {e}")
        return
    spinner.stop()
    elapsed = time.monotonic() - started
    outcome = getattr(agent, "last_turns", {}).get(SESSION, {})
    if elapsed >= CELEBRATE_AFTER and not outcome.get("failed") and outcome.get("started", True):
        say(f"  {garden.paint('❁', 'sunflower')} {garden.paint(garden.pun('done'), 'leaf', bold=True)} "
            f"{garden.dim(f'· done in {int(elapsed)}s')}\n")


def _start_new_channels(agent: Agent) -> None:
    """Start channels the mishmish enabled during the turn (possibly from another process, e.g. Codex's MCP)."""
    from .manager import MANAGER

    if MANAGER.agent is agent:
        agent.ws.reload()
        MANAGER.start_enabled()


def _show_beat(agent: Agent, result, quiet_ok: bool = True) -> None:
    what = result.title or "heartbeat"
    if result.outcome == "unhealthy":
        sent = f" · sent via {', '.join(result.delivered_to)}" if result.delivered_to else ""
        print(f"\n  {garden.paint('❀', 'sunflower')} {garden.dim(what + sent)}\n"
              f"{_mishmish_prefix(agent)} {result.message}\n")
    elif result.outcome == "unknown":
        print(f"\n  {garden.paint('✗', 'poppy')} {garden.dim(f'{what} could not be checked: {result.message}')}")
    elif result.title and result.outcome == "healthy":
        print(f"\n  {garden.paint('✿', 'leaf')} {garden.dim(f'{what}: fine again')}")
    elif not quiet_ok:
        said = "all quiet" if result.outcome == "healthy" else "skipped"
        print(f"  {garden.paint('✿', 'leaf')} {garden.dim(f'heartbeat: {said} ({result.message})')}")


def _start_runtime(agent: Agent, reprompt: bool = True):
    """Makes the scheduled checks while the terminal is open, also one you approve meanwhile. Only news is shown."""
    from ..runtime import Runtime

    shown = {"why": ""}

    def on_result(result) -> None:
        if result.title and not result.news:
            return
        if result.title:
            _show_beat(agent, result)
            if reprompt:
                print(_you_prompt(), end="", flush=True)
            return
        why, shown["why"] = shown["why"], result.message if result.outcome == "unknown" else ""
        if why and why == shown["why"]:
            return  # it still can't check, for the same reason
        _show_beat(agent, result)
        if reprompt and result.outcome in ("unhealthy", "unknown"):
            print(_you_prompt(), end="", flush=True)  # re-show the prompt we interrupted

    return Runtime(agent.ws, agent, "terminal", on_result=on_result).start()


def _channels_line(agent: Agent) -> str:
    from .manager import MANAGER, channel_status

    parts = []
    for name, st in channel_status(agent.ws, MANAGER).items():
        if st["enabled"]:
            parts.append(f"{name}: {'on' if st['running'] else 'ready'}")
    return " · ".join(parts)


def run_terminal(agent: Agent) -> None:
    from ..brain_cli import brain_text

    ws = agent.ws
    if sys.stdin.isatty():
        tools.SECRET_PROMPT = getpass.getpass  # lets setup_channel ask for tokens without them entering the chat

    details = " · ".join(filter(None, [
        brain_text(ws), _channels_line(agent),
        f"heartbeat: {ws.config['heartbeat'].get('every_minutes', 30)} min" if ws.config["heartbeat"].get("enabled") else "",
        "/help",
    ]))
    from .. import permissions

    access = garden.dim("  " + permissions.report(ws, brief=True).replace("\n", "\n  "))
    offer_history = not ws.is_bootstrapping
    if ws.is_bootstrapping and not agent.sessions.exists(SESSION):
        print(garden.banner("A new mishmish", details))
        print(access)
        print()
        _turn(agent, WAKE_UP_MESSAGE, mood="waking")
    else:
        print(garden.banner(ws.name, details))
        print(access)
        print(garden.dim(f"  {garden.pun('idle')}\n"))

    if offer_history and sys.stdin.isatty() and sys.stdout.isatty():
        from .. import history_review

        history_review.offer(ws)

        from .. import discovery

        if discovery.offered(ws):
            print(garden.dim(f"  🌱 {discovery.OFFER}\n"))

        from ..brain_cli import offer_better_legume

        def install(command: list[str]) -> int:
            import subprocess

            try:
                return subprocess.run(command).returncode
            except OSError:
                return 1

        offer_better_legume(ws, input, print, install)

    # In a real terminal the run happens in a worker thread while this thread keeps reading what you type: a message
    # typed while it works is handed to the run (it reads it at its next step); /stop stops it. Piped input and
    # tests keep the simple one-turn-at-a-time behaviour.
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        _start_runtime(agent)
        _chat(agent, None)
        return
    live = _Live()
    from ..brain_cli import active_brain

    def shown_brain(workspace):
        status = live.status
        route = status.route if status else None
        return route.data["spec"] if route else active_brain(workspace)

    live.bar = StatusBar(ws, brain=shown_brain).start()
    tools.SECRET_PROMPT = live.secret
    _start_runtime(agent, reprompt=False)  # the prompt redraws itself
    # Once for the whole chat, not around each prompt: closing it can drop a line a run is printing as you press Enter.
    try:
        with patch_stdout(raw=True):
            _chat(agent, live)
    finally:
        live.bar.stop()


def _chat(agent: Agent, live: _Live | None) -> None:
    ws = agent.ws
    questions = _Questions(live) if live else None
    worker: threading.Thread | None = None

    def busy() -> bool:
        return worker is not None and worker.is_alive()

    def start_turn(message: str, program: str | None = None, mission: bool = False) -> None:
        nonlocal worker
        if not live:
            _turn(agent, message, program=program, mission=mission)
            return
        live.delegate_attention = ""
        worker = threading.Thread(target=_turn, args=(agent, message, "working", live, questions, program, mission),
                                  daemon=True, name="mishmish-turn")
        worker.start()

    def notice(message: str) -> None:
        (live.out if live else print)(garden.dim(message))

    while True:
        try:
            text = (live.read() if live else input(_you_prompt())).strip()
        except EOFError:
            agent.cancel(SESSION)
            print(garden.dim(f"\n  {ws.name} goes back to soaking up the sun. Bye!"))
            return
        except KeyboardInterrupt:
            if busy():  # ctrl-c while it works stops the run (ctrl-c at an idle prompt quits, as before)
                agent.cancel(SESSION)
                if questions:
                    questions.offer("n")
                print()
                notice("  ✋ stopping after the current step…")
                continue
            print(garden.dim(f"\n  {ws.name} goes back to soaking up the sun. Bye!"))
            return
        if questions and questions.offer(text):  # an "Allow?" question is waiting: this line is the answer
            continue
        if not text:
            continue
        from .. import local_controls, permissions

        result = permissions.command(ws, text, busy=busy())
        if result is not None:
            notice(result)
            continue
        if local_controls.switch_request(text):
            if busy():
                notice(local_controls.BUSY)
            else:
                start_turn(text)
            continue
        parts = text.split(None, 2)
        if len(parts) >= 2 and parts[0] == "/delegate" and parts[1] in ("list", "status", "stop", "steer", "approve", "accept"):
            notice(agent.delegate_command(parts[1], parts[2] if len(parts) == 3 else ""))
            continue
        if parts[0] == "/mission" and (len(parts) < 2 or parts[1] not in mission_view.RUNS):
            notice(agent.mission_command(parts[1] if len(parts) > 1 else "list", parts[2] if len(parts) == 3 else ""))
            continue
        if parts[0] == "/watch":
            notice(agent.watch_command(parts[1] if len(parts) > 1 else "list", parts[2] if len(parts) == 3 else ""))
            continue
        if busy():
            if text in ("/stop", "/cancel"):
                notice(agent.request_stop(SESSION, "terminal"))
                continue
            if text in ("/exit", "/quit"):
                agent.cancel(SESSION)
                print(garden.dim(f"  {ws.name} goes back to soaking up the sun. Bye!"))
                return
            if text == "/help" or text.startswith("/help "):
                print(help_topic(text[5:].strip() or "chat"))
                continue
            if text == "/statusline" or text.startswith("/statusline "):
                from .. import statusline

                shown, ask = statusline.command(ws, text)  # a plain change works now; one needing a brain waits
                print(shown if not ask else "  That one needs your mishmish to think: try /statusline again when it's done.")
                continue
            if text == "/commands" or text.startswith("/commands "):
                notice(commands_setting(ws, text))  # takes effect at the next step, so it's worth doing mid-work
                continue
            if text == "/learning" or text.startswith("/learning "):
                notice(learning_setting(ws, text))
                continue
            if text == "/knowledge" or text.startswith("/knowledge "):
                from .. import knowledge

                print(knowledge.command(ws, text))
                continue
            if text == "/alias" or text.startswith("/alias "):
                from .. import aliases

                print(aliases.chat_command(ws, text))  # instant and needs no brain, so no need to wait
                continue
            occupied = agent.busy_with(SESSION)
            if occupied:
                notice(f"  {occupied}")
                continue
            if text == "/voice" or text.startswith("/voice "):
                from .. import voice

                if text != "/voice":
                    print(voice.chat_command(ws, text))
                    continue
                heard = listen(ws, live)  # spoken while it works: a note it reads at its next step, like a typed one
                if heard and agent.steer(SESSION, voice.as_message(heard)):
                    notice("  ↪ noted: it will read this at its next step")
                elif heard:
                    start_turn(voice.as_message(heard))
                continue
            if text.startswith("/") and "\n" not in text:  # several lines are a paste (a path, say), not a command
                notice("  That command waits until it's done: use /stop first, or just type to add a note.")
                continue
            if agent.steer(SESSION, text):
                notice("  ↪ noted: it will read this at its next step")
                continue
            # it finished just now: fall through and treat this as a normal new message
        if text in ("/exit", "/quit"):
            print(garden.dim(f"  {ws.name} goes back to soaking up the sun. Bye!"))
            return
        if text == "/stop":
            notice("  Nothing is running.")
            continue
        if text == "/help" or text.startswith("/help "):
            print(help_topic(text[5:].strip() or "chat"))
            print(garden.dim("More: /help start | commands | channels | heartbeat | safety | git | memory | config | tools | aliases | voice | security | troubleshooting"))
            continue
        if text == "/heartbeat":
            from ..heartbeat import beat

            # Nothing else is running and no prompt is up, so this can use the terminal directly: an animation or a
            # question from input() has no place going through patch_stdout, which only prints whole lines above a prompt.
            with contextlib.redirect_stdout(sys.__stdout__) if live else contextlib.nullcontext():
                spinner = garden.Spinner("working").start()
                result = beat(agent, force=True, approver=terminal_approver(agent, spinner))
                spinner.stop()
                _show_beat(agent, result, quiet_ok=False)
            continue
        if text in ("/whatsnew", "/whatsnew all"):
            from ..whatsnew import command_text

            print(command_text(text.endswith("all")))
            continue
        if parts[0] == "/mission":
            start_turn(parts[2] if len(parts) == 3 else "", program=parts[1], mission=True)
            continue
        if text == "/delegate" or text.startswith("/delegate "):
            parts = text.split(None, 2)
            if len(parts) < 3:
                notice("  /delegate codex|claude_code TASK · /delegate review codex|claude_code TASK · /delegate list · /delegate status ID · /delegate resume ID [worker]")
                continue
            start_turn(parts[2], program=parts[1])
            continue
        if text == "/legume" or text.startswith("/legume "):
            text = "/brain legume" + text[len("/legume"):]
        if text == "/brain queue run":
            from .. import legume

            try:
                legume.check_can_run(ws)
            except ValueError as why:
                print(f"  {why}")
                continue
            ws.update_brain_state({"queue_asked": 0})  # this turn asks you before anything runs
            start_turn(legume.FINISH_PROMPT)
            continue
        if text.startswith("/brain legume ") and text.split()[2:] and text.split()[2].lower() != "off":
            from ..brain_cli import choose_legume

            def ask_yes(question: str) -> bool:
                prompt = f"  {question} [Y/n] "
                answer = (live.out(prompt), live.read())[1] if live else input(prompt)
                return answer.strip().lower() in ("", "y", "yes")

            def install(command: list[str]) -> int:
                import subprocess

                try:
                    return subprocess.run(command).returncode
                except OSError:
                    return 1

            choose_legume(ws, text.split(None, 2)[2], live.out if live else print, ask_yes, install=install)
            continue
        if text == "/brain" or text.startswith("/brain ") or quota_refresh.chat_request(text):
            from ..brain_cli import chat_command

            print(chat_command(ws, text))
            continue
        if text == "/statusline" or text.startswith("/statusline "):
            from .. import statusline

            shown, ask = statusline.command(ws, text)
            if shown:
                print(shown)
            if ask:
                start_turn(ask)
            elif live and live.bar:
                live.bar.refresh()  # show the change now, not at the next tick
            continue
        if text == "/commands" or text.startswith("/commands "):
            print(commands_setting(ws, text))
            continue
        if text == "/learning" or text.startswith("/learning "):
            print(learning_setting(ws, text))
            continue
        if text == "/knowledge" or text.startswith("/knowledge "):
            from .. import knowledge

            print(knowledge.command(ws, text))
            continue
        if text == "/alias" or text.startswith("/alias "):
            from .. import aliases

            print(aliases.chat_command(ws, text))
            continue
        if text == "/voice" or text.startswith("/voice "):
            from .. import voice

            if text != "/voice":
                print(voice.chat_command(ws, text))
                continue
            heard = listen(ws, live)
            if heard:
                start_turn(voice.as_message(heard))
            continue
        if text == "/learn history":
            from .. import history_review

            def ask_review(prompt):
                if live:
                    live.out(prompt)
                    return live.read()
                return input(prompt)

            history_review.review(ws, ask_review, live.out if live else print)
            continue
        if text == "/new":
            saved = agent.new_chat(SESSION)
            print(f"  {garden.paint('⸙', 'leaf')} {garden.dim('Fresh soil: new conversation (memories kept).' + (' The old one is in /history.' if saved else ''))}")
            continue
        if text == "/history":
            from .. import chats

            saved = chats.history(ws)[:15]
            if not saved:
                print(f"  {garden.dim('No saved chats yet. /new saves the current one here.')}")
            for number, meta in enumerate(saved, 1):
                print(f"  {number:>2}. {meta.get('title')}  {garden.dim('· ' + time.strftime('%b %d %H:%M', time.localtime(float(meta.get('archived_at') or 0))) + ' · ' + str(meta.get('turns', 0)) + ' msgs')}")
                if meta.get("summary"):
                    print(f"      {garden.dim(meta['summary'].splitlines()[0][:100])}")
            if saved:
                print(f"  {garden.dim('Pick one up with /resume NUMBER. The chat you are in is saved first.')}")
            continue
        if text == "/resume" or text.startswith("/resume "):
            from .. import chats

            saved = chats.history(ws)[:15]
            choice = text[len("/resume"):].strip()
            if not choice.isdigit() or not 1 <= int(choice) <= len(saved):
                print(f"  {garden.dim('Say which one: /resume NUMBER, numbers as listed by /history.')}")
                continue
            try:
                meta = agent.resume_chat(saved[int(choice) - 1]["id"], SESSION)
            except (chats.ChatError, ValueError) as error:
                print(f"  {error}")
                continue
            print(f"  {garden.paint('⸙', 'leaf')} {garden.dim('Back in: ' + str(meta.get('title')) + '. Carry on where you left off.')}")
            continue
        if text == "/status":
            from .manager import MANAGER, channel_status

            from ..brain_cli import status_lines

            print(f"{ws.emoji} {ws.name} · {ws.root}")
            for line in status_lines(ws):
                print(f"  {line}")
            for name, st in channel_status(ws, MANAGER).items():
                print(f"  {name}: {'running' if st['running'] else 'enabled' if st['enabled'] else 'off'}"
                      f"{', paired' if st['paired_user_ids'] else ''}")
            from ..heartbeat import describe

            print(f"  heartbeat: {describe(ws)}")
            continue
        start_turn(text)
