"""What is about you stays on this computer: new workspaces from the start, older ones when you say so. Temporary repos only."""

import json
import shutil
import subprocess

import pytest

from mishmish import cli, dashboard_data, experience, gitsetup, learning, owner, permissions, privacy, tools
from mishmish import dashboard_actions as actions
from mishmish.workspace import PERSONAL_PATTERNS, PRIVATE_PATTERNS, Workspace

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          capture_output=True, text=True, check=True).stdout


def everything(root):
    """Every file of the workspace but the migration's own, and what is in it."""
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and p.relative_to(root).parts[0] not in ("private", ".gitignore")}


@pytest.fixture
def new(ws):
    git(ws.project_root, "init", "-q")
    return ws


@pytest.fixture
def old(new):
    """Made before personal files stayed here: they were committed, except today's note."""
    (new.root / ".gitignore").write_text("\n".join(PRIVATE_PATTERNS) + "\n", encoding="utf-8")
    (new.root / "BOOTSTRAP.md").unlink()
    (new.root / "USER.md").write_text("- **Name:** PERSON-MARK\n", encoding="utf-8")
    (new.root / "memory" / "2026-01-01.md").write_text("OLD-NOTE project and personal\n", encoding="utf-8")
    git(new.project_root, "add", "-A")
    git(new.project_root, "commit", "-qm", "with the mishmish")
    new.daily_note_path().write_text("TODAY-MARK\n", encoding="utf-8")
    tools.set_turn("terminal")
    return new


# ----------------------------------------------------------------------------- new workspaces
def test_only_the_project_travels(new):
    experience.record(new, "run the migrations first", "or the tests fail")
    experience.record(new, "about them", "likes short answers", private=True)
    kept = ["USER.md", "PREFERENCES.md", "credentials.json", "config.local.json", "sessions/terminal.json", "inbox/photo.jpg",
            "tasks/tasks.sqlite3", "brain-state.json", "queue.jsonl", "private/USER.md", "memory/2026-12-16.md", "memory/plan.md"]
    for name in kept:
        path = new.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")
    git(new.project_root, "add", "-A")
    index = {line.removeprefix(".mishmish/") for line in git(new.project_root, "ls-files").splitlines()}
    assert not index & set(kept) and not any(name.startswith(("experience/private", "sessions", "memory", "private")) for name in index)
    assert {"SOUL.md", "IDENTITY.md", "MEMORY.md", "TOOLS.md", "HEARTBEAT.md", "AGENTS.md", "config.json", ".gitignore"} <= index
    assert any(name.startswith("experience/") and name.endswith(".md") for name in index)  # what it learned about the project
    for name in kept:
        assert gitsetup.is_ignored(new.project_root, f".mishmish/{name}"), name
    report = gitsetup.check(new, "travel")
    assert report.ok and report.personal == []


def test_local_mode_still_ignores_all_of_it(new):
    gitsetup.apply_fixes(new, gitsetup.check(new, "local"))
    git(new.project_root, "add", "-A")
    assert ".mishmish" not in git(new.project_root, "ls-files") and gitsetup.check(new, "local").ok


def test_fixing_git_keeps_your_lines_and_the_personal_ones(new):
    path = new.root / ".gitignore"
    path.write_text(path.read_text(encoding="utf-8").replace("config.local.json\n", "") + "my-own-line\n", encoding="utf-8")
    gitsetup.apply_fixes(new, gitsetup.check(new, "travel"))
    lines = path.read_text(encoding="utf-8").splitlines()
    assert {"config.local.json", "my-own-line", *PERSONAL_PATTERNS} <= set(lines) and len(lines) == len(set(lines))


def test_a_clone_knows_it_has_not_met_you(new, tmp_path):
    (new.root / "BOOTSTRAP.md").unlink()
    (new.root / "USER.md").write_text("PERSON-MARK", encoding="utf-8")
    git(new.project_root, "add", "-A")
    git(new.project_root, "commit", "-qm", "x")
    git(tmp_path.parent, "clone", "-q", str(new.project_root), str(tmp_path / "clone"))
    tools.set_turn("terminal")
    prompt = Workspace.load(tmp_path / "clone" / ".mishmish").system_prompt("terminal")
    assert "PERSON-MARK" not in prompt and "Not written yet on this computer" in prompt


# ----------------------------------------------------------------------------- older workspaces
def test_looking_changes_nothing(old, capsys):
    before, index = everything(old.root), git(old.project_root, "ls-files", "-s")
    rows = {row["name"]: row for row in privacy.report(Workspace.load(old.root))}
    assert rows["USER.md"]["git"] == "tracked" and rows["USER.md"]["about"] == "you"
    assert rows["memory"]["git"] == "mixed" and (rows["memory"]["tracked"], rows["memory"]["files"]) == (1, 2)
    assert rows["MEMORY.md"]["about"] == "the project" and not rows["MEMORY.md"]["movable"]
    assert cli.main(["--home", str(old.root), "privacy"]) == 0 and "USER.md · about you · tracked" in capsys.readouterr().out
    assert gitsetup.check(old).personal == ["USER.md", "memory"] and gitsetup.check(old).ok  # said, and yours to decide
    assert everything(old.root) == before and git(old.project_root, "ls-files", "-s") == index
    assert not (old.root / "private").exists()


