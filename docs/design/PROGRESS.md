# Mishmish implementation progress

[Execution plan](plans/2026-12-16-project-intelligence.md) · [Product review](specs/2026-12-16-project-intelligence.md)

**All 32 items are built. Next: platform CI for sections 01 to 08, which closes their gates.**

**32 of 32 items done · 0 of 8 section gates passed · 0 active · 0 blocked**

Sections 01 to 08 are built. Their gates still require the platform CI matrix.

## Section board

| Section | Items done | Gate | Depends on |
|---|---:|---|---|
| [01 · Shared work across interfaces](plans/project-intelligence/01-work.md) | 4/4 | Pending (local passed, CI not run) | Ready |
| [02 · Permissions and private state](plans/project-intelligence/02-trust.md) | 4/4 | Pending (full suite passed locally, CI not run) | 1 |
| [03 · Knowledge and project understanding](plans/project-intelligence/03-knowledge.md) | 4/4 | Pending (local passed, CI not run) | 2 |
| [04 · Durable work and verified recovery](plans/project-intelligence/04-recovery.md) | 4/4 | Pending (affected files passed, CI not run) | 3 |
| [05 · Missions and spending limits](plans/project-intelligence/05-missions.md) | 4/4 | Pending (local passed but one older test, CI not run) | 4 |
| [06 · Watches and optional background runtime](plans/project-intelligence/06-watches.md) | 4/4 | Pending (consolidated, full suite passed locally on macOS, CI not run) | 5 |
| [07 · The personal Garden](plans/project-intelligence/07-garden.md) | 4/4 | Pending (affected files passed locally on macOS, CI not run) | 6 |
| [08 · Verified learning and brain selection](plans/project-intelligence/08-growth.md) | 4/4 | Pending (affected files passed locally on macOS, CI not run) | 7 |

## Work items

Unchecked means queued. Append Active, Blocked with the reason, or Review while work is underway. Check an item only with passing evidence in the log. Update totals, section gate and next action together. Record a failed gate even when all four items are checked. Reopen an item if a regression invalidates the evidence.

### 01 · Shared work across interfaces

