"""Pasting several lines into the terminal chat: they stay one message, and only Enter sends it."""

import json
import os
import re
import select
import struct
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from prompt_toolkit import PromptSession
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from mishmish.channels.terminal import _Live, _Questions

PASTE_START, PASTE_END = "\x1b[200~", "\x1b[201~"
SRC = str(Path(__file__).resolve().parent.parent / "src")


def typed(keys: str) -> str:
    """What the prompt returns when these keys arrive, as they would from a terminal."""
    with create_pipe_input() as pipe:
        pipe.send_text(keys)
        return _Live(PromptSession(input=pipe, output=DummyOutput())).read()


def test_a_pasted_block_is_one_message():
    assert typed(f"{PASTE_START}one\ntwo\nthree{PASTE_END}\r") == "one\ntwo\nthree"


def test_windows_line_endings_in_a_paste_become_plain_newlines():
    assert typed(f"{PASTE_START}one\r\ntwo\rthree{PASTE_END}\r") == "one\ntwo\nthree"


def test_you_can_keep_typing_after_a_paste_and_only_enter_sends():
    assert typed(f"look at this: {PASTE_START}one\ntwo\n{PASTE_END}thanks\r") == "look at this: one\ntwo\nthanks"


def test_alt_enter_starts_a_new_line_without_sending():
    assert typed("one\x1b\rtwo\r") == "one\ntwo"


def test_enter_pressed_while_the_box_is_not_up_still_sends():
    assert typed("typed ahead\n") == "typed ahead"  # the terminal turns Enter into \\n at those moments


def test_a_typed_line_still_sends_on_enter():
    assert typed("hello\r") == "hello"


@pytest.mark.parametrize("paste", ["y\nn", "y\nsomething else", "1\n2"])
def test_a_pasted_block_never_answers_an_allow_question(paste):
    questions = _Questions(_Live())
    questions._waiting = object()  # a question is open: offer() must turn this down without touching it
    assert questions.offer(paste) is False


# The rest runs the real chat loop in a real pseudo-terminal. A pipe can't show this bug: a terminal only marks a paste
# when the program has asked it to, so "did we ask?" is half of what's under test.

CHAT = textwrap.dedent("""\
    import json, sys, time
    from pathlib import Path

    from mishmish import tools
    from mishmish.agent import Agent
    from mishmish.channels.terminal import run_terminal
    from mishmish.providers.base import Provider, Step, ToolCall
    from mishmish.workspace import Workspace

    root, log = Path(sys.argv[1]), Path(sys.argv[2])

    def record(entry):
        with log.open("a") as f:
            f.write(json.dumps(entry) + "\\n")

    class Fake(Provider):
        name = "anthropic"

        def add_user_message(self, messages, text):
            messages.append({"role": "user", "content": text})
            record(text)

        def step(self, system, messages, tools_):
            text = messages[-1]["content"]
            if text == "ask for a secret":
                record({"secret": tools.SECRET_PROMPT("Secret please: ")})
            if text == "be slow":
                time.sleep(1.5)
            if text == "use a tool":
                messages.append({"role": "assistant", "content": []})
                return Step("", [ToolCall("t1", "bash", {"command": "touch made-by-tool"})], done=False)
            messages.append({"role": "assistant", "content": [{"type": "text", "text": "REPLY-OK"}]})
            return Step("REPLY-OK", done=True)

        def add_tool_results(self, messages, results):
            pass

        def pending_tool_calls(self, messages):
            return []

    ws = Workspace.create(root)
    ws.config["safety"]["mode"] = "careful"  # so that a shell command has to ask
    (root / "BOOTSTRAP.md").unlink(missing_ok=True)
    run_terminal(Agent(ws, provider=Fake()))
""")


