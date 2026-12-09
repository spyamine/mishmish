"""Model levels: everyday and strong, with a matching model on every brain, so a switch doesn't change the work.

Sonnet goes with OpenAI's sol models, Opus with astra (2026-12-09 spec, section 5.3). These only fill a level the owner
left empty, and only once a level is chosen: with no level, `default` stays `default` and nobody's model changes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

LEVELS = ("everyday", "strong")
DEFAULTS: dict[str, dict[str, str]] = {
    "claude_code": {"everyday": "sonnet", "strong": "opus"},  # Claude Code's aliases follow its newest models
    "codex": {"everyday": "sol", "strong": "astra"},  # families: the newest one on this computer is used
    "openai": {"everyday": "sol", "strong": "astra"},
    "anthropic": {"everyday": "claude-sonnet-5-5", "strong": "claude-opus-5-5"},
}
FALLBACK = {"sol": "gpt-6.2-sol", "astra": "gpt-6.2-astra"}
_SLUG = re.compile(r"^gpt-(\d+(?:\.\d+)*)-([a-z]+)$")


def newest(family: str, codex_home: Path | None = None) -> str:
    """The newest `gpt-N.M-<family>` in Codex's own model list, or a known name when that list can't be read."""
    from . import usage

    try:
        data = json.loads(((codex_home or usage.codex_home()) / "models_cache.json").read_text(encoding="utf-8"))
        best: tuple[tuple[int, ...], str] | None = None
        for model in data.get("models") or []:
            if not isinstance(model, dict) or model.get("visibility", "list") != "list":
                continue
            match = _SLUG.match(str(model.get("slug") or ""))
            if match and match[2] == family:
                version = tuple(int(part) for part in match[1].split("."))
                if best is None or version > best[0]:
                    best = (version, match[0])
        if best:
            return best[1]
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return FALLBACK[family]


def default_model(kind: str, level: str, account_env: dict | None = None) -> str | None:
    """The model a brain uses at this level when the owner chose none."""
    from . import usage

    name = DEFAULTS.get(kind, {}).get(level)
    if name in FALLBACK:  # a family name: find its newest model
        return newest(name, usage.codex_home(account_env) if account_env else None)
    return name
