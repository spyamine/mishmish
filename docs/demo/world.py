"""Build the demo's little world: a home folder of its own with three projects, so nothing of yours is read or shown.

    python docs/demo/world.py FOLDER [--fixed]     (with the Python that runs mishmish)
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BRAIN_PORT = 7791

CART = '''"""The shopping cart."""


def total(items, coupon=0):
    """Add up the prices. `coupon` is a percentage."""
    total = sum(price * count for price, count in items)
    return total - coupon
'''
TESTS = '''from cart import total


def test_empty():
    assert total([]) == 0


def test_one_item():
    assert total([(20, 1)]) == 20


def test_several_items():
    assert total([(20, 2), (5, 3)]) == 55


def test_free_item():
    assert total([(0, 1), (15, 1)]) == 15


def test_coupon():
    assert total([(80, 1)], coupon=10) == 72


def test_coupon_for_everything():
    assert total([(40, 1)], coupon=100) == 0
'''
DEPLOY = """#!/bin/sh
sleep 1
echo "preview sent"
"""
SOUL = "Cheerful but sharp. Garden puns welcome.\n"


def environment(home: Path) -> dict:
    """Nothing of yours: no keys, no accounts, no other programs than these."""
    return {"HOME": str(home), "PATH": f"{home / 'bin'}:/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "TERM": "xterm-256color",
            "COLORTERM": "truecolor", "SHELL": "/bin/sh", "TZ": "Europe/Paris", "MISHMISH_NO_UPDATE_CHECK": "1", "OLLAMA_MODELS": str(home / "none"),
            "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"), "PYTHONDONTWRITEBYTECODE": "1"}


def script(path: Path, command: str) -> None:
    path.write_text(f'#!/bin/sh\nexec {command} "$@"\n', encoding="utf-8")
    path.chmod(0o755)


def build(home: Path, fixed: bool = False) -> None:
    """`fixed`: the coupon, which the terminal demo repairs, already works."""
    if home.exists():
        if not (home / ".demo-world").exists():
            sys.exit(f"{home} exists and isn't a demo world.")
        shutil.rmtree(home)
    (home / "bin").mkdir(parents=True)
    (home / ".demo-world").touch()
    (home / ".gitconfig").write_text("[user]\n name = Sam\n email = sam@example.com\n[init]\n defaultBranch = main\n[advice]\n detachedHead = false\n")
    python = sys.executable
    script(home / "bin/mishmish", f"'{python}' -m mishmish")
    script(home / "bin/pytest", f"'{python}' -m pytest -p no:cacheprovider")
    script(home / "bin/claude", f"'{python}' '{HERE / 'worker.py'}'")
    env = environment(home)

    def sh(*command: str, cwd: Path) -> str:
        done = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if done.returncode:
            sys.exit(f"{command}: {done.stdout}{done.stderr}")
        return done.stdout

    def project(name: str, files: dict[str, str], emoji: str) -> Path:
        folder = home / "projects" / name
        folder.mkdir(parents=True)
        for path, text in files.items():
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_text(text, encoding="utf-8")
        sh("git", "init", "-q", cwd=folder)
        sh("mishmish", "init", "--provider", "openai", "--model", "demo", "--no-auth", "--travel", cwd=folder)
        home_of = folder / ".mishmish"
        (home_of / "BOOTSTRAP.md").unlink(missing_ok=True)  # it was born earlier: its name and its person are settled
        (home_of / "IDENTITY.md").write_text(f"# IDENTITY.md\n\n- **Name:** Mishmish\n- **Emoji:** {emoji}\n- **Vibe:** cheerful but sharp\n", encoding="utf-8")
        (home_of / "SOUL.md").write_text(SOUL, encoding="utf-8")
        (home_of / "USER.md").write_text("- **Name:** Sam\n", encoding="utf-8")
        local = home_of / "config.local.json"
        settings = json.loads(local.read_text()) if local.exists() else {}
        settings.setdefault("openai", {})["base_url"] = f"http://127.0.0.1:{BRAIN_PORT}/v1"
        settings.setdefault("safety", {})["profile"] = "developer"
        settings["learning"] = {"mode": "off"}
        settings["brains"] = {"ollama_url": "http://127.0.0.1:9"}  # not the models of this computer
        local.write_text(json.dumps(settings, indent=2), encoding="utf-8")
        sh("git", "add", "-A", cwd=folder)
        sh("git", "commit", "-qm", "First commit", cwd=folder)
        sh("mishmish", "knowledge", "discover", "skip", cwd=folder)
        return folder

    shop = project("shop", {"cart.py": CART.replace("total - coupon", "total * (100 - coupon) / 100") if fixed else CART, "test_cart.py": TESTS, "deploy.sh": DEPLOY, "backups/nightly.sql": "-- backup\n",
                            ".gitignore": "__pycache__/\nbackups/\n"}, "🌼")
    (shop / "deploy.sh").chmod(0o755)
    sh("git", "commit", "-qam", "Let the preview script run", cwd=shop)
    blog = project("blog", {"post.md": "# Spring sale\n"}, "🌷")
    recipes = project("recipes", {"soup.md": "# Apricot soup\n"}, "🌻")
    sh(sys.executable, str(HERE / "seed.py"), str(shop), str(blog), str(recipes), cwd=home)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve(), fixed="--fixed" in sys.argv)
