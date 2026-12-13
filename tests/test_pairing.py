"""The one-time pairing code: it works once, expires, and can't be guessed."""

from __future__ import annotations

import pytest

from mishmish import pairing
from mishmish.pairing import NOT_A_CODE, PAIRED, RENEWED, WRONG, Pairing


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def lines():
    return []


@pytest.fixture
def code(clock, lines):
    return Pairing("telegram", say=lines.append, clock=clock)


def plain(shown: str) -> str:
    return shown.replace("-", "")


def test_the_code_is_printed_once_and_has_a_safe_shape(code, lines):
    shown = code.ensure()
    assert len(lines) == 1 and shown in lines[0] and "10 minutes" in lines[0]
    assert len(plain(shown)) == pairing.LENGTH and set(plain(shown)) <= set(pairing.ALPHABET)
    assert code.ensure() == shown and len(lines) == 1  # asking again doesn't print another
    assert Pairing("t", say=lambda s: None).ensure() != Pairing("t", say=lambda s: None).ensure()  # random


def test_the_right_code_pairs_once(code):
    shown = code.ensure()
    assert code.attempt(shown) == PAIRED
    assert code.current() is None
    assert code.attempt(shown) in (NOT_A_CODE, RENEWED)  # used up; a replay doesn't pair again


@pytest.mark.parametrize("typed", ["{c}", "{c_lower}", "  {c_plain}  ", "/start {c}", "/start@mishmish_bot {c}", "<@123> {c}", "<@!123> {c_plain}"])
def test_it_accepts_how_people_really_type_it(code, typed):
    shown = code.ensure()
    assert code.attempt(typed.format(c=shown, c_lower=shown.lower(), c_plain=plain(shown))) == PAIRED


def test_ordinary_messages_are_not_guesses(code):
    code.ensure()
    for text in ("hi", "/start", "", "let me in please", "ABCD"):
        assert code.attempt(text) == NOT_A_CODE
    assert code._wrong == 0  # chatter can't use up the guesses


def test_the_code_expires_after_ten_minutes_and_a_new_one_is_printed(code, clock, lines):
    shown = code.ensure()
    clock.now += pairing.TTL_SECONDS - 1
    assert code.current() is not None
    clock.now += 2
    assert code.current() is None
    assert code.attempt(shown) == RENEWED  # too late, even with the right code
    assert len(lines) == 2 and "expired" in lines[1]
    fresh = code.current()[0]
    assert fresh != shown and code.attempt(fresh) == PAIRED


def test_the_seconds_left_count_down(code, clock):
    code.ensure()
    assert code.current()[1] == pairing.TTL_SECONDS
    clock.now += 100
    assert code.current()[1] == pairing.TTL_SECONDS - 100


def test_guessing_is_limited(code, lines):
    shown = code.ensure()
    wrong = "AAAAAAAA" if plain(shown) != "AAAAAAAA" else "BBBBBBBB"
    for _ in range(pairing.MAX_WRONG - 1):
        assert code.attempt(wrong) == WRONG
    assert code.attempt(wrong) == RENEWED  # the last guess burns the code
    assert code.attempt(shown) in (WRONG, RENEWED)  # the old code is dead
    assert len(lines) == 2 and "wrong guesses" in lines[1]


def test_replies_never_reveal_the_code():
    for outcome in (WRONG, RENEWED, NOT_A_CODE):
        assert "terminal" in pairing.reply_for(outcome)