class Chat:
    """`mishmish chat` with a fake brain, in a pseudo-terminal we type into."""

    def __init__(self, tmp_path):
        pty = pytest.importorskip("pty")
        import fcntl
        import termios

        self.log, self.screen = tmp_path / "said.jsonl", b""
        self.master, slave = pty.openpty()
        self.resize(80, 24)
        script = tmp_path / "chat.py"
        script.write_text(CHAT, encoding="utf-8")
        self.process = subprocess.Popen(
            [sys.executable, str(script), str(tmp_path / ".mishmish"), str(self.log)],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True, start_new_session=True,
            preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),  # its own terminal, so /dev/tty works as for you
            env={**os.environ, "PYTHONPATH": SRC, "TERM": "xterm-256color", "NO_COLOR": "1"},
        )
        os.close(slave)
        self.wait_until(lambda: "you ›".encode() in self.screen, "the prompt")  # plain "you" is in some greetings

    def pump(self, seconds=0.05):
        ready, _, _ = select.select([self.master], [], [], seconds)
        if ready:
            try:
                data = os.read(self.master, 65536)
            except OSError:
                return
            self.screen += data
            if b"\x1b[6n" in data:  # where's the cursor? a real terminal answers this
                os.write(self.master, b"\x1b[1;1R")

    def wait_until(self, condition, what, timeout=10):
        deadline = time.monotonic() + timeout
        while not condition():
            assert time.monotonic() < deadline, f"never saw {what}. Screen: {self.screen[-1500:]!r}"
            self.pump()

    def send(self, text):
        os.write(self.master, text.encode())

    def resize(self, width, height):
        import fcntl
        import termios

        fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", height, width, 0, 0))

    def said(self):
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()] if self.log.exists() else []

    def expect_said(self, entry):
        self.wait_until(lambda: entry in self.said(), repr(entry))

    def close(self):
        self.process.kill()
        deadline = time.monotonic() + 10
        while self.process.poll() is None and time.monotonic() < deadline:
            self.pump()  # macOS keeps it from ending until what it printed last is read, as a real terminal does
        self.process.wait(1)
        os.close(self.master)


@pytest.fixture
def chat(tmp_path):
    chat = Chat(tmp_path)
    yield chat
    chat.close()


def test_the_chat_asks_the_terminal_to_mark_pastes(chat):
    chat.wait_until(lambda: b"\x1b[?2004h" in chat.screen, "the request for marked pastes")


def test_typing_slash_shows_commands_and_arrow_keys_choose_one(chat):
    chat.send("/")
    chat.wait_until(lambda: b"/alias" in chat.screen and b"/brain" in chat.screen, "the command menu")
    assert chat.said() == []
    chat.send("histx\x7f")
    chat.wait_until(lambda: b"List saved chats" in chat.screen, "the matching history command")
    chat.screen = b""
    chat.resize(42, 18)
    chat.wait_until(lambda: b"/history" in chat.screen, "the command menu redrawn after resizing")
    chat.send("\x1b[B\r")
    chat.wait_until(lambda: b"No saved chats yet" in chat.screen, "the history command running")
    assert chat.said() == []


def test_resizing_preserves_a_wrapped_draft(chat):
    draft = "A draft that wraps to multiple lines in a narrower terminal"
    chat.send(draft)
    chat.wait_until(lambda: draft.encode() in chat.screen, "the draft")
    chat.screen = b""
    chat.resize(30, 16)
    chat.wait_until(lambda: b"/ for commands" in chat.screen, "the footer redrawn after resizing")
    assert chat.said() == []
    chat.send("\r")
    chat.expect_said(draft)


def test_a_paste_in_the_real_chat_is_one_message_and_waits_for_enter(chat):
    chat.send(f"{PASTE_START}one\ntwo\nthree\n{PASTE_END}")
    time.sleep(0.5)
    chat.pump()
    assert chat.said() == []  # pasted, not sent
    chat.send("\r")
    chat.expect_said("one\ntwo\nthree")
    assert chat.said() == ["one\ntwo\nthree"]


def test_alt_enter_in_the_real_chat_starts_a_new_line(chat):
    chat.send("one\x1b\r")
    time.sleep(0.5)
    chat.pump()
    assert chat.said() == []
    chat.send("two\r")
    chat.expect_said("one\ntwo")


def test_a_paste_while_it_works_is_a_single_note(chat):
    chat.send("be slow\r")
    chat.expect_said("be slow")
    chat.send(f"{PASTE_START}/usr/bin/thing failed\nsecond line{PASTE_END}\r")
    chat.wait_until(lambda: b"noted" in chat.screen, "the note being taken, not refused as a command")


def test_what_you_are_typing_survives_a_reply_arriving(chat):
    chat.send("be slow\r")
    chat.expect_said("be slow")
    chat.send("half a tho")
    chat.wait_until(lambda: b"REPLY-OK" in chat.screen, "the reply")
    chat.send("ught\r")
    chat.expect_said("half a thought")


