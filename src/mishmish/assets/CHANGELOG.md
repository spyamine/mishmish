# What's new in mishmish

Written for people using mishmish. The newest entry goes first, under a heading like `## 2026-11-03 · A short title`.

## 2026-12-23 · Using Telegram or Discord? Say which account is you

- **Do this once if you set up a bot before this update.** Run `mishmish owner` on this computer, or press "This is me" on the dashboard's Channels page. Until then your bot still chats, but it can't use the shell or see your work.
- **You are reminded.** `mishmish chat`, `serve`, `telegram` and `discord` name the accounts that wait for your answer each time they start, until you say whose they are.
- **Requests queued before this update wait for your yes.** `mishmish brain queue` shows them.
- **If you go back to 0.3.0,** first put back the copy of your tasks from before the update: in `.mishmish/tasks`, `tasks.sqlite3.v0.bak` takes the place of `tasks.sqlite3`. Without it, 0.3.0 can't start new tasks. Work done since the update isn't in that copy.
- **The right number of waiting requests.** The chat always said one was waiting, however many there were.

## 2026-12-22 · It grows on what really helped

- **Did a lesson help?** Under each lesson you now see whether work that followed it passed its checks, failed, or can't say. "Did it help?" shows each time, and you can say so yourself. What you say outranks the rest. Looking a lesson up doesn't count as help.
- **A lesson that proved itself can become a skill.** After three separate pieces of work you are offered a draft on the Skills page (or `mishmish skills grow`), with the examples, who could use it, and every line it adds or removes. Nothing is saved before your yes, and then only you use it.
- **Turn a skill off, or go back.** `mishmish skills off NAME` stops it without removing it. Each version you approved is kept, and "Earlier versions" puts one back.
- **Say what matters when a brain is chosen.** On the Brains page, or with `mishmish brain preset`: Auto, Best (strong models), Economy (what costs nothing more first) or Private. An order you gave yourself stays. `mishmish brain why` says why each brain is where it is. Without a preset nothing changes.
- **See how each brain did here.** "How each brain did here" on the Brains page, or `mishmish brain results`: what a check or you decided, by kind of work, and what isn't known. It changes nothing unless you turn it on. Then, with Auto or Best, a program that clearly did better on the same kind of work comes first.
- **Legume mode says plainly what it is.** It can talk and save work for later, not do it.
- **Private means this computer only.** Chats, helpers, missions, learning and voice messages go to no brain elsewhere. If no model on this computer can answer, you are told, and nothing is sent. What you said meanwhile isn't handed to the next brain when you turn it off.
- **XP you can't get by repeating.** Kept lessons, skills in use, sharing, and confirmed help earn it. Recalling a lesson or trying the same work again doesn't. What you had earned stays, and the Lessons page shows what each point is for and why the level changed.
- **Your saved tasks are upgraded once.** A copy from before is kept next to them. An older mishmish can't open the upgraded file.
- **The status line is readable on dark terminals.** Parts of it were almost black. They now use your terminal's own text color.
- **Settings are saved in one go.** Another chat or window can no longer read them half written, which could make a request fail.
- **On Linux, a backup made of links leaves your project alone.** It used to make mishmish ask which project it is.
- **On Windows, who your mishmish is no longer gets extra blank lines** while its first words are being saved.

## 2026-12-22 · A garden for all your projects

- **All your projects on one page.** The dashboard opens on the Garden: what needs you first, then what is at work, then the quiet ones. `mishmish garden` shows it in the terminal. It has names and numbers only, and looking starts nothing.
- **Switch while it works.** Open another project and the job goes on in the first one. Its questions wait there, not in the project you opened.
- **Every question in one place.** The Garden lists what waits for your answer in any project, and **Open it** takes you there. If what asked is gone, it says so. In the chat your first click counts: a second one no longer changes it.
- **Give another project a lesson.** On the new Between projects page (or with `mishmish share`) you pick one lesson or skill, read exactly what would go, and send it. It waits for your review there. Keys, email addresses and folders of this computer are taken out.
- **Ask another project to do something.** It becomes a mission there and waits for your approval there. Only a summary you have read comes back.
- **Close a way.** Nothing more goes from one project to the other, or to the hive, and you are told what went before.
- **A copy is not the original.** After you move, copy or restore a project's folder, mishmish asks whether it is the same project or one of its own. Until you say, nothing runs there by itself and old approvals don't count.
- **Five groups instead of twelve tabs.** Garden, Chat, Work, Knowledge and Settings. Every page is still there, under its old name. The status line and "While it works" are in Settings now.

