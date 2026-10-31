<p align="center"><img src="docs/logo-animated.svg" width="200" alt="minion flower logo"></p>

# minion-monster

A tiny, portable agent harness. Drop a **minion** into any project, let it pick its own name and
personality on first launch, then talk to it from the **terminal**, **Telegram** or **Discord**. It lives in a folder
inside your project, keeps its memory in plain Markdown files, and can read and write files, run shell
commands and fetch web pages.

```
your-project/
└── .minion/              ← the minion's home (workspace)
    ├── BOOTSTRAP.md      ← first-run ritual; the minion deletes it once it's "born"
    ├── AGENTS.md         ← how it operates (it may edit this)
    ├── SOUL.md           ← personality and values
    ├── IDENTITY.md       ← name, emoji, vibe, purpose
    ├── USER.md           ← who you are
    ├── TOOLS.md          ← notes it keeps about your machine/project
    ├── MEMORY.md         ← curated long-term memory
    ├── memory/           ← daily notes (YYYY-MM-DD.md)
    ├── inbox/            ← files you send it on Telegram
    ├── sessions/         ← conversation history per channel
    ├── config.json       ← provider, model, options
    └── credentials.json  ← API key and bot tokens (chmod 600, git-ignored)
```

## Quick start

```bash
pip install git+https://github.com/spyamine/Minion-monster-.git   # or: pip install -e . from a clone

cd your-project
minion init          # creates .minion/, signs you in (Claude or ChatGPT) or takes an API key, then wakes the minion
```

