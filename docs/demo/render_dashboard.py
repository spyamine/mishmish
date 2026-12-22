"""Use the real dashboard in the demo's world, and make a GIF of it.

    python docs/demo/render_dashboard.py WORLD WORK_FOLDER OUT.gif     (after world.py WORLD --fixed)

Every click is a real one. Only two things are drawn on top: the pointer, and ~ in place of the demo's home folder."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

from gif import browse, make
from world import environment

SIZE, PORT, LIMIT = "1100x720", "7793", 60
HELPERS = """
window.demo = { x: 560, y: 420,
  find: (label) => [...document.querySelectorAll('main button')].find((b) => b.offsetParent && b.textContent.trim() === label),
  shorten() {
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) if (walk.currentNode.data.includes(HOME)) walk.currentNode.data = walk.currentNode.data.replaceAll(HOME, '~');
  },
  tidy() {
    let dot = document.getElementById('demo-pointer');
    if (!dot) { dot = document.createElement('div'); dot.id = 'demo-pointer'; document.body.append(dot); }
    dot.innerHTML = '<svg width="22" height="28" viewBox="0 0 22 28"><path d="M2 2v20l5-5 4 9 4-2-4-8h7z" fill="#fff" stroke="#111" stroke-width="1.6"/></svg>';
    dot.style.cssText = `position:fixed;z-index:99;pointer-events:none;left:${demo.x}px;top:${demo.y}px`;
    return 'ok';
  },
  move(label, part, first) {
    const box = demo.find(label).getBoundingClientRect();
    if (first) demo.from = [demo.x, demo.y];
    const ease = part * part * (3 - 2 * part), to = [box.x + box.width / 2, box.y + box.height / 2];
    demo.x = demo.from[0] + (to[0] - demo.from[0]) * ease; demo.y = demo.from[1] + (to[1] - demo.from[1]) * ease;
    return demo.tidy();
  },
  aside() { demo.x = 640; demo.y = 600; return demo.tidy(); } };
demo.shorten();
// Runs before the page is painted, so no picture can catch the folder this was made in.
new MutationObserver(demo.shorten).observe(document.body, { childList: true, subtree: true, characterData: true }); 'ok'
"""

home, work, out = (Path(value).resolve() for value in sys.argv[1:4])
work.mkdir(parents=True, exist_ok=True)
frames: list[tuple[Path, float]] = []


def shot(seconds: float, js: str = "demo.tidy()") -> list[list[str]]:
    path = work / f"d{len(frames):04}.png"
    frames.append((path, seconds))
    return [["js", js], ["screenshot", "--viewport", str(path)]]


def there(label: str) -> bool:
    return "FOUND" in browse(["js", f"demo.find({json.dumps(label)}) ? 'FO' + 'UND' : 'no'"], again=3)


def click(label: str, read: float) -> None:
    """Look at the page for `read` seconds, then go to the button and press it."""
    browse(*shot(read), *(step for n in range(1, 8) for step in shot(0.06, f"demo.move({json.dumps(label)}, {n / 7}, {json.dumps(n == 1)})")), *shot(0.35), again=3)
    browse(["js", f"demo.find({json.dumps(label)}).click(); 'ok'"])
    time.sleep(0.6)


def watch(label: str, gone: bool = False) -> None:
    """Follow the page until it offers this button, or no longer does."""
    browse(["js", "demo.aside()"])
    until = time.time() + LIMIT
    while there(label) == gone:
        if time.time() > until:
            sys.exit(f"The page never changed about {label!r}. See the last picture, {frames[-1][0]}")
        browse(*shot(0.5), again=3)
        time.sleep(0.2)


app = subprocess.Popen([home / "bin/mishmish", "dashboard", "--no-open", "--port", PORT], cwd=home / "projects/shop", text=True,
                       env={**environment(home), "PYTHONUNBUFFERED": "1", "DEMO_WORK_SECONDS": "3"}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
try:
    link = next(found.group(0) for line in app.stdout if (found := re.search(r"http://127[^\s\x1b]+", line)))
    browse(["viewport", SIZE, "--scale", "2"], ["goto", link])
    time.sleep(2)  # the page may load once more by itself, which would take the helpers away
    browse(["js", HELPERS.replace("HOME", json.dumps(str(home)))])
    click("Open it", 2.5)
    click("Approve this plan", 3.5)
    click("Start", 1.2)
    watch("Yes")
    click("Yes", 3.0)
    click("Resume", 1.5)
    watch("Pause", gone=True)
    time.sleep(1)
    browse(*shot(3.5), again=3)
finally:
    app.terminate()
    app.wait()
make(frames, out, 1000)
