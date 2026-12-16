# 05 · Missions and spending limits

**Prerequisite** — 04. **Outcome** — give Mishmish a goal, leave, and return to a verified result or a concrete decision.

### 05A · Define a mission

Add missions.py using the private work store. Persist objective, success criteria, task dependencies, owner, deadline with timezone, allowed actions, budget and stop conditions. Validate missing references and cycles. Produce a preview with proposed work, checks and explicit limits before unattended execution.

**Pass** — a release-preparation fixture round-trips through storage. A circular plan is rejected. Editing a goal invalidates obsolete approvals.

### 05B · Execute eligible tasks

Select ready dependencies in deterministic order. Start with one worker per mission. Reuse claims, policy and verification. Block descendants of failed tasks with a reason. Pause, cancel and resume at safe boundaries. Preserve unfinished artifacts. Reconcile active attempts after restart before dispatch.

**Pass** — in a diamond dependency graph each node executes once and the final node waits for both prerequisites. Cancellation prevents new dispatch. Restart preserves progress.

### 05C · Enforce budgets

Track elapsed time, attempts and measurable usage across brains. Reserve capacity before execution and settle after. Handle unknown usage explicitly. Never promise a hard monetary cap when a provider cannot enforce one. For strict limits with insufficient data, pause. Require a deliberate extension to exceed a limit. Bound retry loops and backoff.

**Pass** — fake-clock and quota tests show a provider switch cannot reset the budget. An exhausted allowance blocks the next attempt. A timeout records uncertain effects for review.

### 05D · Present mission progress

Add Work list, inspect, pause, resume and stop across authorized interfaces. Show verified tasks over total, next action, outstanding approvals, remaining allowance and evidence. Separate skipped and blocked items. Produce a completion summary linked to artifacts. Support goals without Git.

**Pass** — demonstrate a release checklist with a blocked publishing decision. No publishing occurs. Resume from an authorized interface and inspect the final checks. A private mission stays invisible in group contexts.

**Tests** — new test_missions.py and test_budgets.py plus test_steering.py, test_dashboard_parity.py and test_brain_survival.py.

**Rollback** — pause mission dispatch, keep task records inspectable and allow explicit manual continuation under the same limits.
