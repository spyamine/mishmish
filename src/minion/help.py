"""Built-in help: `minion help [topic]`, `/help` in the terminal, Telegram and Discord."""

from __future__ import annotations

TOPICS: dict[str, tuple[str, str]] = {
    "start": ("Getting started", """\
  pip install git+https://github.com/spyamine/Minion-monster-.git
  cd your-project
  minion init        create .minion/, choose whether it travels with the project (git),
                     sign in or enter an API key, wake the minion up

On first launch the minion runs its birth ritual (BOOTSTRAP.md): you choose its name,
personality and emoji together, then it offers to connect Telegram or Discord.
Afterwards just run `minion chat`.

Re-run the ritual any time:  minion reset --rebirth"""),

    "commands": ("Commands", """\
  minion init                  create a minion in ./.minion and onboard it
  minion chat                  talk in the terminal (connected channels run alongside)
      --no-channels            terminal only
  minion serve                 run Telegram/Discord (and the heartbeat) without a terminal
  minion heartbeat [--on|--off|--now]   scheduled check-ins (see: minion help heartbeat)
  minion safety [free|careful|strict]   ask before acting (see: minion help safety)
  minion rules                 "always allow" rules
  minion telegram | discord    run a single channel
  minion ask "..."             one-shot question (also reads stdin)
  minion setup telegram|discord   connect a channel by hand
  minion auth                  sign in again / switch brain (Claude or ChatGPT)
  minion git [--travel|--local]   travel with the project, or stay local (see: minion help git)
  minion status                identity, model, credentials, channels
  minion update [--check]      get the newest minion from GitHub (memories are kept)
  minion config [key] [value]  show or change settings
  minion reset [--rebirth]     clear conversations (and restore BOOTSTRAP.md)
  minion skills [show|new|install|share|remove]   skills it knows (see: minion help skills)
  minion experience [search|share|export|import|forget]   lessons and level (see: minion help experience)
  minion dashboard             open the web dashboard (see: minion help dashboard)
  minion help [topic]          this help

Global option:  --home PATH  (or MINION_HOME) to pick a workspace explicitly."""),

    "chat": ("Chat commands", """\
Terminal:
  /help [topic]   this help
  /new            fresh conversation (memory files are kept)
  /status         provider, model, channels and heartbeat
  /heartbeat      run one heartbeat check now
  /exit           quit (Ctrl-D works too)

Telegram and Discord:
  /help           short help
  /new            fresh conversation for this chat
Telegram groups: mention @your_bot or reply to it. Discord servers: @mention it.

Just talk normally for everything else, e.g. "connect Telegram",
"remember that I deploy on Fridays", "what's in the TODO file?"."""),

    "channels": ("Telegram & Discord", """\
Easiest: ask your minion "connect Telegram" (or Discord) in `minion chat`. It guides you,
asks for the token in a hidden prompt, starts the bot and pairs it with you.
Manual:  minion setup telegram   /   minion setup discord

Telegram: message @BotFather, send /newbot, copy the token. You don't need a public URL.
Discord:  discord.com/developers/applications > New Application > Bot > Reset Token,
          and turn ON "Message Content Intent". Setup prints the invite URL.

Pairing: the first person to message the bot privately becomes its only allowed user.
Re-pair:  minion config telegram.allowed_user_ids []  &&  minion config telegram.pairing true
Answer every message in a group/channel:
          minion config telegram.chat_ids [-1001234]   /   minion config discord.channel_ids [1234]"""),

    "auth": ("Signing in / brains", """\
  minion auth     pick one:
    1) Claude, browser sign-in   needs a Claude Console account + the `ant` CLI
                                 (brew install anthropics/tap/ant, or GitHub releases)
    2) Claude, API key           sk-ant-...
    3) ChatGPT sign-in           needs a ChatGPT plan + the Codex CLI
                                 (offered automatically: it asks before installing)
    4) OpenAI, API key           sk-..., or a local OpenAI-compatible server (Ollama...)

No browser on this machine? Sign-in prints a link/code to finish on another device.
Claude.ai Pro/Max subscriptions can't be used by third-party tools; use 1 or 2.
With ChatGPT sign-in the minion runs on Codex (`codex exec`), so ChatGPT usage limits apply.
Check what's active: minion status"""),

    "git": ("Git: travel with the project", """\
A minion can travel with your project: commit .minion/ with the code, and it comes along
when the repo is cloned on another computer or shared with a teammate.

  travels (committed)      IDENTITY · SOUL · USER · AGENTS · TOOLS · MEMORY · HEARTBEAT,
                           daily notes, config.json (brain, safety, rules, heartbeat)
  stays here (ignored)     credentials.json, sessions/, inbox/,
                           config.local.json (this computer: Codex path, Telegram/Discord pairing)

  minion git                 check that git agrees, and offer fixes (asks first, never commits)
  minion git --travel        the minion travels with the project (recommended)
  minion git --local         the whole minion stays on this computer
  minion init --travel|--local   choose up front

On a new computer after cloning: run `minion auth` (keys never travel), then `minion chat`.
The minion never writes secrets into its files, because they're committed."""),

    "safety": ("Ask before acting", """\
Choose how much your minion may do on its own:

  free      never asks (the default)
  careful   asks before risky actions: shell commands (except safe ones like ls, git status,
            pytest), changing project files, deleting files, connecting channels
  strict    asks before everything except reading

  minion safety careful                     set the mode
  minion safety strict --channel telegram   a stricter mode for one channel
  minion safety default --channel telegram  back to the main mode on that channel
  minion safety --timeout 300               deny requests nobody answers within 5 minutes
  minion rules                              list "always allow" rules (--remove N, --clear)

How you answer:
  terminal            y / n / a(lways) prompt, showing the exact command or file
  Telegram, Discord   ✅ Allow · ❌ Deny · ♾️ Always buttons (only you can tap them)
  heartbeat           nobody's watching: risky steps are skipped and mentioned in the alert

"Always" saves a rule, e.g. commands starting with "pytest" or files matching src/*.
Chained commands (;, &&, |, >) always ask again.
With ChatGPT sign-in (Codex): careful = Codex's workspace-write sandbox, strict = read-only."""),

    "heartbeat": ("Heartbeat: scheduled check-ins", """\
The minion wakes up on its own every few minutes, reads HEARTBEAT.md, does the checks
listed there, and only messages you when something needs your attention.

  minion heartbeat                    show status and where the checklist is
  minion heartbeat --on / --off       turn it on or off
  minion heartbeat --every 30         minutes between beats
  minion heartbeat --hours 08:00-22:00   only during these hours ("all" = all day)
  minion heartbeat --now              run one beat right now
  /heartbeat                          the same, from the terminal chat

Easiest: just tell your minion "keep an eye on the tests and tell me if they fail".
It writes the check into HEARTBEAT.md and turns the heartbeat on.

It beats while `minion chat` or `minion serve` is running. Alerts go to the terminal
and to Telegram / Discord. While HEARTBEAT.md has no checks, beats are skipped (no cost)."""),

    "memory": ("Memory & workspace", """\
Everything the minion is lives in .minion/ as plain files. You can read and edit them:
  IDENTITY.md   name, emoji, vibe        SOUL.md     personality, values
  USER.md       about you                 MEMORY.md   long-term memory
  TOOLS.md      notes on your machine     AGENTS.md   how it operates
  memory/YYYY-MM-DD.md  daily notes       inbox/      files sent on Telegram
  sessions/     conversation history      config.json / credentials.json

Say "remember ..." and it writes it down. Conversations are per channel; memory is shared."""),

    "config": ("Configuration", """\
  minion config                                show everything
  minion config model claude-sonnet-5-5        switch model
  minion auth                                  switch provider / API key
  minion config anthropic.effort xhigh         low | medium | high | xhigh | max
  minion config openai.base_url http://localhost:11434/v1   OpenAI-compatible servers
  minion config shell.cwd project              run commands from the project root
  minion config shell.timeout 600
  minion config max_steps 100                  tool steps per message
  minion config telegram.show_tool_calls true  show "⚙ tool" lines in chat

Env vars override stored keys: ANTHROPIC_API_KEY, OPENAI_API_KEY, TELEGRAM_BOT_TOKEN,
DISCORD_BOT_TOKEN, DISCORD_WEBHOOK_URL."""),

    "tools": ("What the minion can do", """\
  read_file, write_file, edit_file, delete_file, list_dir   files (relative to .minion/)
  bash             any shell command, with your user's permissions
  web_fetch        download a web page
  notify           message you on Telegram / Discord webhook
  setup_channel, channel_status   connect and inspect chat channels
  use_skill, create_skill          open or save a skill
  record_lesson, recall_lessons    learn from work, and remember it next time
  share_experience                 share lessons/skills with the hive (careful mode asks first)

Add your own tools from Python:  Minion.load().agent.toolbox.add(Tool(...))"""),

    "security": ("Security", """\
By default (safety mode "free") the minion asks nothing: it can run any command and touch any
file your user can, and anyone it accepts on Telegram/Discord can ask it to.
Want a check first? `minion safety careful` (see: minion help safety). You are responsible for:
  - where it runs (VM, container, dedicated user)
  - who can reach it (pairing / allowed_user_ids)
  - credentials.json (chmod 600, git-ignored; never commit it)
Paste bot tokens in the hidden terminal prompt, not in chat messages."""),

    "skills": ("Skills: procedures it can repeat", """\
A skill is a folder with a SKILL.md: a name, a one-line description, then the steps.
Your minion sees each skill's name and description, and opens the full steps when a task matches.

  .minion/skills/deploy-preview/SKILL.md    (plus any scripts the steps use)

Easiest: after it works something out, say "save that as a skill".
  minion skills                       list (own skills, then hive skills)
  minion skills show NAME             print one
  minion skills new NAME --description "what and when"
  minion skills install SOURCE        from a folder, another project, a git URL, or a hive skill name
  minion skills share NAME            put it in the hive for every minion on this computer
  minion skills remove NAME

Skills travel with the project like the rest of the minion, so teammates get them too."""),

    "experience": ("Experience: lessons, growth and the hive", """\
Memory is what's true; experience is what works. After a task teaches it something (a pitfall,
a trick, what finally fixed it), the minion records a short lesson in .minion/experience/.
Matching lessons are added to your next messages automatically, so it doesn't repeat mistakes.

  minion experience                   level, XP and recent lessons
  minion experience search WORDS      find lessons
  minion experience share [IDS]       share lessons with the hive (private ones never leave)
  minion experience export [FILE]     a .zip of lessons and skills another minion can import
  minion experience import SOURCE     learn from a .zip, another project's minion, or a hive folder
  minion experience forget ID
  minion config experience.auto_recall false   stop adding lessons automatically

The hive: a folder every minion on this computer learns from (default ~/.minion-hive).
Point it at a synced or git folder to let a team's minions learn from each other:
  minion config experience.hive ~/Dropbox/minion-hive      (or set MINION_HIVE)

Growth: lesson +10 XP, skill +25, lesson shared +5, lesson recalled +2, lesson imported +3.
Seed → Sprout → Seedling → Bud → Bloom → Bouquet → Garden.
Lessons that look like they contain secrets are refused."""),

    "dashboard": ("The web dashboard", """\
  minion dashboard                 open it in your browser (http://127.0.0.1:7766/?t=…)
  minion dashboard --channels      also run Telegram/Discord and the heartbeat
  minion dashboard --port 7777     another port   ·   --no-open: don't open a browser

What's there: growth and level, brain, safety mode, heartbeat and channels; the memory files
(editable); skills; lessons and the hive; past conversations; and a chat box. When the minion
asks before acting, Allow / Deny / Always buttons appear right in the chat.

It only listens on this computer, and the link carries a secret token: anyone with the link
can talk to your minion, so don't share it. --host 0.0.0.0 opens it to your network."""),

    "troubleshooting": ("Troubleshooting", """\
  "No minion found here"         run `minion init`, or cd into the project, or use --home
  "No Anthropic/OpenAI API key"  run `minion auth` or export the env var
  "Not signed in to Claude"      run `minion auth` (option 1); sign-ins expire eventually
  Codex errors / not signed in   run `codex login`, or `minion auth` (option 3)
  Telegram bot silent            `minion status`: enabled? paired with someone else? Is another
                                 instance running? (only one process can poll a bot)
  Discord bot silent             enable "Message Content Intent"; invite the bot; @mention it
  Minion acts confused           /new for a fresh conversation; check MEMORY.md
  Start over completely          minion reset --rebirth"""),
}

