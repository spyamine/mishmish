<p align="center">
  <img src="docs/banner.svg" alt="mishmish: little agents that grow on you" width="100%">
</p>

<p align="center">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-1B9BD8?style=for-the-badge&labelColor=3A2A26">
  <img alt="Brains: Claude, ChatGPT or local" src="https://img.shields.io/badge/brain-Claude%20%C2%B7%20ChatGPT%20%C2%B7%20local-F7A21B?style=for-the-badge&labelColor=3A2A26">
  <img alt="Channels: terminal, Telegram, Discord" src="https://img.shields.io/badge/talk-terminal%20%C2%B7%20telegram%20%C2%B7%20discord-2C9F4B?style=for-the-badge&labelColor=3A2A26">
  <a href="https://github.com/spyamine/mishmish/actions/workflows/tests.yml"><img alt="Tests" src="https://img.shields.io/github/actions/workflow/status/spyamine/mishmish/tests.yml?style=for-the-badge&label=tests&labelColor=3A2A26"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-2C9F4B?style=for-the-badge&labelColor=3A2A26"></a>
  <img alt="Status: early preview" src="https://img.shields.io/badge/status-early%20preview-EF4B2C?style=for-the-badge&labelColor=3A2A26">
</p>

<p align="center">
  <a href="#-the-idea">The idea</a> ·
  <a href="#-meet-your-mishmish">Meet your mishmish</a> ·
  <a href="#-it-travels-with-your-project">Travels</a> ·
  <a href="#-how-it-works">How it works</a> ·
  <a href="#-quick-start">Quick start</a> ·
  <a href="#-the-heartbeat">Heartbeat</a> ·
  <a href="#-it-never-goes-dead">Never dead</a> ·
  <a href="#-ask-before-acting">Ask first</a> ·
  <a href="#-the-garden">The garden</a> ·
  <a href="#-skills">Skills</a> ·
  <a href="#-experience-and-the-hive">Experience</a> ·
  <a href="#%EF%B8%8F-the-dashboard">Dashboard</a> ·
  <a href="#-reference">Reference</a> ·
  <a href="docs/ARCHITECTURE.md">Architecture</a> ·
  <a href="docs/DEVELOPING.md">Develop</a>
</p>

<p align="center"><b>A small AI agent that lives in your project folder and talks to you from the terminal, Telegram or Discord.</b></p>

<p align="center"><img src="docs/demo.gif" alt="A mishmish in the terminal: it finds a coupon bug, fixes it, runs the tests, then asks before sending a preview" width="80%"></p>

<p align="center"><sub>The real app, recorded in a sample project. Only the brain's answers are scripted (<a href="docs/demo/README.md">how</a>).</sub></p>

**Install** (one line, no admin rights, installs Python too if needed)

```bash
# macOS · Linux · WSL
curl -fsSL https://raw.githubusercontent.com/spyamine/mishmish/main/install.sh | sh
```

```powershell
# Windows (PowerShell)
irm https://raw.githubusercontent.com/spyamine/mishmish/main/install.ps1 | iex
```

**Three commands** (`mish` is a short name for `mishmish`)

```bash
mishmish init     # plant a mishmish in this project and choose its brain
mishmish chat     # talk to it in the terminal
mishmish serve    # reach it from Telegram or Discord too
```

Everything below is the long version: how it thinks, what it can touch, and how to keep it safe.

---

## 🌱 The idea

Most AI assistants live somewhere else: a website, a cloud service, a server you have to babysit.
**A mishmish lives with your work.** You plant it in a folder, and it grows there.

- **It lives inside your project.** `mishmish init` creates a `.mishmish/` folder next to your code. That folder *is* the
  mishmish: its personality, its memories, its notes and its conversations. Copy the folder and you copy the mishmish.
- **Its soul is plain text.** Who it is, who you are and what it remembers are ordinary Markdown files
  (`SOUL.md`, `USER.md`, `MEMORY.md`…). You can read them, edit them and version them with git. Nothing is hidden in a database.
- **It's born, not configured.** On first launch it runs a little birth ritual (`BOOTSTRAP.md`): you choose its
  name, personality and emoji together. Then it deletes the ritual. It only gets born once.
- **It actually does things.** It reads and writes files, runs commands, browses the web, and messages you when
  a long job is done. It's an agent, not a chatbot.
- **It talks where you are.** In the terminal while you code, or from your phone on Telegram or Discord. One mishmish,
  one memory, every channel.
- **It brings its own brain, or borrows yours.** Sign in with your ChatGPT account, use Claude, or run a local model. When one
  runs out, it warns you and carries on with another. It never goes dead.

> Inspired by the "personal agent with a soul file" idea popularized by projects like OpenClaw, shrunk down
> into something you `pip install` and drop into any project.

| | A typical hosted assistant | A mishmish |
|---|---|---|
| Where it lives | A cloud service or a server | A `.mishmish/` folder in your project |
| Its memory | Hidden in a database | Markdown files you can read and edit |
| Its personality | A settings page | Chosen together on its first day, in conversation |
| How you reach it | Its app or website | Terminal, Telegram, Discord, Python |
| What it can touch | What the service allows | Your project, with your permissions |

## 🌼 Meet your mishmish

```text
$ mishmish init
👾 A mishmish egg was laid in ~/projects/shop/.mishmish

Should your mishmish travel with the project?  [Y/n] ⏎
  ✓ wrote .mishmish/.gitignore
  ✓ Git agrees: your mishmish travels with the project; keys, chats and machine settings stay here.

How should your mishmish think?
  1) Claude:  sign in with your browser
  2) Claude:  paste an API key
  3) ChatGPT: sign in with your ChatGPT account
  4) OpenAI:  paste an API key (or a local model)
Choose [1]: 3
✓ Codex installed
✓ Saved. Your mishmish can think now.

     ✿
  ❀  │  ✾     A new mishmish is awake
   ╲ │ ╱      codex/default · /help
  ◥◣╲│╱◢◤
     │

👾 mishmish › *stretches petals* Oh! Hello! I just woke up inside your shop project.
            What should I call myself?
you › Mishmish. Cheerful but sharp.
🌼 Mishmish › Mishmish it is. And who are you?
   ...
🌼 Mishmish › Want to reach me from your phone too? Telegram takes about a minute.
you › yes
🌼 Mishmish › Open @BotFather in Telegram and send /newbot. I'll ask for the token next.
  ❀ planting a new path        setup_channel telegram
Paste your telegram bot token (input hidden): ********
🌼 Mishmish › Done! Open https://t.me/mishmish_shop_bot and press Start.
[telegram] paired with Sam (user id 1234). Only they can talk to me there now.
🌼 Mishmish › Paired! What should we grow first?
```

