"""Pictures into a GIF, and the browser that takes them (gstack's `browse`, or set BROWSE to another copy of it)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

BROWSE = os.environ.get("BROWSE") or str(Path.home() / ".claude/skills/gstack/browse/dist/browse")

OWN_TAB = {**os.environ, "BROWSE_SESSION": f"mishmish-demo-{os.getpid()}"}  # or a call may land on another tab


def browse(*steps: list[str], again: int = 0) -> str:
    """Run the steps in one go. `again`: how often to retry on a computer too busy to answer, for steps that may be repeated."""
    done = subprocess.run([BROWSE, "chain"], input=json.dumps(steps), capture_output=True, text=True, timeout=100, env=OWN_TAB)
    said = done.stdout + done.stderr
    if done.returncode == 0 and "ERROR" not in done.stdout:
        return done.stdout
    if again and ("timed out" in said or "Timeout" in said):
        time.sleep(2)
        return browse(*steps, again=again - 1)
    sys.exit(f"The browser stopped: {said[-800:]}")


def make(frames: list[tuple[Path, float]], out: Path, width: int, colors: int = 256) -> None:
    """`frames`: each picture and the seconds it stays. The same picture twice in a row becomes one."""
    kept: list[list] = []
    for picture, seconds in frames:
        if kept and picture.read_bytes() == kept[-1][0].read_bytes():
            kept[-1][1] += seconds
        else:
            kept.append([picture, seconds])
    listing = out.with_suffix(".txt")
    listing.write_text("".join(f"file '{p.resolve()}'\nduration {s:.3f}\n" for p, s in kept) + f"file '{kept[-1][0].resolve()}'\n")
    look = (f"scale={width}:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors={colors}:stats_mode=full[p];"
            "[b][p]paletteuse=dither=none:diff_mode=rectangle")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", listing, "-vf", look, "-fps_mode", "vfr", out], check=True)
    listing.unlink()
    print(f"{out}: {len(kept)} pictures, {sum(s for _, s in kept):.1f}s, {out.stat().st_size / 1024:.0f} KB")
