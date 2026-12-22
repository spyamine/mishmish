"""The scripted brain of the demo. It answers like an OpenAI-compatible server, so the app itself is real: its tools, its
questions, its tests and its files. Only the words come from here, and no account and no network are used."""

from __future__ import annotations

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FIX = {"path": "cart.py", "old_text": "return total - coupon", "new_text": "return total * (100 - coupon) / 100"}

# What you type starts with this -> what the brain does, one step for each call: (words, tool, arguments).
SCRIPT = {
    "The coupon": [
        ("Ooh, a weed in the cart! Let me dig.", "read_file", {"path": "cart.py"}),
        ("", "bash", {"command": "pytest"}),
        ("Found it: the coupon is taken off as money, not as a percentage.", "edit_file", FIX),
        ("", "bash", {"command": "pytest"}),
        ("Fixed! A 10% coupon on 80.00 now gives 72.00, and all 6 tests pass.", None, None),
    ],
    "Send the preview": [
        ("The preview is ready. This one leaves your computer, so I ask first.", "bash",
         {"command": "./deploy.sh preview", "description": "Sending the preview to the test site"}),
        ("Done! The preview is on the test site. The real shop hasn't changed.", None, None),
    ],
}


def reply(messages: list[dict]) -> dict:
    start = max((i for i, m in enumerate(messages) if m["role"] == "user"), default=0)
    asked = messages[start]["content"] if messages else ""
    steps = next((steps for key, steps in SCRIPT.items() if key in str(asked)), None)
    if not steps:
        return {"role": "assistant", "content": "NOTHING"}
    done = sum(m["role"] == "assistant" for m in messages[start:])
    words, tool, args = steps[min(done, len(steps) - 1)]
    message = {"role": "assistant", "content": words}
    if tool:
        message["tool_calls"] = [{"id": f"call{len(messages)}", "type": "function",
                                  "function": {"name": tool, "arguments": json.dumps(args)}}]
    return message


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        time.sleep(1.2)  # thinking
        message = reply(body["messages"])
        data = json.dumps({"id": "demo", "object": "chat.completion", "created": int(time.time()), "model": body["model"],
                           "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}],
                           "usage": {"prompt_tokens": 900, "completion_tokens": 60, "total_tokens": 960}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