def test_a_secret_is_asked_from_the_running_turn_without_entering_the_chat(chat):
    chat.send("ask for a secret\r")
    chat.wait_until(lambda: b"Secret please:" in chat.screen, "the hidden prompt")
    chat.send("hunter2\n")
    chat.expect_said({"secret": "hunter2"})
    chat.wait_until(lambda: b"REPLY-OK" in chat.screen, "the turn finishing")
    assert b"hunter2" not in chat.screen  # hidden
    chat.send("still here\r")
    chat.expect_said("still here")  # and the prompt came back


def test_heartbeat_command_runs_and_the_prompt_comes_back(chat):
    chat.send("/heartbeat\r")
    chat.wait_until(lambda: b"heartbeat" in re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]", b"", chat.screen).split(b"/heartbeat")[-1],
                    "the heartbeat result")
    chat.send("after\r")
    chat.expect_said("after")


def test_the_footer_says_what_is_happening(chat):
    chat.wait_until(lambda: b"/ for commands" in chat.screen, "the idle hint")
    chat.send("be slow\r")
    chat.wait_until(lambda: b"Working" in chat.screen and b"/stop" in chat.screen, "the working line under the box")


def test_what_you_sent_stays_in_the_conversation_but_a_long_paste_is_shortened(chat):
    lines = [f"pasted line {i}" for i in range(40)]
    chat.send(PASTE_START + "\n".join(lines) + PASTE_END + "\r")
    chat.expect_said("\n".join(lines))  # the brain gets every line
    chat.wait_until(lambda: b"28 more lines" in chat.screen, "the shortened message")


def test_a_paste_does_not_answer_a_question_in_the_real_chat(chat):
    chat.send("use a tool\r")
    chat.wait_until(lambda: b"Waiting for your answer" in chat.screen, "the question")
    chat.send(f"{PASTE_START}y\nyes{PASTE_END}\r")
    chat.wait_until(lambda: b"noted" in chat.screen, "the paste being treated as a note")
    assert not (Path(chat.log).parent / ".mishmish" / "made-by-tool").exists()
    chat.send("n\r")
    chat.wait_until(lambda: b"REPLY-OK" in chat.screen, "the run carrying on without approval")


def test_ctrl_d_says_goodbye_cleanly(chat):
    chat.send("\x04")
    chat.wait_until(lambda: b"Bye!" in chat.screen, "the goodbye")
    chat.process.wait(5)
    assert chat.process.returncode == 0


def test_ctrl_c_stops_a_run_and_the_chat_carries_on(chat):
    chat.send("be slow\r")
    chat.expect_said("be slow")
    chat.send("\x03")
    chat.wait_until(lambda: b"stopping after the current step" in chat.screen, "the stop notice")
    time.sleep(2)  # longer than "be slow". Sent any sooner, this would rightly be a note for the run that's still ending
    chat.send("next\r")
    chat.expect_said("next")


def test_ctrl_c_at_an_idle_prompt_quits(chat):
    chat.send("\x03")
    chat.wait_until(lambda: b"Bye!" in chat.screen, "the goodbye")
    chat.process.wait(5)


def test_typing_commands_on_shows_the_command_at_the_next_step(chat):
    chat.send("use a tool\r")  # the chat is in careful mode, so this one stops to ask
    chat.wait_until(lambda: b"Allow?" in chat.screen, "the question")
    chat.send("n\r")
    chat.wait_until(lambda: b"REPLY-OK" in chat.screen or b"digging in the soil" in chat.screen, "the step")
    chat.wait_until(lambda: b"digging in the soil" in chat.screen, "the step")
    before = chat.screen.split(b"Allow?")[-1]
    assert b"$ touch made-by-tool" not in before  # hidden until you ask
    chat.send("/commands on\r")
    chat.wait_until(lambda: b"Commands are showing" in chat.screen, "the answer")
    assert "/commands on" not in [line for line in chat.said() if isinstance(line, str)]  # it never reached the brain
    chat.screen = b""
    chat.send("use a tool\r")
    chat.wait_until(lambda: b"$ touch made-by-tool" in chat.screen, "the command next to the step")


def test_commands_on_works_while_it_is_working(chat):
    chat.send("be slow\r")
    chat.expect_said("be slow")
    chat.send("/commands on\r")
    chat.wait_until(lambda: b"Commands are showing" in chat.screen, "the answer")
    assert "/commands on" not in [line for line in chat.said() if isinstance(line, str)]  # not taken as a note for the brain
