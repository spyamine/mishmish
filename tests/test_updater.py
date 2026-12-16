"""`mishmish update`: reading how mishmish was installed, asking GitHub for the newest commit, the cached notice,
and choosing the reinstall command (no network, nothing is installed)."""

import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from mishmish import cli, updater
from mishmish.updater import Install, Status

OLD = "a" * 40
NEW = "b" * 40


def direct_url(data):
    return lambda name: json.dumps(data) if name == "direct_url.json" else None


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("MISHMISH_NO_UPDATE_CHECK", raising=False)


def test_reads_how_it_was_installed():
    git = updater.installed(direct_url({"url": "https://github.com/spyamine/Minion-monster-.git",
                                        "vcs_info": {"vcs": "git", "requested_revision": "main", "commit_id": OLD}}))
    assert (git.kind, git.ref, git.commit) == ("git", "main", OLD)

    editable = updater.installed(direct_url({"url": "file:///home/me/Minion-monster-", "dir_info": {"editable": True}}))
    assert editable.kind == "editable" and editable.source_dir.name == "Minion-monster-"

    assert updater.installed(direct_url({"url": "https://x/main.tar.gz", "archive_info": {}})).kind == "archive"
    assert updater.installed(lambda name: None).kind == "unknown"  # from a package index


def fake_git(stdout="", code=0, calls=None):
    def run(cmd, **kwargs):
        if calls is not None:
            calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, code, stdout=stdout, stderr="")
    return run


def test_latest_commit_follows_branch_or_tag(monkeypatch):
    monkeypatch.setattr(updater, "find_program", lambda name: f"/usr/bin/{name}" if name == "git" else None)
    calls = []
    assert updater.latest_commit("https://g/r.git", "main", run=fake_git(f"{NEW}\trefs/heads/main\n", calls=calls)) == NEW
    assert calls[0][0] == ["/usr/bin/git", "ls-remote", "https://g/r.git", "main"]
    assert calls[0][1]["cwd"] == updater.safe_cwd()  # never inside a project: its .git/config could run commands
    assert calls[0][1]["env"]["GIT_TERMINAL_PROMPT"] == "0"  # never hangs on a password prompt

    tags = f"{OLD}\trefs/tags/v1\n{NEW}\trefs/tags/v1^{{}}\n"  # annotated tag: the peeled commit wins
    assert updater.latest_commit("u", "v1", run=fake_git(tags)) == NEW
    assert updater.latest_commit("u", OLD, run=fake_git()) == OLD  # pinned to a commit: nothing to follow

    with pytest.raises(RuntimeError, match="doesn't exist"):
        updater.latest_commit("u", "nope", run=fake_git(""))
    with pytest.raises(RuntimeError, match="offline"):
        updater.latest_commit("u", "main", run=fake_git(code=128))


def test_programs_are_never_taken_from_the_current_folder(tmp_path, monkeypatch):
    project, tools = tmp_path / "project", tmp_path / "tools"
    for folder in (project, tools):
        folder.mkdir()
        program = folder / ("git.exe" if os.name == "nt" else "git")
        program.write_text("#!/bin/sh\n", encoding="utf-8")
        program.chmod(0o755)
    monkeypatch.chdir(project)
    monkeypatch.setenv("PATHEXT", ".exe" if os.name == "nt" else "")
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(project), str(tools)]))
    assert updater.find_program("git") == str(tools / ("git.exe" if os.name == "nt" else "git"))
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(project)]))
    assert updater.find_program("git") is None


