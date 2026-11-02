<p align="center">
  <img src="docs/banner.svg" alt="minion: little agents that grow on you" width="100%">
</p>

<p align="center">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-1B9BD8?style=for-the-badge&labelColor=3A2A26">
  <img alt="Brains: Claude or ChatGPT" src="https://img.shields.io/badge/brain-Claude%20%C2%B7%20ChatGPT-F7A21B?style=for-the-badge&labelColor=3A2A26">
  <img alt="Channels: terminal, Telegram, Discord" src="https://img.shields.io/badge/talk-terminal%20%C2%B7%20telegram%20%C2%B7%20discord-2C9F4B?style=for-the-badge&labelColor=3A2A26">
  <img alt="Status: early preview" src="https://img.shields.io/badge/status-early%20preview-EF4B2C?style=for-the-badge&labelColor=3A2A26">
</p>

<p align="center">
  <a href="#-the-idea">The idea</a> ·
  <a href="#-meet-your-minion">Meet your minion</a> ·
  <a href="#-it-travels-with-your-project">Travels</a> ·
  <a href="#-how-it-works">How it works</a> ·
  <a href="#-quick-start">Quick start</a> ·
  <a href="#-the-heartbeat">Heartbeat</a> ·
  <a href="#-ask-before-acting">Ask first</a> ·
  <a href="#-the-garden">The garden</a> ·
  <a href="#-skills">Skills</a> ·
  <a href="#-experience-and-the-hive">Experience</a> ·
  <a href="#%EF%B8%8F-the-dashboard">Dashboard</a> ·
  <a href="#-reference">Reference</a> ·
  <a href="docs/ARCHITECTURE.md">Architecture</a> ·
  <a href="docs/DEVELOPING.md">Develop</a>
</p>

---

## 🌱 The idea

Most AI assistants live somewhere else: a website, a cloud service, a server you have to babysit.
**A minion lives with your work.** You plant it in a folder, and it grows there.

- **It lives inside your project.** `minion init` creates a `.minion/` folder next to your code. That folder *is* the
  minion: its personality, its memories, its notes and its conversations. Copy the folder and you copy the minion.
- **Its soul is plain text.** Who it is, who you are and what it remembers are ordinary Markdown files
  (`SOUL.md`, `USER.md`, `MEMORY.md`…). You can read them, edit them and version them with git. Nothing is hidden in a database.
- **It's born, not configured.** On first launch it runs a little birth ritual (`BOOTSTRAP.md`): you choose its
  name, personality and emoji together. Then it deletes the ritual. It only gets born once.
- **It actually does things.** It reads and writes files, runs commands, browses the web, and messages you when
  a long job is done. It's an agent, not a chatbot.
- **It talks where you are.** In the terminal while you code, or from your phone on Telegram or Discord. One minion,
  one memory, every channel.
- **It brings its own brain, or borrows yours.** Sign in with your ChatGPT account, use Claude, or run a local model.

> Inspired by the "personal agent with a soul file" idea popularized by projects like OpenClaw, shrunk down
> into something you `pip install` and drop into any project.

| | A typical hosted assistant | A minion |
|---|---|---|
| Where it lives | A cloud service or a server | A `.minion/` folder in your project |
| Its memory | Hidden in a database | Markdown files you can read and edit |
| Its personality | A settings page | Chosen together on its first day, in conversation |
| How you reach it | Its app or website | Terminal, Telegram, Discord, Python |
| What it can touch | What the service allows | Your project, with your permissions |

## 🌼 Meet your minion