From then on, run `mishmish chat` in the terminal, or just message it on Telegram.

## 🧳 It travels with your project

Your mishmish can be **part of the repository**. `mishmish init` asks whether it should travel with the project,
checks your `.gitignore` with git itself, and offers fixes (it asks first and never commits for you):

| Travels with the code (committed) | Stays on this computer (ignored) |
|---|---|
| name, personality, project memory, lessons, heartbeat checklist, shared settings (`config.json`) | who you are (`USER.md`, `PREFERENCES.md`), daily notes, private lessons, tracked work, keys (`credentials.json`), chats (`sessions/`), files you sent (`inbox/`), this machine's settings (`config.local.json`) |

A mishmish made before December 2026 may have your notes in git. `mishmish privacy` (or Settings → Personal files on the
dashboard) shows it and helps you keep them here. It copies only what you pick, keeps a backup, and never touches git.
Either way, what it writes about you from now on stays out of git: it goes in `.mishmish/private/added/` and is read with the old.

Clone the project on another computer, or share it with a teammate, and the **same mishmish** shows up. Run
`mishmish auth` there (keys never travel), then `mishmish chat`. When someone new talks to it, it asks who they are.

```bash
mishmish git            # check that git agrees (and fix it)
mishmish git --local    # or keep the whole mishmish off git
```

## 🌿 How it works

```mermaid
flowchart LR
    subgraph You
      T["💻 Terminal<br/>mishmish chat"]
      TG["✈️ Telegram"]
      DC["🎮 Discord"]
      PY["🐍 Python<br/>Mishmish.ask()"]
    end

    subgraph Mishmish["🌼 Your mishmish"]
      A["Agent loop<br/>think → act → repeat"]
      W[("📁 .mishmish/ workspace<br/>SOUL · USER · MEMORY<br/>daily notes · sessions")]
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
2. **The mishmish remembers.** Its workspace files (identity, personality, what it knows about you, long-term
   memory, today's and yesterday's notes) go into the prompt on *every* turn. That's how it stays itself.
3. **The brain decides** what to say or which tool to use: read a file, run a command, fetch a page.
4. **The mishmish acts**, tells you what it's about to do in its own voice, then shows each step as it goes ("✾ digging in the soil  Running the tests"), and loops until the job is done.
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
| 📎 **Take files** | Send it a photo, PDF or voice note on Telegram; it lands in `.mishmish/inbox/`. |
| 🎙 **Listen** | Send a voice message on Telegram or Discord, or type `/voice` in the terminal and speak: it shows what it heard, then answers. Whisper runs on your computer, picked for its graphics card or processor. |
| 🪄 **Set itself up** | It walks you through connecting Telegram/Discord and installs Codex for you (asking first). |
| ❓ **Explain itself** | `mishmish help`, `/help` in any chat, or just ask it: "how do I change your model?" |
| 🧰 **Learn skills** | Save a procedure once ("deploy a preview"), repeat it reliably. Install skills from other projects or git. |
| 🌻 **Gain experience** | Records lessons from its work, recalls them before similar tasks, and grows from 🌰 Seed to 🏡 Garden. |
| 🐝 **Learn from other mishmishes** | Share lessons and skills through the hive, a folder every mishmish on your computer (or team) learns from. |
| 🖥️ **Show you everything** | `mishmish dashboard`: everything the terminal can do, with buttons, including every chat and every file. |
| 🐍 **Live in your code** | `from mishmish import Mishmish; Mishmish.load().ask("…")`, plus your own custom tools. |

## 🚀 Quick start

Open a terminal in your project and paste **one line**. It installs everything (even Python, if needed),
puts `mishmish` on your PATH, asks where your mishmish should live and introduces you.

**macOS · Linux · WSL**

```bash
curl -fsSL https://raw.githubusercontent.com/spyamine/mishmish/main/install.sh | sh
```

**Windows** (PowerShell)

```powershell
irm https://raw.githubusercontent.com/spyamine/mishmish/main/install.ps1 | iex
```

> ⚠️ **Windows:** before installing again or updating, close every running mishmish (chat, dashboard, `serve`).
> Windows can't replace files that are in use, even as admin.

After that, just chat:

```bash
mishmish chat          # in any project with a mishmish
mishmish init          # plant a mishmish in another project
mishmish update        # get the newest mishmish (it also tells you when one is out)
```

<details>
<summary>What the installer does, options and uninstalling</summary>

Everything goes in your home folder, no admin rights:

1. installs [uv](https://docs.astral.sh/uv) if it's missing (uv also downloads Python 3.10+ when needed);
2. installs mishmish as an isolated tool: its own environment, your system Python is never touched;
3. adds uv's tool folder (`~/.local/bin`) to your PATH;
4. asks which project your mishmish should live in and runs `mishmish init` there.

Options, set before the command (`curl … | MISHMISH_REF=v0.2.0 sh`, or `$env:MISHMISH_REF = "v0.2.0"` on Windows):
`MISHMISH_REF` (a tag like `v0.2.0`, a branch or a commit; the default is the newest release), `MISHMISH_CHANNEL=main` (the newest code instead of the newest release, for testers), `MISHMISH_SOURCE` (a local checkout or URL), `MISHMISH_NO_INIT=1` (install only),
`MISHMISH_NO_MODIFY_PATH=1` (leave your shell files alone).

`mishmish update` follows the channel you installed: releases by default, or `mishmish update --main` for the newest code (`--stable` goes back). `mishmish chat` checks GitHub for a new version at most once a day, in the background; turn that off with
`MISHMISH_NO_UPDATE_CHECK=1`. Uninstall with `mishmish alias remove --all` (if you added other names), then `uv tool uninstall mishmish` (your mishmishes' `.mishmish/` folders stay).

**Installed before 0.2.0?** The package used to be called `minion-monster`. The newest versions' `mishmish update` move you over by themselves, but an older copy's `update` fails with `Executables already exist: minion, mishmish`. Run the installer once (`curl -fsSL https://raw.githubusercontent.com/spyamine/mishmish/main/install.sh | sh`, or `irm https://raw.githubusercontent.com/spyamine/mishmish/main/install.ps1 | iex` on Windows). It removes the old tool and installs the new one, and your mishmishes stay. By hand: `uv tool uninstall minion-monster`, then run the installer again.

