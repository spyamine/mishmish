"""Why a brain stopped: every failure becomes one of a few plain kinds, so the router knows what to do next."""

from __future__ import annotations

import re
import socket
import time
import urllib.error

KINDS = ("limit", "auth", "billing", "overloaded", "network", "model_missing", "unknown")

# Checked in order: billing words often appear next to "limit", so they go first.
_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    ("billing", ("billing", "credit balance", "insufficient_quota", "insufficient quota", "payment", "out of credits",
                 "spend_control", "spending limit", "exceeded your current quota")),
    ("auth", ("not logged in", "not signed in", "log in", "login", "logged out", "authentication", "unauthorized",
              "invalid api key", "api key", "token expired", "expired token", "invalid_grant", "forbidden")),
    ("limit", ("usage limit", "rate limit", "rate_limit", "ratelimit", "limit reached", "too many requests",
               "hit your limit", "reached your limit", "quota", "try again in", "resets at")),
    ("model_missing", ("model not found", "model_not_found", "does not exist", "unknown model", "invalid model",
                       "not supported when using", "model is not supported", "not available on your")),
    ("overloaded", ("overloaded", "server error", "internal server", "internal error", "bad gateway",
                    "service unavailable", "gateway timeout", "capacity", "temporarily unavailable")),
    ("network", ("connection", "network", "timed out", "timeout", "name resolution", "dns", "unreachable",
                 "no route to host", "stream disconnected", "offline")),
]

_STATUS = {401: "auth", 403: "auth", 402: "billing", 404: "model_missing", 408: "network", 409: "overloaded",
           429: "limit", 500: "overloaded", 502: "overloaded", 503: "overloaded", 504: "overloaded", 529: "overloaded"}


class BrainFailure(RuntimeError):
    """A brain could not finish this turn. `partial` means it may already have changed something."""

    def __init__(self, kind: str, message: str, retry_at: float | None = None, partial: bool = False):
        super().__init__(message)
        self.kind = kind if kind in KINDS else "unknown"
        self.retry_at = retry_at
        self.partial = partial


def kind_from_text(text: str) -> str:
    low = (text or "").lower()
    for kind, words in _PATTERNS:
        if any(word in low for word in words):
            return kind
    return "unknown"


def _retry_after(exc: BaseException, now: float) -> float | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is not None:
        try:
            value = headers.get("retry-after")
            if value:
                return now + float(value)
        except (TypeError, ValueError):
            pass
    match = re.search(r"try again in (?:(\d+)\s*h\w*)?\s*(?:(\d+)\s*m\w*)?\s*(?:(\d+)\s*s\w*)?", str(exc), re.I)
    if match and any(match.groups()):
        hours, minutes, seconds = (int(g or 0) for g in match.groups())
        return now + hours * 3600 + minutes * 60 + seconds
    return None


def classify(exc: BaseException, now: float | None = None) -> BrainFailure:
    """Turn any exception from a brain into a BrainFailure. Never raises."""
    if isinstance(exc, BrainFailure):
        return exc
    now = time.time() if now is None else now
    try:
        message = str(exc) or type(exc).__name__
        status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
        kind = None
        if isinstance(status, int):
            kind = _STATUS.get(status)
            if kind in ("limit", "unknown", None) or status in (400, 403):
                # A 429 can mean "out of credits", and a 400 can mean "no credit": the words decide.
                worded = kind_from_text(message)
                if worded == "billing" or (kind is None and worded != "unknown"):
                    kind = worded
            if status == 404 and kind_from_text(message) == "unknown":
                kind = "model_missing"
        if kind is None and isinstance(exc, (socket.timeout, TimeoutError, ConnectionError, urllib.error.URLError)):
            kind = "network"
        if kind is None and type(exc).__name__ in ("APIConnectionError", "APITimeoutError"):
            kind = "network"
        if kind is None:
            kind = kind_from_text(message)
        return BrainFailure(kind, message, _retry_after(exc, now))
    except Exception as inner:  # classification must never be the thing that breaks a turn
        return BrainFailure("unknown", f"{type(exc).__name__} ({type(inner).__name__} while reading it)")
