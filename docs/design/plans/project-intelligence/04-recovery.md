# 04 · Durable work and verified recovery

**Prerequisite** — 03. **Outcome** — a second eligible brain can finish interrupted work using evidence of what actually happened.

### 04A · Version the task store

Move schema initialization out of Tasks.create. Support the existing unversioned tasks and runs tables. Use a consistent SQLite backup, version checks and transactional migrations. Replace positional inserts with named columns. Add task kind, creation time, origin, verification requirements and attempt metadata. Keep project-local IDs, legacy reports and worktrees. Allow non-Git work without a base commit. Require a verified base for isolated code changes.

Persist the owner reference defined in 02A separately from the originating session. Separate task purpose from execution strategy. Implement isolated Git changes and a read-only folder review first. Existing delegated tasks retain their worktree strategy. Keep credentials, channel links and live grants out of task snapshots. An unavailable strategy must never fall back silently to direct writes.

Define one immutable execution context and pass it explicitly: project, owner reference, requesting person, conversation and its access, channel, task, attempt, strategy, working folder and permission ceiling. It replaces the per-thread values in `tools.RUNTIME` and the separate `MISHMISH_*` variables for tracked work. Missing fields fail closed. Persist only what resuming needs, and compute live permissions again.

**Pass** — migrate fresh, populated, failed and already upgraded fixtures. Preserve legacy IDs and completed records. Simulate failure halfway through. Refuse unknown newer schemas. Concurrent launches create one valid schema.

**Context check** — run two tasks at once from different origins in one process. Every tool call, provider launch, child process and event carries its own task and attempt. A worker thread or process without a context can neither act nor ask. Reusing a thread never carries a previous task or access over.

### 04B · Unify deferred work and transitions

Model queued → running → verifying → completed. Allow waiting for approval, waiting for quota, blocked, paused, interrupted, stopped and failed with explicit reasons and permitted resume paths. Record changes atomically with monotonically ordered events. Keep worker attempts separate from task outcome. Import legume.py queue.jsonl entries with stable import identities including original position. Reconcile counts and preserve ask, auto and off. Retire the old writer only after successful import.

Extract WorkRunner from Agent._run_delegate_task. WorkService authorizes requests and dispatches accepted work. The runner claims attempts, selects the configured execution strategy, invokes a worker and records progress and outcome. Agent and dashboard adapt events for chat and display. Keep one shared durable delivery check for all adapters. A scheduler can submit work without constructing a conversational session.

Route stop, steer and approval responses by project, task and attempt through WorkService. For separate processes, persist control requests and acknowledgements in the project store. Recheck 02B policy before applying them. Deduplicate requests, reject stale attempts and distinguish requested from confirmed stops. For workers without live steering, show that limitation and offer a note for the next safe checkpoint.

Persist each approval request with an ID, project, task, attempt number, action hash, scope, expiry and state. Section 02 already binds in-process approvals to the task and attempt. Still required here: an approver for tracked workers, which have none today, so they can only be refused; a durable request that survives a restart; delivery to any of the owner's linked private chats; and one atomic consumption that checks the attempt is still active in the same transaction. Approvals without a Grant today (handing over a job, queued requests, saving a skill, choosing an account) need the same binding once they start or change tracked work. Record the stop of an attempt before answering its open requests.

**Pass** — duplicate delivery, identical legitimate requests, concurrent claims, interrupted import, stop and restart lose no entries. No imported request runs just because it migrated.

**Control check** — run a read-only review in a non-Git folder without chat. Start a separate terminal task, steer and stop it from a linked private bot, then resume it. An old stop or approval cannot touch the new attempt. Closing the dashboard leaves the worker's recorded state recoverable. No duplicate worker starts on retry.

**Approval check** — an approval is used at most once, across two processes and a double click. Approving attempt 1 after attempt 2 started, after a stop, after expiry, after revoking the approving account or after the action changed does nothing and says why. Restart while a request waits: it is still listed, or marked expired, and never granted. A request and its answer show the same task and attempt in the terminal, bots and dashboard.

### 04C · Checkpoint provider handoffs

Persist objective, base, changed paths, completed actions, uncertain actions, last check and next step. Record intent before a side effect and receipt afterward where observable. Use a bounded redacted handoff in handoff.py and agent.py. Reconcile actual files and external receipts before retrying. For opaque provider actions or missing evidence, pause for review. Preserve account consent and provider-specific threads.

**Pass** — force failure before, during and after a fake notification and a file edit. A new brain never blindly repeats the action. A missing receipt produces an explicit unresolved state. No raw secrets enter the journal.

### 04D · Verify completion

Attach criteria at task creation. Run permitted checks against the correct worktree and record outcome, revision, timestamp and evidence. Separate worker report, check result and owner acceptance. Allow manual review where no automatic check exists. Keep integration of changes into the original project explicit.

**Pass** — a successful worker response with a failing test does not complete the task. Modifying a verified artifact invalidates stale evidence. A quota handoff finishes the same task and shows the owner proof.

**Consolidation before 05** (from the [section 04 review](../../reviews/2026-12-17-section-04.md)) — one task model
including saved requests, one transition table, a scheduled origin without a conversation, owner notices for approvals,
review before retrying unobserved actions, and acceptance bound to the checked revision.

**Structure, after 08** — `tasks.py` is the store only. Tables, states, journal and words have modules of their own, and none of
what uses the store is imported by it. `safety` and `policy` reach tracked work only through `execution.py`. The Agent keeps one
record per running conversation, and every stop of tracked work is written down, also Ctrl-C and the page's Stop. Kept on
purpose: `tools.RUNTIME` carries the context to the tools. Every permission check reads it, and replacing it would change no
behavior.

**Tests** — test_work_consolidation.py, test_delegation.py, test_legume_mode.py, test_brain_survival.py, test_brain_chain.py and new test_work_migrations.py and test_recovery.py.

**Rollback** — stop writers, preserve post-migration events and compare them with the backup. Use a compatible reader or reconcile newer changes before restoring. Never run both queue consumers.