def test_moving_twice_is_moving_once(old):
    before, index, head = everything(old.root), git(old.project_root, "ls-files", "-s"), git(old.project_root, "rev-parse", "HEAD")
    for name in ("USER.md", "memory"):
        assert "still in use" in privacy.copy(old, name)
        assert "already copied" in privacy.copy(old, name)
        assert old.personal_path(name) == old.root / name  # nothing reads the copy before you say so
        assert "git rm -r --cached" in privacy.use(old, name)
        record = (old.root / "private" / "moved.json").read_text(encoding="utf-8")
        assert "in use now" in privacy.use(old, name) and "moved already" in privacy.copy(old, name)
        assert (old.root / "private" / "moved.json").read_text(encoding="utf-8") == record
        assert privacy._files(old.root / "private" / name) == privacy._files(old.root / name)
    assert len(list((old.root / "private" / "backups").iterdir())) == 2
    assert everything(old.root) == before
    assert git(old.project_root, "ls-files", "-s") == index and git(old.project_root, "rev-parse", "HEAD") == head
    git(old.project_root, "add", "-A")
    assert "private" not in git(old.project_root, "ls-files")


def test_a_workspace_from_before_private_existed_gets_it_ignored_first(old):
    (old.root / ".gitignore").write_text("credentials.json\nconfig.local.json\nsessions/\ninbox/\n", encoding="utf-8")
    privacy.copy(old, "USER.md")
    assert gitsetup.is_ignored(old.project_root, ".mishmish/private/USER.md")


def test_each_note_is_read_once_and_written_in_the_private_place(old):
    learning.preferences_path(old).write_text("- answers: short [2026-12-16]\n", encoding="utf-8")
    for name in ("USER.md", "memory", "PREFERENCES.md"):
        privacy.copy(old, name)
        prompt = old.system_prompt("terminal")
        assert prompt.count("PERSON-MARK") == 1 and prompt.count("TODAY-MARK") == 1
        privacy.use(old, name)
        prompt = old.system_prompt("terminal")
        assert prompt.count("PERSON-MARK") == 1 and prompt.count("TODAY-MARK") == 1
    assert '<workspace_file name="private/USER.md">' in prompt and "todays_daily_note: private/memory/" in prompt
    assert learning.preferences_path(old) == old.root / "private" / "PREFERENCES.md"
    assert (old.daily_note_path().parent / "2026-01-01.md").read_text(encoding="utf-8").startswith("OLD-NOTE")  # old notes too
    names = [row["name"] for row in dashboard_data.list_files(old)]
    assert names.count("USER.md") == 1 and not any(name.startswith("private") or "backups" in name for name in names)
    assert dashboard_data.file_path(old, "USER.md") == old.root / "private" / "USER.md"


@pytest.mark.parametrize("name", ["USER.md", "memory"])
def test_a_copy_that_fails_leaves_everything_as_it_was(old, monkeypatch, name):
    before = everything(old.root)

    def full(source, target, **kwargs):
        raise OSError("No space left on device")

    with monkeypatch.context() as m:
        m.setattr(privacy.shutil, "copy2", full)
        m.setattr(privacy.shutil, "copytree", full)
        with pytest.raises(OSError):
            privacy.copy(old, name)
    with monkeypatch.context() as m:  # it says it worked, and it didn't
        m.setattr(privacy.shutil, "copy2", lambda source, target, **k: open(target, "w").close())
        m.setattr(privacy.shutil, "copytree", lambda source, target, **k: target.mkdir())
        with pytest.raises(privacy.Conflict):
            privacy.copy(old, name)
    assert everything(old.root) == before and old.moved() == {} and not (old.root / "private" / name).exists()
    assert not [p for p in (old.root / "private").rglob("*") if p.name.endswith((".part", ".tmp"))]
    privacy.copy(old, name)
    privacy.use(old, name)


def test_restoring_gives_back_what_was_there(old):
    original = privacy._files(old.root / "memory")
    privacy.copy(old, "memory")
    privacy.use(old, "memory")
    assert "back in its usual place" in privacy.restore(old, "memory")
    assert old.personal_path("memory") == old.root / "memory" and privacy._files(old.root / "memory") == original
    privacy.copy(old, "USER.md")
    privacy.use(old, "USER.md")
    (old.root / "USER.md").unlink()  # the old one is gone: the backup is compared, then used
    privacy.restore(old, "USER.md")
    assert "PERSON-MARK" in (old.root / "USER.md").read_text(encoding="utf-8")


def test_newer_text_is_never_lost_on_the_way_back(old):
    privacy.copy(old, "USER.md")
    privacy.use(old, "USER.md")
    (old.root / "private" / "USER.md").write_text("NEWER", encoding="utf-8")
    with pytest.raises(privacy.Conflict, match="newer text"):
        privacy.restore(old, "USER.md")
    assert old.personal_path("USER.md").read_text(encoding="utf-8") == "NEWER"
    privacy.restore(old, "USER.md", set_aside_newer=True)
    assert "PERSON-MARK" in old.personal_path("USER.md").read_text(encoding="utf-8")
    assert "NEWER" in [p.read_text(encoding="utf-8") for p in (old.root / "private" / "backups").rglob("USER.md")]


