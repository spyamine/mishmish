"""The mishmish garden: brand colors, flower spinner, puns and tool verbs (see docs/logo-animated.svg).

Shared by the terminal, Telegram and Discord so every surface speaks the same garden language.
"""

from __future__ import annotations

import contextlib
import os
import random
import shutil
import sys
import threading
import time
from pathlib import Path

# ----------------------------------------------------------------------------- palette
PALETTE = {
    "ink": "#3A2A26",       # outlines, text (in a terminal: its own text color, see paint)
    "white": "#FFFFFF",     # backgrounds
    "sky": "#1B9BD8",       # working, links
    "marigold": "#F7A21B",  # flower hearts
    "sunflower": "#FFC414", # success, highlights
    "poppy": "#EF4B2C",     # errors
    "leaf": "#2C9F4B",      # growth, ready
}

LOGO_PNG = Path(__file__).parent / "assets" / "logo.png"


def colors_enabled(stream=None) -> bool:
    stream = stream or sys.stdout
    if os.environ.get("NO_COLOR"):
        return False
    return bool(getattr(stream, "isatty", lambda: False)())


def paint(text: str, color: str, bold: bool = False, enabled: bool | None = None) -> str:
    """Truecolor ANSI text in a brand color (plain text when colors are off). Ink is for ordinary text, so it is the terminal's
    own text color: the brand's is nearly black, and unreadable on a dark background."""
    if enabled is None:
        enabled = colors_enabled()
    if not enabled:
        return text
    if color == "ink":
        return f"\033[1m{text}\033[0m" if bold else text
    hexcode = PALETTE.get(color, color).lstrip("#")
    r, g, b = (int(hexcode[i : i + 2], 16) for i in (0, 2, 4))
    return f"\033[{'1;' if bold else ''}38;2;{r};{g};{b}m{text}\033[0m"


def bold(text: str, enabled: bool | None = None) -> str:
    if enabled is None:
        enabled = colors_enabled()
    return f"\033[1m{text}\033[0m" if enabled else text


def dim(text: str, enabled: bool | None = None) -> str:
    if enabled is None:
        enabled = colors_enabled()
    return f"\033[2m{text}\033[0m" if enabled else text


# ----------------------------------------------------------------------------- words
PUNS: dict[str, list[str]] = {
    "waking": ["Sprouting…", "Stretching my petals…", "Finding the sun…", "Germinating a personality…"],
    "working": ["Flowering…", "Photosynthesizing…", "Pollinating ideas…", "Watering the code…",
                "Rooting around…", "Petal to the metal…", "Branching out…"],
    "done": ["Blooming marvellous!", "Fresh from the garden.", "Ta-da, in full bloom!", "All grown up."],
    "oops": ["Oops, a weed.", "Wilting a little…", "Needs more sunshine.", "Pulling that weed…"],
    "idle": ["Soaking up the sun.", "Just vibing in the breeze.", "Ready to grow something.", "Rooting for you."],
}

# tool name -> (flower verb, glyph, color)
TOOL_VERBS: dict[str, tuple[str, str, str]] = {
    "bash": ("digging in the soil", "✾", "marigold"),
    "shell": ("digging in the soil", "✾", "marigold"),
    "read_file": ("smelling the roses", "✿", "leaf"),
    "read": ("smelling the roses", "✿", "leaf"),
    "write_file": ("planting a seed", "❀", "sunflower"),
    "write": ("planting a seed", "❀", "sunflower"),
    "edit_file": ("pruning", "✂", "sky"),
    "edit": ("pruning", "✂", "sky"),
    "multiedit": ("pruning", "✂", "sky"),
    "notebookedit": ("pruning", "✂", "sky"),
    "grep": ("looking under the leaves", "✿", "leaf"),
    "glob": ("looking under the leaves", "✿", "leaf"),
    "ls": ("surveying the garden", "✿", "leaf"),
    "webfetch": ("pollinating from the web", "❁", "sky"),
    "websearch": ("pollinating from the web", "❁", "sky"),
    "agent": ("calling a fellow gardener", "❁", "marigold"),
    "task": ("calling a fellow gardener", "❁", "marigold"),
    "delete_file": ("weeding", "✗", "poppy"),
    "list_dir": ("surveying the garden", "✿", "leaf"),
    "web_fetch": ("pollinating from the web", "❁", "sky"),
    "web_search": ("pollinating from the web", "❁", "sky"),
    "notify": ("sending a bee to your phone", "❀", "sunflower"),
    "setup_channel": ("planting a new path", "❀", "leaf"),
    "use_skill": ("reading the seed packet", "✿", "sky"),
    "transcribe_audio": ("listening to the birdsong", "♪", "sky"),
    "manage_voice": ("tuning the songbirds", "♪", "sky"),
    "create_skill": ("saving seeds for next season", "❀", "leaf"),
    "record_lesson": ("pressing a flower", "❁", "sunflower"),
    "lesson_applied": ("pressing a flower", "❁", "sunflower"),
    "recall_lessons": ("remembering past seasons", "✿", "leaf"),
    "share_experience": ("sharing pollen with the hive", "❁", "marigold"),
    "channel_status": ("checking the flowerbeds", "✿", "leaf"),
}
DEFAULT_VERB = ("tending the garden", "✿", "leaf")