ALIASES = {
    "getting-started": "start", "init": "start", "onboarding": "start",
    "cli": "commands", "login": "auth", "oauth": "auth", "signin": "auth", "chatgpt": "auth",
    "claude": "auth", "codex": "auth", "api": "auth", "key": "auth", "telegram": "channels", "discord": "channels", "channel": "channels",
    "files": "memory", "workspace": "memory", "settings": "config",
    "approval": "safety", "approve": "safety", "ask": "safety", "permissions": "safety", "rules": "safety",
    "modes": "safety", "careful": "safety", "strict": "safety", "secure": "security", "schedule": "heartbeat", "travel": "git", "gitignore": "git", "clone": "git", "cron": "heartbeat", "reminders": "heartbeat", "faq": "troubleshooting", "problems": "troubleshooting",
    "skill": "skills", "lessons": "experience", "lesson": "experience", "hive": "experience", "xp": "experience",
    "level": "experience", "growth": "experience", "web": "dashboard", "ui": "dashboard",
}

CHAT_HELP = """I'm {name} {emoji}, your minion. Just talk to me normally: ask questions, give me tasks,
or tell me things to remember.

/new   start a fresh conversation in this chat
/help  this message

From the terminal, `minion help` has the full guide."""


def overview() -> str:
    lines = ["👾 minion: a tiny agent that lives in your project", "", "Help topics (minion help <topic>):"]
    for key, (title, _) in TOPICS.items():
        lines.append(f"  {key:<16}{title}")
    lines += ["", "Quick start:  minion init   then   minion chat"]
    return "\n".join(lines)


def topic(name: str | None) -> str:
    if not name:
        return overview()
    key = ALIASES.get(name.lower(), name.lower())
    if key not in TOPICS:
        return f"Unknown help topic {name!r}.\n\n{overview()}"
    title, body = TOPICS[key]
    return f"{title}\n{'─' * len(title)}\n{body}"


def chat_help(name: str, emoji: str) -> str:
    return CHAT_HELP.format(name=name, emoji=emoji)
