<p align="center"><img src="logo-animated.svg" width="110" alt="mishmish flower logo"></p>

# How a mishmish works

For planned changes, see the [product review](design/specs/2026-12-16-project-intelligence.md), [execution plan](design/plans/2026-12-16-project-intelligence.md) and [progress tracker](design/PROGRESS.md).

A tour of the code for the curious and for contributors. The short version: **a folder of Markdown files, an
agent loop, a few tools, and adapters for each place you can talk to it.**

```
src/mishmish/
├── cli.py             the `mishmish` command (init, auth, chat, serve, setup, help…)
├── workspace.py       the .mishmish/ folder: files, config, credentials, the system prompt
├── agent.py           the agent loop + per-channel session storage
├── router.py          which brain answers each turn: switch mode, failover, usage thresholds
├── brains.py          the chain of brains, and whether each one can think right now
├── presets.py         auto, best, economy or private: what may not answer is left out, then the rest is ranked
├── brain_record.py    how each brain did on tracked work here, and, if you ask for it, a place in the order for that
├── failures.py        every brain failure becomes one plain kind (limit, auth, billing…)
├── usage.py           how much of a brain is left, and the run-out forecast
├── handoff.py         the neutral log and the note that carries a conversation across brains
├── legume.py          the restricted local caretaker, its queue, Ollama checks and the floor reply
├── homestore.py       what this computer knows: consent, cooldowns, usage, spend, aliases (~/.mishmish-brains)
├── registry.py        which project is which on this computer: one identity each, never taken from a project's own files
├── projects.py        the projects you opened, and one row about each
├── snapshot.py        how a project stands, read without starting, upgrading or writing anything
├── garden_view.py     the Garden: every project side by side, names and numbers only
├── decisions.py       what waits for your answer in any project. It only points there: the answer is given in that project
├── sharing.py         one lesson, skill or job from project to project: shown first, sent once for that code, with a receipt
├── aliases.py         other names to type (mm, or naima = one project from anywhere): launchers next to `mishmish`
├── accounts.py        one vendor config folder per signed-in account
├── brain_cli.py       `mishmish brain`, `/brain`, status lines, doctor and fire drill
├── work_service.py    starting, finding and resuming tracked work: who may, and what happens, for every interface
├── tasks.py           the private record of tracked work: tasks, attempts, controls and worktrees
├── work_schema.py     its tables, version by version: migrated whole or not at all, and copied first
├── work_states.py     the states a task can be in and where it may go from each
├── work_journal.py    what a worker was about to do and what is known to have happened, so nothing is repeated blindly
├── work_view.py       every fact about one task, the words for it, and the `/delegate` help
├── work_runner.py     runs one attempt with a worker, without a chat
├── work_approval.py   one-time answers a tracked worker waits for
├── mission_steps.py   the order of a mission's tasks, and what is done again after one of them is
├── missions.py        a goal, its tasks and its limits: checked, previewed and approved, then where each task stands
├── budgets.py         what a mission may use and has used: attempts, time, subscription limits and its deadline
├── mission_runner.py  carries out an approved mission, one worker at a time, and passes results from task to task
├── mission_view.py    what you see of a mission, the `/mission` commands, and the tool a brain drafts one with
├── execution.py       the fixed context of one attempt: who, where, how and the most it may do. Nothing tracked runs without it
├── notices.py         telling the owner's linked private chats that tracked work needs them
├── verify.py          the checks a finished job must pass, and whether their evidence still holds
├── delegate.py        handing a job to another program, and learning from what it did
├── tools.py           built-in tools (files, shell, web, notify, channel setup)
├── providers/         brains: Claude, OpenAI(-compatible), Codex (ChatGPT sign-in), Claude Code (subscription)
├── channels/          terminal, Telegram, Discord, and the channel manager (setup + pairing)
├── garden.py          the look: palette, flower spinner, puns, tool verbs, chat status
├── narrate.py         what it says while working: the brain's words for each step, ours when it gave none, what's safe to show
├── heartbeat.py       scheduled check-ins driven by HEARTBEAT.md
├── schedule.py        named timezones, active hours, and when something is due next
├── checks.py          what a scheduled check may look at (a file's age, a test report, a question), checked before it is saved
├── runtime.py         what runs by itself while Mishmish is open: due checks, and missions to go on with (`serve` only)
├── watch_view.py      what you see of the checks, the `/watch` commands, and the tool a brain drafts one with
├── watches.py         what became of each check: last try, last success, why it is unknown, and whether you were told
├── notices.py         the one way a check alert, approval or mission update reaches you, tracked for each recipient
├── gitsetup.py        travel with the project: .gitignore checks and fixes via `git check-ignore`
├── safety.py          ask before acting: modes, risk rules, "always allow" rules, approval requests
├── auth.py            browser sign-in through `ant` and `codex`
├── installer.py       detects the OS and installs the Codex CLI (with consent)
├── mcp_server.py      exposes mishmish-only tools to Codex over MCP
├── skills.py          skills: SKILL.md folders, prompt index, install / share
├── builtin_skills/    skills every mishmish has, in every project (voice-messages)
├── voice.py           voice messages: Whisper picked for the device, one-time setup, /voice, transcribe_audio
├── voice_worker.py    records and transcribes, inside voice's own Python (~/.mishmish-voice/env)
├── knowledge.py       what it knows: catalog, approvals, proposals, correct / forget / promote
├── context.py         the one place prompts are assembled, for a named audience
├── discovery.py       read-only look at the project, proposes PROJECT.md and DECISIONS.md
├── experience.py      lessons, auto-recall, the hive, XP and levels
├── dashboard.py       `mishmish dashboard`: local web UI + JSON API (assets/dashboard.html)
├── help.py            the built-in guide
├── whatsnew.py        the plain-language changelog (assets/CHANGELOG.md), shown once after an update
└── templates/         the files a new mishmish is born with (BOOTSTRAP, SOUL, AGENTS…)
```

## 1. The workspace is the mishmish

`mishmish init` copies `templates/` into `.mishmish/`. From then on, **everything the mishmish is lives in that
folder**, and the code is just the runtime that brings it to life:

