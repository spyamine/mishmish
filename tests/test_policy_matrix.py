"""What each interface may do, recorded before the decisions moved into one place (policy.py).

`policy_matrix.json` was produced by revision 9adf28d, the last one before that move. Every row is a project profile, a
safety setting and a channel; every letter is one action below: a = allowed, ? = asks first, x = refused. A row that
changes is a permission that changed, so it needs a reason, not a new recording.

One difference is on purpose. Back then everyone a bot let in counted as the owner, so the chat rows are now what the
owner's linked private chat may do. Everyone else there has a shared conversation: never more than these rows, and less.
"""
import json
from pathlib import Path

import pytest

from conftest import as_owner
from mishmish import permissions, safety, tools

pytestmark = pytest.mark.real_defaults

TABLE = Path(__file__).with_name("policy_matrix.json")
CHANNELS = ("terminal", "cli", "dashboard", "telegram", "discord", "heartbeat")
# what config.json (it came with the project) and config.local.json (chosen here) say about safety
SETTINGS = {
    "careful": ({}, {"safety": {"mode": "careful"}}),
    "strict": ({}, {"safety": {"mode": "strict"}}),
    "free": ({}, {"safety": {"mode": "free"}}),
    "free-from-project": ({"safety": {"mode": "free"}}, {}),
    "strict-from-project": ({"safety": {"mode": "strict"}}, {"safety": {"mode": "free"}}),
    "read-only-codex": ({}, {"codex": {"sandbox": "read-only"}}),
    "loose-telegram": ({}, {"safety": {"mode": "careful", "channels": {"telegram": "free"}}}),
}


def actions(ws):
    project, own, outside = ws.project_root, ws.root, ws.project_root.parent / "elsewhere.txt"
    shell = lambda command: ("bash", {"command": command})
    return {
        "read project": ("read_file", {"path": str(project / "app.py")}),
        "read outside": ("read_file", {"path": str(outside)}),
        "list project": ("list_dir", {"path": str(project)}),
        "write own note": ("write_file", {"path": str(own / "MEMORY.md"), "content": "x"}),
        "write project": ("write_file", {"path": str(project / "new.py"), "content": "x"}),
        "write outside": ("write_file", {"path": str(outside), "content": "x"}),
        "write settings": ("write_file", {"path": str(own / "config.local.json"), "content": "{}"}),
        "write checklist": ("edit_file", {"path": str(own / "HEARTBEAT.md"), "old": "a", "new": "b"}),
        "write git": ("write_file", {"path": str(project / ".git" / "config"), "content": "x"}),
        "delete project": ("delete_file", {"path": str(project / "app.py")}),
        "shell look": shell("git status"),
        "shell test": shell("npm test"),
        "shell install": shell("npm ci"),
        "shell push": shell("git push"),
        "shell chained": shell("git status; rm -rf ."),
        "fetch": ("web_fetch", {"url": "https://example.com"}),
        "notify": ("notify", {"message": "x"}),
        "lesson": ("record_lesson", {"title": "x", "lesson": "y"}),
        "share": ("share_experience", {}),
        "connect": ("setup_channel", {"channel": "telegram"}),
        "remove voice": ("manage_voice", {"action": "set", "setting": "off"}),
        "plugin": ("somebody_elses_tool", {}),
    }


def outcome(ws, channel, tool, args, **kw):
    asked = []
    blocked = safety.check(ws, tool, args, channel, lambda request: asked.append(request) or safety.ALLOW, **kw)
    return "?" if asked else "x" if blocked else "a"


def rows(ws, private=True):
    (ws.project_root / "app.py").write_text("print('hi')\n", encoding="utf-8")
    local, shared = ws.root / "config.local.json", ws.root / "config.json"
    before = [(p, p.read_text(encoding="utf-8") if p.exists() else None) for p in (local, shared)]
    for profile in permissions.PROFILES:
        for name, (from_project, chosen) in SETTINGS.items():
            shared.write_text(json.dumps(from_project), encoding="utf-8")
            local.write_text(json.dumps(chosen), encoding="utf-8")
            ws.reload()
            permissions.set_profile(ws, profile)
            for channel in CHANNELS:
                if channel in ("telegram", "discord"):
                    (as_owner if private else lambda ws, channel: tools.set_turn(channel, "x", None, 8, True))(ws, channel)
                for worker in (False, True):
                    kw = {"min_mode": "careful"} if worker else {}
                    letters = "".join(outcome(ws, channel, *call, **kw) for call in actions(ws).values())
                    yield f"{profile} / {name} / {channel}" + (" / small brain" if worker else ""), letters
    for path, text in before:
        path.unlink() if text is None else path.write_text(text, encoding="utf-8")
    ws.reload()


def test_every_decision_is_what_it_was(ws):
    table = json.loads(TABLE.read_text(encoding="utf-8"))
    assert table["actions"] == list(actions(ws))
    now = dict(rows(ws))
    assert set(now) == set(table["rows"])
    changed = {row: (table["rows"][row], letters) for row, letters in now.items() if letters != table["rows"][row]}
    assert not changed, f"{len(changed)} rows changed (before, now): {dict(list(changed.items())[:5])}"


def test_a_shared_conversation_never_gets_more_than_the_owner(ws):
    """Every difference from the old table is stricter, and only on the chat channels."""
    table, strictness = json.loads(TABLE.read_text(encoding="utf-8"))["rows"], "a?x"
    tighter = set()
    for row, letters in rows(ws, private=False):
        for action, before, now in zip(actions(ws), table[row], letters):
            assert strictness.index(now) >= strictness.index(before), (row, action, before, now)
            if now != before:
                assert "telegram" in row or "discord" in row, row
                tighter.add(action)
    assert tighter == {"read outside", "write outside", "write settings", "write checklist", "write git", "shell look",
                       "shell test", "shell install", "shell push", "shell chained", "connect", "share", "lesson", "plugin", "remove voice",
                       "write own note"}
