"""How much of a brain is left. Reading this never spends any usage: it only looks at what was already reported.

Codex writes rate limits into its session logs. That format is undocumented, so anything missing or unfamiliar simply
means "unknown", never a crash. See the spec, §5.3.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import time
from pathlib import Path

from . import homestore

TAIL_BYTES = 512 * 1024
MAX_FILES = 6
UNKNOWN_RESET_RECHECK = 30 * 60
SAME_RESET = 60 * 60  # reported reset times of one window drift a little
CLAUDE_WINDOWS = {"five_hour": 300, "seven_day": 10080, "seven_day_sonnet": 10080, "seven_day_opus": 10080}


def _window(name: str, raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None
    try:
        used = float(raw["used_percent"])
    except (KeyError, TypeError, ValueError):
        return None
    if not math.isfinite(used):
        return None
    minutes = raw.get("window_minutes")
    resets = raw.get("resets_at")
    return {"name": name, "used_percent": used,
            "window_minutes": minutes if isinstance(minutes, (int, float)) else None,
            "resets_at": float(resets) if isinstance(resets, (int, float)) else None}


def window_label(window: dict) -> str:
    model_window = {"seven_day_sonnet": "weekly Sonnet", "seven_day_opus": "weekly Opus"}
    if window.get("name") in model_window:
        return model_window[window["name"]]
    minutes = window.get("window_minutes")
    if minutes == 300:
        return "5-hour"
    if minutes == 10080:
        return "weekly"
    if isinstance(minutes, (int, float)) and minutes:
        return f"{int(minutes // 60)}-hour" if minutes >= 60 else f"{int(minutes)}-minute"
    return str(window.get("name") or "limit")


def _parse_time(value: object, fallback: float) -> float:
    if isinstance(value, str):
        try:
            return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
    return fallback


def codex_home(env: dict | None = None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("CODEX_HOME") or "~/.codex").expanduser()


def _newest_logs(root: Path) -> list[Path]:
    """Newest session logs first, without walking years of old folders."""
    found: list[Path] = []
    try:
        for year in sorted((p for p in root.iterdir() if p.is_dir()), reverse=True):
            for month in sorted((p for p in year.iterdir() if p.is_dir()), reverse=True):
                for day in sorted((p for p in month.iterdir() if p.is_dir()), reverse=True):
                    found += list(day.glob("*.jsonl"))
                    if len(found) >= MAX_FILES:
                        break
                if len(found) >= MAX_FILES:
                    break
            if len(found) >= MAX_FILES:
                break
    except OSError:
        return []

    def modified(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    return sorted(found, key=modified, reverse=True)[:MAX_FILES]


def _tail_lines(path: Path) -> list[str]:
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        handle.seek(max(size - TAIL_BYTES, 0))
        chunk = handle.read().decode("utf-8", errors="replace")
    lines = chunk.splitlines()
    return lines[1:] if size > TAIL_BYTES else lines  # the first line of a partial read is cut in half


def read_codex(home: Path | None = None) -> dict | None:
    """The newest rate limits Codex logged for this account's folder, or None when unknown."""
    root = (home or codex_home()) / "sessions"
    try:
        for path in _newest_logs(root):
            mtime = path.stat().st_mtime
            for line in reversed(_tail_lines(path)):
                if "rate_limits" not in line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                payload = event.get("payload") if isinstance(event, dict) else None
                limits = payload.get("rate_limits") if isinstance(payload, dict) else None
                if not isinstance(limits, dict) or limits.get("limit_id") not in (None, "codex"):
                    continue
                windows = [w for w in (_window("primary", limits.get("primary")),
                                       _window("secondary", limits.get("secondary"))) if w]
                if windows:
                    return {"windows": windows, "checked_at": _parse_time(event.get("timestamp"), mtime),
                            "plan": limits.get("plan_type"), "reached": limits.get("rate_limit_reached_type"),
                            "source": "codex"}
    except OSError:
        return None
    return None


def codex_account_reading(account: str, home: Path) -> dict | None:
    """Combine passive session logs with newer readings from an explicit refresh."""
    key = f"codex:{account}"
    saved = homestore.usage(key)
    logged = read_codex(home)
    if logged and (not saved or (logged.get("checked_at") or 0) > (saved.get("checked_at") or 0)):
        homestore.save_usage(key, logged)
        return homestore.usage(key)
    return saved