```text
$ minion init
👾 A minion egg was laid in ~/projects/shop/.minion

Should your minion travel with the project?  [Y/n] ⏎
  ✓ wrote .minion/.gitignore
  ✓ Git agrees: your minion travels with the project; keys, chats and machine settings stay here.

How should your minion think?
  1) Claude:  sign in with your browser
  2) Claude:  paste an API key
  3) ChatGPT: sign in with your ChatGPT account
  4) OpenAI:  paste an API key (or a local model)
Choose [1]: 3
✓ Codex installed
✓ Saved. Your minion can think now.

     ✿
  ❀  │  ✾     A new minion is awake
   ╲ │ ╱      codex/default · /help
  ◥◣╲│╱◢◤
     │

👾 minion › *stretches petals* Oh! Hello! I just woke up inside your shop project.
            What should I call myself?
you › Kevin. Cheerful but sharp.
🌼 Kevin › Kevin it is. And who are you?
   ...
🌼 Kevin › Want to reach me from your phone too? Telegram takes about a minute.
you › yes
🌼 Kevin › Open @BotFather in Telegram and send /newbot. I'll ask for the token next.
  ❀ planting a new path        setup_channel telegram
Paste your telegram bot token (input hidden): ********
🌼 Kevin › Done! Open https://t.me/kevin_shop_bot and press Start.
[telegram] paired with Sam (user id 1234). Only they can talk to me there now.
🌼 Kevin › Paired! What should we grow first?
```

From then on, run `minion chat` in the terminal, or just message it on Telegram.

## 🧳 It travels with your project

Your minion can be **part of the repository**. `minion init` asks whether it should travel with the project,
checks your `.gitignore` with git itself, and offers fixes (it asks first and never commits for you):

| Travels with the code (committed) | Stays on this computer (ignored) |
|---|---|
| name, personality, memory, daily notes, heartbeat checklist, shared settings (`config.json`) | keys (`credentials.json`), chats (`sessions/`), files you sent (`inbox/`), this machine's settings (`config.local.json`) |

Clone the project on another computer, or share it with a teammate, and the **same minion** shows up. Run
`minion auth` there (keys never travel), then `minion chat`. When someone new talks to it, it asks who they are.

```bash
minion git            # check that git agrees (and fix it)
minion git --local    # or keep the whole minion off git
```

## 🌿 How it works

```mermaid
flowchart LR
    subgraph You
      T["💻 Terminal<br/>minion chat"]
      TG["✈️ Telegram"]
      DC["🎮 Discord"]
      PY["🐍 Python<br/>Minion.ask()"]
    end

    subgraph Minion["🌼 Your minion"]
      A["Agent loop<br/>think → act → repeat"]
      W[("📁 .minion/ workspace<br/>SOUL · USER · MEMORY<br/>daily notes · sessions")]
      TL["🧰 Tools<br/>files · shell · web<br/>notify · channels"]
    end

    subgraph Brain["🧠 Brain (your choice)"]
      C["Claude"]
      X["ChatGPT via Codex"]
      O["OpenAI / local model"]
    end

    T & TG & DC & PY --> A
    W -- "read into every prompt" --> A
    A <--> Brain
    A --> TL
    TL -- "writes memories & files" --> W
    TL -- "notify" --> TG
```

1. **A message arrives** from any channel. Each channel keeps its own conversation (`terminal`, `telegram-<chat>`…).
2. **The minion remembers.** Its workspace files (identity, personality, what it knows about you, long-term
   memory, today's and yesterday's notes) go into the prompt on *every* turn. That's how it stays itself.
3. **The brain decides** what to say or which tool to use: read a file, run a command, fetch a page.
4. **The minion acts**, shows you what it's doing ("✾ digging in the soil · pytest"), and loops until the job is done.
5. **It writes things down.** Say "remember that…" and it updates its own Markdown memory. Next time, it knows.

The details (prompt assembly, providers, the Codex bridge, pairing) are in **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

## ✨ What it can do

| | |
|---|---|
| 📁 **Work on your project** | Read, write and edit files, run any command, install things, run your tests. |
| 🧠 **Remember you** | Long-term memory, daily notes and your preferences, in plain files it maintains itself. |
| 📱 **Follow you around** | Terminal, Telegram and Discord at the same time, sharing one memory. |
| 🔔 **Ping you first** | "Backup finished", "tests are green": it messages your phone when long work is done. |
| ✋ **Ask first, if you like** | Three safety modes (`free`, `careful`, `strict`) with Allow / Deny / Always buttons on your phone. |
| 💓 **Check in on its own** | A heartbeat: every few minutes it runs your checklist (`HEARTBEAT.md`) and only speaks up when something needs you. |
| 📎 **Take files** | Send it a photo, PDF or voice note on Telegram; it lands in `.minion/inbox/`. |
| 🪄 **Set itself up** | It walks you through connecting Telegram/Discord and installs Codex for you (asking first). |
| ❓ **Explain itself** | `minion help`, `/help` in any chat, or just ask it: "how do I change your model?" |
| 🧰 **Learn skills** | Save a procedure once ("deploy a preview"), repeat it reliably. Install skills from other projects or git. |
| 🌻 **Gain experience** | Records lessons from its work, recalls them before similar tasks, and grows from 🌰 Seed to 🏡 Garden. |
| 🐝 **Learn from other minions** | Share lessons and skills through the hive, a folder every minion on your computer (or team) learns from. |
| 🖥️ **Show you everything** | `minion dashboard`: growth, memory, skills, lessons, chats and a chat box with Allow / Deny buttons. |
| 🐍 **Live in your code** | `from minion import Minion; Minion.load().ask("…")`, plus your own custom tools. |