| File | Who writes it | Purpose |
|---|---|---|
| `BOOTSTRAP.md` | template | The birth ritual. While it exists the mishmish is "being born"; it deletes the file when done. |
| `AGENTS.md` | template, then the mishmish | Operating manual: memory habits, channels, how to use its tools. |
| `SOUL.md` · `IDENTITY.md` | the mishmish, with you | Personality, values, name, emoji. |
| `USER.md` · `PREFERENCES.md` | the mishmish | Who you are and how you like to work. Ignored by git. |
| `MEMORY.md` | the mishmish | Curated long-term memory about the project. Travels. |
| `memory/DATE.md` | the mishmish | Daily notes. Ignored by git. |
| `private/` | `mishmish privacy` | Personal files an older mishmish had in git, with backups. Ignored by git. |
| `TOOLS.md` | the mishmish | Notes about your machine and project. |
| `HEARTBEAT.md` | you or the mishmish | Checklist for scheduled check-ins (see §5). |
| `config.json` | you (`mishmish config`) | Brain, model, safety, heartbeat. Travels with the project. |
| `config.local.json` | the runtime | This computer only: Codex path, Telegram/Discord settings and pairing. Ignored by git. |
| `.gitignore` | `mishmish init` / `mishmish git` | Keeps `credentials.json`, `config.local.json`, `sessions/`, `inbox/` out of git. |
| `credentials.json` | `mishmish auth` / `setup` | API keys and bot tokens, `chmod 600`, git-ignored. |
| `sessions/*.json` | the runtime | One conversation per channel. |

### Travelling with the project (git)

`Workspace.save_config()` splits every update: `telegram`, `discord` and `codex.command` go to `config.local.json`,
everything else to `config.json`, and reads merge defaults → `config.json` → `config.local.json`. So the whole
`.mishmish/` folder can be committed except a short private list (`.mishmish/.gitignore`). `gitsetup.py` checks the result
with `git check-ignore --no-index` (so every rule counts, global excludes included), finds project `.gitignore` lines
that hide the folder, explains other blocking rules (`git check-ignore -v`), flags secrets that were already committed
(`git ls-files`), and applies fixes only after the user agrees. It never commits.

**Personal files.** `PRIVATE_PATTERNS` is ignored in every workspace and added to older ones when they load.
`PERSONAL_PATTERNS` (`USER.md`, `PREFERENCES.md`, `memory/`) is ignored only in new ones: an older workspace may have them in
git, and ignoring a tracked file does nothing. `privacy.py` reports them, copies what the owner picks to `private/` (checked,
all or nothing, with a backup), and switches over only on a second command. `private/moved.json` records it, and
`Workspace.personal_path()` is the one place that says which copy is read, so a note is never read twice. It never
edits the old file or runs a git command that changes anything.

*Reading and writing are separate questions.* New text about the owner goes where `privacy.place()` says. It asks git each time,
with `ls-files` as well as `check-ignore`, because an ignored file that is tracked still shows its changes. The usual file is used
if it is ignored and untracked, else `private/added/NAME`, checked the same way. If neither is private, or git can't say, it raises
`NotPrivate` and nothing is written. Without a repository, the rules in `.mishmish/.gitignore` decide. Once an added part exists it
keeps getting the new text. `Workspace.personal_parts()` reads both, without paragraphs or list items the second only repeats;
`learning.preferences()` merges them by trait, and forgetting an old trait leaves a `(forgotten)` line in the new part.

| Who writes | How it is kept private |
|---|---|
| `new_chat`, learning, history review, legume notes, new notes on the dashboard | `privacy.place` |
| private lessons, history suggestions | `privacy.keep_here` |
| `write_file`, `edit_file` | refused for a personal file that isn't private, with the right path (`refuse_old_place`) |
| Claude Code, Codex and the shell | `privacy.Watch` around each turn: new lines move to the added part, the file goes back, a backup stays |

`Watch` compares with the last commit, so a pull or a checkout is left alone. It can't undo a commit, or what is staged: it says so.

### Who may do what (`policy.py`, `owner.py`)

`policy.tool()` answers allow, ask or deny for one tool call and `policy.work()` for one operation on tracked work (list,
status, start, resume, stop, steer, approve). Both combine the project profile, the safety mode, the channel and who is asking.
`safety.check()`, the approval bridge and `WorkService` all go through them, and a yes is decided on again before it's used:
`policy.Grant` ties it to one project, task, attempt, action and time. In tracked work the attempt is the run's number, and
`policy.attempt_over` voids the yes if that run has ended. Elsewhere the task is empty and the attempt is the turn.

A chat account is the owner only once linked on this computer (`owner.accounts` in `config.local.json`): by the pairing code or
`mishmish owner`. Any other conversation is *shared*: only `policy.SHARED_TOOLS` (a new tool stays out until it is added there),
no shell, nothing outside the project, no private places or key files, no writing to the mishmish's own folder or to files that
programs or brains follow by themselves (`policy._steers`, which includes every file learning.py takes preferences from), web pages only
from the public internet (`net.open_public`), no "always allow" rules, nothing saved to memory, nothing personal in the prompt, and only brains whose own tools can be switched off (`policy.brain`). Local interfaces are the owner.

**One conversation, one audience.** Each session file records who can read it (`meta.access`: `owner` or `shared`). Before a
turn, `Agent._open_conversation` compares that with now. If it changed, the conversation moves to History unchanged, with its
access, and an empty one starts, so no provider thread, stored message, handoff note, proposal or file of requests crosses over.
A record that doesn't say counts as the owner's. `recall_chats` in a shared conversation finds only its own chats saved as
`shared`. If access changes while a turn runs, nothing more goes
to a brain, tools are refused and the reply is withheld. Learning skips conversations guests wrote in,
and chat-app records that don't say.

