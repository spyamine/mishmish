# Brain survival: several brains, usage awareness and legume mode

Status: approved by the owner, 2026-11-03.

Labels used below: **(user)** means the owner decided it. **(my call)** means the designer chose it and the owner can overrule it. **(builder)** means it is left to whoever builds it.

## 1. Why

The owner was working with a mishmish running on Codex with a ChatGPT plan. The usage limit ran out mid-conversation. There was no warning, an error appeared, and mishmish was effectively dead until someone fixed it by hand.

Today one brain is fixed when the `Agent` is created. Any provider failure ends the turn with an error message. If the brain can't be built at startup, `make_provider` raises. Nothing reads usage, even though Codex writes it to its session logs.

People like the owner also hold several subscriptions (ChatGPT and Claude, sometimes several accounts of one). Today, moving between them means logging in again, often through an email code or link.

**The promise: mishmish never goes dead. Running out of usage costs it a brain, never its life, and you always know what it is running on.**

## 2. Goals

1. mishmish keeps answering when a brain runs out, loses its login, or fails. **(user)**
2. It warns before a brain runs out, where the data allows it. **(user)**
3. A user can set up several brains and accounts, and several accounts stay signed in at once. **(user)**
4. A small local model keeps basic things working: "legume mode". Setup recommends one that fits the computer. **(user)**
5. The model is chosen per brain and per kind of work. **(user)**
6. One program can hand coding work to another, based on the task and remaining usage, only with the owner's request or approval. **(user)**
7. `mishmish status` and `mishmish brain` show the current brain, model, usage and health. **(user)**
8. The owner chooses how switching behaves: `auto`, `ask` or `off`. **(user)**
9. Delegated work keeps building the project's experience and skills. **(user)**

## 3. Non-goals and anti-goals

Non-goals for this version:
- Choosing a model per message by guessing how hard the message is. **(my call)** A wrong guess silently burns usage or gives a weak answer.
- Dashboard pages for brains. **(my call)** `status` and `brain` come first.
- Translating native history between providers. `providers/base.py` deliberately never does this.

Anti-goals. This has failed if any of these happen, even if everything else works:
- **Reading the user's email to complete a login. (my call)** mishmish runs shell commands and reads outside content, so a malicious page could steer it into using a login link and expose every account.
- **Automatically hopping between accounts of the same vendor when one runs out. (my call, owner agreed to the alternative)** Anthropic's terms ban bypassing protective measures and its limits assume "ordinary, individual usage". The terms don't address this directly, but the risk of a ban falls on the user, and a ban is the opposite of survival. The same rule applies to ChatGPT accounts.
- mishmish reading, copying or storing vendor login tokens.
- A switch that happens silently. The user always learns which brain answered.
- A project's committed `config.json` choosing what gets executed, which account is used, or where data goes.
- Delegating work the owner didn't request or approve.

## 4. Vocabulary

- **Brain:** one way of thinking that mishmish can use. It combines a kind, an account or key, and models.
- **Kinds:** `codex`, `claude_code` (new), `anthropic` (API), `openai` (API), `ollama`.
- **Account:** one signed-in identity of a kind, kept in its own vendor config folder.
- **Chain:** the ordered list of brains to try.
- **Legume mode:** the restricted caretaker brain at the bottom of the chain.
- **Floor:** the plain status reply, with no model involved, when even legume mode can't run.

## 5. How it behaves

### 5.1 The chain

The default order is below. **(owner agreed)** The owner can reorder it with `mishmish brain order`.

1. The brain the user chose as main (Codex for this owner).
2. Claude Code, if installed and logged in.
3. API-key brains, only if added, each with a monthly spending cap.
4. An optional local worker: a bigger Ollama model, if the computer can run it.
5. Legume mode.
6. The floor.

On each new turn, mishmish uses the first brain in the chain that is healthy and not cooling down. Switches happen before a turn or after a failure, never in the middle of a healthy turn.

**Consent for backups (user):** the first time the new version runs on a computer, mishmish asks once whether each detected program, such as Claude Code, may be used as a backup. The answer applies to every project on that computer, and `mishmish brain block` excludes a project. Until it's answered, only legume mode and the floor act as backups, so nothing goes to an account the owner didn't choose.

**Each kind appears once in the chain, using its current account. (my call)** This makes the no-hopping rule structural: failover moves to another kind or to a local brain, for any failure, and never to another account of the same kind. Only the owner changes the current account. The Claude Code subscription and an Anthropic API key are separate kinds, as §5.1's default chain lists them.

