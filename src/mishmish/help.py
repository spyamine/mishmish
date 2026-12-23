"""Built-in help: `mishmish help [topic]`, `/help` in the terminal, Telegram and Discord."""

from __future__ import annotations

TOPICS: dict[str, tuple[str, str]] = {
    "start": ("Getting started", """\
  pip install git+https://github.com/spyamine/mishmish.git
  cd your-project
  mishmish init        create .mishmish/, choose whether it travels with the project (git),
                     sign in or enter an API key, wake the mishmish up

On first launch the mishmish runs its birth ritual (BOOTSTRAP.md): you choose its name,
personality and emoji together, then it offers to connect Telegram or Discord.
Afterwards just run `mishmish chat`.

Re-run the ritual any time:  mishmish reset --rebirth"""),

    "commands": ("Commands", """\
  mishmish init                  create a mishmish in ./.mishmish and onboard it
  mishmish chat                  talk in the terminal (connected channels run alongside)
      --no-channels            terminal only
  mishmish serve                 run Telegram/Discord (and the heartbeat) without a terminal, showing what it's doing
  mishmish brain [list|mode|use|add|remove|block|order|model|login|doctor|drill|queue]   brains (see: mishmish help brains)
  mishmish delegate codex|claude_code "..."   hand a coding job to another program (see: mishmish help brains)
  mishmish watch [list|status ID|...]     scheduled checks (see: mishmish help watches)
  mishmish mission [list|status ID|...]   a goal with its tasks and limits (see: mishmish help missions)
  mishmish work [list|status ID]   tracked coding jobs, and what to do next with each
  mishmish heartbeat [--on|--off|--now]   scheduled check-ins (see: mishmish help heartbeat)
  mishmish permissions [assistant|developer|autonomous]   local project access, and who may do what
  mishmish privacy [copy|use|restore NAME]   what is about you, and whether git has it (see: mishmish help git)
  mishmish owner [link|unlink CHANNEL ID]   which chat accounts are you (see: mishmish help owner)
  mishmish doctor                         check project access and brains
  mishmish safety [free|careful|strict]   ask before acting (see: mishmish help safety)
  mishmish rules                 "always allow" rules
  mishmish telegram | discord    run a single channel
  mishmish ask "..."             one-shot question (also reads stdin)
  mishmish setup telegram|discord   connect a channel by hand
  mishmish auth                  sign in again / switch brain (Claude or ChatGPT)
  mishmish git [--travel|--local]   travel with the project, or stay local (see: mishmish help git)
  mishmish status                identity, model, credentials, channels
  mishmish update [--check]      get the newest mishmish from GitHub (memories are kept)
  mishmish whatsnew [--all]      what changed, in plain language (or just ask it: "what's new?")
  mishmish config [key] [value]  show or change settings
  mishmish reset [--rebirth]     clear conversations (and restore BOOTSTRAP.md)
  mishmish skills [show|new|install|share|remove]   skills it knows (see: mishmish help skills)
  mishmish experience [search|evidence|worked|failed|share|export|import|forget|review|learn|about|unlearn]   lessons and level (see: mishmish help experience)
  mishmish dashboard             open the web dashboard (see: mishmish help dashboard)
  mishmish garden [moved|separate|hide ID|show ID]   all your projects (see: mishmish help garden)
  mishmish share [send|assign|result|open|close]   between projects (see: mishmish help share)
  mishmish alias [add|remove] NAME   other names to type, for every project or one (see: mishmish help aliases)
  mishmish voice [setup|transcribe FILE|listen|model|language|engine|on|off|remove]   voice messages (see: mishmish help voice)
  mishmish help [topic]          this help

Global option:  --home PATH  (or MISHMISH_HOME) to pick a workspace explicitly."""),

    "garden": ("All your projects", """\
  mishmish garden                    every project on this computer: what needs you, what is at work, what is quiet
  mishmish garden hide ID            leave one out of the list (show ID, or opening it, brings it back)
  mishmish garden moved              the folder you are in was moved: it is the same project
  mishmish garden separate           the folder you are in is a copy: it is a project of its own

The list shows names, places and numbers, never what a task or question says: open the project for that.
What waits for your answer comes first. You answer in the project that asks, and one answer is used once.
Looking starts nothing, and only you see it: no chat account and no brain does.

After you move, copy or restore a project's folder, mishmish asks which project it is before anything runs there.
Either way, what you had approved is asked again. It is the first page of the dashboard too, and you can open
another project there while one is still working."""),

    "share": ("Between projects", """\
  mishmish share                                your other projects, what can go, and what went and came
  mishmish share send ID --to PROJECT           show a lesson or skill as it would arrive. Add --code to send exactly that
  mishmish share send ID --to hive              the same, for every project of this computer
  mishmish share assign "WHAT TO DO" --to PROJECT   a job for another project (--read-only, --check COMMAND, --program)
  mishmish share result RECEIPT                 the summary of that job, once it is done
  mishmish share close --to PROJECT             nothing goes there any more (open undoes it)

Only what you let others read can go. Keys, email addresses and folders of this computer are taken out, and you can send
other words with --title and --text. It waits for your review in the other project, and never replaces anything there by
itself: with the same name you choose --conflict both or --conflict replace.

A job becomes a mission there, with that project's permissions, and nothing runs until you approve it there. What went
before you closed a way stays there, as that project's own."""),

    "aliases": ("Other names to type", """\
mishmish answers to other names too. `mish` and `minion` are built in. Make your own:

  mishmish alias add mm              another name for mishmish: `mm chat` works like `mishmish chat`,
                                     and finds the project from the folder you're in
  mishmish alias add naima --project
                                     a name for THIS project: `naima chat`, `naima dashboard`, `naima status`
                                     open it from any folder, no cd needed
  mishmish alias add naima --project D:\\code\\naima    the same, for the project in that folder
  mishmish alias                     list them (⚠ marks one whose project moved or was deleted)
  mishmish alias remove NAME         (--all removes every one: do that before uninstalling mishmish)

In the chat:  /alias  ·  /alias add mm  ·  /alias add naima project  ·  /alias remove NAME

Adding a name again changes what it opens. Help and hints use the name you typed.
A name works in every terminal (PowerShell, cmd, bash, zsh), in scripts and in scheduled tasks;
a terminal that was already open may need restarting first.
`mishmish init` offers a name for the new project, and the dashboard's Settings page has an Aliases card.

Safe by design: a name that would hide a program already on this computer (git, ls, claude…) is refused,
and only you can make one: a project can never give itself a command."""),

    "chat": ("Chat commands", """\
Terminal:
  /help [topic]   this help
  /new            fresh conversation (memory files are kept; the old one goes to /history)
  /learn history  review old chats and project docs; choose preferences, lessons and skills to save
  /legume [N]     the local model legume mode uses, and the ones this computer can carry
  /history        saved chats, newest first
  /resume N       pick saved chat number N up again
  /status         provider, model, channels and heartbeat
  /heartbeat      run one heartbeat check now
  /permissions [assistant|developer|autonomous|legacy]   inspect or change local project access
  /doctor         check project permissions and brains
  /brain use NAME [TASK]        switch local chat to an account, optionally starting work
  /brain best claude_code [TASK]   pick by remaining quota and optionally start work
  /brain          which brain is in use, and how switching works (see: /help brains)
  /delegate NAME TASK   start a tracked coding job with codex or claude_code
  /delegate review NAME TASK   have it read this folder and report, changing nothing (no Git needed)
  /delegate list | status ID | resume ID [NAME]   find, inspect or resume a tracked job
  /delegate NAME TASK --done-when COMMAND   only done if the command passes
  /delegate check ID ATTEMPT | accept ID ATTEMPT   check again, or accept the result
  /watch          scheduled checks: list, approve, pause, run or switch one off (see: /help watches)
  /mission        goals with several tasks and limits: follow, approve, pause or resume one (see: /help missions)
  /statusline     the line under the box (brain, context, usage…): describe what you want to see
  /commands [on|off]    also show the exact command next to each step while it works
  /knowledge      what it knows, where that came from and who can read it (see: /help knowledge)
  /learning [verbose|quiet|off]   hear about what it learns about you and the work (or learn silently, or not at all)
  /whatsnew [all] what changed in mishmish
  /alias [add|remove] NAME [project]   other names to type instead of mishmish (see: /help aliases)
  /voice          speak instead of typing: it listens until Enter, shows what it heard, then answers (see: /help voice)
  /exit           quit (Ctrl-D works too)
While it is working you can keep typing: your message is added to the run and it reads it at its next
step (no need to wait). /stop (or Ctrl-C) stops it after the current step.
You write in the box at the bottom, and what it's doing appears above. Paste as many lines as you like: they stay
together as one message. Enter sends it, and Alt+Enter starts a new line.
Type / to see commands, then keep typing to narrow the list. Use the arrow keys to choose one
and Enter to send it, or Esc to close the list.

Telegram and Discord:
  /help           short help
  /new            fresh conversation for this chat
  /brain          which brain is in use, and how switching works
  /brain usage    account quotas and when they were checked
  /brain refresh  refresh subscription quotas now
  /delegate NAME TASK   start a tracked coding job in a paired DM
  /delegate list | status ID | resume ID [NAME]   follow the same tracked job from a DM
  /mission list | status ID | pause ID | resume ID   follow your missions from a DM
  /stop           stop what it's doing, including a helper
  /whatsnew [all] what changed in mishmish
  /voice [status|model|language|engine|on|off|remove]   voice message settings, and freeing its disk space
Send a voice message and it shows you what it heard, then answers it.
Send another message while it works and it reads it at its next step.
Telegram groups: mention @your_bot or reply to it. Discord servers: @mention it.

Just talk normally for everything else, e.g. "connect Telegram",
"remember that I deploy on Fridays", "what's in the TODO file?"."""),

    "channels": ("Telegram & Discord", """\
Easiest: ask your mishmish "connect Telegram" (or Discord) in `mishmish chat`. It guides you,
asks for the token in a hidden prompt, starts the bot and pairs it with you.
Manual:  mishmish setup telegram   /   mishmish setup discord

Telegram: message @BotFather, send /newbot, copy the token. You don't need a public URL.
Discord:  discord.com/developers/applications > New Application > Bot > Reset Token,
          and turn ON "Message Content Intent". Setup prints the invite URL.

Pairing: when the bot starts it prints a one-time code in the terminal (and on the dashboard). Send that code to the
bot in a private message and you become its only allowed user. The code works once and expires after 10 minutes;
nobody else gets in, and wrong guesses make it print a new one.
Re-pair:  mishmish config telegram.allowed_user_ids []  &&  mishmish config telegram.pairing true
Answer every message in a group/channel:
          mishmish config telegram.chat_ids [-1001234]   /   mishmish config discord.channel_ids [1234]"""),

    "auth": ("Signing in / brains", """\
  mishmish auth     pick one:
    1) Claude, browser sign-in   needs a Claude Console account + the `ant` CLI
                                 (brew install anthropics/tap/ant, or GitHub releases)
    2) Claude, API key           sk-ant-...
    3) ChatGPT sign-in           needs a ChatGPT plan + the Codex CLI
                                 (offered automatically: it asks before installing)
    4) OpenAI, API key           sk-..., or a local OpenAI-compatible server (Ollama...)
    5) Claude subscription       needs Claude Code, signed in with your own account

No browser on this machine? Sign-in prints a link/code to finish on another device.
A Claude subscription works through Claude Code: option 5, which uses your own sign-in.
With ChatGPT sign-in the mishmish runs on Codex (`codex exec`), so ChatGPT usage limits apply.
Check what's active: mishmish status"""),

    "git": ("Git: travel with the project", """\
A mishmish can travel with your project: commit .mishmish/ with the code, and it comes along
when the repo is cloned on another computer or shared with a teammate.

  travels (committed)      IDENTITY · SOUL · AGENTS · TOOLS · MEMORY · HEARTBEAT,
                           config.json (brain, safety, rules, heartbeat), lessons about the project
  stays here (ignored)     USER.md, PREFERENCES.md, daily notes, private lessons,
                           credentials.json, sessions/, inbox/, tracked work,
                           config.local.json (this computer: Codex path, Telegram/Discord pairing)

  mishmish git                 check that git agrees, and offer fixes (asks first, never commits)
  mishmish git --travel        the mishmish travels with the project (recommended)
  mishmish git --local         the whole mishmish stays on this computer
  mishmish init --travel|--local   choose up front

An older mishmish may have notes about you in git. Those old files are only read: what it writes about you from now on
goes to .mishmish/private/added/, which git ignores, and both are read together. The old text isn't moved unless you say so:

  mishmish privacy                  what is about you, and whether git has it (changes nothing)
  mishmish privacy copy USER.md     copy it to .mishmish/private/, with a backup. The old one stays in use
  mishmish privacy use USER.md      you looked at the copy: use it from now on
  mishmish privacy restore USER.md  go back (--set-aside keeps newer text as a backup)

The old file is never changed, and git keeps what it already has until you untrack it yourself (the command is shown).

On a new computer after cloning: run `mishmish auth` (keys never travel), then `mishmish chat`.
The mishmish never writes secrets into its files, because they're committed."""),

    "brains": ("Brains: never going dead", """\
A mishmish can have several brains, so running out of usage costs it a brain, never its life.

  mishmish brain                     the chain, usage and health
  mishmish brain mode auto|ask|off   how switching behaves (ask is the default)
      auto   warns, switches at 95% or when a brain fails, and tells you
      ask    warns and proposes first. With no answer, only local help: nothing goes to another vendor
      off    warns only. When the brain is out, you get a plain status reply
  mishmish brain preset NAME         what matters when brains are chosen (off: as before)
      auto      the usual order
      best      the strong model of each brain
      economy   everyday models, and what costs nothing more first
      private   only a model on this computer: no other brain gets your chats, tasks, lessons or voice messages.
                What you said meanwhile isn't handed on when you turn it off. Telegram, Discord, web pages it opens and
                commands you allow still use the network
  mishmish brain why                 why each brain is where it is, and why another isn't used
  mishmish brain results [on|off]    how each brain did on tracked work here. On: with auto and best, one that clearly
                                     did better comes first (it needs 8 judged tasks of the same kind for each)
  mishmish brain use NAME            prefer a brain (failover still works)
  mishmish brain order A B C         change the order
  mishmish brain chain A B C         use only these brains, accounts included, and switch by itself (off = automatic)
                                     e.g. mishmish brain chain g-account bberry codex   (/brain chain in a chat)
  mishmish brain level everyday|strong|off   the same model level on every brain: Sonnet with sol, Opus with astra
  mishmish brain add legume          set up a small local model as the last resort (asks before any download)
  mishmish brain legume [N|MODEL|off]   this computer and the legume models it can carry; choose one (/legume in a chat)
  mishmish brain resume ask|auto|off what happens to queued work when a real brain is back (ask is the default)
  mishmish brain add worker          a bigger local model, if this computer can run it
  mishmish brain add anthropic --cap 20   an API-key brain with a monthly spending cap
  mishmish brain remove NAME         take one out of the chain
  mishmish brain block NAME          never use it in this project (unblock to undo)
  mishmish brain add codex --account work   sign in another account (each keeps its own login folder)
  mishmish brain login claude_code --account work --email you@example.com   sign in again; --email fills in the Claude Code page
  mishmish brain rename claude_code personal home   rename an account (on macOS, Claude Code signs in again)
  mishmish brain remove codex --account work   sign an account out and delete it
  mishmish brain use codex --account work [--project]   choose an account, here or on this whole computer
  /brain account claude_code personal   the same switch, from a chat (add "project" for this project only)
  mishmish brain everywhere          use this project's brain settings in every project on this computer (/brain everywhere)
  mishmish brain list                every brain, and the email each account is signed in as (/brain list in a chat)
  mishmish brain accounts            your accounts and what's known of their usage
  mishmish brain model NAME --everyday M --strong M [--chat strong]   models per brain and per kind of work
  mishmish brain checkins on|off     run check-ins on legume mode (a check it can't do is reported as skipped)
  mishmish brain doctor [--prove]    check every brain, for free (--prove tests Claude Code against a malicious project)
  mishmish brain drill               test each backup with one tiny real message
  mishmish brain queue [--clear]     requests legume mode saved for a real brain (/brain queue run finishes them now)
  mishmish brain queue adopt ID      take on one that waits for your yes (/brain queue adopt ID in a chat)

You can also just ask, in any chat: "use bberry first", "strong level", "switch by yourself". mishmish changes its own
settings at once and says how to undo it, but never which program runs, where data goes, who can talk to it, or safety.
mishmish config chat.change_settings false takes that away.

Legume mode is the limited mode: a small model on this computer answers while your brains are out. It can reply, read
project files, notify you, look up lessons and mishmish's own help, say which brains are out and when they're back, and
save requests for later. It can't run commands, change project files or browse.
If it can't run either, you still get a plain reply saying what's out and what to do.

Setting it up offers to install Ollama (Homebrew on a Mac, the official script on Linux, winget on Windows), looks at
this computer's memory, graphics and free disk, and proposes the biggest model it carries comfortably. Existing users
are offered a better model once when one fits. Work a brain ran out on is saved, and when a brain has its allowance
back mishmish asks you before finishing it (ask), finishes it by itself with risky steps still needing you (auto), or
leaves it for /brain queue run (off). A saved request never gets more rights than it was asked with: if its account was
linked since, or settings got looser, it waits in the queue until you adopt it.

mishmish never hops between accounts by itself. When one runs out, it continues on the next brain and offers you the
others with a button each. Your choice stays until you change it.

Handing a job to another program: `/delegate claude_code fix the flaky tests` (or `mishmish delegate ...`). Use
`/delegate status ID` to see the worktree and the worker's report, or `/delegate resume ID [NAME]` to continue an
interrupted task. `/delegate review claude_code look for bugs` only reads your folder and reports, and needs no Git.
A worker saying it finished isn't proof: add `--done-when pytest -q` and the task is only completed if that passes in
its copy. If the files change afterwards, the result is out of date until `/delegate check ID ATTEMPT` runs it again.
`/delegate accept ID ATTEMPT` records that you accept it. Nothing is merged for you.
`mishmish work` lists the same tasks in a terminal, and so does the dashboard's Work page, where you can
start (choose Tracked or Read only in the chat), stop and resume them. A brain can also propose a one-off delegation. If you approve it, the main brain reports back and
the helper's lessons stay private until you check them with `mishmish experience review`.

Warnings come at 80%, and early if your pace would run out before the reset. Usage comes from what each brain has
already reported, so checking it never spends any."""),

    "missions": ("Missions", """\
A mission is a goal with several tasks and limits. You approve the plan once, and it works until it is done, reaches a
limit, or needs you. Nothing runs before you approve it, and nothing is merged or published for you.

To start one, tell your mishmish the goal in a private chat and ask it to draft a mission, or write the plan on the
dashboard's Work page (New mission). A brain can only draft: it can't approve, start, extend or add checks.

  /mission list                       your missions
  /mission status ID                  what is done and verified, what it needs from you, what is left of its limits
  /mission plan ID                    the plan
  /mission approve ID CODE            approve exactly the plan you read (status shows the code)
  /mission start ID | resume ID       begin, or go on
  /mission pause ID | stop ID         pause after the current task, or end it now. You can resume either one
  /mission decide ID TASK yes|no      answer a task that asks you, like publishing
  /mission extend ID attempts=N minutes=N usage=N deadline=TIME   allow it more
  /mission new FILE | edit ID VERSION FILE   on this computer: read the plan from a JSON file

`mishmish serve` goes on with a mission you started when the window that ran it closed, or when a subscription limit that
stopped it is back. It never starts one, and never repeats an attempt that was cut off: that one waits for you to look.

The same words work after `mishmish mission`. Each task is an ordinary tracked job, so `/delegate status ID` shows it in full.
"Verified" means its checks passed and still hold, or that you accepted it. "Blocked" means something went wrong before it.
"Skipped" means you said no to something it needed; you can still change that to a yes.
Without Git, a mission can read, report and ask you. Changing files needs a Git project with a first commit.
It works while mishmish is open: after closing it, resume the mission. Missions are yours alone, so groups can't see them."""),

    "safety": ("Ask before acting", """\
Choose how much your mishmish may do on its own:

  careful   the default. Asks before risky actions: shell commands (except safe ones like ls, git status,
            pytest), changing project files, deleting files, connecting channels
  strict    asks before everything except reading
  free      never asks (Telegram, Discord and heartbeats stay careful until you choose a mode for them)

  mishmish safety careful                     set the mode
  mishmish safety strict --channel telegram   a stricter mode for one channel
  mishmish safety default --channel telegram  back to the main mode on that channel
  mishmish safety --timeout 300               deny requests nobody answers within 5 minutes
  mishmish safety --reach home                how far a chat may read: project (default) | home (common secret places excluded) | everything
  mishmish safety --codex-root project        Work on project files in local Codex chat and ask (restart chat)
  mishmish safety --codex-full-access on      ChatGPT/Codex without its sandbox, in free mode only (off by default)
  mishmish rules                              list "always allow" rules (--remove N, --clear)

How you answer:
  terminal            y / n / a(lways) prompt, showing the exact command or file
  Telegram, Discord   ✅ Allow · ❌ Deny · ♾️ Always buttons (only you can tap them)
  heartbeat           nobody's watching: risky steps are skipped and mentioned in the alert

"Always" saves a rule, e.g. commands starting with "pytest" or files matching src/*.
Chained commands (;, &&, |, >) always ask again.
With ChatGPT sign-in (Codex): careful = Codex's workspace-write sandbox, strict = read-only."""),

    "owner": ("Which chat accounts are you", """\
You, at this computer, are the owner. A Telegram or Discord account becomes yours when you pair it with the code this
computer shows, or when you say so here. Being allowed to chat is not enough.

  mishmish owner                          review the accounts that can chat
  mishmish owner link telegram 12345      this account is me
  mishmish owner unlink telegram 12345    it isn't (counts at once, even for a running turn)

Your own account, in its private chat, works like before: shell commands (asking first), your tracked work, your notes.
Everywhere else, so in groups and for anybody else you allow, the mishmish can chat and work on project files, and can't:
  use the shell · open files outside the project, or keys in it · open pages on your own network · see tracked work, reports, conversations, USER.md, daily notes
  or private lessons · change settings, its own files, lessons or skills · use custom tools · save an "always allow" rule
If who can read a chat changes, it starts over, and the old one stays in your History.
Brains answer there only if their own tools can be switched off: Claude Code, Codex 0.177.4 or newer, and API or local brains."""),

    "heartbeat": ("Heartbeat: scheduled check-ins", """\
The mishmish wakes up on its own every few minutes, reads HEARTBEAT.md, does the checks
listed there, and only messages you when something needs your attention.

  mishmish heartbeat                    show status and where the checklist is
  mishmish heartbeat --on / --off       turn it on or off
  mishmish heartbeat --every 30         minutes between beats
  mishmish heartbeat --hours 08:00-22:00   only during these hours ("all" = all day)
  mishmish heartbeat --timezone Europe/Paris   whose clock those hours follow ("computer" = this one's)
  mishmish heartbeat --now              run one beat right now
  /heartbeat                          the same, from the terminal chat

Easiest: just tell your mishmish "keep an eye on the tests and tell me if they fail".
It writes the check into HEARTBEAT.md and turns the heartbeat on.

It beats while `mishmish chat` or `mishmish serve` is running. Alerts go to the terminal
and to Telegram / Discord. While HEARTBEAT.md has no checks, beats are skipped (no cost).

If it couldn't check (no answer, no brain, a tool it can't use, out of time), it says so once
and never counts it as "all quiet". `mishmish heartbeat` shows the last success and why."""),

    "watches": ("Scheduled checks", """\
A check looks at one thing on a schedule, and tells you once when it goes wrong and once when it is fine again.

  file     a file of the project must have changed in the last so many hours (a backup, an export)
  tests    a saved test report (JUnit XML, like pytest --junitxml=FILE writes) must show no failures
  ask      a question for your brain, with a limit on how often and how long

The first two only read one file and use no brain. Say "tell me if the nightly backup is late" and your mishmish drafts
one, or use New check on the Work page. Nothing is checked before you approve it, and a brain can't approve, pause or
switch one off.

  /watch list                   every check, and the check-ins of HEARTBEAT.md
  /watch status ID              what it looks at, its last success, what it found, whether you were told
  /watch approve ID             make it on schedule
  /watch run ID                 make it now
  /watch pause ID | resume ID | off ID
  /watch new FILE               on this computer: read one from a JSON file

Checks are made while `mishmish chat` or `mishmish serve` is open, or the dashboard after "Make them here" on its Work page
(or started with --channels), by one of them at a time. While the computer sleeps or all are closed, nothing is checked. When it is back, the latest missed check is made once, unless
it is more than 12 hours late, and the ones missed are listed.

The same words work after `mishmish watch`. "unknown" means it couldn't find out. That never counts as fine.
To change a check, make a new one and switch the old one off: an ID always stands for what you approved."""),

    "memory": ("Memory & workspace", """\
Everything the mishmish is lives in .mishmish/ as plain files. You can read and edit them:
  IDENTITY.md   name, emoji, vibe        SOUL.md     personality, values
  USER.md       about you                 MEMORY.md   long-term memory
  TOOLS.md      notes on your machine     AGENTS.md   how it operates
  memory/YYYY-MM-DD.md  daily notes       inbox/      files sent on Telegram
  sessions/     conversation history      config.json / credentials.json

Say "remember ..." and it writes it down. Conversations are per channel; what others may read is up to you
(see: help knowledge)."""),

    "knowledge": ("What it knows, and who can read it", """\
Everything it knows is in four groups: identity, personal (you), project and expertise (lessons and skills).
Each thing has two separate marks: whether you checked it, and who can read it.

  mishmish knowledge                    everything (add a group or words to narrow it; same in chat: /knowledge)
  mishmish knowledge review             what waits for you to look at
  mishmish knowledge show ID            one thing in full: its file, who wrote it, who can read it
  mishmish knowledge correct ID TEXT    fix it
  mishmish knowledge forget ID          remove it; what was said before won't teach it again
  mishmish knowledge trust ID           you checked it, and only you can read it
  mishmish knowledge promote ID         let others read it: shows all of it first, then asks for a code
  mishmish knowledge take-back ID       make it yours alone again
  mishmish knowledge undo               undo your last correction, trust or forgetting
  mishmish knowledge context            what goes in a prompt, and what was left out
  mishmish knowledge discover           look around the project and propose PROJECT.md and DECISIONS.md

Groups and other people only get project facts, lessons and skills you said they may read, in the exact words you saw.
If the words change later, you are asked again. What it writes by itself in MEMORY.md, TOOLS.md, PROJECT.md,
DECISIONS.md or a skill is a proposal until you look at it.

Only you can do this, in a private chat, the terminal or the dashboard. It can't do it for itself.
Forgetting doesn't reach old chats, backups, git history or copies in the hive; it says which ones may remain.
A file name works instead of an id, for everything in that file: mishmish knowledge promote MEMORY.md
How much goes in a prompt: mishmish config context.max_chars 60000"""),

    "config": ("Configuration", """\
  mishmish config                                show everything
  mishmish config model claude-sonnet-5-5        switch model
  mishmish auth                                  switch provider / API key
  mishmish config anthropic.effort xhigh         low | medium | high | xhigh | max
  mishmish config openai.base_url http://localhost:11434/v1   OpenAI-compatible servers
  mishmish config shell.cwd project              run commands from the project root
  mishmish config shell.timeout 600
  mishmish config max_steps 100                  tool steps per message
  mishmish config chat.show_commands true        show the exact command next to each step (or /commands on in the chat)
  mishmish config telegram.show_tool_calls true  also post each exact command in chat

Env vars override stored keys: ANTHROPIC_API_KEY, OPENAI_API_KEY, TELEGRAM_BOT_TOKEN,
DISCORD_BOT_TOKEN, DISCORD_WEBHOOK_URL."""),

    "tools": ("What the mishmish can do", """\
  read_file, write_file, edit_file, delete_file, list_dir   files (relative to .mishmish/)
  bash             any shell command, with your user's permissions
  web_fetch        download a web page
  notify           message you on Telegram / Discord webhook
  setup_channel, channel_status   connect and inspect chat channels
  use_skill, create_skill          open or save a skill
  record_lesson, recall_lessons    learn from work, and remember it next time
  lesson_applied                   say which lesson it followed (a check or you decide if it worked)
  share_experience                 share lessons/skills with the hive (careful mode asks first)

Add your own tools from Python:  Mishmish.load().agent.toolbox.add(Tool(...))"""),

    "security": ("Security", """\
By default (safety mode "careful") the mishmish asks before risky actions, but what you approve runs with your
user's permissions: it can run any command and touch any file you can, and anyone it accepts on Telegram/Discord
can ask it to. In "free" mode it asks nothing. Change it with `mishmish safety` (see: mishmish help safety). You are responsible for:
  - where it runs (VM, container, dedicated user)
  - who can reach it (pairing / allowed_user_ids)
  - credentials.json (chmod 600, git-ignored; never commit it)
Paste bot tokens in the hidden terminal prompt, not in chat messages."""),

    "skills": ("Skills: procedures it can repeat", """\
A skill is a folder with a SKILL.md: a name, a one-line description, then the steps.
Your mishmish sees each skill's name and description, and opens the full steps when a task matches.

  .mishmish/skills/deploy-preview/SKILL.md    (plus any scripts the steps use)

Easiest: after it works something out, say "save that as a skill".
  mishmish skills                       list (own skills, then hive skills)
  mishmish skills show NAME             print one
  mishmish skills new NAME --description "what and when"
  mishmish skills install SOURCE        from a folder, another project, a git URL, or a hive skill name
  mishmish skills share NAME            put it in the hive for every mishmish on this computer
  mishmish skills remove NAME
  mishmish skills grow                  lessons that proved themselves in 3 separate jobs, each as a draft you can read
  mishmish skills grow LESSON CODE      save that draft (or: skills decline LESSON)
  mishmish skills off NAME              stop using a skill, without removing it (skills on NAME)
  mishmish skills versions NAME         every version you approved
  mishmish skills restore NAME VERSION  go back to one

Skills travel with the project like the rest of the mishmish, so teammates get them too."""),

    "experience": ("Experience: lessons, growth and the hive", """\
Memory is what's true; experience is what works. After a task teaches it something (a pitfall,
a trick, what finally fixed it), the mishmish records a short lesson in .mishmish/experience/.
Matching lessons are added to your next messages automatically, so it doesn't repeat mistakes.

It also thinks back over your chat every few messages (sooner when you say something about yourself) and writes down
what it learned about you (PREFERENCES.md) and about the work. By default it tells you when it learns something and
when it uses it. /learning quiet keeps that to itself, and /learning off stops it learning from chats.

It reads the project it lives in, too: CLAUDE.md, AGENTS.md and other rules written for coding agents (Cursor,
Copilot, Gemini…), plus the README, CONTRIBUTING and docs/ folder. Each file is read again only when it changes.
Rules written for agents can become preferences; the rest of the docs only become lessons about the project.

  /learn history (terminal chat)        review active and archived chats and project docs; choose what to save

Recalling a lesson doesn't prove it helped. A lesson counts as confirmed when a worker says it followed it and the
task's check passed or you accepted the result, or when you say so yourself. The same work counts once. Correct a
lesson and it starts again, with its history kept.

Existing users are offered this review once in terminal chat. Later and Skip dismiss the offer;
/learn history remains available. Suggestions are drafts until you choose which ones to save.

  mishmish experience                   level, XP and recent lessons
  mishmish experience about             what it has learned about you (unlearn TRAIT drops one)
  mishmish experience learn             read your project docs and past chats and learn from them now
  mishmish experience search WORDS      find lessons
  mishmish experience evidence [ID]     which lessons really helped, in which work, and what was done with them
  mishmish experience worked ID [WHY]   your own word on a lesson, or on one use of it (or: failed ID [WHY])
  mishmish experience review [ID]       what it learned by itself is private; read it, then let it travel and be shared
  mishmish experience share [IDS]       share lessons with the hive (private ones never leave)
  mishmish experience export [FILE]     a .zip of lessons and skills another mishmish can import
  mishmish experience import SOURCE     learn from a .zip, another project's mishmish, or a hive folder
  mishmish experience forget ID
  mishmish config experience.auto_recall false   stop adding lessons automatically

The hive: a folder every mishmish on this computer learns from (default ~/.mishmish-hive).
Point it at a synced or git folder to let a team's mishmishes learn from each other:
  mishmish config experience.hive ~/Dropbox/mishmish-hive      (or set MISHMISH_HIVE)

Growth: lesson +10 XP, skill +25, lesson shared +5, lesson recalled +2, lesson imported +3.
Seed → Sprout → Seedling → Bud → Bloom → Bouquet → Garden.
Lessons that look like they contain secrets are refused."""),

    "dashboard": ("The web dashboard", """\
  mishmish dashboard                 open it in your browser (http://127.0.0.1:7766/?t=…)
  mishmish dashboard --channels      also run Telegram/Discord and the heartbeat
  mishmish dashboard --port 7777     another port   ·   --no-open: don't open a browser
  mishmish launcher                  put a Mishmish icon on your Desktop, to open all this by double-click

Everything a terminal command can do, it can do too, with no terminal: choose and sign in to
brains, connect Telegram and Discord, every setting, skills, lessons, updates and this help.
The chat has Allow / Deny buttons and a Stop button. Conversations shows every chat on every
channel, and Files lists everything in the mishmish's folder, apart from files holding secrets.
The Garden, its first page, shows all your projects. Open another one while a job runs: the job goes on, and its
questions wait in its own project. How things look and sound is under Settings.
The page updates by itself. A channel only answers while something is running it: press Start
on the Channels page, or use --channels.

It only listens on this computer, and the link carries a secret token: anyone with the link
can talk to your mishmish, so don't share it. --host 0.0.0.0 opens it to your network."""),

    "voice": ("Voice messages", """\
Talk instead of typing. Your mishmish writes down what you said with Whisper, shows you what it heard,
then answers it.
  Telegram, Discord   send a voice message (or an audio file): it's transcribed by itself
  Terminal chat       /voice, speak, then Enter (Ctrl-C cancels). Typed while it works, it's a note for the run.
  Any file            ask "what does this recording say?", or: mishmish voice transcribe FILE
  Other programs      mishmish voice listen   records until Enter and prints only the text (any folder)

The first time on a computer, it says what it downloads and the other choices. It's installed once in
~/.mishmish-voice and every project shares it. The model is picked for the computer:
  NVIDIA card, 5 GB+   large-v3-turbo on the card     NVIDIA card, 2-5 GB   small on the card
  8+ cores             small on the processor         otherwise             base on the processor
A graphics card that fails falls back to the processor by itself.

  mishmish voice                     what it uses, and whether it's downloaded
  mishmish voice setup               download it all now, not at the first message
  mishmish voice model base          or auto, tiny, small, medium, large-v3-turbo, large-v3 (bigger: better, slower)
  mishmish voice language fr         or auto (fixing it helps short messages)
  mishmish voice device cpu          or auto, cuda
  mishmish voice engine openai       nothing to download: OpenAI transcribes, with your API key (paid per minute)
  mishmish voice engine local        back to Whisper on this computer
  mishmish voice off | on
  mishmish voice remove              how much space it takes, and what you can delete:
  mishmish voice remove models       delete the downloaded models  ·  remove all: also its own Python
                                     (the next voice message downloads them again; `voice off` first stops that)
In any chat, the same with /voice: /voice model base, /voice off, /voice remove…
Or just ask: "how much space does voice take?", "free it", "get voice ready", "use the base model".
It asks before installing, deleting or changing anything (see: /help safety).
With ChatGPT (Codex) as the brain, one step may take at most 10 minutes. If the first download is too slow
for that, it tells you in the chat while it runs; `mishmish voice setup` (or the dashboard) then finishes it.
No microphone? Check it's plugged in and the system lets programs use it (Windows: Settings › Privacy ›
Microphone; macOS: System Settings › Privacy › Microphone, for your terminal)."""),

    "troubleshooting": ("Troubleshooting", """\
  "No mishmish found here"         run `mishmish init`, or cd into the project, or use --home
  "No Anthropic/OpenAI API key"  run `mishmish auth` or export the env var
  "Not signed in to Claude"      run `mishmish auth` (option 1); sign-ins expire eventually
  Codex errors / not signed in   run `codex login`, or `mishmish auth` (option 3)
  Telegram bot silent            `mishmish status`: enabled? paired with someone else? Is another
                                 instance running? (only one process can poll a bot)
  Discord bot silent             enable "Message Content Intent"; invite the bot; @mention it
  Mishmish acts confused           /new for a fresh conversation; check MEMORY.md
  Start over completely          mishmish reset --rebirth"""),
}

