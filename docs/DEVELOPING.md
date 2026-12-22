<p align="center"><img src="logo-animated.svg" width="90" alt="mishmish flower logo"></p>

# Developing mishmish on your computer

This guide gets you from zero to "I changed the code and my mishmish uses it" in about ten minutes.

## 1. What you need

| Tool | Check | Get it |
|---|---|---|
| **Git** | `git --version` | macOS: `xcode-select --install` · Windows: [git-scm.com](https://git-scm.com) · Linux: your package manager |
| **Python 3.10+** | `python3 --version` | [python.org](https://www.python.org/downloads/) or `brew install python` |
| **An editor** | | [VS Code](https://code.visualstudio.com) with the Python extension works well |
| *Optional:* Codex CLI | `codex --version` | only to test ChatGPT sign-in; `mishmish auth` offers to install it |

> **Windows:** use **WSL** (Ubuntu) and run everything inside it. The shell tool and the hidden-token prompt
> expect a Unix terminal. Install WSL with `wsl --install` in an admin PowerShell, then follow this guide inside Ubuntu.

## 2. Get the code

```bash
git clone https://github.com/spyamine/mishmish.git
cd mishmish
```

## 3. Create an environment and install in editable mode

```bash
python3 -m venv .venv
source .venv/bin/activate               # Windows (non-WSL): .venv\Scripts\activate
pip install -e ".[dev]"
```

`-e` (editable) means the `mishmish` command runs **your source files directly**: save a file and the next
`mishmish …` command uses the change. No reinstall needed. (Reinstall only when you change `pyproject.toml`.)

Check it works:

```bash
mishmish --help
python -m pytest                         # everything should pass (well over a thousand tests)
```

The tests use fake brains and fake chat APIs, so they need **no API keys and no internet**.

Before a release, run the one live test too. Only the real program can prove a hostile project's hooks are skipped, so it
needs a real Claude login and uses a small amount of allowance: `MISHMISH_LIVE_CLAUDE=1 pytest tests/test_more_brains.py -k live`.

## 4. Try your changes on a real mishmish

Keep a **playground** folder outside the repo so test mishmishes never end up in the code:

```bash
mkdir -p ~/mishmish-playground && cd ~/mishmish-playground
mishmish init                              # pick a brain, meet your test mishmish
mishmish chat
```

Useful while developing:

| Command | Why |
|---|---|
| `mishmish reset --rebirth` | replay the whole birth ritual (BOOTSTRAP.md) |
| `mishmish reset` | forget conversations, keep memories |
| `rm -rf .mishmish && mishmish init` | start completely fresh |
| `mishmish status` | which brain, which channels, which sessions |
| `mishmish chat --no-channels` | terminal only, no Telegram/Discord |
| `NO_COLOR=1 mishmish chat` | check the plain-text look |
| `MISHMISH_HOME=~/other/.mishmish mishmish chat` | use a specific mishmish from anywhere |

Your mishmish's files are plain text: open `~/mishmish-playground/.mishmish/` in your editor to watch it write
`MEMORY.md`, daily notes and its sessions (`sessions/*.json` shows exactly what was sent to the brain).

> 💡 Use a **separate test bot** for Telegram/Discord while developing (BotFather → `/newbot` → "mishmish_dev_bot"),
> so your real mishmish and your dev mishmish don't fight over the same bot. Only one program can read a Telegram bot at a time.

## 5. Where things are

| You want to change… | Edit |
|---|---|
| puns, flower verbs, colors, spinner | `src/mishmish/garden.py` |
| the terminal chat | `src/mishmish/channels/terminal.py` |
| Telegram / Discord behavior | `src/mishmish/channels/telegram_bot.py`, `discord_bot.py` |
| what a new mishmish is born with | `src/mishmish/templates/*.md` |
| the system prompt | `Workspace.system_prompt()` in `src/mishmish/workspace.py` |
| tools the mishmish can use | `src/mishmish/tools.py` |
| commands (`mishmish …`) | `src/mishmish/cli.py` |
| sign-in and brains | `src/mishmish/auth.py`, `src/mishmish/providers/` |
| which brain answers, and failover | `src/mishmish/router.py`, `src/mishmish/brains.py` |
| what legume mode may do | `src/mishmish/legume.py` |
| delegating and learning from helpers | `src/mishmish/delegate.py` |
| tracked work, the same from every interface | `src/mishmish/work_service.py`, `src/mishmish/tasks.py` |
| tracked work: a new table or column (add a version, never edit an old one) | `src/mishmish/work_schema.py` |
| tracked work: what is shown | `src/mishmish/work_view.py` |
| missions: plans, limits and their approval | `src/mishmish/missions.py` |
| missions: what is shown, and `/mission` | `src/mishmish/mission_view.py` |
| missions: attempts, time and usage limits | `src/mishmish/budgets.py` |
| missions: order, results passed on, pause and stop | `src/mishmish/mission_runner.py` |
| what `mishmish serve` prints | `src/mishmish/activity.py` |
| the built-in help | `src/mishmish/help.py` |
| what people see after an update | `src/mishmish/assets/CHANGELOG.md`: add an entry for anything users would notice, newest first |

The full tour is in **[ARCHITECTURE.md](ARCHITECTURE.md)**.

> Template changes only affect **newly born** mishmishes (`templates/` is copied at `mishmish init`). To test them on
> your playground mishmish, run `rm -rf .mishmish && mishmish init`.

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
4. To debug a command, add this to `.vscode/launch.json` and set breakpoints anywhere in `src/mishmish/`:

```json
{
  "version": "0.2.0",
  "configurations": [
    {
      "name": "mishmish chat (playground)",
      "type": "debugpy",
      "request": "launch",
      "module": "mishmish",
      "args": ["chat", "--no-channels"],
      "cwd": "${userHome}/mishmish-playground",
      "console": "integratedTerminal"
    }
  ]
}
```

## 9. Testing the installer and `mishmish update`

`install.sh` / `install.ps1` install users' copies with `uv tool install`; `mishmish update` (in `src/mishmish/updater.py`)
compares the installed commit with GitHub and reinstalls. To try both without touching your real setup, install a
committed throwaway copy into a sandbox:

```bash
S=$(mktemp -d)
rsync -a --exclude .venv ./ "$S/repo/" && git -C "$S/repo" add -A && git -C "$S/repo" commit -qm snapshot
export UV_TOOL_DIR=$S/tools UV_TOOL_BIN_DIR=$S/bin XDG_CACHE_HOME=$S/cache MISHMISH_NO_MODIFY_PATH=1
MISHMISH_SOURCE="git+file://$S/repo@main" MISHMISH_NO_INIT=1 sh install.sh
git -C "$S/repo" commit -q --allow-empty -m "new version"
"$S/bin/mishmish" update --check           # → a new mishmish is available
"$S/bin/mishmish" update                   # → reinstalls, then says you have the newest
```

Your editable dev install isn't affected: there, `mishmish update` just reminds you to `git pull`.

## 10. Troubleshooting

| Problem | Fix |
|---|---|
| `mishmish: command not found` | activate the environment: `source .venv/bin/activate` |
| My code change isn't used | check `pip show mishmish` says `Editable project location: …/mishmish`; if not, run `pip install -e ".[dev]"` again |
| `No mishmish found here` | `cd` into the playground (or any folder with `.mishmish/`), or set `MISHMISH_HOME` |
| Telegram bot silent | another `mishmish` is already running with the same bot; stop it or use a dev bot |
| Weird boxes instead of flowers | your terminal font lacks the symbols; try a font such as JetBrains Mono or Cascadia Code |
| ChatGPT sign-in problems | `codex login status`, then `mishmish auth` → option 3 |

---

<sub>mishmish is MIT licensed. See <a href="../LICENSE">LICENSE</a>.</sub>
