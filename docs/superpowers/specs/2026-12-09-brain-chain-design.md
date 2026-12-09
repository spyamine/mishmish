# Your own brain chain: accounts, matching levels, set up by talking

Status: design, awaiting the owner's approval. Builds on the brain survival design (2026-11-02) and the status line
design (2026-11-03).

## 1. Why

The owner wants to name, once, the brains a mishmish may use and in what order, including several accounts of the same
vendor (Claude Code `g-account`, then `bberry`, then others, then Codex). From then on the mishmish keeps working without
being watched: when one runs out it moves to the next, with a model of the same level, says so in one line, and shows
what it is on in the status line. The owner sets all of this up by talking to the mishmish, in the terminal or on
Telegram, without typing commands.

The case that matters most: a mishmish left watching a server. If the account it happens to be on runs out, the work must
go on with the next brain, and come back to the first one when it is alive again. A brain that has run out can't decide
anything, so every switch is made by mishmish's own code, never by a brain.

## 2. Goals

- **A chain you choose.** An ordered list of brains, where an entry can be a specific account
  (`claude_code@g-account`). Only what is in the list is used.
- **Hopping between accounts of one vendor**, in the order given, when the owner puts them in the list.
- **The same level after a switch.** Two levels, everyday and strong, with a model per brain for each. Default pairs:
  Sonnet ↔ sol, Opus ↔ astra. A switch keeps the level the work was on.
- **No babysitting.** Switches happen by themselves, in a turn that's running, in a scheduled check-in, with nobody
  there. One short line per switch; the status line shows the brain, the account and the model.
- **Back to the first choice** when it's alive again, with no question.
- **Set up by talking.** In any chat with the owner (terminal, Telegram, Discord, dashboard), the brain can change the
  mishmish's own settings with a tool. Changes take effect right away, each with a one-line note and an undo.
- **It's an option.** Changing settings from the chat can be turned off. Account hopping only happens when the owner's
  list has more than one account of a vendor.
- **Never legume mode** in this setup, unless the owner names it in the list.

## 3. Non-goals and anti-goals