Prefer pip? `pip install "git+https://github.com/spyamine/mishmish.git"` in a virtual environment works too.
</details>

**No API key?** Choose **ChatGPT sign-in** during `mishmish init`. If OpenAI's Codex CLI isn't installed, the mishmish
detects your system and offers to install it. It always asks first.

## 💓 The heartbeat

A mishmish doesn't only answer: it can **check in on its own**. Tell it what to keep an eye on:

```text
you › keep an eye on the tests and tell me if they fail. Also remind me on Fridays after 4pm to write the weekly update.
🌼 Mishmish › On it! I added both to my heartbeat checklist and turned it on (every 30 min, 08:00–22:00).
```

Every 30 minutes it wakes up, reads `HEARTBEAT.md`, does the checks that are due, and then:

- **all quiet:** it stays silent (no message, no noise);
- **something's up:** you get a short message in the terminal *and* on Telegram/Discord:
  > 🌿 Mishmish: Heads up: 2 tests fail in test_cart.py since the last commit.
- **it couldn't check:** it tells you once, and never counts it as all quiet.

```bash
mishmish heartbeat                         # status and where the checklist is
mishmish heartbeat --on --every 30 --hours 08:00-22:00 --timezone Europe/Paris
mishmish heartbeat --now                   # run one check right now (or /heartbeat in the chat)
```

**Some checks need no brain at all.** "Tell me if the nightly backup is late" becomes a check that reads one file's date. It costs
nothing, tells you once when it goes wrong and once when it is fine again, and starts only after you approve it:

```bash
mishmish watch                             # every check, its last success, and what is overdue
mishmish watch approve ID                  # also: run, pause, resume, off (or /watch in a private chat, or the Work page)
```

It can watch a file's age, a saved test report (`pytest --junitxml=FILE`), or ask your brain a question within limits you set.

It runs while `mishmish chat`, `mishmish dashboard --channels` or `mishmish serve` is open, by one of them at a time. Nothing runs while the computer sleeps: when it wakes, the latest missed check is made once. `mishmish serve` also goes on with a mission you started when its window closed or a subscription limit is back. While the checklist is empty, beats are skipped and cost nothing.

## 🌸 The garden

The mishmish is a little bouquet, and it grows while it works.

<table>
<tr>
<td width="50%" valign="top">

**In the terminal**

```text
  ✿ smelling the roses     read_file README.md
  ✾ digging in the soil        Running the tests
  ✗ Oops, a weed.          exit code 1
  ✂ pruning                edit_file cart.py
  ❀ Photosynthesizing… 12s · ctrl-c to interrupt

🌼 Mishmish › Fixed! All 31 tests pass.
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
> **Mishmish:** Fixed! All 31 tests pass.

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

All the puns and flower verbs live in [`src/mishmish/garden.py`](src/mishmish/garden.py), so you can add your own.
The terminal uses truecolor and respects `NO_COLOR`.

## 🧰 Skills

Memory holds facts. **Skills hold procedures**: a folder with a `SKILL.md` (name, one-line description, steps) and
any scripts it needs. The mishmish keeps only the names and descriptions in mind and opens the full steps when a task
matches, so it can know many skills without a bloated prompt.

```text
you › that worked. save it as a skill
🌼 Mishmish › Saved "deploy-preview": build, push the preview, post the link. Next time just say "deploy a preview".
  ❀ saving seeds for next season     create_skill deploy-preview
```

```bash
mishmish skills                          # list
mishmish skills install ../shop/.mishmish  # copy skills from another project's mishmish (or a folder, or a git URL)
mishmish skills share deploy-preview     # give it to every mishmish on this computer (the hive)
```

Some skills come with mishmish, so every mishmish in every project has them: `voice-messages` knows how to transcribe
recordings and set up Whisper for the computer (see `mishmish help voice`).

## 🌻 Experience and the hive

**Memory is what's true; experience is what works.** When a task teaches the mishmish something (it failed before it
worked, a tool behaved oddly, there's a better way), it records a short **lesson** in `.mishmish/experience/`. The next
time you ask for something similar, matching lessons are added to your message automatically, so it doesn't make
the same mistake twice.

```text
🌼 Mishmish › Fixed: the tests need the database migrated first. I'll remember that.
  ❁ pressing a flower      record_lesson Migrations before tests
  …a week later…
you › run the test suite
  (recalled: [success] Migrations before tests)
🌼 Mishmish › Migrated, then ran the suite: 31 passed.
```

**The hive** is a folder every mishmish on your computer learns from (`~/.mishmish-hive` by default). Share lessons and
skills there and a new mishmish in another project starts out knowing them. Point it at a synced or git-backed folder
(`mishmish config experience.hive ~/Dropbox/mishmish-hive`) and a whole team's mishmishes learn from each other.
What it learns by itself stays private until you read it and say so: `mishmish experience review`, or "Trust it" on the Lessons
page. Private lessons (`private: true`) never leave the mishmish, and anything that looks like a key or token is refused.

**Ask what it knows.** `mishmish knowledge` (or `/knowledge` in a chat, or the Knowledge page) lists every fact, preference,
lesson and skill with its source. Correct it, forget it, or let others read it. Groups only get what you said they may read, in
the exact words you saw. What the mishmish writes by itself waits for you.

**Did it help?** When a helper follows a lesson, mishmish notes it and looks at how that work ended: checks passed, failed, or
nothing to go by. `mishmish experience evidence` shows it, and `worked ID` or `failed ID` lets you say so yourself. A lesson that
helped in three separate pieces of work is offered to you as a **skill**: `mishmish skills grow` shows the whole draft, and
nothing is saved before your yes. `mishmish skills off NAME` turns one off, `versions` and `restore` bring an earlier one back.

**Growth:** lessons you keep, skills in use, sharing and confirmed help earn XP, and the mishmish grows
🌰 Seed → 🌱 Sprout → 🌿 Seedling → 🌷 Bud → 🌼 Bloom → 💐 Bouquet → 🏡 Garden.

```bash
mishmish experience                        # level, XP and recent lessons
mishmish experience search docker build    # find lessons
mishmish experience share                  # share with the hive
mishmish experience export mishmish.zip       # lessons + skills in one file
mishmish experience import mishmish.zip       # …that another mishmish can learn from
```

## 🖥️ The dashboard

```bash
mishmish dashboard              # opens http://127.0.0.1:7766/?t=… in your browser
mishmish dashboard --channels   # and keeps Telegram/Discord and the heartbeat running
```

Installing also puts **Mishmish** on your Desktop. Double-click it: it opens your last project, or a page where you choose a folder and create one (`mishmish launcher` makes the icon again). Settings has the Quit button.

<p align="center"><img src="docs/dashboard.gif" alt="The dashboard: a plan waits in the Garden, you approve and start it, its tasks are checked by the tests, and you decide about publishing" width="90%"></p>

One page to tend your mishmish, with no terminal needed. Whatever a command can do, a button can
do: choose and sign in to brains, connect Telegram and Discord, change any setting, install skills, move lessons between
projects, update mishmish. **Conversations** shows every chat on every channel, whichever brain answered. **Files** lists
everything in the mishmish's folder, apart from files holding secrets. When it asks before acting, the buttons show up right
in the chat, and you can press Stop or add a message while it works.

**The Garden** is its first page: all your projects, with what needs you first, then what is at work, then the quiet ones
(`mishmish garden` shows the same list). Open another project while a job runs: the job goes on, and its questions stay in
its own project. Above the projects is what waits for your answer anywhere: **Open it** takes you to the project that asks, and
you read and answer it there. The list has names and numbers only, and looking at it starts nothing.

The page shows what's really there and updates by itself: it says when a channel isn't running, and won't let a save
overwrite what your mishmish just wrote. It only listens on your computer, and the link carries a secret token, so other
people and other web pages can't use it.

## 🧠 It never goes dead

Running out of usage costs a mishmish a brain, never its life. It warns before a brain runs out, can move to another one,
and always tells you what it's running on.

```text
$ mishmish brain
Brain    Codex · default model
Usage    5-hour 67% · weekly 28% · checked 2 minutes ago
Next     Claude Code, then Legume mode (qwen2.5:3b)
Health   OK
Switch   ask

  1  Codex               active                    5-hour 67% · weekly 28%
  2  Claude Code         ready                     5-hour 12% · weekly 16%
  3  Legume mode         ready                     qwen2.5:3b
