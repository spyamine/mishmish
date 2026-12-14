"""Bounded JSON-lines exchanges with a vendor CLI in an empty working directory."""

import json
import queue
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager


@contextmanager
def json_stdio(command: list[str], env: dict, timeout: float = 12):
    with tempfile.TemporaryDirectory() as cwd:
        with subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace") as proc:
            messages = queue.Queue()
            deadline = time.monotonic() + timeout

            def read() -> None:
                try:
                    for line in proc.stdout:
                        try:
                            message = json.loads(line)
                        except ValueError:
                            continue
                        if isinstance(message, dict):
                            messages.put(message)
                finally:
                    messages.put(None)

            def exchange(message: dict, matches=None) -> dict:
                proc.stdin.write(json.dumps(message) + "\n")
                proc.stdin.flush()
                while matches and (remaining := deadline - time.monotonic()) > 0:
                    try:
                        reply = messages.get(timeout=remaining)
                    except queue.Empty:
                        break
                    if reply is None:
                        break
                    if matches(reply):
                        return reply
                return {}

            reader = threading.Thread(target=read, daemon=True)
            reader.start()
            try:
                yield exchange
            finally:
                proc.kill()
                reader.join(timeout=1)