## 🚀 Quick start

Open a terminal in your project and paste **one line**. It installs everything (even Python, if needed),
puts `minion` on your PATH, asks where your minion should live and introduces you.

**macOS · Linux · WSL**

```bash
curl -fsSL https://raw.githubusercontent.com/spyamine/Minion-monster-/main/install.sh | sh
```

**Windows** (PowerShell, no curl needed)

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/spyamine/Minion-monster-/main/install.ps1 | iex"
```

After that, just chat:

```bash
minion chat          # in any project with a minion
minion init          # plant a minion in another project
minion update        # get the newest minion (it also tells you when one is out)
```

> 🔒 **While the repository is private**, the links above answer "404" unless you're signed in. With the
> [GitHub CLI](https://cli.github.com) (`gh auth login`), use instead:
>
> ```bash
> curl -fsSL -H "Authorization: token $(gh auth token)" https://raw.githubusercontent.com/spyamine/Minion-monster-/main/install.sh | sh
> ```
> ```powershell
> irm -Headers @{ Authorization = "token $(gh auth token)" } https://raw.githubusercontent.com/spyamine/Minion-monster-/main/install.ps1 | iex
> ```

<details>
<summary>What the installer does, options and uninstalling</summary>

Everything goes in your home folder, no admin rights:

1. installs [uv](https://docs.astral.sh/uv) if it's missing (uv also downloads Python 3.10+ when needed);
2. installs minion as an isolated tool: its own environment, your system Python is never touched;
3. adds uv's tool folder (`~/.local/bin`) to your PATH;
4. asks which project your minion should live in and runs `minion init` there.

Options, set before the command (`curl … | MINION_REF=v0.2.0 sh`, or `$env:MINION_REF = "v0.2.0"` on Windows):
`MINION_REF` (branch, tag or commit), `MINION_SOURCE` (a local checkout or URL), `MINION_NO_INIT=1` (install only),
`MINION_NO_MODIFY_PATH=1` (leave your shell files alone).

`minion chat` checks GitHub for a new version at most once a day, in the background; turn that off with
`MINION_NO_UPDATE_CHECK=1`. Uninstall with `uv tool uninstall minion-monster` (your minions' `.minion/` folders stay).

Prefer pip? `pip install "git+https://github.com/spyamine/Minion-monster-.git"` in a virtual environment works too.
</details>

**No API key?** Choose **ChatGPT sign-in** during `minion init`. If OpenAI's Codex CLI isn't installed, the minion
detects your system and offers to install it. It always asks first.

## 💓 The heartbeat

A minion doesn't only answer: it can **check in on its own**. Tell it what to keep an eye on:

```text
you › keep an eye on the tests and tell me if they fail. Also remind me on Fridays after 4pm to write the weekly update.
🌼 Kevin › On it! I added both to my heartbeat checklist and turned it on (every 30 min, 08:00–22:00).
```

Every 30 minutes it wakes up, reads `HEARTBEAT.md`, does the checks that are due, and then:

- **all quiet:** it stays silent (no message, no noise);
- **something's up:** you get a short message in the terminal *and* on Telegram/Discord:
  > 🌿 Kevin: Heads up: 2 tests fail in test_cart.py since the last commit.

```bash
minion heartbeat                         # status and where the checklist is
minion heartbeat --on --every 30 --hours 08:00-22:00
minion heartbeat --now                   # run one check right now (or /heartbeat in the chat)
```

It runs while `minion chat` or `minion serve` is running. While the checklist is empty, beats are skipped and cost nothing.

## 🌸 The garden

The minion is a little bouquet, and it grows while it works.

<table>
<tr>
<td width="50%" valign="top">

**In the terminal**

```text
  ✿ smelling the roses     read_file README.md
  ✾ digging in the soil    bash pytest -q
  ✗ Oops, a weed.          exit code 1
  ✂ pruning                edit_file cart.py
  ❀ Photosynthesizing… 12s · ctrl-c to interrupt