def codex_app_server_reading(result: dict) -> dict | None:
    limits_by_id = result.get("rateLimitsByLimitId")
    limits = limits_by_id.get("codex") if isinstance(limits_by_id, dict) else None
    if not isinstance(limits, dict):
        limits = result.get("rateLimits")
    if not isinstance(limits, dict) or limits.get("limitId") not in (None, "codex"):
        return None
    windows = []
    for name in ("primary", "secondary"):
        raw = limits.get(name)
        if isinstance(raw, dict):
            window = _window(name, {"used_percent": raw.get("usedPercent"), "window_minutes": raw.get("windowDurationMins"),
                                    "resets_at": raw.get("resetsAt")})
            if window:
                windows.append(window)
    return ({"windows": windows, "checked_at": time.time(), "plan": limits.get("planType"),
             "reached": limits.get("rateLimitReachedType"), "source": "codex"} if windows else None)


def read_codex_context(home: Path | None = None) -> dict | None:
    """How much of the context window Codex's newest session has used, or None when unknown."""
    root = (home or codex_home()) / "sessions"
    try:
        for path in _newest_logs(root):
            mtime = path.stat().st_mtime
            for line in reversed(_tail_lines(path)):
                if "token_count" not in line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                payload = event.get("payload") if isinstance(event, dict) else None
                info = payload.get("info") if isinstance(payload, dict) and payload.get("type") == "token_count" else None
                last = info.get("last_token_usage") if isinstance(info, dict) else None
                if not isinstance(last, dict):
                    continue
                used = last.get("total_tokens")
                if not isinstance(used, (int, float)) or isinstance(used, bool):
                    used = (last.get("input_tokens") or 0) + (last.get("output_tokens") or 0)
                window = info.get("model_context_window")
                return {"used": int(used), "checked_at": _parse_time(event.get("timestamp"), mtime),
                        "window": int(window) if isinstance(window, (int, float)) and not isinstance(window, bool) and window > 0 else None}
    except (OSError, TypeError):
        return None
    return None


def _window_applies(name: str, model: str | None) -> bool:
    family = {"seven_day_sonnet": "sonnet", "seven_day_opus": "opus"}.get(name)
    return not family or not model or family in model.lower()


def live_windows(reading: dict | None, now: float | None = None, *, model: str | None = None) -> list[dict]:
    """Windows that still apply: one that has already reset says nothing about today."""
    if not reading:
        return []
    now = time.time() if now is None else now
    return [w for w in reading.get("windows") or []
            if (not w.get("resets_at") or w["resets_at"] > now) and _window_applies(w["name"], model)]


def highest(reading: dict | None, now: float | None = None, *, model: str | None = None) -> dict | None:
    windows = live_windows(reading, now, model=model)
    return max(windows, key=lambda w: w["used_percent"]) if windows else None


def newest(spec) -> dict | None:
    """The newest usage this account has reported. Costs nothing."""
    if spec.kind == "codex":
        from . import accounts

        return codex_account_reading(spec.account, codex_home(accounts.env_for(spec.kind, spec.account) or None))
    return homestore.usage(spec.key)


def longest(windows: list[dict]) -> list[dict]:
    """The limits that take longest to start over, usually the weekly ones."""
    most = max((w.get("window_minutes") or 0 for w in windows), default=0)
    return [w for w in windows if most and w.get("window_minutes") == most]


def points_used(before: dict | None, after: dict | None, since: float, model: str | None = None) -> float | None:
    """How many percentage points of its account's longest limit went by between two readings, other work on that account
    included. None when they don't tell: no reading since the work began, or a limit that started over in between."""
    if not before or not after or (after.get("checked_at") or 0) < since:
        return None
    earlier = {w["name"]: w for w in before.get("windows") or []}
    points = []
    for window in longest([w for w in after.get("windows") or [] if _window_applies(w["name"], model)]):
        old = earlier.get(window["name"])
        if not old or abs((old.get("resets_at") or 0) - (window.get("resets_at") or 0)) > SAME_RESET:
            return None
        points.append(window["used_percent"] - old["used_percent"])
    return max(points) if points and min(points) >= 0 else None