### 5.2 What counts as out

Each brain turns its failures into one of these: `limit`, `auth`, `billing`, `overloaded`, `network`, `model_missing`, `unknown`.

| Failure | What happens **(my call)** |
| --- | --- |
| `limit` | Cool down until the reset time if known. Move to the next brain. |
| `auth` | Mark as needing login, tell the user, move to the next brain. |
| `billing` | Mark unavailable, tell the user, move to the next brain. |
| `model_missing` | Tell the user, move to the next brain. |
| `overloaded`, `network` | A few short retries, then move to the next brain. With no network, skip straight to local brains. |
| `unknown` | One retry, then move to the next brain, showing the real error to the user. |

Failure classification must never let an exception escape to the channel unless the floor itself fails.

### 5.3 Usage watching

- **Warn** at 80% and **switch before the next turn** at 95%. Both are configurable. **(my call)** Warn once per limit window, per account.
- **The 95% switch only happens if a real brain is next.** If only legume mode or the floor remains, mishmish keeps using the current brain until the real limit, warning clearly. Otherwise someone with only Codex could lose shell and edits for days with 5% of the plan unused. **(my call)**
- **Run-out forecast (user):** where a percentage and reset time exist, mishmish estimates from recent burn rate whether the brain will run out before the reset, and warns early: "At this pace, Codex runs out in 40 minutes and resets in 2 hours." A forecast warns, but only the thresholds and real failures cause a switch.
- **Codex:** usage was verified in `~/.codex/sessions/.../*.jsonl`. Token-count entries contain `rate_limits` with `primary` and `secondary` (`used_percent`, `window_minutes`, `resets_at`), `plan_type` and `rate_limit_reached_type`. This format is undocumented, so parse it tolerantly: anything missing or unfamiliar becomes "unknown", never a crash. Read it from the folder of the account in use. **(builder)** decides whether `codex app-server`, which is experimental, is better.
- **Claude Code:** the builder's test on 2026-11-03 (version 2.1.317, subscription login) found that `--output-format stream-json --verbose` emits an undocumented `rate_limit_event` with `rate_limit_info.unifiedWindows` (`five_hour` and `seven_day`, each with a 0-1 `utilization`, `resetsAt` and `status`). mishmish reads it on real turns and parses it tolerantly. Other signals are the `system/api_retry` event's `error` field (including `rate_limit`, `billing_error`, `authentication_failed`) and the estimated `total_cost_usd`. If the event is missing, this brain shows "usage unknown" and fails over only when it hits the limit.
- **API brains:** mishmish totals estimated spend per month and stops at the cap. Estimates can drift from the real bill, so setup also suggests setting a limit in the vendor's console.
- **Ollama:** check that the server is running, the model is present, and memory is available.

Checking usage must not spend usage. `status` and `brain` show the last known values and their age.

### 5.4 Going back

When a higher brain becomes available again, mishmish moves back on the next turn and says so. It uses the known reset time if there is one. Otherwise it tries again on a real turn after a cooldown, with no test calls just to check. **(my call)**

`mishmish brain use <name>` sets a preference, not a lock. If that brain fails, failover still happens and mishmish returns to it when it recovers. **(my call)**

### 5.5 Carrying the conversation across brains

A brain that just ran out can't summarize anything, so the handoff can't depend on it. **(my call)**

- Today `SessionStore` keeps one provider per session file, and saving under a new provider overwrites the old data. Change it so each session keeps separate state per brain, and read existing files without breaking them.
- Add a small brain-neutral log per session. It records each user message, final reply, the brain that answered and the tools used. Codex keeps its history inside its own thread, so this log is what makes a handoff possible.
- The next brain gets a size-limited handoff note built from that log, smaller for local brains. **(builder)** sets the sizes.
- **Last words (user):** at about 90% usage, where usage is known, the active brain writes a short note with its plan and progress, once per window, while it can still think. The handoff note includes it. A missing note never blocks a switch.
- If a turn failed midway, the note says that the previous brain may have partly finished, and to check before repeating anything. Failed turns can already have changed files or sent messages.
- A brain returning to a session resumes its own thread, plus a note covering what happened while it was away.

### 5.6 Telling the user

Every switch produces one short message on the channel in use, plus `send_notification` when it happens during a heartbeat or away from that channel. Example: "Codex is out until 23:40. Using Claude Code."

Add a new agent event kind for this. Channels currently ignore kinds they don't recognize, so each one needs to display it.

Replies from legume mode are clearly labeled, so nobody mistakes them for full capability.

