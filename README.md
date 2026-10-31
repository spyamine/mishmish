# 👾 minion-monster

A tiny, portable agent harness. Drop a **minion** into any project, let it pick its own name and
personality on first launch, then talk to it from the **terminal** or **Discord**. It lives in a folder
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
    ├── sessions/         ← conversation history per channel
    ├── config.json       ← provider, model, options
    └── credentials.json  ← API keys / Discord tokens (chmod 600, git-ignored)
```

## Quick start

```bash
pip install git+https://github.com/spyamine/Minion-monster-.git   # or: pip install -e . from a clone

cd your-project
minion init          # creates .minion/ and asks for provider, model, API key, Discord (optional)
minion chat          # the minion wakes up, runs BOOTSTRAP.md and asks who it should be
```

## Talking to your minion

| How | Command |
|---|---|
| Terminal REPL | `minion chat` (`/new` fresh conversation, `/status`, `/exit`) |
| Discord bot | `minion discord` |
| Both at once | `minion chat --discord` |
| One-shot / scripts | `minion ask "summarize the TODOs"` or `echo "..." \| minion ask` |
| From Python | `from minion import Minion; print(Minion.load().ask("hi"))` |

Each channel has its own conversation (`terminal`, `discord-<channel id>`, …), but they all share the
same workspace files, so what the minion writes to memory in one channel it knows in the others.

### Discord setup

A Discord **webhook can only send** messages, so two-way chat needs a **bot token**. You can use both:

1. Go to <https://discord.com/developers/applications>, create a **New Application**, open **Bot** and copy the token.
2. On the same page, enable **Message Content Intent**.
3. Go to **OAuth2 → URL Generator**, pick the `bot` scope and the permissions *View Channels*, *Send Messages* and *Read Message History*. Open the URL to invite the bot.
4. Run `minion auth` and paste the bot token (and optionally a webhook URL).

The bot answers DMs, @mentions, and every message in the channels listed in `discord.channel_ids`.
`discord.allowed_user_ids` limits who it obeys (empty = anyone). Type `/new` in a channel to reset that conversation.
With a webhook configured, the minion also gets a `discord_notify` tool to message you on its own, for example when a long job finishes.

## Models and auth

| Provider | Auth | Default model |
|---|---|---|
| `anthropic` | Anthropic API key (`ANTHROPIC_API_KEY` or `minion auth`) | `claude-opus-5-5` |
| `openai` | OpenAI API key (`OPENAI_API_KEY` or `minion auth`) | `gpt-5` |
| `openai` + `base_url` | any OpenAI-compatible server (Ollama, vLLM, OpenRouter, …) | your choice |

Environment variables always override `credentials.json`. Subscription logins ("Sign in with ChatGPT",
Claude.ai plans) are **not** supported: they are meant for each vendor's own apps. Use API keys.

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
minion config discord.show_tool_calls true
minion config max_steps 100                   # tool-call steps per turn
```

Other commands: `minion status`, `minion auth`, `minion reset` (clear conversations),
`minion reset --rebirth` (also restore BOOTSTRAP.md so the minion is born again).
`--home PATH` or `MINION_HOME` picks a workspace explicitly; otherwise the nearest `.minion/` up the tree is used.

## Tools

`read_file`, `write_file`, `edit_file`, `delete_file`, `list_dir`, `bash`, `web_fetch`, `discord_notify`.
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
run any shell command and read or write any file you can. Anyone who can message it on Discord can
tell it to do those things. Prompt injection from web pages or messages is possible. Decide where it
runs (a VM, a container, a dedicated user account) and who can reach it (`discord.allowed_user_ids`).

## Development

```bash
pip install -e ".[dev]"
pytest
```

Layout: `workspace.py` (files, config, credentials, system prompt) · `agent.py` (loop + sessions) ·
`tools.py` · `providers/` (Anthropic, OpenAI) · `channels/` (terminal, Discord) · `cli.py`.