## 2026-12-22 · It keeps an eye on things, and says when it couldn't

- **Checks that need no brain.** "Tell me if the nightly backup is late" becomes a check on that file's date, or on a saved test report. It uses none of your subscription. You approve each check before it starts, with `/watch` or on the Work page.
- **One message when it breaks, one when it is fine again.** Not one every half hour. A message that couldn't be sent is tried again, without making the check again, and left out if it is no longer true by then.
- **"Couldn't check" is no longer "all quiet".** No brain, no answer or no time left now shows as unknown. A check that is late shows as overdue.
- **Several windows, one check.** With a chat and the dashboard both open, each check is made once. After a night asleep the latest missed one is made, and you see how many were missed. That also holds if you approve a check and close everything right away. Under "Not made" you read which times were missed or left out, and why.
- **Missions go on without a window.** `mishmish serve` goes on with a mission you started when its window closed, or when your subscription limit is back. It never starts one, and never repeats something that was cut off halfway: that waits for you. A mission you left unfinished goes on too, so stop the ones you no longer want.
- **You hear how a mission ended.** Your own private chats get one message when it is done, blocked, or needs a decision or a review.
- **Your timezone.** Set one for the check-ins on the Garden page or with `mishmish heartbeat --timezone Europe/Paris`.
- **Your saved tasks are upgraded once.** An older mishmish can't open them afterwards. The old record is kept next to the new one.

## 2026-12-19 · Give it a goal, and come back to a result

- **Missions.** Tell your mishmish a goal with several tasks and ask for a mission, or write one on the Work page. You read the plan, its checks and its limits, and approve it once. It then works through the tasks by itself.
- **It stops where you decide.** A task like publishing is a question for you. Nothing after it runs before your yes, and nothing is merged or published for you.
- **It keeps to its limits.** Attempts and minutes, and if you like a deadline and a share of your subscription. When one is reached it stops and asks. This is not a limit on money.
- **You see where it stands.** Tasks verified out of the total, what it needs from you, what is blocked and what was skipped because you said no. Use `/mission` in the terminal and your private chats, or the Work page. Groups can't see any of it.
- **Finished isn't the same as checked.** A mission is "completed" once every result passed its check or you accepted it. Until then it says "needs your review" and what to look at next.
- **A redone task carries through.** If a finished result fails a later check and you resume, the tasks after it are done again too, and you are asked again what you had decided from it.
- **It works while mishmish is open.** After closing it, resume the mission and it goes on from where it was.
- **Your saved tasks are upgraded once.** An older mishmish can't open them afterwards. The old record is kept next to the new one.

## 2026-12-17 · Done means checked

- **Say what has to pass.** Add `--done-when pytest -q` to `/delegate`, or fill in the command on the dashboard. The job is only "completed" if it passes in the worker's copy, whatever the worker says about itself.
- **You see the proof.** The command, its output and which version of the files it ran against, next to the worker's report. Change a file and it says the result is out of date. Check again with `/delegate check ID ATTEMPT`.
- **Accepting is your call.** `/delegate accept ID ATTEMPT`, or "Accept result" on the Work page. Nothing is merged for you.
- **A check runs real code.** It runs what the worker wrote, with your computer's rights. Attach one only if you'd run that code yourself.

## 2026-12-17 · Have a job done by only reading

- **A read-only review.** `/delegate review codex look for bugs`, or "Read only" on the dashboard. The worker reads your folder as it is, reports, and changes nothing. It works without Git, and you can find and resume it like other tracked work.
- **Your saved tasks are upgraded once.** They keep their IDs, reports and separate copies, and the old record is kept next to the new one. An older mishmish can't start tasks in an upgraded project.

## 2026-12-17 · Ask what it knows, and decide who can read it