def test_a_damaged_backup_is_not_restored(old):
    privacy.copy(old, "USER.md")
    privacy.use(old, "USER.md")
    (old.root / old.moved()["USER.md"]["backup"]).write_text("damaged", encoding="utf-8")
    (old.root / "USER.md").unlink()
    with pytest.raises(privacy.Conflict, match="backup"):
        privacy.restore(old, "USER.md")
    assert old.personal_path("USER.md") == old.root / "private" / "USER.md"


def test_changes_in_between_are_noticed(old):
    privacy.copy(old, "USER.md")
    (old.root / "USER.md").write_text("changed since", encoding="utf-8")
    with pytest.raises(privacy.Conflict, match="Copy it again"):
        privacy.use(old, "USER.md")
    privacy.copy(old, "USER.md")  # our own untouched copy is refreshed
    assert (old.root / "private" / "USER.md").read_text(encoding="utf-8") == "changed since"
    (old.root / "private" / "USER.md").write_text("mine", encoding="utf-8")
    (old.root / "USER.md").write_text("changed again", encoding="utf-8")
    with pytest.raises(privacy.Conflict, match="text of its own"):
        privacy.copy(old, "USER.md")
    assert (old.root / "private" / "USER.md").read_text(encoding="utf-8") == "mine"


def test_links_and_other_names_are_refused(old, tmp_path):
    for name in ("SOUL.md", "../app.py", "", "config.local.json"):
        with pytest.raises(ValueError):
            privacy.copy(old, name)
    secret = tmp_path / "secret.txt"
    secret.write_text("secret", encoding="utf-8")
    (old.root / "USER.md").unlink()
    try:
        (old.root / "USER.md").symlink_to(secret)
    except OSError:
        pytest.skip("links need permission here")
    with pytest.raises(privacy.Conflict, match="link"):
        privacy.copy(old, "USER.md")
    assert not (old.root / "private" / "USER.md").exists()


@pytest.mark.parametrize("broken", ["", "[]", '{"USER.md": 3}', '{"USER.md": {"state": "in use"}}', '{"USER.md": {"state": ["x"]}}'])
def test_a_broken_record_loses_nothing(old, broken):
    (old.root / "private").mkdir()
    (old.root / "private" / "moved.json").write_text(broken, encoding="utf-8")
    privacy.report(old)
    with pytest.raises(ValueError):
        privacy.restore(old, "USER.md")
    assert "PERSON-MARK" in (old.root / "USER.md").read_text(encoding="utf-8")


def test_the_page_does_the_same(old):
    view = actions.privacy_view(old)
    assert view["exposed"] == ["USER.md", "memory"] and any("Notes about you" in item["text"] for item in actions.attention(old))
    assert "still in use" in actions.privacy_action(old, {"action": "copy", "name": "USER.md"})["message"]
    row = next(r for r in actions.privacy_action(old, {"action": "use", "name": "USER.md"})["rows"] if r["name"] == "USER.md")
    assert row["state"] == "in use" and "git rm -r --cached .mishmish/USER.md" in row["hint"]
    actions.privacy_action(old, {"action": "restore", "name": "USER.md"})
    assert old.moved() == {}
    for body in ({}, {"action": "delete", "name": "USER.md"}, {"action": "copy", "name": "SOUL.md"}):
        with pytest.raises(ValueError):
            actions.privacy_action(old, body)


@pytest.mark.real_defaults
def test_a_clone_gets_none_of_this_computers_grants(old, tmp_path):
    permissions.set_profile(old, "autonomous")
    old.save_config({"telegram": {"allowed_user_ids": [7]}, "safety": {"mode": "free"}})
    owner.link(old, "telegram", 7)
    privacy.copy(old, "USER.md")
    privacy.use(old, "USER.md")
    shared = json.loads((old.root / "config.json").read_text(encoding="utf-8"))
    shared.update(owner={"accounts": {"telegram": {"7": "you"}}}, telegram={"allowed_user_ids": [7]},
                  safety={"mode": "free", "profile": "autonomous", "rules": [{"tool": "bash", "prefix": "git push"}]})
    (old.root / "config.json").write_text(json.dumps(shared), encoding="utf-8")  # and even if the project asks for them
    git(old.project_root, "add", "-A")
    git(old.project_root, "commit", "-qm", "x")
    git(tmp_path.parent, "clone", "-q", str(old.project_root), str(tmp_path / "clone"))
    clone = Workspace.load(tmp_path / "clone" / ".mishmish")
    assert permissions.selected(clone) == "legacy" and clone.config["safety"]["mode"] == "careful"
    assert clone.config["safety"]["rules"] == [] and not owner.is_you(clone, "telegram", 7) and owner.accounts(clone) == []
    assert clone.moved() == {} and [p.name for p in (clone.root / "private").iterdir()] == ["here.json"]  # only its own mark