```

**You choose how switching behaves** with `mishmish brain mode`:

| Mode | While the brain still has usage | When it's really out |
|---|---|---|
| `auto` | Warns, then switches at 95% if another real brain is available, and says so | Moves to the next brain and says so |
| **`ask`** *(default)* | Warns, then proposes the switch at 95%. Stays put until you answer | Local help only until you say yes: nothing goes to another vendor without you |
| `off` | Warns only | A plain status reply |

**Legume mode** is the last resort and a limited one: a small local model that replies, reads project files, keeps notes, notifies you and
queues bigger requests. It can't run commands, change project files or browse, and that limit is enforced in code. Set
it up with `mishmish brain add legume`, which recommends a model for your computer and asks before downloading. When
a real brain returns, it lists what's queued and asks before running anything, one request per message. A saved request never gets more rights than it
was asked with: if its account was linked since, or settings got looser, it waits until you adopt it (`mishmish brain queue`).

Below that sits **the floor**: a plain reply, with no model and no network, saying what's out, when it should return and
what to run. Your channels stay up, and a mishmish starts even with no working brain at all.

The conversation carries across: every session keeps a small neutral log, so the next brain gets a note about what
happened, even though the brain that just ran out can't summarize anything. If a turn died midway, the note says it may
have partly finished, so the next brain checks before repeating anything.

**Your consent comes first.** The first time, a mishmish asks once whether each program it finds may be used as a
backup. Until you answer, only local brains can step in. `mishmish brain block` excludes one project. API-key brains are
only used if you add them, each with a monthly cap (`mishmish brain add anthropic --cap 20`). A project's committed
`config.json` can't choose any of this.

**Several accounts stay signed in at once**, each in its own folder (`mishmish brain add codex --account work`), and each
project can have its own default. While it runs, mishmish never hops between accounts of one kind when one runs out: it moves
on to another kind of brain and offers you the others, with a button each. Your choice stays until you change it.

**Starting with an empty brain.** When you launch `mishmish chat` or `mishmish serve` and the home brain has 5% or less
left in its tightest window, mishmish first refreshes the usage of every account (when readings are over 10 minutes old),
then switches to the account with the most left, and says so. It only moves when the other account has at least 10 points
more, never jumps to an account whose usage is unknown, and never uses another kind of brain you haven't allowed.

`/brain account claude_code NAME` always takes effect: it also clears this project's own default for that kind, and says so.
Add `project` at the end to pin the account for this project only.

Open **Brains → Brains for this project** in the dashboard to see the configured accounts and local brains, including
entries this project has disabled. Use **Enable here**, **Disable here**, or **Make home** for a specific account. In the
terminal, `mishmish brain list` shows the same choices and `mishmish brain enable claude_code@work` adds that account here.
The corresponding `disable` and `use` commands take the same account name. These choices are saved in the project's local
settings and leave computer-wide backup consent alone.

**Your own list, accounts included.** `mishmish brain chain g-account bberry codex` (or `/brain chain …` in any chat, or
"Your list" on the dashboard) says exactly which brains to use, in order. From then on mishmish switches by itself, with
nobody watching: when one runs out it moves to the next in the same message, says so in one line, and comes back to the
first when it's alive again. Accounts that can't help are left out and named: not signed in, the same email as one
already in the list, or a missing installation. Legume mode is only used if you name it. Hopping between accounts of one vendor is your
call: their terms are written for one person's ordinary use, so an account could be suspended. `mishmish brain chain off`
goes back to the automatic chain.

**Say what matters most.** `mishmish brain preset NAME`, or "What matters most" on the Brains page:

| Preset | What it does |
|---|---|
| `off` *(default)* | Brains are chosen as described above |
| `auto` | The usual order |
| `best` | The strong model of each brain. Models on this computer come after the others |
| `economy` | The everyday model of each brain, also for delegated work unless you chose a strong model yourself, and what costs nothing more first: local, then subscriptions, then paid brains by the price you gave. An unknown price comes last |
| `private` | Only a model on this computer. Chats, helpers, missions, learning and voice messages go to no other brain |

`mishmish brain results` (or "How each brain did here") shows how your programs did on tracked work: what a check or you decided, and
apart from that what nobody checked. With `mishmish brain results on`, and `auto` or `best`, a program that clearly did better comes
first: at least 8 judged tasks of the same kind for each, with the model it uses now, and 20 points more that worked. Delegated work
runs on the strong model, so it only counts when chat uses that one too. It's off by default.

A preset only orders or leaves out brains you already allowed. Your own list, your order and the brain you put first stay as they are,
and in `ask` and `off` the first brain stays first. `mishmish brain price openai 1.25 10` (or "What paid brains cost") says what a million
tokens cost, in and out, which is what `economy` ranks paid brains by. `mishmish brain why` says why each brain is where it is, or why it isn't used.

With `private`, if no model on this computer can answer, you're told so and nothing is sent. What you say meanwhile isn't handed to the
next brain when you turn it off. It is about who thinks: Telegram and Discord still carry their own messages, and a page it opens or a
command you allow can still use the network. Work that is already running goes on until you stop it.

**The same level after a switch.** `mishmish brain level strong` runs chat on the strong model of every brain (Opus on
Claude, the newest astra on OpenAI), `everyday` on Sonnet and the newest sol. A switch keeps the level, and the status
line shows where you are: `Claude Code (bberry) · opus`.

**Set it up by talking.** Ask in the terminal, on Telegram or on Discord: "use g-account, then bberry, then Codex, at the
strong level". mishmish changes its own settings at once, in one line each, and says how to undo it (the dashboard lists
these changes with an Undo button). It can never change which program runs, where your data goes, who can talk to it, or
safety. `mishmish config chat.change_settings false` (or the dashboard switch) takes this away.

Your browser's current session decides who gets signed in, so mishmish shows the email afterwards and warns you if
another account already uses it. For Claude Code, `--email` fills in the sign-in page. `mishmish brain remove codex
--account work` signs an account out and then deletes it.

Each brain has an everyday and a strong model (`mishmish brain model`). When usage runs low on the strong one, it steps
down to the everyday one first, before changing vendor, unless you chose a list and a level: then the level stays.

**It can hand a job to another program.** `/delegate claude_code fix the flaky tests` (or `mishmish delegate ...`) starts a
tracked coding task in the terminal or a paired Telegram or Discord DM. Use the same workspace on the runner and in the bot.
Mishmish prints the task ID as it starts and delivers the worker's report directly. On the dashboard, open "Hand a job to
another program" in the chat and choose **Tracked**. The **Work** page then lists the same tasks, wherever they started, with
their report, changed files and worktree, and buttons to stop or resume. In a terminal, `mishmish work` lists them and
`mishmish work status ID` shows one and what to do next. Neither needs a brain.

```text
/delegate list
/delegate status ID
/delegate stop ID ATTEMPT
/delegate steer ID ATTEMPT NOTE
/delegate approve ID ATTEMPT REQUEST yes|no
/delegate resume ID
/delegate resume ID codex
/delegate check ID ATTEMPT
/delegate accept ID ATTEMPT
```

**Done means checked.** A worker saying it finished is a report, not proof. Add the commands that must pass, and the task is
completed only when they do, in its own copy of your project:

```text
/delegate codex fix the flaky tests --done-when pytest -q --done-when ruff check
```

The Work page has the same field, and shows the worker's report, each check's output and your acceptance separately. A check
that fails or can't run leaves the task open to resume, and the next worker is told what failed. If the files change after a
check, its result is marked out of date. Without `--done-when`, you review the work yourself. Either way nothing is merged for
you. A check runs the code the worker just wrote, with your computer's rights and without your API keys, so attach one only
if you'd run that code yourself. Commands your `/permissions` forbid don't run.

To have a worker only read your folder and report, use `/delegate review codex TASK`. It changes nothing and needs no Git.

Other tracked tasks start from the current Git commit in a detached worktree. Commit any local edits you want the worker to see
before starting the task. The task's status shows the base commit, changed files, and worktree path for reviewing the patch.
The changes stay there until you bring them back into your branch. Request a stop from the terminal, dashboard or a linked
private bot. Status distinguishes a requested stop from a confirmed one. Steering saves a note for the next resume.
When a worker requests approval for a checked file action, the Work page and `/delegate status ID` show the same approval
ID and attempt. Use those IDs to answer from any linked private chat. Approvals are single-use and expire.
Resume uses the prior
worker session when the provider, account, model, and safety mode match. A different worker receives the task, changed
files, and any saved report. Each task accepts one active attempt. The task records and worktrees stay under the local
workspace's ignored `tasks/` directory. For a one-off job in your current checkout, including projects without a Git commit,
use `/delegate once codex TASK`. Group chats and approved suggestions use one-off delegation. On the dashboard one-off is
selected until you choose Tracked, and it never changes by itself.

**It can carry out a goal with several tasks.** Tell your mishmish the goal and ask for a mission, or write the plan on the Work
page. You read and approve the plan with its limits once. It then does one task at a time, passes results on, and stops when it
is done, at a limit, or when it needs you. Publishing is always a question for you.

```text
/mission status ID
/mission approve ID CODE
/mission start ID
/mission pause ID
/mission resume ID
/mission decide ID publish yes
/mission extend ID attempts=3 minutes=30
```

When every task is finished, it says "needs your review" until each result has passed its check or you accepted it.
The status shows the tasks verified out of the total, the next thing to do, waiting approvals, what is left of the limits, and
where each result is. It tells apart what is blocked from what was skipped because you said no. It is the same in the terminal,
on the Work page and in your linked private chats, and groups can't see it. Without Git, a mission can read, report and ask you.
It works while mishmish is open, and you resume it after a restart. In a terminal you can also give it a plan as a JSON file,
with `mishmish mission new plan.json`:

```json
{"objective": "Prepare release 1.4", "criteria": ["The tests pass"],
 "tasks": [
   {"id": "audit", "goal": "Look for unfinished work", "strategy": "review", "program": "codex"},
   {"id": "version", "goal": "Bump the version", "strategy": "worktree", "program": "codex", "after": ["audit"], "checks": ["pytest -q"]},
   {"id": "publish", "goal": "Publish it?", "strategy": "decision", "after": ["version"]}],
 "actions": ["read", "change", "check"], "budget": {"attempts": 6, "minutes": 90}}