**Work asked for earlier.** `policy.rights()` names everything a conversation may do (owner, safety mode, profile, always-allow
rules, safe commands, reach, Codex sandbox) as a set, so "no more than then" is a subset test and what can't be compared counts as
more. Each queued request keeps the set it was asked with. `legume.held()` says why one can't run by itself: its place may do more
or is read by others by now, it wasn't the owner's then, it was cut off partway, or it is older and doesn't say. Those wait for
`legume.adopt()`, which only the owner can call and which gives them the rights of the place where it is called. In a turn of
theirs the owner is asked about their own requests only. `finish_queue` runs the rest under `policy.at_most()`: the limit stays
on the thread through `set_turn`, reaches the approval bridge and the MCP process, and is checked before every brain step and tool, so
a link or setting read after the first check ends the turn instead of widening it. The conversation strategy's execution
context is `deferred.acting_for()`: each turn carries one request's task and attempt, so one reply can complete only one of
them, both in `finish_queue` and in a turn the owner approved (the rest are asked about one per message). After an exception,
or a brain running out after it acted, the request is marked interrupted and is never retried by itself. Deferred requests and their claims are
tasks in the project SQLite database (strategy `turn`: a chat turn carries them out, so no delegate worker claims them, and
`/delegate` doesn't list them). Each claim is an attempt in `runs`. A request is retired only when a real brain answers or the owner clears it. The
upgrade imports `queue.jsonl` in a single transaction, keeps the original file, and holds imported requests for review.
Stop any older instance that still writes the file before upgrading.

**Tracked work.** `WorkService` authorizes each request and `WorkRunner` can execute it without an Agent. The task and its
worker attempts have separate records. `tasks.TRANSITIONS` lists where each state may go, and `Tasks._transition` is the only
writer: it checks the move and the attempt number and records the ordered event in the same transaction, so an older attempt
changes nothing.

**Work nobody is chatting about.** `WorkRequest.scheduled` has the origin `scheduled`, no conversation and no chat account.
It is the owner's, may only start, resume and read, is refused from a brain's process, and is never looser than unattended
work. Missions run their tasks with it, and `serve` goes on with one through it.

**Notices.** A pending approval is also sent to each private chat linked to the owner (`notices.py`), once per account, after
the link and the request are checked again. The answer comes back as `/delegate approve`, through the usual checks.

**Uncertain actions.** A worker reporting success doesn't settle what couldn't be observed (a shell, an opaque provider
tool). A completed task stands, but retrying one needs the owner to review those first. Stop, checkpoint notes
and one-time approvals use task and attempt IDs. The worker acknowledges a stop after it stops. Approval consumption checks
the exact action, expiry, live permissions and attempt in the same transaction.

**Done means checked.** The worker's report, the check result and the owner's acceptance are stored apart. `verify.py` runs
the commands attached at creation in the task's checkout after the worker returns, and the task is completed only if they
pass. Each result carries a fingerprint of that checkout (base, tracked diff and unignored new files), compared again on
every read, so a later edit makes it stale. A round of checks that changes the files is run once more, and a check that
still rewrites them fails. Nothing a brain or helper starts can attach a check, accept, re-check, approve, steer or clear a recovery review. A check is the owner's command and runs with their rights: `/permissions` denials
still apply and provider keys are left out of its environment, but the code it runs is the worker's. Accepting a checked
result is refused unless the files still match the revision the checks saw; with no check, it binds to the files as they are.

**Missions.** `missions.py` saves a plan: an objective, success criteria, tasks and what each waits for, allowed actions, a
budget, a deadline with its UTC offset, and reasons to stop. Missing fields, unknown fields and circles are refused. The tasks
stay inside the plan until they start, so `/delegate` can't pick one up early. Every edit is a new revision that is never
changed, and an approval belongs to one revision and to the permissions its preview showed (`token`). A brain may draft a
plan without checks, but only the owner adds checks or approves it. Approving a version again never loosens its permissions. Publishing is never an allowed
action: it is a `decision` task, which no worker gets.

`mission_runner.py` carries out an approved one. A step becomes an ordinary tracked task the first time it can start, under the
request key `mission:ID:STEP` plus the latest attempt it builds on, so a crash can't create it twice. When a task is done again,
`Tasks.claim` also takes whatever was made or decided from its earlier result out of the mission (`redo_later`), so those are
done, or asked, again. The earlier tasks stay in the store, and `budgets.py` still counts them by their request key. One process at a time holds the mission (`missions.runner`).
Ready tasks go in the order of the plan, each at most once per run: only the owner resuming is a retry. A failure blocks what
depends on it, and the reason is worked out from the tasks on each read. A pause lets the current task finish, a stop ends it,
and `Tasks.claim` checks both in the transaction that starts an attempt. After a restart, a mission waits for a worker that is
still alive, and uncertain actions need the owner's review like those of any task. Attempts use the `scheduled` origin and
the approved ceiling. A started plan can't be edited.

A task starts from the results before it. `snapshot` commits a finished checkout through a separate index, on no branch, and
`combined` merges several in a temporary worktree. A conflict, or files that changed since their check, blocks the task. A
review that follows changes reads a copy that has them; any other review reads the project folder. Ignored files aren't passed on.

**Budgets.** `budgets.py` keeps no counter: a mission's attempts (`runs`) are the account, so a change of brain, a restart or
`/delegate resume` on one of its tasks can't start the count again. `Tasks.claim` refuses an attempt (`LimitReached`) in the
transaction that would start it. While one runs, `Tasks.overrun` ends it when the minutes or the deadline are reached. It is
then `paused`, its partial changes stay, and actions with an unknown outcome need your review first. An attempt counts from
its claim, and is given back if no worker was started. Time is settled when the attempt ends, checks included, or up to its last sign
of life (`seen_at`) after a crash. Checking a result again counts for nothing.

A limit on `usage` is optional. It is in percentage points of each account's longest limit, read before and after an attempt
(`usage.points_used`) and added up across brains. It includes whatever else used that account meanwhile, and it can't
interrupt an attempt, so one can go past it. It isn't a cap on money, and no such cap is offered. When an account reports nothing, or an
attempt couldn't be measured, the mission pauses rather than guess. `Missions.extend` is the only way past a limit: the owner
adds to it, and the approved plan stays unchanged. Extending usage also accepts the attempts whose usage is unknown so far.

**Showing missions.** `mission_view.overview` works out the facts each time from the tasks: what is verified, skipped or blocked, the
waiting approvals, the allowance and one next step. A finished mission reads "needs your review" until each result is checked or
accepted, and one whose result fails a later check is blocked again, so it can be resumed. Every interface shows these, as text (`text`) or on the Work page. `Missions`
checks who is asking before any lookup, so a group gets the same refusal whether a mission exists or not. `Agent.mission_command`
runs one in the conversation that asked, where Stop or Ctrl-C stops the mission, not only its current task. `draft_mission` lets a
brain write a plan. It refuses checks itself, because some brains run in the owner's process, where nothing else marks them.

**What it learns by itself.** `experience.record_learned` (looking back, `record_lesson`, closing a chat, project docs) saves to the
ignored `experience/private/` with `review: pending`. Such a lesson is recalled for the owner as an unreviewed hint. It stays out
of shared conversations, git, the hive, exports, skills and helper briefs until `experience.review`. `experience.record` is for
what the owner wrote or chose. Facts saved by `new_chat` go to `USER.md`, never by themselves to `MEMORY.md`, which travels.

### What it knows (`knowledge.py`)

Markdown stays the source. `knowledge.catalog` reads it each time and splits it into items with an id, a view, an author, an
origin and dates. There is no index: nothing measured so far calls for one. `private/knowledge.json` records what the owner
approved, as a hash of the exact text, so an edit by anyone else needs a new look.

- **Trust and visibility are separate.** `trust` says the owner checked it. `promote` also lets others read it. Missing or
  contradictory marks mean owner only. A new source must declare a visibility, or loading it fails.
- **A brain proposes.** `knowledge.Guard` runs around each turn. What a brain writes in a portable file or a skill is moved to
  `private/proposed/`. The file tools refuse the records, and the commands refuse to run from inside a turn.
- **Forgetting sticks.** The hash of a rejected item stays in `private/`, so look-backs, history review and imports skip it.
- **Discovery** (`discovery.py`) reads file names, manifests and docs, without a brain. It proposes `PROJECT.md` and
  `DECISIONS.md` as a diff. Each line names its source, and lines the owner edited are kept.

The commands, `/knowledge` and the Knowledge page call the same functions.

### Prompt assembly

On **every step** of every turn, `Workspace.system_prompt()` asks `context.py` for the prompt. It is the only assembly path:
main brains, step-by-step brains, Legume mode, helpers, look-backs and tracked workers all get their knowledge there.

1. **Who reads it.** An `Audience` (project, person, conversation access) is required. Without one, nothing personal is given.
2. **Filter first.** `gather` drops what this audience may not read before anything is ranked, counted, cut or compared, so a
   hidden item can't show in results or in diagnostics.
3. **Then fit.** Identity and operating files always go in. Facts, notes and skills share `context.max_chars` (60,000). What is
   left out is named to the owner by `/knowledge context`, without its text.
4. **Check again.** The audience is checked once more just before sending. If access changed, nothing is sent.

Order: a short fixed preamble, the workspace files (`AGENTS`, `SOUL`, `IDENTITY`, `USER`, `TOOLS`, `PROJECT`, `DECISIONS`, `MEMORY`,
`HEARTBEAT`, `BOOTSTRAP`), daily notes, skills, then a `<runtime>` block: paths, OS, date, channel, and how to call its own CLI.

Because it's rebuilt each step, when the mishmish edits `MEMORY.md` mid-task, the very next step already sees it.
The fixed order keeps the prompt prefix stable, which keeps prompt caching effective.

## 2. The agent loop

`Agent.run(text, session_id, channel)` runs one user message to completion:

```mermaid
sequenceDiagram
    participant C as Channel (terminal / Telegram / Discord)
    participant A as Agent
    participant S as sessions/<id>.json
    participant B as Brain (provider)
    participant T as Tools

    C->>A: run("fix the tests", "telegram-42")
    A->>S: load history (repair if a turn was interrupted)
    loop until the brain stops calling tools (max_steps)
        A->>B: system prompt + history + tool specs
        B-->>A: text and/or tool calls
        A->>S: save
        A->>T: run each tool call
        T-->>A: results (errors are results too, never exceptions)
        A->>S: save
    end
    A-->>C: final reply (+ events along the way for the spinner / status)
```

- **History is append-only and provider-native.** Claude's history keeps its exact content blocks (thinking,
  compaction) because they must be sent back unchanged; switching provider starts a fresh session.