🌼 Kevin › Fixed! All 31 tests pass.
  ❁ Blooming marvellous! · done in 42s
```

</td>
<td width="50%" valign="top">

**On Telegram & Discord**

A live status message grows while it works, then
disappears when the answer arrives:

> 🌱 Sprouting…<br>
> 🌸 Flowering…<br>
> 🌼 Pollinating ideas… · Digging in the soil · bash<br>
> **Kevin:** Fixed! All 31 tests pass.

</td>
</tr>
</table>

| Mood | What you see | Sounds like |
|---|---|---|
| 🌱 Waking up | stem draws, leaves pop, flowers bloom | *Sprouting… · Stretching my petals…* |
| 🌸 Working | the bouquet sways, the blue flower spins | *Flowering… · Photosynthesizing… · Pollinating ideas…* |
| 🌻 Done | a happy hop and petal confetti | *Blooming marvellous! · Ta-da, in full bloom!* |
| 🥀 Oops | a gentle wilt, then the fix | *Oops, a weed. · Pulling that weed…* |

**Palette:**
![Ink](https://img.shields.io/badge/Ink-3A2A26-3A2A26?style=flat-square)
![Petal White](https://img.shields.io/badge/Petal%20White-FFFFFF-FFFFFF?style=flat-square&labelColor=3A2A26)
![Sky](https://img.shields.io/badge/Sky-1B9BD8-1B9BD8?style=flat-square)
![Marigold](https://img.shields.io/badge/Marigold-F7A21B-F7A21B?style=flat-square)
![Sunflower](https://img.shields.io/badge/Sunflower-FFC414-FFC414?style=flat-square)
![Poppy](https://img.shields.io/badge/Poppy-EF4B2C-EF4B2C?style=flat-square)
![Leaf](https://img.shields.io/badge/Leaf-2C9F4B-2C9F4B?style=flat-square)

All the puns and flower verbs live in [`src/minion/garden.py`](src/minion/garden.py), so you can add your own.
The terminal uses truecolor and respects `NO_COLOR`.

## 🧰 Skills

Memory holds facts. **Skills hold procedures**: a folder with a `SKILL.md` (name, one-line description, steps) and
any scripts it needs. The minion keeps only the names and descriptions in mind and opens the full steps when a task
matches, so it can know many skills without a bloated prompt.

```text
you › that worked. save it as a skill
🌼 Kevin › Saved "deploy-preview": build, push the preview, post the link. Next time just say "deploy a preview".
  ❀ saving seeds for next season     create_skill deploy-preview
```

```bash
minion skills                          # list
minion skills install ../shop/.minion  # copy skills from another project's minion (or a folder, or a git URL)
minion skills share deploy-preview     # give it to every minion on this computer (the hive)
```

## 🌻 Experience and the hive

**Memory is what's true; experience is what works.** When a task teaches the minion something (it failed before it
worked, a tool behaved oddly, there's a better way), it records a short **lesson** in `.minion/experience/`. The next
time you ask for something similar, matching lessons are added to your message automatically, so it doesn't make
the same mistake twice.

```text
🌼 Kevin › Fixed: the tests need the database migrated first. I'll remember that.
  ❁ pressing a flower      record_lesson Migrations before tests
  …a week later…
you › run the test suite
  (recalled: [success] Migrations before tests)