ANNOUNCE_CHARS = 280  # a chat status message stays short; the reply is where the long text goes
SPINNER_FRAMES = ["·", "✽", "✿", "❀", "❁", "✾", "❀", "✿"]
SPINNER_COLORS = ["ink", "leaf", "sky", "sunflower", "marigold", "poppy", "sunflower", "sky"]
SPROUT_FRAMES = [".", "‚", "⸙", "✽", "✿", "❀"]  # waking: seed -> sprout -> flower


def is_live_terminal(stream) -> bool:
    return bool(getattr(stream, "isatty", lambda: False)()) and os.environ.get("TERM") != "dumb"


def pun(mood: str, rng: random.Random | None = None) -> str:
    return (rng or random).choice(PUNS[mood])


def tool_verb(name: str) -> tuple[str, str, str]:
    return TOOL_VERBS.get(str(name).rsplit("__", 1)[-1].lower(), DEFAULT_VERB)  # Claude Code says `Bash`, mcp__mishmish__notify


# ----------------------------------------------------------------------------- terminal pieces
def banner(name: str, details: str, color: bool | None = None) -> str:
    """The mishmish logo next to its name: full pixel-art bouquet when the terminal has the room, a small one if not."""
    if color is None:
        color = colors_enabled()
    size = shutil.get_terminal_size((80, 24))
    if color and size.columns >= 64 and size.lines >= 30:
        return _logo_banner(name, details)
    p = lambda t, c: paint(t, c, enabled=color)  # noqa: E731
    stem = lambda t: dim(t, color)  # noqa: E731
    art = [
        "     " + p("✿", "sky"),
        "  " + p("❀", "sunflower") + stem("  │  ") + p("✾", "poppy"),
        stem("   ╲ │ ╱"),
        "  " + p("◥◣", "leaf") + stem("╲│╱") + p("◢◤", "leaf"),
        stem("     │"),
    ]
    text = ["", paint(f"{name} is awake", "sky", bold=True, enabled=color), dim(details, color), "", ""]
    return "\n".join(f"{a}{' ' * (14 - _visible_len(a))}{t}" for a, t in zip(art, text))


def _logo_banner(name: str, details: str) -> str:
    """The real logo, drawn with half-block pixels, with the name and details beside its middle."""
    from . import garden_art

    logo = garden_art.render()
    middle = len(logo) // 2
    text = {middle - 1: paint(f"{name} is awake", "sky", bold=True, enabled=True), middle: dim(details, True)}
    return "\n".join(f"{row}  {text.get(i, '')}".rstrip() for i, row in enumerate(logo))


def _visible_len(s: str) -> int:
    import re

    return len(re.sub(r"\033\[[0-9;]*m", "", s))


