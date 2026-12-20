# 06 · Watches and optional background runtime

**Prerequisite** — 05. **Outcome** — scheduled work survives restarts and clearly reports uncertainty.

### 06A · Separate check execution from alerting

Keep HEARTBEAT.md and active hours. Introduce typed outcomes for healthy, unhealthy, unknown and skipped. Derive overdue from due time and last confirmed run. Replace empty-response success with unknown. Preserve explicit HEARTBEAT_OK for compatible model checks. Store last attempt, last success, evidence, reason and delivery status separately.

**Where it is stored** — keep watch state in the private task store, as the next additive schema version with the usual backup of the store first. HEARTBEAT.md stays the list the owner edits, and never holds run results.

**One delivery path** — send check alerts, approval notices and mission updates through one delivery operation owned by the work engine, extending notices.py. Record the status of each message per recipient, so a retry goes only to those it didn't reach. Keep existing Telegram chats and Discord webhooks working, and recheck before each send that the recipient may still see it.

**Timezone** — store a named timezone for active hours and schedules, defaulting to the computer's. Show it wherever a time is shown, and define what happens to times skipped or repeated by a clock change.

**Pass** — test empty reply, no brain, blocked local tools, timeout, quiet hours, overnight schedule and real recovery. None of the inconclusive outcomes advances last success. When one recipient succeeds and another fails, only the failed one is retried, also after a restart. Upgrade an existing store and a fresh one. Test active hours across a clock change.

### 06B · Add predictable checks

Implement a small allow-list of read-only checks such as file freshness and known test-report status. Use the model for interpretation where necessary. Turn natural language into a reviewable schedule with timezone, scope, recipient, cadence and cost limits. Deduplicate alerts on state changes and record delivery retries independently.

**Pass** — unchanged healthy checks require zero model calls. Repeated failures deliver one alert per configured policy and recovery delivers once. Delivery failure never repeats the underlying work.

### 06C · Coordinate the scheduler

Add an optional user-local runtime behind serve. Use durable due times, a lease per project and unique schedule occurrence keys. Coordinate dashboard and terminal starters. Recover missed runs with a bounded catch-up rule. Reconcile live workers before reclaiming expired leases. Keep foreground chat independent. Do not install startup services automatically.

**Missions in the background** — let the runtime continue approved missions when no terminal or dashboard is open. It resumes through the shared work operations, within the approved permissions and budget, and never starts an unapproved mission. It may wait and retry an attempt only when that attempt is known to have had no uncertain effects. Each retry counts as an attempt. A pause, stop, failed-task rule or pending decision still waits for the owner.

**Pass** — with a fake clock launch two schedulers, terminate one and restart after sleep. One occurrence creates one task. Test timezone changes and stale owners. Closed runtime exposes overdue checks on return. An approved mission continues after its terminal closes. An uncertain attempt is never retried, and a stopped mission stays stopped.

### 06D · Make unattended work visible

Expose next due, last success, active runtime, delivery, pause, run now and disable in Work. Surface blocked approvals without granting them. Tell the owner once when a mission ends, is blocked or needs a decision or review, through the delivery path from 06A. Document how to run, stop and inspect the runtime and the limits of monitoring a sleeping machine.

**Pass** — simulate an overnight outage, quota exhaustion and recovery. Show exactly which checks ran and which were missed. A mission that ends overnight is announced once. Verify foreground use when the runtime is absent.

**Tests** — test_heartbeat.py, test_legume_mode.py, test_dashboard_truth.py and new test_scheduler.py. Exercise sections 04–06 together with local fakes.

**Rollback** — stop the new scheduler before re-enabling the legacy timer. Preserve last-run records, avoid replay and retain unknown-state reporting.