🌼 Kevin › Migrated, then ran the suite: 31 passed.
```

**The hive** is a folder every minion on your computer learns from (`~/.minion-hive` by default). Share lessons and
skills there and a new minion in another project starts out knowing them. Point it at a synced or git-backed folder
(`minion config experience.hive ~/Dropbox/minion-hive`) and a whole team's minions learn from each other.
Private lessons (`private: true`) never leave the minion, and anything that looks like a key or token is refused.

**Growth:** lessons, skills, sharing and recalls earn XP, and the minion grows
🌰 Seed → 🌱 Sprout → 🌿 Seedling → 🌷 Bud → 🌼 Bloom → 💐 Bouquet → 🏡 Garden.

```bash
minion experience                        # level, XP and recent lessons
minion experience search docker build    # find lessons
minion experience share                  # share with the hive
minion experience export kevin.zip       # lessons + skills in one file
minion experience import kevin.zip       # …that another minion can learn from
```

## 🖥️ The dashboard

```bash
minion dashboard              # opens http://127.0.0.1:7766/?t=… in your browser
minion dashboard --channels   # and keeps Telegram/Discord and the heartbeat running
```

One page to tend your minion: its growth and level, brain, safety mode, heartbeat and channels; its memory files
(editable); skills; lessons and the hive; every past conversation; and a chat box. When it asks before acting, the
Allow / Deny / Always buttons show up right in the chat. It only listens on your computer, and the link carries a
secret token, so other people and other web pages can't use it.

## ✋ Ask before acting

By default a minion acts on its own. Choose how much it may do without you:

| Mode | It asks before… | Good for |
|---|---|---|
| 🌿 **`free`** *(default)* | nothing | your own machine, when you trust it |
| 🌼 **`careful`** | risky actions: shell commands (except safe ones like `ls`, `git status`, `pytest`), changing project files, deleting files, connecting channels | everyday use |
| 🛡️ **`strict`** | everything except reading | new minions, shared bots, sensitive projects |

```text
  ✋ Kevin asks before digging in the soil (shell command)
     git push origin main
  Allow? [y]es · [n]o · [a]lways allow commands starting with "git push" › n
  🚫 not allowed: the minion will explain or find another way

