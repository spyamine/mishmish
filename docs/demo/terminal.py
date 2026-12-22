"""Record a real `mishmish chat` in the demo's world: what it wrote, and when. Someone types the lines below.

    python docs/demo/terminal.py WORLD OUT.json     (after world.py, with brain.py running)
"""

from __future__ import annotations

import fcntl
import json
import os
import pty
import re
import select
import struct
import sys
import termios
import time
from pathlib import Path

from world import environment

COLS, ROWS = 92, 27
# (what must be on the screen first, what is typed then, seconds of rest before typing)
LINES = [("/ for commands", "The coupon takes 10 euros off, not 10%. Can you fix it?", 1.5),
         ("all 6 tests pass", "Send the preview", 3.0),
         ("Waiting for your answer", "y", 2.5),
         ("hasn't changed", "", 3.5)]
LIMIT = 30  # seconds to wait for any one of them


def plain(events: list) -> str:
    text = re.sub(r"\x1b(\[[0-9;?]*[a-zA-Z]|\][^\x07]*\x07|[=>78])", "", "".join(text for _, text in events))
    return "\n".join(dict.fromkeys(line.strip() for line in re.split(r"[\r\n]+", text) if line.strip()))


def record(home: Path) -> list:
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(home / "projects/shop")
        os.execve(home / "bin/mishmish", ["mishmish", "chat", "--no-channels"], environment(home))
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
    began, events, fresh = time.time(), [], b""

    def listen(seconds: float) -> None:
        nonlocal fresh
        until = time.time() + seconds
        while (left := until - time.time()) > 0:
            if select.select([fd], [], [], left)[0]:
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    return
                if b"\x1b[6n" in data:
                    os.write(fd, b"\x1b[%d;1R" % ROWS)  # where the cursor is, which a terminal answers
                events.append((time.time() - began, data.decode("utf-8", "replace")))
                fresh += data

    try:
        for wanted, text, rest in LINES:
            asked = time.time()
            while wanted.encode() not in fresh:
                if time.time() - asked > LIMIT:
                    sys.exit(f"Never saw {wanted!r}. The end was:\n{plain(events)[-3000:]}")
                listen(0.1)
            listen(rest)
            fresh = b""
            for letter in text:
                os.write(fd, letter.encode())
                listen(0.045)
            if text:
                listen(0.4)
                os.write(fd, b"\r")
    finally:
        os.kill(pid, 15)
        os.close(fd)
        os.waitpid(pid, 0)
    return events


if __name__ == "__main__":
    home, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
    events = [(at, text.replace(str(home), "~")) for at, text in record(home)]
    out.write_text(json.dumps({"cols": COLS, "rows": ROWS, "events": events}), encoding="utf-8")
    print(f"{len(events)} pieces, {events[-1][0]:.1f}s")