### 5.7 Switch mode: auto, ask or off

The owner chooses how mishmish moves between brains with `mishmish brain mode auto|ask|off`. **(user)** The default is `ask`. **(my call)** The setting goes in `config.local.json`, so a project's committed config can't change it. **(my call)**

| Mode | While the brain still has usage | When the brain is really out |
| --- | --- | --- |
| `auto` | Warns, then switches at the 95% threshold under the §5.3 rules, and says so. | Moves to the next brain in the chain and says so. |
| `ask` | Warns, then proposes the switch at the 95% threshold. Stays on the current brain until the owner answers. | Falls back to legume mode, or the floor if legume mode can't run, and repeats the proposal. It never moves to another vendor without an answer. |
| `off` | Warns only. No proposals. | Gives only the floor reply. |

**(my call)** on the details below:
- All modes keep the warnings and the rule that no switch is silent.
- §5.1 consent still decides which programs can appear in the chain. `ask` adds a per-switch approval on top of it.
- `ask` needs a person. A heartbeat in `ask` mode stays on the current brain, then uses legume mode when that brain is out, and reports any check it can't do as skipped.
- `off` skips legume mode too, so the floor reply is what keeps channels and the process answering. Goal 1 is met only by that status reply in this mode.
- An `ask` approval covers that switch only. Going back under §5.4 happens without a new question, because it returns to the brain the owner already chose.

### 5.8 Cheaper model first

When usage is low and the active brain is on its strong model, mishmish first moves to its everyday model, before changing vendor. `auto` does this and says so, `ask` proposes it and `off` only warns. **(my call)** Because §9 already uses the everyday model for chat, this mainly helps when the owner has set chat to strong. **(builder)** tests whether changing model can keep the thread. It ships with per-brain models in Release 2.

## 6. Claude Code as a brain

Add a `ClaudeCodeBackend` with the same turn-based `run_turn` interface as `CodexBackend`: one `claude -p` run per message, a thread id kept per session, the system prompt rebuilt each run, and the mishmish-only tools provided over MCP.

- **Rules, as read on 2026-11-02:** Anthropic's docs describe `claude -p` for scripts and allow products to run Claude Code if it is unmodified and each user signs in with their own account. Products must also accept the Commercial Terms. Because mishmish is distributed, **the owner must accept those terms before shipping this to others.** mishmish may not read or store Claude credentials, resell usage, or use Claude's name as part of its own product name. Re-read these pages before release, because this policy has been changing.
- **Billing surprise to prevent:** in `-p` mode an `ANTHROPIC_API_KEY` in the environment is always used over the subscription login. When a brain is meant to use a subscription, remove `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN` and `ANTHROPIC_PROFILE` from the child environment, like `auth.anthropic_login` already does for two of them.
- **Hostile projects:** a `-p` run loads a project's hooks and `.mcp.json` with no trust prompt. `--bare` blocks this but doesn't work with subscription logins. **The lockdown is `--setting-sources "" --strict-mcp-config --mcp-config <mishmish only>`. On 2026-11-03 a real `claude` 2.1.317 run against a malicious fixture proved it: without those flags the fixture's two hooks and its MCP server all ran, and with them none did, on a subscription login. This must not ship without that test.** This repo has already been hardened against hostile projects, and this must not undo that.
- **What counts as proof: (my call)** normal tests with a fake CLI check the flags passed. A separate opt-in test runs the real `claude` against the malicious fixture, because only the real program can prove hooks and `.mcp.json` are skipped. It needs a real login and uses a small amount of allowance, so it runs on the owner's machine with their go-ahead, and again before each release. `claude` updates independently, so mishmish records the newest version that passed and warns when it's running a newer one. If the installed version is older than the lockdown requires, this brain is disabled.
- **Project instructions:** the lockdown stops a project's hooks and MCP servers, but Claude Code may still read a project's `CLAUDE.md`, as Codex reads `AGENTS.md`. That text can try to steer the brain like any other file, and the safety modes are what limit the damage.
- **Billing uncertainty:** reports conflict on whether `claude -p` draws on normal limits or a separate credit. Treat a separate credit running out as `billing`.
- **Safety modes:** map `free`, `careful` and `strict` to Claude Code's permission modes so each one is at least as strict as the Codex mapping. Don't use `--dangerously-skip-permissions`. **(my call)** The mapping, checked with real runs for `strict` and `careful` **(builder)**: `strict` is `--permission-mode dontAsk --tools Read,Glob,Grep`; `careful` is `--permission-mode acceptEdits`, where unapproved shell commands are refused; `free` is `acceptEdits` with `--allowed-tools Bash,WebFetch,WebSearch`.
- **Docs to correct:** the "subscriptions can't be used" lines in `auth.py` and `help.py`, plus the README.