Non-goals:
- Signing in to a new account from the chat. Adding an account stays `mishmish brain add claude_code --account NAME`
  at the computer (Codex's device sign-in in a private chat keeps working as today).
- Named profiles ("work", "night") with different lists.
- A brain deciding when to switch.

Anti-goals (a failure even if everything else works):
- An unattended mishmish stuck waiting for a yes nobody will give.
- Legume mode answering when the owner's list leaves it out.
- A switch nobody can see: every switch says one line and shows in the status line.
- A web page or file the brain reads being able to change which program runs, where traffic goes, who may talk to
  the bot, or the safety rules (section 8).

## 4. Approaches

- **A. Accounts become entries of the existing chain (chosen).** `resolve_chain` builds the chain from the owner's list,
  with one entry per account named. The router already moves down the chain in code, returns to the first usable entry
  in `auto` mode, and already says "Moving from Claude Code (g-account) to Claude Code (bberry)" when only the account
  changes (`router._announce`). Least new machinery.
- **B. Account rotation inside each vendor.** Each vendor cycles through its own accounts before the chain moves on.
  Simpler router change, but it can't express "g-account, then Codex, then bberry", and it means two lists to think about.
- **C. Named profiles.** Most flexible, and nobody asked for it.

The owner handed the how over; A is the builder's pick.

**Decision on record:** the 2026-11-02 design ruled out hopping between accounts of one vendor, because the vendors'
terms are written for ordinary individual use and a ban would cost the accounts. On 2026-12-09 the owner chose to have
it anyway, knowing that risk. The risk is the owner's: mishmish says so once, the first time a list holds two accounts
of one vendor, and never again.

## 5. How it behaves

### 5.1 The list

- Setting: `brains.chain`, an ordered list of entries. An entry is a kind (`codex`, meaning its account in use),
  `kind@account` (`claude_code@bberry`), or `legume` / `worker` / `anthropic` / `openai`.
- When `brains.chain` is set, it **replaces** the automatic chain: nothing outside it is used, legume mode included.
  When it's unset, everything behaves as today (`order`, `prefer`, consent, legume last).
- When the list is set, accounts that can't help are left out, each named once in the reply: not signed in, the same
  email as an earlier entry (it shares its limits), or signed in with no plan (Claude Code reports
  `subscriptionType: null` for a claude.ai sign-in). Today that would leave out `spyamine` and `default`.
- The list follows the current scope: this project, or every project after `/brain everywhere` (existing).
- Paid API brains still need their monthly cap; one without a cap can't be put in the list.
- `mishmish brain use X` (or `/brain account KIND NAME`) while a list is set moves that entry to the front of the list
  and says so, rather than keeping a separate `prefer` (builder's call).

### 5.2 Switching (all in code)

- What counts as out is unchanged: the vendor's limit, auth and billing errors, and the 95% threshold in `auto` mode.
  `on_failure` sets a cooldown on that account until the reset time the vendor gave, and the same message runs again on
  the next entry, in the same turn.
- With a list set, the mishmish behaves as in `auto` mode whatever `brains.mode` says, for the entries in the list:
  the owner choosing the list is the consent. In a scheduled check-in there's nobody to ask, so nothing may wait for a yes.
- Cooldowns, usage and the conversation's thread are kept per account (`spec.key`, `spec.session_key`), as today. The
  next brain gets the existing handoff note, so the conversation carries over.
- **Coming back:** each new message (or check-in) tries the first entry whose cooldown has ended. If it's still out, it
  fails at once, which costs nothing, and the chain moves on again. When it works, one line: "🌿 Claude Code (g-account)
  is available again."
- **Everything out:** the floor reply: what's out and when the first entry should be back. (Cooldowns are kept per
  account, not per model, so an account that is out is out at both levels: there is no everyday fallback to try.) A check-in with everything out sends that once to Telegram/Discord when
  `heartbeat.notify` is on, and the next check-in after that time runs normally.

### 5.3 Levels

- Setting: `brains.level`, `everyday` or `strong`, the level chat runs at. Delegated coding stays strong, as today.
  When `brains.level` is unset, each brain's own `models.<kind>.chat` applies, as today.
- Models per level stay where they are: `brains.models.<kind>.everyday` and `.strong`. When `brains.level` is set and
  one of these is empty, these defaults fill it (builder's call: with no level set, `default` stays `default`, so
  nobody else's model changes under them):

  | Level | Claude Code | Codex | Claude API | OpenAI API |
  |---|---|---|---|---|
  | everyday | `sonnet` | newest `gpt-*-sol` | newest Sonnet id | newest `*-sol` |
  | strong | `opus` | newest `gpt-*-astra` | newest Opus id | newest `*-astra` |

  Claude Code takes `sonnet` and `opus` as aliases that follow the newest model. For Codex, the newest `-sol` / `-astra`
  name comes from Codex's own model list in `~/.codex`; when it can't be read, the newest name mishmish knows.
- A switch keeps the level. With a list set, the existing step-down to everyday at 80% usage does not happen: the
  level only changes when the owner changes it. Scheduled check-ins keep using the everyday model, as today.

### 5.4 What the owner sees

- One line per switch, in the brain's voice where a brain gives one, garden phrases as today ("🌿 Moving from Claude
  Code (g-account) to Claude Code (bberry)."). The router's existing lines are the fallback.
- During a check-in, a switch is also sent to Telegram/Discord once when `heartbeat.notify` is on, so someone watching
  a server from their phone knows.
- The status line's `brain` element shows the account and the model: `Claude Code (bberry) · opus`. The account
  shows whenever the kind has more than one account set up. The `next` element shows the next entry, with its account.
- `mishmish brain` and the dashboard show the list, each entry's health, and the level.

## 6. Commands

All of these are handled in code, so they work when every brain is out, from the terminal, Telegram and Discord.

```
mishmish brain chain claude_code@g-account claude_code@bberry codex   # set the list
mishmish brain chain g-account bberry codex                           # a bare account name works when only one kind has it
mishmish brain chain                                                  # show it
mishmish brain chain off                                              # back to the automatic chain
mishmish brain level everyday|strong
mishmish brain model claude_code --everyday sonnet --strong opus      # exists
mishmish config chat.change_settings false                            # turn off changing settings from the chat
```

The same in a chat: `/brain chain ...`, `/brain level ...`.

## 7. Setting it up by talking

- A new tool for the brain, `change_settings`, wrapping the same setters the commands use: the chain, the level, models
  per level, switch mode, status line items, learning mode, check-ins, show-commands, and the other everyday settings
  in section 8's allowed list. It validates through the existing setters (`set_chain`, `set_mode`, `set_models`, …),
  never by writing `config.json` directly.
- Every change takes effect at once and the tool returns one line for the brain to pass on: what changed, from what, to
  what, and "say undo to put it back". The last changes are kept in `.mishmish/settings-changes.jsonl` (stays on this
  computer); the dashboard lists them with an Undo button, and the tool can undo the last one.
- A companion read tool, `show_settings`, so the brain can answer "what am I using?" without guessing.
- It's offered wherever the owner talks to the mishmish: terminal, dashboard, Telegram, Discord. Not in scheduled
  check-ins, not to delegated helpers, never to legume mode (which has its own short tool list).
- **The option:** `chat.change_settings`, default on (builder's call; the owner asked for it to be an option). When it's off, the tool isn't offered at all, so the chat can't
  turn it back on; the owner turns it on with `mishmish config` or the dashboard.
- **The protected settings guard.** On channels other than the terminal, when safety isn't `free`, the agent undoes
  changes a turn made to protected sections (`agent._run_backend_turn`, `workspace.restore_protected_settings`).
  Changes made through `change_settings` must survive that guard (the tool records them, and the guard keeps recorded
  changes); a brain editing `config.json` some other way is still undone, as today.

## 8. What the chat can't change

Owner's call: changes take effect right away. Builder's call, kept as a floor: a few settings would hand over the
computer rather than the brain, so the tool refuses them and says which command or dashboard setting to use:

- which program runs: `brains.claude_command`, `codex.command`, `codex.extra_args`, `codex.bypass_sandbox`,
  `codex.sandbox`, `brains.ollama_url`
- where traffic and keys go: `openai.base_url`, `anthropic.auth`, `anthropic.profile`, API keys
- who may talk to the bot: `telegram.*` and `discord.*` user, chat and channel ids, pairing
- safety: `safety.*`
- custom status line commands (they keep their own approval step)
- `experience.hive` (where lessons are shared)

Everything else in the config is allowed. The allowed list is written out in code, so a new setting is refused until
someone adds it on purpose.

## 9. Constraints

- **Identity in the chain.** Several places tell entries apart by `spec.name` (`turn.tried`, `turn.attempts`,
  `approved_brain`, `blocked`, `prefer`). With two accounts of one kind in the chain, those must use `spec.key` (or
  `session_key`), or the second account is skipped as already tried.
- **Dashboard parity and truth** (owner's standing rule): every new command and setting gets its place on the
  dashboard in the same change (`CLI_COVERAGE`, `tests/test_dashboard_parity.py`), and the page shows what's really on
  disk. Check the owner's real workspaces read-only (`~/Developer/ihyaa/.mishmish` and the others), not only fixtures.
- **Voice:** switch messages keep the garden phrases; fixed wording is only the fallback.
- **Spends nothing to check.** Health and the status line stay local reads; trying a cooled-down entry is the only probe,
  and it happens on a real message.
- **Windows:** settings shared across projects go through `homestore`, which already retries a locked file.
- **No committed choice.** A project's committed `config.json` still can't set the chain, accounts or consent.

## 10. How we'll know it works

Router (scripted providers):
- List `[claude_code@g-account, claude_code@bberry, codex]`, level strong. g-account fails with a limit → the same turn
  finishes on bberry with `opus`, one "Moving from" line. bberry fails too → Codex with the astra model.
- g-account's cooldown ends → the next message goes back to it, with "available again".
- A check-in with the list and `brains.mode = ask`: switches with nobody to ask, and sends one notice when `notify` is on.
- At 85% usage with a list and level strong, the model stays strong. Everything out → the floor, naming when the first
  entry is back; legume mode never answers when it isn't in the list.
- Accounts with the same email, no plan, or no sign-in are left out when the list is set, each named once.

Chat:
- "Use g-account, then bberry, then Codex, at the strong level" → the tool sets the chain and level; one line with undo;
  `undo` restores the previous chain.
- On Telegram with safety `careful`: the tool's change survives the protected settings guard; a raw edit to
  `config.json` in the same turn is still undone.
- Asking for `brains.claude_command` or `telegram.allowed_user_ids` is refused with the command to use instead.
- `chat.change_settings = false` → the tool isn't offered.
- `/brain chain ...` on Telegram works with every brain in cooldown.

Display:
- Status line: `Claude Code (bberry) · opus` after a switch; `next` names the next account.
- The dashboard shows the list, health, level, the option and recent changes with Undo; the parity test passes.

## 11. Releases

One release: the list with accounts, levels, the status line, the commands, `change_settings` with its option and undo,
the dashboard card, a What's new entry, and the README and `help.py` brain sections updated (the "never hops between
accounts" paragraph changes to describe the owner's list).

## 12. Left to the builder

- The exact shape of `change_settings` arguments (one setting per call, or a list).
- How the guard learns about changes the tool made (a record in the turn's state or in `settings-changes.jsonl`).
- Where the newest `-sol` / `-astra` name is read from in `~/.codex`, and the fallback.
- How many changes undo keeps.
