"""Something to double-click, so nobody needs a terminal to open their mishmish.

`mishmish launcher` puts it on the Desktop, and the installers call this for you. It runs `mishmish dashboard --pick`, which
opens the last project, or a page for creating one. A second double-click reaches the dashboard already running.
"""

from __future__ import annotations

import plistlib
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

from .garden import LOGO_PNG

NAME = "Mishmish"
BUNDLE_ID = "com.mishmish.launcher"
Runner = Callable[..., subprocess.CompletedProcess]


class LauncherError(RuntimeError):
    pass


def command() -> list[str]:
    """This very Python, so it keeps working when nothing is on the PATH, as with anything opened from the Desktop."""
    return [sys.executable, "-m", "mishmish", "dashboard", "--pick"]


def desktop_dir(platform: str = sys.platform, run: Runner = subprocess.run) -> Path:
    if platform == "win32":  # OneDrive often moves the Desktop, so ask Windows where it is
        out = run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"], capture_output=True, text=True)
        if out.returncode == 0 and out.stdout.strip():
            return Path(out.stdout.strip())
    return Path.home() / "Desktop"


def path_for(desktop: Path, platform: str = sys.platform) -> Path:
    if platform == "darwin":
        return desktop / f"{NAME}.app"
    return desktop / (f"{NAME}.lnk" if platform == "win32" else f"{NAME}.desktop")


def _mac_script(cmd: list[str]) -> str:
    """Opened from Finder, a program gets a bare PATH and wouldn't find codex, claude or git. So ask the login shell.

    It starts the dashboard and exits. If the app stayed open, macOS would only bring it forward on the next double-click,
    and nothing would run to show you the page. Standard output stays out of the log because it has the private link in it.
    """
    return f"""#!/bin/bash
# Made by `mishmish launcher`. Run it again to rebuild this.
found="$("${{SHELL:-/bin/zsh}}" -lic 'printf "\\n__MISHMISH_PATH__%s\\n" "$PATH"' </dev/null 2>/dev/null | sed -n 's/^__MISHMISH_PATH__//p')"
export PATH="$found:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
log="$HOME/.mishmish-brains/launcher.log"
mkdir -p "$(dirname "$log")"
cd "$HOME"
nohup {shlex.join(cmd)} >/dev/null 2>>"$log" &
"""


def _mac_icon(resources: Path, run: Runner) -> str | None:
    """A nice-to-have: without the tools for it, the app still works with a plain icon."""
    if not (shutil.which("sips") and shutil.which("iconutil")):
        return None
    with tempfile.TemporaryDirectory() as folder:
        iconset = Path(folder) / "icon.iconset"
        iconset.mkdir()
        try:
            for size in (16, 32, 128, 256, 512):
                for scale, suffix in ((1, ""), (2, "@2x")):
                    target = iconset / f"icon_{size}x{size}{suffix}.png"
                    run(["sips", "-z", str(size * scale), str(size * scale), str(LOGO_PNG), "--out", str(target)],
                        capture_output=True, check=True)
            run(["iconutil", "-c", "icns", str(iconset), "-o", str(resources / "icon.icns")], capture_output=True, check=True)
        except (OSError, subprocess.SubprocessError):
            return None
    return "icon"


def _make_mac(target: Path, cmd: list[str], run: Runner) -> None:
    if target.exists():
        try:
            mine = plistlib.loads((target / "Contents" / "Info.plist").read_bytes()).get("CFBundleIdentifier") == BUNDLE_ID
        except (OSError, ValueError):
            mine = False
        if not mine:  # never replace something we didn't make
            raise LauncherError(f"{target} already exists and isn't a mishmish launcher. Move it, then try again.")
        shutil.rmtree(target)
    contents = target / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Resources").mkdir()
    script = contents / "MacOS" / NAME
    script.write_text(_mac_script(cmd), encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    info = {"CFBundleName": NAME, "CFBundleDisplayName": NAME, "CFBundleIdentifier": BUNDLE_ID, "CFBundleExecutable": NAME,
            "CFBundlePackageType": "APPL", "CFBundleShortVersionString": "1.0", "LSUIElement": True}
    icon = _mac_icon(contents / "Resources", run)
    if icon:
        info["CFBundleIconFile"] = icon
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))


def _make_linux(target: Path, cmd: list[str]) -> None:
    line = shlex.join(["sh", "-lc", f"exec {shlex.join(cmd)} >/dev/null 2>&1"])
    target.write_text(f"""[Desktop Entry]
Type=Application
Name={NAME}
Comment=Open your mishmish
Exec={line}
Icon={LOGO_PNG}
Terminal=false
Categories=Utility;
""", encoding="utf-8")
    target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _make_windows(target: Path, cmd: list[str], run: Runner) -> None:
    quote = lambda value: "'" + str(value).replace("'", "''") + "'"  # noqa: E731
    exe = Path(cmd[0])
    windowless = exe.with_name("pythonw.exe")  # no black window left open behind the page
    arguments = subprocess.list2cmdline(cmd[1:])
    script = (f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut({quote(target)}); "
              f"$s.TargetPath = {quote(windowless if windowless.exists() else exe)}; $s.Arguments = {quote(arguments)}; "
              f"$s.WorkingDirectory = $HOME; $s.Description = 'Open your mishmish'; $s.Save()")
    made = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True)
    if made.returncode != 0:
        raise LauncherError(f"Windows couldn't make the shortcut: {(made.stderr or '').strip()[:200]}")


def create(desktop: Path | None = None, platform: str = sys.platform, run: Runner = subprocess.run) -> Path:
    desktop = Path(desktop) if desktop else desktop_dir(platform, run)
    if not desktop.is_dir():
        raise LauncherError(f"There's no Desktop folder at {desktop}.")
    target = path_for(desktop, platform)
    cmd = command()
    try:
        if platform == "darwin":
            _make_mac(target, cmd, run)
        elif platform == "win32":
            _make_windows(target, cmd, run)
        else:
            _make_linux(target, cmd)
    except OSError as e:
        raise LauncherError(f"I couldn't write to {desktop}: {e}") from None
    return target


def view(platform: str = sys.platform, run: Runner = subprocess.run) -> dict:
    try:
        target = path_for(desktop_dir(platform, run), platform)
    except OSError:
        return {"path": None, "exists": False}
    return {"path": str(target), "exists": target.exists()}