def percent_left(used: float) -> int:
    """Remaining quota, rounded to a whole percent for display."""
    return round(min(100, max(0, 100 - used)))


def claude_block(reading: dict | None, now: float, *, model: str | None = None) -> tuple[str, float | None, float] | None:
    """A rejected limit can have a reset time even when Claude omits its utilization."""
    if not reading or reading.get("source") != "claude_code":
        return None
    checked = reading.get("checked_at")
    windows = reading.get("windows") or []
    blocked = {w["name"]: w.get("resets_at") for w in windows if w["used_percent"] >= 100}
    reached = reading.get("reached")
    if isinstance(reached, str) and reached in CLAUDE_WINDOWS:
        blocked[reached] = reading.get("reached_resets_at") or next(
            (w.get("resets_at") for w in windows if w["name"] == reached), None
        )
    active = []
    for name, reset in blocked.items():
        if name not in CLAUDE_WINDOWS or not _window_applies(name, model):
            continue
        retry = reset or (checked + UNKNOWN_RESET_RECHECK if checked else None)
        if retry and retry > now:
            label = window_label({"name": name, "window_minutes": CLAUDE_WINDOWS[name]})
            active.append((label, reset, retry))
    return max(active, key=lambda window: window[2], default=None)


def quota_parts(reading: dict | None, now: float, *, resets: bool = False, model: str | None = None) -> list[str]:
    parts = []
    block = claude_block(reading, now, model=model)
    if block:
        label, reset, _ = block
        reached = (reading or {}).get("reached")
        rejected = isinstance(reached, str) and reached in CLAUDE_WINDOWS and label == window_label(
            {"name": reached, "window_minutes": CLAUDE_WINDOWS[reached]}
        )
        text = f"Last request rate-limited ({label})" if rejected else f"{label} quota reported full"
        if resets:
            checked = (reading or {}).get("checked_at")
            if not rejected:
                checked = next((w.get("checked_at") for w in live_windows(reading, now, model=model)
                                if window_label(w) == label), None) or checked
            if checked:
                text += f" · observed {clock(checked, now)}"
            text += f" · resets {clock(reset, now)}" if reset else " · reset not reported"
        parts.append(text)
    for window in live_windows(reading, now, model=model):
        label = window_label(window)
        if block and label == block[0]:
            continue
        reset = window.get("resets_at")
        remaining = f"{label} {percent_left(window['used_percent'])}% left"
        parts.append(remaining + (f" (resets {clock(reset, now)})" if reset and resets else ""))
    return parts


def in_words(seconds: float) -> str:
    minutes = max(int(round(seconds / 60)), 1)
    if minutes < 90:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    hours = minutes / 60
    if hours < 36:
        return f"{round(hours)} hours"
    return f"{round(hours / 24)} days"


def clock(when: float, now: float | None = None) -> str:
    """Local time of a reset: "23:40", or "Tue 23:40" if it isn't today."""
    moment, today = dt.datetime.fromtimestamp(when), dt.datetime.fromtimestamp(time.time() if now is None else now)
    return moment.strftime("%H:%M") if moment.date() == today.date() else moment.strftime("%a %H:%M")


def forecast(key: str, window: dict, now: float | None = None) -> tuple[float, float] | None:
    """(seconds until it runs out at this pace, seconds until it resets), when it would run out before the reset."""
    now = time.time() if now is None else now
    resets = window.get("resets_at")
    if not resets or resets <= now:
        return None
    entry = homestore.usage(key) or {}
    samples = [s for s in ((entry.get("history") or {}).get(window["name"]) or []) if len(s) >= 3 and s[2] == resets]
    if len(samples) < 2:
        return None
    first, last = samples[0], samples[-1]
    span, climbed = float(last[0]) - float(first[0]), float(last[1]) - float(first[1])
    if span < 300 or climbed <= 0:  # under five minutes of data, or no climb, is not a pace
        return None
    left = (100 - float(last[1])) * span / climbed
    remaining = resets - now
    return (left, remaining) if left < remaining else None