```

A brain can also propose a delegation when a task is big and usage is low, and it shows the numbers:

```text
✋ Mishmish asks before handing this job to Claude Code:
   Refactor the billing module.
   Codex is at 88%. Claude Code is at 12%.
   So far: 2 of 3 refactor jobs went fine (only a few runs).
   Hand it over to Claude Code?
```

Nothing runs without your yes, even in `free` mode, and heartbeats can't delegate. `/stop` ends a helper, and a helper can't
delegate in turn.

**It keeps learning while someone else does the work.** The helper starts with your project's relevant lessons and skills. For
one-off delegation, mishmish can save a "what I learned" section with no model call, so this works however low your main
brain is. Helpers read content that may be hostile, so those lessons stay private until you check them
(`mishmish experience review`), and they can't overwrite a lesson you already trust. When similar lessons keep coming up,
mishmish offers to save a skill. It also keeps a record, on this computer, of which program handled which kind of job and how
it went.

```bash
mishmish brain doctor    # check every brain, for free
mishmish brain drill     # pretend the main brain died and test each backup (one tiny real message each)
```

## ✋ Ask before acting

A new mishmish starts in `careful` mode: it asks before risky actions. `mishmish init` asks which mode you want, and you can change it any time. Choose how much it may do without you:

| Mode | It asks before… | Good for |
|---|---|---|
| 🌼 **`careful`** *(the default)* | risky actions: shell commands (except safe ones like `ls`, `git status`, `pytest`), changing project files, deleting files, connecting channels | everyday use |
| 🛡️ **`strict`** | everything except reading | shared bots, sensitive projects |
| 🌿 **`free`** *(only if you choose it)* | nothing | your own machine, a project you trust. Telegram, Discord and heartbeats stay `careful` until you choose a mode for them too |

```text
  ✋ Mishmish asks before digging in the soil (shell command)
     git push origin main
  Allow? [y]es · [n]o · [a]lways allow commands starting with "git push" › n
  🚫 not allowed: the mishmish will explain or find another way