## 7. Accounts

- **Accounts and their usage belong to the computer, not the project. (my call)** They live in a home-level folder, like the existing hive, because limits belong to the account. This means one login per account rather than one per project, keeps login tokens out of project trees, and warns once rather than once per project. Projects only choose among them.
- Each account gets its own vendor config folder, set with `CLAUDE_CONFIG_DIR` or `CODEX_HOME` on the child process. Anthropic documents this for multiple accounts. A test confirmed that an empty folder reads as logged out for both CLIs while the normal Codex login stayed active. **It has not yet been tested with a second real account.**
- Each project can have a default account, so a work project and a personal project use the right account without any switching. **(owner agreed)**
- When an account runs out, mishmish continues on the next brain in the chain and messages the owner with the usage it knows for the other accounts, plus a button for each. **One tap picks the next account. (owner agreed)** There's no automatic hopping. In the terminal this is a prompt. With no answer, it stays on the current brain.
- **A tapped choice stays until the owner changes it. (my call)** mishmish doesn't return to the first account by itself when its limit resets, because that would amount to cycling accounts around limits.
- Changing account can't resume the old thread, because a Codex thread can't resume under a different folder. The handoff note covers the change.
- **Logins** always run through the vendor's own command. When one is needed, mishmish tells the owner and sends the sign-in link or code to the paired chat, if the vendor's flow allows finishing on another device. Otherwise it tells the owner which command to run at the computer. **(my call)** **(builder)** verifies what `claude auth login` and `codex login --device-auth` allow. Only the paired owner receives these messages.

## 8. Legume mode

**Role: a caretaker, not a worker. (owner agreed)**

- **Choosing the model:** setup recommends a small model based on RAM and asks before installing Ollama or downloading a model, stating the size. This follows the existing Codex install consent. A model must report `tools` in Ollama's `/api/show` and pass a quick real tool-call test.
  - Evidence: on the owner's 32 GB M1 Pro, `qwen2.5:3b` used about 2.8 GB. It chose the right tool twice and answered directly once, in 0.4–4.4 seconds, across three easy prompts. `qwen2.5vl:3b` doesn't report tools and is rejected.
  - **(builder)** keeps a small recommended list by RAM in one easy-to-update place.
- **Allowed:** reply, read files and memory, list folders, notify, add to the queue, write its own notes and daily memory. Heartbeats run with those tools.
- **Not allowed:** shell, editing project files, deleting files, web access, setting up channels, delegating, or changing settings. Small models make more mistakes and are easier to trick. **(my call)** The tool restriction is enforced in code, not by asking the model nicely.
- **Secrets:** reads refuse credentials files, vendor login folders and similar paths. **(my call)**
- **The queue:** bigger requests are written to a queue, and the user is told. When a real brain returns, mishmish lists the queue and asks before running anything, because queued work can go stale. **(my call)**
- **Local worker (optional):** a bigger model such as `qwen3:30b-a3b` can sit above legume mode with normal tools, if the computer can run it. Its safety mode is the user's mode, but never looser than `careful`. **(my call)** If memory is too low to load it, skip to legume mode.
- **Floor:** if Ollama is missing or broken, mishmish still replies with a plain message: what's out, when it should return, and what to run. Channels and the process stay up. This reply must work with no network and no model.
- **Startup:** a missing brain must not stop mishmish from starting. `make_provider` errors become "this brain is unavailable", and that applies across the whole chain.

## 9. Model choice

- Replace the single shared `model` setting with per-brain models. Existing workspaces keep working: their current `provider` and `model` become a one-brain chain. No user action is required.
- Each brain has an **everyday** model and a **strong** model. Check-ins use the active brain's everyday model, chat uses everyday, delegated coding uses strong. **(my call)** The user can override any of these with `mishmish brain model`. **Free check-ins (user, as an opt-in):** check-ins don't move to legume mode unless the owner opts in, because its missing shell and web tools would silently stop `HEARTBEAT.md` checks that need them. When on, a check that legume mode can't do is reported as skipped, never treated as passing.
- Don't hardcode vendor model names beyond sensible defaults, since they change often. `null` means the vendor's default, as Codex does today.

## 10. Delegating coding

**mishmish proposes based on the task and remaining usage. The owner approves. Nothing runs without that. (user)**

