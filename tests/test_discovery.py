"""Looking around a project: PROJECT.md and DECISIONS.md, proposed, never written by itself."""

import json
import subprocess

import pytest

from mishmish import discovery, knowledge, tools
from mishmish.knowledge import OWNER, PROJECT, KnowledgeError

KEY = "sk-abcdefghijklmnopqrstuvwxyz123"


def put(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def code(ws):
    (ws.root / "BOOTSTRAP.md").unlink()
    root = ws.project_root
    put(root, "README.md", "# Shop\n\n[![b](https://img.shields.io/x)](y)\n\nA small shop for **used** books and maps.\n\n"
        "```sh\n# install first\nmake setup\nexport TOKEN=" + KEY + "\n```\n\nTalk about `npm run invented` in prose.\n")
    put(root, "package.json", json.dumps({"scripts": {"test": "vitest run", "login": "API_KEY=hunter2hunter2 go"}}))
    put(root, "pnpm-lock.yaml", "")
    put(root, "Makefile", "X := 1\nsetup:\n\techo hi\n")
    put(root, "src/app.ts", "")
    put(root, ".env", "SECRET=marker-env")
    put(root, "secret-notes/README.md", "marker-excluded text in a folder nobody should read.")
    put(root, "docs/adr/0001-db.md", "# 1. Database\n\nDate: 2025-03-04\n\n## Status\n\nAccepted\n\n## Decision\n\nWe use Postgres.\n")
    put(root, "docs/adr/0002-queue.md", "# 2. Queue\n\nDate: 2025-04-04\n\n## Status\n\nProposed\n\n## Decision\n\nWe use Kafka.\n")
    put(root, "docs/adr/0003-cache.md", "# 3. Cache\n\n## Decision\n\nWe use Redis, undated.\n")
    ws.save_config({"discovery": {"exclude": ["secret-notes"]}})
    return ws


@pytest.fixture
def client(ws):
    (ws.root / "BOOTSTRAP.md").unlink()
    root = ws.project_root
    put(root, "Brief.txt", "The client wants a new visual identity for three restaurants.\n")
    put(root, "contracts/offer.docx", "")
    put(root, "invoices/2025-01.pdf", "")
    put(root, "meetings/2025-02-03 kickoff.md", "# Kickoff\n\n- Decision: the logo stays green\n- We should decide the font soon\n")
    return ws


def draft(ws):
    return {f["name"]: f["new"] for f in discovery.propose(ws)["files"]}


def test_a_code_project(code):
    before = {p: p.read_bytes() for p in code.project_root.rglob("*") if p.is_file()}
    found = draft(code)
    assert {p: p.read_bytes() for p in code.project_root.rglob("*") if p.is_file()} == before  # looking changes nothing
    project, decisions = found["PROJECT.md"], found["DECISIONS.md"]
    assert "- A small shop for used books and maps. (README.md)" in project and "- `pnpm test` runs `vitest run` (package.json)" in project
    assert "`make setup`" in project and "`src/`" in project
    for never in ("invented", KEY, "hunter2", "marker-", "Kafka", "Redis"):
        assert never not in project + decisions, never
    assert "- 2025-03-04: Database: We use Postgres. (docs/adr/0001-db.md)" in decisions
    assert all("(" in b.text or "written in" in b.text or "`/`" in b.text or "files" in b.text for b in knowledge.blocks(project) if b.section)


def test_a_folder_of_client_documents(client):
    found = draft(client)
    assert "three restaurants. (Brief.txt)" in found["PROJECT.md"] and "`contracts/`: mostly .docx" in found["PROJECT.md"] and "## Commands" not in found["PROJECT.md"]
    assert "- 2025-02-03: the logo stays green (meetings/2025-02-03 kickoff.md)" in found["DECISIONS.md"] and "font" not in found["DECISIONS.md"]


def test_skip_then_accept_then_refresh(client):
    assert discovery.offered(client)
    discovery.skip(client)
    assert not discovery.offered(client) and not (client.root / "PROJECT.md").exists()
    with pytest.raises(KnowledgeError):
        discovery.accept(client, "0000000000")
    code = discovery.propose(client)["code"]
    put(client.project_root, "designs/logo.svg", "")
    with pytest.raises(KnowledgeError, match="changed since you looked"):
        discovery.accept(client, code)
    wanted = draft(client)
    discovery.accept(client, discovery.propose(client)["code"])
    path = client.root / "PROJECT.md"
    assert path.read_text(encoding="utf-8") == wanted["PROJECT.md"] and not discovery.propose(client)["files"]

    items = [i for i in knowledge.load(client, "PROJECT.md")]
    assert items and all(i.trust == knowledge.REVIEWED and i.visibility == OWNER for i in items)
    tools.set_turn("telegram", "t", None, 8)
    assert "restaurants" not in client.system_prompt("telegram")
    tools.set_turn("terminal")
    assert "restaurants" in client.system_prompt()
    tools.set_turn(None)
    knowledge.promote(client, ["PROJECT.md"], knowledge.preview(client, ["PROJECT.md"])["code"])
    assert all(i.visibility == PROJECT for i in knowledge.load(client, "PROJECT.md"))

    text = path.read_text(encoding="utf-8").replace("- `invoices/`: mostly .pdf files\n", "").replace("`contracts/`: mostly .docx files", "`contracts/`: signed ones only")
    path.write_text(text + "\n## Mine\n\nI wrote this myself.\n", encoding="utf-8")
    put(client.project_root, "photos/a.jpg", "")
    (client.project_root / "designs/logo.svg").unlink()
    new = draft(client)["PROJECT.md"]
    assert "I wrote this myself." in new and "signed ones only" in new and "`photos/`" in new
    assert "designs/" not in new and "invoices/" not in new and "mostly .docx" not in new


def test_what_you_had_it_forget_is_not_proposed_again(client):
    discovery.accept(client, discovery.propose(client)["code"])
    item = next(i for i in knowledge.load(client, "DECISIONS.md"))
    knowledge.forget(client, item.id)
    assert not discovery.propose(client)["files"]
    knowledge.undo(client)
    assert "green" in (client.root / "DECISIONS.md").read_text(encoding="utf-8")


def test_undo_takes_the_files_away(client):
    discovery.accept(client, discovery.propose(client)["code"])
    knowledge.undo(client)
    assert not (client.root / "PROJECT.md").exists() and discovery.propose(client)["files"]


def test_what_git_ignores_and_links_stay_out(code, tmp_path):
    root = code.project_root
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    put(root, ".gitignore", "private-stuff/\n")
    put(root, "private-stuff/README.md", "x")
    (tmp_path / "outside").mkdir(exist_ok=True)
    names = discovery.files(code)
    assert "src/app.ts" in names and not [n for n in names if n.startswith(("private-stuff", "secret-notes", ".env", ".mishmish"))]


def test_a_home_folder_is_not_surveyed(client, monkeypatch):
    monkeypatch.setattr(discovery.Path, "home", lambda: client.project_root)
    assert discovery.files(client) == [] and discovery.propose(client)["files"] == []


def test_in_words(client):
    say = lambda text: knowledge.command(client, text)
    shown = say("/knowledge discover")
    line = next(l for l in shown.splitlines() if l.startswith("Write exactly this")).split(": ", 1)[1]
    assert "Nothing is written yet" in shown and not (client.root / "PROJECT.md").exists()
    assert say(line).startswith("Wrote PROJECT.md and DECISIONS.md")
    assert "nothing new" in say("/knowledge discover") and "Skipped" in say("/knowledge discover skip")
    assert "owner" in knowledge.command(client, "/knowledge discover", "telegram", 8, True)