@pytest.mark.skipif(os.name == "nt", reason="uses a shell script as the fake proxy")
def test_project_git_config_cannot_run_commands(tmp_path, monkeypatch):
    if not updater.find_program("git"):
        pytest.skip("needs git")
    home, project, marker, proxy = tmp_path / "home", tmp_path / "project", tmp_path / "ran", tmp_path / "proxy.sh"
    home.mkdir()
    project.mkdir()
    proxy.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n", encoding="utf-8")
    proxy.chmod(0o755)
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    # core.gitProxy, because git_env's GIT_SSH_COMMAND already overrides core.sshCommand.
    subprocess.run(["git", "config", "core.gitProxy", str(proxy)], cwd=project, check=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("GIT_DIR", str(project / ".git"))  # must not lead git back to the project either
    monkeypatch.chdir(project)
    with pytest.raises(RuntimeError):
        updater.latest_commit("git://127.0.0.1:1/x/y.git", "main")
    assert not marker.exists()


def test_git_needs_no_github_sign_in():
    env = updater.git_env({"GIT_DIR": "/project/.git", "PATH": "/bin"})
    assert env["GIT_TERMINAL_PROMPT"] == "0" and "GIT_DIR" not in env
    assert not any(key.startswith("GIT_CONFIG") for key in env)  # no credential helper is lent, not even the GitHub CLI's


def test_changes_come_from_githubs_public_api(monkeypatch):
    seen = []
    answer = {"commits": [{"commit": {"message": "Older one\n\nbody"}}, {"commit": {"message": "Newer one"}}]}
    monkeypatch.setattr(updater, "http_json", lambda method, url, **k: seen.append(url) or answer)
    assert updater.changes(OLD, NEW) == ["Newer one", "Older one"]
    assert seen == [f"https://api.github.com/repos/{updater.REPO}/compare/{OLD}...{NEW}"]

    def offline(*a, **k):
        raise OSError("no network")
    monkeypatch.setattr(updater, "http_json", offline)
    assert updater.changes(OLD, NEW) == []


def test_check_caches_and_the_notice_reads_the_cache(monkeypatch):
    install = Install("git", "https://g/r.git", "main", OLD)
    monkeypatch.setattr(updater, "latest_commit", lambda url, ref, run=None: NEW)
    status = updater.check(install)
    assert status.available and status.latest == NEW
    assert "aaaaaaa → bbbbbbb" in updater.notice(install)
    assert "mishmish update" in updater.notice(install)

    assert updater.notice(Install("git", "u", "main", NEW)) is None  # already updated since the check
    assert updater.notice(Install("editable", "file:///x")) is None
    monkeypatch.setenv("MISHMISH_NO_UPDATE_CHECK", "1")
    assert updater.notice(install) is None


def test_background_check_runs_at_most_once_a_day(monkeypatch):
    install = Install("git", "u", "main", OLD)
    monkeypatch.setattr(updater, "latest_commit", lambda url, ref, run=None: OLD)
    thread = updater.refresh_in_background(install)
    assert thread is not None
    thread.join(5)
    assert updater.refresh_in_background(install) is None  # fresh cache: no new check
    assert updater.refresh_in_background(Install("editable")) is None


def test_reinstalls_the_same_way_it_was_installed(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))  # don't find the real ~/.local/bin/uv
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    tools = tmp_path / "uv-tools"
    (tools / "mishmish").mkdir(parents=True)
    which = lambda name: "/bin/uv" if name == "uv" else None
    uv_dir = lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, stdout=f"{tools}\n")
    install = Install("git", "https://github.com/spyamine/Minion-monster-.git", "main", OLD)

    cmd = updater.upgrade_command(install, run=uv_dir, prefix=str(tools / "mishmish"), which=which)
    assert cmd[:5] == ["/bin/uv", "tool", "install", "--reinstall-package", "mishmish"]
    assert cmd[-1] == "git+https://github.com/spyamine/mishmish.git@main"  # old repo name is migrated

    venv = tmp_path / "venv"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")
    cmd = updater.upgrade_command(install, run=uv_dir, prefix=str(venv), which=lambda name: None)
    assert cmd[:4] == [sys.executable, "-m", "pip", "install"]

    pinned = Install("git", "https://g/r.git", OLD, OLD)
    assert updater.spec_for(pinned) == "git+https://g/r.git"  # follow the default branch, not the old pin
    assert updater.spec_for(Install("archive", "https://x.tar.gz")).endswith("mishmish.git@main")


def run_update(monkeypatch, capsys, install, status=None, **flags):
    monkeypatch.setattr(updater, "installed", lambda: install)
    monkeypatch.setattr(updater, "check", lambda i: status)
    monkeypatch.setattr(updater, "changes", lambda old, new: ["Add sunflower mode"])
    ran = []
    monkeypatch.setattr(updater, "upgrade_command", lambda i: ["pip", "install", "x"])  # not a uv tool: no new window
    monkeypatch.setattr(updater, "run_upgrade", lambda cmd: ran.append(cmd) or 0)
    args = SimpleNamespace(**{"check": False, "force": False, **flags})
    code = cli.cmd_update(args)
    return code, capsys.readouterr().out, ran