ALIASES = {
    "getting-started": "start", "init": "start", "onboarding": "start",
    "cli": "commands", "login": "auth", "oauth": "auth", "signin": "auth", "chatgpt": "auth",
    "claude": "auth", "codex": "auth", "api": "auth", "key": "auth", "telegram": "channels", "discord": "channels", "channel": "channels",
    "files": "memory", "workspace": "memory", "know": "knowledge", "facts": "knowledge", "forget": "knowledge", "discover": "knowledge", "discovery": "knowledge", "project": "knowledge", "settings": "config",
    "accounts": "owner", "link": "owner", "identity": "owner", "group": "owner", "groups": "owner",
    "approval": "safety", "approve": "safety", "ask": "safety", "permissions": "safety", "rules": "safety",
    "modes": "safety", "careful": "safety", "strict": "safety", "secure": "security", "schedule": "heartbeat", "travel": "git", "privacy": "git", "personal": "git", "gitignore": "git", "clone": "git", "cron": "heartbeat", "reminders": "heartbeat", "faq": "troubleshooting", "problems": "troubleshooting",
    "skill": "skills", "lessons": "experience", "lesson": "experience", "hive": "experience", "xp": "experience",
    "level": "experience", "growth": "experience", "web": "dashboard", "ui": "dashboard",
    "alias": "aliases", "names": "aliases", "name": "aliases", "minion": "aliases",
    "whisper": "voice", "audio": "voice", "speech": "voice", "microphone": "voice", "mic": "voice", "transcribe": "voice",
}

CHAT_HELP = """I'm {name} {emoji}, your mishmish. Just talk to me normally: ask questions, give me tasks,
or tell me things to remember.

Voice messages work too: I'll show you what I heard, then answer.

/new   start a fresh conversation in this chat
/voice voice message settings
/help  this message

From the terminal, `mishmish help` has the full guide."""


def overview() -> str:
    lines = ["👾 mishmish: a tiny agent that lives in your project", "", "Help topics (mishmish help <topic>):"]
    for key, (title, _) in TOPICS.items():
        lines.append(f"  {key:<16}{title}")
    lines += ["", "Quick start:  mishmish init   then   mishmish chat"]
    return "\n".join(lines)


def topic(name: str | None) -> str:
    """Examples name the command you typed: `naima chat` when you started mishmish as naima."""
    from .aliases import as_typed

    if not name:
        return as_typed(overview())
    key = ALIASES.get(name.lower(), name.lower())
    if key not in TOPICS:
        return as_typed(f"Unknown help topic {name!r}.\n\n{overview()}")
    title, body = TOPICS[key]
    return as_typed(f"{title}\n{'─' * len(title)}\n{body}")


def chat_help(name: str, emoji: str) -> str:
    return CHAT_HELP.format(name=name, emoji=emoji)