- **Crash-safe:** history is saved after every step. If a turn dies mid-tool-call, `repair()` appends
  "interrupted" results so the next request is valid, without rewriting earlier turns.
- **Events** (`text`, `tool_call`, `tool_result`) stream to the channel, which turns them into the flower spinner
  in the terminal or the live status message in chats.
- One lock per session: two channels can work in parallel, but one chat is processed in order.

## 3. Brains (providers)

| Provider | Class | Notes |
|---|---|---|
| `anthropic` | `AnthropicProvider` | Streaming Messages API, adaptive thinking, `effort`, prompt caching, server-side compaction, server-side refusal fallback. Auth: API key or the `ant auth login` OAuth profile (`Anthropic(profile=…)`). |
| `openai` | `OpenAIProvider` | Chat Completions with function tools. `base_url` makes it work with any OpenAI-compatible server (Ollama, vLLM…). Long histories are trimmed at user-message boundaries. |
| `codex` | `CodexBackend` | ChatGPT sign-in. Drives the official Codex CLI, see below. |
| `claude_code` | `ClaudeCodeBackend` | Claude subscription. Drives the official Claude Code CLI, see below. |

Step-based providers implement `add_user_message`, `step`, `add_tool_results` and `pending_tool_calls`. Turn-based
backends (Codex) implement `run_turn` instead, and the agent hands them the whole turn.

### The Codex bridge (ChatGPT sign-in)

ChatGPT accounts can only be used through OpenAI's own clients, so the mishmish **drives the Codex CLI** rather than
calling an API itself:

```
mishmish ──▶ codex exec --json -C <cwd> -c developer_instructions="<mishmish system prompt>"
                     -c mcp_servers.mishmish.command=python -m mishmish mcp
                     [resume <thread_id>] -
        ◀── JSONL events: thread.started · item.started/completed · turn.completed
```

- The mishmish's whole system prompt (soul, memory, runtime) goes in as `developer_instructions` on every run.
- Each mishmish session maps to one Codex thread (`resume <thread_id>`).
- Codex brings its own shell and file tools. The mishmish-only tools (`notify`, `setup_channel`, `channel_status`)
  are served to it by a tiny stdio **MCP server** (`mishmish mcp`). That server asks for secrets on `/dev/tty`,
  because its stdin/stdout carry the protocol.
- Login tokens stay inside Codex. `installer.py` can install Codex (official installer → Homebrew → npm), always
  asking first.

### The Claude Code bridge (Claude subscription)

`ClaudeCodeBackend` mirrors the Codex bridge: one `claude -p --output-format stream-json` run per message, one session per
mishmish session, and the mishmish-only tools over MCP. Three things differ, because a `-p` run loads a project's hooks and
`.mcp.json` with no trust prompt:

- **Lockdown:** `--setting-sources "" --strict-mcp-config --disable-slash-commands`. `mishmish brain doctor --prove` runs the real
  program against a malicious fixture. Versions older than the proven one disable this brain, and newer ones warn.
- **No surprise billing:** `ANTHROPIC_API_KEY` and friends are removed from the child, because they'd beat the subscription.
- **Permissions:** `strict` is `dontAsk` with read-only tools. `careful` is `acceptEdits`; an unapproved shell command goes to mishmish's MCP `approve` tool (`--permission-prompt-tool`), which asks you in the terminal and refuses where nobody can answer (Telegram and Discord don't reach it yet).
  `free` adds shell and web. `--dangerously-skip-permissions` is never used.

Usage comes from its `rate_limit_event`, which is undocumented, so it's parsed as tolerantly as Codex's logs.

### Surviving a brain running out

`Agent.run` asks `Router.choose` for a brain, runs it, and on any exception classifies it (`failures.py`) and asks again:

```mermaid
flowchart LR
    pick["Router.choose<br/>chain + switch mode + usage"] --> run["run the turn"]
    run -- ok --> done["reply"]
    run -- failure --> kind{"failure kind"}
    kind -- "overloaded, network, unknown<br/>(and nothing done yet)" --> run
    kind -- "limit, auth, billing, model_missing,<br/>or retries used up" --> cool["cool down, say so"] --> pick
    pick -- nothing can think --> floor["plain status reply"]
```

- **Session files** keep each brain's native history side by side (`{"brains": {"codex": {...}, "anthropic": {...}}}`), and
  older single-provider files load as that brain's. History is still never translated between brains: the next brain gets a
  size-limited note built from the neutral `sessions/<id>.log.jsonl` instead.
- **Settings** live in the `brains` section of `config.local.json`, which a project's `config.json` can't reach. Limits belong
  to accounts rather than projects, so consent, cooldowns, usage and spend live in `~/.mishmish-brains/state.json`.
- **Usage** is only ever read from what a brain already reported, so checking it spends nothing. Codex's logs are
  undocumented, so anything unfamiliar means "unknown", never a crash.

### Delegating a job

A `propose_delegation` tool only leaves a note. When the brain's turn ends, `Agent` asks through the channel's normal approver,
in the parent process. That single route is needed because a Codex MCP process can only ask on a terminal, tool calls time out
at 600 seconds while coding jobs run longer, and the helper shouldn't run inside the calling brain's sandbox.

```mermaid
flowchart LR
    tool["propose_delegation<br/>(or /delegate)"] --> ask{"owner says yes?<br/>/delegate counts as yes"}
    ask -- no --> stop["no job runs"]
    ask -- yes --> brief["brief: task + lessons + skills"]
    brief --> helper["helper: Codex or Claude Code,<br/>strong model, in the project"]
    helper --> learn["save its 'what I learned':<br/>private, no model call"]
    learn --> main["main brain gets the report<br/>as its next turn"]
```