- **A Knowledge page, and `/knowledge`.** See every fact, preference, lesson and skill, the file it's in, who wrote it and who can read it. Correct it, forget it, or undo. It works the same in the terminal, in your private chats and on the dashboard.
- **Forgetting sticks.** What you forget isn't learned again from the same old chats or notes. It tells you where a copy may remain, like git history or an old chat.
- **"It's right" and "others may read it" are two choices.** Before others can read something, you see its exact words, who will read it and whether it goes in git. If the words change later, you are asked again.
- **What it writes by itself is a proposal.** New project notes and skills from your mishmish wait for you to look at them.
- **Groups get less until you look.** Project notes, skills and lessons you already had are no longer used in groups until you say others may read them. Your own chats still use them. If groups use your mishmish, open Knowledge and choose "To review", or run `mishmish knowledge promote MEMORY.md`.
- **It can look around your project.** A new mishmish offers to propose `PROJECT.md` and `DECISIONS.md`. It only reads, every line names its file, and nothing is written before you accept. Any time: `/knowledge discover`.
- **Long notes don't crowd out your question.** There's a limit on how much it reads each time (`context.max_chars`). `/knowledge context` shows what was left out.

## 2026-12-17 · What you said in private stays there

- **A chat never changes readers.** If you take an account back, or link one, its chat starts over. The old one stays in your History, and only you can read it. The first message in a group or from an account that isn't yours also starts over once after this update, because older chats don't say who could read them.
- **What it learns by itself is private until you say so.** Lessons from your chats and your project's files used to travel with the project and be read in groups. New ones wait for you in `mishmish experience review` or on the Lessons page. You still get them as hints. Lessons you already have stay as they are: look through them once if groups use your mishmish.
- **Facts saved when a chat closes go in `USER.md`.** They used to go in `MEMORY.md`, which travels and is read in groups. Move over what others may read.
- **Requests you queued in private wait for you.** They aren't finished in a chat that other people can read by then.
- **A saved request never gains rights.** What somebody asked before you linked their account, or before you loosened a setting, waits for your yes: `/brain queue` says why, and `/brain queue adopt ID` (or the button on the Brains page) makes it yours. Requests saved before this update wait too. A request that was stopped or cut off partway stays on the list instead of disappearing.
- **New notes about you stay out of git, even in an older mishmish.** If git already has your `USER.md`, `PREFERENCES.md` or a daily note, the old file is only read from now on, and everything new goes in `.mishmish/private/added/`. Both are read together. If there's no private place to write to, nothing is written and you are told.

## 2026-12-16 · Your private things stay yours

- **Say which chat accounts are you.** Being allowed to chat no longer means being the owner. An account you paired with the code is yours by itself; for one you already had, run `mishmish owner` once, or press "This is me" on the Channels page. Until then it can chat, but not use the shell or see your work. You can take it back at any time, and it counts at once.
- **Groups can't look into your private files.** In a group, or with anybody else you allow, the mishmish can chat and work on project files. It can't use the shell, leave the project, or open your tracked work, reports, conversations, notes or private lessons. It can't change settings, its own files, lessons or skills there either, use custom tools, or save an "always allow" rule: those count in every conversation. Codex needs version 0.177.4 or newer to answer there.
- **A yes is for one thing, once.** If your settings changed while you were being asked, or the answer came too late, nothing runs and you are asked again.
- **Notes about you stay on this computer.** In a new mishmish, `USER.md`, `PREFERENCES.md` and daily notes no longer go into git with the project. An older one may already have them there: `mishmish privacy`, or Personal files on the Settings page, shows it and lets you keep them here, one file at a time, with a backup. It never changes your git history; it tells you the command if you want to stop tracking them.
- **Who may do what.** `mishmish permissions`, `mishmish doctor` and the Settings page list it for every place you can talk from. The three choices are Assistant, Developer and Autonomous; older settings keep working.

## 2026-12-16 · One list of work, wherever you started it