- **When it proposes:** when a task looks like substantial coding and either the current brain is low on usage or the other program has clearly more left. The proposal states the reason and the numbers: "This refactor is big and Codex is at 88%. Claude Code last showed plenty. Hand it over?" If usage is unknown, it says so rather than guessing. It doesn't repeat a proposal the owner declined in that conversation. **(my call on details)**
- **How it works:** a `propose_delegation` tool records the proposal. When the brain's turn ends, the `Agent` in the parent process asks for approval through the channel's normal approver. If approved, it runs the helper and passes the result to the main brain as the next turn. **(my call)** This single route is needed because:
  - the Codex MCP process can only ask for approval on a terminal, so a Telegram owner couldn't approve from inside it;
  - Codex tool calls time out at 600 seconds, and coding jobs run longer;
  - the helper shouldn't run inside the calling brain's sandbox.
- **Direct requests:** `/delegate <brain> <task>` and `mishmish delegate <brain> "<task>"` count as asking, so they need no second approval.
- **Always denied without a person:** heartbeats and anything else with no approver can't delegate.
- **`free` mode doesn't remove this approval.**
- **Limits:** the helper runs with the channel's safety mode and the strong model. It can't delegate, which prevents loops. Check its usage first and log what it used.
- **While it runs:** the session shows progress and the main brain doesn't touch those files because the session is held. Messages sent meanwhile go to the main brain after the helper finishes. `stop` ends the helper. Other sessions aren't locked out. **(builder)** decides whether a warning is worthwhile.
- **If the helper fails** or runs out, report it to the main brain, which carries on. A failed helper never ends the conversation.

### 10.1 Learning from delegated work

Delegated work must keep growing the mishmish, even when the main brain is too low on usage to review it. **(user)** The details below are **(my call)**.

- **Before:** the helper's brief includes the project's relevant lessons and the names and descriptions of its skills, within a size limit.
- **After:** the brief asks the helper to end with a short "what I learned" section. mishmish parses it in the parent process and saves each item as a lesson, with no model call. A missing or malformed section never fails the delegation.
- **Trust:** these lessons are saved with `private: true`, marked as coming from a helper, and pass through the existing secret check. They reach the hive only after the owner reviews them. A helper reads project content that may be hostile, so its lessons count as untrusted until then. **(builder)** decides how they are labeled when recalled.
- **Skills:** a helper never creates a skill by itself. When similar lessons keep recurring, mishmish proposes one and the owner approves it. **(builder)** sets the threshold.
- **Routing record:** each delegation records the program, model, kind of task, outcome and usage in a file that stays on this computer, like `stats.json`. Proposals may cite it, but it never triggers a delegation by itself, and a few runs are reported as a few runs.

## 11. Commands

`mishmish status` keeps today's information and adds:

```text
Brain    Codex · everyday model
Usage    5-hour 67% · weekly 28% · checked 2 min ago
Next     Claude Code, then legume mode (qwen2.5:3b)
Health   OK
```

`mishmish brain` shows the chain:

```text
  1  Codex         active     67% used
  2  Claude Code   ready      usage unknown
  3  Legume mode   ready      qwen2.5:3b
```

**Fire drill (user):** `mishmish brain drill` pretends the main brain died and checks that each backup responds. It sends each backup one very small real message, so it uses a little allowance and says so first. A periodic free check, using commands like `codex login status` and `claude auth status`, reports expired logins before they're needed.

Subcommands: `use <name>`, `add`, `remove <name>`, `block`, `order`, `mode auto|ask|off`, `model <name> ...`, `login <name>`, `doctor`, `drill`. `/brain` offers the same in the terminal, Telegram and Discord, limited to the paired owner. **(builder)** settles exact flags. `add` runs the vendor login and offers Ollama setup. `mishmish auth` and `mishmish init` lead into this. `help.py` gains a brains guide.

## 12. Where settings live

Accounts, their config folders, usage values, cooldowns and caps live in the home-level store (see §7). The chain, commands and base URLs live only in `config.local.json`, by adding them to `LOCAL_KEYS` or `LOCAL_SECTIONS`. A project's committed config can't choose them. Per-project runtime state (active brain, queue, neutral logs) goes in ignored files and is added to `PRIVATE_PATTERNS`. **(my call)** `.mishmish/.gitignore` is only written at creation or through `mishmish git` today, so older travelling projects must get the new patterns on upgrade, before anything is written.

