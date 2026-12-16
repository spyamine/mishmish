# 06 · Watches and optional background runtime

**Prerequisite** — 05. **Outcome** — scheduled work survives restarts and clearly reports uncertainty.

### 06A · Separate check execution from alerting

Keep HEARTBEAT.md and active hours. Introduce typed outcomes for healthy, unhealthy, unknown and skipped. Derive overdue from due time and last confirmed run. Replace empty-response success with unknown. Preserve explicit HEARTBEAT_OK for compatible model checks. Store last attempt, last success, evidence, reason and delivery status separately.

**Pass** — test empty reply, no brain, blocked local tools, timeout, quiet hours, overnight schedule and real recovery. None of the inconclusive outcomes advances last success.

### 06B · Add predictable checks

Implement a small allow-list of read-only checks such as file freshness and known test-report status. Use the model for interpretation where necessary. Turn natural language into a reviewable schedule with timezone, scope, recipient, cadence and cost limits. Deduplicate alerts on state changes and record delivery retries independently.

**Pass** — unchanged healthy checks require zero model calls. Repeated failures deliver one alert per configured policy and recovery delivers once. Delivery failure never repeats the underlying work.

### 06C · Coordinate the scheduler

Add an optional user-local runtime behind serve. Use durable due times, a lease per project and unique schedule occurrence keys. Coordinate dashboard and terminal starters. Recover missed runs with a bounded catch-up rule. Reconcile live workers before reclaiming expired leases. Keep foreground chat independent. Do not install startup services automatically.

**Pass** — with a fake clock launch two schedulers, terminate one and restart after sleep. One occurrence creates one task. Test timezone changes and stale owners. Closed runtime exposes overdue checks on return.

### 06D · Make unattended work visible

Expose next due, last success, active runtime, delivery, pause, run now and disable in Work. Surface blocked approvals without granting them. Document how to run, stop and inspect the runtime and the limits of monitoring a sleeping machine.

**Pass** — simulate an overnight outage, quota exhaustion and recovery. Show exactly which checks ran and which were missed. Verify foreground use when the runtime is absent.

**Tests** — test_heartbeat.py, test_legume_mode.py, test_dashboard_truth.py and new test_scheduler.py. Exercise sections 04–06 together with local fakes.

**Rollback** — stop the new scheduler before re-enabling the legacy timer. Preserve last-run records, avoid replay and retain unknown-state reporting.