- **Tracked jobs on the dashboard.** When you hand a job to another program from the dashboard's chat, you can now choose "Tracked". It works in a separate copy of your project, so your folder isn't touched, and the page says where the changes land before you send it. One-off is still what's selected unless you change it.
- **A Work page.** It lists tracked jobs from the terminal, your private chats and the dashboard, with what the worker reported, which files changed and where they are. Stop one, close everything, come back later and resume it. Nothing is merged into your project for you.
- **`mishmish work`.** The same list in a terminal. `mishmish work status ID` shows one job and what to do next.

## 2026-12-16 · Your own words on the status line

- **Labels.** Put fixed words on the status line, like a reminder: `/statusline label focus ship the release`, or the new "Add label" row on the dashboard's Status line card. A label runs nothing, so there is nothing to approve. Remove it with `/statusline remove focus`.
- **Four more elements.** `date`, `host` (this computer's name), `modified` (how many files have uncommitted changes) and `elapsed` (how long this chat has been open). Turn them on with `/statusline add the date` or the checkboxes on the dashboard.

## 2026-12-16 · Usage that stays fresh, and a home brain

- **Usage refreshes itself.** Opening the Brains page re-checks any account whose usage is older than 10 minutes (never more often than that), so the 5-hour and weekly numbers are no longer days old. The "Refresh usage" button still works. From the terminal: `mishmish brain refresh` re-checks every account, `mishmish brain usage` shows what was last read.
- **A home brain, then backups by allowance.** The brain you mark as home is tried first. The other Claude Code and Codex accounts follow with the most allowance left first; Legume mode stays last, and an order you dragged yourself is left alone. On the dashboard, rows show "Home" and "Backup 1, 2…", and "Use first" is now "Make home".
- **Same sign-in, flagged.** Two accounts signed in as the same email share one allowance; the Brains page now says so on the second one.
- **Chats can read outside the project.** A plan kept in `~/.claude/plans` can now be read from Telegram or Discord, where nobody can answer a permission prompt. The list is the `safety.read_paths` setting (Settings page); add `/` to let it read anything on this computer. It is read-only, and only this computer can set it. When a read is refused anyway, the reply names the file and the setting to change.
- **How far chats may read.** One switch on the Settings page (or `mishmish safety --reach project|home|everything`): the project (default), your home folder minus the common places for keys, tokens, passwords and browser data (a list, so it is a convenience, not a security boundary: keep `project` for a chat you don't fully trust), or the whole computer. All of it is read-only, and only this computer can set it.
- **The companion can work in your project.** In Telegram, Discord and the terminal it now reads and edits your project's files like Claude Code or Codex would, even in the default careful mode (before, only free mode could). Nothing in the project is hidden from it. It still asks before risky commands, and strict stays read-only.
- **Windows and chat.** Windows fixes for text encoding and paths, a longer `/` command list, and typing `/` in an empty chat box opens it right away.

## 2026-12-13 · A new package name, and `mish`

- **Installed as `mishmish` now.** The package used to be called `minion-monster`. `mishmish update` moves an older install over by itself and removes the old tool folder; your mishmishes are not touched.
- **Careful by default.** A new mishmish asks before risky actions, and `mishmish init` asks which mode you want, with one line on each. Choose `free` there and only the terminal stops asking. Mishmishes that already chose a mode keep it; ones that never did are careful now.
- **Codex keeps its sandbox.** ChatGPT sign-in no longer runs without a sandbox unless you say so on this computer: `mishmish safety --codex-full-access on`, or the switch on the dashboard's Settings page. It only applies in `free` mode.
- **Pairing with a code.** The first person to message your Telegram or Discord bot no longer becomes its owner. When the bot starts, a one-time code is printed in the terminal (and shown on the dashboard's Channels page); send it to the bot in a private message. It works once, expires after 10 minutes and is replaced after 5 wrong guesses. Until then the bot answers nobody.
- **Releases.** The installers and `mishmish update` follow the newest release (`vX.Y.Z`) instead of the newest code. Testers can choose the newest code with `mishmish update --main` (or the "Follow main" button on the dashboard's Settings page); `--stable` goes back.
- **A short command, `mish`.** `mish chat` works like `mishmish chat`. `minion` still works too.

## 2026-12-10 · Talk to your mishmish

- **Voice messages on Telegram and Discord.** Send one and your mishmish shows you what it heard (`🎙 I heard: «…»`), then answers it. Audio files and Telegram's round videos work too.
- **`/voice` in the terminal chat.** Speak, press Enter, and it shows what it heard before answering. Said while it's working, it becomes a note for the run, like a typed one.
- **Picked for your computer.** Whisper runs on your own computer: a big model on an NVIDIA graphics card, a smaller one on the processor. The first time, it tells you what it's downloading, how big it is, and the other choices, such as OpenAI's transcription with your API key. It's installed once and every project shares it. `/voice` or `mishmish voice` shows and changes it, and so does the "Voice messages" card on the dashboard's Settings page.
- **Take the space back.** `/voice remove` (or `mishmish voice remove`) shows how much voice takes. `/voice remove models` deletes the downloaded models, and `/voice remove all` also deletes its own Python. The dashboard's Voice card has buttons for both. Add `/voice off` first if you don't want them downloaded again.
- **Or just ask.** "How much space does voice take?", "free it", "get voice ready", "use the base model": your mishmish does it from any chat, and asks you before installing, deleting or changing anything. With ChatGPT as the brain a step can last at most 10 minutes: if the download is too slow for that, you're told in the chat while it runs, with how to finish it.
- **For any recording, and any program.** Ask "what does this recording say?", or run `mishmish voice transcribe FILE` or `mishmish voice listen` from any folder: they print just the text. Every mishmish now knows a built-in `voice-messages` skill.

## 2026-12-10 · Call mishmish by another name

- **A shorter name.** `mishmish alias add mm` and `mm chat`, `mm dashboard` or `mm update` work just like `mishmish …`, in any terminal. `minion` is built in.
- **A name for one project.** `mishmish alias add naima --project` and `naima chat` opens that project from any folder, no `cd` needed. Setting up a new project offers one, and the dashboard's Settings page has an "Other names to type" card.
- **From the chat too.** `/alias` lists your names, `/alias add mm`, `/alias add naima project` and `/alias remove NAME` work in the terminal chat, even while it's busy.
- **Help speaks your language.** Started as `naima`, help and hints say `naima …`. `mishmish alias` lists your names and `mishmish alias remove NAME` removes one. A name that would hide a program already on your computer is refused.

## 2026-12-09 · Your own list of brains

- **Say which brains to use, accounts included.** `/brain chain g-account bberry codex` in any chat (or `mishmish brain chain …`, or "Your list" on the dashboard's Brains page). mishmish then switches by itself, even with nobody watching: when one runs out it carries on with the next in the same message, tells you in one line, and goes back to the first when it's alive again. Accounts that can't help are left out and named. Legume mode is only used if you put it in the list. Moving between accounts of one vendor is your call: their terms are written for one person's ordinary use, so an account could be suspended.
- **The same level after a switch.** `/brain level strong` runs chat on Opus and the newest astra, `everyday` on Sonnet and the newest sol, so the work doesn't change when the brain does. The status line shows the account and model: `Claude Code (bberry) · opus`.
- **Set it up by talking.** On Telegram or in the terminal, just say what you want ("use bberry first, strong level"). mishmish changes its own settings at once and tells you how to undo it; the dashboard lists every change with an Undo button. It can never change which program runs, where your data goes, who can talk to it, or safety. A switch on the dashboard turns this off.

## 2026-12-09 · Rename an account

- **Give an account a better name.** `mishmish brain rename claude_code personal home`, `/brain rename …` in a chat, or Rename on the dashboard's Accounts card. Every project that chose it, and what's known of its usage, follow the new name. On a Mac, Claude Code keeps its login under the old name, so it is signed out and signs in again with the same email filled in. On Windows and Linux, and for Codex, the login simply moves with it.

## 2026-12-09 · Set up your brains once, for every project

- **One setup for the whole computer.** Set up your brains in one project, then choose "Use these settings in every project" on the dashboard's Brains page (or `/brain everywhere` in a chat, `mishmish brain everywhere` in a terminal). Every project on this computer, new ones too, uses the same order, backups, models, legume mode and switching.
- **A project can still have its own.** A change you make in one project afterwards stays in that project. `/brain` shows which settings a project uses. The brains you blocked in a project and the account you chose for it stay with that project.

## 2026-12-09 · A second account, offered when you sign in

- **Asked once, right after you sign in.** When your main brain is Claude Code or Codex, `mishmish init` and `mishmish auth` ask whether you have another Claude or ChatGPT account, and sign it in on the spot. The dashboard's Brains page asks the same in an "Another account?" card. Say no, or Not now, and it won't ask again: the Accounts card is always there.
- **Switch in the middle of a chat.** `/brain account claude_code work` moves the chat to that account from your next message, and it's told what you were talking about. mishmish now names both accounts when it switches: "Moving from Claude Code (default) to Claude Code (work)".

## 2026-11-05 · See every account at once

- **Who is signed in where.** `mishmish brain list` (or `/brain list` in a chat) shows every brain and the email each account is signed in as. The dashboard's Accounts card shows the email and plan too. Sign-in tokens are never shown or kept.

## 2026-11-05 · Legume mode fits your computer, and finishes the job

- **Set up in one yes.** If Ollama isn't installed, mishmish offers to install it (Homebrew on a Mac, Ollama's script on Linux, winget on Windows) and starts it for you.
- **The right model for this computer.** It looks at your memory, graphics chip and free disk, and proposes the biggest legume model that runs comfortably, from a tiny one for 4 GB computers to a large one for 32 GB with a graphics chip. Choose with `/legume` in any chat, `mishmish brain legume`, or the new Legume mode card on the dashboard's Brains tab.
- **Already using mishmish?** You're offered a better model once, when this computer can carry one. Say later and it won't ask again until a better one fits.
- **It finishes the job.** When your brains run out partway through something, the job is saved. As soon as one has its allowance back, mishmish tells you and asks before finishing it. Prefer it to just get on with it? `/brain resume auto` (risky steps still wait for you). `/brain queue run` or the dashboard's "Finish them now" does it straight away.
- **It knows more while it stands in.** Ask legume mode which brains are out and when they'll be back, what's waiting, or how to do something in mishmish, and it can answer.

## 2026-11-05 · It reads your project's docs too

- **It learns from the files your project already has.** Your mishmish now reads the instructions you wrote for coding agents (CLAUDE.md, AGENTS.md, GEMINI.md, Cursor, Copilot, Windsurf and Cline rules, including ones in subfolders) and the project's documentation (README, CONTRIBUTING, DEVELOPING, ARCHITECTURE and the docs/ folder), and keeps what matters for the work: how to build and test, conventions, pitfalls.
- **Only rules written for agents can say what you like.** Something like "use uv, never pip" in CLAUDE.md can become a preference. A README only ever teaches lessons about the project, so a file you cloned can't change who your mishmish thinks you are.
- **Each file is read once, then again only when it changes.** It happens in the background a little at a time, as part of looking back over your chat. `mishmish experience learn`, the dashboard's Learn button and `/learn history` read them too; the review shows which file each suggestion came from.

## 2026-11-05 · Choose what to keep from old conversations

- **A one-time invitation in terminal chat.** Existing users with saved conversations can choose Review history, Later or Skip. `/learn history` brings the review back any time.
- **You choose what becomes knowledge.** It reviews up to six batches from active and archived chats and suggests preferences, lessons and reusable skills with concrete steps and checks. Choose individual suggestions, all or none. Later keeps the draft for your next review. It uses your configured Codex or Claude Code account.

## 2026-11-05 · It learns who you are

- **Lessons now fill themselves in.** Codex and Claude Code almost never saved a lesson on their own, so Lessons and Skills stayed empty. Now, every few messages (and right away when you say something like "from now on…" or "I prefer…"), your mishmish thinks back over the chat with its own brain and writes down what the work taught it, and what it learned about you: your taste, your rules, how you like answers. It happens in the background, so replies are never slower.
- **It tells you.** By default it announces what it learned, in its own voice, with the exact list underneath, and says so when it uses a lesson or something it knows about you. `/learning quiet` keeps all of that to itself while it still learns, and `/learning off` stops it learning from chats. The same choice is on the dashboard, on the Lessons page and in Settings.
- **See and change what it knows about you.** The Lessons page has a new "What it has learned about you" list where you can forget any line. It's also in `PREFERENCES.md` in the mishmish folder, and `mishmish experience about` lists it.
- **Catch up on old chats.** For projects that worked for a while before this, press "Learn from my past chats" on the Lessons page, or run `mishmish experience learn`. It reads back over your recent chats once.

## 2026-11-05 · It tells you what it's doing

- **Your mishmish announces its work, in its own voice.** Before it starts, it says what it's about to do, in the personality you gave it. Then you see each step as it goes: "✾ digging in the soil  Running the tests". This works in the chat, the dashboard, `mishmish serve` and helper runs, and in the status message on Telegram and Discord.
- **Commands are hidden unless you want them.** Type `/commands on` in the chat to see the exact command next to each step, and `/commands off` to hide it again. It's also on the dashboard's Settings page as `chat.show_commands`. Output going to a file never shows a command's arguments, so a password in a command can't end up in a saved log. The choice stays on your computer: a project can't turn it on for you.
- **Its words can't hide what a step does.** If a step may change something, mishmish's own description appears next to the brain's words: "Just tidying up (deleting files)". Only steps that just look stand alone.
- **You still see every command you approve.** When mishmish asks before acting, it always shows the exact command.

## 2026-11-04 · Accounts that tell the truth

- **Only useful accounts are offered.** When an account runs out, mishmish no longer offers one that isn't signed in, or one with the same email, which shares the same limits. It tells you why it left them out, and how to sign in.
- **Checks look at the account you're really using.** Choosing a main brain, `mishmish auth`, `mishmish brain doctor --prove` and new projects used to ask about your normal login, even with another account chosen. `mishmish auth` could sign in to the wrong one.
- **A key in your terminal no longer confuses sign-in checks.** With `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` set, an empty account looked signed in, a real one showed no email, and deleting an account could be refused. mishmish now checks accounts the same way it runs them.
- **A lost Claude Code conversation starts fresh.** It used to fail with an unclear error, for example after deleting an account and adding it back under the same name.

## 2026-11-04 · See what `mishmish serve` is doing

- **See the model.** `mishmish serve` shows the brain and model when it starts, and again for each message it works on, including the real model name when Codex or Claude Code picks its own.
- **See the work as it happens.** One line each for who messaged, every tool it uses, a question waiting for your answer, a brain failing or switching, and how long it took. Your messages aren't printed, only who sent them. Its replies, commands, searches and errors are, and those can repeat your words. They're cut short and anything that looks like a password or key is hidden, but that can miss things, so keep it in mind if you save this output to a file. When the output goes to a file or another program, commands show only what ran (`git push`, `mysql`), never their arguments.
- **A status line while it serves.** The model, context, usage, the next brain, channels, heartbeat, safety, project and git branch stay at the bottom of your terminal. If the output goes to a file, you get one status line after each turn. Turn it off with `/statusline off`; any custom elements you've added appear here too.

## 2026-11-04 · Safer accounts

- **See who you signed in as.** After signing in, mishmish shows the account's email, and warns you if another account already uses it or it isn't the one you asked for. Your browser's current session decides who gets signed in, so this is easy to get wrong. On Claude Code, `--email` or the new box on the dashboard fills in the sign-in page.
- **Deleting an account really signs it out.** Its login used to stay in the macOS Keychain. If it can't be signed out, nothing is deleted and mishmish tells you.
- **Sign-in hints name the right account.** They used to leave out the account, so following one could replace your normal login.
- **You can't delete the account this computer is using** from a project that chose another one.

## 2026-11-04 · Chat history, and new chats that remember

- **New chats are saved, not deleted.** `/new` (or New on the dashboard) moves the old chat to History. In the terminal, `/history` lists them and `/resume 2` picks one up again. On the dashboard, the History button opens saved chats: read them, pick one up, or delete it.
- **Ask your mishmish to start fresh.** It writes down a summary and what's left in today's note, lasting facts in MEMORY.md, what it learned about you in USER.md and its lessons, then closes the chat, so the next one starts clean but knows where you were.
- **Ask it what happened before.** "What did we do about the login bug?" makes it search your saved chats and read the right one. Each saved chat shows a title and a short summary of what happened.
- **Clear all conversations** in Settings now also empties History.

## 2026-11-03 · A status line under the chat box

- **See the brain, the context and the usage at a glance.** A line under the chat box always shows which brain is answering, how full its context is, and how much usage is left, even while it works. Unknown numbers show a dash, never an error.
- **Say what you want to see.** Type `/statusline brain, context and my git branch`, `/statusline add the time` or `/statusline no usage`. Elements to pick from: brain, context, usage, spend, project, git, heartbeat, channels, next, safety, time.
- **Ask for anything else.** `/statusline show how many files changed` makes your mishmish propose a small read-only command. It never runs until you type `/statusline approve NAME` (or press Approve on the dashboard), and you see the exact command first.
- **On the dashboard too.** The Garden page has a Status line card with the same choices.

## 2026-11-03 · The real logo in the chat

- **The chat opens with your flower.** The little text bouquet is replaced by the actual mishmish logo (blue flower, yellow flower, the leaves) drawn in full color. Terminals that are small or have no color keep the small bouquet.

## 2026-11-03 · The dashboard does it all, no terminal needed

- **Double-click to start.** Installing puts Mishmish on your Desktop. It opens your last project, or a page where you choose a folder and create one, so `mishmish init` is optional. Quit it from Settings. Already installed? Run `mishmish launcher` once to get the icon.
- **Everything is on the page now.** Choose and sign in to brains, connect Telegram and Discord, change any setting, install skills, move lessons between projects, update mishmish, and read the help. If a terminal command can do it, a button can too.
- **Your chats are back.** Conversations with Codex or Claude Code looked empty in the dashboard. They now show every message from when mishmish began keeping its own record, whichever brain answered. Long replies are kept whole from now on.
- **Every file shows up.** `TODO.md`, photos sent to it, lessons, skill files: the Files page lists everything in your mishmish's folder. Files holding secrets stay hidden, and it says so.
- **It stays true.** The page updates by itself when anything changes, tells you when a channel isn't actually running, and won't let a save overwrite what your mishmish just wrote. Reloading no longer loses a reply in progress, and you can press Stop or add a message while it works.

## 2026-11-03 · A place to write, and pasting that works

- **Your own writing area in the terminal chat.** You write in a box at the bottom. What your mishmish is doing appears above it, so it never gets in the way of your text, and a line under the box shows that it's working.
- **Pasting works.** Paste as many lines as you like: they stay together as one message, and nothing is sent until you press Enter. Before, each line went off as its own message.
- **It shows the brain it's really using.** The chat's opening banner, `mishmish status` and the dashboard could name the brain you first set up (often Codex), even after you moved to another one. They now agree with what actually answers you.
- **Write on several lines.** Press Alt+Enter to start a new line. On a Mac, first set Option to act as Meta in your terminal's settings, or Alt+Enter just sends the message.

## 2026-11-03 · It never goes dead, and it can hand off work

- **Several brains.** When a brain runs out, loses its login or fails, your mishmish keeps answering and tells you what it's running on. See it with `mishmish brain`.
- **You choose how switching works.** `mishmish brain mode auto`, `ask` or `off`. The default is `ask`: it proposes first, and nothing goes to another vendor without your yes.
- **Warnings before you run out.** At 80%, and earlier if your pace would run out before the limit resets.
- **Legume mode.** A small local model that replies, reads project files and queues bigger requests when every real brain is out. Set it up with `mishmish brain add legume`.
- **Your Claude subscription works now,** through Claude Code. Several accounts can stay signed in, and only you ever change which one is used.
- **Hand off a coding job.** `/delegate claude_code fix the flaky tests`, or `mishmish delegate`. A brain can also propose it, showing the usage numbers, and nothing runs without your yes.
- **It keeps learning from helpers.** What a helper learned is saved as private lessons until you check them with `mishmish experience review`.
- **Safer by default.** Telegram, Discord and scheduled check-ins now stay `careful` until you choose a mode. If a check-in needs shell commands, run `mishmish safety free`, or approve them another way.