🌼 Kevin › Okay, I didn't push. Want me to open a pull request instead?
```

- **In the terminal** you answer y / n / a. **On Telegram and Discord** you tap ✅ Allow · ❌ Deny · ♾️ Always
  (only you can tap them). Nobody answering within 10 minutes means **no**.
- **"Always"** saves a rule (`commands starting with "pytest"`, `files matching src/*`), so it asks less over time.
  Chained commands (`;`, `&&`, `|`, `>`) always ask again. `minion rules` lists and removes rules.
- **Heartbeats** have nobody to ask, so risky steps are skipped and mentioned in the alert.
- **Different mode per channel:** e.g. relaxed in the terminal, careful on your phone.

```bash
minion safety careful                      # or free / strict
minion safety strict --channel telegram    # stricter on one channel
minion rules                               # your "always allow" rules
```

With ChatGPT sign-in, Codex runs commands itself, so `careful` and `strict` switch it to Codex's own sandbox
(`workspace-write` and `read-only`), and approval prompts cover the minion's own tools.

## ⚠️ Read this: security is yours

A minion is powerful on purpose: in the default `free` mode it runs **with your user's permissions and doesn't ask
before acting**. It can run any command and touch any file you can, and anyone it accepts on Telegram or Discord can ask it to.

- 🌼 **Turn on `careful` mode** when you want a say before risky actions (see above).
- 🪴 **Plant it somewhere safe:** a VM, a container or a dedicated user account for anything sensitive.
- 🤝 **Keep pairing on:** the first person to message the bot becomes its only allowed user.
- 🔑 **Paste tokens in the hidden terminal prompt**, not in chat messages (chat goes to the model provider).
- 🐛 **Prompt injection is real:** web pages, files and messages can try to trick any agent.

---

## 📚 Reference

<details>
<summary><b>🗂️ The workspace (<code>.minion/</code>)</b></summary>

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
    ├── HEARTBEAT.md      ← checklist for scheduled check-ins
    ├── memory/           ← daily notes (YYYY-MM-DD.md)
    ├── skills/           ← procedures it can repeat (<name>/SKILL.md + scripts)
    ├── experience/       ← lessons learned (one .md each; stats.json stays on this computer)
    ├── inbox/            ← files you send it on Telegram
    ├── sessions/         ← conversation history per channel
    ├── config.json       ← brain, safety, heartbeat… (travels with the project)
    ├── config.local.json ← this computer only: Codex path, Telegram/Discord pairing (ignored)
    ├── .gitignore        ← keeps keys, chats and machine settings out of git
    └── credentials.json  ← API keys and bot tokens (chmod 600, ignored)
```

`minion` finds the nearest `.minion/` from the current folder upward; `--home PATH` or `MINION_HOME` picks one explicitly.
Shell commands run inside `.minion/` by default; `minion config shell.cwd project` makes them run from your project root.

</details>

<details>
<summary><b>🧠 Brains: sign-in and API keys</b></summary>

`minion init` and `minion auth` offer four ways to give the minion a brain:

| Choice | What you need | How it works | Billing |
|---|---|---|---|
| **1. Claude: browser sign-in** | a [Claude Console](https://platform.claude.com) account with credits, plus the Anthropic CLI `ant` | runs `ant auth login`; the SDK reads and refreshes the OAuth profile (`~/.config/anthropic/`) | pay-as-you-go on your Console account |
| **2. Claude: API key** | an `sk-ant-...` key | stored in `credentials.json` or `ANTHROPIC_API_KEY` | pay-as-you-go |
| **3. ChatGPT: sign-in** | a ChatGPT plan, plus the Codex CLI (the minion offers to install it) | runs `codex login`; each message runs `codex exec`, OpenAI's own client and login | your ChatGPT plan's Codex usage |
| **4. OpenAI: API key** | an `sk-...` key, or any OpenAI-compatible server (Ollama, vLLM, OpenRouter…) | stored in `credentials.json` or `OPENAI_API_KEY` | pay-as-you-go (or free, locally) |

- **Codex auto-install:** the minion detects your OS (macOS / Linux / WSL / Windows) and tools, shows the exact
  command, and installs only if you say yes. It tries OpenAI's official installer first (no Node.js, no admin rights), then Homebrew or npm.
- **Your sign-in tokens stay with `ant` and `codex`**; the minion never reads or stores them. Without a browser,
  sign-in uses a code you paste (`--no-browser` / `--device-auth`).
- **Not possible:** Claude.ai Pro/Max subscriptions can't power third-party tools (Anthropic's terms). Use option 1 or 2.
- **With ChatGPT, Codex is the brain:** it uses its own shell and file tools, reaches the minion's extras (`notify`,
  `setup_channel`, `channel_status`) through a built-in MCP server (`minion mcp`), and reads the minion's memory files
  on every message. It runs with full access by default; `minion config codex.bypass_sandbox false` uses Codex's sandbox.
- **Claude** requests use adaptive thinking, an `effort` level, prompt caching, server-side compaction for long
  conversations and automatic fallback on refusals.
- Environment variables (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `TELEGRAM_BOT_TOKEN`, `DISCORD_BOT_TOKEN`,
  `DISCORD_WEBHOOK_URL`) override `credentials.json`.

</details>

<details>
<summary><b>📱 Telegram & Discord</b></summary>

Ask your minion ("connect Telegram") and it guides you, or run `minion setup telegram` / `minion setup discord`.
Both validate the token, store it, enable the channel, then pair on the first message.

- **Telegram** (about a minute, from your phone): message **@BotFather**, send `/newbot`, copy the token. It uses long
  polling, so you don't need a public URL or open port. It answers private chats; in groups, it answers @mentions,
  replies, and every message in `telegram.chat_ids`. Files you send are saved to `.minion/inbox/`.
- **Discord:** create an application at <https://discord.com/developers/applications>, copy the token from the
  **Bot** page and turn on **Message Content Intent**. Setup prints the invite URL. It answers DMs, @mentions and every
  message in `discord.channel_ids`. An optional webhook lets the minion post notifications.
- **Pairing:** while `allowed_user_ids` is empty, the first person to message the bot privately becomes its owner.
  Re-pair with `minion config telegram.allowed_user_ids []` and `minion config telegram.pairing true` (same for `discord`).
- **Bot picture:** upload [`src/minion/assets/logo.png`](src/minion/assets/logo.png) (`/setuserpic` in BotFather, or the
  Discord developer portal).
- In chat: `/help` and `/new` (fresh conversation). Turn off the live status message with
  `minion config telegram.status_messages false`.

</details>

<details>
<summary><b>⌨️ Commands</b></summary>

| Command | What it does |
|---|---|
| `minion init` | create a minion in `./.minion`, pick a brain, meet it |
| `minion chat` | talk in the terminal; connected channels run alongside (`--no-channels` to skip) |
| `minion serve` | run Telegram/Discord and the heartbeat without a terminal (servers) |
| `minion heartbeat [--on\|--off\|--every MIN\|--hours HH:MM-HH:MM\|--now]` | scheduled check-ins |
| `minion safety [free\|careful\|strict] [--channel C] [--timeout S]` | ask before acting |
| `minion rules [--remove N\|--clear]` | "always allow" rules |
| `minion telegram` / `minion discord` | run a single channel |
| `minion ask "…"` | one-shot question (also reads stdin) |
| `minion setup telegram\|discord` | connect a channel by hand |
| `minion auth` | sign in again or switch brain |
| `minion git [--travel\|--local] [--yes]` | check and fix how git treats the minion |
| `minion status` | identity, brain, channels, sessions |
| `minion config [key] [value]` | show or change settings |
| `minion skills [show\|new\|install\|share\|remove]` | skills the minion knows |
| `minion experience [search\|share\|export\|import\|forget]` | lessons, level and the hive |
| `minion dashboard [--channels] [--port N]` | the web dashboard |
| `minion reset [--rebirth]` | clear conversations (and restore `BOOTSTRAP.md`) |
| `minion help [topic]` | the built-in guide |

In the terminal chat: `/help [topic]`, `/new`, `/status`, `/heartbeat`, `/exit`.

</details>

<details>
<summary><b>⚙️ Configuration</b></summary>

```bash
minion config                                   # show everything
minion config model claude-sonnet-5-5
minion config anthropic.effort xhigh            # low | medium | high | xhigh | max
minion config openai.base_url http://localhost:11434/v1
minion config shell.cwd project                 # run commands from the project root
minion config shell.timeout 600
minion config max_steps 100                     # tool steps per message
minion config telegram.show_tool_calls true     # post "⚙ tool" lines in chat
```

</details>

<details>
<summary><b>🧰 Tools & extending</b></summary>

Built in: `read_file`, `write_file`, `edit_file`, `delete_file`, `list_dir`, `bash`, `web_fetch`, `notify`,
`setup_channel`, `channel_status`. Relative paths resolve inside `.minion/`.

Add your own from Python:

```python
from minion import Minion, Tool

kevin = Minion.load()
kevin.agent.toolbox.add(Tool(
    name="deploy",
    description="Deploy the app to staging.",
    parameters={"type": "object", "properties": {}, "required": []},
    handler=lambda ws, args: run_my_deploy(),
))
kevin.ask("ship it to staging")
```

</details>

## 🛠️ Development

```bash
git clone https://github.com/spyamine/Minion-monster-.git && cd Minion-monster-
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

The step-by-step guide (playground minion, test bots, VS Code, Git workflow) is in **[docs/DEVELOPING.md](docs/DEVELOPING.md)**.

Code map: `workspace.py` (files, config, prompt) · `agent.py` (loop, sessions) · `tools.py` · `providers/`
(Claude, OpenAI, Codex) · `channels/` (terminal, Telegram, Discord) · `garden.py` (the look) · `cli.py`.
The full tour is in **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

## 🌳 Roadmap

Ideas, not promises:

- [x] Heartbeats: the minion checks in on a schedule ("anything to water today?")
- [ ] More channels: Slack, WhatsApp, email
- [ ] Voice notes → text on Telegram
- [x] An optional "ask before acting" mode (`free` / `careful` / `strict`)
- [ ] A container sandbox for shell commands
- [ ] A TypeScript runtime that reads the same `.minion/` folders

---

<p align="center">
  <img src="docs/logo-animated.svg" width="72" alt=""><br>
  <sub>Plant a minion. Watch it grow. 🌱</sub><br>
  <sub>Proprietary software. All rights reserved.</sub>
</p>