def test_update_command(monkeypatch, capsys):
    install = Install("git", "u", "main", OLD)

    code, out, ran = run_update(monkeypatch, capsys, install, Status(install, OLD))
    assert code == 0 and "newest mishmish" in out and ran == []

    code, out, ran = run_update(monkeypatch, capsys, install, Status(install, NEW), check=True)
    assert code == 0 and "aaaaaaa → bbbbbbb" in out and "Add sunflower mode" in out and ran == []

    code, out, ran = run_update(monkeypatch, capsys, install, Status(install, NEW))
    assert code == 0 and ran and "Updated" in out

    code, out, ran = run_update(monkeypatch, capsys, install, Status(install, error="can't reach u"))
    assert code == 1 and "Can't reach u." in out and ran == []

    code, out, ran = run_update(monkeypatch, capsys, Install("editable", "file:///home/me/repo"))
    assert code == 0 and "git -C" in out and ran == []


def test_update_unknown_install_points_at_this_systems_installer(monkeypatch, capsys):
    """When mishmish can't reinstall itself, it shows the installer for this system."""
    monkeypatch.setattr(updater, "installed", lambda: Install("archive", "https://x.zip"))
    monkeypatch.setattr(updater, "upgrade_command", lambda i: None)
    args = SimpleNamespace(check=False, force=True)

    monkeypatch.setattr(updater, "on_windows", lambda: True)
    assert cli.cmd_update(args) == 1
    out = capsys.readouterr().out
    assert "irm https://" in out and "install.ps1" in out and "gh auth" not in out and "install.sh" not in out

    monkeypatch.setattr(updater, "on_windows", lambda: False)
    assert cli.cmd_update(args) == 1
    out = capsys.readouterr().out
    assert "curl -fsSL https://" in out and "install.sh" in out and "gh auth" not in out and "install.ps1" not in out


def test_update_is_listed():
    args = cli.build_parser().parse_args(["update", "--check"])
    assert args.func is cli.cmd_update and args.check


@pytest.mark.skipif(sys.platform == "win32", reason="Windows finishes an upgrade in a new cmd window instead")
def test_an_install_from_before_the_rename_moves_over(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    tools = tmp_path / "uv-tools"
    (tools / "minion-monster").mkdir(parents=True)
    which = lambda name: "/bin/uv" if name == "uv" else None
    uv_dir = lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, stdout=f"{tools}\n")
    old = Install("git", "https://github.com/spyamine/mishmish.git", "main", OLD, package="minion-monster")

    cmd = updater.upgrade_command(old, run=uv_dir, prefix=str(tools / "minion-monster"), which=which)
    assert cmd[:4] == ["/bin/uv", "tool", "install", "--force"] and "--reinstall-package" not in cmd
    assert cmd.cleanup == (tools / "minion-monster").resolve()

    ran = []
    code = updater.run_upgrade(cmd, run=lambda c, **k: ran.append(c) or subprocess.CompletedProcess(c, 0))
    assert code == 0 and ran == [list(cmd)] and not (tools / "minion-monster").exists()  # the old folder is gone

    failed = updater.upgrade_command(old, run=uv_dir, prefix=str(tools / "mishmish"), which=which)
    (tools / "minion-monster").mkdir()
    updater.run_upgrade(failed, run=lambda c, **k: subprocess.CompletedProcess(c, 1))
    assert (tools / "minion-monster").exists()  # a failed install leaves the old one alone


def test_installed_finds_the_old_package_name(monkeypatch):
    def distribution(name):
        if name != "minion-monster":
            raise updater.metadata.PackageNotFoundError(name)
        return SimpleNamespace(read_text=lambda f: json.dumps({"url": "https://g/r.git", "vcs_info": {
            "vcs": "git", "requested_revision": "main", "commit_id": OLD}}))
    monkeypatch.setattr(updater.metadata, "distribution", distribution)
    found = updater.installed()
    assert found.kind == "git" and found.package == "minion-monster" and found.commit == OLD


# ----------------------------------------------------------------------------- releases
TAGS = "\n".join(f"{OLD}\trefs/tags/{t}" for t in ("v0.2.0", "v0.10.0", "v0.9.1", "v1.0.0-rc1", "vnext", "v0.2.0.1"))


