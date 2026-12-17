import inspect
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from mishmish import skills, tools
from mishmish.workspace import DEFAULT_CONFIG, Workspace


@pytest.fixture(scope="session")
def no_ollama_here():
    """An address that answers "not available" at once. A closed port does the same on macOS and Linux, but Windows
    takes seconds to give up on one, and some tests ask many times."""
    class Unavailable(BaseHTTPRequestHandler):
        def _no(self):
            self.send_error(503)
        do_GET = do_POST = do_DELETE = _no

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Unavailable)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(autouse=True)
def isolated_computer(tmp_path_factory, monkeypatch, no_ollama_here):
    """No test may touch this computer's real brains, accounts, hive or local models."""
    home = tmp_path_factory.mktemp("brains-home")
    monkeypatch.setenv("MISHMISH_BRAINS_HOME", str(home))
    monkeypatch.setenv("MISHMISH_HIVE", str(home / "hive"))
    monkeypatch.setenv("MISHMISH_VOICE_HOME", str(home / "voice"))  # never the real Whisper setup or its downloads
    (home / "builtin-skills").mkdir()  # like the hive: a test sees only the skills it made (test_voice opts back in)
    monkeypatch.setattr(skills, "builtin_dir", lambda: home / "builtin-skills")
    monkeypatch.setenv("MISHMISH_OLLAMA_URL", no_ollama_here)  # an Ollama that is never there
    monkeypatch.setenv("MISHMISH_CLAUDE_COMMAND", "definitely-not-claude")
    monkeypatch.setenv("CODEX_HOME", str(home / "codex"))  # the real ~/.codex holds this computer's real usage
    bin_dir = home / "bin"  # aliases are made here, never next to the real mishmish command
    bin_dir.mkdir()
    (bin_dir / ("mishmish.exe" if sys.platform == "win32" else "mishmish")).write_text("the mishmish launcher", encoding="utf-8")
    monkeypatch.setenv("MISHMISH_ALIAS_DIR", str(bin_dir))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    tools.set_turn(None)  # thread-local: a channel test must not leak into the next test


def link(ws, channel="telegram", person=7):
    """This chat account is the owner's, as if they had paired it."""
    allowed = {*ws.config[channel]["allowed_user_ids"], person}
    ws.save_config({channel: {"allowed_user_ids": sorted(allowed)}, "owner": {"accounts": {channel: {str(person): "you"}}}})


def as_owner(ws, channel="telegram", person=7, session=None, approver=None):
    """From here on, this thread works for the owner writing from their own linked private chat."""
    link(ws, channel, person)
    tools.set_turn(channel, session, approver, person, private=True)


@pytest.fixture(autouse=True)
def old_defaults(request, monkeypatch):
    """Most tests were written when the terminal never asked and Codex ran without a sandbox. The real defaults are
    careful and sandboxed now, so every test starts from the old ones, unless it is marked `real_defaults`."""
    if request.node.get_closest_marker("real_defaults"):
        return
    monkeypatch.setitem(DEFAULT_CONFIG["safety"], "mode", "free")
    monkeypatch.setitem(DEFAULT_CONFIG["codex"], "bypass_sandbox", True)


@pytest.fixture
def ws(tmp_path, monkeypatch):
    for var in ("MISHMISH_HOME", "MINION_HOME", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "DISCORD_BOT_TOKEN", "DISCORD_WEBHOOK_URL"):
        monkeypatch.delenv(var, raising=False)
    return Workspace.create(tmp_path / ".mishmish")


# Fake `codex` and `claude` programs are written as `#!python` scripts, which Windows can't run. Those tests prove
# the same logic on macOS and Linux, so on Windows they are skipped, loudly, instead of hanging or failing.
SCRIPT_FIXTURES = {"fake_codex", "fake_claude", "claude"}


def pytest_collection_modifyitems(config, items):
    if sys.platform != "win32":
        return
    skip = pytest.mark.skip(reason="needs a #! script as a fake program, which Windows can't run")
    for item in items:
        try:
            source = inspect.getsource(item.function)
            writes_a_script = "#!" in source or "_program(" in source
        except (OSError, TypeError, AttributeError):
            writes_a_script = False
        if writes_a_script or SCRIPT_FIXTURES & set(getattr(item, "fixturenames", ())):
            item.add_marker(skip)