**Tracked work** (`/delegate`, `mishmish work`, the dashboard's Work page) goes through one path. Each interface builds a
`WorkRequest` saying which project, channel and conversation it comes from and whether only the owner can read the answer.
Those come from the connection, never from what was typed or posted. `WorkService` refuses before it looks anything up, so a
group learns nothing from a task ID, and returns facts that each interface words its own way. `accept` records the work and
`Agent.run_accepted` runs it, so the dashboard can answer with a task ID at once. A delivery ID (a bot's message ID, or one the
page makes per submission) makes a repeated request return the first task. `Tasks.claim` is what guarantees one worker at a
time, across processes. The dashboard's job IDs only follow progress on the page and are forgotten on restart. Its
`/api/tasks` are chores like signing in and aren't work. `POST /api/delegate` is still one-off.

`MISHMISH_HELPER` marks the helper's whole process tree: its MCP server only offers read-only tools, and the `mishmish` command
refuses to do anything but help, so a helper's shell can't delegate, share or change settings.

## 4. Channels

| Channel | How it receives | Session id |
|---|---|---|
| Terminal | `prompt_toolkit` writing area, with output printed above it (`input()` when piped) | `terminal` |
| Telegram | long polling `getUpdates` (no public URL needed), stdlib HTTP only | `telegram-<chat id>` |
| Discord | `discord.py` gateway client | `discord-<channel id>` |
| Python | `Mishmish.ask()` | `api` (or your own) |

`ChannelManager` runs Telegram and Discord in background threads next to the terminal REPL (`mishmish chat`) or on
their own (`mishmish serve`). Channels the mishmish enables during a conversation, even from the Codex MCP process,
start right after that turn.

`mishmish serve` has nobody watching a chat box, so it sets `agent.watcher` to an `ActivityLog` (`activity.py`), which
prints one line per thing a turn does: who sent the message (not what it says), the brain and model, each tool, and how it
ended. Replies, commands and tool errors do appear, and can repeat a message. Each line is short and hides what looks like a
secret (best effort), because a server's output often ends up in a log file. When stdout isn't a live terminal, commands
show only the program and, for a fixed list of programs, the subcommand, because no pattern can recognise every secret. A
watcher that fails can't affect the turn. Other ways of running leave `watcher` unset.

It also shows a status line with everything on (`SERVE_ITEMS`), using the chat's `StatusBar`. In a terminal, `StatusScreen`
stands in for stdout, so whatever any thread prints lands above the line. When output goes to a file, one status line is
printed after each turn instead.

### Voice messages

Speech becomes text before the brain sees it, so every brain gets it the same way: `(voice message, transcribed) …`, with
the saved file's path after it. Telegram (`voice`, `audio`, `video_note`) and Discord (`audio/*` attachments) transcribe
by themselves and post `🎙 I heard: «…»` first; the terminal's `/voice` records until Enter. Brains can transcribe any
other file with the `transcribe_audio` tool (it asks first in careful mode only while voice isn't set up yet), and look
after voice with `manage_voice` (status, setup, remove_models, remove_all, set). `voice.approval_reason` says what each
action would do: status needs no OK, and the rest ask in careful and strict, because they reach every project.

```
voice.py (in mishmish) ──▶ ~/.mishmish-voice/env/python -I voice_worker.py transcribe FILE --model small --device cpu …
                      ◀── JSON lines: loading · fallback · text | error
```

- **Its own Python.** faster-whisper, CTranslate2, PyAV and sounddevice are big and native, so they live in
  `~/.mishmish-voice/env` (made with `uv`, or `venv` + `pip`), not in mishmish's own install: `mishmish update` can't
  remove them, and mishmish stays light without them. Models are cached in `~/.mishmish-voice/models`, shared by every project.
- **Picked for the device** (`voice.choose`, a pure function): an NVIDIA card (seen by `nvidia-smi`) with 5 GB gets
  `large-v3-turbo` in float16, 2–5 GB gets `small`, a processor with 8+ cores `small` in int8, anything else `base`. A card
  adds the cuBLAS/cuDNN wheels, whose folders go on `PATH` / `LD_LIBRARY_PATH` for the worker. If they won't install,
  or the card fails while loading or transcribing, it falls back to the processor and remembers (`gpu_failed`).
- **The first time** it says what it downloads, how big, and the alternatives (a smaller model, OpenAI's
  `gpt-4o-mini-transcribe` with the API key, or off). `ready.json` lists the models that have worked, so later messages say nothing.
- **Codex's time limit:** Codex waits `TOOL_TIMEOUT` (600 s) for a mishmish tool. When its event stream shows
  `manage_voice setup` or a first `transcribe_audio` starting, `CodexBackend` runs a `voice.DownloadWatch` in the mishmish
  process (the tool's own MCP process has no way to reach the chat): it compares how fast `~/.mishmish-voice` grows with
  how big it should end up, and if that won't finish in time, says so once as a `brain` event, which every channel shows.
  Downloads resume, so `mishmish voice setup` finishes what was started. In-process brains have no such limit.
- **Freeing the space:** `voice.remove("models"|"all")` deletes only what voice made: `models--*` folders, `.locks`,
  `CACHEDIR.TAG` and `ready.json` in `models/`, and `env/` only if it holds a `pyvenv.cfg`, so a `$MISHMISH_VOICE_HOME` pointing at a shared
  folder can't lose anything else. The marker goes first, so a half-deleted environment never counts as ready. Settings stay.
- Settings (`settings.json`) are per computer, like the downloads: `/voice …` in any chat, `mishmish voice …` in any
  folder (no project needed; stdout carries only the text, for other programs), or the dashboard's Voice card.

### Setup and pairing

1. `setup_channel` (a tool the mishmish calls during onboarding) or `mishmish setup …` validates the token with the
   platform (`getMe` / `users/@me`), stores it in `credentials.json` and enables the channel.
2. In the terminal the token is read from a **hidden prompt** (`getpass`), so it never enters the conversation.
3. With `pairing` on and no allowed users yet, the bot answers nobody. It prints a **one-time pairing code** in the
   terminal (and on the dashboard; `pairing.py`). Whoever sends that code in a private message becomes its only allowed
   user (`allowed_user_ids`). The code lives in memory, works once, expires after 10 minutes and is replaced after 5
   wrong guesses. Everyone else is ignored.

## 5. The heartbeat

`heartbeat.py` lets the mishmish act without being asked:

```mermaid
flowchart LR
    tick["⏱ every N minutes"] --> on{"on, inside active hours,<br/>HEARTBEAT.md has checks?"}
    on -- no --> skip["skip: no model call"]
    on -- yes --> run["agent.run(heartbeat prompt)<br/>session 'heartbeat', fresh each beat"]
    run --> ok{"reply == HEARTBEAT_OK?"}
    ok -- yes --> quiet["healthy: stay quiet"]
    ok -- something else --> alert["unhealthy: terminal + Telegram + Discord webhook"]
    ok -- "nothing, no brain, a blocked tool, out of time" --> unknown["unknown: said once, never a pass"]
```

- **Checklist:** `HEARTBEAT.md` (comments and headings ignored). It's also in the system prompt, so in normal chats
  the mishmish knows its checks and edits them when asked ("keep an eye on…").
- **Schedule:** `heartbeat.every_minutes` (minimum 1), `heartbeat.active_hours` (`"08:00-22:00"`, overnight ranges
  wrap, `""` = all day), in `heartbeat.timezone` or this computer's. When the clocks change, a skipped time happens as much later
  as they moved, and a repeated one happens once (`schedule.py`).
- **Contract:** the mishmish replies exactly `HEARTBEAT_OK` when nothing needs attention, with at most formatting or a full stop around
  it. Any other word makes it an alert, also after the token. No answer is not a pass.
- **State:** `watches.py` keeps the last try, last confirmed result, last success, reason and evidence apart, in the private
  task store. Only a healthy result moves the last success, and only a confirmed one keeps a check from becoming overdue.
- **When it is due:** `watch_state.next_due` is written when you approve or resume a check, and after any change to the heartbeat
  settings (`Workspace.save_config` calls `Watches.heartbeat_changed`), so it is made up for even if nothing ran in between. `due_at` is
  the one answer to "when", for the scheduler and everything you see. `unmet` is the first due time without a confirmed result yet:
  `overdue` goes by it, so trying, or being cut off, doesn't hide that a check is late.
- **How it starts:** `Watches.begin` is the only way, by hand or on schedule. In one transaction it looks at the lease, the approval,
  the due time and the answers of the last 24 hours, and writes the attempt down. One made by hand also answers what is due.
- **Checks that overlap:** they aren't held back, since one made by hand can wait hours for your answer. They count in the order they
  started, which is that of `watch_runs.id`. `Watches.finish` looks for newer ones that are done in its own transaction: an older
  result then stays in the history, and only adds to the count of failures in a row or, if the newer ones found nothing out, still counts
  as the last confirmed one (`Watches._late`). This also goes for one that is closed as cut off after a restart.
- **What wasn't made:** a run or note counts the due times that were `missed` (nothing could make them) apart from those `ignored`
  (the daily limit, an empty list). `Schedule.passed` counts them exactly, a day at a time. The latest 200 runs, the latest 200
  that tell of such times, and everything of the last two days are kept. `missed_from`/`missed_to` and `ignored_from`/`occurrence` are
  due times, `started_at` and `ended_at` are when it was handled. `not_made_text` puts them in words for `/watch` and the Work page, and
  says so when an older version didn't note one. In the hour that comes twice, a shown time also has its offset (`Zone.text`).
- **Delivery:** `notices.py` writes a message down for each recipient in the transaction that records the result, then sends it.
  A retry goes only to those it didn't reach, for a day. Just before each send it checks that the recipient may still get it,
  and that `watch_state.message` still names this message: if not, a newer result took its place, and it is `dropped` with the reason.
  What a check-in had to say in its own words is always sent. A message waits while an earlier one about the same check is on its way.
  A crash during a send can repeat that one message. Approval requests use the same path, to your linked private chats only.
- **Checks of your own:** `checks.py` allows three kinds. `file` and `tests` read one file inside the project and use no brain;
  `ask` is one unattended turn, with a limit on minutes and on answers in 24 hours. A definition is never changed, so an ID
  always stands for what the owner approved. A brain can draft one (`draft_watch`), and never approve, pause or switch one off.
  You are told once when a check starts failing and once when it recovers (`Watches._to_say`).
- **One runtime:** the terminal, dashboard and `serve` each start a `Runtime`. `work_leases` lets one process make the checks
  and one (always a `serve`) go on with missions. It is replaced at once when its process ended, or after 45 seconds without
  a sign of life, counted on a clock that ignores the time of day. `Watches.begin` reads the lease again in the transaction
  that records the run, and one due time has one run at most, so a process that wakes up late can't make a check twice.
  `MissionRunner.may_continue` decides if a mission may go on: it was cut off, or a quota that refused it is back.
  If its limits ran out meanwhile, it is only recorded as blocked and told once: no attempt starts.
- **Inspect and stop it:** `/watch` and the Work page say which open Mishmish makes the checks (`watches.working`), what is
  overdue and what was missed. Close that window to stop it: nothing is installed that starts with the computer. A sleeping
  computer checks nothing, so for watching around the clock run `serve` on one that stays awake.
- **Mission messages:** `MissionRunner._leave` writes one message to the owner in the transaction that ends the run, with a key
  made from where the mission stands, so the same standstill is told once.
- **Cost control:** no checks, outside hours or switched off means no model call. `fresh_session` (default on) keeps
  each beat's context small; continuity comes from the daily note, where the mishmish logs what it checked and alerted.
- **Where it runs:** a daemon thread (`Runtime`) inside `mishmish chat`, `mishmish serve`, and the dashboard with `--channels` or "Make them here"; `mishmish heartbeat --now`
  and `/heartbeat` run a single beat on demand.

## 6. The garden layer

`garden.py` holds everything about the look, so channels stay simple:

- `PALETTE`: Ink, Petal White, Sky, Marigold, Sunflower, Poppy, Leaf, rendered as truecolor ANSI (`NO_COLOR` respected).
- `PUNS` per mood (waking, working, done, oops, idle) and `TOOL_VERBS` (bash → "digging in the soil"…).
- `Spinner`: a thread-safe animated status line; `print_above()` prints tool lines without garbling it.
  No animation on non-TTY output.
- `ChatStatus`: a live chat message (send → throttled edits → delete) used by Telegram and Discord.
- `docs/logo-animated.svg` and `docs/banner.svg`: the animated logo, pure SVG + CSS (respects reduced motion).

## 7. Security model

### Local project profiles

`permissions.py` resolves the local profile before a provider starts. The assistant folder owns
identity, memory, sessions and machine settings. Its parent is the working directory for project
tools in the three named profiles. Legacy retains provider-specific directory settings.
Only the machine-local safety section can select a profile. Strict and read-only limits take priority.

- The CLI, terminal and dashboard change local permissions without a model call. Changing profiles
  starts a fresh provider thread with the existing conversation handoff. Remote channels keep their
  existing rules. Explicit task workers retain their isolated checkout.
- API providers call `ToolBox.run` directly. Managed Codex and Claude Code runs use read-only native
  tools and reach the same toolbox over Mishmish MCP. The approval bridge sends one-time requests
  back to the active chat. A missing approver cannot grant permission.
- Project tools normalize paths before checking and executing. The profile decides whether to allow,
  deny or request approval before legacy rules can apply. Developer trusts common build, test and
  Git commands. Autonomous adds standard installs. These commands execute project code with host
  privileges, including scripts and hooks. A profile cannot contain arbitrary code.
- `local_controls.py` recognizes explicit local requests before steering or model dispatch.
  Only the direct user message is parsed. Handoff notes, tool results, remote prose and background
  prompts cannot invoke this path. Busy chats reject switches before they can become steering notes.
- `brain_cli.select_project_account` validates eligibility and updates the account, project preference
  and fallback order together. It checks the resolved first entry and restores the old settings if
  verification fails. The local picker, chat, quota ranking and launch recovery share this operation.
  Launch recovery skips stale readings, blocked accounts and unverified logins.
- A selection alone ends in the controller. An attached task pins the router to the requested entry,
  uses the handoff log and emits normal progress events. Later turns use ordinary failover.

### Legacy settings and other tools

- In Legacy, relative paths resolve inside the assistant folder by default. Shell commands run
  with the user's permissions unless a provider sandbox limits them.
- **Ask before acting** (`safety.py`) gates every tool call in `ToolBox.run`:

  ```mermaid
  flowchart LR
      call["tool call"] --> mode{"mode for this channel"}
      mode -- free --> run["run it"]
      mode -- careful / strict --> risky{"risky? (or not reading, in strict)"}
      risky -- no --> run
      risky -- yes --> rule{"an 'always' rule matches?"}
      rule -- yes --> run
      rule -- no --> ask["channel approver:<br/>terminal prompt · Telegram/Discord buttons"]
      ask -- allow / always --> run
      ask -- deny / timeout / nobody --> refuse["refusal returned to the model:<br/>'don't retry, explain or ask'"]
  ```

  The approver travels with the turn (`agent.run(..., approver=…)` → a thread-local), so each channel answers its own
  requests: the terminal prompts (pausing the spinner), Telegram sends an inline keyboard and waits for the
  `callback_query`, Discord sends a `discord.ui.View`. Only the person who asked (or an allowed user) can answer.
  Heartbeats pass no approver, so risky steps are refused with "nobody can approve". Shell commands with operators
  (`; & | > < $( \``) never match the safe list or a rule. For Codex, the mode maps to Codex's `--sandbox`, and the
  MCP server asks on `/dev/tty`.
- Who can talk to it is controlled by pairing / `allowed_user_ids` per channel.
- Credentials live in `credentials.json` (`chmod 600`, git-ignored) or environment variables. Sign-in tokens for
  Claude (`ant`) and ChatGPT (`codex`) never touch the mishmish's files.
- Content from the web, files and chats is untrusted; any agent can be prompt-injected. Run mishmishes that face
  other people inside a VM or container.

## 8. Skills, experience and the dashboard

- **Skills** (`skills.py`): `.mishmish/skills/<name>/SKILL.md` with `name:`/`description:` frontmatter. Only the index
  (name + description) goes into the system prompt, as a `<skills>` block after the workspace files (it changes
  rarely, so caching holds). `use_skill` returns the full text and the folder's file list. Lookup order: the mishmish's
  own skills, then the hive's `skills/`, then `builtin_skills/` (shipped with mishmish: read-only, and a skill of your own
  with the same name replaces it).
- **Experience** (`experience.py`): one Markdown file per lesson in `.mishmish/experience/`. `Agent.run` passes each
  user message through `auto_recall`, which keyword-scores lessons (title ×3, tags ×2, body ×1) and appends the best
  matches inside `<experience>` to the message, not the system prompt, so the cached prefix is untouched.
  Recall counts live in `experience/stats.json` (git-ignored, so commits don't churn) and earn nothing. XP and the level are
  computed on each read: accepted lessons, skills in use, lessons shared (each id once) and confirmed help (`evidence.confirmed`,
  at most 5 per lesson). `before` in the stats freezes what recalls had earned earlier. `growth` notes a level change and why.
- **Brain presets** (`presets.py`): `brains.resolve_chain` is `presets.arrange(usual_chain)`, so a preset filters and orders but never adds.
  Private is checked a second time where a brain is made (`presets.check` in `build_provider`, `delegate`, `learning`, `voice`), from the
  settings on disk. Chat records written meanwhile carry `private`, and `handoff.for_a_brain` keeps them from the next brain.
- **Brain record** (`brain_record.py`): judged attempts by program, model and kind of work, read-only. `tests/routing_evaluation.py` replays
  fixed tasks with each preset. A default may only change when it breaks nothing there and real work shows that it is better.
- **Skill growth** (`skill_growth.py`): `drafts` turns a reviewed lesson with 3 confirmed pieces of work into a proposal made of the
  lesson's words and your own check commands, never a worker's words. `accept` needs the code of the exact text. Approved
  texts are kept in `private/skill-versions/`. Which of them you approved, what is off and your answers are under `skills` in the
  ledger (`private/knowledge.json`), so the turn guard protects them. `skills.usable` and `context.gather` leave out what is off.
- **Evidence** (`evidence.py`, tables `lesson_uses` and `lesson_verdicts` in the task store): a use is one exact text of a lesson or
  skill, followed in one attempt. The worker names it in its report, and only what its brief told it is accepted. The result is
  computed on each read from `work_checks` and the owner's acceptance, so it can't disagree with the task. `Book` reads it all
  once, `standing` adds it up: per piece of work, not per attempt. `judge` is the owner's word and only adds rows.
- **The hive** is a plain folder (`~/.mishmish-hive`, `experience.hive`, or `$MISHMISH_HIVE`) with `lessons/` and
  `skills/`. Recall searches it alongside the mishmish's own lessons. Sharing refuses private lessons and anything that
  matches a secret pattern.
- **Dashboard** (`dashboard.py`, `dashboard_data.py`, `dashboard_actions.py`): `ThreadingHTTPServer` on 127.0.0.1. Every API
  call needs the per-run token (`X-Mishmish-Token`), and unexpected `Host` headers are refused (DNS rebinding). Chat runs
  `Agent.run` in a thread on channel `dashboard`; the page polls for events, and approval requests wait in `Approvals` until
  a button is clicked (or the safety timeout passes). Slow non-chat work (sign-ins, updates, drills) runs as a task whose
  messages the page polls.
  - **It can do what the CLI does.** Actions call the same functions as the commands. `CLI_COVERAGE` maps every command,
    option and chat command to a route or a reason it has none, and `tests/test_dashboard_parity.py` fails when something
    new isn't mapped, or when no button on the page calls a route. **Adding a command? Add its button too.**
  - **It shows what's on disk.** `list_files` walks the workspace, so new files appear by themselves. The exceptions are
    secrets (`SECRET_RE`), `sessions/` (shown as Conversations) and `.git`. `file_path` is the one gate for reading and
    saving, and it resolves links first. Only notes can be edited.
  - **Conversations come from the fullest record.** Codex and Claude Code keep their own history and leave only a thread id,
    so `transcript` uses native messages when they cover every turn and the log in `handoff.py` otherwise.
  - **No terminal to start it.** `launcher.py` makes the Desktop icon, which runs `dashboard --pick`. With no project, the
    server runs with `ws=None` and only `/api/home*` works, until `projects.py` creates or opens one. The private link is
    never stored: a second double-click posts to `/reopen`, and the running server opens the page itself. On macOS the app
    exits straight after starting the server, because a running app would only be brought forward, and nothing would run.
  - **One room for each open project.** `Room` holds its brain, jobs, questions and checks. A page sends the identity of the
    project it shows (`X-Mishmish-Project`) and `DashboardApp.at` does the request there, or refuses it (409) when that folder
    holds another project by now. Threads start through `_begin`, so what comes late stays in the room it came from.
  - **It stays current.** The page polls `/api/live`, whose `stamp` changes when anything in the workspace does. Each request
    reloads the config, because another process may have changed it. Saving sends the version you opened, and a mismatch is
    refused (409). What the page can't see from here it says plainly: channels and the heartbeat report only what's running
    in this process.

## 9. Extending

- **A tool:** `mishmish.agent.toolbox.add(Tool(name, description, json_schema, handler))`; `handler(ws, args) -> str`.
- **A channel:** call `agent.run(text, session_id, channel, on_event)` from your adapter; use `garden.ChatStatus`
  for the live status message. See `channels/telegram_bot.py`, which is about 200 lines.
- **A brain:** implement the four step methods of `providers/base.py::Provider`, or `run_turn` for a turn-based
  backend, and register it in `providers/__init__.py`.
- **Puns:** add lines to `garden.PUNS` and `garden.TOOL_VERBS`.

Tests (`pytest`) use fake SDK clients, a fake Codex binary, and a fake Telegram API, so they need no network or keys.