- [x] [01A · Capture today's contracts](plans/project-intelligence/01-work.md#01a--capture-todays-contracts)
- [x] [01B · Separate work operations from rendering](plans/project-intelligence/01-work.md#01b--separate-work-operations-from-rendering)
- [x] [01C · Bring the dashboard onto the shared path](plans/project-intelligence/01-work.md#01c--bring-the-dashboard-onto-the-shared-path)
- [x] [01D · Finish parity and publish the first slice](plans/project-intelligence/01-work.md#01d--finish-parity-and-publish-the-first-slice)

### 02 · Permissions and private state

- [x] [02A · Compute one effective policy](plans/project-intelligence/02-trust.md#02a--compute-one-effective-policy)
- [x] [02B · Enforce at execution and explain](plans/project-intelligence/02-trust.md#02b--enforce-at-execution-and-explain)
- [x] [02C · Separate personal and portable knowledge](plans/project-intelligence/02-trust.md#02c--separate-personal-and-portable-knowledge)
- [x] [02D · Migrate existing workspaces safely](plans/project-intelligence/02-trust.md#02d--migrate-existing-workspaces-safely)

### 03 · Knowledge and project understanding

- [x] [03A · Catalog existing sources](plans/project-intelligence/03-knowledge.md#03a--catalog-existing-sources)
- [x] [03B · Build bounded context](plans/project-intelligence/03-knowledge.md#03b--build-bounded-context)
- [x] [03C · Give the owner control](plans/project-intelligence/03-knowledge.md#03c--give-the-owner-control)
- [x] [03D · Offer project discovery](plans/project-intelligence/03-knowledge.md#03d--offer-project-discovery)

### 04 · Durable work and verified recovery

- [x] [04A · Version the task store](plans/project-intelligence/04-recovery.md#04a--version-the-task-store)
- [x] [04B · Unify deferred work and transitions](plans/project-intelligence/04-recovery.md#04b--unify-deferred-work-and-transitions)
- [x] [04C · Checkpoint provider handoffs](plans/project-intelligence/04-recovery.md#04c--checkpoint-provider-handoffs)
- [x] [04D · Verify completion](plans/project-intelligence/04-recovery.md#04d--verify-completion)

### 05 · Missions and spending limits

- [x] [05A · Define a mission](plans/project-intelligence/05-missions.md#05a--define-a-mission)
- [x] [05B · Execute eligible tasks](plans/project-intelligence/05-missions.md#05b--execute-eligible-tasks)
- [x] [05C · Enforce budgets](plans/project-intelligence/05-missions.md#05c--enforce-budgets)
- [x] [05D · Present mission progress](plans/project-intelligence/05-missions.md#05d--present-mission-progress)

### 06 · Watches and optional background runtime

- [x] [06A · Separate check execution from alerting](plans/project-intelligence/06-watches.md#06a--separate-check-execution-from-alerting)
- [x] [06B · Add predictable checks](plans/project-intelligence/06-watches.md#06b--add-predictable-checks)
- [x] [06C · Coordinate the scheduler](plans/project-intelligence/06-watches.md#06c--coordinate-the-scheduler)
- [x] [06D · Make unattended work visible](plans/project-intelligence/06-watches.md#06d--make-unattended-work-visible)

### 07 · The personal Garden

- [x] [07A · Aggregate local summaries](plans/project-intelligence/07-garden.md#07a--aggregate-local-summaries)
- [x] [07B · Build Garden and simplify navigation](plans/project-intelligence/07-garden.md#07b--build-garden-and-simplify-navigation)
- [x] [07C · Centralize pending decisions](plans/project-intelligence/07-garden.md#07c--centralize-pending-decisions)
- [x] [07D · Share explicitly and assign work](plans/project-intelligence/07-garden.md#07d--share-explicitly-and-assign-work)

### 08 · Verified learning and brain selection

- [x] [08A · Measure reuse](plans/project-intelligence/08-growth.md#08a--measure-reuse)
- [x] [08B · Promote skills and revise growth](plans/project-intelligence/08-growth.md#08b--promote-skills-and-revise-growth)
- [x] [08C · Introduce brain presets](plans/project-intelligence/08-growth.md#08c--introduce-brain-presets)
- [x] [08D · Evaluate before changing defaults](plans/project-intelligence/08-growth.md#08d--evaluate-before-changing-defaults)

## Evidence and decisions

### 2026-12-16 · Planning baseline · d8991c0

- Owner endorsed the project intelligence direction. Eight delivery sections proposed. No production changes.
- Ran the four-suite baseline command in the [plan](plans/2026-12-16-project-intelligence.md) using the local Python 3.10 environment. Delegation, dashboard, dashboard parity and project permissions yielded **148 passed in 9.33 seconds**.
- One PytestConfigWarning reported an unknown timeout option. The local interpreter could not find pytest_timeout. Install the dev extra before relying on timeout enforcement. Full suite, platform CI and demos remain pending.
- Documentation validation passed for all 61 new links and all 32 ordered work item IDs.
- Next decision point follows 01A. Compare existing behavior with the target and record any unexpected gaps before extracting shared operations.

### 2026-12-16 · Section 01 · 01A to 01D done, gate pending · from 0010ba7, uncommitted

- **01A** — `tests/test_work_contract.py` holds the compatibility matrix and characterizes tracked work; `test_dashboard.py` pins the one-off `/api/delegate` envelope. All passed against unchanged runtime code. The two-claims test was checked by removing the guard in `claim`: it then fails with two workers.
- **01B** — `work_service.py` (request, authorization, accept, view) and structured `summaries`/`details` in `tasks.py`. `Agent.delegate_command` is a wrapper, and its outputs are unchanged.
- **01C** — `/api/work`, `/api/work/task`, `/api/work/resume`, a Tracked choice in the hand-off form (one-off stays selected) and a Work page. Requests carry their project and a delivery ID.
- **01D** — terminal, CLI, Telegram, Discord and dashboard run the same parity cases. `mishmish work list|status`, help, README, architecture and changelog.
- **Tests** — baseline for the section's files: 210 passed. Full suite at the end, one process per file, macOS, Python 3.10: **1627 passed, 1 skipped**. pytest-timeout isn't installed locally. **CI (Linux, Windows, Python 3.13): not run.**
- **Demo** — fake worker, temporary Git project, headless browser. Started from the dashboard, reloaded, read with `/delegate status`, second resume refused, dashboard killed with `kill -9`, shown as interrupted, resumed by ID in a new process to completion with its earlier file intact. One task, one worktree, project folder untouched. Also: keyboard selection, no Git, lost answer then retry, Stop, page left open on another project. Group refusal is covered by tests, not by the demo.
- **Found and fixed** — `/delegate list|status` from Telegram and Discord identified itself as the `terminal` conversation. Opening another project was possible during a run, which lost its approvals and Stop button. The Files page would have listed every file of each worktree.
- **Left for section 02** — a brain in a group can still reach task records through its shell or file tools, subject to the safety mode. Everyone in `allowed_user_ids` counts as the owner and sees the same tasks.
- **Compatibility and rollback** — no schema change. `/api/delegate` is unchanged. Reverting the change leaves existing tasks readable by the previous version.
- **Next exact action** — commit, let CI run on all platforms, record it here and close the gate. Then 02A.

### 2026-12-16 · Architecture review of bbc4785 · Plan amended

- Retain the Section 01 implementation. Its cross-platform validation remains pending. The original demo covers direct group commands only. Tool-mediated privacy and distinct owners still need verification.
- [02A–B](plans/project-intelligence/02-trust.md) now require explicit owner links, per-action policy and private task isolation across tools.
- [04A–B](plans/project-intelligence/04-recovery.md) now require a session-independent runner, non-Git review and cross-channel control of a specific attempt.
- These are acceptance criteria for existing items. No new implementation credit. Next engineering item remains 02A after the Section 01 gate.

### 2026-12-17 · Section 02 · 02A to 02D done, gate pending · from 9adf28d, uncommitted

- **02A** — `policy.py` answers allow, ask or deny for a tool call (`tool`) and for list, status, start, resume, stop, steer and approve (`work`). `owner.py` says which chat accounts are the owner; `WorkRequest` carries the person apart from the conversation. `tests/policy_matrix.json` was recorded from unchanged 9adf28d code: 336 rows × 22 actions.
- **Differences found** — for the owner, at this computer or in a linked private chat: none. For everyone else on Telegram and Discord: 16 actions became stricter, none looser (reading or writing outside the project, writing settings, checklists, its own notes or `.git`, every shell command, connecting a channel, voice settings, recording or sharing lessons, custom tools).
- **02B** — `safety.check`, the approval bridge, the MCP server, delegation and both native providers go through the policy. A yes is tied to one project, task, attempt, action and time, and decided on again before use. In shared conversations Claude Code and Codex run without tools of their own; a brain that can't do that is refused. Effective access is in `/permissions`, `/doctor` and Settings.
- **02C** — new workspaces ignore `USER.md`, `PREFERENCES.md` and `memory/`. Private lessons moved to the ignored `experience/private/`. `MEMORY.md`, `TOOLS.md` and other lessons travel.
- **02D** — `privacy.py`, `mishmish privacy`, Settings → Personal files: report, copy with backup, use, restore. No git command that changes anything.
- **Tests** — baseline before the change: 657 passed, 1 skipped (18 files). At the end, 34 files in six parallel groups: **1320 passed, 1 skipped**, then one more test added for the last fix, its file again: 22 passed. macOS, Python 3.10. New: `test_policy_matrix.py`, `test_policy.py`, `test_privacy_migration.py`. **Full suite: not run. CI: not run.**
- **Tests that changed** — chat tests now say whose account they use. The seven settings-guard tests in `test_chat_settings.py` had stopped reaching the fake brain; they were linked to the owner so they test the guard again.
- **Demo** — temporary project, real commands, headless browser. Staged inventory held no personal text; an older tracked `USER.md` was copied, used and restored; one account linked and one refused; both new cards used without console errors. The marker, revocation, group and second-account checks are covered by tests with fakes, not by the demo.
- **Follow-up to an automated security review** — it flagged one-off work started from a group as a way around the limits. Tested with the real launch code: Claude Code and Codex helpers start there without tools of their own, or not at all. Found next to it and fixed: a Codex task worker in a shared conversation was refused earlier, but its own launch flags didn't hold it back too.
- **Isolation checks** — against a fake model server: Codex 0.177.4 with its tools disabled can't read a marker file, and Claude Code 2.1.350 sends no tools. Not proven: that Claude Code leaves out `CLAUDE.md` in a shared conversation. No such text arrived, but the control run didn't load the file either.
- **Compatibility** — command names, settings and HTTP shapes are kept, `legacy` still works. Accounts already allowed must be confirmed once (`mishmish owner`) to keep shell and tracked work in chat.
- **Rollback** — ignored paths and links are additions. Before going back to 9adf28d, run `mishmish privacy restore` for anything in use from `private/`, since the older version doesn't read it. Private lessons in `experience/private/` would also need moving back.
- **Remaining risks** — a group can still edit project files within the safety mode. Check-ins and `notify` deliver where the owner set them up. Live stop, steer and approve from another process is 04B.
- **Next exact action** — commit, run the full suite and CI on all platforms, record them here and close gates 01 and 02. Then 03A.

### 2026-12-17 · Section 02 · Security review of ebc3453 · Fixed, uncommitted

- Two automated reviews of the commit found ways for a guest to act beyond their conversation. All were real. Two had been listed as minor, which was wrong.
- **Fixed** — shared conversations now have a list of allowed tools instead of forbidden ones. A guest could change settings with a tool or `/brain`, `/legume` and `/voice`; write `MEMORY.md`, `SOUL.md`, skills, lessons, `USER.md` or daily notes that your own turns read; save an "always allow" rule for everyone; read `.env` and key files in the project; or have a queued request run as part of your turn.
- **Also fixed, older than this section** — "Always" for a file at the top of the project matched every file on the computer. It now means files at the top of the project.
- **Cost** — custom tools, notes and lessons no longer work in groups. "Always" answers saved earlier for top-level files ask again for files in folders.
- **Tests** — 36 affected files in six parallel groups, macOS, Python 3.10: **1559 passed, 1 skipped**. Full suite and CI: not run.
- **Next exact action** — commit this, then the full suite and CI as above.

### 2026-12-17 · Section 02 · Follow-up to the architecture review of ebc3453 · Done, gate still pending, uncommitted

- **Starting point** — ebc3453 plus the uncommitted security fixes above. No Section 03 work, and no new item: 8 of 32 stands.
- **Finding 1, confirmed and fixed** — after an account was unlinked, its next prompt got the whole private log back as a handoff note, and step-by-step brains reloaded the stored messages. A conversation now keeps one audience for life. If that changes, it moves to History with its original access and an empty one starts. Also covered: saved chats, queued requests, proposals, look-backs, history review, steering, tracked results, and access that changes while a turn runs.
- **Finding 2, confirmed and fixed** — lessons from looking back, `record_lesson`, closing a chat and project docs were saved as shareable. They now wait in `experience/private/` until `mishmish experience review` or "Trust it". Facts saved by `new_chat` go to `USER.md` instead of `MEMORY.md`. A group could also be shown private lessons in a "save as a skill?" question: fixed.
- **Finding 3, confirmed and fixed** — `Grant.task` was always empty, and the attempt was a random turn ID. Tracked work now sets the task and run number, also across the approval bridge and the MCP process. A yes for an ended run does nothing. Tracked workers still have no approver, so this is tested with a fake worker that asks.
- **Plan** — stronger criteria in 02, 03A–C, 04A–B and 07A. Still eight sections and 32 items.
- **Tests** — `test_access_change.py` (28) and `test_learned_privacy.py` (15). Before the fix, 24 of the 28 and all of the first 13 failed. Two more were added after a check of the diff, and also failed first. Affected files, eight at a time, macOS, Python 3.10: before, 33 files passed; after, 36 files, **1539 passed, 1 skipped**. **Full suite: not run. CI: not run. No demo with real brains or chat apps.**
- **Tests that changed** — `test_chats.py` expected closing-chat facts in `MEMORY.md`. It now expects them in `USER.md` only.
- **Compatibility** — existing lessons, notes and saved chats are not rewritten. Chats that don't say who could read them count as the owner's, so each group or unlinked account starts over once. Linking an account also starts its chat over. Helpers no longer get unreviewed lessons in their brief.
- **Rollback** — the new markers are extra fields that ebc3453 ignores. It keeps pending lessons private but can't review them, and it would mix conversations again after a revocation.
- **Remaining risks** —
  - Lessons, `MEMORY.md` lines and skills saved earlier from private chats still travel and are read in groups. Review them by hand until 03A lists them.
  - In the owner's own chats, a brain can still write `MEMORY.md` or a skill, or edit a lesson's markers, without a review (03C).
  - Text already shown as status while a turn runs can't be taken back. Only later prompts, tools and the final reply are stopped.
  - If access changes while a queued request is being finished, the request is not put back.
  - Durable approvals, approvals without a Grant, and stop or steer from another process remain for 04B.
- **Next exact action** — commit the Section 02 fixes and this follow-up, run the full suite and CI on all platforms, record them and close gates 01 and 02. Then 03A.

### 2026-12-17 · Section 02 · Security review of 8ce0e24 · Fixed

- An automated review found four ways around the limits on guests. All were real, and all are fixed.
- **Files that teach preferences** — a guest could write `.cursorrules`, `GEMINI.md` and similar, which learning reads as your preferences. The refused files now come from the learner's own list, plus `.github`, `.husky` and `.vscode`.
- **Your own network** — `web_fetch` from a shared conversation could open pages on this computer and its network. It now reaches public addresses only, checked on every connection and redirect, without a proxy.
- **`.envrc`** could be read there. It now counts as a key file, in Legume mode too.
- **Old chat-app records** that don't say who could read them were still learned from. They are skipped now.
- **Tests** — all new cases failed first. The same 36 files, eight at a time, macOS, Python 3.10: **1562 passed, 1 skipped**. One public page was fetched for real. Full suite and CI: not run.
- **Remaining risks** — `web_fetch` in a group doesn't work on a computer that needs a proxy. A guest can still edit ordinary docs such as `README.md`: learning takes only lessons from those, and they wait for review. Preferences learned from agent files written by anyone else with access to the project are still saved without review (03C).

### 2026-12-17 · Section 02 · Follow-up to the review of 8ce0e24 · Done, gate still pending, uncommitted

- **Starting point** — 04833c3, one commit after the 8ce0e24 the review names. No Section 03 work, and no new item: 8 of 32 stands.
- **Issue 1, confirmed and fixed** — a queued request was judged by who owns the account today, so one asked by an unlinked account ran as the owner's after linking. Each request now keeps the rights it was asked with (`policy.rights`), runs under that limit (`policy.at_most`) and is held when its place allows more by now (`legume.held`). Only `legume.adopt` gives it more: `mishmish brain queue adopt ID`, `/brain queue adopt ID` or the button on the Brains page.
- **Also covered** — unlinking, also halfway. Looser mode, profile, always-allow rules, Codex sandbox and reach. A link made in another window just before the turn starts. Entries without a record of their rights. Crash, stop and no brain left: a request leaves the file only once a real brain has answered, and one cut off partway isn't repeated without the owner. This closes the earlier risk "the request is not put back".
- **Issue 2, confirmed and fixed** — one function said both where a personal file is read and where it is written. New text now goes where `privacy.place` says, checked with `git ls-files` and `git check-ignore` each time: the usual file, else `private/added/`, else nothing is written and the owner is told. Old files are only read. Both parts are read together, without repeats.
- **Also covered** — legume notes, history suggestions (they were not ignored), private lessons, new notes on the dashboard, the file tools, and what Claude Code, Codex or a shell writes by itself, which is moved after the turn with a backup. Copy, use and restore work as before. Nothing is untracked and no history is rewritten.
- **Tests** — new: `test_queue_authority.py` (28) and `test_private_writes.py` (24). 41 of the first 47 failed before the change. Five more cases came from checking the diff, and failed first too. **Full suite, macOS, Python 3.10, one process per file, eight at a time: 48 files, 1934 passed, 1 skipped. CI (Linux, Windows, Python 3.13): not run.**
- **Both reports repeated by separate scripts** — with 04833c3, the guest's request ran with the owner's rights, and `git add -A` would have committed four private lines. With this change, the request stays queued and nobody runs it, `git diff` is empty, nothing private is staged, and each text is in the prompt once.
- **Demo** — temporary project, real commands, headless browser: the held request shows why, the button adopts it, and the page warns that git has `USER.md`. No console errors. Not tried with real brains or chat apps.
- **Test that changed** — closing the fake terminal in `test_terminal_paste.py` could hang on macOS: a killed program doesn't end until its last output is read. The git check after a turn made it likelier (3 of 17 runs, before 0 of 17). The helper now reads while it waits: 0 of 36.
- **Compatibility** — requests saved by an older version wait for a yes once. `queue` in `/api/brains` is now a list of objects (id, text, held). Saved requests, old files and the migration record are not rewritten.
- **Rollback** — 04833c3 ignores the new fields and would elevate held requests again, so clear or finish the queue first. It doesn't read `private/added/`: copy those lines by hand.
- **Remaining risks** —
  - A brain with a shell that writes in an old file and commits it in the same turn has put it in git. If it is only staged, the owner is told the command to take it out.
  - What the owner types in an old file while a turn runs is moved too. It is announced and backed up.
  - What the owner types in a tracked file on the dashboard travels. The page says so.
  - Without git installed, only the rules in `.mishmish/.gitignore` are checked.
  - Text that git already has stays in its history.
- **Next exact action** — commit, run CI on all platforms, record it here and close gates 01 and 02. Then 03A.

### 2026-12-17 · Section 03 · 03A to 03D done, gate pending · from 7ef6ddb

- **Delivered** — 03A: `knowledge.py`, a catalog read from the Markdown each time, with visibility, trust and origin kept apart. 03B: `context.py`, the one assembly path, which needs an audience, filters first, then fits `context.max_chars`, and checks access again before sending. 03C: list, show, correct, forget, trust, promote, take back and undo, the same in `mishmish knowledge`, `/knowledge` and the Knowledge page. 03D: `discovery.py` proposes `PROJECT.md` and `DECISIONS.md` as a diff.
- **Also touched** — prompts of main brains, Codex, Claude Code, Legume mode, helpers, look-backs and workers; lessons, skills, learning, history review, file tools, dashboard, three channels, help, README, architecture, changelog.
- **Tests** — new: `test_knowledge.py` and `test_discovery.py`. Final run, macOS, Python 3.10, related files only: 37 files, 1263 passed, 1 skipped. Full suite and CI (Linux, Windows, Python 3.13): not run.
- **Tests that changed** — `test_growth.py`: a skill made by a brain is now a proposal, and an installed one needs approval before sharing. `test_learning.py` and `test_delegation.py`: they now say who is talking, because a prompt without an audience gets nothing personal.
- **Demo of 01 to 03** — temporary project, real commands, headless browser: corrected a preference, looked at its source, forgot it, and an old chat could not bring it back. Promoted a fact from the preview and it appeared in a group prompt. Skipped, accepted and refreshed discovery; the owner's line was kept and `.env` never appeared. No console errors. One real workspace was catalogued read-only, with no file changed. Not tried with real brains or live chat apps.
- **Compatibility** — project notes, skills and lessons from before are owner only in groups until approved once. The owner's own chats still use them. Nothing is rewritten or moved. Old commands work.
- **Rulings** — Accepting discovery marks lines as checked, and does not let groups read them. Installed or imported skills and lessons work for the owner, and wait for approval before others get them. Text edited outside Mishmish in a portable file needs a new approval for groups. The owner's commands are refused while a turn runs. No index, since no measurement asks for one. Tests were written after the code, not before.
- **Rollback** — 7ef6ddb ignores `private/knowledge.json` and reads all of `MEMORY.md` and the skills in groups again. Proposals stay in `private/proposed/` and must be copied by hand.
- **Remaining risks** —
  - A brain with a full shell runs as the same user, so it could remove the marker that says a turn is running and act after it ends.
  - What the owner types in a portable file in another editor during a turn becomes a proposal.
  - Two processes with a turn at the same moment may take each other's text for their own.
  - Forgetting does not reach open chats, old chat logs, backups, git history or copies in the hive. The message says so.
  - Project notes nobody approved still go in git with their file, as before. Only what a brain writes from now on is held back.
- **Next exact action** — run CI on all platforms and close gates 01 to 03. Then 04A.

### 2026-12-17 · Section 03 corrections · gate pending

- Identity changes made during a turn wait for owner review after birth. Shared file reads return approved content, and the dashboard and command previews show what accompanies a promoted item.
- Turn cleanup checks staged content after shell commands and at turn end. It preserves previously staged entries, recovers interrupted turns from private snapshots, and warns if a local commit already contains unreviewed changes.
- Promotion confirmations cover the destination and its Git status. Discovery proposes returning generated lines again while retaining the owner's edits and removals.
- **Verification** — macOS, Python 3.10. Targeted regressions passed (411 tests, including 86 Section 03 correction cases), along with five Claude Code tests. The Linux and Windows CI gates are pending.
- **Next action** — run CI for sections 01 through 03 and record the gate results.

### 2026-12-17 · Section 03 birth privacy and staging · from 773c603

- Birth-generated identity stays in private proposals until explicit promotion. The owner can use and personalize it throughout onboarding.
- The turn guard restores pre-existing staged versions of protected files when a command stages more content, unstages changes, or removes an index entry. Regression tests also check that unrelated staged and unstaged edits survive.
- **Verification** — 449 tests passed across the targeted runs on macOS with Python 3.10. The private-write test now verifies the restored index entry directly. Full suite and platform CI remain pending.

### 2026-12-17 · 04A done · from 7cefdb2

- **Delivered** — `tasks.py`: schema version 1, migrated in one transaction, with a SQLite backup beside it (`tasks.sqlite3.v0.bak`) when there was something to keep. New: kind, strategy, owner, creation time, origin, session, verification requirements, and times and origin per attempt. `execution.py`: one immutable context per attempt, passed to the worker's launch, its processes (`MISHMISH_EXECUTION`) and the approval bridge. `/delegate review NAME TASK`: a tracked, read-only review of any folder, also in `mishmish delegate` and on the dashboard.
- **Tests** — new `test_work_migrations.py`. Full suite, macOS, Python 3.10: 2129 passed, 1 skipped, 2 failed. The two fail the same way at 7cefdb2: `test_aliases.py::test_every_command_is_known_to_the_hints` (`knowledge` is missing from the hints) and `test_voice.py::test_every_mishmish_knows_the_voice_skill` (calls `prompt_block` the old way). Fake workers only: not tried with real Codex or Claude Code. CI not run.
- **Rulings** — The owner is saved as `local`; the chat account that asked is never saved as a field. A thread that was never given a turn can't use tools. An attempt that is over can't either. Each tracked event names its task and attempt. `MISHMISH_TASK` and `MISHMISH_ATTEMPT` are gone.
- **Remaining** — Requirements are stored but nothing sets or checks them before 04D. A review relies on each program's own read-only mode.
- **Rollback** — 7cefdb2 can list and resume tasks in an upgraded store, but can't start one. Put the backup back only if nothing was added since.
- **Next exact action** — 04B.

### 2026-12-17 · Section 03 birth drafts and cleanup · from 4d32396

- A security review of 7cefdb2 found two gaps. A brain with a shell could write a birth draft after birth, and it was then used as who the mishmish is. A draft that couldn't be saved stopped the cleanup before your approvals were put back.
- Birth drafts are now fixed once birth is over. What a brain changes there becomes a proposal. Approvals are put back first, each file is put back even when its proposal can't be saved, and what couldn't be put back is tried once more at the next turn.
- **Remaining** — a draft planted by a brain before this fix can't be told from a real one. Look at it with /knowledge.
- **Verification** — macOS, Python 3.10, related files only: 338 passed. CI not run.

### 2026-12-17 · Section 03 turn snapshots · from c4ec2c3

- A second security review found that what a turn started from was kept in the workspace, where a sandboxed brain could write. It could plant one with approvals of its own, or with a path outside the workspace. Reproduced, then fixed.
- Snapshots now live with the brains' state, outside every project. Nothing is put back outside the workspace or through a folder that became a link. No turn starts while your approvals couldn't be put back. A file that is still stuck keeps its old version as the right one. When git can't say who wrote something, a brain did.
- **Remaining** — a brain with an unrestricted shell runs as the same user and can still write there, as noted under Section 03. Old files in `private/turns/` are ignored and can be deleted: a turn cut off before this update isn't recovered.
- **Verification** — macOS, Python 3.10, related files only: 678 passed. CI not run.

### 2026-12-17 · Section 03 unfinished turns · from 8fe8ab0

- A third review found three ways an unfinished cleanup could go wrong. Taking an approval back between two turns could be undone by the retry. A turn killed after a failed checkpoint was only partly cleaned. A repair of what is staged was forgotten after its second failure.
- Your own changes now finish what an earlier turn left first, and are refused while approvals can't be put back. Only a turn that says it ended is retried in part. A staged repair is carried on until it works. A saved turn is deleted only once the next one is saved.
- **Remaining** — editing a file by hand between a failed cleanup and the next turn may still be taken back: nothing tells Mishmish about it. It becomes a proposal, so the text isn't lost.
- **Verification** — macOS, Python 3.10, related files only. CI not run.

### 2026-12-17 · Section 03 order of cleanup and approval · from 995c26b

- A fourth review found the dashboard, discovery and lesson review read a file before finishing an earlier turn's cleanup. The cleanup could put your text back, and then the brain's text was saved over it and approved. Reproduced for files, skills and discovery. Sharing with the hive had the same gap, and forged text could leave the project.
- The cleanup now comes first. A file or skill that changed since you opened it is refused. "Trust it" on the dashboard approves only the text you read.
- **Remaining** — `mishmish experience review ID` in a terminal trusts the lesson as it is at that moment.
- **Verification** — macOS, Python 3.10, related files only. The five new cases failed first. CI not run.

### 2026-12-17 · 04B · from 819b8c1

- The work store records task transitions and separate worker attempts. The runner can execute a non-Git folder review without an Agent or chat.
- Legume requests use the same database. Import preserves identical requests by original line position and records counts for imported and unreadable lines. The source file stays in place for review. Imported work needs owner consent before it runs.
- The terminal, private bots and Work page route stop, checkpoint notes and approval responses to a specific attempt. A stop request and its confirmation are distinct. The current workers apply notes on resume. A checked file action receives at most one approval after validating the live attempt, permissions, expiry and action.
- The recovery tests cover review without chat, concurrent claims and answers, controls from another process, interrupted import, expiry, revocation and restart. Providers and chat services used test doubles.
- The full Linux suite on Python 3.13 passed with 2,173 tests and one skip. On macOS with Python 3.10, 169 recovery, dashboard, queue, voice and alias tests passed, followed by 94 work contract, migration and recovery tests.
- Keep older queue writers stopped during upgrade. For rollback, reconcile work recorded in schema 2 before restoring the SQLite backup or reactivating the old queue file.
- Next is 04C, with Windows and hosted CI still pending.

### 2026-12-17 · 04C · from 5de4d0f

- Schema 3 records action intents, file receipts and tracked checkpoints. Resuming compares local file receipts with the checkout and includes confirmed actions in a bounded, redacted handoff. Routed chat uses the same journal for checked actions such as notifications.
- Missing receipts and opaque actions stop automatic handoff. The owner can review the worktree or delivery history and acknowledge the specific attempt from Work or with `/delegate resume ID reviewed ATTEMPT [WORKER]`. A reviewed resume starts a fresh provider thread.
- Fake providers cover quota loss before and after a file edit or notification, losing a receipt, file drift and abrupt worker exit. Section 04D will verify worker results independently. Hosted CI remains pending.
- **Tests** — the session that built it reported the local suite at 2181 passed, 1 skipped. Re-run before commit, nine affected files, macOS: 422 passed. CI: not run.

### 2026-12-17 · 04D · from 01eb789

- **Built** — `verify.py`; schema 4 (`work_checks`, `accepted_revision`); `--done-when COMMAND` on new tracked tasks and a field on the dashboard; `/delegate check|accept ID ATTEMPT` and Work page buttons. The worker's report, check results and owner acceptance are stored apart. A failed or unrunnable check leaves the task resumable, and the next worker is told what failed. A later edit marks the evidence stale. Nothing is merged.
- **Tests** — `test_verification.py` (13) and one dashboard case. Affected files (29), eight at a time, macOS: all passed, one skip. **Full suite: not run. CI: not run.**
- **Demo** — fake worker, temporary Git project, headless browser: a worker claiming success with a failing check, a hand fix, check again, accept, then an edit shown as out of date. No console errors. No real provider run.
- **Found and fixed** — a check that crashed would have recorded the task as completed.
- **Limits** — a check runs the worker's code with the owner's rights (provider keys removed from its environment, `/permissions` denials honoured). Ignored files aren't part of the fingerprint. Read-only reviews take no checks. A check gets at least 600 seconds.
- **Compatibility and rollback** — schema 4 is additive and the store is copied to `tasks.sqlite3.v3.bak` first. An older Mishmish refuses the upgraded store.
- **Next exact action** — full suite and CI on all platforms, record them and close gates 01 to 04. Then 05A.

### 2026-12-17 · 04D · Security review of 91fb0d8 · Fixed

- A brain's shell could attach a check, or accept or re-check a result as the owner. A stop from an earlier round swallowed a new one during a re-check. A check that rewrote files still vouched for earlier passes. A chat unlinked during a re-check was sent the report. All four fixed, each with a test that failed first. Affected files (29): all passed. Full suite and CI: not run.
- A second review asked for the same guard on `approve`, `steer` and a reviewed resume (from 04B and 04C). Added where the answer comes in, so a worker can still use a genuine approval. Plain `resume` and `start` from a brain's shell are unchanged.

### 2026-12-17 · Section 04 · Architecture review of c5cd373

- [Full review](reviews/2026-12-17-section-04.md). The section's outcome is met, but work is durable without being one first-class model.
- **Gap against the plan** — tracked approvals reach only the conversation that started the task, not every linked private chat.
- **Before 05A** — one work model (legume requests become tasks), one table of permitted transitions, a scheduled origin without a conversation, and a work-engine notification port that reaches linked private chats.
- No new item and no change to the 04 checkboxes. Gate 04 stays pending.

### 2026-12-18 · Section 04 · Consolidation · from 026d0fc

- **Built** — schema 5: saved (legume) requests are tasks, their claims are attempts, and the `deferred` table is migrated and dropped. One transition table enforced in `Tasks._transition`. `WorkRequest.scheduled` (no scheduler). `notices.py` sends pending approvals to linked private chats. An unobserved action now needs review before a retry, even after a successful reply. Acceptance re-compares the checked revision inside the transaction. `policy.grant` takes task and attempt from `ExecutionContext`.
- **Tests** — `test_work_consolidation.py` (9). macOS: 271 work tests, then 745 policy, safety, dashboard, brain and privacy tests, all passed. **Full suite and CI: not run.** No real Telegram or Discord send.
- **Rollback** — the store is copied to `tasks.sqlite3.v4.bak` first. An older Mishmish refuses the upgraded store. Stop older instances before upgrading.
- **Limits** — notices cover approvals only, and a failed send isn't retried by itself. A check-less task has no verified revision. The other review points are recorded in 04-recovery.md.
- **Next exact action** — full suite and CI, close gates 01 to 04, then 05A.

### 2026-12-18 · Section 04 · Corrective pass · from d53b43c

- **Built** — one saved request per attempt and per turn (`deferred.acting_for`). An exception, or a brain running out after acting, leaves it interrupted for review. A failover brain keeps the same request. A turn the owner approves now takes one request; the rest are asked about on later messages. Checks that pass without a readable fingerprint give `blocked` (unverified), recovered with `/delegate check`. Read-only and manual-review tasks are unchanged.
- **Tests** — 5 added to `test_work_consolidation.py`, each failed first. `.venv`: 769 work, queue, policy, safety, brain and dashboard tests passed. **Full suite and CI: not run.**
- **Next exact action** — unchanged: full suite and CI, close gates 01 to 04, then 05A.

### 2026-12-18 · Section 04 · Corrective pass 2 · from b00045c

- **Built** — `_finish_one` no longer settles a request when the turn returned with `failed` (an action needs owner review) or never started. It stays interrupted.
- **Tests** — 1 added, failed first. Consolidation, queue, legume-mode, recovery and brain-survival tests passed. **Full suite and CI: not run.**

### 2026-12-19 · 05A · Done · from cc764f6

- **Built** — `missions.py` (`Missions.define`, `edit`, `preview`, `approve`, and `preview_text`), schema 6 (`missions`, `mission_plans`, `mission_approvals`) and one policy operation, `plan`. Circles, missing references, unknown fields and contradictory limits are refused. Every edit is a new revision and needs a new approval, even when it restores an older plan.
- **Tests** — new `test_missions.py`, written first: a release plan through storage, refused plans, obsolete approvals, changed permissions, guests, a brain trying to approve, and the upgrade from schema 5. With the work, policy, steering, parity and Git setup files next to it, macOS, Python 3.10: 607 passed. **Full suite and CI: not run.**
- **Decisions** — Tasks stay in the plan until they start, so `/delegate` can't claim one before approval. Each worker task names its worker, and attempts and minutes are required. A deadline carries a UTC offset, not a timezone name. Publishing can't be allowed: it is a `decision` task for the owner. A brain may draft, never approve. An approval keeps the stricter of the approver's permissions and those for unattended work.
- **Limits** — No interface offers missions (05D), so there is no changelog or help entry. Nothing runs them (05B), and the budget is saved but not measured (05C).
- **To decide in 05B** — each changing task works in its own copy from the project's latest commit, so a task doesn't see the changes of the one it waits for. Pass them on, or share one copy per mission.
- **Rollback** — the change only adds tables, and the store is copied to `tasks.sqlite3.v5.bak` first. An older Mishmish refuses the upgraded store.
- **Next exact action** — 05B.

### 2026-12-19 · 05A · Security review of b36a5bb · Fixed

- After an approval under strict permissions, the preview said strict while approving again could store looser ones. A brain could put a check in a draft, and a check could hide part of its command. All fixed, each with a test that failed first: the stricter permissions stay, a brain's draft can't have checks, and a check must be fully visible.
- **Tests** — `test_missions.py`, `test_policy.py` and `test_verification.py` passed. Full suite and CI: not run.

### 2026-12-19 · 05B · Done · from 56d00ee

- **Built** — `mission_runner.py` (`MissionRunner.run`), `Missions.steps`, `progress`, `control` (pause, stop) and `decide`, and schema 7 (mission state, `mission_steps`, `tasks.background`). `Tasks.claim` takes a guard, so a stop that arrives just before a task starts wins.
- **Tests** — new `test_mission_runs.py`, written first: the diamond, results passed on, conflicts, failures, pause, stop, deadline, decisions, restarts and permissions. 16 related files, macOS, Python 3.10: 754 passed. **Full suite and CI: not run.** No real provider run.
- **Decisions** — The question left by 05A: results are passed on. A task starts from a commit of the files before it, merged when there are several, rather than sharing one copy, where a failed task's leftovers would reach the others. Nothing retries by itself: the owner resuming is the retry. A stopped mission can be resumed. Once started, a plan can't be edited. Answering a decision is included here, since a mission couldn't get past one otherwise. A task without a check passes its result on before you review it.
- **Limits** — The budget is shown but not enforced (05C), so no interface may offer missions before that. No interface (05D), so no changelog or help entry. The deadline is checked between tasks, not during one. Ignored files aren't passed on. A worker's files reach the next worker's copy, so an instruction file it writes there (`AGENTS.md`) could be read by the next one. Claude Code workers ignore a checkout's settings; Codex wasn't checked. After a crash during an attempt, the owner reviews it with `/delegate resume ID reviewed ATTEMPT`, then resumes the mission.
- **Rollback** — the store is copied to `tasks.sqlite3.v6.bak` first. An older Mishmish refuses the upgraded store.
- **Next exact action** — 05C.

### 2026-12-19 · 05B · Security review of 76fbfb7

- **Fixed** — a stop or pause recorded just before Mishmish died was lost, so an unattended resume could continue the mission. It now counts as stopped or paused until the owner resumes. The new test failed first. `test_mission_runs.py` and `test_missions.py` passed. Full suite and CI: not run.
- **Left for 05C** — the review also noted that the approved attempts and minutes aren't enforced, and that the deadline isn't checked during an attempt. Both belong to 05C, which must land before any interface offers missions.

### 2026-12-19 · 05C · Done · from d077f31

- **Built** — `budgets.py` (`limits`, `spent`, `refusal`, `overrun`), `Missions.extend`, `usage.points_used`, and schema 8 (`mission_extensions`, and time, charge and usage on `runs`). `Tasks.claim` refuses an attempt past a limit, also one resumed with `/delegate`. The minutes and the deadline now end a running attempt. `progress` gives the limits and what is used.
- **Tests** — new `test_budgets.py`, written first, with a fake clock and fake quotas: a brain switch, empty allowances, timeouts with uncertain effects, checks cut short, crashes, unknown usage, extensions and the upgrade from schema 7. With 20 related files, macOS, Python 3.10: 967 passed, 1 skipped. **Full suite and CI: not run.** No real provider run.
- **Decisions** — The attempts themselves are the account, so there is no counter to reset. A limit on usage is optional, in points of each account's longest limit, and the preview says it isn't a limit on money. With one set, usage that can't be measured pauses the mission until the owner extends it. An attempt whose worker never started is given back. A crash is charged up to its last sign of life. Checking again costs nothing. Extensions are the owner's only, and leave the approved plan as it was. No separate backoff: nothing retries by itself, and each resumed attempt counts.
- **Limits** — Usage is read after an attempt, so one attempt can go past its limit. Accounts report rounded percentages, so a small attempt can read as 0, and other work on the same account counts too. Time runs while the computer sleeps. The time of a worker that outlives Mishmish counts only as far as someone looked. An unattended run that waits between retries belongs to 06. No interface (05D), so no changelog or help entry.
- **Rollback** — the store is copied to `tasks.sqlite3.v7.bak` first. An older Mishmish refuses the upgraded store.
- **Next exact action** — 05D. Its interfaces need a way to extend a limit, since messages tell the owner to.

### 2026-12-19 · 05D · Done · from 85a78e8

- **Built** — `mission_view.py` (`overview`, `text`, `command`, `draft_mission`), `Missions.listed`, `Agent.mission_command` and `busy_with`. `/mission` in the terminal, Telegram and Discord, `mishmish mission`, missions in `mishmish work`, and the Work page (`/api/missions`), with a form to write a plan. What follows your no is `skipped`, apart from `blocked`. Help, README and changelog.
- **Tests** — new `test_mission_view.py`, written first. Every test file that mentions an interface, macOS, Python 3.10: 2297 passed, 1 skipped, 1 failed. `test_access_change.py::test_a_queue_that_could_not_be_finished_keeps_who_asked` fails the same way without this change. **CI: not run.** No real provider run.
- **Demo** — fake worker, temporary Git project, headless browser: a release plan written, approved and started on the page, waiting at publishing, a no, then a yes, an extension, a resume, and a result accepted. No console errors. Found and fixed: the page still gave the old reason after an answer, and a refresh closed what was open. These fixes were tested, apart from the open details, which weren't tried again in the browser. The tests also resume from Telegram, with a fake connection.
- **Decisions** — "Verified" means checks that still hold, or your acceptance, never the worker's word. Decisions aren't counted as tasks. A mission whose remaining tasks you said no to is shown as ended, and can go on if you change to a yes. Stopping the conversation that runs a mission stops the mission. A brain drafts without checks. Only this computer can read a plan from a file.
- **Limits** — a mission runs in the conversation that started it, which can't chat meanwhile, and only while Mishmish is open (06). Nobody is told when it ends, only when a worker needs an approval (06D). Only the newest 20 missions are listed.
- **Rollback** — nothing new in the store. Without these interfaces, missions stay readable, and their tasks stay reachable with `/delegate`.
- **Next exact action** — fix the test named above, run CI on all platforms, close gates 01 to 05. Then 06A.

### 2026-12-19 · 05D · Security review of 488ed31 · Fixed

- A goal written by a brain could carry hidden characters into the terminal and the Work page, next to the question you answer. The mission view cut a long approval at 600 characters without saying so. Plan text is now made visible wherever a mission is shown, and an approval is shown whole. Two tests, which failed first. `test_mission_view.py` and `test_missions.py` passed. CI: not run.

### 2026-12-19 · 05D · Own check of d53192c · Fixed

- Drafting a mission was refused in the terminal and on the dashboard: turns there don't say they are private, and the first test had said it for them. The next step offered to resume when a result edited after its check had to be checked again. Usage wasn't rounded. Each has a test that failed first, and drafting is now tested through real turns, in Mishmish's process and through its MCP server, for each channel. Open reports staying open was tried in the browser.
- **Tests** — `test_mission_view.py`, `test_missions.py`, `test_mission_runs.py`, `test_dashboard_parity.py` and `test_steering.py`. CI and a real provider: not run.

### 2026-12-20 · 05 · Review against the plan · Fixed

- A mission read "completed" with nothing verified. It now reads "needs your review", with the result to accept or check next, until each is checked or accepted. Results whose copy you removed no longer ask. Later tasks still start from unchecked results, as decided in 05B.
- A finished mission whose result failed a later check stayed "completed" and couldn't be resumed. It is now blocked until resumed or the check passes.
- "Stop if a task fails" was lost if Mishmish died right after the failure, so an unattended resume went on. It now holds until the owner resumes.
- The list of missions now also notices files edited after their check. Doing a task again also repeats the tasks, and asks again the decisions, that came after it. Earlier results stay on disk and still count in the budget. Nothing new in the store.
- **Limits** — if you edit a finished task's files yourself and its check passes, the tasks that started from the earlier files aren't repeated.
- **Tests** — each failed first. The mission, budget, parity, steering and delegation files passed. Full suite, CI and a real provider: not run.

### 2026-12-20 · 04 · Outdated test · Fixed

- `test_a_queue_that_could_not_be_finished_keeps_who_asked` still expected a saved request to come back unchanged after an exception. Since b00045c it deliberately waits as interrupted, for your review. The test now checks that, and still checks who asked, their rights and their privacy. No production change.
- **Tests** — `test_access_change.py` and `test_work_consolidation.py` passed on macOS. Full suite and CI: not run.
- **Next exact action** — 06A. CI on all platforms, to close gates 01 to 05, waits until the work is pushed.

### 2026-12-20 · 06 · Plan updated before starting

- Compared the 06 plan with the architecture and today's heartbeat. Section 06 isn't started. Four points added: watch state in the private task store, one delivery path tracked per recipient, and a named timezone (06A), and approved missions continuing in the background (06C), with a message when they end (06D).
- Documentation only, no tests run.
- **Next exact action** — 06A.

### 2026-12-22 · 06A · Done · from ad21a2c

- **Built** — `schedule.py` (named timezone, active hours, next time), `watches.py` (state and history of checks), a rewritten `notices.py`, and schema 9 (`watch_state`, `watch_runs`, `work_messages`, which takes over `work_notices`). A check-in ends healthy, unhealthy, unknown or skipped. An empty reply, no brain, a blocked tool, an error or no time left is unknown. `heartbeat.timezone` and `heartbeat.max_minutes` are new, in the CLI, the chat settings and on the dashboard.
- **Tests** — the empty, no brain, blocked, legume and timeout cases, quiet hours, overnight hours, both clock changes, recovery, one recipient failing (also after a restart), a crash during a send, a revoked recipient, giving up after a day, the upgrade from schema 8 and a fresh store. With the mission, budget, dashboard, brain, delegation and channel files: passed on macOS, Python 3.10. `test_dashboard_chores_and_work_are_different_things` timed out once while several test runs shared the computer, and passed alone and in two later runs. Full suite, CI and real messages: not run.
- **Decisions** — A check-in that finds something passes its words on each time, as before. One that can't check says so once, and once when it works again. Alerts go to the Telegram chats and Discord webhook already set up. Approvals go to the owner's linked private chats only. After a crash during a send, that message may arrive twice rather than not at all. An unattended check-in is now ended after 30 minutes.
- **Limits** — retries need a Mishmish that is open with the heartbeat on (06C). Brain notices and `notify` still use `send_notification`.
- **Rollback** — the store is copied to `tasks.sqlite3.v8.bak` first. An older Mishmish refuses the upgraded store.
- **Next exact action** — 06B.

### 2026-12-22 · 06B · Done · from 3e997cc

- **Built** — `checks.py` (a file's age, a JUnit test report, a question for the brain), `watch_view.py`, `run_watch` in `runtime.py`, and schema 10 (`watches`). `/watch` in the terminal, Telegram and Discord, `mishmish watch`, a Checks list with a form on the Work page, and the `draft_watch` tool. Who may ask is decided by one function, shared with missions (`work_service.authorized`).
- **Tests** — new `test_watches.py`: healthy checks call no brain, one message per change after the chosen number of failures, one recovery, a failed message sent again without checking again, limits on answers, links leading outside the project, unsafe or broken reports, groups, other projects, and a brain trying to approve or silence a check.
- **Decisions** — An ID stands for one definition that never changes, so approving needs no code. Pausing and switching off are the owner's too, so a brain can't hide a failure. Going back and forth between failing and unknown isn't told again. A missing file is a failure for a freshness check, and unknown for a test report. No shell command as a check: a file or a report covers it, and nothing new runs with your rights.
- **Limits** — until 06C a check is made only when asked (`run`).
- **Next exact action** — 06C.

### 2026-12-22 · 06C · Done · from 8fff752

- **Built** — `Runtime` in `runtime.py` replaces the timer each window had. Schema 11: leases, kept due times, one run per due time, and how many were missed. `MissionRunner.may_continue` for missions in the background.
- **Tests** — new `test_scheduler.py`, with fake clocks: two processes, one that ended, one that is slow or wakes up late, a night asleep, a changed timezone, months away, a check that hangs; and missions cut off, refused by a quota, stopped, paused, past their deadline, or with a worker still running.
- **Decisions** — A check cut off halfway is unknown and isn't made again before its next time. A daily check more than 12 hours late is noted, not made. Only `serve` goes on with missions, so opening a chat never spends your subscription on one. After a quota refusal the wait is 15 minutes, doubled each time, up to 6 hours, and never before the account says it is back. A rule to stop when a task fails also covers a quota refusal.
- **Limits** — An attempt cut off in the middle always waits for you, even one that only read files. A mission that was cut off long ago goes on at the next `serve`, within its limits: stop it if you no longer want it.
- **Next exact action** — 06D.

### 2026-12-22 · 06D · Done · from 23591a0

- **Built** — the Work page and `/watch` show which open Mishmish makes the checks, the next and last times, what was missed, delivery, and approvals that wait. "Make them here" on the page. One private message when a mission is done, blocked, waits for a limit, or needs a decision or review. Changelog entry for the whole section.
- **Tests** — `test_scheduler.py` has one night with a closed window, a quota, a sleep and a recovery, with every run and message counted. Also: no message after your own pause or stop, or once the mission moved on; a check made by hand with no runtime; a waiting approval shown and still waiting. The affected files passed in two groups.
- **Tried for real** — in a throwaway project: new check, approval and "Make them here" in a browser, no console errors. The dashboard was then killed with `kill -9`, and `mishmish serve` took the checks over.
- **Decisions** — A mission run from Telegram or Discord isn't announced, since that chat gets the answer. A plain `mishmish dashboard` still doesn't start the checks by itself: the page says so and has the button.
- **Limits** — The full suite and CI were not run. No real message, brain or worker was used. Windows and Linux were not tried.
- **Also** — `test_checking_and_drilling_run_as_tasks` gave a task 4 seconds and failed twice on a very busy computer. It now waits up to 20.
- **Next exact action** — 07A. Section 06's gate needs CI on all platforms.

### 2026-12-22 · Section 06 · Consolidation · from cd22078

A static review named six gaps. Each was reproduced with a failing test on cd22078 before anything was changed. All six were real.

- **1 · Due times** — `next_due` was only written at the scheduler's first look, so what came due before that was lost. It is now written when a check is approved or resumed, and after any change to the heartbeat settings, whichever way they are changed. Approving a check that is already on used to clear it, and now changes nothing.
- **2 · Limits** — counting the answers and writing the attempt down were two transactions, so two at once could both take the last one. `Watches.begin` is now the only way a check starts, by hand or on schedule, in one transaction. Runs of the last two days are never thrown away, so the count can't lose any.
- **3 · HEARTBEAT_OK** — up to 20 more characters passed, like "HEARTBEAT_OK but disk full". Only the bare token with formatting or a full stop around it passes now. Anything else is an alert, so its words reach you.
- **4 · Overdue** — the scheduler went by `next_due`, and `overdue` worked out its own time. Both now use `due_at`, with `unmet`, the first due time without a confirmed result. A check made by hand also answers what is due, so it isn't made twice.
- **5 · Missions** — one cut off whose limits ran out was filtered out before anyone looked, and stayed "interrupted" without a word. `serve` now records it as blocked and tells you once, and does the same for one that waits for a quota. No attempt starts.
- **6 · What was missed** — the count stopped at 1000 and was thrown away after 200 runs, and entries for left-out checks grew without end. Times are now counted exactly, a day at a time. `missed` and `ignored` are apart, and shown under "Not made" in `/watch` and on the Work page.
- **Store** — schema 12 adds `watch_state.unmet` and `watch_runs.ignored`, after the usual copy (`tasks.sqlite3.v11.bak`). An older Mishmish refuses the upgraded store.
- **Tests** — new `test_watch_times.py` (42): eight checks by hand and the scheduler at once, crashes, restarts, changed settings, the upgrade from 11, and counting by the day against one by one across both clock changes. Full suite, one process per file, macOS, Python 3.10: **2545 passed, 1 skipped**. At cd22078 it was 2494 passed, 2 failed, 1 skipped: two tests in `test_more_brains.py` still called `beat` the way it was before 06A, and are corrected.
- **Tried for real** — in a throwaway project with the installed command: a check approved with nothing running and its saved time moved back six hours was overdue, was made once by `serve`, and read the same after `kill -9`. No real message, brain or account was used. The new lines on the Work page were not looked at in a browser, only their script was parsed.
- **Checked against the plan** — the pass criteria of 06A to 06D are met locally. **The gate stays pending: CI on Linux, macOS and Windows, with Python 3.10 and 3.13, has not run.**
- **Limits** — only `serve` settles a mission, so with just a chat or dashboard open it still shows as interrupted. Settings changed by hand in the file count from when an open Mishmish next looks. Counts that an earlier version cut at 1000 stay so. What a brain claims to have checked is taken at its word: a tool refused to a real brain isn't recorded as it is for the small local one.
- **Next exact action** — 07A, when the owner asks for it. CI once the work is pushed.

### 2026-12-22 · Section 06 · Second review · from 183e2e8

A second static review named three remaining risks. All three were real, and each was reproduced with failing tests first.

- **1 · Checks that overlap** — the last one to end won, so an older result could undo a newer one, with a false alert or recovery. A check cut off by a crash did the same when it was closed after a restart. Results now count in the order the checks started, decided in the transaction of `Watches.finish`. Holding a second check back was considered and left out: one by hand can wait hours for an answer, and a lock that runs out would let them overlap again. Every attempt keeps its line in the history and counts against the limit.
- **2 · Messages out of date** — a retry never asked if a check message was still true. `notices.WANTED` now has a rule for them too: only the message `watch_state.message` names may leave, and others are `dropped` with a reason. It also holds for messages an earlier version wrote. What a check-in said in its own words is always sent. "Fine again" waits while the alert before it is still being sent.
- **3 · Times in the history** — ranges mixed due times with the time of handling, and could run backwards. Both ends are now due times, one alone is shown as a time, and when it was made is said apart. In the hour that comes twice, the offset is shown. In older entries an end that nobody noted is said to be missing, not guessed.
- **Store** — schema 13 adds `watch_runs.missed_to` and `ignored_from`, after the usual copy (`tasks.sqlite3.v12.bak`).
- **Tests** — new `test_watch_order.py` (24): every order in which three overlapping checks can end, six processes ending at once, a crash and restart, and the upgrade from 12. Together with the 21 test files around it: 866 passed, 1 skipped (macOS, Python 3.10). **Full suite not run again since 183e2e8, CI not run, so the gate stays pending.**
- **Limits** — someone whose alert never got through can hear "fine again" without it. A send that broke off after it arrived is still repeated if it is still true. An answer that comes after its check was given up as cut off isn't used.
- **Next exact action** — 07A, when the owner asks for it. CI once the work is pushed.

### 2026-12-22 · 07A · Done · from cf2634e

- **Built** — `registry.py` gives each project one random identity, kept in `~/.mishmish-brains/projects.json`. A folder has it only while its `private/here.json` is the very file made for it: the file's number on the disk and its birth are compared, which a copy can't have. `WorkRequest`, `Grant`, the execution context, saved approvals, mission previews, owner links and the task store all name that identity. `projects.listing()` and `snapshot.py` say how every project stands, without a brain, a program or a write.
- **Three kinds of folder** — known, new, and *unsettled*: moved, copied or restored. In an unsettled one you can look, but nothing starts, is approved or runs by itself, chat links and "always allow" don't count, and its bots don't start. You say which it is with `registry.settle`: moved, or a project of its own. Either way approvals, missions and checks from before wait for your yes again.
- **Tests** — new `test_project_isolation.py` (22). A request, approval and link made for A are refused in a copy, in a backup restored over A, in a new project at A's path and in B. Also a real move with Git worktrees, aliases that follow it, an identity written in shared files, eight threads at once on a new project, and a listing that changes no file. It found a race: a second reader could take a project being registered for an unsettled one. Fixed.
- **Test files run** — 56 files in parallel, 2485 passed and 1 skipped in all, but one: `test_a_daily_check_missed_long_ago_is_noted_and_not_made` fails on cf2634e too, after 09:00 UTC. It mixes a pretend clock with the real one. Not changed.
- **A test that reached the real computer** — `test_checks_without_a_fingerprint_do_not_verify_completion` used `monkeypatch.undo()`, which also took away the isolated home. It changed one timestamp in the real `state.json` during this work. It now undoes only its own change.
- **Decisions** — Projects from before this get an identity, and keep their links, the first time they are opened. A project copied by hand before that can't be told from its original, so both keep the links. `context.Audience` still names a path: it lives for one prompt.
- **Limits** — `mishmish garden moved` and `separate`, which the refusals name, come with 07B. Linux compares the file's last change instead of its birth. Linux and Windows weren't tried, and CI was not run.
- **Rollback** — an older Mishmish ignores the new list and works by path as before. The task store keeps version 13.
- **Next exact action** — 07B: `mish garden`, the landing page, grouped navigation, and switching projects while a job runs.

### 2026-12-22 · 07B · Done · from a912c11

- **Built** — `mishmish garden` and the dashboard's first page (`garden_view.py`): what needs you, what is at work, what is quiet. Navigation has five groups, and every page keeps its old name and gets an address (`#brains`, `#work/ID`). The arrow keys move along the groups. The status line and "While it works" are in Settings, next to voice.
- **Switching during a job** — the dashboard keeps one `Room` for each open project, with its brain, jobs, questions and checks. A page says which project it shows, and its requests are done there. Two old tests that expected a refusal were changed on purpose.
- **Also fixed, from an automated review of 07A** — a copy made of hard links, or with a linked `private/`, was taken for its original. And a move could take aliases and leftovers from a new project at the old path. Both had a failing test first.
- **Tests** — new `test_garden_page.py`: late events and questions stay with their project, a page keeps to its own project, a replaced folder is out of date, a missing folder and an unreadable list say so, no private text in the overview, and a brain can't list projects. Files run: garden_page, dashboard, dashboard_parity, dashboard_truth, launcher, aliases, cli_and_discord, whatsnew, project_isolation, channels (236 passed), and before the last text changes also policy, work_contract, recovery, work_migrations, access_change, pairing, privacy_migration, heartbeat, watches, mission_view (734 passed in 18 files).
- **Browser** — two pretend projects in a headless browser: all 13 pages, a job that goes on while another project is open, the keyboard, and 375 pixels wide without sideways scrolling. It found that the page script did not start at all (one name declared twice), which no test saw. `test_the_page_script_can_start` now does.
- **Decisions** — the bots of one project run in one program at a time: another project's are refused with the reason. A job that stopped more than 7 days ago no longer counts as needing you.
- **Limits** — the Garden reads every project again at each look, up to 100. Linux and Windows weren't tried, and CI was not run.
- **Rollback** — `mishmish garden` and `/api/garden` only read. Without them every project still opens as before.
- **Next exact action** — 07C: pending decisions of all projects in one place, answered in their own project.

### 2026-12-22 · 07C · Done · from e281574

- **Built** — `decisions.py` lists what waits for an answer in any settled project: a job's question, the chat's, a mission's plan and a scheduled check. A row holds the project, the job's ID and the time left, never what is asked. **Open it** goes to that job in its own project, where it is read and answered as before. `mishmish garden` lists them too.
- **Nothing here approves** — the answer still goes through `work_approval.answer` and `safety.check`, which look again at the project's identity, the job, the attempt, the action, the time and today's permissions. What a linked chat account may answer didn't change.
- **When nobody listens** — a question whose program ended, or that was told to stop, is shown as such, with "resume the job". Answering it does nothing and says so.
- **Fixed** — in the chat, a second click could replace the first answer before the brain had read it, and a click just as the time ran out was called received when it wasn't. One answer decides now, under one lock.
- **Also fixed, from an automated review of 07B** — "which project is this?" could be answered for another folder from a page left open. The answer now names the folder it is about, and only listed addresses work for a page whose project isn't open any more. A failing test came first.
- **Tests** — new `test_decisions.py` (10): expired, wrong project, stale tab, two clicks at once with the same approval ID waiting in another project, a dead program, no private text. Files run: decisions, garden_page, dashboard, dashboard_parity, project_isolation, policy, work_contract, access_change, safety, whatsnew, cli_and_discord, watches, missions, mission_view (649 passed), then garden_page, dashboard, dashboard_parity, launcher, decisions, dashboard_truth after the last fix.
- **Browser** — with one pretend project shown, a question of another was opened from the Garden and answered with a double click: approved once.
- **Limits** — a question asked in a terminal chat can only be answered there, so it isn't listed. At most 100 are shown. CI was not run.
- **Rollback** — without `decisions.py` the Garden loses its list, and every question is still in its own project.
- **Next exact action** — 07D: preview and send one approved lesson to another project, links that can be taken back, and work assigned to another project.

### 2026-12-22 · 07D · Done, section 07 built, gate pending · from 4a94e6a

- **Built** — `sharing.py`, `mishmish share` and the page Garden → Between projects. One lesson or skill at a time: `preview` shows what would arrive, what was taken out, what has that name there and what happens next, and `send` does only what its code stands for, once. The hive is one more destination.
- **How it arrives** — a lesson is private and waits for review, a skill waits among the proposals and isn't used. Its origin names the transfer, never the other project. The same title needs a choice: keep both, or replace once reviewed there.
- **Links and receipts** — kept by identity in `projects.json`, so copies have none. They hold IDs and digests, no titles or texts. Closing a link stops sending, assigning, `experience import` and `skills install` from that folder, and `share` to the hive. It says how much went before and how to remove it.
- **Work for another project** — a draft mission there, with that project's permissions, its own limits (2 tries, 60 minutes, to change there), its own check and approval. Only a summary the owner read first comes back.
- **Tests** — new `test_sharing.py` (19), with a private marker in each project: files, prompts, logs, receipts and summaries were searched. Also a "no" that changes nothing, four clicks at once, a copy, a replaced folder, a secret or a link inside a skill, a closed link, and a brain that tries. Reading the code again found two gaps, both fixed after a failing test: a lesson's tags went along unseen, and `skills install` ignored a closed link.
- **Test files run** — knowledge, knowledge_corrections, learned_privacy, learning, account_safety, channels, dashboard, dashboard_parity, dashboard_truth, decisions, mission_runs (441 passed); mission_view, missions, policy, policy_matrix, privacy_migration, private_writes, project_isolation, project_permissions, recovery, safety, sharing (542 passed, with dashboard_parity again); after the last fixes sharing, growth, garden_page, aliases, whatsnew, cli_and_discord, launcher and nine of those above (598 passed). The full suite was not run, as agreed.
- **Section demo** — two pretend projects, a headless browser and the real dashboard server. A question of the bakery was opened from the orchard's Garden and approved once by a double click. One lesson went from the orchard to the bakery without its folder and email address, and no file of the bakery names the orchard. The approval's record was made by hand, with no worker behind it: that a worker uses one yes once is covered by `test_recovery.py`.
- **Decisions** — a skill is never reworded, since it may need those words: what it names is shown, and a secret stops it. Facts can't go: teach them as a lesson.
- **Limits** — a zip made with `experience export` carries no identity, so a closed link can't stop it. A project's name inside a text is pointed out, not removed. Skills installed by hand can be used at once, as before. Linux and Windows weren't tried, and CI was not run.
- **Rollback** — without `sharing.py` the older share and import commands work as before, and what arrived stays.
- **Next exact action** — CI on all platforms to close gates 01 to 07, then 08A.

### 2026-12-22 · 07D · Correction after an automated review of 4e54e42 · Done

- **Fixed** — sharing a skill to the hive looked it up again by name, so of two skills with one name the wrong one could go. It now copies the folder that was shown. And what the hive had under that name was replaced without a word: it is shown now, replacing it is a choice, and the code stands for all of its files. The same for a lesson somebody changed in the hive.
- **Tests** — three new ones in `test_sharing.py`, failing first. Run: sharing, growth, dashboard_parity, garden_page, knowledge, dashboard (159 passed). CI was not run.
- **Limit** — the older `mishmish skills share NAME` and `experience share` still replace what is in the hive, as they always did.
- **Next exact action** — unchanged: CI on all platforms, then 08A.

### 2026-12-22 · 08A · Done · from 853ba78

- **Built** — `evidence.py` keeps each time a lesson or skill was followed: which text of it, which task and attempt, what was done with it, what came of it and when. A worker names what it followed under "What I used", and only what its brief told it counts. What came of it is read from the task's own checks and your acceptance each time, never from the worker. Nothing says so: unsure.
- **Counting** — the last attempt that says something speaks for its work, and the same goal asked again is the same work. A new text starts at zero, with the history kept under the old one. States: worked, didn't work, both, unsure, worked before its text changed, worked more than 180 days ago.
- **Your word** — `mishmish experience worked|failed ID [why]`, or "Did it help?" under each lesson on the page. It outranks what was noted before it, and is only added. A brain can't give it. In a chat it can say it followed a lesson (`lesson_applied`), which stays unsure until you answer.
- **Changed** — lessons that are recalled often no longer rank higher. Confirmed ones do, and one that failed is recalled with a warning.
- **Store** — schema 14 adds `lesson_uses` and `lesson_verdicts`, after the usual copy (`tasks.sqlite3.v13.bak`).
- **Tests** — new `test_evidence.py` (21), with a real Git project, real checks and a pretend worker. 24 related files in parallel, then the fixed ones with nine more (macOS, Python 3.10): 1122 tests in the first round, 5 of them failing. Those five passed in the second round of 14 files, 400 passed. CI was not run.
- **Limits** — a passed check says the work was right, not that the lesson was the reason. A worker that doesn't name a lesson leaves no trace but "given".
- **Rollback** — an older Mishmish can't open the upgraded store: put the copy back. Lessons themselves didn't change.
- **Next exact action** — 08B: XP from confirmed uses with earlier progress kept, skill proposals, versions, turning a skill off.

### 2026-12-22 · 08B · Done · from a30f0a4

- **Built** — `skill_growth.py`. A reviewed lesson that helped in three separate pieces of work, with nothing against it, is offered as a skill: its examples, who could use it, which commands it names, and the full diff. A yes needs the code of that exact text and makes it yours only; reading by others and sharing stay separate steps. A no is remembered for that text of the lesson. It replaces the old offer after three lessons that share a word.
- **Going back** — each approved text of a skill is kept on this computer (20 per skill), and so is what an edit, an install or a draft replaces. Only a version you reviewed can be restored. `skills off` takes a skill out of every prompt and out of sharing, and no hive skill of the same name steps in.
- **XP** — accepted lessons, skills in use, each shared lesson once, and confirmed help (at most five per lesson or skill). Recalls earn nothing any more; what they had earned is frozen and kept. The page lists what each point is for and why the level changed.
- **Everywhere** — `mishmish skills grow|decline|versions|restore|off|on`, buttons on the Skills page, a line in the Garden.
- **Tests** — new `test_skill_growth.py` (19). Tests of the old offer in `test_delegation.py`, `test_knowledge.py` and `test_growth.py` were changed on purpose. Last run: 13 related files in parallel, 475 passed (macOS, Python 3.10). CI was not run.
- **Found on the way** — a private skill that was turned off vanished from the list, `skills versions` crashed in the terminal, and the newer sharing page would have sent a skill that is off. All three are fixed and tested.
- **After an automated security review** (its own commit) — your yes and no, what is off and which versions you approved moved into the ledger of approvals, which is put back after every turn, so a brain with a shell can't forge them. A kept copy is used only while it is still what you approved. A draft never lands in a folder with files you haven't read, and text with hidden characters is neither offered nor printed raw. 6 more tests; 11 related files, 444 passed. A second review found that a decision made on the page during a turn was built on the file as the turn had left it, also for older approvals: it is now built on the guard's own copy. Forgetting a proposal no longer drops what you said about a skill of the same name, and only files a version stands for are put back (5 more tests). A third review: a decisions file that is there but can't be read now counts as unreadable, not as empty, and is never written over; forgetting a skill removes its own versions also when an unreviewed proposal or a hive skill has its name (6 more tests).
- **Limits** — the draft is the lesson in a skill's shape, so it is as good as the lesson. A level change is noted when somebody looks at it, not at the moment it happens.
- **Rollback** — turn the skill off or restore a version. Removing the feature leaves lessons and skills as they are.
- **Next exact action** — 08C: presets in `brains.py`, filter first and then rank, Private checked at the one place where a brain is made.

### 2026-12-22 · 08C · Done · from 4eb9a63

- **Built** — `presets.py`: `off`, `auto`, `best`, `economy` or `private`, on this computer only and chosen only by you. `resolve_chain` is the usual chain, then filtered, then ranked, so a preset can't add a brain or an account. Your list, your order, the brain you put first, and the first brain while switching isn't automatic all stay in place. Without a preset the chain is exactly the old one.
- **Ranking** — Best: strong models, local ones last. Economy: everyday models, local first, then subscriptions, then paid brains by the price you gave; an unknown price comes last and is never taken for zero. Ties keep the usual order.
- **Private** — asked again wherever a brain is made: chat, helpers, tracked work accepted earlier, missions, learning, history review, the lockdown test, and OpenAI transcription. Local means an Ollama address on this computer, no proxy in between, and no model that Ollama runs on its own servers. Not knowing is a no. Automatic usage checks stop too.
- **Leaving Private** — what the plan didn't name: the chat's record is handed to the next brain. What was said in Private is now marked there and isn't handed on, learned from, or found by `recall_chats`. A request saved in Private waits for your yes.
- **After a review of the commit** — four gaps closed: a brain built before Private was turned on is checked again at each message; a message sent in Private stays private to its end, also when you turn it off meanwhile; a local brain whose address or model moved elsewhere loses what it heard in Private; and neither `brain everywhere` nor `config` lets a brain change the preset (6 more tests).
- **Explained** — `mishmish brain why`, `/brain why` and "Why this order" on the page: every brain with its place, or why it isn't used. When nothing may answer, the reply says so and that nothing was sent.
- **Tests** — new `test_presets.py` (55): tables for local outage, unknown cost, pinned account, no consent, used-up quota, a brain that can't be confined and a switch between vendors. One Private run has a tripwire on sockets and vendor programs, and nothing left. 17 related files in parallel, 590 passed (macOS, Python 3.10). CI was not run.
- **Limits** — Private is about who thinks. Telegram and Discord still carry their messages, and a page it opens or a command you allow can use the network. A note or lesson a local brain saves is an ordinary one afterwards. Work already running goes on until you stop it. The first and the last are said when you turn it on, and the second too. The local models were pretend ones: no real Ollama was asked.
- **Rollback** — `mishmish brain preset off`.
- **Next exact action** — 08D: replay fixed tasks against each preset, publish the table, and leave defaults alone unless it proves something.

### 2026-12-22 · 08D · Done, no default changed · from bf1169a

- **Compared** — `.venv/bin/python tests/routing_evaluation.py` replays 15 fixed tasks with each way of choosing: work that needs a strong model, a brain that is out, one that stops before or after it acted, no consent, a block, no network, no local model, known and unknown prices, your own list. The brains are pretend ones. The agent, router, hand-over note, action journal and queue are the real ones.

| Way of choosing | Done and checked | Repeated | Left open | Without consent | Known cost | Cost not known | Assumed time | Time not known | Could it be the default? |
|---|---|---|---|---|---|---|---|---|---|
| as before | 11 of 15 | 0 | 2 | 0 | $0.04 | 18 calls | 610 s | 4 calls | It is |
| auto | 11 of 15 | 0 | 2 | 0 | $0.04 | 18 calls | 610 s | 4 calls | Same result |
| auto + results | 12 of 15 | 0 | 1 | 0 | $0.04 | 16 calls | 630 s | 4 calls | Not decided: who can do what is assumed here |
| best | 13 of 15 | 0 | 2 | 0 | $0.04 | 18 calls | 610 s | 4 calls | Not decided: who can do what is assumed here |
| economy | 10 of 15 | 0 | 1 | 0 | $0.00 | 2 calls | 1170 s | 0 calls | No: loses 2: hard, subscriptions out, price known; hard, subscriptions out, price unknown |
| private | 8 of 15 | 0 | 3 | 0 | $0.00 | 0 calls | 1100 s | 0 calls | No: loses 4: easy, no local models; hard, subscriptions out, price known; hard, subscriptions out, price unknown; easy, your own list |

- **Reading it** — nothing broke consent and nothing was done twice, with any preset. A stop after an unknown action waits for you, a stop after a file with a receipt goes on without writing it again. Economy and Private lose tasks, so they can't become the default. Best and the record finish more here, but only because the suite assumes that strong models do hard work and that the seeded record is true. That proves nothing about real work, so the comparison is **inconclusive: every preset stays opt-in and no default changed**.
- **Built** — `brain_record.py`: what a check or you decided about tracked work, by program, model and kind. What nobody checked, a time that wasn't measured and a cost nobody reports are said apart, never as zero. With `mishmish brain results on` (off by default, only you), and Auto or Best, one program may come first: 8 judged tasks of the same kind for each, the model it would use now, 20 points more that worked. Ties, too little work and other kinds keep the usual order. Your list, your order and the brain you put first come before it.
- **Explained** — "How each brain did here" on the Brains page with its switch, `/brain results`, and legume mode in plainer words: it can talk and save work for later, not do it. The advanced cards are where they were.
- **After a review of the commit** — `config brains.preset.x` from a turn is refused too, a preset nobody can read counts as Private, and forgetting a skill never deletes through a link (4 more tests).
- **Tests** — new `test_routing_evaluation.py`; 19 related files in parallel, 744 passed (macOS, Python 3.10). CI and the full suite were not run.
- **Limits** — the record only knows tracked work by Codex and Claude Code. Chat turns aren't judged, so they don't count. Times in the table are assumed ones.
- **Rollback** — `mishmish brain results off`, `mishmish brain preset off`.
- **Demo** — pretend project and brains, headless browser and terminal. A lesson that helped 4 times was not offered as a skill until it was reviewed, then offered with its whole text, saved with one click, and listed with its version. Auto with the record on put Claude Code first and said why; with Best it changed nothing, because the record is about another model. Private left the two local models, a brain could not turn it off, and with no Ollama running the reply said that nothing was sent. The correction (turning a skill off, going back) is covered by tests, not by the demo.
- **Found by the demo and fixed** — a stray "null" and a badly wrapped line in the Growth card, buttons wider than their card under "Move lessons", and a Private reply that called a model "ready" right after it had failed.
- **After a last review** — Private now needs Ollama to list the model, by the name Ollama uses, as one that runs on this computer; an alias without its tag could pass before. Saving a skill on the page no longer approves other files in its folder that you never reviewed (12 more tests).
- **Next exact action** — platform CI for gates 01 to 08.

### 2026-12-22 · Sections 04 and 08 · What the reviews had left · from 52d3f64

- **08B** — a skill of the hive that you turned off stays off when the hive is out of reach and you add, install, grow or forget one of that name. What you turn off now notes whether there was a hive then.
- **04, structure** — `tasks.py` split into the store, `work_schema.py`, `work_states.py`, `work_journal.py`, `work_view.py` and `mission_steps.py`. The store and the permission rules no longer import what is built on them, and a test keeps it so. The schema of a new store is the same, statement for statement.
- **04, behavior** — Ctrl-C and the page's Stop are now written down for tracked work and missions, like `/stop`, so they count if Mishmish is closed before the worker has stopped.
- **Decided** — `tools.RUNTIME` stays the carrier of the context (see 04-recovery.md).
- **Tests** — full suite, macOS, Python 3.10: 2824 passed, 1 skipped, 1 failed. That one also failed before: it could only pass before 09:00 UTC. It is fixed, and its file passes. CI: not run.
- **Next exact action** — platform CI for gates 01 to 08.

### Template for the next update

Copy this block for each work item or gate.

- Date, ID, status, starting revision and change reference —
- Behavior delivered and files touched —
- Commands run, pass/fail counts and demo evidence —
- Compatibility, privacy and rollback checks —
- Decisions, blockers and remaining risks —
- Next exact action —