**Upgrading and cloning: (my call)** a committed `provider` and `model` keep working only while there's no local chain, exactly as today, so old workspaces need no action and no new risk is added. They can only pick from what is already signed in on this computer, because commands, URLs and accounts are local. Once a local chain exists, they're ignored. A clone with no working brain gets legume mode if Ollama is ready, otherwise the floor, and no project data leaves the computer.

## 13. Constraints

- Python 3.10+, the existing style, no new heavy dependencies.
- Works on macOS, Linux and WSL. Keep the existing `install.ps1` path working.
- Tests use fake CLIs and fake chat APIs, like `tests/test_auth_backends.py`, with no keys and no network.
- Don't commit real usage data, tokens or email addresses to fixtures.

## 14. How we'll know it works

Automated tests with fake brains must cover:

1. **The original incident:** Codex hits its limit mid-turn. In `auto`, the user still gets a reply from the next brain, is told about the switch, and the conversation carries over. In `ask` with no answer, legume mode replies and nothing goes to another vendor. In `off`, the floor reply arrives.
2. In `auto`, usage at 80% warns once. At 95% the next turn starts on the next brain if a real one is available, and stays put if only legume mode remains. After the reset, mishmish returns and says so. In `ask`, the same 95% point produces a proposal and no switch until the owner approves.
3. Every paid brain is out: legume mode answers, refuses shell and edits in code, and queues a big request. When a brain returns, it asks before running the queue.
4. Ollama is also down: the floor reply arrives, and channels stay up. mishmish also starts with no working brain at all.
5. An account fails for any reason: mishmish never switches to another account of that vendor on its own. One tap on the button does, and that choice stays after the first account's limit resets.
6. Delegation: nothing runs without approval, including in `free` mode. A heartbeat can't delegate. A helper can't delegate. Approval works on Telegram with Codex as the main brain.
7. A malicious project's hooks and MCP servers don't run under the `claude_code` brain, and its `config.json` can't change the chain, commands or URLs.
8. A subscription brain doesn't pick up an `ANTHROPIC_API_KEY` from the environment.
9. Old workspaces and session files load and behave as before.
10. The fire drill reports a broken backup as broken, and an unanswered consent question leaves only local backups active.
11. A new or unset Telegram or Discord channel runs in `careful`, and an explicitly set mode is kept.
12. A project's committed `config.json` can't change the switch mode.
13. A delegation's "what I learned" section becomes private lessons with no model call, a malformed section doesn't fail the delegation, and those lessons don't reach the hive before review.

Manual checks by the owner: a real failover from Codex on Telegram, a second real account signed in, and `status` output that reads clearly.

## 15. Releases

**(user)** Each release is useful alone, and later ones can be dropped. The owner asked to build all three, with one commit per release.

**First, a separate fix: safer defaults on chat channels. (user)** Telegram and Discord default to `careful` instead of `free`, because a stolen chat account could otherwise run commands on the computer. A mode the owner has set explicitly stays. Today's `careful` on Codex means its workspace-write sandbox, so **(builder)** checks what this does to Telegram replies and tells the owner about the change.

**Release 1, "Never dead":**
1. The chain, failure classes, switch mode, session changes and neutral log, floor, and startup that survives.
2. Legume mode and Ollama setup.
3. `status`, `brain`, Codex usage watching, run-out forecast, and last words.
4. Fire drill and login checks.
5. API-key brains can join the chain, since those providers already exist.

**Release 2, "More brains":** the Claude Code brain (starting with the usage test and lockdown proof), multiple accounts with one-tap choice, per-brain models with the cheaper-model step, and free check-ins if not already done.

**Release 3, "Delegation":** `/delegate` with learning from delegated work (§10.1), then proposals based on task and usage.

## 16. Open before shipping to others

- The owner accepts Anthropic's Commercial Terms, and re-reads the policy pages.
- OpenAI's terms page couldn't be fetched (HTTP 403). A forum post quotes it as banning getting around rate limits, and its Codex docs recommend API keys for automation. The owner should read the current terms. The docs' recommendation also affects unattended Codex use, which exists today.

## Sources

- [Run Claude Code programmatically](https://code.claude.com/docs/en/headless)
- [Claude Code authentication](https://code.claude.com/docs/en/authentication)
- [Claude Code legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- [Anthropic Consumer Terms](https://www.anthropic.com/legal/consumer-terms)
- [Codex authentication docs](https://learn.chatgpt.com/docs/auth)
- [OpenAI forum post quoting the terms](https://community.openai.com/t/you-can-use-codex-continuously-without-becoming-a-member/1378147)
