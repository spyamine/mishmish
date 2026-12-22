"""What the demo's projects already know and have to do. Run by world.py, inside the demo's own home folder."""

import os
import sys
import time
from pathlib import Path

from mishmish import experience, homestore, projects, skills, whatsnew
from mishmish.mission_runner import MissionRunner
from mishmish.missions import Missions
from mishmish.watches import Watches
from mishmish.work_service import WorkRequest
from mishmish.workspace import Workspace

shop, blog, recipes = (Workspace(Path(name) / ".mishmish") for name in sys.argv[1:4])
homestore.set_consent("claude_code", True)
whatsnew.mark_seen()
for ws in (recipes, blog, shop):
    projects.remember(ws)


def asking(ws, operation="plan"):
    return WorkRequest(operation, ws.root, "cli", "cli", True)


def mission(ws, objective, criteria, tasks, approved=False):
    store = Missions(ws)
    found = store.define(asking(ws), {"objective": objective, "criteria": criteria, "tasks": tasks, "actions": ["read", "change", "check"],
                                      "budget": {"attempts": 6, "minutes": 30}})
    if approved:
        store.approve(asking(ws), found, store.preview(asking(ws), found)["token"])
    return found


experience.record(shop, "Prices are in euros, tax included", "Never add tax again at checkout.", "tip", ["prices"])
experience.record(shop, "Migrate before running the tests", "The tests need the database migrated first.", "success", ["tests"])
experience.record(shop, "The test site sleeps at night", "Send previews between 8:00 and 20:00.", "pitfall", ["preview"])
skills.create(shop, "send-preview", "Send a preview of the shop to the test site", "1. Run the tests.\n2. Run ./deploy.sh preview.\n3. Post the link.")

mission(shop, "Accept gift cards at checkout", ["A gift card can pay part of an order", "All tests pass"], [
    {"id": "gift-cards", "goal": "Add a gift card to the cart.", "strategy": "worktree", "program": "claude_code", "checks": ["pytest -q"]},
    {"id": "write-tests", "goal": "Test gift cards.", "strategy": "worktree", "program": "claude_code", "after": ["gift-cards"], "checks": ["pytest -q"]},
    {"id": "publish", "goal": "Put gift cards in the shop?", "strategy": "decision", "after": ["write-tests"]}])

waiting = mission(blog, "Publish the spring post", ["The post is read once more"], [
    {"id": "read-it", "goal": "Read the post again.", "strategy": "review", "program": "claude_code"},
    {"id": "publish", "goal": "Publish it now?", "strategy": "decision", "after": ["read-it"]}], approved=True)
MissionRunner(blog).run(asking(blog, "start"), waiting)

book = Watches(shop)
backup = book.define(asking(shop), {"title": "Nightly backup", "check": {"kind": "file", "path": "backups/nightly.sql", "hours": 26},
                                    "schedule": {"at": "07:00"}, "timezone": "Europe/Paris"})
book.change(asking(shop), backup, "approve")
old = time.time() - 40 * 3600  # the backup of last night didn't come
os.utime(shop.project_root / "backups/nightly.sql", (old, old))
