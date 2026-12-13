"""Pairing codes: how Telegram and Discord learn who the owner is.

Until someone is paired, a bot answers nobody. `mishmish` prints a one-time code in the terminal where it runs, and the owner
sends that code to the bot in a private message. Whoever knows the code is the owner, so the code:

- is made from a secure random source and only ever shown on this computer (terminal, dashboard), never sent over a chat;
- works once, and expires after ten minutes (a new one is printed when someone tries an old one);
- is replaced after a few wrong guesses, so it can't be guessed.

The code lives in memory only: restart mishmish and you get a new one.
"""

from __future__ import annotations

import hmac
import re
import secrets
import threading
import time
from typing import Callable

TTL_SECONDS = 600  # ten minutes
MAX_WRONG = 5  # wrong guesses before the code is replaced
LENGTH = 8
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"  # no 0/O or 1/I to mix up

PAIRED, WRONG, RENEWED, NOT_A_CODE = "paired", "wrong", "renewed", "not-a-code"

_MENTION = re.compile(r"<@!?\d+>")
_START = re.compile(r"^/start(@\w+)?\s*", re.I)  # Telegram's Start button sends "/start" (and "/start CODE" from a link)


def shown(code: str) -> str:
    return f"{code[:LENGTH // 2]}-{code[LENGTH // 2:]}"


def normalise(text: str) -> str:
    """What was typed, as a bare code: no mention, /start, dashes, spaces or case."""
    text = _START.sub("", _MENTION.sub("", text or "").strip())
    return re.sub(r"[^A-Z0-9]", "", text.upper())


class Pairing:
    """The one-time code of one channel."""

    def __init__(self, channel: str, say: Callable[[str], None] = print, clock: Callable[[], float] = time.time):
        self.channel = channel
        self.say = say
        self.clock = clock
        self._code: str | None = None
        self._expires = 0.0
        self._wrong = 0
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- the code
    def _alive(self) -> bool:
        return self._code is not None and self.clock() < self._expires

    def _issue(self, why: str = "") -> str:
        self._code = "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))
        self._expires = self.clock() + TTL_SECONDS
        self._wrong = 0
        self.say(f"\n[{self.channel}] {why}Pairing code: {shown(self._code)}   (valid for {TTL_SECONDS // 60} minutes)\n"
                 f"[{self.channel}] Send it to the bot in a private message to become its owner.")
        return self._code

    def ensure(self) -> str:
        """Make sure a live code exists (printing it if a new one had to be made). Returns it, as it is shown."""
        with self._lock:
            return shown(self._code if self._alive() else self._issue())

    def current(self) -> tuple[str, int] | None:
        """The live code and the seconds it has left, or None. Never makes a new one."""
        with self._lock:
            if not self._alive():
                return None
            return shown(self._code or ""), max(0, int(self._expires - self.clock()))

    # ---------------------------------------------------------------- a message from a stranger
    def attempt(self, text: str) -> str:
        """PAIRED when the text is the code; RENEWED when the code had expired or was guessed at too often (a new one is
        printed); WRONG for a code-shaped miss; NOT_A_CODE for anything else."""
        guess = normalise(text)
        with self._lock:
            if not self._alive():
                self._issue("The code had expired. " if self._code else "")
                return RENEWED if self._code and len(guess) == LENGTH else NOT_A_CODE
            if len(guess) != LENGTH:
                return NOT_A_CODE
            if hmac.compare_digest(guess.encode(), self._code.encode()):
                self._code = None  # one use
                return PAIRED
            self._wrong += 1
            if self._wrong >= MAX_WRONG:
                self._issue("Too many wrong guesses. ")
                return RENEWED
            return WRONG


# What the bot says back, in a private chat that isn't paired.
def reply_for(outcome: str) -> str:
    if outcome == WRONG:
        return "🥀 That's not the pairing code. Look at the terminal where mishmish is running."
    if outcome == RENEWED:
        return "🥀 That code is no longer valid. A new one was printed in the terminal where mishmish is running."
    return "🌱 I'm waiting to be paired. Send me the pairing code shown in the terminal where mishmish is running."