def fake_tags(out=TAGS, code=0):
    return lambda cmd, **k: subprocess.CompletedProcess(cmd, code, stdout=out, stderr="")


def test_the_newest_release_is_the_highest_version_not_the_last_alphabetically():
    assert updater.release_tags("u", run=fake_tags()) == ["v0.10.0", "v0.9.1", "v0.2.0"]  # only vX.Y.Z tags count
    assert updater.latest_release("u", run=fake_tags()) == "v0.10.0"
    assert updater.latest_release("u", run=fake_tags("")) is None
    with pytest.raises(RuntimeError, match="offline"):
        updater.release_tags("u", run=fake_tags(code=128))


def test_a_release_install_follows_the_newest_release_and_a_branch_install_its_branch():
    run = fake_tags()
    assert updater.followed_ref(Install("git", "u", "v0.2.0", OLD), run) == "v0.10.0"
    assert updater.followed_ref(Install("git", "u", "main", OLD), run) == "main"
    assert updater.followed_ref(Install("git", "u", OLD, OLD), run) == OLD
    assert updater.followed_ref(Install("git", "u", "v0.2.0", OLD), fake_tags(code=1)) == "v0.2.0"  # can't look: stay put


def test_check_looks_at_the_newest_release_tag(monkeypatch):
    seen = []
    monkeypatch.setattr(updater, "release_tags", lambda url, run=None: ["v0.3.0", "v0.2.0"])
    monkeypatch.setattr(updater, "latest_commit", lambda url, ref, run=None: seen.append(ref) or NEW)
    status = updater.check(Install("git", "u", "v0.2.0", OLD))
    assert seen == ["v0.3.0"] and status.ref == "v0.3.0" and status.available
    assert updater.spec_for(Install("git", "https://g/r.git", status.ref, OLD)) == "git+https://g/r.git@v0.3.0"


def test_the_notice_names_releases(monkeypatch):
    monkeypatch.setattr(updater, "release_tags", lambda url, run=None: ["v0.3.0"])
    monkeypatch.setattr(updater, "latest_commit", lambda url, ref, run=None: NEW)
    install = Install("git", "u", "v0.2.0", OLD)
    updater.check(install)
    assert "v0.2.0 → v0.3.0" in updater.notice(install)


def test_channels_can_be_switched(monkeypatch):
    monkeypatch.setattr(updater, "release_tags", lambda url, run=None: ["v0.3.0"])
    release = Install("git", "u", "v0.2.0", OLD)
    assert updater.retarget(release, None) is release
    assert updater.retarget(release, "main").ref == "main"
    assert updater.retarget(Install("git", "u", "main", OLD), "stable").ref == "v0.3.0"
    monkeypatch.setattr(updater, "release_tags", lambda url, run=None: [])
    with pytest.raises(RuntimeError, match="no release yet"):
        updater.retarget(release, "stable")


def test_update_main_switches_a_release_install_even_when_the_commit_is_the_same(monkeypatch, capsys):
    install = Install("git", "u", "v0.2.0", OLD)
    seen = []
    monkeypatch.setattr(updater, "installed", lambda: install)
    monkeypatch.setattr(updater, "check", lambda i: seen.append(i.ref) or Status(i, OLD, ref=i.ref))
    monkeypatch.setattr(updater, "changes", lambda old, new: [])
    ran = []
    monkeypatch.setattr(updater, "upgrade_command", lambda i: ran.append(i.ref) or ["pip", "install", "x"])
    monkeypatch.setattr(updater, "run_upgrade", lambda cmd: 0)
    code = cli.cmd_update(SimpleNamespace(check=False, force=False, main=True, stable=False))
    assert code == 0 and seen == ["main"] and ran == ["main"]


def test_update_stable_says_when_there_is_no_release(monkeypatch, capsys):
    monkeypatch.setattr(updater, "installed", lambda: Install("git", "u", "main", OLD))
    monkeypatch.setattr(updater, "release_tags", lambda url, run=None: [])
    assert cli.cmd_update(SimpleNamespace(check=False, force=False, main=False, stable=True)) == 1
    assert "no release yet" in capsys.readouterr().out
