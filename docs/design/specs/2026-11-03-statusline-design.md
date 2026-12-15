# Status line: always know the brain, the context and the usage

Status: approved by the owner in conversation, 2026-11-03. **(user)** = the owner decided it. **(my call)** = the builder decided it and the owner can overrule it.

## Why
In a long chat there was no way to see which brain was answering, how full its context was, or how much usage was left, without typing `/status`. The owner wants it always visible. **(user)**

## What it is
- One line under the chat box, always visible, also while a run is working (the spinner and hint stay on the line below). **(user)**
- Default: brain · model, context % (used/window), usage windows (5h, wk) or spend against a cap, project folder. **(user, list is my call)**
- Built-in elements: brain, context, usage, spend, project, git, heartbeat, channels, next, safety, time. **(my call)**
- Unknown values show `–`. Nothing here may raise into the chat. Narrow terminals drop elements from the right.
- Green below 60%, yellow below 85%, red above, for context and usage. **(my call)**

## `/statusline`
- `/statusline` lists what is shown and what can be shown. `on`, `off`, `reset`, `approve NAME`, `remove NAME`. **(user)**
- `/statusline <words>` changes it. Plain requests ("brain, context and git", "add the time", "no usage") are read without a brain, so they cost nothing. Anything else is handed to the brain, which calls the `set_statusline` tool. **(my call)**
- The same choices are on the dashboard's Garden page, per the rule that every feature has a button.

## Custom elements (the careful part) **(user: "he can ask for something custom")**
A custom element is a shell command whose first output line is shown. Rules, all **(my call)** and agreed in conversation:
- It must look read-only: a short list of programs joined by pipes only, no chaining, redirects, `$`, backticks, or anything that looks like a secret. Flags are checked too, because a listed program can still write or run things through them (`sort -o`, `sort --compress-program`, `rg --pre`, `git diff --output`, `uniq in out`, `tail -f`, `date -s`). `git` takes only `status`, `diff`, `log`, `branch --list`-style, `rev-parse`, `describe`, `rev-list`, `shortlog`, with no options before the subcommand.
- Long options (`--something`) are an allowlist, spelled out in full: GNU programs accept any unambiguous abbreviation (`sort --out=x` is `--output=x`), so a list of bad names can't be complete.
- git gets extra care, because a repository's own `.git/config` can name programs to run (`filter.*`, `diff.*.textconv`, `core.fsmonitor`, `gpg.program`, `credential.*`, `remote.*.uploadpack`, `core.gitProxy`, `include.path` and more). A list of bad keys can't be complete, so it is an allowlist: git runs only in a repository whose local config holds nothing but plainly harmless keys (`core.filemode`, `remote.*.url`, `branch.*.merge`, `user.name` and similar). Anything else, `include.*` and `extensions.worktreeConfig` included, means git isn't run there, the bar's own branch check included. The check fails closed (timeout or odd exit = risky). On top of that, the exec-capable keys are overridden for every run, and `git diff` and `git log` always get `--no-ext-diff --no-textconv`.
- Paths: option values count (`-f/etc/x`), operands that name real files are resolved when the command runs, so a link inside the project can't lead outside it or to something secret-looking, and PATH holds no folder inside the project. `rg` is not offered (it recurses by default) and `grep` can't recurse, including clusters like `-ri`.
- What you are shown (the list, the approval prompt, the page) is the validated text, or an escaped marker saying it isn't allowed.
- It never goes through a shell: it runs as a pipeline of programs (argv lists), so there is no expansion, globbing or substitution. git is run with `core.fsmonitor` off, so a repository's own config can't make `git status` run a program. (Found by the automated security review after the first version, which checked program names only.)
- Program names are bare (never `./ls` or `bin/git`), looked up on a PATH with only absolute folders. Paths must stay inside the project, quotes are resolved before the secret check, and only plain printable ASCII is accepted, so what you are shown is what runs.
- It runs only after you approve that exact text on this computer. Approving is bound to the text you were shown: in the terminal the first `/statusline approve NAME` shows the command and asks you to repeat it (listing it with `/statusline` counts as showing it); on the page the button sends the text on the card. If the text changed in between, you are asked again. Approvals live in the computer's own state (`homestore`), never in a config file, so editing `config.local.json` by hand or a brain proposing a command can't make anything run. Changing the text needs a new yes.
- It runs in the background every 15 seconds, in the project folder, with a 2 second timeout. One line of output, escape codes stripped, at most 30 characters, prefixed with its name.
- `statusline` settings are local only (`config.local.json`): a project's committed `config.json` cannot add elements.
- The tool a brain uses (`set_statusline`) can only propose. In the terminal and on the page, approving is typing `/statusline approve NAME` or pressing the button.

## Where the numbers come from
- Claude Code: the newest reply's prompt size from its stream, and the context window from the result's `modelUsage`.
- Codex: its own session log (`token_count` events: `last_token_usage` and `model_context_window`).
- API brains: the last request's input tokens (window known only for Anthropic, 200k, or a `context_window` set on the brain).
- Usage is the same free reading `mishmish status` already uses. Reading never spends usage.

## Non-goals
- Cost estimates for subscription brains, per-turn token counts, git ahead/behind. They are easy to add as elements later.
- Statusline on Telegram or Discord.
