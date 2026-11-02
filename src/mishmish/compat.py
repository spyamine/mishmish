"""Backward compatibility with the project's old name (minion).

Mishmish used to be called minion. Existing projects keep working untouched:
- a `.minion/` folder is still found and used in place (new ones are created as `.mishmish/`),
- `MINION_*` environment variables still work when the `MISHMISH_*` one is not set,
- an existing `~/.minion-hive` is still used until you pick another hive.
"""

from __future__ import annotations

import os

LEGACY_DIRNAME = ".minion"
LEGACY_HIVE = "~/.minion-hive"


def getenv(suffix: str, default: str | None = None) -> str | None:
    """`$MISHMISH_<suffix>`, else the old `$MINION_<suffix>`, else `default`."""
    return os.environ.get(f"MISHMISH_{suffix}") or os.environ.get(f"MINION_{suffix}") or default