`minion init` only sets up the brain (browser sign-in or API key, see [Models and auth](#models-and-auth)). Then the minion wakes up in your terminal and takes
over the onboarding itself (driven by `BOOTSTRAP.md`):

1. It says hello and works out with you its **name, vibe and emoji**, plus who you are and what it's for.
2. It offers to connect **Telegram** and/or **Discord**, and walks you through creating the bot one
   step at a time (@BotFather, or the Discord developer portal).
3. When it needs the bot token, the terminal shows a **hidden prompt**, so the token goes straight to
   `credentials.json` and never into the conversation or the model.
4. It validates the token, starts the channel immediately and gives you the link (`t.me/...`, or the Discord invite).
5. You message the bot once to **pair**: the first person to do so becomes the only user it obeys.
   It confirms the pairing, records everything in its memory files and deletes `BOOTSTRAP.md`.

Later, `minion chat` starts the terminal plus every channel you connected.

## Talking to your minion

| How | Command |
|---|---|
| Terminal (+ connected channels in the background) | `minion chat` (`/new`, `/status`, `/exit`; `--no-channels` for terminal only) |
| Telegram and/or Discord, no terminal (servers) | `minion serve` |
| A single channel | `minion telegram` / `minion discord` |
| One-shot / scripts | `minion ask "summarize the TODOs"` or `echo "..." \| minion ask` |
| From Python | `from minion import Minion; print(Minion.load().ask("hi"))` |

Each channel has its own conversation (`terminal`, `telegram-<chat id>`, `discord-<channel id>`, …), but they all share the
same workspace files, so what the minion writes to memory in one channel it knows in the others.

### Connecting Telegram or Discord

Ask your minion ("connect Telegram") and it guides you, or run `minion setup telegram` / `minion setup discord`.
Both use the same steps: validate the token, store it, enable the channel, then pair on the first message.

**Telegram** is the quickest (about a minute, from your phone): in Telegram, message **@BotFather**,
send `/newbot`, and copy the token. It uses long polling, so you don't need a public URL or open port.
The bot answers private chats; in groups it answers @mentions, replies to its messages, and every message
in `telegram.chat_ids`. Photos, documents and voice notes you send are saved to `.minion/inbox/`.

**Discord**: create an application at <https://discord.com/developers/applications>, copy the token from
the **Bot** page, and turn on **Message Content Intent**. The setup prints an invite URL for your server.
The bot answers DMs, @mentions, and every message in `discord.channel_ids`. A Discord webhook can only
*send*, so it's optional: give one to let the minion post notifications there.

**Pairing**: while `allowed_user_ids` is empty, the first person to message the bot (in a private chat)
becomes its owner, and everyone else is ignored. To pair someone else, run
`minion config telegram.allowed_user_ids []` and `minion config telegram.pairing true` (same for `discord`).
Set `pairing` to `false` with an empty list to let *anyone* talk to it. Type `/new` in a chat to reset that conversation.

The minion's `notify` tool sends you messages on its own, on Telegram (in the paired chat) and/or through the
Discord webhook, for example when a long job finishes.

## The garden 🌸

The minion is a little bouquet, and it grows while it works:

- **Terminal:** a flower bouquet greets you, and while the minion thinks, a flower spinner cycles
  (`· ✽ ✿ ❀ ❁ ✾`) with rotating garden puns: *Flowering…*, *Photosynthesizing…*, *Pollinating ideas…*
- **Every tool gets a flower verb:** `✾ digging in the soil  bash pytest`, `✿ smelling the roses  read_file`,
  `❀ planting a seed  write_file`, `✂ pruning  edit_file`. Errors wilt gently (`✗ Oops, a weed.`), and long
  tasks end with `❁ Blooming marvellous! · done in 42s`.
- **Telegram & Discord:** a live status message (`🌱 Sprouting…` → `🌸 Flowering… · Digging in the soil · bash`)
  updates as it works and disappears when the answer arrives. Turn it off with
  `minion config telegram.status_messages false` (or `discord.…`).
- **Bot picture:** `src/minion/assets/logo.png` is ready to upload as your bot's avatar (the minion tells you how
  when it connects a channel).

Colors: Ink `#3A2A26`, Petal White `#FFFFFF`, Sky `#1B9BD8`, Marigold `#F7A21B`, Sunflower `#FFC414`,
Poppy `#EF4B2C`, Leaf `#2C9F4B`. The terminal uses them in truecolor and respects `NO_COLOR`.
All the words live in `src/minion/garden.py`: add your own puns there.

## Models and auth

`minion init` and `minion auth` offer four ways to give the minion a brain:

| Choice | What you need | How it works | Billing |
|---|---|---|---|
| **1. Claude: browser sign-in** | a free [Claude Console](https://platform.claude.com) account with credits, plus the Anthropic CLI `ant` | runs `ant auth login`; the SDK reads and refreshes the OAuth profile (`~/.config/anthropic/`) | pay-as-you-go on your Console account |
| **2. Claude: API key** | an `sk-ant-...` key | stored in `credentials.json` or `ANTHROPIC_API_KEY` | pay-as-you-go |
| **3. ChatGPT: sign-in** | a ChatGPT plan, plus the Codex CLI (the minion offers to install it for you) | runs `codex login`; each message runs `codex exec`, which uses OpenAI's own client and login | your ChatGPT plan's Codex usage |
| **4. OpenAI: API key** | an `sk-...` key, or any OpenAI-compatible server (Ollama, vLLM, OpenRouter…) | stored in `credentials.json` or `OPENAI_API_KEY` | pay-as-you-go (or free, locally) |

**Codex is installed for you if needed.** When you pick ChatGPT sign-in and Codex isn't there, the minion detects
your system (macOS / Linux / WSL / Windows, and whether npm or Homebrew exist), shows the exact command, and installs only
if you say yes. It tries OpenAI's official installer first (no Node.js and no admin rights; installs into your home
folder), then Homebrew or npm if that fails. If you say no, it prints the commands so you can install it yourself.

The minion never reads or stores your sign-in tokens: `ant` and `codex` keep them in their own places.
On a machine without a browser, the sign-in switches to a code you paste (`--no-browser` / `--device-auth`).

What's not possible: Claude.ai **Pro/Max subscriptions** can't power third-party tools like this one
(Anthropic's terms); use option 1 or 2. Option 1 avoids handling an API key, but it's still usage-based billing.

**With ChatGPT sign-in, Codex is the brain.** It uses its own shell and file tools, and reaches the
minion's extras (`notify`, `setup_channel`, `channel_status`) through a small built-in MCP server
(`minion mcp`). It reads the minion's memory files as developer instructions on every message, and each chat
is one Codex thread. It runs with `--dangerously-bypass-approvals-and-sandbox` by default (full access, like the
other providers); `minion config codex.bypass_sandbox false` switches to Codex's `workspace-write` sandbox.
Claude-specific settings (`effort`, compaction…) don't apply in this mode.

Environment variables (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `TELEGRAM_BOT_TOKEN`, `DISCORD_BOT_TOKEN`,
`DISCORD_WEBHOOK_URL`) override `credentials.json`. With Claude browser sign-in, the profile is used even if
`ANTHROPIC_API_KEY` is set.

Claude requests use adaptive thinking, an `effort` level, prompt caching, server-side context
compaction for long conversations, and automatic server-side fallback on refusals. All of these can be
changed in config.

## Configuration

`minion config` prints everything; `minion config <dotted.key> <value>` sets a value:

```bash
minion config model claude-sonnet-5-5
minion config anthropic.effort xhigh          # low | medium | high | xhigh | max
minion config openai.base_url http://localhost:11434/v1
minion config shell.cwd project               # run shell commands from the project root instead of .minion/
minion config shell.timeout 600
minion config telegram.show_tool_calls true    # post "⚙ tool" lines in chat (also discord.*)
minion config max_steps 100                   # tool-call steps per turn
```

Other commands: `minion help [topic]` (built-in guide, also `/help` in any chat), `minion status`, `minion auth` (sign in again or switch brain), `minion setup telegram|discord`, `minion reset` (clear conversations),
`minion reset --rebirth` (also restore BOOTSTRAP.md so the minion is born again).
`--home PATH` or `MINION_HOME` picks a workspace explicitly; otherwise the nearest `.minion/` up the tree is used.

## Tools

`read_file`, `write_file`, `edit_file`, `delete_file`, `list_dir`, `bash`, `web_fetch`,
`notify`, `setup_channel`, `channel_status`.
Relative paths resolve inside the workspace. Absolute paths and shell commands can reach anything your user account can.

Add your own from Python:

```python
from minion import Minion, Tool

bob = Minion.load()
bob.agent.toolbox.add(Tool(
    name="deploy",
    description="Deploy the app to staging.",
    parameters={"type": "object", "properties": {}, "required": []},
    handler=lambda ws, args: run_my_deploy(),
))
bob.ask("ship it to staging")
```

## ⚠️ Security is your responsibility

By design, the minion runs **with your user's full permissions and no confirmation prompts**: it can
run any shell command and read or write any file you can. Anyone it accepts on Telegram or Discord can
tell it to do those things. Prompt injection from web pages, files or messages is possible. Decide where it
runs (a VM, a container, a dedicated user account) and who can reach it (pairing / `allowed_user_ids`).
A bot token pasted in the hidden terminal prompt stays local. A token pasted *into a chat message* is sent
to the model provider as part of the conversation.

## Development

```bash
pip install -e ".[dev]"
pytest
```

Layout: `workspace.py` (files, config, credentials, system prompt) · `agent.py` (loop + sessions) ·
`tools.py` · `providers/` (Anthropic, OpenAI) · `channels/` (terminal, Telegram, Discord, setup/manager) · `cli.py`.
