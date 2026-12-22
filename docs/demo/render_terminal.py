"""Turn a recording of terminal.py into a GIF.   python docs/demo/render_terminal.py CAST.json XTERM_FOLDER WORK_FOLDER OUT.gif

XTERM_FOLDER is the unpacked npm package @xterm/xterm. Nothing is changed but the speed."""

from __future__ import annotations

import functools
import json
import re
import shutil
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from gif import browse, make

STEP, SPEED, LAST = 0.2, 1.25, 3.0  # seconds between pictures, how much faster it plays, how long the end stays

BATCH = 12  # small, so that a busy computer finishes each in time


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


cast, xterm, work, out = map(Path, sys.argv[1:5])
work.mkdir(parents=True, exist_ok=True)
for source in (Path(__file__).with_name("player.html"), xterm / "lib/xterm.js", xterm / "css/xterm.css"):
    shutil.copy(source, work / source.name)
if cast.resolve() != (work / "cast.json").resolve():
    shutil.copy(cast, work / "cast.json")
events = json.loads(cast.read_text(encoding="utf-8"))["events"]
start = next(i for i, (_, text) in enumerate(events) if "for commands" in text) + 1

points, i = [], start
while i < len(events):  # the pieces that came within one step share a picture
    j = i
    while j < len(events) and events[j][0] < events[i][0] + STEP:
        j += 1
    points.append((i, events[i][0]))
    i = j
points.append((len(events), events[-1][0]))

server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(work)))
threading.Thread(target=server.serve_forever, daemon=True).start()
page = ["goto", f"http://127.0.0.1:{server.server_port}/player.html"]
size = "(() => { const box = document.getElementById('window'); return `size=${box.offsetWidth}x${box.offsetHeight}`; })()"
found = re.search(r"size=(\d+x\d+)", browse(["viewport", "1000x700", "--scale", "2"], page, ["js", "await ready"], ["js", size]))
browse(["viewport", found.group(1), "--scale", "2"], page, ["js", "await ready"])  # the window fills the picture
shots = [work / f"t{n:04}.png" for n in range(len(points))]
for part in range(0, len(points), BATCH):
    browse(*(step for (upto, _), shot in list(zip(points, shots))[part:part + BATCH]
             for step in (["js", f"await play({upto})"], ["screenshot", "--viewport", str(shot)])), again=3)
times = [at for _, at in points]
make([(shot, (after - at) / SPEED) for shot, at, after in zip(shots, times, times[1:])] + [(shots[-1], LAST)], out, 1000)