🌼 Mishmish › Okay, I didn't push. Want me to open a pull request instead?
```

- **In the terminal** you answer y / n / a. **On Telegram and Discord** you tap ✅ Allow · ❌ Deny · ♾️ Always
  (only you can tap them). Nobody answering within 10 minutes means **no**.
- **For shell commands in the terminal or on Telegram**, reply `ok` to a command prompt to allow shell commands for
  the rest of the current task. The next task asks again.
- **"Always"** saves a rule (`commands starting with "pytest"`, `files matching src/*`), so it asks less over time.
  Chained commands (`;`, `&&`, `|`, `>`) always ask again. `mishmish rules` lists and removes rules.
- **Heartbeats** have nobody to ask, so risky steps are skipped and mentioned in the alert.
- **Different mode per channel:** e.g. relaxed in the terminal, careful on your phone.

```bash
mishmish safety careful                      # the default; or strict / free
mishmish safety strict --channel telegram    # stricter on one channel
mishmish rules                               # your "always allow" rules
```

With ChatGPT sign-in, Codex runs commands itself, so `careful` and `strict` switch it to Codex's own sandbox
(`workspace-write` and `read-only`), and approval prompts cover the mishmish's own tools. Even in `free` mode Codex keeps
its sandbox. To take it off, you have to say so on this computer: `mishmish safety --codex-full-access on` (or the switch on the
dashboard's Settings page). A project's own config can never do it.

## ⚠️ Read this: security is yours

A mishmish is powerful on purpose: in `free` mode it runs **with your user's permissions and doesn't ask
before acting**, and even in `careful` mode an approved command runs with them. It can run any command and touch any file you can, and anyone it accepts on Telegram or Discord can ask it to.

- 🌼 **Keep `careful` mode on** (it's the default) so you have a say before risky actions (see above).
- 🪴 **Plant it somewhere safe:** a VM, a container or a dedicated user account for anything sensitive.
- 🤝 **Keep pairing on:** only whoever sends the one-time pairing code from your terminal becomes the bot's allowed user.
- 🔑 **Paste tokens in the hidden terminal prompt**, not in chat messages (chat goes to the model provider).
- 🐛 **Prompt injection is real:** web pages, files and messages can try to trick any agent.

---

## 📚 Reference

<details>
<summary><b>🗂️ The workspace (<code>.mishmish/</code>)</b></summary>

```
your-project/
└── .mishmish/              ← the mishmish's home (workspace)
    ├── BOOTSTRAP.md      ← first-run ritual; the mishmish deletes it once it's "born"
    ├── AGENTS.md         ← how it operates (it may edit this)
    ├── SOUL.md           ← personality and values
    ├── IDENTITY.md       ← name, emoji, vibe, purpose
    ├── USER.md           ← who you are
    ├── TOOLS.md          ← notes it keeps about your machine/project
    ├── MEMORY.md         ← curated long-term memory
    ├── PROJECT.md        ← what this project is, its layout and commands (only if you accept its proposal)
    ├── DECISIONS.md      ← dated choices, each with the file that says so (same)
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

`mishmish` finds the nearest `.mishmish/` from the current folder upward; `--home PATH` or `MISHMISH_HOME` picks one explicitly.

**Other names to type.** `mishmish alias add mm` makes `mm` another name for mishmish: `mm chat`, `mm dashboard`… work like
`mishmish chat`, and find the project from the folder you're in. `mishmish alias add naima --project` makes a name for *this*
project: `naima chat` opens it from any folder, no `cd` needed. Help and hints use the name you typed. `mishmish init` offers a
name for a new project, and the dashboard's Settings page has the same card. `mishmish alias` lists them, `mishmish alias
remove NAME` removes one. A name that would hide a program already on your computer is refused, and only you can make
one: a project can't give itself a command. See `mishmish help aliases`.

**Moved or copied a project?** mishmish tells projects apart by an identity kept on this computer, not by their folder. After a
move, a copy or a restored backup, it asks: `mishmish garden moved` (the same project) or `mishmish garden separate` (one of its
own). Until then nothing runs there by itself, and approvals and linked accounts from before don't count.

**Between projects.** Under Garden → Between projects (or `mishmish share`) you can give one lesson or skill to another project, or ask it
to do something. You see the exact words first, without keys, email addresses or folders of this computer. What arrives waits for your review
there, and a job waits for your approval there. Close a way whenever you like: nothing more goes, and you are told what went before.

**Coming from the old name (minion)?** Nothing breaks. An existing `.minion/` folder is found and used in place, the
`minion` command still works, `MINION_*` variables are still read, and an existing `~/.minion-hive` keeps being used.
To switch a project over, run `git mv .minion .mishmish` (the folder's own `.gitignore` comes along).

</details>

### Working on a project

Run `mish init` in a repository. When you trust the project to run code on this computer, choose
**Developer** at the trust prompt. In an existing project, type `/permissions developer` in local
chat or run `mish permissions developer` in your shell. You can switch again between turns.

| Local chat command | What it allows |
| --- | --- |
| `/permissions` | Show the current profile and project directory |
| `/permissions assistant` | Read project files. Disable Mishmish shell actions, file edits and delegation |
| `/permissions developer` | Edit project files and run common builds, tests, Git staging and commits |
| `/permissions autonomous` | Also run standard installs like `npm ci`, `npm install`, `uv sync` and `pip install -r requirements.txt` |
| `/permissions legacy` | Return to the previous provider settings |
| `/doctor` | Check local access, Git and brain availability |

Profiles apply to terminal chat, `mish ask` and dashboard chat. You can also change them under Settings.
Telegram, Discord, heartbeats and isolated task workers keep their own settings. A strict safety
setting or read-only Codex configuration limits the named profiles to Assistant. Existing projects
stay on Legacy until you opt in. Settings stay in this project's ignored `config.local.json`.

In Developer and Autonomous, Mishmish asks before pushes, deletes, file operations outside the project
and unrecognized commands. Without an approver these requests are denied. **Only trust code you are
comfortable running locally.** Tests, build scripts, package installers and Git hooks run with your
account's access and can have side effects outside the project. Profiles are not OS isolation.

### Switching brains in local chat

Mishmish handles direct switches before calling a model. The terminal, dashboard chat and
`mish ask` understand these examples.

| Request | Result |
| --- | --- |
| `switch to bberry` | Prefer the configured account named bberry for this project |
| `use Claude Code` | Select the project's current Claude Code login |
| `change brain to Codex` | Select the project's current Codex login |
| `which brain is active?` | Check the current route, usage and health |
| `continue with bberry` | Pass the conversation to bberry and continue |
| `work on section 3 using bberry` | Send the task and recent context to bberry |
| `/brain use claude_code@bberry run the tests` | Choose the exact login when names overlap |
| `/brain best codex run the tests` | Pick the eligible Codex login with the most remaining quota in its tightest window |

Use `/brain list` to see configured names. For a guaranteed explicit selection use
`/brain use PROVIDER@ACCOUNT [TASK]`. A standalone switch takes effect for this project, with
ordinary failover on future turns. An attached task stays on the requested account. If that
account cannot run it, Mishmish reports the failure. Switch between turns or use `/stop` first.
The terminal's `/brain account` command separately manages login defaults and can affect other
projects unless you add `project`.

<details>
<summary>Legacy directory settings</summary>

Shell tools use the assistant folder by default. `mish config shell.cwd project` changes the shared
shell directory. For local Codex chat and ask only, use `mish safety --codex-root project`,
`workspace` or `shell` (follow the shell setting). Named profiles use the project root instead.

</details>

<details>
<summary><b>🧠 Brains: sign-in and API keys</b></summary>

`mishmish init` and `mishmish auth` offer four ways to give the mishmish a brain:

| Choice | What you need | How it works | Billing |
|---|---|---|---|
| **1. Claude: browser sign-in** | a [Claude Console](https://platform.claude.com) account with credits, plus the Anthropic CLI `ant` | runs `ant auth login`; the SDK reads and refreshes the OAuth profile (`~/.config/anthropic/`) | pay-as-you-go on your Console account |
| **2. Claude: API key** | an `sk-ant-...` key | stored in `credentials.json` or `ANTHROPIC_API_KEY` | pay-as-you-go |
| **3. ChatGPT: sign-in** | a ChatGPT plan, plus the Codex CLI (the mishmish offers to install it) | runs `codex login`; each message runs `codex exec`, OpenAI's own client and login | your ChatGPT plan's Codex usage |
| **4. OpenAI: API key** | an `sk-...` key, or any OpenAI-compatible server (Ollama, vLLM, OpenRouter…) | stored in `credentials.json` or `OPENAI_API_KEY` | pay-as-you-go (or free, locally) |

- **Codex auto-install:** the mishmish detects your OS (macOS / Linux / WSL / Windows) and tools, shows the exact
  command, and installs only if you say yes. It tries OpenAI's official installer first (no Node.js, no admin rights), then Homebrew or npm.
- **Your sign-in tokens stay with `ant` and `codex`**; the mishmish never stores them. To show which email each account is signed in as (`mishmish brain list`), it asks `claude auth status`, and reads only the email and plan from Codex's sign-in file. It never shows or keeps the token. Without a browser,
  sign-in uses a code you paste (`--no-browser` / `--device-auth`).
- **Claude subscription:** works through Anthropic's own Claude Code CLI, with your own sign-in (`mishmish auth`, option 5). mishmish runs it unmodified and never sees your login.
- **With ChatGPT, Codex is the brain:** it uses its own shell and file tools, reaches the mishmish's extras (`notify`,
  `setup_channel`, `channel_status`) through a built-in MCP server (`mishmish mcp`), and reads the mishmish's memory files
  on every message. It keeps Codex's own sandbox unless you remove it yourself (`mishmish safety --codex-full-access on`).
- **Claude** requests use adaptive thinking, an `effort` level, prompt caching, server-side compaction for long
  conversations and automatic fallback on refusals.
- Environment variables (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `TELEGRAM_BOT_TOKEN`, `DISCORD_BOT_TOKEN`,
  `DISCORD_WEBHOOK_URL`) override `credentials.json`.

</details>

<details>
<summary><b>📱 Telegram & Discord</b></summary>

Ask your mishmish ("connect Telegram") and it guides you, or run `mishmish setup telegram` / `mishmish setup discord`.
Both validate the token, store it, enable the channel, then pair when you send the one-time code the terminal prints.

- **Telegram** (about a minute, from your phone): message **@BotFather**, send `/newbot`, copy the token. It uses long
  polling, so you don't need a public URL or open port. It answers private chats; in groups, it answers @mentions,
  replies, and every message in `telegram.chat_ids`. Files you send are saved to `.mishmish/inbox/`.
- **Discord:** create an application at <https://discord.com/developers/applications>, copy the token from the
  **Bot** page and turn on **Message Content Intent**. Setup prints the invite URL. It answers DMs, @mentions and every
  message in `discord.channel_ids`. An optional webhook lets the mishmish post notifications.
- **Pairing:** while `allowed_user_ids` is empty, the bot answers nobody. When it starts it prints a one-time code in the terminal (and shows it on the dashboard); send that code to the bot in a private message and you become its owner. The code works once, expires after 10 minutes, and is replaced after 5 wrong guesses.
  Re-pair with `mishmish config telegram.allowed_user_ids []` and `mishmish config telegram.pairing true` (same for `discord`).
- **Bot picture:** upload [`src/mishmish/assets/logo.png`](src/mishmish/assets/logo.png) (`/setuserpic` in BotFather, or the
  Discord developer portal).
- In chat: `/help` and `/new` (fresh conversation). Turn off the live status message with
  `mishmish config telegram.status_messages false`.

</details>

<details>
<summary><b>⌨️ Commands</b></summary>

| Command | What it does |
|---|---|
| `mishmish init` | create a mishmish in `./.mishmish`, pick a brain, meet it |
| `mishmish chat` | talk in the terminal; connected channels run alongside (`--no-channels` to skip) |
| `mishmish serve` | run Telegram/Discord, the scheduled checks and unfinished missions without a terminal (servers), printing the model and what it's working on |
| `mishmish heartbeat [--on\|--off\|--every MIN\|--hours HH:MM-HH:MM\|--timezone NAME\|--now]` | scheduled check-ins |
| `mishmish brain [list\|mode\|use\|add\|remove\|block\|order\|model\|accounts\|login\|doctor\|drill\|queue\|checkins]` | the chain of brains (see [It never goes dead](#-it-never-goes-dead)) |
| `mishmish delegate codex\|claude_code "..."` | hand a coding job to another program |
| `mishmish watch [list\|status ID\|...]` | scheduled checks: approve, run, pause or switch one off |
| `mishmish mission [list\|status ID\|...]` | a goal with its tasks and limits: follow, approve, start, pause or resume it |
| `mishmish work [list\|status ID]` | tracked coding jobs: what's running, what stopped, and what to do next |
| `mishmish whatsnew [--all]` | what changed, in plain language. It's also shown once after an update, and you can just ask "what's new?" |
| `mishmish safety [free\|careful\|strict] [--channel C] [--timeout S] [--codex-full-access on\|off]` | ask before acting |
| `mishmish rules [--remove N\|--clear]` | "always allow" rules |
| `mishmish telegram` / `mishmish discord` | run a single channel |
| `mishmish ask "…"` | one-shot question (also reads stdin) |
| `mishmish setup telegram\|discord` | connect a channel by hand |
| `mishmish auth` | sign in again or switch brain |
| `mishmish git [--travel\|--local] [--yes]` | check and fix how git treats the mishmish |
| `mishmish privacy [copy\|use\|restore NAME]` | what is about you, whether git has it, and keeping it on this computer |
| `mishmish owner [link\|unlink CHANNEL ID]` | which chat accounts are you. Only yours, in a private chat, can use the shell and see your work |
| `mishmish status` | identity, brain, channels, sessions |
| `mishmish config [key] [value]` | show or change settings |
| `mishmish skills [show\|new\|install\|share\|remove]` | skills the mishmish knows |
| `mishmish knowledge [review\|show\|correct\|forget\|promote…]` | what it knows, where it came from, who can read it |
| `mishmish experience [search\|share\|export\|import\|forget]` | lessons, level and the hive |
| `mishmish dashboard [--channels] [--port N]` | the web dashboard |
| `mishmish garden [moved\|separate\|hide ID\|show ID]` | all your projects, and which one a moved or copied folder is |
| `mishmish share [send\|assign\|result\|open\|close]` | one lesson, skill or job for another project, shown before it goes |
| `mishmish launcher` | put a Mishmish icon on your Desktop to double-click |
| `mishmish reset [--rebirth]` | clear conversations (and restore `BOOTSTRAP.md`) |
| `mishmish help [topic]` | the built-in guide |

In the terminal chat: `/help [topic]`, `/new`, `/status`, `/heartbeat`, `/stop`, `/exit`.

**A place to write.** You write in a box at the bottom of the chat, and what your mishmish is doing appears above it, so
it never gets in the way of your text. Paste as many lines as you like: they stay together as one message, and nothing is
sent until you press Enter. To start a new line yourself, press Alt+Enter (on a Mac, set Option to
act as Meta in your terminal's settings first).

**Talk while it works.** You don't have to wait for a long run to finish: type (or send on Telegram/Discord) and your
message is handed to the run, which reads it before its next step and changes course if needed. `/stop` or Ctrl-C stops
it after the current step. With Codex as the brain a new message is sent as the very next turn instead, because Codex
runs its own loop.

</details>

<details>
<summary><b>⚙️ Configuration</b></summary>

```bash
mishmish config                                   # show everything
mishmish config model claude-sonnet-5-5
mishmish config anthropic.effort xhigh            # low | medium | high | xhigh | max
mishmish config openai.base_url http://localhost:11434/v1
mishmish config shell.cwd project                 # run commands from the project root
mishmish config shell.timeout 600
mishmish config max_steps 100                     # tool steps per message
mishmish config chat.show_commands true           # show the exact command next to each step (or /commands on in the chat)
mishmish config telegram.show_tool_calls true     # also post each exact command ("⚙ tool" lines) in chat
```

</details>

<details>
<summary><b>🧰 Tools & extending</b></summary>

Built in: `read_file`, `write_file`, `edit_file`, `delete_file`, `list_dir`, `bash`, `web_fetch`, `notify`,
`setup_channel`, `channel_status`. Relative paths resolve inside `.mishmish/`.

Add your own from Python:

```python
from mishmish import Mishmish, Tool

mishmish = Mishmish.load()
mishmish.agent.toolbox.add(Tool(
    name="deploy",
    description="Deploy the app to staging.",
    parameters={"type": "object", "properties": {}, "required": []},
    handler=lambda ws, args: run_my_deploy(),
))
mishmish.ask("ship it to staging")
```

</details>

## 🛠️ Development

```bash
git clone https://github.com/spyamine/mishmish.git && cd mishmish
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

The step-by-step guide (playground mishmish, test bots, VS Code, Git workflow) is in **[docs/DEVELOPING.md](docs/DEVELOPING.md)**.

Code map: `workspace.py` (files, config, prompt) · `agent.py` (loop, sessions) · `tools.py` · `providers/`
(Claude, OpenAI, Codex) · `channels/` (terminal, Telegram, Discord) · `garden.py` (the look) · `cli.py`.
The full tour is in **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

## 🌳 Roadmap

Ideas, not promises:

- [x] Heartbeats: the mishmish checks in on a schedule ("anything to water today?")
- [ ] More channels: Slack, WhatsApp, email
- [x] Voice notes → text on Telegram (and Discord, and `/voice` in the terminal)
- [x] An optional "ask before acting" mode (`free` / `careful` / `strict`)
- [ ] A container sandbox for shell commands
- [ ] A TypeScript runtime that reads the same `.mishmish/` folders

---

<p align="center">
  <img src="docs/logo-animated.svg" width="72" alt=""><br>
  <sub>Plant a mishmish. Watch it grow. 🌱</sub><br>
  <sub>MIT licensed. See <a href="LICENSE">LICENSE</a>.</sub>
</p>
