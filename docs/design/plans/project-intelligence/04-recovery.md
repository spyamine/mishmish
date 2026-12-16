# 04 · Durable work and verified recovery

**Prerequisite** — 03. **Outcome** — a second eligible brain can finish interrupted work using evidence of what actually happened.

### 04A · Version the task store

Move schema initialization out of Tasks.create. Support the existing unversioned tasks and runs tables. Use a consistent SQLite backup, version checks and transactional migrations. Replace positional inserts with named columns. Add task kind, creation time, origin, verification requirements and attempt metadata. Keep project-local IDs, legacy reports and worktrees. Allow non-Git work without a base commit. Require a verified base for isolated code changes.

**Pass** — migrate fresh, populated, failed and already upgraded fixtures. Preserve legacy IDs and completed records. Simulate failure halfway through. Refuse unknown newer schemas. Concurrent launches create one valid schema.

### 04B · Unify deferred work and transitions

Model queued → running → verifying → completed. Allow waiting for approval, waiting for quota, blocked, paused, interrupted, stopped and failed with explicit reasons and permitted resume paths. Record changes atomically with monotonically ordered events. Keep worker attempts separate from task outcome. Import legume.py queue.jsonl entries with stable import identities including original position. Reconcile counts and preserve ask, auto and off. Retire the old writer only after successful import.

**Pass** — duplicate delivery, identical legitimate requests, concurrent claims, interrupted import, stop and restart lose no entries. No imported request runs just because it migrated.

### 04C · Checkpoint provider handoffs

Persist objective, base, changed paths, completed actions, uncertain actions, last check and next step. Record intent before a side effect and receipt afterward where observable. Use a bounded redacted handoff in handoff.py and agent.py. Reconcile actual files and external receipts before retrying. For opaque provider actions or missing evidence, pause for review. Preserve account consent and provider-specific threads.

**Pass** — force failure before, during and after a fake notification and a file edit. A new brain never blindly repeats the action. A missing receipt produces an explicit unresolved state. No raw secrets enter the journal.

### 04D · Verify completion

Attach criteria at task creation. Run permitted checks against the correct worktree and record outcome, revision, timestamp and evidence. Separate worker report, check result and owner acceptance. Allow manual review where no automatic check exists. Keep integration of changes into the original project explicit.

**Pass** — a successful worker response with a failing test does not complete the task. Modifying a verified artifact invalidates stale evidence. A quota handoff finishes the same task and shows the owner proof.

**Tests** — test_delegation.py, test_legume_mode.py, test_brain_survival.py, test_brain_chain.py and new test_work_migrations.py and test_recovery.py.

**Rollback** — stop writers, preserve post-migration events and compare them with the backup. Use a compatible reader or reconcile newer changes before restoring. Never run both queue consumers.
