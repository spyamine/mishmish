"""Read Claude Code's structured /usage data using the selected CLI login."""

import datetime as dt
import time

from .. import usage
from ..auth import claude_env
from .claude_code import LOCKDOWN
from .stdio import json_stdio


def _reset(value: object) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.timestamp() if parsed.tzinfo else None
    except (ValueError, OverflowError):
        return None


def quota_reading(result: dict) -> dict | None:
    limits = result.get("rate_limits")
    if not result.get("rate_limits_available") or not isinstance(limits, dict):
        return None
    checked_at = time.time()
    windows = []
    for name, minutes in usage.CLAUDE_WINDOWS.items():
        raw = limits.get(name)
        if not isinstance(raw, dict):
            continue
        for key in ("utilization_precise", "utilization"):
            used = raw.get(key)
            if isinstance(used, (int, float)) and not isinstance(used, bool) and 0 <= used <= 100:
                windows.append({"name": name, "used_percent": used, "window_minutes": minutes,
                                "resets_at": _reset(raw.get("resets_at")), "checked_at": checked_at})
                break
    return ({"windows": windows, "checked_at": checked_at, "source": "claude_code", "plan": result.get("subscription_type")}
            if windows else None)


def refresh_quota(command: str, account_env: dict) -> dict | None:
    env = claude_env(account_env)
    for name in ("ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY"):
        env.pop(name, None)
    cmd = [command, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
           "--no-session-persistence", *LOCKDOWN, "--mcp-config", '{"mcpServers":{}}', "--tools", ""]

    with json_stdio(cmd, env) as exchange:
        def control(request_id: str, **request) -> dict:
            def matches(event: dict) -> bool:
                response = event.get("response")
                return (event.get("type") == "control_response" and isinstance(response, dict)
                        and response.get("request_id") == request_id)

            message = {"type": "control_request", "request_id": request_id, "request": request}
            response = exchange(message, matches).get("response") or {}
            result = response.get("response")
            return result if response.get("subtype") == "success" and isinstance(result, dict) else {}

        if not control("init", subtype="initialize"):
            return None
        # Detached usage skips the interactive screen and the optional transcript analysis.
        return quota_reading(control("usage", subtype="get_usage", skip_behaviors=True, detached=True))
