"""A stand-in for the `claude` program, for the demo's missions. It speaks Claude Code's own stream format, so Mishmish runs
it, checks it and records it like the real one. It really edits the files, and Mishmish really runs the tests."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

CARDS = '''

def with_gift_card(amount, card):
    """What is left to pay, and what is left on the card."""
    used = min(amount, card)
    return amount - used, card - used
'''
TESTS = '''

def test_a_gift_card_pays_part_of_the_order():
    assert with_gift_card(80, 30) == (50, 0)


def test_what_is_left_stays_on_the_card():
    assert with_gift_card(20, 30) == (0, 10)
'''


def out(**event) -> None:
    print(json.dumps(event), flush=True)


def usage() -> dict:
    hour = 3600
    now = time.time()
    return {"five_hour": {"utilization": 0.34, "resetsAt": now + 3 * hour}, "seven_day": {"utilization": 0.18, "resetsAt": now + 90 * hour}}


def answer_controls() -> None:
    """Mishmish asks how much of the plan is used."""
    for line in sys.stdin:
        asked = json.loads(line)
        limits = {name: {"utilization": round(w["utilization"] * 100), "resets_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(w["resetsAt"]))}
                  for name, w in usage().items()}
        out(type="control_response", response={"request_id": asked["request_id"], "subtype": "success", "response":
            {"rate_limits_available": True, "rate_limits": limits, "subscription_type": "demo"}})


def work(prompt: str) -> str:
    if "gift card to the cart" in prompt:
        cart = Path("cart.py")
        cart.write_text(cart.read_text() + CARDS)
        return "Added with_gift_card to cart.py."
    if "Test gift cards" in prompt:
        tests = Path("test_cart.py")
        tests.write_text(tests.read_text().replace("import total", "import total, with_gift_card") + TESTS)
        return "Added two tests for gift cards."
    return "The post reads well. The sale dates match."


def main() -> None:
    if "--version" in sys.argv:
        return print("2.1.317 (demo)")
    if "auth" in sys.argv:
        return print(json.dumps({"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "demo"}))
    if "--input-format" in sys.argv:
        return answer_controls()
    prompt = sys.stdin.read()
    out(type="system", subtype="init", session_id=f"demo-{os.getpid()}", model="demo")
    out(type="rate_limit_event", rate_limit_info={"status": "allowed", "unifiedWindows": usage()})
    time.sleep(float(os.environ.get("DEMO_WORK_SECONDS", "3")))
    report = work(prompt)
    out(type="assistant", message={"content": [{"type": "text", "text": report}]})
    out(type="result", subtype="success", is_error=False, result=report)


main()