class Spinner:
    """An animated flower status line ("❀ Photosynthesizing… 12s") for the terminal.

    Thread-safe: call `print_above()` to print a line without garbling the spinner.
    Does nothing on non-TTY output (pipes, logs) except printing lines.
    """

    def __init__(self, mood: str = "working", stream=None, interval: float = 0.12, caption_every: float = 2.4):
        self.stream = stream or sys.stdout
        self.enabled = colors_enabled(self.stream)
        self.mood = mood
        self.interval = interval
        self.caption_every = caption_every
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._paused = False
        self._caption = pun(mood)
        self._started = 0.0
        self._frame = 0

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self._started if self._started else 0.0

    def set_mood(self, mood: str) -> None:
        with self._lock:
            self.mood = mood
            self._caption = pun(mood)

    def start(self) -> "Spinner":
        self._started = time.monotonic()
        if self.enabled:
            self._thread = threading.Thread(target=self._run, daemon=True, name="mishmish-spinner")
            self._thread.start()
        return self

    def _render(self) -> str:
        frames = SPROUT_FRAMES if self.mood == "waking" else SPINNER_FRAMES
        i = self._frame % len(frames)
        glyph = paint(frames[i], SPINNER_COLORS[i % len(SPINNER_COLORS)], enabled=self.enabled)
        caption = bold(self._caption, self.enabled)  # default color: readable on light and dark terminals
        return f"  {glyph} {caption} {dim(f'{int(self.elapsed)}s · ctrl-c to interrupt', self.enabled)}"

    def _run(self) -> None:
        last_caption = time.monotonic()
        while not self._stop.wait(self.interval):
            with self._lock:
                if self._paused:
                    continue
                self._frame += 1
                if time.monotonic() - last_caption > self.caption_every:
                    self._caption = pun(self.mood)
                    last_caption = time.monotonic()
                self.stream.write("\r\033[2K" + self._render())
                self.stream.flush()

    @contextlib.contextmanager
    def paused(self):
        """Hide the spinner while something else uses the terminal (e.g. an approval prompt)."""
        with self._lock:
            self._paused = True
            if self.enabled:
                self.stream.write("\r\033[2K")
                self.stream.flush()
        try:
            yield
        finally:
            with self._lock:
                self._paused = False

    def print_above(self, line: str) -> None:
        with self._lock:
            if self.enabled:
                self.stream.write("\r\033[2K")
            self.stream.write(line + "\n")
            if self.enabled and self._thread and not self._stop.is_set() and not self._paused:
                self.stream.write(self._render())
            self.stream.flush()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)
        if self.enabled:
            with self._lock:
                self.stream.write("\r\033[2K")
                self.stream.flush()

    def __enter__(self) -> "Spinner":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()


# ----------------------------------------------------------------------------- chat status (Telegram / Discord)
CHAT_FLOWERS = ["🌱", "🌿", "🌷", "🌸", "🌼", "🌻"]


class ChatStatus:
    """A live "growing…" status message in a chat, edited as the mishmish works, removed at the end.

    Platform-agnostic: give it `send(text) -> handle`, `edit(handle, text)` and `delete(handle)`
    (all synchronous). Edits are throttled to respect chat rate limits.
    """

    def __init__(self, send, edit, delete, min_interval: float = 2.5, refresh: float = 6.0, clock=time.monotonic):
        self._send, self._edit, self._delete = send, edit, delete
        self.min_interval = min_interval
        self.refresh = refresh
        self.clock = clock
        self.handle = None
        self._tool = ""
        self._said = ""
        self._step = 0
        self._last_edit = 0.0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def text(self) -> str:
        flower = CHAT_FLOWERS[self._step % len(CHAT_FLOWERS)]
        return "\n".join(line for line in (f"{flower} {pun('working')}", self._said, self._tool) if line)

    def start(self) -> "ChatStatus":
        try:
            self.handle = self._send(f"{CHAT_FLOWERS[0]} {pun('waking')}")
        except Exception:
            self.handle = None
        self._last_edit = self.clock()
        if self.handle is not None and self.refresh > 0:
            self._thread = threading.Thread(target=self._refresher, daemon=True, name="mishmish-chat-status")
            self._thread.start()
        return self

    def _refresher(self) -> None:
        while not self._stop.wait(self.refresh):
            self.update(force=True)

    def announce(self, text: str) -> None:
        """What the brain said it's about to do. Your chat's reply comes later, so this is how you know it's on it."""
        said = " ".join(str(text).split())
        self._said = said if len(said) <= ANNOUNCE_CHARS else said[:ANNOUNCE_CHARS - 1] + "…"
        self.update()

    def tool(self, name: str, doing: str) -> None:
        verb = tool_verb(name)[0]
        self._tool = f"{verb[0].upper()}{verb[1:]} · {doing}"
        self.update()

    def update(self, force: bool = False) -> None:
        with self._lock:
            if self.handle is None or self._stop.is_set():
                return
            if not force and self.clock() - self._last_edit < self.min_interval:
                return
            self._step += 1
            try:
                self._edit(self.handle, self.text())
            except Exception:
                pass
            self._last_edit = self.clock()

    def finish(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        with self._lock:
            if self.handle is not None:
                try:
                    self._delete(self.handle)
                except Exception:
                    pass
                self.handle = None
