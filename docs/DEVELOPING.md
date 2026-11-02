<p align="center"><img src="logo-animated.svg" width="90" alt="minion flower logo"></p>

# Developing minion on your computer

This guide gets you from zero to "I changed the code and my minion uses it" in about ten minutes.

## 1. What you need

| Tool | Check | Get it |
|---|---|---|
| **Git** | `git --version` | macOS: `xcode-select --install` · Windows: [git-scm.com](https://git-scm.com) · Linux: your package manager |
| **Python 3.10+** | `python3 --version` | [python.org](https://www.python.org/downloads/) or `brew install python` |
| **An editor** | | [VS Code](https://code.visualstudio.com) with the Python extension works well |
| *Optional:* Codex CLI | `codex --version` | only to test ChatGPT sign-in; `minion auth` offers to install it |

> **Windows:** use **WSL** (Ubuntu) and run everything inside it. The shell tool and the hidden-token prompt
> expect a Unix terminal. Install WSL with `wsl --install` in an admin PowerShell, then follow this guide inside Ubuntu.

## 2. Get the code

The repository is private, so sign in to GitHub first. The easiest way is the GitHub CLI (`gh auth login`), or
an [SSH key](https://docs.github.com/en/authentication/connecting-to-github-with-ssh).

```bash
git clone https://github.com/spyamine/Minion-monster-.git
cd Minion-monster-
```

## 3. Create an environment and install in editable mode

```bash
python3 -m venv .venv
source .venv/bin/activate               # Windows (non-WSL): .venv\Scripts\activate
pip install -e ".[dev]"
```

`-e` (editable) means the `minion` command runs **your source files directly**: save a file and the next
`minion …` command uses the change. No reinstall needed. (Reinstall only when you change `pyproject.toml`.)

Check it works:

```bash
minion --help
pytest                                   # should end with "51 passed" (or more)
```

The tests use fake brains and fake chat APIs, so they need **no API keys and no internet**.

## 4. Try your changes on a real minion

Keep a **playground** folder outside the repo so test minions never end up in the code:

```bash
mkdir -p ~/minion-playground && cd ~/minion-playground
minion init                              # pick a brain, meet your test minion
minion chat
```

Useful while developing:

| Command | Why |
|---|---|
| `minion reset --rebirth` | replay the whole birth ritual (BOOTSTRAP.md) |
| `minion reset` | forget conversations, keep memories |
| `rm -rf .minion && minion init` | start completely fresh |
| `minion status` | which brain, which channels, which sessions |
| `minion chat --no-channels` | terminal only, no Telegram/Discord |
| `NO_COLOR=1 minion chat` | check the plain-text look |
| `MINION_HOME=~/other/.minion minion chat` | use a specific minion from anywhere |

Your minion's files are plain text: open `~/minion-playground/.minion/` in your editor to watch it write
`MEMORY.md`, daily notes and its sessions (`sessions/*.json` shows exactly what was sent to the brain).

> 💡 Use a **separate test bot** for Telegram/Discord while developing (BotFather → `/newbot` → "kevin_dev_bot"),
> so your real minion and your dev minion don't fight over the same bot. Only one program can read a Telegram bot at a time.

## 5. Where things are

| You want to change… | Edit |
|---|---|
| puns, flower verbs, colors, spinner | `src/minion/garden.py` |
| the terminal chat | `src/minion/channels/terminal.py` |
| Telegram / Discord behavior | `src/minion/channels/telegram_bot.py`, `discord_bot.py` |
| what a new minion is born with | `src/minion/templates/*.md` |
| the system prompt | `Workspace.system_prompt()` in `src/minion/workspace.py` |
| tools the minion can use | `src/minion/tools.py` |
| commands (`minion …`) | `src/minion/cli.py` |
| sign-in and brains | `src/minion/auth.py`, `src/minion/providers/` |
| the built-in help | `src/minion/help.py` |

The full tour is in **[ARCHITECTURE.md](ARCHITECTURE.md)**.

> Template changes only affect **newly born** minions (`templates/` is copied at `minion init`). To test them on
> your playground minion, run `rm -rf .minion && minion init`.

## 6. Tests

```bash
pytest                                   # everything
pytest tests/test_garden.py              # one file
pytest -k telegram                       # tests whose name matches
pytest -x -q                             # stop at the first failure, quiet
```

Add a test next to the feature you change; look at `tests/test_channels.py` for how fake chat APIs work, and
`tests/test_auth_backends.py` for the fake Codex binary.

## 7. Day-to-day Git workflow

```bash
git switch main && git pull                          # start from the latest
git switch -c feature/sunflower-mode                 # a branch per change
# … edit, try it in the playground, run pytest …
git add -A
git commit -m "Add sunflower mode"
git push -u origin feature/sunflower-mode
```

Then open a pull request on GitHub into `main`.

## 8. VS Code setup (optional)

1. `code .` in the repo folder.
2. **Python: Select Interpreter** → pick `.venv`.
3. The Testing panel (flask icon) finds the tests automatically; set it to **pytest**.
4. To debug a command, add this to `.vscode/launch.json` and set breakpoints anywhere in `src/minion/`:

```json
{
  "version": "0.2.0",
  "configurations": [
    {
      "name": "minion chat (playground)",
      "type": "debugpy",
      "request": "launch",
      "module": "minion",
      "args": ["chat", "--no-channels"],
      "cwd": "${userHome}/minion-playground",
      "console": "integratedTerminal"
    }
  ]
}
```

## 9. Testing the installer and `minion update`

`install.sh` / `install.ps1` install users' copies with `uv tool install`; `minion update` (in `src/minion/updater.py`)
compares the installed commit with GitHub and reinstalls. To try both without touching your real setup, install a
committed throwaway copy into a sandbox:

```bash
S=$(mktemp -d)
rsync -a --exclude .venv ./ "$S/repo/" && git -C "$S/repo" add -A && git -C "$S/repo" commit -qm snapshot
export UV_TOOL_DIR=$S/tools UV_TOOL_BIN_DIR=$S/bin XDG_CACHE_HOME=$S/cache MINION_NO_MODIFY_PATH=1
MINION_SOURCE="git+file://$S/repo@main" MINION_NO_INIT=1 sh install.sh
git -C "$S/repo" commit -q --allow-empty -m "new version"
"$S/bin/minion" update --check           # → a new minion is available
"$S/bin/minion" update                   # → reinstalls, then says you have the newest
```

Your editable dev install isn't affected: there, `minion update` just reminds you to `git pull`.

## 10. Troubleshooting

| Problem | Fix |
|---|---|
| `minion: command not found` | activate the environment: `source .venv/bin/activate` |
| My code change isn't used | check `pip show minion-monster` says `Editable project location: …/Minion-monster-`; if not, run `pip install -e ".[dev]"` again |
| `No minion found here` | `cd` into the playground (or any folder with `.minion/`), or set `MINION_HOME` |
| Telegram bot silent | another `minion` is already running with the same bot; stop it or use a dev bot |
| Weird boxes instead of flowers | your terminal font lacks the symbols; try a font such as JetBrains Mono or Cascadia Code |
| ChatGPT sign-in problems | `codex login status`, then `minion auth` → option 3 |

---

<sub>minion is proprietary software. All rights reserved. Don't publish it to PyPI or a public repository.</sub>
